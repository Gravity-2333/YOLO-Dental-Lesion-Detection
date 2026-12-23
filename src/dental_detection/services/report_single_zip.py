"""Existing build_single_zip file format and payload cleanup."""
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


def build_single_zip(item: dict[str, Any], storage_dir: str):
    from ..visualization import save_png_image
    from ..model_info import legend_html
    result = item.get("result") or item
    all_results = _item_results(item)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_root, zip_path = _unique_report_paths(storage_dir, stamp)
    ensure_export_dir(report_root)
    work_dir = report_root / "payload"
    images_dir = work_dir / "images"
    ensure_export_dir(images_dir)

    name = item.get("name") or item.get("image_name") or "当前单图"
    display_name = _item_display_name(item, str(name))
    stem = _safe_stem(name)
    advice = item.get("advice") or ""
    detections = _clean_detection_records(model_result_detections(result))
    model_items = []
    raw_summary = item.get("summary", {})
    summary_data = json_safe_value(raw_summary if isinstance(raw_summary, dict) else {})
    # 优先取 result 顶层 model，其次从摘要中的有效模型项回填。
    model_name = model_result_name(result, "")
    if not model_name:
        model_name = _summary_model_name(summary_data)
    if not model_name:
        model_name = "unknown"
    model_names = []
    for model_result in all_results:
        model_display_name = model_result_name(model_result, "")
        if model_display_name and model_display_name not in model_names:
            model_names.append(model_display_name)
    if not model_names:
        model_names = [model_name]

    export_info = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "image_name": str(name),
        "display_name": display_name,
        "model": json_safe_value(model_name),
        "models": json_safe_value(model_names),
        "suggestion_type": text_value(item.get("suggestion_type", "default"), "default"),
        "safety_notice": SAFETY_NOTICE,
    }
    try:
        image_files = {
            "original": f"images/{stem}_original.png",
            "input": f"images/{stem}_input.png",
            "result": f"images/{stem}_result.png",
        }
        # None 检查：与批量导出保持一致，防止缺少图片时 AttributeError
        original_img = result.get("original")
        input_img = result.get("model_input")
        annotated_img = _report_annotated_image(result)
        if original_img is None or input_img is None or annotated_img is None:
            raise ServiceError(f"{name} 的结果不完整（缺少图片数据），无法导出报告。")
        save_png_image(original_img, work_dir / image_files["original"])
        save_png_image(input_img, work_dir / image_files["input"])
        save_png_image(annotated_img, work_dir / image_files["result"])
        for model_index, model_result in enumerate(all_results, start=1):
            model = model_result_name(model_result)
            model_detections = _clean_detection_records(model_result_detections(model_result))
            model_image_files = {}
            model_annotated = _report_annotated_image(model_result)
            if model_annotated is not None:
                model_result_file = f"images/{stem}_model_{model_index:02d}_{_safe_stem(model)}_result.png"
                save_png_image(model_annotated, work_dir / model_result_file)
                model_image_files["result"] = model_result_file
            model_items.append(
                {
                    "model": model,
                    "model_path": model_result_path(model_result),
                    "detections": model_detections,
                    **review_metadata(model_result),
                    "image_files": model_image_files,
                }
            )
        total_detections = sum(len(model_item["detections"]) for model_item in model_items)

        single_csv_rows: list[dict[str, Any]] = []
        for model_item in model_items:
            model = model_item["model"]
            model_detections = model_item["detections"]
            if model_detections:
                for det in model_detections:
                    single_csv_rows.append({"model": model, **{key: det.get(key, "") for key in DETECTION_TABLE_COLUMNS}})
            else:
                single_csv_rows.append({"model": model, **{key: "" for key in DETECTION_TABLE_COLUMNS}})
        write_csv_file(work_dir / "detections.csv", ["model", *DETECTION_TABLE_COLUMNS], single_csv_rows)

        write_json_file(
            work_dir / "detections.json",
            {
                    "report": export_info,
                    "summary": summary_data,
                    "models": model_items,
                    "detections": detections,
                    "image_files": image_files,
            },
        )
        _write_text(work_dir / "suggestion.txt", advice)
        _write_text(
            work_dir / "summary.txt",
            "\n".join(
                [
                    "YOLO Dental Lesion Detection Single Report",
                    f"生成时间: {export_info['created_at']}",
                    f"图片名称: {name}",
                    f"列表显示名: {display_name}",
                    f"模型: {export_info['model']}",
                    f"使用模型: {'、'.join(model_names)}",
                    f"模型结果组数: {len(model_items)}",
                    f"建议类型: {export_info['suggestion_type']}",
                    f"主模型检测框数量: {len(detections)}",
                    f"全部模型检测框数量: {total_detections}",
                    f"安全声明: {SAFETY_NOTICE}",
                ]
            )
            + "\n",
        )
        html = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>牙齿病变辅助检测报告</title>
  <style>
    body {{ font-family: "Microsoft YaHei", Arial, sans-serif; margin: 28px; color: #172033; }}
    h1 {{ font-size: 24px; }}
    .notice {{ padding: 12px 14px; background: #fff7ed; border-left: 4px solid #f97316; }}
    .grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }}
    img {{ max-width: 100%; border: 1px solid #d7dde8; border-radius: 6px; }}
    table {{ border-collapse: collapse; width: 100%; margin-top: 12px; }}
    th, td {{ border: 1px solid #d7dde8; padding: 8px; text-align: left; }}
    th {{ background: #eff4fb; }}
    pre {{ white-space: pre-wrap; background: #f6f8fb; padding: 12px; border-radius: 6px; }}
    .result-legend {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 12px 0 22px; }}
    .legend-item {{ border: 1px solid #d7dde8; border-radius: 6px; padding: 10px; }}
    .legend-swatch {{ display: inline-block; width: 12px; height: 12px; border-radius: 999px; margin-right: 6px; vertical-align: middle; }}
    .legend-item strong {{ margin-right: 6px; }}
    .legend-item span:last-child {{ display: block; color: #5d6b82; font-size: 13px; margin-top: 4px; line-height: 1.5; }}
  </style>
</head>
<body>
  <h1>牙齿病变辅助检测报告</h1>
  <p class="notice">{_html_escape(SAFETY_NOTICE)}</p>
  <p>生成时间：{_html_escape(export_info['created_at'])}</p>
  <p>图片名称：{_html_escape(name)}；列表显示名：{_html_escape(display_name)}；使用模型：{_html_escape('、'.join(model_names))}</p>
  <div class="grid">
    <figure><img src="{image_files['original']}"><figcaption>原始上传图</figcaption></figure>
    <figure><img src="{image_files['input']}"><figcaption>实际送入模型的图</figcaption></figure>
    <figure><img src="{image_files['result']}"><figcaption>检测结果图</figcaption></figure>
  </div>
  <h2>图例与类别说明</h2>
  {legend_html()}
  <h2>分模型结果图</h2>
  {_model_result_images_html(model_items)}
  <h2>检测框</h2>
  <h3>结果复核</h3>
  <pre>{_html_escape(chr(10).join(review_report_lines(all_results)))}</pre>
  {_model_detections_html(all_results)}
  <h3>模型原始检测框（只读）</h3>
  {_model_detections_html([{**row, 'detections': prepare_review(row)['raw_detections']} for row in all_results])}
  <h3>复核修改记录</h3>
  <pre>{_html_escape(chr(10).join(line for row in all_results for line in review_history_lines(row)))}</pre>
  <h2>辅助建议</h2>
  <pre>{_html_escape(advice)}</pre>
  <h2>参数摘要</h2>
  <pre>{_html_escape(json.dumps(summary_data, ensure_ascii=False, indent=2, allow_nan=False))}</pre>
</body>
</html>
"""
        write_html_file(work_dir / "report.html", html)

        create_zip_from_directory(zip_path, work_dir)
    finally:
        try:
            cleanup_payload_dir(work_dir)
        except OSError:
            pass  # 清理失败不掩盖导出成功
        try:
            remove_empty_export_root(report_root, zip_path)
        except OSError:
            pass
    return zip_path
