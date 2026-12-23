"""Build a new synthetic v13 browser fixture; never reads an existing workspace."""
import argparse
import hashlib
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys
from zoneinfo import ZoneInfo
from p0_runtime import ROOT, isolated_runtime
from p3_preview_paths import artifact_path, preview_build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frontend-dist', required=True)
    args = parser.parse_args()
    stamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d-%H%M%S")
    target = ROOT / "artifacts/P3-01" / ("browser-synthetic-" + stamp)
    artifact_path(target.parent)
    frontend, build = preview_build(args.frontend_dist)
    if target.exists():
        raise FileExistsError(target)
    with isolated_runtime("P3-01/browser-preparation") as (_, isolated):
        for name in ("ultralytics", "matplotlib", "gradio"):
            (isolated / name).mkdir()
        sys.path.insert(0, str(ROOT / "tests"))
        from test_history_lifecycle import HistoryLifecycleTests
        from src.dental_detection.case_publication import publish_review_case
        from src.dental_detection.report_store import ReportStore
        from src.dental_detection.services.versioned_report import VersionedReport
        from src.dental_detection.batch_report_schema import migrate_batch_report_workspace
        from src.dental_detection.legacy_sources import import_legacy_summary
        fixture = HistoryLifecycleTests()
        fixture.setUp()
        try:
            migrate_batch_report_workspace(fixture.root)
            draft = fixture.store.sync(fixture.owner, fixture.request())
            formal = fixture.store.commit(fixture.owner, fixture.raw.raw_version,
                expected_draft_revision=draft.draft_revision, epoch=1, publish=publish_review_case)
            with fixture.store.connection(True) as connection:
                connection.execute("UPDATE detection_tasks SET status='succeeded' WHERE id=?", (fixture.raw.task_id,))
                connection.execute("UPDATE patients SET display_name='合成验收患者' WHERE id=?", (fixture.patient,))
            legacy_source = import_legacy_summary(fixture.store, fixture.owner, dict(owner_user_id=fixture.owner,
                patient_id=fixture.patient, case_id='SYNTHETIC-OLD-CASE', created_at='2020-02-03 04:05',
                display_name='合成旧摘要病例', detections=[dict(**{'class':'Impacted'}, confidence=0.9)]))
            history = fixture.root / "history/检测历史.jsonl"
            history.parent.mkdir(exist_ok=True)
            rows = [dict(id="synthetic-" + str(i), patient_id="synthetic-patient", image_name="合成旧历史" + str(i),
                created_at="2026-10-20T03:00:00", detections=[dict(label="Caries", confidence=0.9)], advice="仅用于页面验收")
                for i in range(2)]
            history.write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in rows),encoding="utf-8")
            reports = ReportStore(fixture.root)
            accepted = reports.submit(fixture.owner, "synthetic-seed", fixture.body_for(
                dict(source="reviewed", revision_id=formal.revision.revision_id), "png"), "synthetic-report")
            execution = reports.claim()
            snapshot = json.loads(execution["snapshot_json"])
            path = VersionedReport(fixture.root).render(snapshot, accepted.report_id, "png")
            reports.finish(execution, path)
            shutil.copytree(fixture.root, target, ignore=shutil.ignore_patterns("backups", ".api-writer.lock"))
            with fixture.store.connection() as connection:
                baseline = dict(raw_results=[dict(row) for row in connection.execute('SELECT raw_version,content_sha256 FROM raw_results ORDER BY raw_version')],
                    formal_results=[dict(row) for row in connection.execute('SELECT revision_id,content_sha256 FROM review_revisions ORDER BY revision_id')],
                    report_assets=[dict(row) for row in connection.execute('SELECT a.id,j.file_sha256 AS sha256 FROM report_assets a JOIN report_jobs j ON j.asset_id=a.id ORDER BY a.id')],
                    assets=[dict(row) for row in connection.execute('SELECT id,storage_key,sha256 FROM image_assets ORDER BY id')],
                    saved_case_ids=[row[0] for row in connection.execute('SELECT case_id FROM saved_cases ORDER BY case_id')])
            baseline['legacy_history_sha256'] = hashlib.sha256(history.read_bytes()).hexdigest()
            manifest = dict(scenario="EV13", fixture=str(target), schema=13, source="new synthetic fixture",
                patient_id=fixture.patient, task_id=fixture.raw.task_id, report_id=accepted.report_id,
                legacy_patient="synthetic-patient", legacy_case_id=legacy_source, frontend=str(frontend), build=build, baseline=baseline)
            (target / "synthetic-manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
            print(json.dumps(manifest,ensure_ascii=True))
        finally:
            fixture.doCleanups()


if __name__ == "__main__":
    main()
