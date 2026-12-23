"""Render only an accepted version snapshot; no access to mutable drafts or YOLO."""
from contextlib import ExitStack
import csv
import html
import io
import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw, PngImagePlugin

from ..ai_defaults import SAFETY_NOTICE
from ..review_store import now
from ..upload_store import safe_managed_path
from ..visualization import draw_detections_with_filter, label_font_for_image
from .asset_queries import AssetQueries


STATUS_LABELS = {"unreviewed": "未经人工复核", "confirmed": "已确认原始结果", "modified": "人工复核已修改"}


def _captioned_image(annotated, status, version_label):
    font = label_font_for_image(annotated.size)
    padding = 8
    font_size = getattr(font, "size", 16)
    caption = f"{status} | {version_label}"
    caption_width = font.getbbox(caption)[2]
    # Tiny crops still need a legible footer. Keep the image and boxes at their original coordinates.
    width = max(annotated.width, min(caption_width + 2 * padding, 14 * font_size))
    if caption_width > width - 2 * padding:
        lines = [status]
        line = ""
        for char in version_label:
            if line and font.getbbox(line + char)[2] > width - 2 * padding:
                lines.append(line)
                line = ""
            line += char
        lines.append(line)
        caption = "\n".join(lines)
    spacing = max(4, font_size // 4)
    left, top, right, bottom = ImageDraw.Draw(annotated).multiline_textbbox(
        (0, 0), caption, font=font, spacing=spacing)
    result = Image.new("RGB", (max(width, right - left + 2 * padding),
                               annotated.height + bottom - top + 2 * padding), "white")
    result.paste(annotated, (0, 0))
    ImageDraw.Draw(result).multiline_text((padding - left, annotated.height + padding - top),
                                         caption, font=font, spacing=spacing, fill="black")
    return result


class VersionedReport:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.assets = AssetQueries(root)

    @staticmethod
    def manifest(snapshot):
        result = {key: snapshot[key] for key in ("patient_id", "task_id", "image_id", "model_id", "model", "target",
                "raw_version", "raw", "boxes", "detections", "review_status", "all_confirmed", "original_asset_id", "model_input_asset_id")}
        if snapshot.get("advice") is not None:
            result["advice"] = snapshot["advice"]
        return result

    def render(self, snapshot, report_id, format):
        if format not in {"zip", "docx", "png"}:
            raise ValueError("Unsupported report format")
        # IDs originate in server-side admission. No client path or model path is rendered.
        if not report_id.isalnum() or len(report_id) > 128:
            raise ValueError("Invalid report identity")
        folder = safe_managed_path(self.root, f"reports/versioned/{report_id}")
        folder.mkdir(parents=True, exist_ok=False)
        path = folder / ("report." + format)
        pending = folder / "report.tmp"
        manifest = self.manifest(snapshot)
        manifest.update(created_at=now(), safety_notice=SAFETY_NOTICE)
        with ExitStack() as stack:
            stack.callback(pending.unlink, missing_ok=True)
            def load(asset_id):
                asset = self.assets.open(snapshot["owner_id"], asset_id)
                stack.callback(asset.stream.close)
                source = stack.enter_context(Image.open(asset.stream))
                image = source.convert("RGB")
                stack.callback(image.close)
                return image
            original = load(snapshot["original_asset_id"])
            model_input = load(snapshot["model_input_asset_id"]) if snapshot["model_input_asset_id"] else None
            annotated = draw_detections_with_filter(original, snapshot["detections"])
            stack.callback(annotated.close)
            status = STATUS_LABELS[snapshot["review_status"]]
            version = snapshot["target"].get("revision_id") or snapshot["raw_version"]
            version_label = f"{snapshot['target']['source']}:{version}"
            if format == "png":
                with _captioned_image(annotated, status, version_label) as result:
                    metadata = PngImagePlugin.PngInfo()
                    metadata.add_text("dental_result_source", json.dumps(manifest, ensure_ascii=False, allow_nan=False))
                    result.save(pending, format="PNG", pnginfo=metadata)
            elif format == "zip":
                self._zip(pending, manifest, original, model_input, annotated, f"{status} | {version_label}")
            else:
                self._word(pending, manifest, original, model_input, annotated, f"{status} | {version_label}")
            with pending.open("r+b") as stream:
                os.fsync(stream.fileno())
            pending.replace(path)
        return path

    @staticmethod
    def _zip(path, manifest, original, model_input, annotated, caption):
        fields = ["box_id", "source", "class", "confidence", "x1", "y1", "x2", "y2"]
        csv_text = io.StringIO(newline="")
        writer = csv.DictWriter(csv_text, fieldnames=fields)
        writer.writeheader()
        writer.writerows(manifest["detections"])
        with ZipFile(path, "x", compression=ZIP_DEFLATED) as archive:
            archive.writestr("result.json", json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False))
            archive.writestr("detections.csv", "\ufeff" + csv_text.getvalue())
            archive.writestr("summary.txt", caption + "\n原模型分数不代表人工修改后的类别分数；人工框无模型置信度。\n" + SAFETY_NOTICE)
            if manifest.get("advice"):
                archive.writestr("suggestion.txt", manifest["advice"]["text"])
            cells = "".join("<tr>" + "".join(f"<td>{html.escape(str(row.get(field) if row.get(field) is not None else ''))}</td>" for field in fields) + "</tr>" for row in manifest["detections"])
            archive.writestr("report.html", '<!doctype html><meta charset="utf-8"><title>影像辅助识别报告</title>'
                             + f"<h1>{html.escape(caption)}</h1><p>{html.escape(SAFETY_NOTICE)}</p>"
                             + (f'<h2>同版本建议</h2><pre>{html.escape(manifest["advice"]["text"])}</pre>' if manifest.get("advice") else "")
                             + '<img src="annotated.png" alt="所选版本结果图"><table><tr>'
                             + "".join(f"<th>{field}</th>" for field in fields) + "</tr>" + cells + "</table>")
            for name, image in (("original", original), ("model_input", model_input), ("annotated", annotated)):
                if image is not None:
                    buffer = io.BytesIO()
                    image.save(buffer, format="PNG")
                    archive.writestr(name + ".png", buffer.getvalue())

    @staticmethod
    def _word(path, manifest, original, model_input, annotated, caption):
        from docx import Document
        from ..reporting import _add_detection_table
        from .word_report_layout import add_image, configure_document, format_detection_table
        document = Document()
        configure_document(document)
        document.add_heading("牙齿病变区域辅助识别报告", level=0)
        document.add_paragraph(SAFETY_NOTICE)
        document.add_paragraph(caption)
        document.add_paragraph("全部确认：" + ("是" if manifest["all_confirmed"] else "否"))
        document.add_paragraph("模型：" + manifest["model"]["display_name"])
        document.add_paragraph("原模型分数不代表人工修改后的类别分数；人工框无模型置信度。")
        if manifest.get("advice"):
            document.add_heading("同版本建议", level=1)
            document.add_paragraph(manifest["advice"]["text"])
        for title, image in (("规范原图", original), ("实际入模图", model_input), ("所选版本结果图", annotated)):
            if image is not None:
                add_image(document, title, image)
        _add_detection_table(document, manifest["detections"], original.size)
        format_detection_table(document)
        document.add_heading("原始预测与版本记录", level=1)
        document.add_paragraph(json.dumps(manifest, ensure_ascii=False, allow_nan=False))
        document.save(path)
