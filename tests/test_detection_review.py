from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from PIL import Image
from docx import Document

import app
from src.dental_detection.ai_detection_context import build_detection_text_context
from src.dental_detection.case_snapshot import load_case_snapshot
from src.dental_detection.case_store import export_case_report, load_case_record
from src.dental_detection.detection_review import apply_review, prepare_review, review_token
from src.dental_detection.personal_workspace import PERSONAL_PATIENT_ID, record_completed_detection
from src.dental_detection.ui_review_page import build_review_page
from src.dental_detection.ui_events.review import bind_review_events
from src.dental_detection.record_formatters import case_record_detail_html


def model_fixture(name="model-a"):
    image = Image.new("RGB", (400, 200), "#666666")
    records = [{"class": name, "confidence": score, "x1": 30 + i * 100, "y1": 80,
                "x2": 65 + i * 100, "y2": 120}
               for i, (name, score) in enumerate((("Caries", 0.9), ("Impacted", 0.7), ("Caries", 0.5)))]
    result = prepare_review(dict(model=name, model_path="", original=image, model_input=image, detections=records))
    result["annotated"] = app.draw_detections_with_filter(image, result["detections"])
    result["full_annotated"] = result["annotated"]
    result["table"] = app._table_from_records(result["detections"])
    return result


class ReviewCoreTests(unittest.TestCase):
    def test_review_context_switch_clears_only_stale_feedback(self):
        context, handlers = MagicMock(), MagicMock()
        context.chat_suggestion_buttons = []
        bind_review_events(context, handlers)
        resets = [call.kwargs for call in handlers.gr.on.call_args_list
                  if call.kwargs.get("outputs") is context.review.feedback]
        self.assertEqual(len(resets), 1)
        resets[0]["fn"]()
        handlers.gr.update.assert_called_once_with(value="", visible=False)
        self.assertFalse(resets[0]["queue"])
        self.assertIn(context.review_tab.select, resets[0]["triggers"])
        self.assertIn(context.review.model_select.input, resets[0]["triggers"])
        self.assertNotIn(context.batch_state.change, resets[0]["triggers"])

    def test_review_components_construct_with_installed_gradio(self):
        with app.gr.Blocks():
            components = build_review_page()
        self.assertEqual(components.image.buttons, ["fullscreen"])
        self.assertFalse(components.feedback.visible)
        self.assertEqual(components.box_select.preprocess("box-stale"), "box-stale")

    def test_initialization_preserves_exact_raw_records_without_shared_references(self):
        raw = [{"class": "Caries", "confidence": 0.913729, "x1": 1, "y1": 2, "x2": 10, "y2": 12}]
        result = prepare_review({"detections": raw})
        self.assertEqual(result["raw_detections"], raw)
        self.assertNotIn("review_id", raw[0])
        result["raw_detections"][0]["class"] = "changed"
        self.assertEqual(raw[0]["class"], "Caries")

    def test_edit_exclude_and_restore_keep_stable_identity_and_original_scores(self):
        initial = model_fixture()
        raw = deepcopy(initial["raw_detections"])
        modified = apply_review(initial, "edit", "box-1", "Periapical Lesion", True)
        modified = apply_review(modified, "edit", "box-2", "Impacted", False)
        self.assertEqual([r["review_id"] for r in modified["detections"]], ["box-1", "box-3"])
        self.assertEqual(modified["detections"][0]["confidence"], 0.9)
        self.assertEqual(modified["raw_detections"], raw)
        self.assertEqual(initial["review_status"], "unreviewed")
        restored = apply_review(modified, "restore")
        self.assertEqual(restored["review_status"], "unreviewed")
        self.assertEqual(len(restored["detections"]), 3)
        self.assertEqual(restored["detections"][0]["class"], "Caries")
        self.assertEqual(len(restored["review_history"]), 3)

    def test_exclusion_can_be_undone_without_losing_changed_category(self):
        result = apply_review(model_fixture(), "edit", "box-1", "Impacted", False)
        result = apply_review(result, "edit", "box-1", "Impacted", True)
        self.assertEqual(result["detections"][0]["class"], "Impacted")

    def test_all_excluded_stays_empty_when_prepared_again(self):
        result = model_fixture()
        for key in result["review_decisions"]:
            result = apply_review(result, "edit", key, "Caries", False)
        self.assertEqual(prepare_review(result)["detections"], [])
        self.assertEqual(len(result["raw_detections"]), 3)

    def test_confirm_empty_and_modified_results(self):
        empty = apply_review({"detections": []}, "confirm")
        self.assertEqual(empty["review_status"], "confirmed")
        modified = apply_review(model_fixture(), "edit", "box-1", "Impacted", True)
        confirmed = apply_review(modified, "confirm")
        self.assertEqual(confirmed["review_status"], "modified")
        self.assertTrue(confirmed["review_confirmed"])
        edited = apply_review(confirmed, "edit", "box-1", "Caries", True)
        self.assertFalse(edited["review_confirmed"])

    def test_noop_and_invalid_edits_do_not_mutate_state(self):
        result = model_fixture()
        self.assertEqual(apply_review(result, "edit", "box-1", "Caries", True)["review_revision"], 0)
        for key, category in (("box-9", "Caries"), ("box-1", "unsupported")):
            with self.assertRaises(ValueError):
                apply_review(result, "edit", key, category)
        self.assertEqual(result["review_revision"], 0)

    def test_case_badge_handles_partial_review_and_legacy_malformed_model_field(self):
        models = [apply_review(model_fixture(), "confirm"), model_fixture("model-b")]
        html = case_record_detail_html({"parameters": {}, "model_results": models})
        self.assertIn("部分模型已复核", html)
        self.assertIn("已确认原始结果", html)
        self.assertIn("未经人工复核", html)
        for malformed in (None, "legacy", [None, "legacy"]):
            html = case_record_detail_html({"parameters": {}, "model_results": malformed})
            self.assertIn("未经人工复核", html)


class ReviewWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        task = record_completed_detection(self.root, PERSONAL_PATIENT_ID, "model-a", parameters={}, result_summary={})
        models = [model_fixture(), model_fixture("model-b")]
        self.state = [{"name": "fixture.png", "patient_id": PERSONAL_PATIENT_ID, "task_id": task.id,
                       "result": models[0], "all_results": models, "summary": {}, "advice": "old AI advice",
                       "suggestion_type": "ai", "quality_text": "质量正常", "view_cache": {"stale": True},
                       "word_report_path": "old.docx", "report_asset_ids": {"docx": "old"}}]

    def act(self, action="edit", index=0, box="box-1", category="Impacted", included=True):
        item = self.state[0]
        token = review_token(item, item["all_results"][index], index)
        with patch.object(app, "run_inference", side_effect=AssertionError("must not infer")), \
             patch.object(app, "chat_completion", side_effect=AssertionError("must not call remote AI")):
            output = app._apply_detection_review(action, self.state, "fixture.png", str(index), box,
                                                 PERSONAL_PATIENT_ID, token, category, included, True)
        values = dict(zip(app.COMMON_OUTPUT_KEYS, output))
        self.state = values["batch_state"]
        return values

    def test_model_b_review_does_not_change_model_a_and_invalidates_old_exports(self):
        a = deepcopy(self.state[0]["all_results"][0]["detections"])
        values = self.act(index=1, included=False)
        self.assertEqual(self.state[0]["all_results"][0]["detections"], a)
        self.assertEqual(len(self.state[0]["all_results"][1]["detections"]), 2)
        self.assertIs(self.state[0]["result"], self.state[0]["all_results"][0])
        self.assertNotIn("word_report_path", self.state[0])
        self.assertNotIn("report_asset_ids", self.state[0])
        self.assertNotIn("stale", self.state[0]["view_cache"])
        self.assertEqual(values["word_report_path"], "")
        self.assertEqual(values["batch_export_path"], "")
        self.assertNotIn("old AI advice", values["advice"])

    def test_zero_boxes_sync_image_table_context_and_summary(self):
        for index in (0, 1):
            for box in ("box-1", "box-2", "box-3"):
                self.act(index=index, box=box, included=False)
        values = self.act(action="confirm")
        item = self.state[0]
        self.assertEqual(item["result"]["annotated"].tobytes(), item["result"]["model_input"].tobytes())
        self.assertEqual(build_detection_text_context(self.state, "fixture.png").detection_count, 0)
        self.assertEqual(values["summary"]["value"]["模型结果"][0]["检测数量"], 0)
        self.assertIn("暂无检测结果", values["detection_table"].iloc[0]["class"])
        self.assertEqual(len(app._item_results(item)), 2)

    def test_stale_action_or_patient_change_is_rejected(self):
        old = self.state[0]
        token = review_token(old, old["result"], 0)
        self.act()
        for patient in (PERSONAL_PATIENT_ID, "another-patient"):
            with self.assertRaises(app.gr.Error):
                app.edit_detection_review(self.state, "fixture.png", "0", "box-1", patient, token, "Caries", True, True)

    def test_refresh_empty_and_selected_excluded_box(self):
        output = app.refresh_review_page([], None, None, None, PERSONAL_PATIENT_ID)
        self.assertEqual(len(output), 14)
        self.assertFalse(output[-2]["interactive"])
        self.act(included=False)
        output = app.refresh_review_page(self.state, "fixture.png", "0", "box-1", PERSONAL_PATIENT_ID)
        self.assertEqual(output[3]["value"], "box-1")
        self.assertFalse(output[5]["value"])
        self.assertIn("已排除", output[7])
        # A previous model's box ID must be clamped when the new model has fewer boxes.
        self.state[0]["all_results"][1] = model_fixture("small-model")
        self.state[0]["all_results"][1]["raw_detections"] = self.state[0]["all_results"][1]["raw_detections"][:1]
        self.state[0]["all_results"][1]["review_decisions"] = {"box-1": {"class": "Caries", "included": True}}
        output = app.refresh_review_page(self.state, "fixture.png", "1", "box-2", PERSONAL_PATIENT_ID)
        self.assertEqual(output[3]["value"], "box-1")

    def test_save_restart_restore_and_restore_original_without_new_inference(self):
        original = deepcopy(self.state[0]["result"]["raw_detections"])
        self.act(category="Periapical Lesion")
        self.act(box="box-2", included=False)
        saved = app.save_case_record(self.state, "fixture.png", "REVIEW-001", "", self.root, PERSONAL_PATIENT_ID)
        disk = load_case_record(self.root, saved[1]["value"], PERSONAL_PATIENT_ID)
        restored = load_case_snapshot(self.root, disk, PERSONAL_PATIENT_ID)
        self.assertEqual(restored["result"]["raw_detections"], original)
        self.assertEqual(len(restored["result"]["detections"]), 2)
        self.assertEqual(restored["result"]["review_status"], "modified")
        self.assertEqual(len(restored["result"]["review_history"]), 2)
        self.state = [restored]
        self.act(action="restore")
        self.assertEqual(self.state[0]["result"]["raw_detections"], original)
        self.assertEqual(len(self.state[0]["result"]["detections"]), 3)

    def test_confirm_requires_new_snapshot_even_when_detections_unchanged(self):
        first = app.save_case_record(self.state, "fixture.png", "case", "", self.root, PERSONAL_PATIENT_ID)
        self.act(action="confirm")
        second = app.save_case_record(self.state, "fixture.png", "case", "", self.root, PERSONAL_PATIENT_ID)
        self.assertNotEqual(first[1]["value"], second[1]["value"])

    def test_reports_and_ai_context_share_reviewed_data_and_preserve_raw_appendix(self):
        self.act(category="Periapical Lesion")
        self.act(box="box-2", included=False)
        context = json.loads(build_detection_text_context(self.state, "fixture.png").prompt_text)
        self.assertEqual(context["模型结果"][0]["检测框"][0]["类别"], "根尖周病变")
        self.assertEqual(context["模型结果"][0]["复核状态"], "人工复核已修改")
        zip_output = app.export_single_report(self.state, "fixture.png", self.root)
        with ZipFile(zip_output[1]) as archive:
            data = json.loads(archive.read("detections.json"))
            self.assertEqual(len(data["models"][0]["detections"]), 2)
            self.assertEqual(len(data["models"][0]["raw_detections"]), 3)
            self.assertIn("人工复核已修改", archive.read("report.html").decode())
        word = app.export_word_report(self.state, "fixture.png", self.root)
        document = Document(word[1])
        text = "\n".join(p.text for p in document.paragraphs)
        self.assertIn("人工复核已修改", text)
        self.assertIn("模型原始结果与复核记录", text)
        self.assertIn("box-2", text)
        saved = app.save_case_record(self.state, "fixture.png", "case", "", self.root, PERSONAL_PATIENT_ID)
        report = export_case_report(self.root, saved[1]["value"], PERSONAL_PATIENT_ID)
        self.assertIn("人工复核已修改", "\n".join(p.text for p in Document(report).paragraphs))

    def test_batch_item_isolation_and_overview_update(self):
        other = deepcopy(self.state[0])
        other["name"] = "other.png"
        self.state.append(other)
        values = self.act(included=False)
        self.assertEqual(len(self.state[1]["result"]["detections"]), 3)
        self.assertIn("11", values["batch_overview"])
        self.assertTrue(values["batch_export_button"]["interactive"])

    def test_review_image_switch_updates_workbench_without_inference(self):
        other = deepcopy(self.state[0])
        other.update(name="other.png", advice="other suggestion")
        self.state.append(other)
        values = dict(zip(app.COMMON_OUTPUT_KEYS, app.select_review_image("other.png", self.state, True)))
        self.assertEqual(values["advice"], "other suggestion")
        self.assertEqual(values["batch_select"]["value"], "other.png")
        self.assertEqual(values["detection_table"].shape[0], 3)

    def test_single_image_batch_keeps_batch_export_controls_after_review(self):
        self.state[0]["display_name"] = "001 - fixture.png"
        values = self.act(included=False)
        self.assertTrue(values["batch_export_button"]["interactive"])
        self.assertTrue(values["batch_word_button"]["interactive"])
        self.assertIn("001 - fixture.png", values["batch_overview"])


if __name__ == "__main__":
    unittest.main()
