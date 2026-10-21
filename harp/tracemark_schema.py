"""TraceMark's integration tables, and a check that a row fits one.

    from harp import tracemark_schema as tms
    problems = tms.check("production_batch", row)

The three tables HARP writes - `sce_base`, `production_batch`, `transaction`
- belong to TraceMark's `tracemark_integration` dataset in BigQuery. The
schema is fixed and shared by every TraceMark instance, so HARP fits it
rather than the other way round. The definitions are kept in
`harp/reference/tracemark/` exactly as `bq show` returned them, so the check
below runs against TraceMark's own description of each column and not against
our reading of it.

The check is the one a load job would make before anything is written:
every column known, every REQUIRED column present and not null, every value
of the declared type, REPEATED columns as lists and RECORD columns as
objects. It does not know the meaning of a value - whether a batch named in a
list exists is checked by the exporter, which knows what it wrote.
"""

from __future__ import annotations

import json
import os
import re

TABLES = ("sce_base", "production_batch", "transaction")

_HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reference",
                     "tracemark")

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(\.\d+)?"
                       r"( ?(UTC|Z|[+-]\d{2}:?\d{2}))?$")

_CACHE: dict = {}


def fields(table: str) -> list:
    """The column definitions of one table, as `bq show` gave them."""
    if table not in _CACHE:
        with open(os.path.join(_HERE, table + ".json"), encoding="utf-8") as fh:
            _CACHE[table] = json.load(fh)["fields"]
    return _CACHE[table]


def columns(table: str) -> list:
    """The top-level column names of one table, in order."""
    return [f["name"] for f in fields(table)]


def _value(f: dict, v, path: str, out: list) -> None:
    kind = f.get("type")
    if kind in ("STRING", "GEOGRAPHY"):
        if not isinstance(v, str):
            out.append("{}: {} wants a string, got {}".format(
                path, kind, type(v).__name__))
    elif kind in ("INTEGER", "INT64"):
        if isinstance(v, bool) or not isinstance(v, int):
            out.append("{}: INTEGER wants an int, got {!r}".format(path, v))
    elif kind in ("NUMERIC", "FLOAT", "FLOAT64", "BIGNUMERIC"):
        if isinstance(v, bool) or not isinstance(v, (int, float, str)):
            out.append("{}: {} wants a number, got {!r}".format(path, kind, v))
        elif isinstance(v, str):
            try:
                float(v)
            except ValueError:
                out.append("{}: {} wants a number, got {!r}".format(
                    path, kind, v))
    elif kind in ("BOOLEAN", "BOOL"):
        if not isinstance(v, bool):
            out.append("{}: BOOLEAN wants true or false, got {!r}".format(
                path, v))
    elif kind == "DATE":
        if not isinstance(v, str) or not DATE.match(v):
            out.append("{}: DATE wants YYYY-MM-DD, got {!r}".format(path, v))
    elif kind == "TIMESTAMP":
        if not isinstance(v, str) or not TIMESTAMP.match(v):
            out.append("{}: TIMESTAMP wants YYYY-MM-DD HH:MM:SS, got "
                       "{!r}".format(path, v))
    elif kind == "RECORD":
        if not isinstance(v, dict):
            out.append("{}: RECORD wants an object".format(path))
        else:
            _record(f.get("fields") or [], v, path + ".", out)
    else:
        out.append("{}: type {} is not one this check knows".format(path, kind))


def _record(defs: list, row: dict, prefix: str, out: list) -> None:
    known = {f["name"] for f in defs}
    for name in row:
        if name not in known:
            out.append("{}{}: not a column of this table".format(prefix, name))
    for f in defs:
        name, mode = f["name"], f.get("mode", "NULLABLE")
        path = prefix + name
        v = row.get(name)
        if mode == "REPEATED":
            if v is None:
                continue
            if not isinstance(v, list):
                out.append("{}: REPEATED wants a list".format(path))
                continue
            for i, item in enumerate(v):
                if item is None:
                    out.append("{}[{}]: null inside a list".format(path, i))
                else:
                    _value(f, item, "{}[{}]".format(path, i), out)
            continue
        if v is None:
            if mode == "REQUIRED":
                out.append("{}: REQUIRED and missing".format(path))
            continue
        _value(f, v, path, out)


def check(table: str, row: dict) -> list:
    """Every way one row does not fit its table. Empty if it fits."""
    out: list = []
    _record(fields(table), row, "", out)
    return out
