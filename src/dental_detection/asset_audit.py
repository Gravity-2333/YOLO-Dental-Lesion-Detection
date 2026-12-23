"""Host-only read-only inventory. Unregistered does not mean safe to delete."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat

from .review_store import ReviewStore, now
from .upload_store import safe_managed_path
from .workspace_maintenance import host_maintenance


def audit_assets(root, owner):
    root = Path(root).resolve()
    with host_maintenance(), ReviewStore(root).connection() as connection:
        if not connection.execute('SELECT 1 FROM users WHERE id=? AND role=\'owner\' AND is_active=1', (owner,)).fetchone():
            raise ValueError('Workspace owner unavailable')
        folder = safe_managed_path(root, 'cases/assets')
        expected = {}
        outside = 0
        for row in connection.execute('SELECT storage_key,sha256 FROM image_assets'):
            key = row['storage_key']
            path = PurePosixPath(key)
            if not key.startswith('cases/assets/'):
                outside += 1
                continue
            if str(path) != key or '..' in path.parts or '\\' in key:
                raise ValueError('Noncanonical registered asset path')
            folded = key.casefold()
            if folded in expected:
                raise ValueError('Ambiguous registered asset path')
            expected[folded] = (key, row['sha256'])
        counts = dict(files=0, matched=0, unregistered=0, missing=0, digest_mismatch=0, unsafe_path=0, unreadable=0)
        entries, seen, unsafe_directories = [], set(), []
        total_issues = 0

        def issue(kind, key, **details):
            nonlocal total_issues
            counts[kind] += 1
            total_issues += 1
            if len(entries) < 100:
                entries.append(dict(kind=kind, path=key, **details))

        def linked(info):
            return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))

        def walk_error(error):
            raise ValueError('Asset directory could not be enumerated') from error

        for directory, directories, files in os.walk(folder, followlinks=False, onerror=walk_error):
            directories.sort()
            files.sort()
            for name in list(directories):
                path = Path(directory) / name
                if linked(path.lstat()):
                    directories.remove(name)
                    key = path.relative_to(root).as_posix()
                    unsafe_directories.append(key.casefold() + '/')
                    issue('unsafe_path', key)
            for name in files:
                path = Path(directory) / name
                key = path.relative_to(root).as_posix()
                counts['files'] += 1
                seen.add(key.casefold())
                try:
                    info = path.lstat()
                    if linked(info) or not stat.S_ISREG(info.st_mode):
                        issue('unsafe_path', key)
                        continue
                    safe_managed_path(root, key)
                    descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
                    with os.fdopen(descriptor, 'rb') as stream:
                        opened = os.fstat(stream.fileno())
                        if (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                            raise ValueError('Asset changed while opening')
                        checksum = hashlib.sha256()
                        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                            checksum.update(chunk)
                        after = path.lstat()
                        if linked(after) or (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) != (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns):
                            raise ValueError('Asset changed during inventory')
                    registered = expected.get(key.casefold())
                    actual = checksum.hexdigest()
                    if registered is None:
                        issue('unregistered', key, bytes=info.st_size, sha256=actual)
                    elif actual != registered[1]:
                        issue('digest_mismatch', key, bytes=info.st_size, sha256=actual)
                    else:
                        counts['matched'] += 1
                except (OSError, ValueError):
                    issue('unreadable', key)
        for folded, (key, _) in sorted(expected.items()):
            if folded not in seen:
                issue('unreadable' if any(folded.startswith(prefix) for prefix in unsafe_directories) else 'missing', key)
        result = dict(scope='cases/assets', checked_at=now(), read_only=True, counts=counts,
            registered_outside_scope=outside, entries=entries, omitted=total_issues-len(entries),
            meaning='Unregistered files require review; this inventory does not authorize deletion or cover legacy external references.')
        while len(json.dumps(result, ensure_ascii=False).encode('utf-8')) > 60000 and entries:
            entries.pop()
            result['omitted'] += 1
        return result
