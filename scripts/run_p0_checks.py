"""Run only the reviewed P0 backup scenarios, isolated from personal data."""
from pathlib import Path
import os
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CASES = {
    "BI01": "test_restore_preserves_pixels_review_counts_and_relative_report_keys_without_changing_source",
    "BI02": "test_corrupted_file_is_rejected_before_safety_backup_or_target_publish",
    "BI03": "test_config_publish_failure_keeps_original_config_and_removes_new_target",
    "BI04": "test_database_v1_migrates_only_the_restored_copy",
    "BI05": "test_shared_barrier_blocks_writes_until_consistent_backup_is_published",
    # These historical methods contain 6 and 2 independent negative scenarios.
    "BI15": "test_path_traversal_reserved_names_absolute_paths_and_case_collisions_are_rejected",
    "BI16": "test_duplicate_members_and_symlinks_are_rejected",
    "BI17": "test_case_snapshot.CaseSnapshotTests.test_manifest_write_failure_rolls_back_database_and_files",
    "BI18": "test_case_snapshot.CaseSnapshotTests.test_commit_failure_removes_published_manifest_and_rolls_back_assets",
    "BI19": "test_backup_capacity.BackupCapacityTests.test_insufficient_space_rejects_before_snapshot_and_leaves_source_unchanged",
    # Two independent rejected writes in each historical method.
    "BI20": "test_case_snapshot.CaseSnapshotTests.test_ui_save_rejects_missing_task_and_different_selected_patient",
    "BI21": "test_detection_review.ReviewWorkflowTests.test_stale_action_or_patient_change_is_rejected",
    "UL01": "test_detection_review.ReviewCoreTests.test_initialization_preserves_exact_raw_records_without_shared_references",
    "UL02": "test_case_snapshot.CaseSnapshotTests.test_legacy_case_stays_readable_and_does_not_claim_recoverability",
}


def main():
    selected = sys.argv[1:]
    if not selected or len(set(selected)) != len(selected) or any(key not in CASES for key in selected):
        raise SystemExit("Specify unique scenario IDs: " + " ".join(CASES))
    sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
    output = ROOT / "artifacts" / "P0-02"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="isolated-", dir=output) as temporary:
        isolated = Path(temporary)
        original_connect = socket.socket.connect

        def local_connect(sock, address):
            if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1", "localhost"):
                return original_connect(sock, address)
            raise RuntimeError("P0 checks prohibit external network connections")

        environment = {
            "TEMP": temporary, "TMP": temporary,
            "GRADIO_ANALYTICS_ENABLED": "False",
            "YOLO_CONFIG_DIR": str(isolated / "ultralytics"),
            "MPLCONFIGDIR": str(isolated / "matplotlib"),
            "GRADIO_TEMP_DIR": str(isolated / "gradio"),
        }
        # Apply before importing app: settings_store resolves Path.home at import time.
        with patch.dict(os.environ, environment), patch.object(tempfile, "tempdir", temporary), \
                patch.object(Path, "home", return_value=isolated), \
                patch.object(socket.socket, "connect", local_connect):
            names = [CASES[key] if "." in CASES[key] else
                     "test_workspace_backup.WorkspaceBackupTests." + CASES[key] for key in selected]
            suite = unittest.defaultTestLoader.loadTestsFromNames(names)
            log_path = output / ("selected-" + "-".join(selected) + ".txt")
            with log_path.open("w", encoding="utf-8") as log:
                log.write("Selected IDs: " + ", ".join(selected) + "\n")
                result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
            print(log_path.read_text(encoding="utf-8"))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
