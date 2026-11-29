"""Tests for handover. Run:  python tests/test_handover.py   (add --big for the >4 GB zip test)"""
import hashlib
import http.server
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CLI = REPO / "skill" / "handover" / "handover.py"
INSTALL = REPO / "install.py"
spec = importlib.util.spec_from_file_location("handover", CLI)
handover = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handover)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="handover-test-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), PYTHONIOENCODING="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, *args, stdin=None, script=CLI):
        r = subprocess.run([sys.executable, str(script), *map(str, args)], input=stdin, capture_output=True,
                           text=True, encoding="utf-8", env=self.env, cwd=self.tmp)
        return r.returncode, r.stdout + r.stderr

    def make_project(self, name="bumper"):
        root = self.tmp / name
        (root / "originals").mkdir(parents=True)
        (root / "renders").mkdir()
        (root / "fonts").mkdir()
        (root / "node_modules" / "pkg").mkdir(parents=True)
        (root / "originals" / "clip.mp4").write_bytes(os.urandom(3 * 1024 * 1024))
        (root / "renders" / "draft.mp4").write_bytes(os.urandom(1024 * 1024))
        (root / "fonts" / "My Font.ttf").write_bytes(os.urandom(5000))
        (root / "notes-हिंदी.txt").write_text("unicode name", encoding="utf-8")
        (root / "comp.html").write_text("<html>wave</html>", encoding="utf-8")
        (root / ".env").write_text("ELEVEN_KEY=sk-abcdefghij0123456789abcdef\n", encoding="utf-8")
        (root / "node_modules" / "pkg" / "index.js").write_text("x", encoding="utf-8")
        (root / "exports" / "final").mkdir(parents=True)  # empty output folder a render script writes into
        code, text = self.run_cli("start", root)
        self.assertEqual(code, 0, text)
        state = json.loads((root / ".handover" / "handover.json").read_text(encoding="utf-8"))
        state.update(goal="10 s bumper", steps=[
            {"id": "S1", "title": "Voiceover", "status": "done", "needs": ["ElevenLabs"]},
            {"id": "S2", "title": "Wave animation", "status": "doing"},
            {"id": "S3", "title": "Final mix with paid plugin", "status": "todo", "needs": ["MixPro"]},
            {"id": "S4", "title": "Render", "status": "todo", "needs": ["python"]}],
            tools=[{"name": "ElevenLabs", "paid": True}, {"name": "MixPro", "paid": True},
                   {"name": "python", "cmd": "python"}])
        (root / ".handover" / "handover.json").write_text(json.dumps(state), encoding="utf-8")
        return root


class PackAndOpen(Base):
    def test_round_trip_is_bit_for_bit(self):
        root = self.make_project()
        pack = self.tmp / "out" / "pack.zip"
        code, text = self.run_cli("zip", root, "-o", pack)
        self.assertEqual(code, 0, text)
        self.assertIn("S3 needs MixPro", text)  # paid step still open is called out
        names = zipfile.ZipFile(pack).namelist()
        self.assertIn(".handover/manifest.json", names)
        self.assertNotIn(".env", names)
        self.assertFalse(any(n.startswith("node_modules") for n in names))
        self.assertIn("notes-हिंदी.txt", names)

        dest = self.tmp / "person2"
        code, text = self.run_cli("open", pack, "--to", dest)
        self.assertEqual(code, 0, text)
        self.assertIn("files match, bit for bit", text)
        self.assertTrue((dest / "exports" / "final").is_dir())  # empty folders travel too
        (dest / "exports" / "final").rmdir()
        code, text = self.run_cli("open", dest)
        self.assertEqual(code, 3, text)
        self.assertIn("missing: exports/final/", text)
        (dest / "exports" / "final").mkdir()
        for rel in ["originals/clip.mp4", "renders/draft.mp4", "fonts/My Font.ttf", "comp.html",
                    "notes-हिंदी.txt", ".handover/handover.json", ".handover/HANDOVER.md", "CLAUDE.md"]:
            self.assertEqual(sha(root / rel), sha(dest / rel), rel)
            self.assertLessEqual(abs((root / rel).stat().st_mtime - (dest / rel).stat().st_mtime), 2, rel)
        self.assertFalse((dest / ".env").exists())

    def test_independent_zip_reader_agrees(self):
        # Windows' own unzip (Expand-Archive) must read the same bytes and names.
        # Windows tar.exe is not used: it can't read non-English names on most locales.
        if not shutil.which("powershell"):
            self.skipTest("PowerShell not available")
        root = self.make_project()
        pack = self.tmp / "out" / "pack.zip"
        self.assertEqual(self.run_cli("zip", root, "-o", pack)[0], 0)
        other = self.tmp / "by-windows"
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"Expand-Archive -LiteralPath '{pack}' -DestinationPath '{other}'"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        for rel in ["originals/clip.mp4", "fonts/My Font.ttf", "notes-हिंदी.txt", ".handover/handover.json"]:
            self.assertEqual(sha(root / rel), sha(other / rel), rel)
        code, text = self.run_cli("open", other)  # a hand-extracted folder passes the strict check
        self.assertEqual(code, 0, text)

    def test_empty_handover_is_refused(self):
        root = self.tmp / "empty"
        root.mkdir()
        self.run_cli("start", root)
        code, text = self.run_cli("save", root)
        self.assertEqual(code, 2)
        self.assertIn('"goal" is empty', text)
        self.assertIn('"steps" must list', text)

    def test_unknown_tool_in_needs_is_refused(self):
        root = self.make_project()
        state = json.loads((root / ".handover/handover.json").read_text(encoding="utf-8"))
        state["steps"][0]["needs"] = ["Nope"]
        (root / ".handover/handover.json").write_text(json.dumps(state), encoding="utf-8")
        code, text = self.run_cli("save", root)
        self.assertEqual(code, 2)
        self.assertIn('needs "Nope"', text)

    def test_secret_in_project_blocks_until_handled(self):
        root = self.make_project()
        (root / "config.js").write_text('const apiKey = "sk-proj-abc123def456ghi789jkl0";\n', encoding="utf-8")
        code, text = self.run_cli("save", root)
        self.assertEqual(code, 2)
        self.assertIn("config.js, line 1", text)
        self.assertEqual(self.run_cli("save", root, "--allow-secrets")[0], 0)
        (root / ".handoverignore").write_text("config.js\n", encoding="utf-8")
        self.assertEqual(self.run_cli("save", root)[0], 0)

    def test_secret_written_in_handover_is_hidden(self):
        root = self.make_project()
        notes = root / ".handover" / "HANDOVER.md"
        notes.write_text(notes.read_text(encoding="utf-8") + "\nkey: sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWX\n",
                         encoding="utf-8")
        code, text = self.run_cli("save", root)
        self.assertEqual(code, 0, text)
        body = notes.read_text(encoding="utf-8")
        self.assertNotIn("sk-ant-api03", body)
        self.assertIn("[hidden by handover]", body)

    def test_damaged_pack_is_detected(self):
        root = self.make_project()
        pack = self.tmp / "pack.zip"
        self.run_cli("zip", root, "-o", pack)
        dest = self.tmp / "p2"
        self.assertEqual(self.run_cli("open", pack, "--to", dest)[0], 0)
        clip = dest / "originals" / "clip.mp4"
        data = bytearray(clip.read_bytes())
        data[1000] ^= 0xFF
        clip.write_bytes(bytes(data))
        code, text = self.run_cli("open", dest)  # a folder someone sends is checked strictly
        self.assertEqual(code, 3, text)
        self.assertIn("different: originals/clip.mp4", text)

    def test_corrupted_zip_bytes_are_detected(self):
        root = self.make_project()
        pack = self.tmp / "pack.zip"
        self.run_cli("zip", root, "-o", pack)
        data = bytearray(pack.read_bytes())
        at = data.find(b"originals/clip.mp4") + 200  # inside the stored footage bytes
        data[at] ^= 0xFF
        pack.write_bytes(bytes(data))
        code, text = self.run_cli("open", pack, "--to", self.tmp / "p2")
        self.assertEqual(code, 3, text)

    def test_path_escape_is_refused(self):
        evil = self.tmp / "evil.zip"
        with zipfile.ZipFile(evil, "w") as z:
            z.writestr(".handover/manifest.json", json.dumps({"format": 1, "project": "x", "files": []}))
            z.writestr("../escaped.txt", "nope")
        code, text = self.run_cli("open", evil, "--to", self.tmp / "p2")
        self.assertEqual(code, 3, text)
        self.assertFalse((self.tmp / "escaped.txt").exists())
        self.assertFalse((self.tmp / "p2").exists())

    def test_zip_inside_project_is_refused(self):
        root = self.make_project()
        code, text = self.run_cli("zip", root, "-o", root / "pack.zip")
        self.assertEqual(code, 2)
        self.assertIn("outside the project", text)

    def test_open_refuses_non_empty_folder(self):
        root = self.make_project()
        pack = self.tmp / "pack.zip"
        self.run_cli("zip", root, "-o", pack)
        code, text = self.run_cli("open", pack, "--to", root)
        self.assertEqual(code, 2)
        self.assertIn("already has files", text)

    def test_rule_is_appended_not_rewritten(self):
        root = self.tmp / "proj"
        root.mkdir()
        original = "# My rules\r\nKeep it 10.0 s.".encode("utf-8")
        (root / "CLAUDE.md").write_bytes(original)
        self.run_cli("start", root)
        self.run_cli("start", root)  # running twice adds it once
        data = (root / "CLAUDE.md").read_bytes()
        self.assertTrue(data.startswith(original))
        self.assertEqual(data.count(b"<!-- handover:start -->"), 1)


class Links(Base):
    def test_drive_link_forms(self):
        fid = "1AbCdEfGhIjKlMnOpQr"
        for url in [f"https://drive.google.com/file/d/{fid}/view?usp=sharing",
                    f"https://drive.google.com/open?id={fid}",
                    f"https://drive.google.com/uc?export=download&id={fid}",
                    f"https://drive.usercontent.google.com/download?id={fid}&export=download"]:
            self.assertEqual(handover.drive_file_id(url), fid, url)
        self.assertIsNone(handover.drive_file_id("https://example.com/file/d/123456789012"))
        with self.assertRaises(handover.HandoverError):
            handover.drive_file_id("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQr")

    def test_drive_virus_scan_page_is_followed(self):
        root = self.make_project()
        pack = self.tmp / "pack.zip"
        self.run_cli("zip", root, "-o", pack)
        body = pack.read_bytes()
        page = ('<html><form id="download-form" action="/real" method="get">'
                '<input type="submit" value="Download anyway"/>'
                '<input type="hidden" name="id" value="ABC"><input type="hidden" name="confirm" value="t">'
                '<input type="hidden" name="uuid" value="u-1"></form></html>').encode()

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/real?") and "uuid=u-1" in self.path:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Content-Disposition", 'attachment; filename="bumper-pack.zip"')
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(page)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        real_direct = handover.direct_url
        handover.direct_url = lambda url: (base + "/download?id=ABC", True)
        try:
            got = handover.download("https://drive.google.com/file/d/ABCDEFGHIJKL/view", self.tmp / "dl")
        finally:
            handover.direct_url = real_direct
            srv.shutdown()
            srv.server_close()
        self.assertEqual(got.name, "bumper-pack.zip")
        self.assertEqual(sha(got), sha(pack))

    def test_web_page_instead_of_file_gives_clear_error(self):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<html>Sign in</html>")

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(handover.HandoverError) as e:
                handover.download(f"http://127.0.0.1:{srv.server_port}/x", self.tmp / "dl")
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertIn("Anyone with the link", str(e.exception))


class UsageWarning(Base):
    def feed_status(self, pct, reset_in=3600):
        data = {"model": {"display_name": "Opus 5.5"},
                "rate_limits": {"five_hour": {"used_percentage": pct, "resets_at": int(time.time()) + reset_in}}}
        return self.run_cli("statusline", stdin=json.dumps(data))

    def test_warns_once_per_window_above_threshold(self):
        root = self.make_project()
        code, text = self.feed_status(90)
        self.assertEqual(code, 0)
        self.assertIn("5h 90%", text)
        code, text = self.run_cli("hook", stdin=json.dumps({"cwd": str(root)}))
        msg = json.loads(text)["hookSpecificOutput"]
        self.assertEqual(msg["hookEventName"], "PostToolUse")
        self.assertIn("WARNING steps", msg["additionalContext"])
        self.assertEqual(self.run_cli("hook", stdin=json.dumps({"cwd": str(root)}))[1].strip(), "")

    def test_quiet_below_threshold_and_offers_when_no_pack(self):
        self.feed_status(50)
        self.assertEqual(self.run_cli("hook", stdin="{}")[1].strip(), "")
        self.feed_status(95, reset_in=7200)  # a new window
        code, text = self.run_cli("hook", stdin=json.dumps({"cwd": str(self.tmp)}))
        self.assertIn("offer /handover", json.loads(text)["hookSpecificOutput"]["additionalContext"])

    def test_watcher_never_breaks_on_garbage(self):
        self.assertEqual(self.run_cli("statusline", stdin="not json")[0], 0)
        self.assertEqual(self.run_cli("hook", stdin="not json")[0], 0)
        self.assertEqual(self.run_cli("limit", stdin="not json")[0], 0)


class AutoZipAtLimit(Base):
    def wait_for(self, path, seconds=60):
        end = time.time() + seconds
        while time.time() < end:
            if path.exists():
                return True
            time.sleep(0.5)
        return False

    def test_limit_makes_latest_zip_by_itself_once(self):
        root = self.make_project()
        code, _ = self.run_cli("limit", stdin=json.dumps({"error": "rate_limit", "cwd": str(root / "renders")}))
        self.assertEqual(code, 0)
        latest = self.home / "Handover" / "bumper-latest.zip"
        self.assertTrue(self.wait_for(latest), "no zip appeared")
        time.sleep(1)  # let the background zip finish writing its manifest
        code, text = self.run_cli("open", latest, "--to", self.tmp / "p2")
        self.assertEqual(code, 0, text)
        self.assertIn("files match, bit for bit", text)
        first = latest.stat().st_mtime
        self.run_cli("limit", stdin=json.dumps({"error": "billing_error", "cwd": str(root)}))
        time.sleep(2)
        self.assertEqual(latest.stat().st_mtime, first)  # nothing changed, so no second zip
        log = (self.home / "Handover" / "handover-log.txt").read_text(encoding="utf-8")
        self.assertIn("tokens ran out", log)
        self.assertIn("already up to date", log)

    def test_other_errors_and_other_projects_do_nothing(self):
        root = self.make_project()
        self.run_cli("limit", stdin=json.dumps({"error": "server_error", "cwd": str(root)}))
        self.run_cli("limit", stdin=json.dumps({"error": "rate_limit", "cwd": str(self.home)}))
        time.sleep(2)
        self.assertFalse((self.home / "Handover" / "bumper-latest.zip").exists())

    def test_latest_zip_is_replaced_not_piled_up(self):
        root = self.make_project()
        self.assertEqual(self.run_cli("zip", root, "--latest")[0], 0)
        self.assertEqual(self.run_cli("zip", root, "--latest")[0], 0)
        self.assertEqual(sorted(p.name for p in (self.home / "Handover").glob("*.zip")), ["bumper-latest.zip"])


class Installer(Base):
    def test_install_then_uninstall_restores_settings(self):
        settings = self.home / ".claude" / "settings.json"
        settings.parent.mkdir(parents=True)
        original = {"statusLine": {"type": "command", "command": "echo my-status", "padding": 0},
                    "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "x"}]}]},
                    "theme": "dark"}
        settings.write_text(json.dumps(original), encoding="utf-8")
        rules = self.home / ".claude" / "CLAUDE.md"
        rules_before = "# My rules\r\n@RTK.md\r\nकेवल 10.0 s".encode("utf-8")
        rules.write_bytes(rules_before)
        (self.home / ".config" / "opencode").mkdir(parents=True)

        code, text = self.run_cli(script=INSTALL)
        self.assertEqual(code, 0, text)
        skill = self.home / ".claude" / "skills" / "handover"
        body = (skill / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("{{RUN}}", body)
        self.assertIn(Path(sys.executable).resolve().as_posix(), body)
        cmd = (self.home / ".config" / "opencode" / "commands" / "handover.md").read_text(encoding="utf-8")
        self.assertIn("$ARGUMENTS", cmd)
        self.assertIn((skill / "SKILL.md").as_posix(), cmd)
        now = json.loads(settings.read_text(encoding="utf-8"))
        self.assertIn("handover.py", now["statusLine"]["command"])
        self.assertEqual(now["statusLine"]["padding"], 0)
        self.assertEqual(now["hooks"]["PreToolUse"], original["hooks"]["PreToolUse"])
        self.assertIn("handover.py", json.dumps(now["hooks"]["PostToolUse"]))
        self.assertEqual(now["hooks"]["StopFailure"][0]["matcher"], "rate_limit|billing_error")
        rules_now = rules.read_bytes()
        self.assertTrue(rules_now.startswith(rules_before))
        self.assertIn(b"Plan paid-first", rules_now)
        self.assertIn((skill / "SKILL.md").as_posix().encode(), rules_now)

        self.assertEqual(self.run_cli(script=INSTALL)[0], 0)  # twice is harmless
        now = json.loads(settings.read_text(encoding="utf-8"))
        self.assertEqual(len(now["hooks"]["PostToolUse"]), 1)
        self.assertEqual(len(now["hooks"]["StopFailure"]), 1)
        self.assertEqual(rules.read_bytes().count(b"handover:global-start"), 1)

        # the user's own status line still shows through ours
        r = subprocess.run(now["statusLine"]["command"], shell=True, input="{}", capture_output=True,
                           text=True, env=self.env)
        self.assertIn("my-status", r.stdout)

        code, text = self.run_cli("--uninstall", script=INSTALL)
        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(settings.read_text(encoding="utf-8")), original)
        self.assertEqual(rules.read_bytes(), rules_before)  # your rules file is back byte for byte
        self.assertFalse(skill.exists())
        self.assertFalse((self.home / ".config" / "opencode" / "commands" / "handover.md").exists())

    def test_rule_file_created_by_install_is_removed_by_uninstall(self):
        self.assertEqual(self.run_cli("--no-watch", script=INSTALL)[0], 0)
        rules = self.home / ".claude" / "CLAUDE.md"
        self.assertIn(b"Plan paid-first", rules.read_bytes())
        self.assertEqual(self.run_cli("--uninstall", script=INSTALL)[0], 0)
        self.assertFalse(rules.exists())


class BigFile(Base):
    """Over 4 GB needs zip64. Slow and needs ~14 GB free, so it runs only with --big."""

    def test_over_4gb_round_trip(self):
        if "--big" not in sys.argv:
            self.skipTest("run with --big")
        if shutil.disk_usage(self.tmp).free < 15 * (1 << 30):
            self.skipTest("needs 15 GB free")
        root = self.make_project()
        size = 4 * (1 << 30) + 12345
        big = root / "originals" / "long-take.mov"
        h = hashlib.sha256()
        with open(big, "wb") as f:
            block = os.urandom(1 << 20)
            left = size
            while left:
                part = block[:min(left, len(block))]
                f.write(part)
                h.update(part)
                left -= len(part)
        pack = self.tmp / "big.zip"
        code, text = self.run_cli("zip", root, "-o", pack)
        self.assertEqual(code, 0, text)
        big.unlink()  # free space for the extract
        dest = self.tmp / "p2"
        code, text = self.run_cli("open", pack, "--to", dest)
        self.assertEqual(code, 0, text)
        self.assertEqual((dest / "originals" / "long-take.mov").stat().st_size, size)
        h2 = hashlib.sha256()
        with open(dest / "originals" / "long-take.mov", "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h2.update(chunk)
        self.assertEqual(h.hexdigest(), h2.hexdigest())


if __name__ == "__main__":
    unittest.main(argv=[a for a in sys.argv if a != "--big"], verbosity=2)
