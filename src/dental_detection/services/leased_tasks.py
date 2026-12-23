"""Lease-scoped client admission/cancellation with durable background ownership."""


class LeasedTasks:
    def __init__(self, store, leases, worker, *, prepare):
        self.store = store
        self.leases = leases
        self.worker = worker
        self.prepare = prepare

    def submit(self, identity, epoch, request, key):
        self.worker.require_available()
        with self.leases.fenced_write(identity, epoch):
            accepted = self.store.submit(identity.owner_id, identity.session_id, request, key, prepare=self.prepare)
        self.worker.notify()
        return accepted

    def cancel(self, identity, epoch, task_id):
        with self.leases.fenced_write(identity, epoch):
            result = self.store.cancel(identity.owner_id, task_id)
        self.worker.notify()
        return result
