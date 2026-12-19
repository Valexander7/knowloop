"""Plain-Markdown row storage, config resolution, and validated writes."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .words import words
from .writes import Edits, StoreError, snapshot

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


ID_PATTERNS: dict[str, re.Pattern[str]] = {
    "decisions": re.compile(r"^D-\d{8}-\d{2,}$"),
    "misses": re.compile(r"^M-\d{8}-\d{2,}$"),
    "candidates": re.compile(r"^K-\d{8}-\d{2,}$"),
    "promoted": re.compile(r"^R-\d{8}-\d{2,}$"),
}

PREFIXES: dict[str, str] = {
    "decisions": "D",
    "misses": "M",
    "candidates": "K",
    "promoted": "R",
}

WIDTHS: dict[str, int] = {
    "decisions": 7,  # id | date | topics | question | answer | owner | state
    "misses": 8,  # id | date | tag | area | what_went_wrong | user_correction | rule_ref | state
    "candidates": 9,  # id | date | tag | pattern | proposed_rule | target_owner | seen_count | last_seen | state
    "promoted": 7,  # id | date | tag | rule | target_file | source_ids | state
}

HEADERS: dict[str, list[str]] = {
    "decisions": [
        "# Decisions",
        "Durable user preferences and decisions. Write with `knowloop add`; read with `knowloop brief`.",
        "Row: id | date | topics | question | answer | owner | state",
    ],
    "misses": [
        "# Misses",
        "AI mistakes and user corrections. Write with `knowloop miss`; promote repeats with `knowloop promote`.",
        "Row: id | date | tag | area | what_went_wrong | user_correction | rule_ref | state",
    ],
    "candidates": [
        "# Candidates",
        "Unproven habits and ideas waiting to repeat before becoming rules. Write with `knowloop candidate`.",
        "Row: id | date | tag | pattern | proposed_rule | target_owner | seen_count | last_seen | state",
    ],
    "promoted": [
        "# Promoted Rules",
        "Rules promoted from repeated misses or candidates. Used to detect regressions when a rule fails again.",
        "Row: id | date | tag | rule | target_file | source_ids | state",
    ],
}

DEFAULT_FILES: dict[str, str] = {
    "decisions": "decisions.md",
    "misses": "misses.md",
    "candidates": "candidates.md",
    "promoted": "promoted.md",
}

DEFAULT_CONFIG = {
    "miss_threshold": 2,
    "candidate_threshold": 3,
    "brief_limit": 12,
    "default_rules_file": "",
    "files": DEFAULT_FILES,
}


@dataclass
class StoreConfig:
    home: Path
    miss_threshold: int
    candidate_threshold: int
    brief_limit: int
    default_rules_file: str
    files: dict[str, Path]

    def path_for(self, kind: str) -> Path:
        return self.files[kind]


def resolve_home(home: str | None = None) -> Path:
    raw = home or os.environ.get("KNOWLOOP_HOME") or "~/.knowloop"
    return Path(raw).expanduser().resolve()


def load_config(home: str | None = None) -> StoreConfig:
    root = resolve_home(home)
    cfg_path = root / "config.json"
    data = dict(DEFAULT_CONFIG)
    file_map = dict(DEFAULT_FILES)
    if cfg_path.exists():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise StoreError(f"Invalid config JSON in {cfg_path}: {exc}") from exc
        if not isinstance(loaded, dict) or not isinstance(loaded.get("files", {}), dict):
            raise StoreError("config.json and its files section must be objects")
        for key in ("miss_threshold", "candidate_threshold", "brief_limit", "default_rules_file"):
            if key in loaded:
                data[key] = loaded[key]
        file_map.update(loaded.get("files", {}))

    for key, minimum in (("miss_threshold", 2), ("candidate_threshold", 2), ("brief_limit", 1)):
        if isinstance(data[key], str) and data[key].isdecimal() and len(data[key]) < 10:
            data[key] = int(data[key])
        if type(data[key]) is not int or data[key] < minimum:
            raise StoreError(f"{key} must be an integer of at least {minimum}")
    if not isinstance(data["default_rules_file"], str):
        raise StoreError("default_rules_file must be a path string")
    resolved_files: dict[str, Path] = {}
    for kind, rel_or_abs in file_map.items():
        if kind not in DEFAULT_FILES or not isinstance(rel_or_abs, str) or not rel_or_abs.strip():
            raise StoreError(f"Invalid store path for {kind}")
        p = Path(rel_or_abs).expanduser()
        path = (root / p).resolve()
        if path in (*resolved_files.values(), cfg_path.resolve(), root / ".knowloop.lock"):
            raise StoreError(f"Conflicting store paths: {path}")
        resolved_files[kind] = path

    return StoreConfig(
        home=root,
        miss_threshold=data["miss_threshold"],
        candidate_threshold=data["candidate_threshold"],
        brief_limit=data["brief_limit"],
        default_rules_file=str(data.get("default_rules_file") or ""),
        files=resolved_files,
    )


def today_str(date: str | None = None) -> str:
    if date is None:
        return dt.date.today().isoformat()
    if not DATE_RE.match(date):
        raise StoreError(f"Date must be YYYY-MM-DD, got {date!r}")
    try:
        dt.date.fromisoformat(date)
    except ValueError as exc:
        raise StoreError(f"Invalid calendar date: {date}") from exc
    return date


def normalize_tag(tag: str) -> str:
    cleaned = "-".join(words(tag))
    if not cleaned:
        raise StoreError(f"Tag must contain letters or digits, got {tag!r}")
    return cleaned


def esc(text: str) -> str:
    collapsed = re.sub(r"\s*[\r\n]+\s*", " / ", (text or "").strip())
    escaped = collapsed.replace("\\", "\\\\").replace("|", "\\|")
    return escaped or "-"


def unesc(text: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            out.append(text[i + 1])
            i += 2
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def split_row(line: str) -> list[str] | None:
    if not line.startswith("- "):
        return None
    body = line[2:]
    fields: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            cur.append(body[i : i + 2])
            i += 2
            continue
        if ch == "|":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    fields.append("".join(cur))
    return [unesc(field.strip()) for field in fields]


def fmt_row(fields: Sequence[str]) -> str:
    return "- " + " | ".join(esc(str(f)) for f in fields)


def header_text(kind: str) -> str:
    return "\n".join(HEADERS[kind]) + "\n\n"


def validate_row(kind: str, fields: list[str] | None) -> str | None:
    if fields is None:
        return "not a row (rows start with '- ')"
    expected = WIDTHS[kind]
    if len(fields) != expected:
        return f"expected {expected} fields, got {len(fields)}"
    if not ID_PATTERNS[kind].match(fields[0]):
        return f"bad id {fields[0]!r}"
    try:
        today_str(fields[1])
    except StoreError:
        return f"bad date {fields[1]!r}"
    if kind == "decisions":
        state = fields[6]
        if state not in ("current", "once") and not re.match(r"^replaced by D-\d{8}-\d{2,}$", state):
            return f"bad decision state {state!r}"
    elif kind == "misses":
        if not fields[2] or fields[2] != "-".join(words(fields[2])):
            return f"bad tag {fields[2]!r}"
        state = fields[7]
        if state not in ("open", "dropped") and not state.startswith(("promoted:", "fixed:")):
            return f"bad miss state {state!r}"
    elif kind == "candidates":
        if not fields[2] or fields[2] != "-".join(words(fields[2])):
            return f"bad tag {fields[2]!r}"
        if not fields[6].isdecimal() or len(fields[6]) > 12 or int(fields[6]) < 1:
            return f"bad seen_count {fields[6]!r}"
        try:
            today_str(fields[7])
        except StoreError:
            return f"bad last_seen date {fields[7]!r}"
        state = fields[8]
        if state not in ("watching", "ready", "dropped") and not state.startswith(("asked:", "promoted:")):
            return f"bad candidate state {state!r}"
    elif kind == "promoted":
        if not fields[2] or fields[2] != "-".join(words(fields[2])):
            return f"bad tag {fields[2]!r}"
        if fields[6] not in ("active", "retired"):
            return f"bad promoted state {fields[6]!r}"
    return None


def parse_rows(text: str, kind: str) -> tuple[list[tuple[int, list[str]]], list[tuple[int, str]]]:
    rows: list[tuple[int, list[str]]] = []
    bad: list[tuple[int, str]] = []
    lines = text.splitlines()
    if lines[:3] != HEADERS[kind]:
        return [], [(1, f"expected Knowloop {kind} header")]
    ids = set()
    for line_no, line in enumerate(lines, 1):
        if line_no <= 3 or not line.strip():
            continue
        fields = split_row(line)
        problem = validate_row(kind, fields)
        if problem:
            bad.append((line_no, problem))
        elif fields is not None:
            if fields[0] in ids:
                bad.append((line_no, f"duplicate id {fields[0]}"))
            ids.add(fields[0])
            rows.append((line_no, fields))
    return rows, bad


def read_rows(cfg: StoreConfig, kind: str) -> list[list[str]]:
    path = cfg.path_for(kind)
    if not path.exists():
        return []
    rows, bad = parse_rows(path.read_text(encoding="utf-8"), kind)
    if bad:
        line_no, problem = bad[0]
        raise StoreError(f"Parse error in {path} line {line_no}: {problem}")
    return [fields for _, fields in rows]


def next_id(cfg: StoreConfig, kind: str, date: str) -> str:
    day = date.replace("-", "")
    prefix = PREFIXES[kind]
    existing = {row[0] for row in read_rows(cfg, kind)}
    seq = 1
    while f"{prefix}-{day}-{seq:02d}" in existing:
        seq += 1
    return f"{prefix}-{day}-{seq:02d}"


def safe_write_store(
    cfg: StoreConfig,
    kind: str,
    transform: Callable[[str], str],
    dry_run: bool = False,
    edits: Edits | None = None,
) -> tuple[str, str]:
    """Validate a change and commit it alone or stage it for a larger edit."""
    path = cfg.path_for(kind)
    original = snapshot(path)
    before = original.decode("utf-8") if original is not None else header_text(kind)
    after = transform(before)
    _, bad = parse_rows(after, kind)
    if bad:
        raise StoreError(f"Refusing to write invalid rows to {path}: {bad[0]}")
    if not dry_run and after != before:
        batch = edits if edits is not None else Edits()
        batch.add(path, original, after)
        if edits is None:
            batch.commit()
    return before, after


def append_row_text(text: str, fields: Sequence[str]) -> str:
    if text and not text.endswith("\n"):
        text += "\n"
    return text + fmt_row(fields) + "\n"


def update_row_by_id(text: str, kind: str, row_id: str, updater: Callable[[list[str]], list[str]]) -> str:
    lines = text.splitlines()
    found = False
    out: list[str] = []
    for idx, line in enumerate(lines, 1):
        if idx > 3 and line.strip():
            fields = split_row(line)
            if fields is not None and len(fields) == WIDTHS[kind] and fields[0] == row_id:
                updated = updater(list(fields))
                out.append(fmt_row(updated))
                found = True
                continue
        out.append(line)
    if not found:
        raise StoreError(f"Row {row_id} not found in {kind}")
    return "\n".join(out) + "\n"


def check_store(cfg: StoreConfig) -> list[str]:
    problems: list[str] = []
    for kind in ("decisions", "misses", "candidates", "promoted"):
        path = cfg.path_for(kind)
        if not path.exists():
            continue
        rows, bad = parse_rows(path.read_text(encoding="utf-8"), kind)
        for line_no, msg in bad:
            problems.append(f"{path.name}:{line_no}: {msg}")
        seen_ids = set()
        for line_no, fields in rows:
            rid = fields[0]
            seen_ids.add(rid)
        if kind == "decisions":
            for line_no, fields in rows:
                match = re.match(r"^replaced by (D-\d{8}-\d{2,})$", fields[6])
                if match and match.group(1) not in seen_ids:
                    problems.append(f"{path.name}:{line_no}: missing replacement target {match.group(1)}")
    return problems
