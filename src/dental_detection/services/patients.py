"""Patient reads reuse the workspace's ownership checks and stable ordering."""
from pathlib import Path


class PatientQueries:
    def __init__(self, storage_dir: str | Path):
        # Explicit host setup loads legacy storage dependencies before requests.
        # Constructing the default API factory never constructs this adapter.
        from ..workspace_reader import WorkspaceReader
        self.reader = WorkspaceReader(storage_dir)

    def list(self, owner_id: str, *, include_archived: bool, page: int, page_size: int, keyword: str = ""):
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("Invalid pagination")
        return self.reader.patient_page(owner_id, include_archived=include_archived, keyword=keyword,
                                        offset=(page - 1) * page_size, limit=page_size)

    def detail(self, owner_id: str, patient_id: str):
        return self.reader.get_patient(owner_id, patient_id)
