"""Unit and end-to-end tests for knowloop."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from knowloop import cli
from knowloop.store import esc, fmt_row, split_row, unesc


def run_cli(*argv: str) -> tuple[int, str, str]:
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class TestRowFormat(unittest.TestCase):
    def test_escape_roundtrip_pipes_backslashes_newlines(self) -> None:
        raw = ["D-20261218-01", "2026-12-18", "a|b", "line1\nline2", r"C:\path\|pipe", "-", "current"]
        line = fmt_row(raw)
        parsed = split_row(line)
        self.assertEqual(parsed[0], "D-20261218-01")
        self.assertEqual(parsed[2], "a|b")
        self.assertEqual(parsed[3], "line1 / line2")
        self.assertEqual(parsed[4], r"C:\path\|pipe")
        self.assertEqual(unesc(esc(r"x\|y")), r"x\|y")


class TestKnowloopWorkflows(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "knowhome"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_init_and_idempotent_snippet(self) -> None:
        agents_md = Path(self.tmp.name) / "AGENTS.md"
        agents_md.write_text("# My Rules\n\nExisting line.\n", encoding="utf-8")

        rc, out, _ = run_cli("--home", str(self.home), "init", "--write-snippet", str(agents_md))
        self.assertEqual(rc, 0)
        self.assertIn("Created", out)
        self.assertTrue((self.home / "config.json").exists())
        self.assertTrue((self.home / "decisions.md").exists())

        content1 = agents_md.read_text(encoding="utf-8")
        self.assertIn("<!-- knowloop:start -->", content1)
        self.assertIn("Existing line.", content1)

        # Running init again updates cleanly without duplicating the block.
        rc2, _, _ = run_cli("--home", str(self.home), "init", "--write-snippet", str(agents_md))
        self.assertEqual(rc2, 0)
        content2 = agents_md.read_text(encoding="utf-8")
        self.assertEqual(content2.count("<!-- knowloop:start -->"), 1)
        self.assertEqual(content1, content2)

    def test_add_dedupe_replace_and_brief(self) -> None:
        run_cli("--home", str(self.home), "init")

        rc, out, _ = run_cli(
            "--home", str(self.home), "add",
            "--topic", "python,testing",
            "--q", "Which test command?",
            "--a", "Run pytest -q before finishing",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc, 0)
        self.assertIn("Saved: D-20261218-01", out)

        # Duplicate add does not create a second row.
        rc_dup, out_dup, _ = run_cli(
            "--home", str(self.home), "add",
            "--topic", "python,testing",
            "--q", "Which test command?",
            "--a", "Run pytest -q before finishing",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc_dup, 0)
        self.assertIn("Already saved: D-20261218-01", out_dup)

        # Replace prior decision.
        rc_rep, out_rep, _ = run_cli(
            "--home", str(self.home), "add",
            "--topic", "python,testing",
            "--q", "Which test command?",
            "--a", "Run unittest discover -q before finishing",
            "--replaces", "D-20261218-01",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc_rep, 0)
        self.assertIn("Saved: D-20261218-02", out_rep)

        # Brief returns only the current replacement, not the superseded row.
        rc_b, out_b, _ = run_cli("--home", str(self.home), "brief", "python test command")
        self.assertEqual(rc_b, 0)
        self.assertIn("D-20261218-02", out_b)
        self.assertNotIn("D-20261218-01", out_b)

        rc_chk, out_chk, _ = run_cli("--home", str(self.home), "check")
        self.assertEqual(rc_chk, 0)
        self.assertIn("OK", out_chk)

    def test_miss_quiet_then_repeat_then_promote_then_regression(self) -> None:
        run_cli("--home", str(self.home), "init")
        rules_file = Path(self.tmp.name) / "CLAUDE.md"

        # 1st miss: quiet (no REPEAT or REGRESSION).
        rc1, out1, _ = run_cli(
            "--home", str(self.home), "miss",
            "--tag", "skipped-tests",
            "--area", "backend",
            "--what", "Claimed fix worked without running pytest",
            "--correction", "Run pytest before reporting done",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc1, 0)
        self.assertIn("Saved: M-20261218-01", out1)
        self.assertNotIn("REPEAT", out1)
        self.assertNotIn("REGRESSION", out1)

        # 2nd similar miss: triggers REPEAT (2x).
        rc2, out2, _ = run_cli(
            "--home", str(self.home), "miss",
            "--tag", "skipped-tests",
            "--area", "api",
            "--what", "Edited route without running pytest",
            "--correction", "Always run pytest before replying",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc2, 0)
        self.assertIn("Saved: M-20261218-02", out2)
        self.assertIn("REPEAT (2x)", out2)

        # `repeats` lists the cluster.
        rc_r, out_r, _ = run_cli("--home", str(self.home), "repeats")
        self.assertEqual(rc_r, 0)
        self.assertIn("M-20261218-01", out_r)
        self.assertIn("M-20261218-02", out_r)

        # Promote both misses into one active rule and append to CLAUDE.md.
        rc_p, out_p, _ = run_cli(
            "--home", str(self.home), "promote", "M-20261218-01",
            "--rule", "Always run pytest before claiming a fix is complete.",
            "--target", str(rules_file),
            "--append",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc_p, 0)
        self.assertIn("Promoted: R-20261218-01", out_p)
        self.assertIn("M-20261218-02", out_p)
        self.assertIn("Always run pytest before claiming a fix is complete.", rules_file.read_text(encoding="utf-8"))

        # Pending repeats should now be empty.
        _, out_r2, _ = run_cli("--home", str(self.home), "repeats")
        self.assertIn("No repeats", out_r2)

        # 3rd miss after promotion: immediately triggers REGRESSION!
        rc3, out3, _ = run_cli(
            "--home", str(self.home), "miss",
            "--tag", "skipped-tests",
            "--area", "cli",
            "--what", "Forgot to run pytest before finishing",
            "--correction", "Add a pre-commit test hook",
            "--date", "2026-12-19",
        )
        self.assertEqual(rc3, 0)
        self.assertIn("REGRESSION", out3)
        self.assertIn("R-20261218-01", out3)

    def test_miss_similarity_catches_different_tags(self) -> None:
        run_cli("--home", str(self.home), "init")
        run_cli(
            "--home", str(self.home), "miss",
            "--tag", "formatting",
            "--what", "Used em dashes in client email drafts",
            "--correction", "Never use em dashes in email drafts",
            "--date", "2026-12-18",
        )
        rc2, out2, _ = run_cli(
            "--home", str(self.home), "miss",
            "--tag", "style",
            "--what", "Added em dashes in email drafts again",
            "--correction", "Avoid em dashes in email drafts",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc2, 0)
        self.assertIn("REPEAT (2x)", out2)

    def test_candidate_threshold_snooze_and_drop(self) -> None:
        run_cli("--home", str(self.home), "init")

        # Seen 1/3 -> quiet
        rc1, out1, _ = run_cli(
            "--home", str(self.home), "candidate",
            "--tag", "concise-replies",
            "--pattern", "User prefers short 2-line answers without headers",
            "--rule", "Default to short 2-line replies unless detail is requested",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc1, 0)
        self.assertIn("seen 1/3", out1)
        self.assertNotIn("REPEAT", out1)

        # Seen 2/3 -> quiet
        rc2, out2, _ = run_cli(
            "--home", str(self.home), "candidate",
            "--tag", "concise-replies",
            "--pattern", "User asked for short 2-line answers without headers",
            "--rule", "Keep replies short",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc2, 0)
        self.assertIn("seen 2/3", out2)
        self.assertNotIn("REPEAT", out2)

        # Seen 3/3 -> REPEAT alert!
        rc3, out3, _ = run_cli(
            "--home", str(self.home), "candidate",
            "--tag", "concise-replies",
            "--pattern", "Short 2-line answers preferred again",
            "--rule", "Keep replies short",
            "--date", "2026-12-18",
        )
        self.assertEqual(rc3, 0)
        self.assertIn("seen 3/3", out3)
        self.assertIn("REPEAT (3x)", out3)

        # Snooze hides it from `repeats`.
        rc_sn, _, _ = run_cli("--home", str(self.home), "snooze", "K-20261218-01", "--date", "2026-12-18")
        self.assertEqual(rc_sn, 0)
        _, out_rep, _ = run_cli("--home", str(self.home), "repeats")
        self.assertIn("No repeats", out_rep)

        # Drop marks it permanently closed.
        rc_dr, out_dr, _ = run_cli("--home", str(self.home), "drop", "K-20261218-01")
        self.assertEqual(rc_dr, 0)
        self.assertIn("Dropped: K-20261218-01", out_dr)

    def test_dry_run_does_not_write_and_custom_config_paths_work(self) -> None:
        custom_dir = Path(self.tmp.name) / "vault"
        self.home.mkdir(parents=True)
        (self.home / "config.json").write_text(
            json.dumps({
                "miss_threshold": 2,
                "candidate_threshold": 3,
                "brief_limit": 8,
                "files": {
                    "decisions": str(custom_dir / "custom-decisions.md"),
                    "misses": str(custom_dir / "custom-misses.md"),
                    "candidates": str(custom_dir / "custom-candidates.md"),
                    "promoted": str(custom_dir / "custom-promoted.md"),
                },
            }),
            encoding="utf-8",
        )

        # Dry run writes nothing.
        rc_d, out_d, _ = run_cli(
            "--home", str(self.home), "add",
            "--topic", "git",
            "--q", "Branch naming?",
            "--a", "Use fix/slug",
            "--dry-run",
        )
        self.assertEqual(rc_d, 0)
        self.assertIn("dry-run", out_d)
        self.assertFalse((custom_dir / "custom-decisions.md").exists())

        # Live write goes to custom vault path.
        rc_l, _, _ = run_cli(
            "--home", str(self.home), "add",
            "--topic", "git",
            "--q", "Branch naming?",
            "--a", "Use fix/slug",
        )
        self.assertEqual(rc_l, 0)
        self.assertTrue((custom_dir / "custom-decisions.md").exists())

        rc_s, out_s, _ = run_cli("--home", str(self.home), "status")
        self.assertEqual(rc_s, 0)
        self.assertIn("Decisions: 1 current", out_s)

    def test_check_detects_corrupted_row(self) -> None:
        run_cli("--home", str(self.home), "init")
        bad_file = self.home / "decisions.md"
        bad_file.write_text(bad_file.read_text(encoding="utf-8") + "- broken | row\n", encoding="utf-8")
        rc, out, _ = run_cli("--home", str(self.home), "check")
        self.assertEqual(rc, 1)
        self.assertIn("ERROR:", out)


if __name__ == "__main__":
    unittest.main()
