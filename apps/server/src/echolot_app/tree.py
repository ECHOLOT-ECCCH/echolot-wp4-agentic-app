"""Records that hold other records (docs/PLAN.md M7.10): a NeoWiki record with its parts and
links, or any JSON record with objects inside. Such a record is a tree, and each of its values
sits at a path ("Birth · Location of Birth"), the column a flat table would give it.

- A nested object's ``Label`` is the value of the object's own path: a link to another record
  shows as that record's label, and the linked record's fields follow under the link's path
  ("Gender", "Gender · URL").
- A field named like the object holding it does not repeat in the path: a Person's Name, a part
  with a field "Name", is at "Name", not at "Name · Name".
- Keys starting with ``_`` (``_neowiki``) are bookkeeping and have no path.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

PATH = " · "
LABEL = "Label"
SEPARATOR = "; "
# how many paths a file keeps; the rest are still in its records
MAX_PATHS = 1000
# how many fields a record list shows next to the label
MAX_LIST_COLUMNS = 12
DEFAULT_LIST_COLUMNS = 3


def is_nested(record: dict[str, Any]) -> bool:
    """Whether the record holds objects: a dict, or a list with a dict in it."""
    return any(
        _holds_objects(value) for key, value in record.items() if not str(key).startswith("_")
    )


def _holds_objects(value: Any) -> bool:
    return isinstance(value, dict) or (
        isinstance(value, list) and any(isinstance(v, dict) for v in value)
    )


def flatten(record: dict[str, Any]) -> dict[str, list[str]]:
    """The record's values by path, as text, in the order they appear."""
    out: dict[str, list[str]] = {}
    _flatten(record, [], out)
    return out


def flat_text(record: dict[str, Any]) -> dict[str, str]:
    """The record as a flat row: each path's values in one text, separated by "; "."""
    return {path: SEPARATOR.join(values) for path, values in flatten(record).items()}


def paths(records: Iterable[dict[str, Any]], limit: int = MAX_PATHS) -> list[str]:
    """The paths of these records, in the order they first appear."""
    seen: dict[str, None] = {}
    for record in records:
        for path in flatten(record):
            if path not in seen and len(seen) < limit:
                seen[path] = None
    return list(seen)


def chosen_columns(available: list[str], wanted: Iterable[str]) -> list[str]:
    """The fields a record list shows, checked against the file's paths; at most
    ``MAX_LIST_COLUMNS``, each once."""
    chosen: list[str] = []
    unknown: list[str] = []
    for path in wanted:
        path = path.strip()
        if path in chosen:
            continue
        (chosen if path in available else unknown).append(path)
    if unknown:
        raise ValueError(f"no such field: {', '.join(repr(p) for p in unknown)}")
    if len(chosen) > MAX_LIST_COLUMNS:
        raise ValueError(f"at most {MAX_LIST_COLUMNS} fields")
    return chosen


def label_column(available: list[str]) -> str | None:
    """The record's label among the paths, when it has one."""
    return next((p for p in available if p == LABEL or p.startswith(f"{LABEL} (")), None)


def list_columns(meta: dict[str, Any]) -> list[str]:
    """What a list of a file's nested records shows: the label, then the chosen fields, or the
    first few when none are chosen."""
    available = list(meta.get("paths") or [])
    label = label_column(available)
    chosen = meta.get("list_columns")
    if chosen is None:
        chosen = [p for p in available if p != label][:DEFAULT_LIST_COLUMNS]
    return ([label] if label else []) + [p for p in chosen if p != label]


def compact(value: Any) -> Any:
    """The record without its bookkeeping (keys starting with ``_``) and without empty values,
    for the model."""
    if isinstance(value, dict):
        kept = {k: compact(v) for k, v in value.items() if not str(k).startswith("_")}
        return {k: v for k, v in kept.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [v for v in (compact(item) for item in value) if v not in (None, "", [], {})]
    return value


def text(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _flatten(node: dict[str, Any], prefix: list[str], out: dict[str, list[str]]) -> None:
    for key, value in node.items():
        key = str(key)
        if key.startswith("_"):
            continue
        # a nested object's label, or a field named like the object, is the object's own path
        path = prefix if prefix and key in (LABEL, prefix[-1]) else [*prefix, key]
        _put(value, path, out)


def _put(value: Any, path: list[str], out: dict[str, list[str]]) -> None:
    if value is None or value == "":
        return
    if isinstance(value, dict):
        _flatten(value, path, out)
    elif isinstance(value, list):
        for item in value:
            _put(item, path, out)
    else:
        out.setdefault(PATH.join(path), []).append(text(value))
