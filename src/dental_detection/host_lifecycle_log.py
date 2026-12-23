"""Bounded private lifecycle events, without request bodies or exception messages."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from uuid import uuid4

from .host_control_files import control_bucket, control_path

EVENTS = frozenset({'starting', 'ready', 'shutdown_requested', 'stopped', 'failed'})


@contextmanager
def lifecycle_log(origin):
    bucket = control_bucket(origin, create=True)
    # Shared per launch anchor, so retention is bounded across successive runs.
    for suffix in ('', '.1', '.2', '.3'):
        control_path(bucket, 'lifecycle.jsonl' + suffix)
    lock = control_path(bucket, 'lifecycle.lock')
    with lock.open('a+b') as stream:
        if lock.stat().st_size == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        import msvcrt  # Host-private control is already Windows-only.
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        handler = None
        try:
            handler = RotatingFileHandler(control_path(bucket, 'lifecycle.jsonl'),
                maxBytes=1024 * 1024, backupCount=3, encoding='utf-8')
            handler.setFormatter(logging.Formatter('%(message)s'))
            run_id = uuid4().hex

            def emit(event, *, error_type=None):
                if event not in EVENTS or error_type is not None and (not isinstance(error_type, str)
                        or not error_type.isidentifier() or len(error_type) > 100):
                    raise ValueError('Invalid lifecycle event')
                value = dict(time=datetime.now(timezone.utc).isoformat(), run_id=run_id,
                             pid=os.getpid(), event=event)
                if error_type is not None:
                    value['error_type'] = error_type
                record = logging.LogRecord('dental.lifecycle', logging.INFO, '', 0,
                    json.dumps(value, ensure_ascii=True), (), None)
                # Use the handler lock for the main thread and private shutdown callback.
                handler.handle(record)
                handler.flush()

            yield emit
        finally:
            if handler is not None:
                handler.close()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
