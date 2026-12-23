"""Cleanup of unpublished report files while the job store holds its write transaction."""
import logging
import re

from ..upload_store import safe_managed_path


def remove_failed_output(connection, root, execution, *, batch):
    table = "batch_report_jobs" if batch else "report_jobs"
    directory = "versioned-batches" if batch else "versioned"
    formats = {"zip", "docx"} if batch else {"zip", "docx", "png"}
    report, format = execution["id"], execution["report_format"]
    if not re.fullmatch(r"[0-9a-f]{32}", report) or format not in formats:
        if batch:
            raise ValueError("Invalid failed batch report identity")
        return
    row = connection.execute(f"""SELECT 1 FROM {table} WHERE id=? AND owner_user_id=?
        AND snapshot_sha256=? AND report_format=? AND status IN ('failed','interrupted')
        AND asset_id IS NULL""", (report, execution["owner_user_id"], execution["snapshot_sha256"], format)).fetchone()
    if row is None:
        return
    for name in ("report.pending" if batch else "report.tmp", f"report.{format}"):
        relative = f"reports/{directory}/{report}/{name}"
        if connection.execute("SELECT 1 FROM report_assets WHERE storage_key=?", (relative,)).fetchone():
            continue
        try:
            safe_managed_path(root, relative).unlink(missing_ok=True)
        except (OSError, ValueError):
            logging.getLogger(__name__).warning("Could not remove unpublished report output")
