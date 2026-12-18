"""Plain-Markdown row storage, config resolution, and safe backup-and-verify writes."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TAG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

ID_PATTERNS: Dict[str, re.Pattern[str]] = {
    "decisions": re.compile(r"^D-\d{8}-\d{2,}$"),
    "misses": re.compile(r"^M-\d{8}-\d{2,}$"),
    "candidates": re.compile(r"^K-\d{8}-\d{2,}$"),
    "promoted": re.compile(r"^R-\d{8}-\d{2,}$"),
}

PREFIXES: Dict[str, str] = {
    "decisions": "D",
    "misses": "M",
    "candidates": "K",
    "promoted": "R",
}

WIDTHS: Dict[str, int] = {
    "decisions": 7,   # id | date | topics | question | answer | owner | state
    "misses": 8,      # id | date | tag | area | what_went_wrong | user_correction | rule_ref | state
    "candidates": 9,  # id | date | tag | pattern | proposed_rule | target_owner | seen_count | last_seen | state
    "promoted": 7,    # id | date | tag | rule | target_file | source_ids | state
}

HEADERS: Dict[str, List[str]] = {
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

DEFAULT_FILES: Dict[str, str] = {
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


class StoreError(Exception):
    """Raised when store validation or write verification fails."""


@dataclass
class StoreConfig:
    home: Path
    miss_threshold: int
    candidate_threshold: int
    brief_limit: int
    default_rules_file: str
    files: Dict[str, Path]

    def path_for(self, kind: str) -> Path:
        return self.files[kind]


def resolve_home(home: Optional[str] = None) -> Path:
    raw = home or os.environ.get("KNOWLOOP_HOME") or "~/.knowloop"
    return Path(raw).expanduser().resolve()


def load_config(home: Optional[str] = None) -> StoreConfig:
    root = resolve_home(home)
    cfg_path = root / "config.json"
    data = dict(DEFAULT_CONFIG)
    file_map = dict(DEFAULT_FILES)
    if cfg_path.exists():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise StoreError(f"Invalid config JSON in {cfg_path}: {exc}") from exc
        if isinstance(loaded, dict):
            for key in ("miss_threshold", "candidate_threshold", "brief_limit", "default_rules_file"):
                if key in loaded:
                    data[key] = loaded[key]
            if isinstance(loaded.get("files"), dict):
                file_map.update(loaded["files"])

    resolved_files: Dict[str, Path] = {}
    for kind, rel_or_abs in file_map.items():
        p = Path(rel_or_abs).expanduser()
        resolved_files[kind] = p if p.is_absolute() else (root / p)

    return StoreConfig(
        home=root,
        miss_threshold=max(2, int(data["miss_threshold"])),
        candidate_threshold=max(2, int(data["candidate_threshold"])),
        brief_limit=max(4, int(data["brief_limit"])),
        default_rules_file=str(data.get("default_rules_file") or ""),
        files=resolved_files,
    )


def today_str(date: Optional[str] = None) -> str:
    if date is None:
        return dt.date.today().isoformat()
    if not DATE_RE.match(date):
        raise StoreError(f"Date must be YYYY-MM-DD, got {date!r}")
    return date


def normalize_tag(tag: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", (tag or "").strip().lower()).strip("-")
    if not cleaned or not TAG_RE.match(cleaned):
        raise StoreError(f"Tag must contain letters or digits, got {tag!r}")
    return cleaned


def esc(text: str) -> str:
    collapsed = re.sub(r"\s*[\r\n]+\s*", " / ", (text or "").strip())
    escaped = collapsed.replace("\\", "\\\\").replace("|", "\\|")
    return escaped or "-"


def unesc(text: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text):
            out.append(text[i + 1])
            i += 2
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def split_row(line: str) -> Optional[List[str]]:
    if not line.startswith("- "):
        return None
    body = line[2:]
    fields: List[str] = []
    cur: List[str] = []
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


def validate_row(kind: str, fields: Optional[List[str]]) -> Optional[str]:
    if fields is None:
        return "not a row (rows start with '- ')"
    expected = WIDTHS[kind]
    if len(fields) != expected:
        return f"expected {expected} fields, got {len(fields)}"
    if not ID_PATTERNS[kind].match(fields[0]):
        return f"bad id {fields[0]!r}"
    if not DATE_RE.match(fields[1]):
        return f"bad date {fields[1]!r}"
    if kind == "decisions":
        state = fields[6]
        if state not in ("current", "once") and not re.match(r"^replaced by D-\d{8}-\d{2,}$", state):
            return f"bad decision state {state!r}"
    elif kind == "misses":
        if not TAG_RE.match(fields[2]):
            return f"bad tag {fields[2]!r}"
        state = fields[7]
        if state not in ("open", "dropped") and not state.startswith(("promoted:", "fixed:")):
            return f"bad miss state {state!r}"
    elif kind == "candidates":
        if not TAG_RE.match(fields[2]):
            return f"bad tag {fields[2]!r}"
        if not fields[6].isdigit() or int(fields[6]) < 1:
            return f"bad seen_count {fields[6]!r}"
        if not DATE_RE.match(fields[7]):
            return f"bad last_seen date {fields[7]!r}"
        state = fields[8]
        if state not in ("watching", "ready", "dropped") and not state.startswith(("asked:", "promoted:")):
            return f"bad candidate state {state!r}"
    elif kind == "promoted":
        if not TAG_RE.match(fields[2]):
            return f"bad tag {fields[2]!r}"
        if fields[6] not in ("active", "retired"):
            return f"bad promoted state {fields[6]!r}"
    return None


def parse_rows(text: str, kind: str) -> Tuple[List[Tuple[int, List[str]]], List[Tuple[int, str]]]:
    rows: List[Tuple[int, List[str]]] = []
    bad: List[Tuple[int, str]] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if line_no <= 3 or not line.strip():
            continue
        fields = split_row(line)
        problem = validate_row(kind, fields)
        if problem:
            bad.append((line_no, problem))
        elif fields is not None:
            rows.append((line_no, fields))
    return rows, bad


def read_rows(cfg: StoreConfig, kind: str) -> List[List[str]]:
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
) -> Tuple[str, str]:
    """Safely update a store file with backup, re-read, and post-write verification."""
    path = cfg.path_for(kind)
    existed = path.exists()
    before = path.read_text(encoding="utf-8") if existed else header_text(kind)
    after = transform(before)

    # Validate transformed output before touching disk.
    _, bad_preview = parse_rows(after, kind)
    if bad_preview:
        raise StoreError(f"Refusing to write invalid rows to {path}: {bad_preview[0]}")

    if dry_run or after == before:
        return before, after

    path.parent.mkdir(parents=True, exist_ok=True)
    backup: Optional[Path] = None
    if existed:
        token = f"{os.getpid()}.{secrets.token_hex(4)}"
        backup = path.with_name(f"{path.name}.bak.knowloop.{token}")
        shutil.copy2(path, backup)

    try:
        current = path.read_text(encoding="utf-8") if existed else header_text(kind)
        final_text = transform(current)
        path.write_text(final_text, encoding="utf-8")
        readback = path.read_text(encoding="utf-8")
        if readback != final_text:
            raise StoreError(f"Readback mismatch after writing {path}")
        _, bad = parse_rows(readback, kind)
        if bad:
            raise StoreError(f"Post-write parse error in {path}: {bad[0]}")
        if backup and backup.exists():
            backup.unlink()
        return current, final_text
    except Exception:
        if backup and backup.exists():
            shutil.copy2(backup, path)
            backup.unlink()
        raise


def append_row_text(text: str, fields: Sequence[str]) -> str:
    if text and not text.endswith("\n"):
        text += "\n"
    return text + fmt_row(fields) + "\n"


def update_row_by_id(text: str, kind: str, row_id: str, updater: Callable[[List[str]], List[str]]) -> str:
    lines = text.splitlines()
    found = False
    out: List[str] = []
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


def check_store(cfg: StoreConfig) -> List[str]:
    problems: List[str] = []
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
            if rid in seen_ids:
                problems.append(f"{path.name}:{line_no}: duplicate id {rid}")
            seen_ids.add(rid)
        if kind == "decisions":
            for line_no, fields in rows:
                match = re.match(r"^replaced by (D-\d{8}-\d{2,})$", fields[6])
                if match and match.group(1) not in seen_ids:
                    problems.append(f"{path.name}:{line_no}: missing replacement target {match.group(1)}")
    return problems
