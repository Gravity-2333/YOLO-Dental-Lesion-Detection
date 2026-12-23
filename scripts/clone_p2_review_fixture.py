"""Copy only the named synthetic EV04 fixture for BI87; never a user workspace."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import stat
import sys
from datetime import datetime

from p0_runtime import ROOT


def main():
    source = (ROOT / "artifacts/P2-04/workbench-runtime/ev04-20261018").absolute()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = source.parent / ("ev04-review-bi87-" + stamp)
    output = ROOT / "artifacts/P2-05/review-network" / stamp
    if target.exists() or output.exists():
        raise FileExistsError("New BI87 fixture and evidence required")
    for path in (source, *source.rglob("*")):
        if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
            raise ValueError("Linked fixture paths forbidden")
    database = source / "workspace/workspace.sqlite3"
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    with sqlite3.connect(database.as_uri() + "?mode=rw", uri=True) as barrier:
        barrier.execute("BEGIN IMMEDIATE")
        users = barrier.execute("SELECT username FROM users").fetchall()
        if users != [("p2-synthetic-owner",)]:
            raise ValueError("Expected only the synthetic EV04 owner")
        if barrier.execute("SELECT COUNT(*) FROM detection_tasks WHERE status IN ('queued','running')").fetchone()[0]:
            raise ValueError("Source fixture has unfinished tasks")
        def ignore(directory, names):
            if Path(directory) == source:
                # Old safety backup archives are not runtime inputs for this fixture.
                return [name for name in names if name in {".api-writer.lock", "backups"}]
            return [name for name in names if Path(directory) == database.parent and name.startswith("workspace.sqlite3")]
        shutil.copytree(source, target, ignore=ignore)
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as reader, \
                sqlite3.connect(target / "workspace/workspace.sqlite3") as destination:
            reader.backup(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or destination.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Cloned database failed integrity")
    if hashlib.sha256(database.read_bytes()).hexdigest() != before:
        raise RuntimeError("Source database changed")
    output.mkdir(parents=True, exist_ok=False)
    manifest = dict(scenario="BI87", source=str(source), fixture=str(target), output=str(output),
                    source_database_sha256=before, inference="not run; prior synthetic EV04 data copied")
    (output / "clone.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.stdout.buffer.write((json.dumps(manifest, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
