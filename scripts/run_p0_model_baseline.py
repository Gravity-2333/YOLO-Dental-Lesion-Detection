"""Prepare approved samples, then measure explicit performance scenario IDs."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import statistics
from threading import Event, Thread
from time import perf_counter

from p0_runtime import ROOT, isolated_runtime

OUTPUT = ROOT / "artifacts" / "P0-05"
MODELS = {
    "optimized": "yolov8m_c2f_faster_lite_1280_full",
    "original": "yolov8m_1280_full",
}


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def prepare():
    from PIL import Image

    OUTPUT.mkdir(parents=True, exist_ok=True)
    samples = []
    seen = set()

    def append(path, reason):
        sha = digest(path)
        if sha in seen:
            return False
        with Image.open(path) as image:
            width, height = image.size
        samples.append({"id": f"S{len(samples) + 1:02}", "path": path.relative_to(ROOT).as_posix(),
                        "sha256": sha, "bytes": path.stat().st_size,
                        "width": width, "height": height, "reason": reason})
        seen.add(sha)
        return True

    description = ROOT / "assets/examples/dental/示例图片说明.json"
    for record in json.loads(description.read_text(encoding="utf-8-sig")):
        path = description.parent / record["文件名"]
        if digest(path) != record["SHA256"]:
            raise ValueError("Built-in sample no longer matches its declared digest")
        append(path, "existing dental demonstration sample")
    candidates = []
    for path in sorted((ROOT / "data/dental_lesion_final/images/test").iterdir()):
        if path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
            continue
        label = ROOT / "data/dental_lesion_final/labels/test" / (path.stem + ".txt")
        classes = {int(line.split()[0]) for line in label.read_text().splitlines() if line.strip()}
        with Image.open(path) as image:
            area = image.width * image.height
        candidates.append((area, path.as_posix(), path, classes))
    # Different pixel areas exercise decoding and preprocessing without random selection.
    for cls in range(3):
        group = sorted(item for item in candidates if cls in item[3])
        for order, reason in ((group, "small"), (list(reversed(group)), "large")):
            for _, _, path, _ in order:
                if append(path, f"test set class {cls}, {reason} pixel area"):
                    break
    for _, _, path, _ in sorted(candidates, reverse=True):
        if len(samples) >= 10:
            break
        append(path, "additional large test image")
    if len(samples) != 10:
        raise ValueError("Expected ten distinct approved samples")
    scenarios = []
    for model in MODELS:
        for sample in samples:
            scenarios.append({"model": model, "sample": sample["id"], "device": "cpu", "clahe": False})
    for model in MODELS:
        scenarios.append({"model": model, "sample": "S01", "device": "cpu", "clahe": True})
    for model in MODELS:
        scenarios.append({"model": model, "sample": "S01", "device": "cuda:0", "clahe": False})
    for index, scenario in enumerate(scenarios, 1):
        scenario["id"] = f"PC{index:02}"
    manifest = {"decision_date": "2026-10-16", "scope": "local offline validation only",
                "warmups": 2, "samples_per_scenario": 5, "imgsz": 1280, "conf": 0.25,
                "iou": 0.7, "samples": samples, "scenarios": scenarios}
    path = OUTPUT / "samples-and-scenarios.json"
    if path.exists():
        raise FileExistsError("Manifest already exists; review it instead of silently replacing the baseline")
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Prepared {len(samples)} samples and {len(scenarios)} performance scenarios", flush=True)


def measure(ids):
    import psutil
    import torch
    from src.dental_detection.inference import DentalDetector

    manifest = json.loads((OUTPUT / "samples-and-scenarios.json").read_text(encoding="utf-8"))
    by_id = {item["id"]: item for item in manifest["scenarios"]}
    if not ids or len(set(ids)) != len(ids) or any(key not in by_id for key in ids):
        raise ValueError("Specify unique approved PC IDs")
    chosen = [by_id[key] for key in ids]
    groups = {(item["model"], item["device"]) for item in chosen}
    if len(groups) != 1:
        raise ValueError("Run one model/device group per fresh process for a cold baseline")
    if any((OUTPUT / (key + ".json")).exists() for key in ids):
        raise FileExistsError("Completed scenario evidence exists; do not repeat unchanged tests")
    model_name, device = next(iter(groups))
    cuda_available = torch.cuda.is_available()
    gpu_name = torch.cuda.get_device_name(0) if cuda_available else None
    if device != "cpu" and not cuda_available:
        raise RuntimeError("CUDA is unavailable; these scenarios must remain unverified")
    model_path = ROOT / "models/final_candidates" / MODELS[model_name] / "weights/best.pt"
    started = perf_counter()
    detector = DentalDetector(model_path)
    load_ms = (perf_counter() - started) * 1000
    process = psutil.Process()
    stop = Event()
    peak = [process.memory_info().rss]

    def monitor():
        while not stop.wait(0.02):
            peak[0] = max(peak[0], process.memory_info().rss)

    monitor_thread = Thread(target=monitor, daemon=True)
    monitor_thread.start()
    samples = {sample["id"]: sample for sample in manifest["samples"]}
    first_inference_ms = None
    try:
        for scenario in chosen:
            sample = samples[scenario["sample"]]
            path = ROOT / sample["path"]
            if digest(path) != sample["sha256"]:
                raise ValueError("Sample digest changed")
            peak[0] = process.memory_info().rss
            if device != "cpu":
                torch.cuda.reset_peak_memory_stats()

            def predict():
                return detector.predict(path, use_clahe=scenario["clahe"], conf=manifest["conf"],
                                        iou=manifest["iou"], imgsz=manifest["imgsz"], device=device)

            if first_inference_ms is None:
                started = perf_counter()
                predict()
                first_inference_ms = (perf_counter() - started) * 1000
            for _ in range(manifest["warmups"]):
                predict()
            timings = []
            for _ in range(manifest["samples_per_scenario"]):
                started = perf_counter()
                original, model_input, annotated, detections = predict()
                if device != "cpu":
                    torch.cuda.synchronize()
                timings.append((perf_counter() - started) * 1000)
                if not (original.size == model_input.size == annotated.size):
                    raise AssertionError("Image roles have inconsistent dimensions")
            ordered = sorted(timings)
            result = {**scenario, "sample_sha256": sample["sha256"], "model_sha256": digest(model_path),
                      "status": "passed", "timings_ms": timings, "median_ms": statistics.median(timings),
                      "p95_ms": ordered[-1], "p95_method": "nearest rank, n=5 (maximum)",
                      "load_ms": load_ms, "first_inference_ms": first_inference_ms,
                      "rss_peak_sampled_bytes": max(peak[0], process.memory_info().rss),
                      "rss_sampling_ms": 20, "rss_process_peak_bytes": getattr(process.memory_info(), "peak_wset", None),
                      "cuda_peak_allocated_bytes": torch.cuda.max_memory_allocated() if device != "cpu" else None,
                      "gpu_name": gpu_name,
                      "cpu": platform.processor(), "logical_cpus": psutil.cpu_count(),
                      "ram_bytes": psutil.virtual_memory().total, "torch_threads": torch.get_num_threads(),
                      "imgsz": manifest["imgsz"], "conf": manifest["conf"], "iou": manifest["iou"],
                      "class_map": detector.names, "detection_count": len(detections)}
            (OUTPUT / (scenario["id"] + ".json")).write_text(json.dumps(result, indent=2), encoding="utf-8")
            print(f"{scenario['id']} passed: median={result['median_ms']:.1f}ms, p95={result['p95_ms']:.1f}ms", flush=True)
    finally:
        stop.set()
        monitor_thread.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()
    if args.prepare and args.ids:
        parser.error("Prepare and measurement are separate operations")
    with isolated_runtime("P0-05"):
        if args.prepare:
            prepare()
        else:
            measure(args.ids)


if __name__ == "__main__":
    main()
