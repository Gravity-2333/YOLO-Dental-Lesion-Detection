"""Batch ZIP/merged Word rendering from admission-time result snapshots only.

Admission, persistence, cleanup of failed jobs and HTTP publication are separate;
this renderer never chooses a latest revision or reads a mutable review draft.
"""
from collections import OrderedDict
from contextlib import contextmanager, ExitStack
import csv
import html
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from PIL import Image

from ..ai_defaults import SAFETY_NOTICE
from ..batch_summary import build_batch_summary
from ..batch_overview_view import batch_overview_csv_text, batch_overview_html, html_table
from ..schemas.detection import TaskItemState
from ..review_store import canonical, now
from ..result_levels import parse_confidence
from ..text_utils import csv_safe_row
from ..upload_store import safe_managed_path
from ..visualization import draw_detections_with_filter
from .asset_queries import AssetQueries
from .versioned_report import VersionedReport, STATUS_LABELS


def selected_batch(snapshots):
    """Defensive copy and scope checks; no fallback to a different target/model."""
    if not isinstance(snapshots, list) or not 1 <= len(snapshots) <= 100:
        raise ValueError("Invalid batch result count")
    values = json.loads(canonical(snapshots))
    scope = {(item["owner_id"], item["patient_id"], item["task_id"]) for item in values}
    pairs = {(item["image_id"], item["model_id"]) for item in values}
    images = {item["image_id"] for item in values}
    if len(scope) != 1 or len(pairs) != len(values) or len(images) > 50:
        raise ValueError("Mixed or duplicate batch contexts")
    for item in values:
        target = item["target"]
        if target.get("source") not in {"raw", "reviewed"}:
            raise ValueError("Explicit batch result version required")
        if not target.get("raw_version" if target["source"] == "raw" else "revision_id"):
            raise ValueError("Missing batch result version")
        if item["review_status"] not in STATUS_LABELS:
            raise ValueError("Invalid batch review status")
    return values


def overview_items(snapshots):
    grouped = OrderedDict()
    for item in snapshots:
        key = item["image_id"]
        if key not in grouped:
            # Distinct assets with the same uploaded filename remain distinct in statistics.
            image_number = item.get("task_image_number", len(grouped) + 1)
            name = f"{image_number:03d} {item['original_name']}"
            grouped[key] = dict(name=name, display_name=name, all_results=[])
        grouped[key]["all_results"].append(dict(model=item["model"]["display_name"],
                                                   detections=item["detections"]))
    return list(grouped.values())


def csv_content(rows, fields):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow(csv_safe_row({key: row.get(key, "") for key in fields}))
    return "\ufeff" + output.getvalue()


class VersionedBatchReport:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.assets = AssetQueries(self.root)

    @contextmanager
    def images(self, snapshot):
        with ExitStack() as stack:
            def load(identity):
                asset = self.assets.open(snapshot["owner_id"], identity)
                stack.callback(asset.stream.close)
                source = stack.enter_context(Image.open(asset.stream))
                image = source.convert("RGB")
                stack.callback(image.close)
                return image
            original = load(snapshot["original_asset_id"])
            model_input = load(snapshot["model_input_asset_id"]) if snapshot["model_input_asset_id"] else None
            annotated = draw_detections_with_filter(original, snapshot["detections"])
            stack.callback(annotated.close)
            yield original, model_input, annotated

    @staticmethod
    def caption(item):
        target = item["target"]
        version = target.get("revision_id") or target.get("raw_version")
        name = item["original_name"]
        if "task_image_number" in item:
            name = f"第{item['task_image_number']}张影像 · {name}"
        return f"{name} | {item['model']['display_name']} | {STATUS_LABELS[item['review_status']]} | {target['source']}:{version}"

    def render_bound(self, payload, report_id, format):
        if payload["format"] != format:
            raise ValueError("Batch format does not match admission")
        outcomes = [TaskItemState.model_validate(item).model_dump(mode="json") for item in payload["outcomes"]]
        selected = {item["image_id"] for item in payload["snapshots"]}
        states = {"succeeded": "检测成功", "partial": "部分完成", "failed": "失败",
                  "cancelled": "已取消", "interrupted": "已中断"}
        persistence = {"not_requested": "未要求保存病例", "pending": "保存尚未完成",
                       "saved": "病例已保存", "failed": "病例保存失败"}
        rows, failures = [], []
        for item in outcomes:
            label = f"第{item['ordinal'] + 1}张影像"
            state = states[item["status"]]
            refs = item["result_refs"]
            total = len(refs["models"])
            saved = sum(model["revision_id"] is not None for model in refs["models"])
            case_status = persistence[item["persistence_status"]]
            if refs["case_id"] and 0 < saved < total:
                case_status = f"{saved}/{total} 个模型已保存"
            rows.append(dict(影像=label, 检测状态=state, 病例保存=case_status,
                             本报告="含所选结果" if item["image_id"] in selected else "未含检测结果",
                             错误码=item["error_code"]))
            if item["status"] in {"failed", "cancelled", "interrupted"} and item["image_id"] not in selected:
                failures.append(f"{label}：{state}" + (f"（{item['error_code']}）" if item["error_code"] else ""))
        return self.render(payload["snapshots"], report_id, format, failures,
                           outcome_data=dict(task_status=payload["task_status"], outcomes=outcomes, rows=rows))

    def render(self, snapshots, report_id, format, failure_labels=(), *, outcome_data=None):
        values = selected_batch(snapshots)
        if format not in {"zip", "docx"} or not report_id.isalnum() or len(report_id) > 128:
            raise ValueError("Invalid batch export request")
        if not isinstance(failure_labels, (list, tuple)) or any(not isinstance(value, str) for value in failure_labels):
            raise ValueError("Invalid accepted failure labels")
        if len({item["image_id"] for item in values}) + len(failure_labels) > 50:
            raise ValueError("Batch image limit exceeded")
        manifests = [dict(VersionedReport.manifest(item), original_name=item["original_name"]) for item in values]
        if outcome_data is not None:
            # A subset or a reordered selection still refers to the original task positions.
            image_numbers = {item["image_id"]: item["ordinal"] + 1 for item in outcome_data["outcomes"] if item["image_id"]}
            for manifest in manifests:
                manifest["task_image_number"] = image_numbers[manifest["image_id"]]
        summary = build_batch_summary(overview_items(manifests), list(failure_labels))
        # Legacy summaries use zero for missing scores. Versioned exports must preserve
        # the distinction between an actual model score of zero and unscored manual boxes.
        scored_classes = {str(row["class"]) for item in values for row in item["detections"]
                          if parse_confidence(row.get("confidence")) is not None}
        for row in summary["类别统计"]:
            if row["类别"] not in scored_classes:
                row["平均置信度"] = row["最高置信度"] = ""
        if not scored_classes:
            summary["平均置信度"] = summary["最高置信度"] = ""
        summary["生成时间"] = now()
        if outcome_data is not None:
            summary["任务状态"] = outcome_data
        folder = safe_managed_path(self.root, f"reports/versioned-batches/{report_id}")
        folder.mkdir(parents=True, exist_ok=False)
        path = folder / ("report." + format)
        pending = folder / "report.pending"
        try:
            if format == "zip":
                self._zip(pending, values, manifests, summary)
            else:
                self._word(pending, values, manifests, summary)
            # Windows _commit/fsync requires a writable descriptor.
            with pending.open("r+b") as stream:
                os.fsync(stream.fileno())
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
        return path

    def _zip(self, path, values, manifests, summary):
        with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive, TemporaryDirectory(dir=path.parent) as temporary:
            outcome_data = summary.get("任务状态")
            outcome_html = ""
            if outcome_data is not None:
                fields = ["影像", "检测状态", "病例保存", "本报告", "错误码"]
                archive.writestr("任务状态.json", json.dumps(outcome_data, ensure_ascii=False, indent=2, allow_nan=False))
                archive.writestr("任务状态.csv", csv_content(outcome_data["rows"], fields))
                outcome_html = "<h2>本批全部影像状态</h2>" + html_table(outcome_data["rows"], fields, "无")
            archive.writestr("detections.json", json.dumps(dict(items=manifests, overview=summary,
                safety_notice=SAFETY_NOTICE), ensure_ascii=False, indent=2, allow_nan=False))
            archive.writestr("batch_overview.json", json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False))
            archive.writestr("批量检测总览.csv", "\ufeff" + batch_overview_csv_text(summary))
            archive.writestr("批量检测总览.html", '<!doctype html><meta charset="utf-8"><title>批量检测总览</title>'
                + f"<p>{html.escape(SAFETY_NOTICE)}</p><p>检测统计针对本报告所选结果；全部影像的检测、保存和未完成状态另列。</p>"
                + batch_overview_html(summary) + outcome_html)
            rows = [dict(image_id=item["image_id"], image_name=item["original_name"], model_id=item["model_id"],
                         task_image_number=item.get("task_image_number", ""),
                         result_source=item["target"]["source"], result_version=item["target"].get("revision_id") or item["raw_version"], **row)
                    for item in manifests for row in (item["detections"] or [{}])]
            archive.writestr("detections.csv", csv_content(rows, ["image_id", "image_name", "model_id", "result_source", "result_version",
                "box_id", "source", "class", "confidence", "x1", "y1", "x2", "y2", "task_image_number"]))
            for name, fields in (("类别统计", ["类别", "中文名称", "检测框数量", "涉及图片数", "平均置信度", "最高置信度"]),
                                 ("重点关注图片", ["排名", "图片名称", "最高类别", "最高置信度", "检测框数量", "关注等级"])):
                archive.writestr(name + ".csv", csv_content(summary.get(name, []), fields))
            archive.writestr("failed_images.txt", "\n".join(summary.get("失败图片", [])))
            archive.writestr("no_detection_images.txt", "\n".join(summary.get("无检测结果图片", [])))
            for index, (item, manifest) in enumerate(zip(values, manifests), 1):
                single = Path(temporary) / f"{index:03d}.zip"
                with self.images(item) as images:
                    VersionedReport._zip(single, manifest, *images, self.caption(manifest))
                # Generated single-result ZIP entries have fixed server-owned names.
                with ZipFile(single) as source:
                    for name in source.namelist():
                        with source.open(name) as incoming, archive.open(f"results/{index:03d}/{name}", "w") as outgoing:
                            while chunk := incoming.read(1024 * 1024):
                                outgoing.write(chunk)
                single.unlink()

    def _word(self, path, values, manifests, summary):
        from docx import Document
        from ..reporting import _add_detection_table
        from .word_report_layout import add_image, configure_document, format_detection_table, format_table
        document = Document()
        configure_document(document)
        document.add_heading("牙齿病变批量辅助识别报告", level=0)
        document.add_paragraph(SAFETY_NOTICE)
        document.add_paragraph("各模型及结果版本独立列示；模型原分数不代表人工修改后的类别可信度，人工框无模型分数。")
        outcome_data = summary.get("任务状态")
        if outcome_data is not None:
            document.add_heading("本批全部影像状态", level=1)
            document.add_paragraph("检测统计针对本报告所选结果；以下逐项列明全批检测和病例保存状态。失败、取消或中断不等于未检出病灶。")
            fields = ["影像", "检测状态", "病例保存", "本报告", "错误码"]
            table = document.add_table(rows=1, cols=len(fields))
            table.style = "Table Grid"
            for cell, field in zip(table.rows[0].cells, fields):
                cell.text = field
            for row in outcome_data["rows"]:
                for cell, field in zip(table.add_row().cells, fields):
                    cell.text = row[field]
            format_table(document, table, (1, 1, 1.5, 1.5, 1))
        document.add_heading("批量总览", level=1)
        for key in ("生成时间", "图片总数", "成功处理", "处理失败", "检测框总数", "平均置信度", "最高置信度", "涉及类别"):
            document.add_paragraph(f"{key}：{summary.get(key, '')}")
        for key, fields in (("类别统计", ["类别", "中文名称", "检测框数量", "涉及图片数", "平均置信度", "最高置信度"]),
                            ("重点关注图片", ["排名", "图片名称", "最高类别", "最高置信度", "检测框数量", "关注等级"])):
            document.add_heading(key, level=2)
            rows = summary.get(key, [])
            if not rows:
                document.add_paragraph("无")
                continue
            table = document.add_table(rows=1, cols=len(fields))
            table.style = "Table Grid"
            for cell, field in zip(table.rows[0].cells, fields):
                cell.text = field
            for row in rows:
                for cell, field in zip(table.add_row().cells, fields):
                    cell.text = str(row.get(field, ""))
            format_table(document, table, (1.5, 1, 1, 1, 1, 1) if key == "类别统计" else (.5, 2, 1, 1, 1, 1))
        for key in ("无检测结果图片", "失败图片"):
            document.add_heading(key, level=2)
            for label in summary.get(key) or ["无"]:
                document.add_paragraph(label)
        for index, (item, manifest) in enumerate(zip(values, manifests), 1):
            document.add_heading(f"所选结果 {index}", level=1)
            document.add_paragraph(self.caption(manifest))
            document.add_paragraph("全部确认：" + ("是" if item["all_confirmed"] else "否"))
            with self.images(item) as images:
                for title, image in zip(("规范原图", "实际入模图", "所选版本结果图"), images):
                    if image is not None:
                        add_image(document, title, image)
                _add_detection_table(document, item["detections"], images[0].size)
                format_detection_table(document)
            if manifest.get("advice"):
                document.add_heading("同版本建议", level=2)
                document.add_paragraph(manifest["advice"]["text"])
            document.add_heading("原始预测与版本记录", level=2)
            document.add_paragraph(json.dumps(manifest, ensure_ascii=False, allow_nan=False))
        from ..model_info import legend_markdown
        document.add_heading("图例与类别说明", level=1)
        document.add_paragraph(legend_markdown())
        document.save(path)
