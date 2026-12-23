"""One background thread runs accepted items; requests only notify the worker."""
import logging
from contextlib import ExitStack
from threading import Condition, Thread
from ..workspace_maintenance import claimed_operation, MaintenanceError

logger = logging.getLogger(__name__)


class WorkerUnavailable(RuntimeError):
    pass


class TaskWorker:
    def __init__(self, store, *, execute, publish):
        self.store = store
        self.execute = execute
        self.publish = publish
        self._condition = Condition()
        self._stopping = False
        self._thread = None
        self._failed = False

    def start(self):
        with self._condition:
            if self._thread is not None:
                raise RuntimeError("Worker already started")
            self._thread = Thread(target=self._supervise, name="dental-inference", daemon=False)
            self._thread.start()

    def notify(self):
        with self._condition:
            self._condition.notify()

    def require_available(self):
        with self._condition:
            if self._stopping or self._failed or self._thread is None or not self._thread.is_alive():
                raise WorkerUnavailable("Inference worker unavailable")

    def close(self):
        # Finish the admitted batch before releasing the host's OS process lock.
        with self._condition:
            self._stopping = True
            self._condition.notify()
        if self._thread is not None:
            self._thread.join()

    def _supervise(self):
        try:
            self._run()
        except Exception:
            with self._condition:
                self._failed = True
            logger.exception("Inference worker stopped; host restart is required")

    def _run(self):
        while True:
            with ExitStack() as operation:
                with self._condition:
                    try:
                        execution = operation.enter_context(claimed_operation(self.store.claim))
                    except MaintenanceError:
                        if self._stopping:
                            return
                        self._condition.wait(timeout=0.5)
                        continue
                    if execution is None:
                        if self._stopping:
                            return
                        self._condition.wait()
                        continue
                self._execute_batch(execution)

    def _execute_batch(self, execution):
        while (item := self.store.next_item(execution)) is not None:
            try:
                output = self.execute(execution, item)
                self.store.finish_item(execution, item["ordinal"],
                    publish=lambda connection, authority, row: self.publish(connection, authority, row, output))
            except Exception:
                # Never persist exceptions that could contain local paths or secrets.
                logger.exception("Accepted detection item failed")
                self.store.finish_item(execution, item["ordinal"], publish=lambda connection, authority, row: {
                    "status": "failed", "persistence_status": "failed" if row["persistence_status"] == "pending" else "not_requested",
                    "error_code": "detection_failed"})
