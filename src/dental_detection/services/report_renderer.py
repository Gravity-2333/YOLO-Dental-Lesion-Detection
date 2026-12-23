"""Dispatch accepted single and batch snapshots without resolving new versions."""
from .versioned_report import VersionedReport
from .versioned_batch_report import VersionedBatchReport


class ReportRenderer:
    def __init__(self, root):
        self.single = VersionedReport(root)
        self.batch = VersionedBatchReport(root)

    def render(self, snapshot, report_id, format):
        if "snapshots" in snapshot:
            return self.batch.render_bound(snapshot, report_id, format)
        return self.single.render(snapshot, report_id, format)
