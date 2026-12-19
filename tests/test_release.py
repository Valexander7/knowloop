"""Public CLI regression tests, using only disposable stores."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_knowloop import run_cli

from knowloop.init_cmd import SNIPPET_END, SNIPPET_START
from knowloop.writes import Edits, StoreError, writer_lock


class LaunchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "my notes"
        self.rules = self.root / "AGENTS.md"

    def call(self, *args, expected=0):
        rc, out, err = run_cli("--home", str(self.home), *args)
        self.assertEqual(rc, expected, (out, err))
        return out if rc == 0 else err + out

    def miss(self, *args, **kwargs):
        return self.call(
            "miss",
            "--tag",
            "tests",
            "--what",
            "skipped pytest",
            "--correction",
            "run pytest",
            "--date",
            "2026-01-01",
            *args,
            **kwargs,
        )

    def promote(self, *args, **kwargs):
        return self.call("promote", "M-20260101-01", "--target", str(self.rules), "--append", *args, **kwargs)

    def test_isolated_demo(self):
        self.home.mkdir()
        cfg = self.home / "config.json"
        cfg.write_bytes(b"broken")
        out = self.call("demo")
        for phrase in ("REPEAT (2x)", "[rule ", "REGRESSION"):
            self.assertIn(phrase, out)
        self.assertEqual(list(self.home.iterdir()), [cfg])
        self.assertEqual(cfg.read_bytes(), b"broken")

    def test_international_recall(self):
        for topic, query in [
            ("配送", "配送"),
            ("भारत", "भारत"),
            ("ПРОЕКТ", "проект"),
            ("CAFÉ", "cafe\u0301"),
            ("إرسال", "إرسال"),
            ("猫", "猫"),
        ]:
            with self.subTest(topic=topic):
                self.call("add", "--topic", topic, "--q", topic, "--a", "saved " + topic)
                result = json.loads(self.call("brief", query, "--json"))
                self.assertEqual(len(result["lines"]), 1)
                self.assertIn("saved " + topic, result["lines"][0])

    def test_japanese_topic_inside_sentence(self):
        self.call("add", "--topic", "shop", "--q", "いつ", "--a", "配送予定を確認する")
        self.assertIn("配送予定", self.call("brief", "配送"))

    def test_unicode_repeat_and_promotion(self):
        args = (
            "miss",
            "--tag",
            "配送 確認",
            "--what",
            "配送",
            "--correction",
            "確認",
            "--date",
            "2026-01-01",
        )
        self.assertNotIn("REPEAT", self.call(*args))
        self.assertIn("REPEAT", self.call(*args))
        (item,) = json.loads(self.call("repeats", "--json"))["notices"]
        self.assertEqual((item["tag"], item["count"]), ("配送-確認", 2))
        self.call("promote", item["ids"][0])
        self.assertIn("REGRESSION", self.call(*args))
        self.call("check")

    def test_unrelated_same_default_area(self):
        self.miss()
        self.call("miss", "--tag", "tests", "--what", "猫", "--correction", "魚")
        self.assertEqual(json.loads(self.call("repeats", "--json")), {"notices": []})

    def test_append_directory_does_not_promote(self):
        self.miss()
        self.rules.mkdir()
        self.assertIn("Expected a file", self.promote(expected=1))
        self.assertIn("Open misses: 1", self.call("status"))
        self.assertFalse((self.home / "promoted.md").exists())

    def test_failed_last_replace_restores_both_stores(self):
        self.call("init")
        self.miss()
        self.rules.write_bytes(b"Existing\r\n")
        before = {p: p.read_bytes() for p in self.home.iterdir()}
        replace = os.replace

        def fail_last(src, dest):
            if dest == self.rules.resolve():
                raise PermissionError("write failed")
            return replace(src, dest)

        with patch("knowloop.writes.os.replace", side_effect=fail_last):
            self.assertIn("write failed", self.promote(expected=1))
        self.assertEqual({p: p.read_bytes() for p in self.home.iterdir()}, before)
        self.assertEqual(self.rules.read_bytes(), b"Existing\r\n")
        self.promote()
        self.assertTrue(self.rules.read_bytes().startswith(b"Existing\r\n- "))
        self.assertIn("already closed", self.promote(expected=1))

    def test_no_write_in_preview(self):
        self.call("init", "--write-snippet", str(self.rules), "--dry-run")
        self.miss("--dry-run")
        self.assertFalse(self.home.exists())
        self.miss()
        self.promote("--dry-run")
        self.assertFalse(self.rules.exists())
        self.assertIn("Open misses: 1", self.call("status"))

    def test_markers_must_be_unique_and_ordered(self):
        for contents in [SNIPPET_START, SNIPPET_END + SNIPPET_START, SNIPPET_START * 2 + SNIPPET_END]:
            self.rules.write_text(contents, encoding="utf-8")
            self.call("init", "--write-snippet", str(self.rules), expected=1)
            self.assertEqual(self.rules.read_text(encoding="utf-8"), contents)
            self.assertFalse((self.home / "config.json").exists())

    def test_store_cannot_be_instruction_target(self):
        self.call("init", "--write-snippet", str(self.home / "config.json"), expected=1)
        self.assertFalse((self.home / "config.json").exists())

    def test_conflicting_update_preserved(self):
        edits = Edits()
        edits.add(self.rules, None, "proposed")
        self.rules.write_bytes(b"external")
        with self.assertRaises(StoreError):
            edits.commit()
        self.assertEqual(self.rules.read_bytes(), b"external")

    @unittest.skipIf(os.name == "nt", "Windows locks are process scoped")
    def test_busy_store(self):
        with writer_lock(self.home):
            self.assertIn("lock", self.miss(expected=1))
        self.miss()

    def test_bad_config(self):
        self.home.mkdir()
        for data in [
            [],
            {"files": []},
            {"brief_limit": 0},
            {"miss_threshold": True},
            {"files": {"misses": "promoted.md"}},
        ]:
            (self.home / "config.json").write_text(json.dumps(data), encoding="utf-8")
            self.assertIn("Error", self.call("init", expected=1))

    def test_refuse_unrelated_markdown(self):
        self.home.mkdir()
        path = self.home / "misses.md"
        path.write_bytes(b"# personal notes\n")
        self.miss(expected=1)
        self.assertEqual(path.read_bytes(), b"# personal notes\n")

    def test_invalid_date_and_limit(self):
        self.call("brief", "test", "--limit", "0", expected=1)
        self.miss("--date", "2026-02-29", expected=1)
        self.assertFalse((self.home / "misses.md").exists())

    def test_candidate_custom_target_requires_explicit_append_path(self):
        self.call(
            "candidate",
            "--tag",
            "review",
            "--pattern",
            "review",
            "--rule",
            "review",
            "--date",
            "2026-01-01",
            "--owner",
            str(self.rules),
        )
        self.call("promote", "K-20260101-01", "--append", expected=1)
        self.assertFalse(self.rules.exists())
        self.call("promote", "K-20260101-01", "--append", "--target", str(self.rules))
        self.assertIn("- review", self.rules.read_text(encoding="utf-8"))

    def test_duplicate_ids_rejected_before_write(self):
        self.miss()
        path = self.home / "misses.md"
        data = path.read_bytes()
        damaged = data + data.splitlines(keepends=True)[-1]
        path.write_bytes(damaged)
        self.assertIn("duplicate id", self.call("check", expected=1))
        self.miss(expected=1)
        self.assertEqual(path.read_bytes(), damaged)

    def test_snooze_does_not_reopen_closed_candidate(self):
        self.call(
            "candidate", "--tag", "review", "--pattern", "review", "--rule", "review", "--date", "2026-01-01"
        )
        self.call("drop", "K-20260101-01")
        self.call("snooze", "K-20260101-01", expected=1)
        self.call("promote", "K-20260101-01", expected=1)
