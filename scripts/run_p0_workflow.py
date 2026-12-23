"""Selected real-model callback integration scenarios BI06--BI14 (no browser)."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from p0_runtime import ROOT, isolated_runtime


def main(task="P0-03", detection_only=False, stop_after=None):
    with isolated_runtime(task) as (output, isolated):
        import app
        from PIL import Image
        from docx import Document
        from src.dental_detection.case_snapshot import load_case_snapshot
        from src.dental_detection.case_store import load_case_record
        from src.dental_detection.config import MODEL_REGISTRY, DEFAULT_MODEL_NAME
        from src.dental_detection.personal_workspace import ensure_personal_workspace, PERSONAL_PATIENT_ID
        from src.dental_detection import settings_store, workspace_backup
        from src.dental_detection.detection_review import review_token

        evidence = output / "workflow-results.json"
        if evidence.exists():
            raise FileExistsError("Workflow evidence already exists; select failed work before repeating")
        manifest = json.loads((ROOT / "artifacts/P0-05/samples-and-scenarios.json").read_text(encoding="utf-8"))
        samples = [ROOT / item["path"] for item in manifest["samples"][:2]]
        for path, item in zip(samples, manifest["samples"]):
            if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError("Approved sample changed")
        root = output / "workspace"
        if root.exists():
            raise FileExistsError("Use a new output directory; never merge verification workspaces")
        root.mkdir()
        ensure_personal_workspace(root)
        settings_store.save_settings(settings_store.AiSettings(storage_dir=str(root), enabled=False,
                                                                auto_save=False), migrate_data=False)
        primary = str(MODEL_REGISTRY[DEFAULT_MODEL_NAME]["path"])
        compare = str(MODEL_REGISTRY["YOLOv8m 原始结构"]["path"])
        options = dict(model_mode="对比模型", patient_id=PERSONAL_PATIENT_ID,
                       primary_model_path=primary, compare_model_path=compare,
                       conf=0.25, iou=0.7, device_choice="cpu", use_clahe=False,
                       enable_compare=True, show_summary=True, ai_enabled=False,
                       base_url="https://api.deepseek.com/v1", ai_model="deepseek-chat",
                       key_mode="环境变量", env_api_key="DEEPSEEK_API_KEY",
                       direct_api_key_hidden="", direct_api_key_visible="", direct_key_visible=False,
                       save_key=False, auto_save=False, storage_dir=str(root), custom_prompt="",
                       advice_style="简洁版", save_history=True, history_limit=100)
        results = []

        def record(key, details):
            results.append({"id": key, "category": "backend integration", "status": "passed", **details})
            evidence.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
            print(key + " passed", flush=True)

        values = dict(zip(app.COMMON_OUTPUT_KEYS, app.run_single_detection(str(samples[0]), **options)))
        state = values["batch_state"]
        assert state[0]["task_id"] and len(state[0]["all_results"]) == 2
        saved = app.save_case_record(state, "当前单图", "P0-REAL-001", "isolated baseline", str(root), PERSONAL_PATIENT_ID)
        case_name = saved[1]["value"]
        with patch.object(app, "run_inference", side_effect=AssertionError("reopen must not infer")):
            reopened = app.reopen_case_to_workbench(case_name, str(root), PERSONAL_PATIENT_ID, PERSONAL_PATIENT_ID, True)
        restored = dict(zip(app.COMMON_OUTPUT_KEYS, reopened[1:1 + len(app.COMMON_OUTPUT_KEYS)]))["batch_state"]
        assert restored[0]["result"]["original"].tobytes() == state[0]["result"]["original"].tobytes()
        assert restored[0]["result"]["raw_detections"] == state[0]["result"]["raw_detections"]
        record("BI06", {"models": 2, "counts": [len(r["detections"]) for r in state[0]["all_results"]],
                        "case": case_name, "reopen_inference_calls": 0})

        if stop_after == "BI06":
            return

        if not detection_only:
            raw = deepcopy(state[0]["result"]["raw_detections"])
            token = review_token(state[0], state[0]["result"], 0)
            reviewed = app._apply_detection_review("confirm", state, "当前单图", "0", "",
                                                 PERSONAL_PATIENT_ID, token, "Caries", True, True)
            state = dict(zip(app.COMMON_OUTPUT_KEYS, reviewed))["batch_state"]
            assert state[0]["result"]["raw_detections"] == raw
            saved = app.save_case_record(state, "当前单图", "P0-REAL-001", "isolated baseline", str(root), PERSONAL_PATIENT_ID)
            reviewed_case = saved[1]["value"]
            assert reviewed_case != case_name
            disk = load_case_record(str(root), reviewed_case, PERSONAL_PATIENT_ID)
            reloaded = load_case_snapshot(str(root), disk, PERSONAL_PATIENT_ID)
            assert reloaded["result"]["raw_detections"] == raw
            assert reloaded["result"]["review_status"] == "confirmed"
            record("BI07", {"review_status": "confirmed", "raw_predictions_unchanged": True})

            if stop_after == "BI07":
                return

            _, zip_path, state = app.export_single_report(state, "当前单图", str(root))
            with ZipFile(zip_path) as archive:
                assert archive.testzip() is None
                data = json.loads(archive.read("detections.json"))
                assert len(data["models"]) == 2
                assert data["models"][0]["raw_detections"] == raw
                assert data["models"][0]["review_status"] == "confirmed"
            record("BI08", {"format": "single ZIP", "bytes": Path(zip_path).stat().st_size})
            _, word_path, state = app.export_word_report(state, "当前单图", str(root))
            assert Document(word_path).inline_shapes
            record("BI09", {"format": "single Word", "bytes": Path(word_path).stat().st_size})
            _, image_path = app.download_result_image(state, "当前单图", str(root))
            with Image.open(image_path) as image:
                assert image.size == state[0]["result"]["annotated"].size
                image.verify()
            record("BI10", {"format": "result PNG", "bytes": Path(image_path).stat().st_size})

        options.update(model_mode="单模型", enable_compare=False, use_clahe=True)
        batch_values = dict(zip(app.COMMON_OUTPUT_KEYS, app.run_batch_detection([str(p) for p in samples], **options)))
        batch = batch_values["batch_state"]
        assert len(batch) == 2 and not batch[0]["batch_errors"]
        assert all(item["task_id"] and item["patient_id"] == PERSONAL_PATIENT_ID for item in batch)
        assert len({item["task_id"] for item in batch}) == 2
        record("BI11", {"images": 2, "clahe": True, "model": DEFAULT_MODEL_NAME})
        if detection_only:
            return
        _, batch_zip, batch = app.export_batch_results(batch, str(root))
        with ZipFile(batch_zip) as archive:
            assert archive.testzip() is None
            assert any(name.endswith(".json") for name in archive.namelist())
        record("BI12", {"format": "batch ZIP", "bytes": Path(batch_zip).stat().st_size})
        _, batch_word, batch = app.export_batch_word_report(batch, str(root))
        assert len(Document(batch_word).inline_shapes) >= 2
        record("BI13", {"format": "batch Word", "bytes": Path(batch_word).stat().st_size})

        if stop_after == "BI13":
            return

        package = workspace_backup.create_workspace_backup(str(root))
        inspected = workspace_backup.inspect_workspace_backup(package)
        restored_root = output / "restored"
        restoration = workspace_backup.restore_workspace_backup(package, restored_root, str(root))
        assert restoration["counts"] == inspected["manifest"]["counts"]
        disk = load_case_record(str(restored_root), reviewed_case, PERSONAL_PATIENT_ID)
        restored = load_case_snapshot(str(restored_root), disk, PERSONAL_PATIENT_ID)
        assert restored["result"]["raw_detections"] == raw
        assert restored["result"]["original"].tobytes() == state[0]["result"]["original"].tobytes()
        record("BI14", {"counts": restoration["counts"], "backup_bytes": package.stat().st_size,
                        "workspace_bytes": sum(p.stat().st_size for name in settings_store.APP_DATA_DIR_NAMES
                                               for p in (root / name).rglob("*") if p.is_file())})


if __name__ == "__main__":
    main()
