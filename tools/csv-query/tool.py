"""Query CSV files in Keel's files folder."""

import csv
import os
from pathlib import Path

from keel.toolkit import fail, run


def main(file: str = "", contains: str = "", where: dict | None = None, columns: list | None = None, limit: int = 50):
    folder = Path(os.environ.get("KEEL_FILES_DIR", "files")).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    files = sorted(p.name for p in folder.glob("*.csv"))
    if not file:
        return {"folder": str(folder), "files": files}
    path = (folder / file).resolve()
    if path.parent != folder or path.suffix.lower() != ".csv":
        fail("file must be the name of a .csv file in the files folder")
    if not path.exists():
        fail(f"no {file} in the files folder; there is: {', '.join(files) or 'nothing yet'}")
    with path.open(newline="", encoding="utf-8-sig", errors="replace") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        header = reader.fieldnames or []
        lookup = {h.lower(): h for h in header}
        conditions = []
        for col, value in (where or {}).items():
            if col.lower() not in lookup:
                fail(f"no column {col!r}; columns are: {', '.join(header)}")
            conditions.append((lookup[col.lower()], str(value).lower()))
        keep = [lookup.get(c.lower()) for c in columns] if columns else header
        if None in keep:
            fail(f"unknown column in columns; columns are: {', '.join(header)}")
        needle = contains.lower()
        rows, matched = [], 0
        for row in reader:
            if needle and not any(needle in (v or "").lower() for v in row.values() if isinstance(v, str)):
                continue
            if any(value not in (row.get(col) or "").lower() for col, value in conditions):
                continue
            matched += 1
            if len(rows) < limit:
                rows.append({c: row.get(c) for c in keep})
    return {"file": file, "columns": keep, "rows": rows, "matched": matched, "files": files}


run(main)
