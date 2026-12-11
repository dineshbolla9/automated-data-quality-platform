"""Read-only dataset loading.

Datasets are read as text (no type inference) so that validation sees the
values exactly as delivered. Input files are only ever opened for reading;
every output (reports, cleaned copies) goes to a separate directory.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

SUPPORTED = {".csv", ".tsv", ".xlsx", ".parquet", ".json", ".jsonl"}
# Spreadsheet-style files have a header row, so data row i is line/row i + 2.
HEADER_OFFSET = {".csv": 2, ".tsv": 2, ".xlsx": 2, ".parquet": 1, ".json": 1, ".jsonl": 1}


@dataclass(frozen=True)
class LoadedDataset:
    name: str
    path: Path
    frame: pd.DataFrame  # all values as str (missing -> "")
    sha256: str
    row_offset: int  # add to the 0-based index to get the source row reference
    row_reference: str  # human description of the row reference
    read_seconds: float


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def read_dataset(path: str | Path, name: str | None = None, engine: str = "pandas") -> LoadedDataset:
    """Load a dataset as strings. `engine='polars'` uses Polars' multi-threaded CSV reader."""
    import time

    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"unsupported file type {suffix!r}; supported: {sorted(SUPPORTED)}")
    if not path.is_file():
        raise FileNotFoundError(path)
    if engine not in {"pandas", "polars"}:
        raise ValueError("engine must be 'pandas' or 'polars'")

    start = time.perf_counter()
    if suffix in {".csv", ".tsv"}:
        sep = "\t" if suffix == ".tsv" else ","
        if engine == "polars":
            import polars as pl

            df = pl.read_csv(path, separator=sep, infer_schema=False).fill_null("").to_pandas()
        else:
            df = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False)
    elif suffix == ".xlsx":
        df = pd.read_excel(path, dtype=str, keep_default_na=False, engine="openpyxl")
    elif suffix == ".parquet":
        df = pd.read_parquet(path)
    else:
        df = pd.read_json(path, lines=suffix == ".jsonl", dtype=False)
    elapsed = time.perf_counter() - start

    df = _as_text(df)
    log.info("dataset read", extra={"dataset": name or path.stem, "rows": len(df), "cols": df.shape[1], "seconds": round(elapsed, 3)})
    offset = HEADER_OFFSET[suffix]
    reference = "spreadsheet row (header = row 1)" if offset == 2 else "record number (1-based)"
    return LoadedDataset(name or path.stem, path, df, file_sha256(path), offset, reference, elapsed)


def _as_text(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=pd.RangeIndex(len(df)))
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            s = s.dt.strftime("%Y-%m-%dT%H:%M:%S").str.replace("T00:00:00", "", regex=False)
        s = s.astype(object).where(s.notna(), "")
        out[str(col).strip()] = s.map(lambda v: v if isinstance(v, str) else str(v)).astype(object)
    return out


def write_dataframe(df: pd.DataFrame, path: Path) -> Path:
    """Write a derived dataset. Refuses to overwrite an existing file."""
    if path.exists():
        raise FileExistsError(f"refusing to overwrite existing file {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".csv":
        df.to_csv(path, index=False)
    elif path.suffix == ".parquet":
        df.to_parquet(path, index=False)
    else:
        raise ValueError("cleaned output must be .csv or .parquet")
    return path
