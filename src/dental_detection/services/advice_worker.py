"""Bounded advice generation from accepted result/config snapshots."""
import logging
from contextlib import ExitStack
from threading import Condition, Thread

from .task_worker import WorkerUnavailable
from ..workspace_maintenance import claimed_operation, MaintenanceError

logger = logging.getLogger(__name__)


class AdviceWorker:
    def __init__(self, store, engine, *, name="dental-advice"):
        self.store, self.engine = store, engine
        self.name = name
        self._condition = Condition()
        self._thread = None
        self._stopping = self._failed = False

    def start(self):
        with self._condition:
            if self._thread is not None:
                raise RuntimeError("Advice worker already started")
            self._thread = Thread(target=self._supervise, name=self.name, daemon=False)
            self._thread.start()

    def require_available(self):
        with self._condition:
            if self._stopping or self._failed or self._thread is None or not self._thread.is_alive():
                raise WorkerUnavailable("Advice worker unavailable")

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
            logger.exception("%s worker stopped; host restart is required", self.name)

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
                    try:
                        self.store.finish(execution, self.engine.generate(execution, self.store.snapshot(execution)))
                    except Exception:
                        self.store.fail(execution)
                finally:
                    self.engine.discard(execution["id"])
