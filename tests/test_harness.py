"""Run with: python -m unittest discover -s tests -v"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import harness


class AgentRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "notes.txt").write_text("Hello notes!", encoding="utf-8")
        self.common = dict(read_root=self.root, timeout=0.2, allowed_hosts={"example.com"}, demo=True)

    def tearDown(self):
        self.directory.cleanup()

    def test_read_existing_file(self):
        r = harness.dispatch("read_file", '{"path":"notes.txt"}', **self.common)
        self.assertTrue(r["ok"])
        self.assertEqual(r["result"]["text"], "Hello notes!")

    def test_missing_file(self):
        r = harness.dispatch("read_file", '{"path":"missing.txt"}', **self.common)
        self.assertEqual(r["error"]["type"], "file_not_found")

    def test_reject_parent_path(self):
        r = harness.dispatch("read_file", '{"path":"../secret.txt"}', **self.common)
        self.assertEqual(r["error"]["type"], "path_denied")

    def test_reject_absolute_path(self):
        r = harness.dispatch("read_file", json.dumps({"path": str(self.root.parent / "secret.txt")}), **self.common)
        self.assertEqual(r["error"]["type"], "path_denied")

    def test_reject_untrusted_http_host(self):
        for address in ("http://example.com", "https://127.0.0.1/", "https://example.com@127.0.0.1/"):
            r = harness.dispatch("http_get", json.dumps({"url": address}), **self.common)
            self.assertEqual(r["error"]["type"], "url_denied")

    def test_http_404_is_tool_success(self):
        class MockResponse:
            status_code = 404
            text = "Not Found"
        args = dict(self.common)
        args["demo"] = False
        with patch.object(harness.requests, "get", return_value=MockResponse()):
            result = harness.dispatch("http_get", '{"url":"https://example.com/missing"}', **args)
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"]["status_code"], 404)

    def test_http_timeout(self):
        args = dict(self.common)
        args["demo"] = False
        with patch.object(harness.requests, "get", side_effect=harness.requests.Timeout()):
            result = harness.dispatch("http_get", '{"url":"https://example.com"}', **args)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["type"], "timeout")

    def test_reject_bad_arguments(self):
        r = harness.dispatch("read_file", '{"path":', **self.common)
        self.assertEqual(r["error"]["type"], "bad_arguments_json")
        r = harness.dispatch("read_file", '{}', **self.common)
        self.assertEqual(r["error"]["type"], "missing_argument")

    def test_unknown_tool(self):
        r = harness.dispatch("rm_rf", '{}', **self.common)
        self.assertEqual(r["error"]["type"], "unknown_tool")

    def test_recovery_and_guard(self):
        file = self.root / "trace.jsonl"
        code = harness.run("recover task", trace=harness.Trace(file), demo=True, scenario="recovery", read_root=self.root)
        events = [json.loads(s) for s in file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(code, 0)
        self.assertEqual([e["event"] for e in events].count("duplicate_block"), 1)
        self.assertTrue(any(e["event"] == "tool_result" and e["result"].get("error", {}).get("type") == "file_not_found" for e in events))
        self.assertEqual(events[-1]["reason"], "no_tool_calls")

    def test_baseline_does_not_block_duplicate(self):
        file = self.root / "trace.jsonl"
        harness.run("recover task", trace=harness.Trace(file), demo=True, scenario="recovery",
                    read_root=self.root, allow_repeat=True)
        events = [json.loads(s) for s in file.read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(e["event"] == "duplicate_block" for e in events))
        self.assertEqual(sum(e["event"] == "tool_result" and e.get("result", {}).get("error", {}).get("type") == "file_not_found" for e in events), 2)

    def test_dry_run_executes_no_tool(self):
        file = self.root / "trace.jsonl"
        with patch.object(harness, "dispatch", side_effect=AssertionError("must not be called")):
            code = harness.run("test", trace=harness.Trace(file), demo=True, dry_run=True, read_root=self.root)
        self.assertEqual(code, 0)
        events = [json.loads(s) for s in file.read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(e["event"] == "tool_result" for e in events))
        self.assertEqual(events[-1]["reason"], "dry_run")

    def test_step_limit(self):
        file = self.root / "trace.jsonl"
        code = harness.run("test", trace=harness.Trace(file), demo=True, max_steps=1, read_root=self.root)
        self.assertEqual(code, 2)
        events = [json.loads(s) for s in file.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events[-1]["reason"], "max_steps")

    def test_redaction(self):
        self.assertEqual(harness.redact("Bearer nvapi-SECRET123"), "Bearer [REDACTED]")
        self.assertNotIn("nvapi-", harness.redact("nvapi-TOKEN123"))


if __name__ == "__main__":
    unittest.main()
