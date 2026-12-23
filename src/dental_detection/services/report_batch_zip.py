"""Existing build_batch_zip file format and payload cleanup."""
from datetime import datetime
import json
from pathlib import Path
from typing import Any
from ..ai_defaults import SAFETY_NOTICE
from ..batch_summary import build_batch_summary
from ..batch_overview_view import batch_overview_csv_text, batch_overview_html
from ..detection_records import clean_detection_records as _clean_detection_records
from ..detection_review import prepare_review, review_metadata, review_report_lines, review_history_lines
from ..result_items import item_model_results as _item_results, model_result_name, model_result_path, model_result_detections, iter_model_result_items
from ..text_utils import json_safe_value, text_value
from ..ui_constants import DETECTION_TABLE_COLUMNS, MODEL_MODE_SINGLE
from ..exporters import (safe_export_stem as _safe_stem, write_text_file as _write_text,
    ensure_export_dir, write_csv_file, write_json_file, write_html_file,
    create_zip_from_directory, cleanup_payload_dir, remove_empty_export_root)
from .errors import ServiceError
from .report_support import (_first_present, _report_annotated_image, _item_display_name,
    _unique_report_paths, _unique_batch_export_paths, _summary_model_name, _summary_lines,
    _html_escape, _model_result_images_html, _model_detections_html)


def build_batch_zip(batch_state: list[dict[str, Any]], storage_dir: str):
    from ..visualization import save_png_image
    from ..model_info import legend_html
    if not batch_state:
        raise ServiceError("请先完成批量检测，再导出结果。")

    batch_errors = batch_state[0].get("batch_errors", []) if batch_state else []
    if not isinstance(batch_errors, list):
        batch_errors = []
    batch_overview = build_batch_summary(batch_state, batch_errors)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    export_root, zip_path = _unique_batch_export_paths(storage_dir, stamp)
    ensure_export_dir(export_root)
    work_dir = export_root / "payload"
    images_dir = work_dir / "images"
    suggestions_dir = work_dir / "suggestions"
    ensure_export_dir(images_dir)
    ensure_export_dir(suggestions_dir)

    first_summary = batch_state[0].get("summary", {})
    first_summary = first_summary if isinstance(first_summary, dict) else {}
    first_model_results = list(iter_model_result_items(first_summary.get("模型结果"))) if isinstance(first_summary, dict) else []
    model_names = [
        model_result_name(item, "")
        for item in first_model_results
        if model_result_name(item, "")
    ]
    if not model_names and batch_state:
        model_names = [
            model_result_name(result, "")
            for result in _item_results(batch_state[0])
            if model_result_name(result, "")
        ]
    export_info = {
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "image_count": batch_overview.get("图片总数", len(batch_state)),
        "success_count": batch_overview.get("成功处理", len(batch_state)),
        "failed_count": batch_overview.get("处理失败", 0),
        "use_clahe": bool(first_summary.get("CLAHE增强", False)),
        "conf": first_summary.get("conf", "unknown"),
        "iou": first_summary.get("iou", "unknown"),
        "model": model_names[0] if model_names else first_summary.get("模型", "unknown"),
        "models": model_names or [first_summary.get("模型", "unknown")],
        "model_mode": first_summary.get("模型模式", MODEL_MODE_SINGLE),
    }
    try:
        csv_rows: list[dict[str, Any]] = []
        json_items = []

        for index, item in enumerate(batch_state, start=1):
            name = item.get("name") or item.get("image_name") or f"image_{index:03d}.png"
            display_name = _item_display_name(item, str(name))
            stem = f"{index:03d}_{_safe_stem(name)}"
            result = item.get("result") or item
            all_results = _item_results(item)
            primary_detections = _clean_detection_records(model_result_detections(result))
            suggestion_type = item.get("suggestion_type", "default")
            advice = item.get("advice") or item.get("suggestion") or ""

            original_image = _first_present(result.get("original"), result.get("original_image"))
            input_image = _first_present(result.get("model_input"), result.get("input_image"))
            annotated_image = _first_present(_report_annotated_image(result), result.get("result_image"))
            if original_image is None or input_image is None or annotated_image is None:
                raise ServiceError(f"{name} 的批量结果不完整，无法导出图片。")

            save_png_image(original_image, images_dir / f"{stem}_original.png")
            save_png_image(input_image, images_dir / f"{stem}_input.png")
            save_png_image(annotated_image, images_dir / f"{stem}_result.png")
            _write_text(suggestions_dir / f"{stem}.txt", advice)

            model_json_items = []
            for model_index, model_result in enumerate(all_results, start=1):
                model_name = model_result_name(model_result, text_value(item.get("model"), "unknown"))
                detections = _clean_detection_records(model_result_detections(model_result))
                model_image_files = {}
                model_annotated = _report_annotated_image(model_result)
                if model_annotated is not None:
                    model_result_file = f"images/{stem}_model_{model_index:02d}_{_safe_stem(model_name)}_result.png"
                    save_png_image(model_annotated, work_dir / model_result_file)
                    model_image_files["result"] = model_result_file
                model_json_items.append(
                    {
                        "model": model_name,
                        "model_path": model_result_path(model_result),
                        "detections": detections,
                        **review_metadata(model_result),
                        "image_files": model_image_files,
                    }
                )
                if detections:
                    for det in detections:
                        csv_rows.append(
                            {
                                "image_name": name,
                                "display_name": display_name,
                                "model": model_name,
                                **{key: det.get(key, "") for key in DETECTION_TABLE_COLUMNS},
                                "suggestion_type": suggestion_type,
                            }
                        )
                else:
                    csv_rows.append(
                        {
                            "image_name": name,
                            "display_name": display_name,
                            "model": model_name,
                            **{key: "" for key in DETECTION_TABLE_COLUMNS},
                            "suggestion_type": suggestion_type,
                        }
                    )

            json_items.append(
                {
                    "image_name": name,
                    "display_name": display_name,
                    "model": model_result_name(result, text_value(item.get("model"), "unknown")),
                    "models": model_json_items,
                    "suggestion_type": suggestion_type,
                    "suggestion": advice,
                    "quality_text": item.get("quality_text", ""),
                    "quality_level": item.get("quality_level", ""),
                    "detections": primary_detections,
                    "image_files": {
                        "original": f"images/{stem}_original.png",
                        "input": f"images/{stem}_input.png",
                        "result": f"images/{stem}_result.png",
                    },
                }
            )

        write_csv_file(
            work_dir / "detections.csv",
            ["image_name", "display_name", "model", *DETECTION_TABLE_COLUMNS, "suggestion_type"],
            csv_rows,
        )

        write_json_file(
            work_dir / "detections.json",
            {"export": export_info, "overview": batch_overview, "items": json_items},
        )
        write_json_file(
            work_dir / "batch_overview.json",
            batch_overview,
        )
        write_json_file(
            work_dir / "批量检测总览.json",
            batch_overview,
        )
        _write_text(
            work_dir / "批量检测总览.csv",
            batch_overview_csv_text(batch_overview),
            encoding="utf-8-sig",
        )
        write_html_file(
            work_dir / "批量检测总览.html",
            f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>批量检测总览</title>
  <style>
    body {{ font-family: "Microsoft YaHei", Arial, sans-serif; margin: 28px; color: #172033; }}
    .overview-stats {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}
    .overview-stat {{ border: 1px solid #d7dde8; padding: 10px; border-radius: 6px; }}
    .overview-stat span {{ display: block; color: #5d6b82; font-size: 13px; }}
    .overview-stat strong {{ display: block; font-size: 20px; margin-top: 4px; }}
    table {{ border-collapse: collapse; width: 100%; margin: 12px 0 20px; }}
    th, td {{ border: 1px solid #d7dde8; padding: 8px; text-align: left; }}
    th {{ background: #eff4fb; }}
    .result-legend {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 12px 0 22px; }}
    .legend-item {{ border: 1px solid #d7dde8; border-radius: 6px; padding: 10px; }}
    .legend-swatch {{ display: inline-block; width: 12px; height: 12px; border-radius: 999px; margin-right: 6px; vertical-align: middle; }}
    .legend-item strong {{ margin-right: 6px; }}
    .legend-item span:last-child {{ display: block; color: #5d6b82; font-size: 13px; margin-top: 4px; line-height: 1.5; }}
  </style>
</head>
<body>
  <h1>批量检测总览</h1>
  <h2>图例与类别说明</h2>
  {legend_html()}
  {batch_overview_html(batch_overview)}
</body>
</html>
""",
        )
        write_csv_file(
            work_dir / "class_stats.csv",
            ["类别", "中文名称", "检测框数量", "涉及图片数", "平均置信度", "最高置信度"],
            batch_overview.get("类别统计", []),
        )
        write_csv_file(
            work_dir / "focus_images.csv",
            ["排名", "图片名称", "最高类别", "原始类别", "最高置信度", "检测框数量", "关注等级"],
            batch_overview.get("重点关注图片", []),
        )
        _write_text(
            work_dir / "failed_images.txt",
            "\n".join(str(item) for item in batch_overview.get("失败图片", [])) + "\n",
        )
        _write_text(
            work_dir / "no_detection_images.txt",
            "\n".join(str(item) for item in batch_overview.get("无检测结果图片", [])) + "\n",
        )
        _write_text(
            work_dir / "poor_quality_images.txt",
            "\n".join(str(item) for item in batch_overview.get("质量较差图片", [])) + "\n",
        )
        _write_text(
            work_dir / "summary.txt",
            "\n".join(_summary_lines(batch_state, export_info)) + "\n",
        )

        create_zip_from_directory(zip_path, work_dir)
    finally:
        try:
            cleanup_payload_dir(work_dir)
        except OSError:
            pass  # 清理失败不掩盖导出成功
        try:
            remove_empty_export_root(export_root, zip_path)
        except OSError:
            pass
    return zip_path
