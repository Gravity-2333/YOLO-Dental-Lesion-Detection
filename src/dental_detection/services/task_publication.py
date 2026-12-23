"""Publish accepted inference outputs; automatic cases remain explicitly unreviewed."""
from uuid import uuid4

from ..case_publication import publish_review_case
from ..review_store import canonical, digest, now
from ..schemas.review import RawResult, RawPrediction, ModelBox, FormalResult


def publish_detection(connection, execution, item, output):
    snapshot = execution.snapshot
    request = snapshot["request"]
    stamp = now()
    for asset in output["assets"]:
        connection.execute("""INSERT INTO image_assets
            (id,owner_user_id,patient_id,task_id,original_name,storage_key,mime_type,sha256,
             byte_size,width,height,metadata_scrubbed,created_at,asset_role)
            VALUES (?,?,?,?,?,?,'image/png',?,?,?,?,1,?,?)""",
            (asset["id"], execution.owner_id, request["patient_id"], execution.task_id,
             asset["original_name"], asset["storage_key"], asset["sha256"], asset["byte_size"],
             asset["width"], asset["height"], stamp, asset["role"]))
    refs, results = [], []
    for model in output["models"]:
        predictions = [RawPrediction.model_validate(value) for value in model["predictions"]]
        if any(prediction.x2 > output["width"] or prediction.y2 > output["height"] for prediction in predictions):
            raise ValueError("Prediction outside normalized image")
        payload = dict(task_id=execution.task_id, image_id=output["image_id"], model_id=model["model_id"],
                       width=output["width"], height=output["height"], predictions=[value.model_dump(mode="json") for value in predictions])
        version = digest({"owner": execution.owner_id, **payload})
        raw = RawResult(raw_version=version, **payload).model_dump(mode="json")
        connection.execute("INSERT INTO raw_results VALUES (?,?,?,?,?,?,?,?,?)",
                           (version, execution.owner_id, request["patient_id"], execution.task_id,
                            output["image_id"], model["model_id"], digest(raw), canonical(raw), stamp))
        boxes = [ModelBox(source="model", box_id=value.raw_box_id, raw_box_id=value.raw_box_id,
                          category=value.category, included=True, confirmed=False,
                          rectangle={axis: getattr(value, axis) for axis in ("x1", "y1", "x2", "y2")}).model_dump(mode="json")
                 for value in predictions]
        boxes.sort(key=lambda box: box["box_id"])
        refs.append(dict(model_id=model["model_id"], raw_version=version,
                         model_input_asset_id=model["model_input_asset_id"], annotated_asset_id=model["annotated_asset_id"]))
        results.append((version, boxes))
    persistence = "not_requested"
    case_id = None
    save_failed = False
    if request["auto_save"] and results:
        connection.execute("SAVEPOINT automatic_case")
        try:
            revisions = []
            for version, boxes in results:
                formal = FormalResult(revision=dict(revision_id=uuid4().hex, raw_version=version,
                    parent_revision_id=None, review_status="unreviewed", all_confirmed=False, created_at=stamp), boxes=boxes)
                content_hash = digest(dict(boxes=boxes, review_status="unreviewed", all_confirmed=False))
                connection.execute("INSERT INTO review_revisions VALUES (?,?,NULL,?,?,'user',?)",
                                   (formal.revision.revision_id, version, content_hash, canonical(formal.model_dump(mode="json")), stamp))
                connection.execute("INSERT INTO review_drafts VALUES (?,0,?,?,'submitted',?)",
                                   (version, formal.revision.revision_id, canonical(dict(boxes=boxes, all_confirmed=False)), stamp))
                if publish_review_case(connection, formal) is not True:
                    raise RuntimeError("Case publication did not complete")
                revisions.append(formal.revision.revision_id)
            case_id = connection.execute("SELECT case_id FROM case_results WHERE raw_version=?", (results[0][0],)).fetchone()[0]
            connection.execute("RELEASE automatic_case")
            for ref, revision in zip(refs, revisions):
                ref["revision_id"] = revision
            persistence = "saved"
        except Exception:
            connection.execute("ROLLBACK TO automatic_case")
            connection.execute("RELEASE automatic_case")
            save_failed = True
            persistence = "failed"
    elif request["auto_save"]:
        persistence = "failed"
    status = "failed" if not results else "partial" if output["errors"] or save_failed else "succeeded"
    return dict(status=status, persistence_status=persistence, image_id=output["image_id"],
                result_refs=dict(models=refs, case_id=case_id),
                error_code="case_save_failed" if save_failed else "model_inference_failed" if output["errors"] else "")
