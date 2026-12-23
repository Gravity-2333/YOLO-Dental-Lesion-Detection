"""One bounded report job at a time; accepted snapshots outlive client sessions."""
import logging
from contextlib import ExitStack
from threading import Condition, Thread

from .task_worker import WorkerUnavailable
from ..workspace_maintenance import claimed_operation, MaintenanceError

logger = logging.getLogger(__name__)


class ReportWorker:
    def __init__(self, store, render):
        self.store, self.render = store, render
        self._condition = Condition()
        self._thread = None
        self._stopping = self._failed = False

    def start(self):
        with self._condition:
            if self._thread is not None:
                raise RuntimeError("Report worker already started")
            self._thread = Thread(target=self._supervise, name="dental-reports", daemon=False)
            self._thread.start()

    def require_available(self):
        with self._condition:
            if self._stopping or self._failed or self._thread is None or not self._thread.is_alive():
                raise WorkerUnavailable("Report worker unavailable")

    def notify(self):
        with self._condition:
            self._condition.notify()

    def close(self):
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
            logger.exception("Report worker stopped; host restart is required")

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
                try:
                    snapshot = self.store.execution_snapshot(execution)
                    path = self.render(snapshot, execution["id"], execution["report_format"])
                    self.store.finish(execution, path)
                except Exception:
                    logger.exception("Accepted report failed")
                    self.store.fail(execution)
