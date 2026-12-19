"""Quiet repeat detector and promoted-rule regression checker."""

from __future__ import annotations

import difflib
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from .store import StoreConfig, read_rows
from .words import words

STOPWORDS: set[str] = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "but",
    "for",
    "nor",
    "so",
    "yet",
    "to",
    "of",
    "in",
    "on",
    "at",
    "by",
    "with",
    "from",
    "into",
    "about",
    "over",
    "under",
    "this",
    "that",
    "these",
    "those",
    "it",
    "its",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "being",
    "do",
    "does",
    "did",
    "done",
    "have",
    "has",
    "had",
    "my",
    "your",
    "our",
    "his",
    "her",
    "their",
    "me",
    "you",
    "we",
    "they",
    "i",
    "can",
    "could",
    "should",
    "would",
    "will",
    "shall",
    "may",
    "might",
    "must",
    "not",
    "no",
    "yes",
    "please",
    "what",
    "which",
    "who",
    "when",
    "where",
    "why",
    "how",
    "all",
    "any",
    "some",
    "each",
    "every",
    "more",
    "most",
    "other",
    "only",
    "same",
    "than",
    "too",
    "very",
    "just",
    "now",
    "then",
    "also",
    "there",
    "here",
    "out",
    "up",
    "down",
    "off",
    "again",
    "once",
    "always",
    "never",
    "before",
    "after",
    "instead",
    "without",
    "using",
    "used",
    "use",
    "make",
    "made",
    "still",
    "agent",
    "ai",
    "assistant",
    "user",
    "file",
    "files",
    "code",
    "thing",
    "stuff",
}

GENERIC_TAGS = {"other", "misc", "general"}


def tokens(text: str) -> set[str]:
    out: set[str] = set()
    for w in words(text):
        if w in STOPWORDS or w.isdecimal() or (w.isascii() and len(w) == 1):
            continue
        if w.isascii():
            if len(w) > 4 and w.endswith("ing"):
                w = w[:-3]
            elif len(w) > 4 and w.endswith("ed"):
                w = w[:-2]
            elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
                w = w[:-1]
        if w not in STOPWORDS:
            out.add(w)
    return out


def text_similarity(a: str, b: str) -> tuple[float, int]:
    ta, tb = tokens(a), tokens(b)
    return _similarity(ta, tb)


def _similarity(ta: set[str], tb: set[str]) -> tuple[float, int]:
    shared = len(ta & tb)
    if not ta or not tb:
        return 0.0, 0
    jaccard = shared / len(ta | tb)
    seq = difflib.SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio()
    return max(jaccard, seq * 0.85), shared


def items_match(tag_a: str, text_a: str, tag_b: str, text_b: str) -> bool:
    return _match(tag_a, tokens(text_a), tag_b, tokens(text_b))


def _match(tag_a, left, tag_b, right):
    same_specific_tag = tag_a == tag_b and tag_a not in GENERIC_TAGS
    if not same_specific_tag and left.isdisjoint(right):
        return False
    score, shared = _similarity(left, right)
    if same_specific_tag:
        return shared >= 1 or score >= 0.30
    return (shared >= 2 and score >= 0.45) or score >= 0.65


@dataclass
class RegressionHit:
    rule_id: str
    tag: str
    rule_text: str
    target_file: str


@dataclass
class RepeatNotice:
    kind: str  # "regression" | "miss-repeat" | "candidate-ready"
    ids: list[str]
    tag: str
    summary: str
    count: int
    target: str = ""
    rule_id: str = ""


def find_regression(cfg: StoreConfig, tag: str, description: str) -> RegressionHit | None:
    """Return an active promoted rule if a new miss violates an existing promoted rule."""
    return _regression(read_rows(cfg, "promoted"), tag, description)


def _regression(promoted, tag, description):
    best: tuple[float, RegressionHit] | None = None
    for row in promoted:
        # id | date | tag | rule | target_file | source_ids | state
        if row[6] != "active":
            continue
        if items_match(tag, description, row[2], row[3]):
            score, _ = text_similarity(description, row[3])
            bonus = 0.25 if (tag == row[2] and tag not in GENERIC_TAGS) else 0.0
            total = score + bonus
            hit = RegressionHit(rule_id=row[0], tag=row[2], rule_text=row[3], target_file=row[4])
            if best is None or total > best[0]:
                best = (total, hit)
    return best[1] if best else None


def _description(area, what, correction=""):
    # The default area is metadata, never evidence that two mistakes are related.
    return " ".join(part for part in (area if area != "general" else "", what, correction) if part)


def find_matching_open_misses(cfg: StoreConfig, tag: str, area: str, what: str) -> list[list[str]]:
    """Find open misses matching the given miss by tag and/or wording similarity."""
    query_text = _description(area, what)
    matches: list[list[str]] = []
    for row in read_rows(cfg, "misses"):
        # id | date | tag | area | what_went_wrong | user_correction | rule_ref | state
        if row[7] != "open":
            continue
        row_text = _description(*row[3:6])
        if items_match(tag, query_text, row[2], row_text):
            matches.append(row)
    return matches


def find_matching_candidate(cfg: StoreConfig, tag: str, pattern: str) -> list[str] | None:
    """Find an existing non-closed candidate matching tag/pattern so count can increment."""
    for row in read_rows(cfg, "candidates"):
        # id | date | tag | pattern | proposed_rule | target_owner | seen_count | last_seen | state
        state = row[8]
        if state == "dropped" or state.startswith("promoted:"):
            continue
        row_text = f"{row[3]} {row[4]}".strip()
        if items_match(tag, pattern, row[2], row_text):
            return row
    return None


def evaluate_miss(cfg: StoreConfig, new_row: Sequence[str]) -> RepeatNotice | None:
    """Check whether a newly saved miss triggers a regression alert or repeat notice."""
    # id | date | tag | area | what_went_wrong | user_correction | rule_ref | state
    tag, area, what, corr = new_row[2], new_row[3], new_row[4], new_row[5]
    combined = _description(area, what, corr)

    regression = find_regression(cfg, tag, combined)
    if regression:
        return RepeatNotice(
            kind="regression",
            ids=[new_row[0]],
            tag=tag,
            summary=regression.rule_text,
            count=1,
            target=regression.target_file,
            rule_id=regression.rule_id,
        )

    matches = find_matching_open_misses(cfg, tag, area, f"{what} {corr}")
    if len(matches) >= cfg.miss_threshold:
        ids = [r[0] for r in matches]
        return RepeatNotice(
            kind="miss-repeat",
            ids=ids,
            tag=tag,
            summary=what,
            count=len(matches),
        )
    return None


def pending_repeats(cfg: StoreConfig) -> list[RepeatNotice]:
    """List all unpromoted repeat clusters and ready candidates waiting on a user decision."""
    notices: list[RepeatNotice] = []

    # 1. Cluster open misses by similarity / specific tag.
    open_misses = [r for r in read_rows(cfg, "misses") if r[7] == "open"]
    # Index by token and specific tag so unrelated pairs need no fuzzy comparison.
    promoted = read_rows(cfg, "promoted")
    descriptions = [_description(*row[3:6]) for row in open_misses]
    terms = [tokens(text) for text in descriptions]
    by_word = defaultdict(set)
    by_tag = defaultdict(set)
    for i, row in enumerate(open_misses):
        for term in terms[i]:
            by_word[term].add(i)
        if row[2] not in GENERIC_TAGS:
            by_tag[row[2]].add(i)

    # Check each miss before grouping. A similar first row can mask a later regression.
    regressions = [_regression(promoted, row[2], descriptions[i]) for i, row in enumerate(open_misses)]
    visited = set()
    for i, row in enumerate(open_misses):
        if i in visited:
            continue
        cluster = [row]
        visited.add(i)
        candidates = set(by_tag[row[2]])
        for term in terms[i]:
            candidates.update(by_word[term])
        for j in sorted(candidates - visited):
            other = open_misses[j]
            if regressions[i] == regressions[j] and _match(row[2], terms[i], other[2], terms[j]):
                cluster.append(other)
                visited.add(j)

        reg = regressions[i]
        if reg:
            notices.append(
                RepeatNotice(
                    kind="regression",
                    ids=[r[0] for r in cluster],
                    tag=row[2],
                    summary=reg.rule_text,
                    count=len(cluster),
                    target=reg.target_file,
                    rule_id=reg.rule_id,
                )
            )
        elif len(cluster) >= cfg.miss_threshold:
            notices.append(
                RepeatNotice(
                    kind="miss-repeat",
                    ids=[r[0] for r in cluster],
                    tag=row[2],
                    summary=cluster[-1][4],
                    count=len(cluster),
                )
            )

    # 2. Ready candidates (not snoozed/asked, promoted, or dropped).
    for row in read_rows(cfg, "candidates"):
        # id | date | tag | pattern | proposed_rule | target_owner | seen_count | last_seen | state
        if row[8] == "ready":
            notices.append(
                RepeatNotice(
                    kind="candidate-ready",
                    ids=[row[0]],
                    tag=row[2],
                    summary=f"{row[3]} -> {row[4]}",
                    count=int(row[6]),
                    target=row[5],
                )
            )

    return notices


def format_notice(notice: RepeatNotice) -> str:
    joined_ids = ", ".join(notice.ids)
    if notice.kind == "regression":
        target_part = (
            f" [rule destination: {notice.target}]" if notice.target and notice.target != "-" else ""
        )
        return (
            f'REGRESSION: Matches promoted rule {notice.rule_id} ("{notice.summary}"){target_part} '
            f"via {joined_ids}. Ask the user: tighten the rule or turn it into an automated check/hook."
        )
    if notice.kind == "miss-repeat":
        return (
            f"REPEAT ({notice.count}x): Similar open misses [{joined_ids}] (tag: {notice.tag}). "
            f"Ask the user: promote to a permanent rule, adjust, or drop."
        )
    return (
        f"REPEAT ({notice.count}x): Candidate {joined_ids} is ready (tag: {notice.tag}). "
        f"Ask the user: promote to a rule, adjust, or drop."
    )
