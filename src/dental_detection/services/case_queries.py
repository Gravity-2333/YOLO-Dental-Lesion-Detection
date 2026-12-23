"""Read published cases without initializing or modifying the workspace."""
import json
from ..review_store import ReviewStore, ReviewNotFound
from ..schemas.cases import CaseSummary, CaseDetail, CaseModel
from ..schemas.common import Page, PageQuery
from ..schemas.case_filters import CaseFilterQuery
from ..config import MODEL_REGISTRY
from .legacy_source_queries import source_response, summary_response


def summary(row):
    return CaseSummary(case_id=row["case_id"], patient_id=row["patient_id"], task_id=row["task_id"],
                       title=row["title"], note=row["note"], created_at=row["created_at"], capability="snapshot")


class CaseQueries:
    def __init__(self, storage_dir):
        self.store = ReviewStore(storage_dir)

    def list(self, owner, query: PageQuery, patient_id=None, keyword="", trashed=False, filters=None):
        query = PageQuery.model_validate(query.model_dump())
        filters = CaseFilterQuery.model_validate(filters.model_dump() if filters is not None else {})
        keyword = keyword.strip().casefold()
        where = "owner_user_id=?"
        params = [owner]
        if patient_id is not None:
            where += " AND patient_id=?"
            params.append(patient_id)
        with self.store.connection() as connection:
            source = "SELECT case_id,created_at,'snapshot' AS kind FROM saved_cases WHERE " + where
            has_sources = connection.execute("SELECT 1 FROM schema_migrations WHERE version=5").fetchone()
            if has_sources:
                source += " UNION ALL SELECT source_id,imported_at,'summary_only' AS kind FROM legacy_case_sources WHERE published_case_id IS NULL AND " + where
                params = params * 2
            has_recycle = connection.execute("SELECT 1 FROM schema_migrations WHERE version=10").fetchone()
            if has_recycle:
                exists = """EXISTS(SELECT 1 FROM case_lifecycle l WHERE l.owner_user_id=? AND l.state='trashed'
                    AND ((q.kind='snapshot' AND l.saved_case_id=q.case_id)
                         OR (q.kind='summary_only' AND l.source_id=q.case_id)))"""
                source = "SELECT q.* FROM (" + source + ") q WHERE " + ("" if trashed else "NOT ") + exists
                params.append(owner)
            elif trashed:
                source = "SELECT * FROM (" + source + ") WHERE 0"
            if keyword or filters.active:
                from .case_search import matches
                has_advice = bool(connection.execute("SELECT 1 FROM schema_migrations WHERE version=8").fetchone())
                total, items = 0, []
                offset = (query.page - 1) * query.page_size
                # Stream candidates; retain only the requested page, with filtering before pagination.
                for candidate in connection.execute(f"SELECT * FROM ({source}) ORDER BY created_at DESC, case_id", params):
                    legacy = candidate["kind"] == "summary_only"
                    table, key = ("legacy_case_sources", "source_id") if legacy else ("saved_cases", "case_id")
                    record = connection.execute(f"SELECT * FROM {table} WHERE {key}=? AND owner_user_id=?",
                                                (candidate["case_id"], owner)).fetchone()
                    if matches(connection, owner, record, candidate["kind"], keyword,
                               has_sources=bool(has_sources), has_advice=has_advice, filters=filters):
                        if offset <= total < offset + query.page_size:
                            items.append(summary_response(record) if legacy else summary(record))
                        total += 1
                return Page[CaseSummary](items=items, total=total, page=query.page, page_size=query.page_size)
            total = connection.execute(f"SELECT COUNT(*) FROM ({source})", params).fetchone()[0]
            rows = connection.execute(f"""SELECT * FROM ({source})
                ORDER BY created_at DESC, case_id LIMIT ? OFFSET ?""",
                [*params, query.page_size, (query.page - 1) * query.page_size]).fetchall()
            items = []
            for row in rows:
                if row["kind"] == "snapshot":
                    items.append(summary(connection.execute("SELECT * FROM saved_cases WHERE case_id=? AND owner_user_id=?", (row["case_id"], owner)).fetchone()))
                else:
                    items.append(summary_response(connection.execute("SELECT * FROM legacy_case_sources WHERE source_id=? AND owner_user_id=?", (row["case_id"], owner)).fetchone()))
            return Page[CaseSummary](items=items, page=query.page,
                                     page_size=query.page_size, total=total)

    def detail(self, owner, case_id):
        with self.store.connection() as connection:
            has_sources = connection.execute("SELECT 1 FROM schema_migrations WHERE version=5").fetchone()
            row = connection.execute("SELECT * FROM saved_cases WHERE case_id=? AND owner_user_id=?",
                                     (case_id, owner)).fetchone()
            if row is None:
                if has_sources:
                    source = connection.execute("SELECT * FROM legacy_case_sources WHERE source_id=? AND owner_user_id=? AND published_case_id IS NULL", (case_id, owner)).fetchone()
                    if source is not None:
                        return CaseDetail(**summary_response(source).model_dump(), legacy_sources=[source_response(source)])
                raise ReviewNotFound("Case not found")
            records = connection.execute("""SELECT r.model_id,r.raw_version,c.revision_id
                FROM case_results c JOIN raw_results r ON r.raw_version=c.raw_version
                WHERE c.case_id=? AND r.owner_user_id=? AND r.task_id=? AND r.image_id=? ORDER BY r.model_id""",
                (case_id, owner, row["task_id"], row["image_id"])).fetchall()
            names = {record["model_id"]: name for name, record in MODEL_REGISTRY.items()}
            asset_refs, primary = {}, None
            if connection.execute("SELECT 1 FROM schema_migrations WHERE version=6").fetchone():
                control = connection.execute("SELECT execution_snapshot_json FROM task_controls WHERE task_id=? AND owner_user_id=?",
                                             (row["task_id"], owner)).fetchone()
                if control:
                    snapshot = json.loads(control[0])
                    names.update({model["model_id"]: model["display_name"] for model in snapshot["prepared"]["models"]})
                    primary = snapshot["request"]["model_ids"][0]
                item = connection.execute("SELECT result_refs_json FROM task_items WHERE task_id=? AND owner_user_id=? AND image_id=? ORDER BY ordinal LIMIT 1",
                                          (row["task_id"], owner, row["image_id"])).fetchone()
                if item:
                    published = {record["model_id"]: record["raw_version"] for record in records}
                    for ref in json.loads(item[0]).get("models", []):
                        if published.get(ref["model_id"]) != ref["raw_version"]:
                            continue
                        selected = {}
                        for field, role in (("model_input_asset_id", "model_input"), ("annotated_asset_id", "annotated")):
                            asset = ref.get(field)
                            if asset is not None and connection.execute("""SELECT 1 FROM image_assets WHERE id=?
                                AND owner_user_id=? AND patient_id=? AND task_id=? AND asset_role=?""",
                                (asset, owner, row["patient_id"], row["task_id"], role)).fetchone():
                                selected[field] = asset
                        asset_refs[ref["model_id"]] = selected
            sources = connection.execute("SELECT * FROM legacy_case_sources WHERE published_case_id=? AND owner_user_id=? ORDER BY imported_at,source_id", (case_id, owner)).fetchall() if has_sources else []
            return CaseDetail(**summary(row).model_dump(), image_id=row["image_id"], original_asset_id=row["image_id"],
                model_input_asset_id=asset_refs.get(primary, {}).get("model_input_asset_id"),
                legacy_sources=[source_response(source) for source in sources],
                models=[CaseModel(model_id=record["model_id"], display_name=names.get(record["model_id"], record["model_id"]),
                                  raw_version=record["raw_version"], revision_id=record["revision_id"],
                                  **asset_refs.get(record["model_id"], {})) for record in records])
