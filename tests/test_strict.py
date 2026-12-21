"""Strict tasks must stay file-only even for stale or fabricated tool calls."""

import io
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from miniagent.cli import main, parse_options
from miniagent.tools import SCHEMAS
from miniagent.tools.strict import StrictToolRegistry
from tests.storage_case import StorageCase
from tests.test_cli import completion
from tests.test_cli_interaction import create_call


class StrictTests(StorageCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_policy_is_checked_before_arguments_or_approval(self):
        tools = StrictToolRegistry(self.root, None, self.fail, str, lambda: "trust")
        tools.search_enabled = tools.has_corpus = True
        allowed = {item["function"]["name"] for item in tools.schemas}
        self.assertNotIn("compact.log", str(tools.schemas))
        self.assertIn("compact.log", str(SCHEMAS))
        reads = {"list_directory", "find_files", "search_text", "read_file", "list_symbols"}
        self.assertEqual(allowed, reads | {"create_file", "replace_text", "apply_patch"})
        for schema in SCHEMAS:
            name = schema["function"]["name"]
            if name not in allowed:
                self.assertEqual(tools.execute(name, {})["error_code"], "PERMISSION_DENIED", name)
        for path in ("../secret", ".miniagent/logs/compact.log", ".env"):
            self.assertEqual(tools.execute("read_file", {"path": path})["error_code"], "PATH_DENIED")
        tools.permission_mode = lambda: "read-only"
        self.assertEqual({item["function"]["name"] for item in tools.schemas}, reads)
        self.assertEqual(tools.execute("create_file", {})["error_code"], "PERMISSION_DENIED")

    def test_linked_host_file_cannot_be_read_or_edited(self):
        workspace = self.root / "work"
        workspace.mkdir()
        private = self.root / "private"
        private.write_text("hidden", encoding="utf-8")
        (workspace / "link").hardlink_to(private)
        tools = StrictToolRegistry(workspace, None, self.fail, str, lambda: "trust")
        self.assertEqual(tools.execute("read_file", {"path": "link"})["error_code"], "PATH_DENIED")
        edit = {"path": "link", "old_text": "hidden", "new_text": "other"}
        self.assertEqual(tools.execute("replace_text", edit)["error_code"], "PATH_DENIED")
        (workspace / "allowed.txt").write_text("visible", encoding="utf-8")
        result = tools.execute("search_text", {"queries": ["hidden", "visible"]})
        self.assertEqual([match["path"] for match in result["matches"]], ["allowed.txt"])
        self.assertNotIn("hidden", str(result))

    def test_creation_stays_in_workspace_before_approval(self):
        workspace = self.root / "work"
        workspace.mkdir()
        outside = self.root / "not-a-deliverable.txt"
        approvals = []

        def approve(kind, detail):
            approvals.append(kind)
            return True

        tools = StrictToolRegistry(workspace, None, approve, str, lambda: "trust")
        for path in ("../" + outside.name, str(outside)):
            with self.subTest(path=path):
                result = tools.execute("create_file", {"path": path, "content": "blocked"})
                self.assertEqual(result.get("error_code"), "PATH_DENIED")
                self.assertFalse(outside.exists())
                self.assertEqual(approvals, [])
        self.assertNotIn("outside workspace", str(tools.schemas))
        result = tools.execute("create_file", {"path": "src/example.txt", "content": "ok"})
        self.assertTrue(result["ok"])
        self.assertEqual((workspace / "src/example.txt").read_text(encoding="utf-8"), "ok")
        self.assertEqual(approvals, ["file"])

    def test_options(self):
        args = parse_options(["--strict", "-p", "inspect"])
        self.assertFalse(args.search)
        self.assertTrue(args.no_save)
        for extra in ([], ["inspect", "--resume"], ["inspect", "--search"], ["inspect", "-i", "pic.png"]):
            with self.subTest(extra=extra), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parse_options(["--strict", *extra])

    def test_fresh_task_with_no_automatic_project_context(self):
        (self.root / "AGENTS.md").write_text("hidden-project-marker", encoding="utf-8")
        with patch("miniagent.config.user_directory", return_value=self.root / "profile"), \
                patch("miniagent.cli.load_saved_api_key", return_value="test-key") as key, \
                patch("miniagent.cli.ChatClient.complete", side_effect=[
                    create_call("x", "out.txt"), completion("done")]) as complete, \
                patch("miniagent.cli.SkillLibrary", side_effect=AssertionError), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(main(["-C", str(self.root), "--plain", "--strict", "make file"]), 0)
        self.assertFalse(key.call_args.kwargs["import_legacy"])
        self.assertNotIn("hidden-project-marker", str(complete.call_args.args[0]))
        self.assertEqual((self.root / "out.txt").read_text(encoding="utf-8"), "created")
