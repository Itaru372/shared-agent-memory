#!/usr/bin/env python3
"""Comprehensive test suite for Shared Memory Harness (Python 3.9+ stdlib)."""

import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

REPO_DIR = pathlib.Path(__file__).resolve().parent.parent
HARNESS_DIR = REPO_DIR / "harness"
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import hook_bridge  # noqa: E402
import log_util  # noqa: E402
import migrate_codex  # noqa: E402
import obsidian_sync  # noqa: E402
import store as store_mod  # noqa: E402
from store import SharedMemoryStore  # noqa: E402


class SharedMemoryHarnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name) / "shared-mem"
        self._old_obs_env = os.environ.get("SHARED_MEMORY_OBSIDIAN_DIR")
        # Isolate Obsidian sync inside temp dir if triggered
        self.obs_dir = pathlib.Path(self._tmp.name) / "obsidian"
        os.environ["SHARED_MEMORY_OBSIDIAN_DIR"] = str(self.obs_dir)

    def tearDown(self) -> None:
        if self._old_obs_env is None:
            os.environ.pop("SHARED_MEMORY_OBSIDIAN_DIR", None)
        else:
            os.environ["SHARED_MEMORY_OBSIDIAN_DIR"] = self._old_obs_env
        self._tmp.cleanup()

    def test_v1_schema_migration_and_rebuild(self) -> None:
        # Prepare a store with an existing Markdown entry and legacy v1 SQLite schema
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "entries" / "projects").mkdir(parents=True, exist_ok=True)
        (self.root / "state").mkdir(parents=True, exist_ok=True)

        md_path = self.root / "entries" / "projects" / "decision-legacy-v1.md"
        md_path.write_text(
            "---\n"
            "id: decision-legacy-v1\n"
            "kind: decision\n"
            "title: Legacy v1 entry\n"
            "scope: global\n"
            "status: active\n"
            'created_at: "2026-12-01T10:00:00+09:00"\n'
            'updated_at: "2026-12-01T10:00:00+09:00"\n'
            "---\n\n"
            "Legacy body with 日本語キーワード and token18081.\n",
            encoding="utf-8",
        )

        db_path = self.root / "index.sqlite"
        conn = sqlite3.connect(str(db_path))
        conn.executescript(
            """
            CREATE TABLE entries (
                id TEXT PRIMARY KEY, kind TEXT, title TEXT, scope TEXT,
                source_agent TEXT, confidence TEXT, verified_state TEXT,
                tags_json TEXT, keywords_json TEXT, upsert_key TEXT,
                status TEXT, created_at TEXT, updated_at TEXT,
                content_hash TEXT, rel_path TEXT, body TEXT
            );
            CREATE VIRTUAL TABLE entries_fts USING fts5(
                entry_id UNINDEXED, title, keywords, tags, scope, body, cjk_bigrams
            );
            PRAGMA user_version = 1;
            """
        )
        conn.commit()
        conn.close()

        st = SharedMemoryStore(self.root)
        try:
            st.ensure_initialized(init_git=False)
            res = st.search("日本語キーワード")
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["id"], "decision-legacy-v1")
            doc = st.doctor(fix=False)
            self.assertTrue(doc["healthy"])
            self.assertEqual(doc["schema"]["db_user_version"], store_mod.SCHEMA_VERSION)
        finally:
            st.close()

    def test_newer_db_version_guard_and_error_log(self) -> None:
        st = SharedMemoryStore(self.root)
        st.ensure_initialized(init_git=False)
        st.close()

        conn = sqlite3.connect(str(self.root / "index.sqlite"))
        conn.execute("PRAGMA user_version = 999")
        conn.commit()
        conn.close()

        st2 = SharedMemoryStore(self.root)
        with self.assertRaises(RuntimeError):
            st2.ensure_initialized(init_git=False)
        st2.close()

        errs = log_util.read_recent_logs(self.root / "state", log_util.ERRORS_LOG, tail=10)
        self.assertTrue(any("Refusing to open newer" in e.get("message", "") for e in errs))

    def test_db_failure_leaves_no_orphan_md_and_restores_on_update_fail(self) -> None:
        st = SharedMemoryStore(self.root)
        try:
            st.ensure_initialized(init_git=False)
            with mock.patch.object(st, "_upsert_db_row", side_effect=sqlite3.OperationalError("simulated db boom")):
                with self.assertRaises(sqlite3.OperationalError):
                    st.save(title="Should Rollback", content="Never persist orphan md", kind="decision")

            md_files = list((self.root / "entries").rglob("*.md"))
            self.assertEqual(md_files, [])

            saved = st.save(title="Original Safe Entry", content="Original body v1", kind="decision")
            eid = saved["id"]
            orig_bytes = pathlib.Path(saved["path"]).read_bytes()

            with mock.patch.object(st, "_upsert_db_row", side_effect=sqlite3.OperationalError("update db boom")):
                with self.assertRaises(sqlite3.OperationalError):
                    st.update(entry_id=eid, content="Corrupted v2")

            self.assertEqual(pathlib.Path(saved["path"]).read_bytes(), orig_bytes)
            read_back = st.read(eid)
            self.assertEqual(read_back["body"], "Original body v1")

            errs = log_util.read_recent_logs(st.state_dir, log_util.ERRORS_LOG, tail=10)
            self.assertGreaterEqual(len(errs), 2)
        finally:
            st.close()

    def test_input_validation_and_edge_cases(self) -> None:
        st = SharedMemoryStore(self.root)
        try:
            st.ensure_initialized(init_git=False)

            # 1. String passed to tags/keywords should not split into single chars
            res = st.save(
                title="String Tags Test",
                content="Testing tags=alpha,beta and special percent_100% value",
                kind="tip",
                tags="alpha, beta",  # type: ignore[arg-type]
                keywords="single_kw",  # type: ignore[arg-type]
            )
            entry = st.read(res["id"])
            self.assertEqual(entry["tags"], ["alpha", "beta"])
            self.assertEqual(entry["keywords"], ["single_kw"])

            # 2. Path traversal entry_id rejected
            with self.assertRaises(ValueError):
                st.save(title="Bad ID", content="Bad", entry_id="../evil")
            with self.assertRaises(ValueError):
                st.save(title="Bad ID 2", content="Bad", entry_id="a/b")

            # 3. CRLF frontmatter parsing
            meta, body = store_mod._parse_frontmatter('---\r\nid: crlf-1\r\ntitle: "Hello"\r\n---\r\n\r\nBody line\r\n')
            self.assertEqual(meta["id"], "crlf-1")
            self.assertEqual(meta["title"], "Hello")
            self.assertEqual(body.strip(), "Body line")

            # 4. forget() redacts secrets in reason, and update() removes old archive file on reactivation
            fake_ant_key = "sk-ant-" + "api03-1234567890" + "abcdefghij123456"
            f_res = st.forget(res["id"], reason=f"secret token {fake_ant_key}")
            arch_path = pathlib.Path(f_res["path"])
            self.assertTrue(arch_path.exists())
            arch_text = arch_path.read_text(encoding="utf-8")
            self.assertIn("[REDACTED_ANTHROPIC_KEY]", arch_text)
            self.assertNotIn("1234567890abcdefghij", arch_text)

            u_res = st.update(res["id"], append="Restored note")
            new_path = pathlib.Path(u_res["path"])
            self.assertTrue(new_path.exists())
            self.assertFalse(arch_path.exists())

            # 5. LIKE fallback escapes % and _ and searches body
            st.save(title="Wildcard Check", content="Contains literal 100%_exact_match inside body", kind="tip")
            hits = st.search("100%_exact")
            self.assertTrue(any(h["title"] == "Wildcard Check" for h in hits))
            no_false_hits = st.search("100X_exact")
            self.assertFalse(any(h["title"] == "Wildcard Check" for h in no_false_hits))
        finally:
            st.close()

    def test_error_logging_redaction_and_rotation(self) -> None:
        state_dir = self.root / "state"
        fake_proj_key = "sk-proj-" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "1234"
        fake_gh_token = "ghp_" + "1234567890" + "abcdefghijklmnopqrstuvwxyz"
        log_util.log_error(
            state_dir,
            component="test_comp",
            agent="antigravity",
            message=f"Failed with {fake_proj_key}",
            exc=ValueError("password=SuperSecretPassword99"),
            context={"content": "x" * 1000, "token": fake_gh_token},
        )
        rows = log_util.read_recent_logs(state_dir, log_util.ERRORS_LOG, tail=5)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWXYZ", json.dumps(row))
        self.assertNotIn("SuperSecretPassword99", json.dumps(row))
        self.assertNotIn("1234567890abcdefghijklmnopqrstuvwxyz", json.dumps(row))
        self.assertEqual(row["context"]["content"], "<omitted: 1000 chars>")

        # Rotation when exceeding MAX_LOG_BYTES
        with mock.patch.object(log_util, "MAX_LOG_BYTES", 250):
            for i in range(6):
                log_util.log_error(state_dir, component="rot", message=f"entry-{i} " + "a" * 80)
        self.assertTrue((state_dir / f"{log_util.ERRORS_LOG}.1").exists())

    def test_hook_bridge_concurrency_failure_detection_and_seek(self) -> None:
        st = SharedMemoryStore(self.root)
        st.ensure_initialized(init_git=False)
        st.close()

        # 1. Transcript with failed memory_save followed by OperationalError should NOT mark already_saved=True
        transcript = pathlib.Path(self._tmp.name) / "transcript.jsonl"
        lines = [
            json.dumps({"role": "user", "text": "覚えておいて: テスト時は一時ディレクトリを使う"}),
            json.dumps({"role": "assistant", "text": "calling memory_save now"}),
            json.dumps({"tool": "memory_save", "text": "memory_save invoked"}),
            json.dumps({"isError": True, "text": "Encountered error in tool execution: OperationalError: no such column: entry_id"}),
            json.dumps({"role": "assistant", "text": "保存に失敗しました。修正を完了しました。" + " 詳細ログ" * 40}),
        ]
        # Prepend >600KB noise to verify tail-seek works cleanly
        big_padding = "\n".join(json.dumps({"role": "assistant", "text": "pad " * 40}) for _ in range(3500))
        transcript.write_text(big_padding + "\n" + "\n".join(lines) + "\n", encoding="utf-8")

        u_msgs, a_msgs, already_saved = hook_bridge.read_recent_transcript(transcript)
        self.assertFalse(already_saved)
        self.assertTrue(any("覚えておいて" in m for m in u_msgs))

        # 2. Concurrent capture workers for the same session/turn should not duplicate episode/prefs
        payload = {
            "conversationId": "sess-concurrent-01",
            "cwd": "/tmp/demo",
            "transcriptPath": str(transcript),
        }
        errs: list = []

        def _worker():
            try:
                hook_bridge.run_capture_worker("antigravity", "Stop", payload, root=str(self.root))
            except Exception as exc:
                errs.append(exc)

        threads = [threading.Thread(target=_worker) for _ in range(3)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errs, [])

        st2 = SharedMemoryStore(self.root)
        try:
            pref = st2.read("preference-auto-captured")
            self.assertIsNotNone(pref)
            self.assertEqual(pref["body"].count("テスト時は一時ディレクトリを使う"), 1)
            eps = st2.search("修正を完了しました")
            self.assertEqual(len(eps), 1)
        finally:
            st2.close()

        # 3. Corrupted worker file should log to errors.log and clean up temp file
        bad_worker = pathlib.Path(self._tmp.name) / "bad-worker.json"
        bad_worker.write_text("{not-valid-json", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(HARNESS_DIR / "hook_bridge.py"), "--root", str(self.root), "--worker", str(bad_worker)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertFalse(bad_worker.exists())
        err_logs = log_util.read_recent_logs(self.root / "state", log_util.ERRORS_LOG, tail=10)
        self.assertTrue(any(e.get("component") == "hook_worker" for e in err_logs))

    def test_hook_bridge_generic_agents(self) -> None:
        st = SharedMemoryStore(self.root)
        st.ensure_initialized(init_git=False)
        st.save(title="Claude Rule", content="Always run tests before merging.", kind="rule", source_agent="claude-code")
        st.close()

        for agent_name in ("claude-code", "cursor", "codex", "devin"):
            proc = subprocess.run(
                [
                    sys.executable,
                    str(HARNESS_DIR / "hook_bridge.py"),
                    "--agent",
                    agent_name,
                    "--event",
                    "SessionStart",
                    "--root",
                    str(self.root),
                ],
                input=json.dumps({"cwd": "/tmp/example-repo"}),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertEqual(proc.returncode, 0)
            out = json.loads(proc.stdout)
            self.assertIn("hookSpecificOutput", out)
            self.assertIn("Always run tests before merging.", out["hookSpecificOutput"]["additionalContext"])

        # Antigravity keeps its injectSteps envelope
        agy_proc = subprocess.run(
            [
                sys.executable,
                str(HARNESS_DIR / "hook_bridge.py"),
                "--agent",
                "antigravity",
                "--event",
                "SessionStart",
                "--root",
                str(self.root),
            ],
            input=json.dumps({"cwd": "/tmp/example-repo"}),
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(agy_proc.returncode, 0)
        agy_out = json.loads(agy_proc.stdout)
        self.assertIn("injectSteps", agy_out)

    def test_mcp_server_e2e_ndjson_lsp_logging_and_hot_reload(self) -> None:
        # 1. NDJSON E2E with real subprocess
        proc = subprocess.Popen(
            [sys.executable, str(HARNESS_DIR / "mcp_server.py"), "--agent", "antigravity", "--root", str(self.root)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            def send_ndjson(obj):
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
                proc.stdin.flush()
                line = proc.stdout.readline()
                return json.loads(line.decode("utf-8"))

            init_res = send_ndjson({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            self.assertEqual(init_res["result"]["serverInfo"]["name"], "shared-memory")

            # Send malformed JSON line (no id -> server skips and logs warning)
            assert proc.stdin is not None
            proc.stdin.write(b"{broken-json\n")
            proc.stdin.flush()

            save_res = send_ndjson(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "memory_save",
                        "arguments": {
                            "title": "MCP E2E Memory",
                            "content": "Saved over NDJSON MCP stdio",
                            "kind": "decision",
                            "tags": ["e2e", "mcp"],
                        },
                    },
                }
            )
            self.assertFalse(save_res["result"]["isError"])
            saved_payload = json.loads(save_res["result"]["content"][0]["text"])
            eid = saved_payload["id"]

            # Search with string "false" for compact -> must parse as False, not True
            search_res = send_ndjson(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "memory_search",
                        "arguments": {"query": "NDJSON", "compact": "false"},
                    },
                }
            )
            self.assertFalse(search_res["result"]["isError"])
            search_rows = json.loads(search_res["result"]["content"][0]["text"])
            self.assertEqual(search_rows[0]["id"], eid)
            self.assertIn("created_at", search_rows[0])

            # Invalid memory_save arguments should return isError=True and log WARNING
            bad_save = send_ndjson(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "memory_save", "arguments": {"title": ""}},
                }
            )
            self.assertTrue(bad_save["result"]["isError"])

            # Touch store.py mtime to verify hot_reload triggers cleanly on next call
            store_file = HARNESS_DIR / "store.py"
            orig_stat = store_file.stat()
            os.utime(store_file, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns + 1_000_000))
            try:
                status_res = send_ndjson(
                    {
                        "jsonrpc": "2.0",
                        "id": 5,
                        "method": "tools/call",
                        "params": {"name": "memory_status", "arguments": {}},
                    }
                )
                self.assertFalse(status_res["result"]["isError"])
                st_data = json.loads(status_res["result"]["content"][0]["text"])
                self.assertEqual(st_data["server_agent"], "antigravity")
                self.assertIn("recent_errors", st_data)
            finally:
                os.utime(store_file, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))

            assert proc.stdin is not None
            proc.stdin.close()
            proc.wait(timeout=5)
            self.assertEqual(proc.returncode, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe:
                    pipe.close()

        mcp_logs = log_util.read_recent_logs(self.root / "state", log_util.MCP_LOG, tail=30)
        self.assertTrue(any(ev.get("event") == "hot_reload" for ev in mcp_logs))
        err_logs = log_util.read_recent_logs(self.root / "state", log_util.ERRORS_LOG, tail=30)
        self.assertTrue(any("NDJSON" in e.get("message", "") for e in err_logs))

        # 2. Content-Length (LSP) framing E2E
        proc2 = subprocess.Popen(
            [sys.executable, str(HARNESS_DIR / "mcp_server.py"), "--agent", "codex", "--root", str(self.root)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            req_bytes = json.dumps({"jsonrpc": "2.0", "id": 10, "method": "ping"}).encode("utf-8")
            frame = f"Content-Length: {len(req_bytes)}\r\n\r\n".encode("ascii") + req_bytes
            assert proc2.stdin is not None and proc2.stdout is not None
            proc2.stdin.write(frame)
            proc2.stdin.flush()
            hdr = proc2.stdout.readline().decode("ascii")
            self.assertTrue(hdr.lower().startswith("content-length:"))
            resp_len = int(hdr.split(":", 1)[1].strip())
            blank = proc2.stdout.readline()
            self.assertEqual(blank, b"\r\n")
            resp = json.loads(proc2.stdout.read(resp_len).decode("utf-8"))
            self.assertEqual(resp["id"], 10)
            proc2.stdin.close()
            proc2.wait(timeout=5)
            self.assertEqual(proc2.returncode, 0)
        finally:
            if proc2.poll() is None:
                proc2.kill()
                proc2.wait(timeout=5)
            for pipe in (proc2.stdin, proc2.stdout, proc2.stderr):
                if pipe:
                    pipe.close()

    def test_cli_doctor_and_logs(self) -> None:
        st = SharedMemoryStore(self.root)
        st.ensure_initialized(init_git=True)
        st.close()

        # Write an orphan .md directly on disk without DB row
        orphan = self.root / "entries" / "projects" / "decision-orphan-cli.md"
        orphan.write_text(
            "---\n"
            "id: decision-orphan-cli\n"
            "kind: decision\n"
            "title: Orphan CLI Entry\n"
            "scope: global\n"
            "status: active\n"
            'created_at: "2026-12-06T12:00:00+09:00"\n'
            'updated_at: "2026-12-06T12:00:00+09:00"\n'
            "---\n\n"
            "Orphan body.\n",
            encoding="utf-8",
        )

        doc1 = subprocess.run(
            [sys.executable, str(HARNESS_DIR / "cli.py"), "--root", str(self.root), "doctor"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(doc1.returncode, 0)
        d1 = json.loads(doc1.stdout)
        self.assertFalse(d1["healthy"])
        self.assertEqual(d1["drift"]["on_disk_missing_from_db"], ["entries/projects/decision-orphan-cli.md"])

        doc2 = subprocess.run(
            [sys.executable, str(HARNESS_DIR / "cli.py"), "--root", str(self.root), "doctor", "--fix"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(doc2.returncode, 0)
        d2 = json.loads(doc2.stdout)
        self.assertTrue(d2["healthy"])
        self.assertEqual(d2["counts"]["disk_md"], 1)
        self.assertEqual(d2["counts"]["db_active"], 1)
        self.assertEqual(d2["counts"]["fts_rows"], 1)

        log_util.log_error(self.root / "state", component="cli_test", agent="codex", message="sample log")
        logs_res = subprocess.run(
            [sys.executable, str(HARNESS_DIR / "cli.py"), "--root", str(self.root), "logs", "--kind", "errors", "--agent", "codex"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(logs_res.returncode, 0)
        parsed_logs = json.loads(logs_res.stdout)
        self.assertEqual(len(parsed_logs), 1)
        self.assertEqual(parsed_logs[0]["message"], "sample log")

    def test_obsidian_sync_differential_and_bilingual(self) -> None:
        st = SharedMemoryStore(self.root)
        st.ensure_initialized(init_git=False)
        saved = st.save(title="Obsidian Test Note", content="Mirror me cleanly.", kind="decision")
        st.close()

        vault = pathlib.Path(self._tmp.name) / "custom-vault"
        res1 = obsidian_sync.sync_to_obsidian(self.root, target_dir=vault, lang="en")
        self.assertGreaterEqual(res1["written"], 3)
        self.assertTrue((vault / "00_Home.md").is_file())
        self.assertIn("Auto-synced read-only mirror", (vault / "00_Home.md").read_text(encoding="utf-8"))
        self.assertTrue((vault / "projects" / f"{saved['id']}.md").is_file())

        # Second sync with same content should skip unchanged files
        res2 = obsidian_sync.sync_to_obsidian(self.root, target_dir=vault, lang="en")
        self.assertEqual(res2["written"], 0)
        self.assertGreaterEqual(res2["skipped"], 3)

        # Japanese language dashboard
        res3 = obsidian_sync.sync_to_obsidian(self.root, target_dir=vault, lang="ja")
        self.assertIn("閲覧用の自動ミラー", (vault / "00_Home.md").read_text(encoding="utf-8"))
        self.assertGreaterEqual(res3["written"], 1)

    def test_migrate_codex_smoke(self) -> None:
        codex_dir = pathlib.Path(self._tmp.name) / "codex-memories"
        (codex_dir / "skills" / "sample-skill").mkdir(parents=True, exist_ok=True)
        (codex_dir / "memory_summary.md").write_text(
            "## User Profile\nBuilds cross-platform developer tools.\n\n"
            "## User preferences\n- Prefer clean diffs.\n\n"
            "## General Tips\n- Verify live state before reporting.\n",
            encoding="utf-8",
        )
        (codex_dir / "skills" / "sample-skill" / "SKILL.md").write_text(
            "---\ndescription: Sample playbook\n---\nStep 1: Run tests.\n",
            encoding="utf-8",
        )

        stats = migrate_codex.run_migration(codex_dir=codex_dir, store_root=self.root)
        self.assertEqual(stats["summary_sections"], 3)
        self.assertEqual(stats["playbooks"], 1)

        st = SharedMemoryStore(self.root)
        try:
            pb = st.read("playbook-sample-skill")
            self.assertIsNotNone(pb)
            self.assertIn("Step 1: Run tests.", pb["body"])
        finally:
            st.close()


if __name__ == "__main__":
    unittest.main()
