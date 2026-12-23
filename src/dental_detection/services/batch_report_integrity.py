"""Validate batch references and completed files before backup or restore."""
import hashlib
import re
import sqlite3

from ..advice_store import AdviceStore
from ..schemas.batch_reports import BatchReportRequest
from ..upload_store import safe_managed_path
from .batch_report_records import load_batch_snapshot
from .result_versions import ResultVersions


def validate_batch_reports(connection, root):
    previous_factory = connection.row_factory
    connection.row_factory = sqlite3.Row
    try:
        if connection.execute("""SELECT 1 FROM report_lifecycle l JOIN batch_report_jobs b
            ON l.legacy_asset_id=b.id OR l.legacy_asset_id=b.asset_id LIMIT 1""").fetchone():
            raise ValueError("Batch report incorrectly registered as legacy lifecycle")
        if (connection.execute("SELECT 1 FROM batch_report_jobs WHERE active_slot=1").fetchone()
                and connection.execute("SELECT 1 FROM report_jobs WHERE active_slot=1").fetchone()):
            raise ValueError("Multiple active report jobs")
        for row in connection.execute("SELECT * FROM batch_report_jobs"):
            if not re.fullmatch(r"[0-9a-f]{32}", row["id"]):
                raise ValueError("Invalid batch report identity")
            if connection.execute("SELECT 1 FROM report_jobs WHERE id=? OR asset_id=?",
                                  (row["id"], row["asset_id"])).fetchone():
                raise ValueError("Batch report identity collision")
            if row["status"] != "succeeded" and connection.execute(
                    "SELECT 1 FROM report_assets WHERE id=?", (row["id"],)).fetchone():
                raise ValueError("Unfinished batch report has a published asset")
            payload = load_batch_snapshot(connection, row)
            for outcome in payload["outcomes"]:
                actual_item = connection.execute("""SELECT * FROM task_items
                    WHERE task_id=? AND owner_user_id=? AND patient_id=? AND ordinal=?""",
                    (row["task_id"], row["owner_user_id"], row["patient_id"], outcome["ordinal"])).fetchone()
                if actual_item is None or any(actual_item[key] != outcome[key] for key in ("upload_id", "image_id")):
                    raise ValueError("Batch task item identity mismatch")
                for result in outcome["result_refs"]["models"]:
                    if not connection.execute("""SELECT 1 FROM raw_results WHERE raw_version=?
                        AND owner_user_id=? AND patient_id=? AND task_id=? AND image_id=? AND model_id=?""",
                        (result["raw_version"], row["owner_user_id"], row["patient_id"], row["task_id"],
                         outcome["image_id"], result["model_id"])).fetchone():
                        raise ValueError("Batch outcome result reference missing")
            request = BatchReportRequest(task_id=payload["task_id"], format=payload["format"], selections=[
                dict(image_id=item["image_id"], model_id=item["model_id"], target=item["target"],
                     advice_id=item.get("advice", {}).get("advice_id"))
                for item in payload["snapshots"]
            ])
            for item, selection in zip(payload["snapshots"], request.selections, strict=True):
                actual = ResultVersions.bind(connection, row["owner_user_id"], task_id=row["task_id"],
                    image_id=selection.image_id, model_id=selection.model_id, target=selection.target).payload
                # Model display names may change with configuration; immutable
                # result content, ownership and asset references must not.
                fields = ("owner_id", "patient_id", "task_id", "image_id", "model_id", "target", "raw_version",
                          "raw", "boxes", "detections", "review_status", "all_confirmed",
                          "original_asset_id", "model_input_asset_id")
                if any(item[field] != actual[field] for field in fields):
                    raise ValueError("Batch report result content mismatch")
                if selection.advice_id is not None:
                    advice = AdviceStore.report_payload(connection, row["owner_user_id"], selection.advice_id, actual)
                    if item["advice"] != advice:
                        raise ValueError("Batch report advice content mismatch")
            if row["status"] == "succeeded":
                _validate_file(connection, root, row)
    finally:
        connection.row_factory = previous_factory


def _validate_file(connection, root, row):
    asset = connection.execute("SELECT * FROM report_assets WHERE id=?", (row["asset_id"],)).fetchone()
    key = f"reports/versioned-batches/{row['id']}/report.{row['report_format']}"
    if (asset is None or asset["storage_key"] != key
            or any(asset[field] != row[field] for field in ("owner_user_id", "patient_id", "task_id", "report_format"))):
        raise ValueError("Batch report asset context mismatch")
    path = safe_managed_path(root, key)
    if not path.is_file() or path.stat().st_size != row["byte_size"]:
        raise ValueError("Batch report file missing or size mismatch")
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            checksum.update(chunk)
    if checksum.hexdigest() != row["file_sha256"]:
        raise ValueError("Batch report file digest mismatch")
