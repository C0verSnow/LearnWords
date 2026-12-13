import base64
import json
import os
import stat
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import yaml
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from scripts import docker_login, docker_session
from src.config import ROOT, load_config
from src.doubao import Doubao
from src.session import check_profile_storage, restore_profile


class SupabaseStorageServer(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/storage/v1/object/authenticated/"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.server.uploaded)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        if self.path.startswith("/storage/v1/object/list/"):
            self.send_response(self.server.list_status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"[]")
            return
        self.server.uploaded = body
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"Key":"browser-sessions/doubao-profile.tar.gz.enc"}')

    def log_message(self, *args):
        pass


class DoubaoStatePage(BaseHTTPRequestHandler):
    def do_GET(self):
        pages = {
            "/logged-out": (
                '<!doctype html><meta charset="utf-8">'
                '<button data-testid="to_login_button" onclick="'
                "const d=document.createElement('div');d.setAttribute('role','dialog');"
                "d.textContent='扫码登录';document.body.appendChild(d);"
                '">登录</button>'
            ),
            "/valid": (
                '<!doctype html><meta charset="utf-8">'
                '<div data-sidebar-footer-account-menu>'
                '<button data-testid="chat_header_avatar_button">已登录</button></div>'
            ),
            "/valid-new-sidebar": (
                '<!doctype html><meta charset="utf-8">'
                '<img data-testid="chat_header_avatar_button" alt="avatar">'
            ),
            "/blocked": '<!doctype html><meta charset="utf-8"><body>当前地区暂不支持访问</body>',
        }
        body = pages.get(self.path, '<!doctype html><meta charset="utf-8"><body>loading</body>')
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, *args):
        pass


class DockerLoginTests(unittest.TestCase):
    def test_docker_session_prepare_upload_and_restore_roundtrip(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), SupabaseStorageServer)
        server.uploaded = b""
        server.list_status = 200
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        key = base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)).decode()
        env = {
            "BROWSER_PROFILE_KEY": key,
            "SUPABASE_URL": f"http://127.0.0.1:{server.server_port}",
            "SUPABASE_SERVICE_ROLE_KEY": "test-service-key",
            "SUPABASE_SESSION_BUCKET": "browser-sessions",
            "SUPABASE_PROFILE_OBJECT": "doubao-profile.tar.gz.enc",
        }
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            profile = state / "browser-config" / ".config" / "chromium"
            (profile / "Default" / "Cache").mkdir(parents=True)
            (profile / "Local State").write_text('{"os_crypt":{}}', encoding="utf-8")
            (profile / "Default" / "Cookies").write_bytes(b"cookie-secret-payload")
            (profile / "Default" / "Cache" / "discard.bin").write_bytes(b"cache-bytes")
            (profile / "SingletonLock").write_text("lock", encoding="utf-8")
            ini_input = ROOT / "configs/dp.ini"

            with patch.dict(os.environ, env, clear=False), \
                    patch.object(docker_session, "STATE", state), \
                    patch.object(docker_session, "PROFILE", profile), \
                    patch.object(docker_session, "INI_INPUT", ini_input):
                docker_session.prepare()
                self.assertTrue((state / "preflight.json").is_file())

                with self.assertRaisesRegex(RuntimeError, "尚未确认有效登录"):
                    docker_session.upload()

                (state / "login-ready.json").write_text(json.dumps({"state": "LOGGED_OUT"}), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "登录状态无效"):
                    docker_session.upload()

                (state / "login-ready.json").write_text(
                    json.dumps({"state": "VALID", "browser_version": "Chrome/130.0"}),
                    encoding="utf-8",
                )
                docker_session.upload()

                result = json.loads((state / "upload-result.json").read_text(encoding="utf-8"))
                self.assertEqual(result["object"], "browser-sessions/doubao-profile.tar.gz.enc")
                self.assertEqual(result["browser_version"], "Chrome/130.0")
                copy_path = state / "doubao-profile.latest.enc"
                self.assertTrue(copy_path.is_file())
                self.assertEqual(stat.S_IMODE(copy_path.stat().st_mode), 0o600)
                self.assertEqual(server.uploaded, copy_path.read_bytes())
                self.assertNotIn(b"cookie-secret-payload", server.uploaded)

                restored = Path(tmp) / "restored"
                restore_profile(restored)
                self.assertTrue((restored / "chrome.ini").is_file())
                self.assertEqual((restored / "profile/Default/Cookies").read_bytes(), b"cookie-secret-payload")
                self.assertTrue((restored / "profile/Local State").is_file())
                self.assertFalse((restored / "profile/Default/Cache/discard.bin").exists())
                self.assertFalse((restored / "profile/SingletonLock").exists())

                server.list_status = 403
                with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
                    check_profile_storage()

    def test_detect_doubao_state_and_modal_click_in_real_chrome(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), DoubaoStatePage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        config = load_config()["doubao"]
        origin = f"http://127.0.0.1:{server.server_port}"
        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": tmp}):
            browser = Doubao(config)
            try:
                browser.page.get(origin + "/logged-out")
                self.assertEqual(docker_session.detect_doubao_state(browser.page, config), "LOGGED_OUT")
                self.assertTrue(docker_session.open_login_modal_once(browser.page))
                self.assertEqual(docker_session.detect_doubao_state(browser.page, config), "LOGIN_MODAL")

                browser.page.get(origin + "/valid")
                self.assertEqual(docker_session.detect_doubao_state(browser.page, config), "VALID")

                browser.page.get(origin + "/valid-new-sidebar")
                self.assertEqual(docker_session.detect_doubao_state(browser.page, config), "VALID")

                browser.page.get(origin + "/blocked")
                self.assertEqual(
                    docker_session.detect_doubao_state(browser.page, config),
                    "BLOCKED:当前地区暂不支持",
                )
            finally:
                browser.close()

    def test_load_environment_and_stop_browser_guardrails(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                '# comment\nINFISICAL_PROJECT_ID="proj-1"\nINFISICAL_SECRET_PATH=/from-file\n',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {"INFISICAL_SECRET_PATH": "/from-env"}, clear=True):
                loaded = docker_login.load_environment(env_file)
                self.assertEqual(loaded["INFISICAL_PROJECT_ID"], "proj-1")
                self.assertEqual(loaded["INFISICAL_SECRET_PATH"], "/from-env")

        compose = ["docker", "compose", "-f", "docker-compose.login.yml"]

        def fake_run(cmd, **kwargs):
            if cmd[-2:] == ["stop", "browser"]:
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if "ps" in cmd:
                return subprocess.CompletedProcess(cmd, 0, "cid-1\n", "")
            return subprocess.CompletedProcess(cmd, 0, self.state_json, "")

        self.state_json = json.dumps({"Running": False, "ExitCode": 0})
        with patch.object(docker_login.subprocess, "run", side_effect=fake_run):
            docker_login.stop_browser(compose, {})

        self.state_json = json.dumps({"Running": False, "ExitCode": 137})
        with patch.object(docker_login.subprocess, "run", side_effect=fake_run):
            with self.assertRaisesRegex(RuntimeError, "未正常关闭"):
                docker_login.stop_browser(compose, {})

        self.state_json = json.dumps({"Running": True, "ExitCode": 0})
        with patch.object(docker_login.subprocess, "run", side_effect=fake_run):
            with self.assertRaisesRegex(RuntimeError, "未正常关闭"):
                docker_login.stop_browser(compose, {})

    def test_docker_compose_login_uses_pinned_images_and_localhost_only(self):
        data = yaml.safe_load((ROOT / "docker-compose.login.yml").read_text(encoding="utf-8"))
        services = data["services"]
        for name in ("browser", "observer", "uploader"):
            self.assertIn("@sha256:", services[name]["image"])
        self.assertTrue(all(port.startswith("127.0.0.1:") for port in services["browser"]["ports"]))
        self.assertIn("stop_grace_period", services["browser"])
        cli = services["browser"]["environment"]["CHROME_CLI"]
        self.assertIn("--password-store=basic", cli)
        self.assertIn("https://www.doubao.com/chat/", cli)
