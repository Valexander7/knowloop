"""Command-line interface for knowloop."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import asdict

from . import __version__
from .brief import build_brief
from .detector import (
    evaluate_miss,
    find_matching_candidate,
    find_matching_open_misses,
    format_notice,
    pending_repeats,
)
from .init_cmd import AGENT_SNIPPET, instruction_path, run_init
from .store import (
    StoreConfig,
    StoreError,
    append_row_text,
    check_store,
    load_config,
    next_id,
    normalize_tag,
    read_rows,
    safe_write_store,
    today_str,
    update_row_by_id,
)
from .writes import Edits, snapshot, writer_lock


def cmd_demo():
    """Replay the real CLI against disposable data, even with a broken user config."""
    with tempfile.TemporaryDirectory(prefix="knowloop-demo-") as home:
        print("Knowloop demo | temporary notes only")
        miss = ["miss", "--tag", "skipped-tests", "--correction", "Run pytest before reporting a fix"]
        for label, command in [
            ("First correction", [*miss, "--what", "Skipped pytest on the parser"]),
            ("Same problem elsewhere", [*miss, "--what", "Skipped pytest on the API"]),
            ("You approve a rule", ["promote", "M-20260101-01"]),
            ("Next task", ["brief", "pytest"]),
            ("Another slip", [*miss, "--what", "Skipped pytest on the CLI"]),
        ]:
            print(f"\n{label}")
            if command[0] != "brief":
                command += ["--date", "2026-01-01"]
            result = main(["--home", home, *command])
            if result:
                return result
    print("\nDemo removed. Run knowloop init to start your own store.")
    return 0


def cmd_init(cfg: StoreConfig, args: argparse.Namespace) -> int:
    messages = run_init(cfg, write_snippet_to=args.write_snippet, dry_run=args.dry_run)
    for msg in messages:
        print(msg)
    if not messages:
        print(f"Already initialized at {cfg.home}")
    if not args.write_snippet or args.print_snippet:
        print("\nAdd this block to your AGENTS.md or CLAUDE.md:\n")
        print(AGENT_SNIPPET)
    return 0


def cmd_add(cfg: StoreConfig, args: argparse.Namespace) -> int:
    date = today_str(args.date)
    existing = read_rows(cfg, "decisions")
    if args.replaces and not any(r[0] == args.replaces and r[6] == "current" for r in existing):
        raise StoreError(f"No current decision {args.replaces}")
    for row in existing:
        if (
            row[6] == "current"
            and row[3].lower() == args.q.strip().lower()
            and row[4].lower() == args.a.strip().lower()
        ):
            print(f"Already saved: {row[0]}")
            return 0

    new_id = next_id(cfg, "decisions", date)
    state = "once" if args.once else "current"
    owner = args.owner or "-"
    row = [new_id, date, args.topic, args.q, args.a, owner, state]

    def transform(text: str) -> str:
        updated = text
        if args.replaces:
            updated = update_row_by_id(
                updated,
                "decisions",
                args.replaces,
                lambda f: [f[0], f[1], f[2], f[3], f[4], f[5], f"replaced by {new_id}"],
            )
        return append_row_text(updated, row)

    safe_write_store(cfg, "decisions", transform, dry_run=args.dry_run)
    prefix = "[dry-run] Would save" if args.dry_run else "Saved"
    print(f"{prefix}: {new_id} ({args.topic})")
    return 0


def cmd_miss(cfg: StoreConfig, args: argparse.Namespace) -> int:
    date = today_str(args.date)
    tag = normalize_tag(args.tag)
    area = args.area or "general"
    read_rows(cfg, "promoted")  # Validate before writing a miss that needs a regression check.
    new_id = next_id(cfg, "misses", date)
    row = [new_id, date, tag, area, args.what, args.correction, "-", "open"]

    safe_write_store(cfg, "misses", lambda text: append_row_text(text, row), dry_run=args.dry_run)
    prefix = "[dry-run] Would save" if args.dry_run else "Saved"
    print(f"{prefix}: {new_id} (tag: {tag})")

    if not args.dry_run:
        notice = evaluate_miss(cfg, row)
        if notice:
            print(format_notice(notice))
    return 0


def cmd_candidate(cfg: StoreConfig, args: argparse.Namespace) -> int:
    date = today_str(args.date)
    tag = normalize_tag(args.tag)
    owner = args.owner or cfg.default_rules_file or "AGENTS.md"
    matched = find_matching_candidate(cfg, tag, f"{args.pattern} {args.rule}")

    if matched:
        cid = matched[0]
        new_count = int(matched[6]) + 1
        old_state = matched[8]
        # Re-open to ready if count crosses threshold and was not already asked today.
        if new_count >= cfg.candidate_threshold:
            new_state = "ready"
        else:
            new_state = old_state if old_state.startswith("asked:") else "watching"

        safe_write_store(
            cfg,
            "candidates",
            lambda text: update_row_by_id(
                text,
                "candidates",
                cid,
                lambda f: [f[0], f[1], f[2], f[3], f[4], f[5], str(new_count), date, new_state],
            ),
            dry_run=args.dry_run,
        )
        prefix = "[dry-run] Would update" if args.dry_run else "Updated"
        print(f"{prefix}: {cid} (seen {new_count}/{cfg.candidate_threshold})")
        if not args.dry_run and new_state == "ready":
            print(
                f"REPEAT ({new_count}x): Candidate {cid} is ready (tag: {matched[2]}). "
                f"Ask the user: promote to a rule, adjust, or drop."
            )
        return 0

    cid = next_id(cfg, "candidates", date)
    row = [cid, date, tag, args.pattern, args.rule, owner, "1", date, "watching"]
    safe_write_store(cfg, "candidates", lambda text: append_row_text(text, row), dry_run=args.dry_run)
    prefix = "[dry-run] Would save" if args.dry_run else "Saved"
    print(f"{prefix}: {cid} (seen 1/{cfg.candidate_threshold})")
    return 0


def cmd_brief(cfg: StoreConfig, args: argparse.Namespace) -> int:
    if args.limit is not None and args.limit < 1:
        raise StoreError("--limit must be positive")
    lines = build_brief(cfg, args.request, limit=args.limit)
    if args.json:
        print(json.dumps({"lines": lines}))
        return 0
    if not lines:
        print("No matching decisions, rules, or open misses.")
        return 0
    for line in lines:
        print(line)
    return 0


def cmd_repeats(cfg: StoreConfig, args: argparse.Namespace) -> int:
    notices = pending_repeats(cfg)
    if args.json:
        print(json.dumps({"notices": [asdict(item) for item in notices]}))
        return 0
    if not notices:
        print("No repeats or regressions waiting for review.")
        return 0
    for idx, notice in enumerate(notices, 1):
        print(f"{idx}. {format_notice(notice)}")
    return 0


def cmd_promote(cfg: StoreConfig, args: argparse.Namespace) -> int:
    date = today_str(args.date)
    source_id = args.id.strip()
    target_file = args.target or cfg.default_rules_file or "AGENTS.md"
    rule_id = next_id(cfg, "promoted", date)

    if source_id.startswith("K-"):
        rows = read_rows(cfg, "candidates")
        match = next((r for r in rows if r[0] == source_id), None)
        if not match:
            raise StoreError(f"Candidate {source_id} not found")
        if match[-1].startswith(("promoted:", "fixed:")) or match[-1] == "dropped":
            raise StoreError(f"{source_id} is already closed")
        tag = normalize_tag(args.tag) if args.tag else match[2]
        if not args.target and match[5] not in ("", "-", target_file):
            if args.append:
                raise StoreError("Confirm the candidate destination with --target before appending")
            target_file = match[5]
        rule_text = args.rule or match[4]
        source_ids = [source_id]
        source_kind = "candidates"
    elif source_id.startswith("M-"):
        rows = read_rows(cfg, "misses")
        match = next((r for r in rows if r[0] == source_id), None)
        if not match:
            raise StoreError(f"Miss {source_id} not found")
        if match[-1].startswith(("promoted:", "fixed:")) or match[-1] == "dropped":
            raise StoreError(f"{source_id} is already closed")
        tag = normalize_tag(args.tag) if args.tag else match[2]
        rule_text = args.rule or match[5]
        # Promote all matching open misses in the same cluster together.
        cluster = find_matching_open_misses(cfg, match[2], match[3], f"{match[4]} {match[5]}")
        source_ids = [r[0] for r in cluster] if cluster else [source_id]
        if source_id not in source_ids:
            source_ids.insert(0, source_id)
        source_kind = "misses"
    else:
        raise StoreError(f"Expected a miss ID (M-...) or candidate ID (K-...), got {source_id!r}")

    rule_text = " / ".join(rule_text.strip().splitlines())
    if not rule_text or rule_text == "-":
        raise StoreError("Please pass --rule with the permanent rule wording.")

    edits = Edits()
    promoted_row = [rule_id, date, tag, rule_text, target_file, ",".join(source_ids), "active"]
    safe_write_store(
        cfg, "promoted", lambda text: append_row_text(text, promoted_row), dry_run=args.dry_run, edits=edits
    )

    if source_kind == "candidates":
        safe_write_store(
            cfg,
            "candidates",
            lambda text: update_row_by_id(
                text,
                "candidates",
                source_id,
                lambda f: [f[0], f[1], f[2], f[3], f[4], target_file, f[6], date, f"promoted:{rule_id}"],
            ),
            dry_run=args.dry_run,
            edits=edits,
        )
    else:

        def mark_misses(text: str) -> str:
            updated = text
            for mid in source_ids:
                updated = update_row_by_id(
                    updated,
                    "misses",
                    mid,
                    lambda f: [f[0], f[1], f[2], f[3], f[4], f[5], rule_id, f"promoted:{rule_id}"],
                )
            return updated

        safe_write_store(cfg, "misses", mark_misses, dry_run=args.dry_run, edits=edits)

    if args.append:
        target = instruction_path(cfg, target_file)
        original = snapshot(target)
        current = (original or b"").decode("utf-8")
        newline = "\r\n" if "\r\n" in current else "\n"
        sep = newline if current and not current.endswith("\n") else ""
        edits.add(target, original, current + sep + f"- {rule_text} ({rule_id})" + newline)
    if not args.dry_run:
        edits.commit()

    prefix = "[dry-run] Would promote" if args.dry_run else "Promoted"
    print(f"{prefix}: {rule_id} from {', '.join(source_ids)}")
    if args.dry_run:
        print(f"Rule: {rule_text}")
    if args.append:
        action = "[dry-run] Would append to" if args.dry_run else "Appended to"
        print(f"{action} {target}")
    return 0


def cmd_drop(cfg: StoreConfig, args: argparse.Namespace) -> int:
    row_id = args.id.strip()
    if row_id.startswith(("K-", "M-")):
        kind = "candidates" if row_id.startswith("K-") else "misses"
        for row in read_rows(cfg, kind):
            if row[0] == row_id and row[-1].startswith(("promoted:", "fixed:")):
                raise StoreError(f"{row_id} is already closed")
    if row_id.startswith("K-"):
        safe_write_store(
            cfg,
            "candidates",
            lambda text: update_row_by_id(
                text,
                "candidates",
                row_id,
                lambda f: [f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], "dropped"],
            ),
            dry_run=args.dry_run,
        )
    elif row_id.startswith("M-"):
        safe_write_store(
            cfg,
            "misses",
            lambda text: update_row_by_id(
                text, "misses", row_id, lambda f: [f[0], f[1], f[2], f[3], f[4], f[5], f[6], "dropped"]
            ),
            dry_run=args.dry_run,
        )
    else:
        raise StoreError(f"Expected a miss ID (M-...) or candidate ID (K-...), got {row_id!r}")
    prefix = "[dry-run] Would drop" if args.dry_run else "Dropped"
    print(f"{prefix}: {row_id}")
    return 0


def cmd_snooze(cfg: StoreConfig, args: argparse.Namespace) -> int:
    date = today_str(args.date)
    row_id = args.id.strip()
    if not row_id.startswith("K-"):
        raise StoreError(f"Snooze expects a candidate ID (K-...), got {row_id!r}")
    for row in read_rows(cfg, "candidates"):
        if row[0] == row_id and row[-1] != "ready":
            raise StoreError(f"{row_id} is not ready for review")
    safe_write_store(
        cfg,
        "candidates",
        lambda text: update_row_by_id(
            text,
            "candidates",
            row_id,
            lambda f: [f[0], f[1], f[2], f[3], f[4], f[5], f[6], f[7], f"asked:{date}"],
        ),
        dry_run=args.dry_run,
    )
    prefix = "[dry-run] Would snooze" if args.dry_run else "Snoozed"
    print(f"{prefix}: {row_id} (quiet until it repeats again)")
    return 0


def cmd_check(cfg: StoreConfig, _args: argparse.Namespace) -> int:
    problems = check_store(cfg)
    if problems:
        for prob in problems:
            print(f"ERROR: {prob}")
        return 1
    print(f"OK: store valid at {cfg.home}")
    return 0


def cmd_status(cfg: StoreConfig, _args: argparse.Namespace) -> int:
    decisions = [r for r in read_rows(cfg, "decisions") if r[6] == "current"]
    open_misses = [r for r in read_rows(cfg, "misses") if r[7] == "open"]
    watching = [r for r in read_rows(cfg, "candidates") if r[8] == "watching"]
    promoted = [r for r in read_rows(cfg, "promoted") if r[6] == "active"]
    notices = pending_repeats(cfg)
    print(f"Store: {cfg.home}")
    print(f"Decisions: {len(decisions)} current")
    print(f"Open misses: {len(open_misses)}")
    print(f"Watching candidates: {len(watching)}")
    print(f"Promoted rules: {len(promoted)} active")
    print(f"Pending repeats/regressions: {len(notices)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="knowloop",
        description="Local Markdown memory for AI agents. Spot repeated corrections and review rules.",
    )
    parser.add_argument("--version", action="version", version=f"knowloop {__version__}")
    parser.add_argument("--home", help="Override store directory (default: ~/.knowloop or $KNOWLOOP_HOME)")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("demo", help="Try the full loop in a temporary store")

    p_init = sub.add_parser("init", help="Initialize ~/.knowloop and print or install the agent snippet")
    p_init.add_argument(
        "--write-snippet", metavar="PATH", help="Add/update the knowloop block in AGENTS.md or CLAUDE.md"
    )
    p_init.add_argument(
        "--print-snippet", action="store_true", help="Also print the snippet even with --write-snippet"
    )
    p_init.add_argument("--dry-run", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_add = sub.add_parser("add", help="Save a durable user preference or decision")
    p_add.add_argument("--q", required=True, help="Question or decision context")
    p_add.add_argument("--a", required=True, help="User's answer or preference")
    p_add.add_argument("--topic", required=True, help="Short comma-separated topics")
    p_add.add_argument("--owner", help="Optional owning file pointer")
    replacement = p_add.add_mutually_exclusive_group()
    replacement.add_argument("--replaces", help="Prior decision ID replaced by this one")
    replacement.add_argument(
        "--once", action="store_true", help="Log as a one-time choice excluded from brief"
    )
    p_add.add_argument("--date", help="Override YYYY-MM-DD date")
    p_add.add_argument("--dry-run", action="store_true")
    p_add.set_defaults(func=cmd_add)

    p_miss = sub.add_parser("miss", help="Log an AI mistake quietly; flags repeats and rule regressions")
    p_miss.add_argument("--tag", required=True, help="Short cause tag, e.g. skipped-tests or assumed-fact")
    p_miss.add_argument("--what", required=True, help="What went wrong")
    p_miss.add_argument("--correction", required=True, help="What the user corrected or wants instead")
    p_miss.add_argument("--area", help="Workflow, repo, or skill area")
    p_miss.add_argument("--date", help="Override YYYY-MM-DD date")
    p_miss.add_argument("--dry-run", action="store_true")
    p_miss.set_defaults(func=cmd_miss)

    p_cand = sub.add_parser("candidate", help="Park an unproven pattern; flags once it repeats enough")
    p_cand.add_argument("--tag", required=True, help="Short pattern tag")
    p_cand.add_argument("--pattern", required=True, help="Observed recurring pattern")
    p_cand.add_argument("--rule", required=True, help="Proposed rule if it keeps repeating")
    p_cand.add_argument("--owner", help="Intended target rules file")
    p_cand.add_argument("--date", help="Override YYYY-MM-DD date")
    p_cand.add_argument("--dry-run", action="store_true")
    p_cand.set_defaults(func=cmd_candidate)

    p_brief = sub.add_parser("brief", help="Fetch compact matching rules, decisions, and open misses")
    p_brief.add_argument("request", help="Current task or topic description")
    p_brief.add_argument("--limit", type=int, help="Max lines to return")
    p_brief.add_argument("--json", action="store_true", help="Return a JSON object with a lines array")
    p_brief.set_defaults(func=cmd_brief)

    p_rep = sub.add_parser("repeats", help="List pending repeat clusters, ready candidates, and regressions")
    p_rep.add_argument("--json", action="store_true", help="Return a JSON object with a notices array")
    p_rep.set_defaults(func=cmd_repeats)

    p_prom = sub.add_parser("promote", help="Promote a repeated miss or candidate into an active rule")
    p_prom.add_argument("id", help="Miss ID (M-...) or Candidate ID (K-...)")
    p_prom.add_argument("--rule", help="Final rule wording (defaults to candidate rule or miss correction)")
    p_prom.add_argument("--tag", help="Override tag for regression matching")
    p_prom.add_argument("--target", help="Target rules file, e.g. ~/.claude/CLAUDE.md or AGENTS.md")
    p_prom.add_argument("--append", action="store_true", help="Also append the rule bullet to --target")
    p_prom.add_argument("--date", help="Override YYYY-MM-DD date")
    p_prom.add_argument("--dry-run", action="store_true")
    p_prom.set_defaults(func=cmd_promote)

    p_drop = sub.add_parser("drop", help="Drop a miss or candidate so it stops flagging")
    p_drop.add_argument("id", help="Miss ID (M-...) or Candidate ID (K-...)")
    p_drop.add_argument("--dry-run", action="store_true")
    p_drop.set_defaults(func=cmd_drop)

    p_snooze = sub.add_parser("snooze", help="Silence a ready candidate until it repeats again")
    p_snooze.add_argument("id", help="Candidate ID (K-...)")
    p_snooze.add_argument("--date", help="Override YYYY-MM-DD date")
    p_snooze.add_argument("--dry-run", action="store_true")
    p_snooze.set_defaults(func=cmd_snooze)

    p_check = sub.add_parser("check", help="Validate all Markdown store files")
    p_check.set_defaults(func=cmd_check)

    p_status = sub.add_parser("status", help="Show a short summary of the store")
    p_status.set_defaults(func=cmd_status)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            return cmd_demo()
        cfg = load_config(args.home)
        if hasattr(args, "dry_run") and not args.dry_run:
            with writer_lock(cfg.home):
                return args.func(cfg, args)
        return args.func(cfg, args)
    except (StoreError, OSError, UnicodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
