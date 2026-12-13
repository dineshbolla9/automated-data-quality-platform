"""Read-only dataset loading.

Datasets are read as text (no type inference) so that validation sees the
values exactly as delivered. Input files are only ever opened for reading;
every output (reports, cleaned copies) goes to a separate directory.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

SUPPORTED = {".csv", ".tsv", ".xlsx", ".parquet", ".json", ".jsonl"}
# Spreadsheet-style files have a header row, so data row i is line/row i + 2.
HEADER_OFFSET = {".csv": 2, ".tsv": 2, ".xlsx": 2, ".parquet": 1, ".json": 1, ".jsonl": 1}
# Formats that can be streamed in chunks without loading the whole file.
# (.xlsx and .json arrays have no streaming reader here and stay in-memory.)
CHUNKABLE = {".csv", ".tsv", ".parquet", ".jsonl"}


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


def _check_chunkable(path: Path, chunk_size: int) -> str:
    if chunk_size is None or int(chunk_size) < 1:
        raise ValueError(f"chunk_size must be a positive integer, got {chunk_size!r}")
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        raise ValueError(f"unsupported file type {suffix!r}; supported: {sorted(SUPPORTED)}")
    if suffix not in CHUNKABLE:
        raise ValueError(f"{suffix} files cannot be read in chunks; use the in-memory reader for this format (chunkable: {sorted(CHUNKABLE)})")
    if not path.is_file():
        raise FileNotFoundError(path)
    return suffix


def dataset_columns(path: str | Path) -> list[str]:
    """Column names of a chunkable dataset, read from the header/schema only (no data rows)."""
    path = Path(path)
    suffix = _check_chunkable(path, 1)
    if suffix in {".csv", ".tsv"}:
        sep = "\t" if suffix == ".tsv" else ","
        cols = pd.read_csv(path, sep=sep, nrows=0, dtype=str, keep_default_na=False).columns
    elif suffix == ".parquet":
        import pyarrow.parquet as pq

        cols = pq.ParquetFile(path).schema_arrow.names
    else:  # .jsonl: keys of the first non-empty line
        cols = []
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    cols = list(json.loads(line).keys())
                    break
    return [str(c).strip() for c in cols]


def iter_dataset_chunks(path: str | Path, chunk_size: int = 50_000, columns: list[str] | None = None) -> Iterator[pd.DataFrame]:
    """Yield a dataset as text chunks of at most `chunk_size` rows, without loading it whole.

    Each chunk carries a global 0-based row index (first data row = 0), so
    `index + row_offset` is the source-row reference used by the validator,
    exactly as for `read_dataset`. A header-only file yields a single empty
    chunk with the right columns, so schema checks still run. Only the
    chunkable formats (.csv/.tsv/.parquet/.jsonl) are supported.
    """
    path = Path(path)
    suffix = _check_chunkable(path, chunk_size)
    start_row = 0
    yielded = False
    if suffix in {".csv", ".tsv"}:
        sep = "\t" if suffix == ".tsv" else ","
        reader = pd.read_csv(path, sep=sep, dtype=str, keep_default_na=False, chunksize=int(chunk_size), usecols=columns)
        for raw in reader:
            df = _as_text(raw)
            df.index = pd.RangeIndex(start_row, start_row + len(df))
            start_row += len(df)
            yielded = True
            yield df
    elif suffix == ".parquet":
        import pyarrow.parquet as pq

        pf = pq.ParquetFile(path)
        for batch in pf.iter_batches(batch_size=int(chunk_size), columns=columns):
            df = _as_text(batch.to_pandas())
            df.index = pd.RangeIndex(start_row, start_row + len(df))
            start_row += len(df)
            yielded = True
            yield df
    else:  # .jsonl
        records: list[dict] = []
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                rec = json.loads(line)
                records.append({k: rec.get(k, "") for k in columns} if columns is not None else rec)
                if len(records) >= int(chunk_size):
                    df = _as_text(pd.DataFrame(records))
                    df.index = pd.RangeIndex(start_row, start_row + len(df))
                    start_row += len(df)
                    records = []
                    yielded = True
                    yield df
        if records:
            df = _as_text(pd.DataFrame(records))
            df.index = pd.RangeIndex(start_row, start_row + len(df))
            yielded = True
            yield df
    if not yielded:
        cols = dataset_columns(path) if columns is None else [str(c).strip() for c in columns]
        yield _as_text(pd.DataFrame({c: pd.Series([], dtype=object) for c in cols}))


def collect_reference_keys(path: str | Path, column: str, chunk_size: int = 50_000) -> set[str]:
    """Distinct stripped values of one column, collected chunk by chunk (foreign-key reference set).

    Memory is proportional to the number of distinct values, not the file size.
    """
    path = Path(path)
    if str(column).strip() not in dataset_columns(path):
        raise ValueError(f"column {column!r} not found in {path} (columns: {dataset_columns(path)})")
    keys: set[str] = set()
    for chunk in iter_dataset_chunks(path, chunk_size, columns=[column]):
        if len(chunk):
            keys.update(chunk[column].astype(str).str.strip().tolist())
    return keys


def _as_text(df: pd.DataFrame) -> pd.DataFrame:
    df = df.reset_index(drop=True)  # callers may pass chunks with a global index; alignment must not shift rows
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
