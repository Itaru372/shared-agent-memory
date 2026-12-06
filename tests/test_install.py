#!/usr/bin/env python3
"""Tests for the zero-dependency Shared Agent Memory installer (install.py)."""

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

REPO_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

import install as installer  # noqa: E402


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self._tmp.name) / "home"
        self.home.mkdir(parents=True, exist_ok=True)
        self.store_root = self.home / ".shared-memory"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_dry_run_makes_no_changes(self) -> None:
        (self.home / ".codex").mkdir(parents=True, exist_ok=True)
        res = installer.install(
            root=self.store_root,
            home=self.home,
            agents_arg="auto",
            dry_run=True,
        )
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["agents_configured"], ["codex"])
        self.assertFalse(self.store_root.exists())
        self.assertFalse((self.home / ".codex" / "config.toml").exists())

    def test_full_install_all_agents_and_idempotency(self) -> None:
        # Seed pre-existing files to verify backups and non-destructive merges
        (self.home / ".gemini" / "config").mkdir(parents=True, exist_ok=True)
        (self.home / ".gemini" / "config" / "mcp_config.json").write_text(
            json.dumps({"mcpServers": {"existing": {"command": "echo"}}}),
            encoding="utf-8",
        )
        (self.home / ".codex").mkdir(parents=True, exist_ok=True)
        (self.home / ".codex" / "config.toml").write_text('model = "gpt-5"\n', encoding="utf-8")
        (self.home / ".config" / "devin").mkdir(parents=True, exist_ok=True)
        (self.home / ".config" / "devin" / "config.json").write_text(
            json.dumps({"permissions": {"allow": ["Exec(ls)"]}}),
            encoding="utf-8",
        )
        (self.home / ".claude").mkdir(parents=True, exist_ok=True)

        # First install
        res1 = installer.install(
            root=self.store_root,
            home=self.home,
            agents_arg="antigravity,codex,devin,claude-code,cursor",
            lang="ja",
            dry_run=False,
        )
        self.assertTrue(res1["healthy"])
        self.assertEqual(len(res1["agents_configured"]), 5)

        # Verify backups created & existing configs preserved
        self.assertTrue((self.home / ".gemini" / "config" / "mcp_config.json.bak-shared-memory").is_file())
        self.assertTrue((self.home / ".codex" / "config.toml.bak-shared-memory").is_file())

        agy_mcp = json.loads((self.home / ".gemini" / "config" / "mcp_config.json").read_text(encoding="utf-8"))
        self.assertIn("existing", agy_mcp["mcpServers"])
        self.assertIn("shared-memory", agy_mcp["mcpServers"])

        codex_toml = (self.home / ".codex" / "config.toml").read_text(encoding="utf-8")
        self.assertIn('model = "gpt-5"', codex_toml)
        self.assertEqual(codex_toml.count("[mcp_servers.shared-memory]"), 1)

        devin_cfg = json.loads((self.home / ".config" / "devin" / "config.json").read_text(encoding="utf-8"))
        self.assertIn("Exec(ls)", devin_cfg["permissions"]["allow"])
        self.assertIn("mcp__shared-memory__*", devin_cfg["permissions"]["allow"])
        self.assertEqual(len(devin_cfg["hooks"]["SessionStart"]), 1)

        claude_mcp = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        self.assertEqual(claude_mcp["mcpServers"]["shared-memory"]["type"], "stdio")
        claude_settings = json.loads((self.home / ".claude" / "settings.json").read_text(encoding="utf-8"))
        self.assertEqual(len(claude_settings["hooks"]["Stop"]), 1)
        self.assertIn("共通記憶ハーネス", (self.home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8"))

        cursor_mcp = json.loads((self.home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        self.assertIn("shared-memory", cursor_mcp["mcpServers"])

        # Second install (idempotent re-run must not duplicate blocks/hooks)
        res2 = installer.install(
            root=self.store_root,
            home=self.home,
            agents_arg="antigravity,codex,devin,claude-code,cursor",
            lang="ja",
            dry_run=False,
        )
        self.assertTrue(res2["healthy"])

        codex_toml_2 = (self.home / ".codex" / "config.toml").read_text(encoding="utf-8")
        self.assertEqual(codex_toml_2.count("[mcp_servers.shared-memory]"), 1)
        codex_hooks_2 = json.loads((self.home / ".codex" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(len(codex_hooks_2["hooks"]["SessionStart"]), 1)
        claude_md_2 = (self.home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertEqual(claude_md_2.count(installer.RULE_START_MARKER), 1)

        # CLI doctor works directly from deployed harness
        doc = subprocess.run(
            [sys.executable, str(self.store_root / "harness" / "cli.py"), "--root", str(self.store_root), "doctor"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(doc.returncode, 0)
        self.assertTrue(json.loads(doc.stdout)["healthy"])


if __name__ == "__main__":
    unittest.main()
