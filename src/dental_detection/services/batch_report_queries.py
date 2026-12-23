"""Public batch report projection; never expose execution paths or raw snapshots."""
from ..schemas.reports import BatchReportResultDetail, ReportDetail
from .batch_report_execution import available
from .batch_report_records import load_batch_snapshot
from .result_versions import ResultVersions


def detail_if_present(connection, owner, report):
    if not available(connection):
        return None
    row = connection.execute("SELECT * FROM batch_report_jobs WHERE id=? AND owner_user_id=?", (report, owner)).fetchone()
    if row is None:
        return None
    payload = load_batch_snapshot(connection, row)
    results = [BatchReportResultDetail(
        image_id=item["image_id"], model_id=item["model_id"], target=item["target"], raw_version=item["raw_version"],
        advice_id=item.get("advice", {}).get("advice_id"),
        stale=ResultVersions.stale(connection, owner, item["raw_version"], item["target"]),
    ) for item in payload["snapshots"]]
    return ReportDetail(report_id=report, patient_id=row["patient_id"], task_id=row["task_id"],
        format=row["report_format"], status=row["status"], capability="batch_version_bound",
        stale=any(item.stale for item in results), error_code=row["error_code"],
        created_at=row["created_at"], completed_at=row["completed_at"],
        batch_results=results, batch_outcomes=payload["outcomes"])
