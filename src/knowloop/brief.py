"""Compact context recall (`knowloop brief`) capped to avoid prompt bloat."""

from __future__ import annotations

from typing import List, Tuple

from .detector import pending_repeats, tokens
from .store import StoreConfig, read_rows


def _score(query_tokens: set[str], text: str, recency_idx: int, total: int) -> float:
    item_tokens = tokens(text)
    if not query_tokens or not item_tokens:
        return 0.0
    overlap = len(query_tokens & item_tokens)
    if overlap == 0:
        return 0.0
    coverage = overlap / len(query_tokens)
    recency_bonus = 0.05 * ((recency_idx + 1) / max(1, total))
    return overlap + coverage + recency_bonus


def build_brief(cfg: StoreConfig, request: str, limit: int | None = None) -> List[str]:
    """Return at most `limit` compact lines relevant to `request`."""
    cap = limit or cfg.brief_limit
    q_tokens = tokens(request)
    scored: List[Tuple[float, str]] = []

    # Active promoted rules (highest priority boost).
    promoted = [r for r in read_rows(cfg, "promoted") if r[6] == "active"]
    for idx, row in enumerate(promoted):
        score = _score(q_tokens, f"{row[2]} {row[3]}", idx, len(promoted))
        if score > 0:
            scored.append((score + 0.5, f"[rule {row[0]} | {row[2]}] {row[3]}"))

    # Current decisions.
    decisions = [r for r in read_rows(cfg, "decisions") if r[6] == "current"]
    for idx, row in enumerate(decisions):
        score = _score(q_tokens, f"{row[2]} {row[3]} {row[4]}", idx, len(decisions))
        if score > 0:
            scored.append((score + 0.25, f"[decision {row[0]} | {row[2]}] {row[4]}"))

    # Open misses.
    misses = [r for r in read_rows(cfg, "misses") if r[7] == "open"]
    for idx, row in enumerate(misses):
        score = _score(q_tokens, f"{row[2]} {row[3]} {row[4]} {row[5]}", idx, len(misses))
        if score > 0:
            scored.append((score, f"[miss {row[0]} | {row[2]}] {row[4]} (fix: {row[5]})"))

    scored.sort(key=lambda item: item[0], reverse=True)
    notices = pending_repeats(cfg)
    reserve = 1 if notices else 0
    lines = [line for _, line in scored[: max(1, cap - reserve)]]

    if notices:
        lines.append(
            f"[repeats] {len(notices)} pending repeat/regression item(s); run `knowloop repeats` at a natural pause."
        )
    return lines[:cap]
