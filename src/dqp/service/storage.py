"""Per-workspace file layout.

{data_dir}/orgs/{org_id}/{workspace_id}/
    uploads/{upload_id}{ext}   original files, never modified (read-only on disk)
    runs/<dataset>/<stamp>_<run>/  report.xlsx, exceptions.csv, summary.json, cleaned copy + change log
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path


class WorkspaceFiles:
    def __init__(self, data_dir: Path, org_id: uuid.UUID, workspace_id: uuid.UUID) -> None:
        self.root = data_dir / "orgs" / str(org_id) / str(workspace_id)
        self.uploads = self.root / "uploads"
        self.runs = self.root / "runs"

    @staticmethod
    def _inside(base: Path, name: str) -> Path:
        path = (base / name).resolve()
        if base.resolve() not in path.parents:
            raise ValueError("invalid stored file name")
        return path

    def upload_path(self, stored_name: str) -> Path:
        return self._inside(self.uploads, stored_name)

    def run_file(self, output_dir: str, name: str) -> Path:
        return self._inside(self.runs, f"{output_dir}/{name}")

    def ensure(self) -> None:
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.runs.mkdir(parents=True, exist_ok=True)

    def purge(self) -> None:
        if self.root.exists():
            for p in self.root.rglob("*"):
                if p.is_file():
                    p.chmod(0o600)
            shutil.rmtree(self.root)
