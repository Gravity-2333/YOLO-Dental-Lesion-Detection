"""EV11 bridge verifier: fresh synthetic database and production report renderer."""
import hashlib
import json
import math
from pathlib import Path
import sys

from p0_runtime import ROOT, isolated_runtime


def main(input_path):
    supplied = Path(input_path).absolute()
    allowed = (ROOT / "artifacts/P2-05/coordinate-bridge").resolve()
    if supplied.name != "frontend-state.json" or supplied.parent.parent.resolve() != allowed:
        raise ValueError("Only an explicitly named coordinate bridge fixture is allowed")
    for part in (supplied, supplied.parent, supplied.parent.parent):
        if part.is_symlink() or part.resolve() != part:
            raise ValueError("Linked fixture paths are forbidden")
    output = supplied.parent
    data = json.loads(supplied.read_text(encoding="utf-8"))
    assert data["size"] == {"width": 1600, "height": 800}
    assert data["original"]["rawUnchanged"] and data["edited"]["rawUnchanged"]
    with isolated_runtime("P2-05-coordinate-bridge") as (_, temporary):
        from PIL import Image
        from src.dental_detection.workspace_store import WorkspaceStore
        from src.dental_detection.review_schema import migrate_review_workspace
        from src.dental_detection.case_schema import migrate_case_workspace
        from src.dental_detection.case_publication import publish_review_case
        from src.dental_detection.review_store import ReviewStore
        from src.dental_detection.schemas.review import DraftSyncRequest
        from src.dental_detection.schemas.reports import ReviewedSource
        from src.dental_detection.services.result_versions import ResultVersions
        from src.dental_detection.services.versioned_report import VersionedReport
        store = WorkspaceStore(temporary)
        owner = store.create_user("synthetic-owner", "Synthetic owner").id
        patient = store.create_patient(owner, "Synthetic coordinate fixture")
        task = store.create_detection_task(owner, patient.id, "prototype-model")
        source = temporary / "cases/assets/synthetic.png"
        source.parent.mkdir(parents=True, exist_ok=True)
        assert not source.exists()
        with Image.new("RGB", (1600, 800), (21, 32, 47)) as base:
            base.save(source)
        image = store.register_image(owner, patient.id, task.id, original_name="synthetic.png",
            storage_key="cases/assets/synthetic.png", mime_type="image/png",
            sha256=hashlib.sha256(source.read_bytes()).hexdigest(), byte_size=source.stat().st_size,
            width=1600, height=800)
        migrate_review_workspace(temporary)
        migrate_case_workspace(temporary)
        # Deliberate in-process fixture authorization; this verifies rendering, not real leases.
        def authorize(connection, context):
            assert connection.in_transaction and context.owner_id == owner
            return True
        reviews = ReviewStore(temporary, authorize=authorize)
        predictions = [dict(raw_box_id=box["box_id"], category=box["category"], confidence=0.5,
                            **box["rectangle"]) for box in data["original"]["boxes"]]
        raw = reviews.register_raw(owner, task_id=task.id, image_id=image.id, model_id="prototype-model",
                                   width=1600, height=800, predictions=predictions)
        before = raw.model_dump(mode="json")
        request = DraftSyncRequest(raw_version=raw.raw_version, expected_draft_revision=0, epoch=1,
                                   boxes=data["edited"]["boxes"], all_confirmed=False)
        draft = reviews.sync(owner, request)
        formal = reviews.commit(owner, raw.raw_version, expected_draft_revision=draft.draft_revision,
                                epoch=1, publish=publish_review_case)
        with reviews.connection() as connection:
            snapshot = ResultVersions.bind(connection, owner, task_id=task.id, image_id=image.id,
                model_id="prototype-model", target=ReviewedSource(source="reviewed",
                    revision_id=formal.revision.revision_id)).payload
            assert connection.execute("SELECT COUNT(*) FROM saved_cases").fetchone()[0] == 1
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert connection.execute("PRAGMA foreign_key_check").fetchone() is None
        assert snapshot["boxes"] == data["edited"]["boxes"]
        expected = {box["box_id"]: box for box in data["edited"]["boxes"] if box["included"]}
        assert {row["box_id"] for row in snapshot["detections"]} == set(expected)
        for row in snapshot["detections"]:
            assert {axis: row[axis] for axis in ("x1", "y1", "x2", "y2")} == expected[row["box_id"]]["rectangle"]
            if row["source"] == "manual":
                assert row["confidence"] is None
        report = VersionedReport(temporary).render(snapshot, "syntheticcoordinatebridge", "png")
        with (output / "backend-report.png").open("xb") as saved:
            saved.write(report.read_bytes())
        observations = []
        with Image.open(output / "frontend-canvas.png") as front, Image.open(report) as back:
            layout = data["layout"]
            color = tuple(bytes.fromhex(layout["accent"].lstrip("#")))
            assert len(color) == 3 and layout["scale"] == 1 and layout["ratio"] == 2
            for box_id in data["sampleBoxIds"]:
                box = expected[box_id]
                rectangle = box["rectangle"]
                # Top-edge labels may be placed inside the box when there is no
                # room above. Sample the lower interior, away from that label.
                y = rectangle["y1"] + (rectangle["y2"] - rectangle["y1"]) * 0.75
                backend_color = {"Caries": (235, 88, 60), "Periapical_Lesion": (32, 146, 230),
                                 "Impacted": (40, 170, 110)}[box["category"]]
                for axis in ("x1", "x2"):
                    x = rectangle[axis]
                    fx = (x * layout["scale"] + layout["offsetX"]) * layout["ratio"]
                    fy = (y * layout["scale"] + layout["offsetY"]) * layout["ratio"]
                    hits = [px for px in range(math.floor(fx) - 5, math.ceil(fx) + 6)
                            if 0 <= px < front.width and 0 <= int(fy) < front.height and
                            max(abs(a - b) for a, b in zip(front.getpixel((px, int(fy)))[:3], color)) < 8]
                    assert hits, (box_id, axis, "No frontend rectangle line")
                    front_coordinate = (((min(hits) + max(hits) + 1) / 2) / layout["ratio"]
                                        - layout["offsetX"]) / layout["scale"]
                    hits = [px for px in range(math.floor(x) - 4, math.ceil(x) + 5)
                            if back.getpixel((px, int(y)))[:3] == backend_color]
                    assert hits, (box_id, axis, "No backend rectangle line")
                    backend_coordinate = min(hits) if axis == "x1" else max(hits)
                    assert abs(front_coordinate - x) <= 1, (box_id, axis, front_coordinate, x)
                    assert abs(backend_coordinate - x) <= 1, (box_id, axis, backend_coordinate, x)
                    observations.append(dict(box_id=box_id, axis=axis, canonical=x,
                        frontend_line=front_coordinate, backend_line=backend_coordinate))
            manifest = json.loads(back.info["dental_result_source"])
            assert manifest["target"]["revision_id"] == formal.revision.revision_id
            assert manifest["boxes"] == snapshot["boxes"]
        assert reviews.raw(owner, raw.raw_version).model_dump(mode="json") == before
        verification = dict(passed=True, scenario="EV11", target=snapshot["target"],
            raw_unchanged=True, boxes_identical=True, included_count=len(expected), pixel_edges=observations,
            context="fresh synthetic v4; fixture authorization; no HTTP/lease verification",
            limits="two visible included boxes, vertical left/right edges on a lower horizontal scanline; no full image pixel equality")
        with (output / "backend-verification.json").open("x", encoding="utf-8") as handle:
            json.dump(verification, handle, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Provide exactly one synthetic frontend-state.json path")
    main(sys.argv[1])
