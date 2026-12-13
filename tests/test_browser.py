import contextlib
import json
import io
import os
import threading
import tempfile
import tarfile
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from src.config import load_config
from src.content import FIELDS
from src.doubao import Doubao
from src.main import generate_cards
from src.session import export_session, save_profile, restore_profile, PROFILE_AAD
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from scripts.remote_login import apply_command


EDITOR_VARIANTS = {
    "nested": '<div data-testid="chat_input_input"><div id="editor" contenteditable="true">旧草稿</div></div>',
    "editable-marker": '<div id="editor" data-testid="chat_input_input" contenteditable="true">旧草稿</div>',
    "textarea-marker": '<textarea id="editor" data-testid="chat_input_input">旧草稿</textarea>',
    "textarea-wrapper": '<div data-testid="chat_input"><textarea id="editor">旧草稿</textarea></div>',
    "textbox": '<div data-guidance-input-boundary><div id="editor" role="textbox" contenteditable="true">旧草稿</div></div>',
    "tiptap": '<div id="editor" class="tiptap ProseMirror" contenteditable="true">旧草稿</div>',
    "placeholder": '<textarea id="editor" placeholder="给豆包发消息">旧草稿</textarea>',
}


class BrowserPage(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/storage/v1/object/authenticated/"):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.server.profile_archive)
            return
        content = {"Word": "approach", **dict.fromkeys(FIELDS, "An example. 中文说明。")}
        page = """<!doctype html><meta charset="utf-8">
        <div id="account">test account</div><button id="new">new chat</button>
        <input id="login-user" type="text"><input id="login-password" type="password">
        <div id="editor" contenteditable="true"><p><br></p></div><button id="send">send</button>
        <pre id="answer"></pre>
        <script>
        document.querySelector('#new').onclick = () => {
          document.querySelector('#answer').textContent = '';
        };
        document.querySelector('#editor').onkeydown = event => {
          if (event.key === 'Enter') {
            event.preventDefault();

          }
        };
        document.querySelector('#editor').oninput = () => {
          if (location.pathname === '/enter' || location.pathname.startsWith('/editor/')) return;
          const send = document.querySelector('#send');
          send.disabled = true;
          clearTimeout(window.sendReady);
          window.sendReady = setTimeout(() => { send.disabled = false; }, 2000);
        };
        document.querySelector('#send').onclick = () => {
          const editor = document.querySelector('#editor');
          window.submittedText = editor.value ?? editor.innerText;
          document.querySelector('#answer').textContent = RESPONSE;
          document.querySelector('#editor').textContent = '';
        };
        </script>""".replace("RESPONSE", json.dumps(json.dumps(content, ensure_ascii=False)))
        if self.path == "/enter":
            page = page.replace("event.preventDefault();", "event.preventDefault(); document.querySelector('#send').click();")
        if self.path == "/rejected":
            page = page.replace(
                "document.querySelector('#answer').textContent = "
                + json.dumps(json.dumps(content, ensure_ascii=False)) + ";",
                "fetch('/chat/completion', {method: 'POST'}).then(() => {"
                "document.querySelector('#answer').innerHTML = '<span id=failed>发送失败</span>';"
                "});")
        if self.path == "/transient-failed":
            self.server.transient_visits += 1
            if self.server.transient_visits <= self.server.transient_fail_visits:
                page = page.replace(
                    "document.querySelector('#answer').textContent = "
                    + json.dumps(json.dumps(content, ensure_ascii=False)) + ";",
                    "fetch('/im/message/send_rate_limit', {method: 'POST'}).then(() => {"
                    "document.querySelector('#answer').innerHTML = '<span id=failed>发送失败</span>';"
                    "});")
        if self.path == "/stale-failed":
            page = page.replace(
                '<div id="account">test account</div>',
                '<div id="account">test account</div><span id="failed">历史失败图标</span>',
            )
        if self.path == "/late-hydrate":
            page = page.replace(
                '<div id="editor" contenteditable="true"><p><br></p></div><button id="send">send</button>',
                '<textarea id="editor" data-testid="chat_input_input"></textarea><button id="send" disabled aria-disabled="true">send</button>',
            )
            page = page.replace(
                "document.querySelector('#editor').oninput = () => {",
                "document.querySelector('#editor').oninput = null;\n"
                "setTimeout(() => {\n"
                "  document.querySelector('#editor').addEventListener('input', event => {\n"
                "    const send = document.querySelector('#send');\n"
                "    const hasText = (event.target.value || '').trim().length > 0;\n"
                "    send.disabled = !hasText;\n"
                "    send.setAttribute('aria-disabled', hasText ? 'false' : 'true');\n"
                "  });\n"
                "}, 2500);\n"
                "const unusedOnInput = () => {",
            )
        if self.path == "/swap-on-send":
            page = page.replace(
                '<div id="editor" contenteditable="true"><p><br></p></div>',
                '<div id="editor-host"><textarea id="editor" data-testid="chat_input_input"></textarea></div>',
            )
            page = page.replace(
                "document.querySelector('#send').onclick = () => {",
                "window.sendClicks = 0;\n"
                "document.querySelector('#send').onclick = () => {\n"
                "  window.sendClicks += 1;\n"
                "  if (window.sendClicks === 1) {\n"
                "    const draft = document.querySelector('#editor').value;\n"
                "    document.querySelector('#editor-host').innerHTML = "
                "'<div id=\"editor\" class=\"tiptap ProseMirror\" contenteditable=\"true\"></div>';\n"
                "    document.querySelector('#editor').textContent = draft;\n"
                "    return;\n"
                "  }\n",
            )
        if self.path == "/ssr-to-tiptap":
            page = page.replace(
                '<div id="editor" contenteditable="true"><p><br></p></div>',
                '<div id="editor-host"><textarea id="editor" data-testid="chat_input_input"></textarea></div>',
            )
            page = page.replace(
                "</script>",
                "setTimeout(() => {"
                "  document.querySelector('#editor-host').innerHTML = "
                "'<div id=\"editor\" class=\"tiptap ProseMirror\" contenteditable=\"true\"><p><br></p></div>';"
                "}, 1200);"
                "</script>",
            )
        if self.path == "/stuck-draft":
            page = page.replace(
                '<div id="editor" contenteditable="true"><p><br></p></div>',
                '<div id="editor" class="tiptap ProseMirror" contenteditable="true"><p><br></p></div>',
            )
            page = page.replace(
                "document.querySelector('#send').onclick = () => {",
                "document.querySelector('#send').onclick = () => { return; };\n"
                "const unusedSend = () => {",
            )
        if self.path == "/missing-editor":
            self.server.editor_visits += 1
            if self.server.editor_visits <= self.server.missing_editor_visits:
                page = page.replace("</script>", "document.querySelector('#editor').remove();</script>")
        if self.path == "/hydrating":
            page = page.replace(
                "</script>",
                "setTimeout(() => {"
                "  const oldEditor = document.querySelector('#editor');"
                "  const nextEditor = oldEditor.cloneNode(true);"
                "  oldEditor.replaceWith(nextEditor);"
                "  nextEditor.onkeydown = event => { if (event.key === 'Enter') event.preventDefault(); };"
                "}, 300);"
                "const sendBtn = document.querySelector('#send');"
                "sendBtn.setAttribute('aria-disabled', 'true');"
                "setTimeout(() => { sendBtn.removeAttribute('aria-disabled'); }, 1200);"
                "</script>",
            )
        if self.path.startswith("/editor/"):
            variant = self.path.removeprefix("/editor/")
            decoys = ('<div hidden data-testid="chat_input_input"><div contenteditable="true">隐藏输入框</div></div>'
                      '<textarea disabled data-testid="chat_input_input">禁用输入框</textarea>'
                      '<textarea readonly data-testid="chat_input_input">只读输入框</textarea>'
                      '<textarea placeholder="搜索对话"></textarea>')
            if variant == "nested":
                decoys += '<textarea data-testid="chat_input_input">可用的备用输入框</textarea>'
            page = page.replace('<div id="editor" contenteditable="true"><p><br></p></div>',
                                decoys + EDITOR_VARIANTS[variant])
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(page.encode())

    def do_POST(self):
        if self.path == "/chat/completion":
            self.server.rejections += 1
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b'event: STREAM_ERROR\ndata: {"error_code":710022004,"error_msg":"rate limited"}\n\n')
            return
        if self.path == "/im/message/send_rate_limit":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "status_code": 0,
                "downlink_body": {"check_message_send_rate_limit_downlink_body": {"is_limit": False, "limit_time": 0}},
            }).encode())
            return
        self.server.profile_archive = self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{}')

    def log_message(self, *args):
        pass


class BrowserTests(unittest.TestCase):
    def test_prompt_uses_visible_doubao_editor_in_supported_layouts(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base_url = f"http://127.0.0.1:{server.server_port}/editor/"
        config = load_config()["doubao"]
        config.update(url=base_url + "nested", timeout=10, page_timeout=5, send="css:#send", answer="css:#answer",
                      authenticated="css:#account", new_chat="css:#new",
                      generating="css:#not-generating", failed="css:#failed")
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": directory}):
            browser = Doubao(config)
            try:
                browser.restore()
                for variant in EDITOR_VARIANTS:
                    with self.subTest(variant=variant):
                        browser.page.get(base_url + variant)
                        self.assertEqual(browser.generate("approach")["Word"], "approach")
                        submitted = browser.page.run_js("return window.submittedText")
                        self.assertIn("approach", submitted)
                        self.assertNotIn("旧草稿", submitted)
            finally:
                browser.close()

    def test_missing_editor_reloads_and_retries_twice(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = load_config()
        config["doubao"].update(
            url=f"http://127.0.0.1:{server.server_port}/missing-editor", timeout=10,
            page_timeout=3, render_settle=0.1,
            input="css:#editor", send="css:#send", answer="css:#answer",
            authenticated="css:#account", new_chat="css:#new",
            generating="css:#not-generating", failed="css:#failed",
        )
        for missing_visits in (2, 3):
            with self.subTest(missing_visits=missing_visits), tempfile.TemporaryDirectory() as directory, \
                    patch("src.main.ROOT", Path(directory)), \
                    patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": directory}):
                server.editor_visits = 0
                server.missing_editor_visits = missing_visits
                manifest = {"selected": ["approach"], "succeeded": [], "failed": {}}
                root = Path(directory)
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout):
                    cards = generate_cards(manifest, config, root, root / "manifest.json")
                self.assertEqual(server.editor_visits, 3)
                output_text = stdout.getvalue()
                if missing_visits == 2:
                    self.assertEqual([card["Word"] for card in cards], ["approach"])
                    self.assertEqual(manifest["succeeded"], ["approach"])
                    self.assertEqual(manifest["failed"], {})
                    self.assertIn("已制卡 1/1：approach", output_text)
                    self.assertNotIn("已跳过", output_text)
                else:
                    self.assertEqual(cards, [])
                    self.assertIn("豆包输入框不可用", manifest["failed"]["approach"])
                    self.assertIn("已跳过 1/1：approach", output_text)
                    self.assertNotIn("已制卡", output_text)

    def test_hydrating_editor_and_aria_disabled_send_button(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = load_config()["doubao"]
        config.update(
            url=f"http://127.0.0.1:{server.server_port}/hydrating", timeout=10,
            page_timeout=10, render_settle=0.1,
            input="css:#editor", send="css:#send", answer="css:#answer",
            authenticated="css:#account", new_chat="css:#new",
            generating="css:#not-generating", failed="css:#failed",
        )
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": directory}):
            browser = Doubao(config)
            try:
                browser.restore()
                self.assertEqual(browser.generate("approach")["Word"], "approach")
            finally:
                browser.close()

    def test_rejected_message_stops_remaining_words_without_retry(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        server.rejections = 0
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = {"attempts": 2, "doubao": {
            "url": f"http://127.0.0.1:{server.server_port}/rejected", "timeout": 5,
            "input": "css:#editor", "send": "css:#send", "answer": "css:#answer",
            "authenticated": "css:#account", "new_chat": "css:#new",
            "generating": "css:#not-generating", "failed": "css:#failed"}}
        manifest = {"selected": ["approach", "context"], "succeeded": [], "failed": {}}
        try:
            with tempfile.TemporaryDirectory() as directory, \
                    patch("src.main.ROOT", Path(directory)), \
                    patch("src.doubao.save_profile") as save_mock, \
                    patch.dict(os.environ, {"SESSION_MODE": "none", "SUPABASE_URL": "", "BROWSER_DIRECTORY": directory}):
                root = Path(directory)
                self.assertEqual(generate_cards(manifest, config, root, root / "manifest.json"), [])
                self.assertEqual(server.rejections, 1)
                self.assertEqual(set(manifest["failed"]), {"approach", "context"})
                for reason in manifest["failed"].values():
                    self.assertIn("发送失败", reason)
                    self.assertIn("710022004", reason)
                self.assertFalse((root / "docs/explanations").exists())
                save_mock.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_transient_send_failure_retries_without_aborting_batch(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = load_config()
        config["attempts"] = 2
        config["doubao"].update(
            url=f"http://127.0.0.1:{server.server_port}/transient-failed", timeout=10,
            page_timeout=5, render_settle=0.1,
            input="css:#editor", send="css:#send", answer="css:#answer",
            authenticated="css:#account", new_chat="css:#new",
            generating="css:#not-generating", failed="css:#failed",
        )
        for fail_visits in (1, 2):
            with self.subTest(fail_visits=fail_visits), tempfile.TemporaryDirectory() as directory, \
                    patch("src.main.ROOT", Path(directory)), \
                    patch("src.doubao.save_profile") as save_mock, \
                    patch.dict(os.environ, {"SESSION_MODE": "none", "SUPABASE_URL": "", "BROWSER_DIRECTORY": directory}):
                server.transient_visits = 0
                server.transient_fail_visits = fail_visits
                manifest = {"selected": ["approach"], "succeeded": [], "failed": {}}
                root = Path(directory)
                cards = generate_cards(manifest, config, root, root / "manifest.json")
                self.assertEqual(server.transient_visits, 2)
                if fail_visits == 1:
                    self.assertEqual([card["Word"] for card in cards], ["approach"])
                    self.assertEqual(manifest["succeeded"], ["approach"])
                    self.assertEqual(manifest["failed"], {})
                else:
                    self.assertEqual(cards, [])
                    self.assertIn("单次发送失败", manifest["failed"]["approach"])
                    save_mock.assert_not_called()

    def test_textarea_swap_swallowing_click_retries_send_and_succeeds(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = load_config()["doubao"]
        config.update(
            url=f"http://127.0.0.1:{server.server_port}/swap-on-send", timeout=20,
            page_timeout=10, render_settle=0.1,
            send="css:#send", answer="css:#answer",
            authenticated="css:#account", new_chat="css:#new",
            generating="css:#not-generating", failed="css:#failed",
        )
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": directory}):
            browser = Doubao(config)
            try:
                browser.restore()
                self.assertEqual(browser.generate("approach")["Word"], "approach")
                self.assertEqual(browser.page.run_js("return window.sendClicks"), 2)
                self.assertTrue(browser.last_diag.get("send_retried_after_swap"))
            finally:
                browser.close()

    def test_stale_failed_icon_baseline_and_external_listener_rejection(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        server.rejections = 0
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = load_config()["doubao"]
        config.update(
            url=f"http://127.0.0.1:{server.server_port}/stale-failed", timeout=15,
            page_timeout=10, render_settle=0.1,
            input="css:#editor", send="css:#send", answer="css:#answer",
            authenticated="css:#account", new_chat="css:#new",
            generating="css:#not-generating", failed="css:#failed",
        )
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": directory}):
            browser = Doubao(config)
            try:
                browser.restore()
                # Pre-existing failed icon from earlier history must not abort a fresh valid answer.
                self.assertEqual(browser.generate("approach")["Word"], "approach")
                # External listener (as in scripts/session.py) must still detect 710022004 without draining queue.
                browser.page.listen.start(True)
                browser.page.get(f"http://127.0.0.1:{server.server_port}/rejected")
                from src.doubao import LoginExpired
                with self.assertRaisesRegex(LoginExpired, "710022004"):
                    browser.generate("approach")
                self.assertGreater(browser.page.listen._caught.qsize(), 0)
            finally:
                browser.close()

    def test_late_hydrated_textarea_retriggers_input_to_enable_send(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = load_config()["doubao"]
        config.update(
            url=f"http://127.0.0.1:{server.server_port}/late-hydrate", timeout=20,
            page_timeout=15, render_settle=0.1,
            input="css:#editor", input_fallbacks=[],
            send="css:#send", answer="css:#answer",
            authenticated="css:#account", new_chat="css:#new",
            generating="css:#not-generating", failed="css:#failed",
        )
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": directory}):
            browser = Doubao(config)
            try:
                browser.restore()
                self.assertEqual(browser.generate("approach")["Word"], "approach")
                self.assertTrue(browser.last_diag.get("input_retriggered"))
            finally:
                browser.close()

    def test_ssr_textarea_waits_for_tiptap_and_stuck_draft_fails_fast(self):
        from src.doubao import SendFailed

        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        config = load_config()["doubao"]
        config.update(
            url=f"http://127.0.0.1:{server.server_port}/ssr-to-tiptap", timeout=60,
            page_timeout=10, render_settle=0.1,
            send="css:#send", answer="css:#answer",
            authenticated="css:#account", new_chat="css:#new",
            generating="css:#not-generating", failed="css:#failed",
        )
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"SESSION_MODE": "none", "BROWSER_DIRECTORY": directory}):
            browser = Doubao(config)
            try:
                browser.restore()
                self.assertEqual(browser.generate("approach")["Word"], "approach")
                self.assertEqual(browser.last_diag.get("editor_tag"), "div")
                browser.page.get(f"http://127.0.0.1:{server.server_port}/stuck-draft")
                started = time.monotonic()
                with self.assertRaisesRegex(SendFailed, "草稿仍滞留"):
                    browser.generate("approach")
                self.assertLess(time.monotonic() - started, 25)
                self.assertTrue(browser.last_diag.get("send_retried_after_swap"))
                self.assertTrue(browser.last_diag.get("send_retried_with_enter"))
            finally:
                browser.close()

    def test_chrome_query_and_storage_restore_in_fresh_profile(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), BrowserPage)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = {"url": f"http://127.0.0.1:{server.server_port}/", "timeout": 20,
                  "input": "css:#editor", "send": "css:#send", "answer": "css:#answer", "authenticated": "css:#account",
                  "new_chat": "css:#new", "generating": "css:#not-generating"}
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "session.json"
                bundle = Path(directory) / "browser"
                bundle.mkdir()
                with patch.dict(os.environ, {"SESSION_MODE": "none", "SUPABASE_URL": "", "BROWSER_DIRECTORY": directory}):
                    browser = Doubao(config, profile=bundle / "profile", ini_path=bundle / "chrome.ini")
                    try:
                        browser.restore()
                        login_fields = {"login_user": "css:#login-user", "login_password": "css:#login-password"}
                        apply_command(browser.page, login_fields,
                                      {"action": "credentials", "user": "initial-account", "password": "initial-secret"})
                        apply_command(browser.page, login_fields,
                                      {"action": "credentials", "user": "updated-account", "password": "updated-secret"})
                        self.assertEqual(browser.page.ele("css:#login-user").value, "updated-account")
                        self.assertEqual(browser.page.ele("css:#login-password").value, "updated-secret")
                        browser.page.set.local_storage("local-probe", "value")
                        browser.page.set.session_storage("session-probe", "value")
                        browser.page.set.cookies([{"name": "probe", "value": "ok", "domain": "127.0.0.1", "path": "/", "expires": time.time() + 3600}])
                        export_session(browser.page, path)
                    finally:
                        browser.close()
                with patch.dict(os.environ, {"SESSION_MODE": "profile",
                                             "SUPABASE_URL": config["url"].rstrip("/"),
                                             "SUPABASE_SERVICE_ROLE_KEY": "test-key",
                                             "SUPABASE_SESSION_BUCKET": "browser-sessions",
                                             "SUPABASE_PROFILE_OBJECT": "doubao-profile.tar.gz.enc",
                                             "BROWSER_DIRECTORY": str(Path(directory) / "restored"),
                                             "BROWSER_PROFILE_KEY": base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)).decode()}):
                    cache = bundle / "profile/Default/Cache"
                    cache.mkdir(exist_ok=True)
                    (cache / "discard-me").write_text("Cached asset")
                    model = bundle / "profile/optimization_guide_model_store/43"
                    model.mkdir(parents=True)
                    (model / "model.bin").write_bytes(b"Downloaded Chrome prediction model")
                    save_profile(bundle)
                    encrypted_archive = server.profile_archive
                    cipher = AESGCM(base64.urlsafe_b64decode(os.environ["BROWSER_PROFILE_KEY"]))
                    self.assertFalse(encrypted_archive.startswith(b"\x1f\x8b"))
                    decrypted = cipher.decrypt(encrypted_archive[:12], encrypted_archive[12:], PROFILE_AAD)
                    self.assertLess(len(encrypted_archive), len(decrypted) + 64)
                    with tarfile.open(fileobj=io.BytesIO(decrypted), mode="r:gz") as archive:
                        self.assertNotIn("./profile/Default/Cache/discard-me", archive.getnames())
                        self.assertIn("./chrome.ini", archive.getnames())
                        self.assertNotIn("./profile/optimization_guide_model_store/43/model.bin", archive.getnames())
                    browser = Doubao(config)
                    try:
                        browser.restore()
                        browser.page.set.local_storage("after-restore", "saved-on-close")
                        self.assertTrue((browser.directory / "chrome.ini").is_file())
                        self.assertEqual(browser.page.local_storage("local-probe"), "value")
                        self.assertIn("probe", [cookie["name"] for cookie in browser.page.cookies()])
                        browser.page.ele(config["input"]).input("旧草稿")
                        self.assertEqual(browser.generate("approach")["Word"], "approach")
                        submitted = browser.page.run_js("return window.submittedText")
                        self.assertNotIn("旧草稿", submitted)
                        self.assertIn("approach", submitted)
                    finally:
                        browser.close()
                    with patch.dict(os.environ, {"BROWSER_DIRECTORY": str(Path(directory) / "second-runner")}):
                        browser = Doubao(config)
                        try:
                            browser.restore()
                            self.assertEqual(browser.page.local_storage("after-restore"), "saved-on-close")
                        finally:
                            browser.close()
                    restored = Path(directory) / "roundtrip"
                    restore_profile(restored)
                    self.assertTrue((restored / "profile/Local State").is_file())
                    server.profile_archive = encrypted_archive[:-1] + bytes([encrypted_archive[-1] ^ 1])
                    rejected = Path(directory) / "tampered"
                    with self.assertRaisesRegex(RuntimeError, "解密失败"):
                        restore_profile(rejected)
                    self.assertFalse(rejected.exists())
                    server.profile_archive = encrypted_archive
                with patch.dict(os.environ, {"SESSION_MODE": "web_storage", "SESSION_FILE": str(path), "SUPABASE_URL": "",
                                             "BROWSER_DIRECTORY": str(Path(directory) / "json-restored")}):
                    enter_config = {key: value for key, value in config.items() if key not in ("send", "new_chat")}
                    enter_config["url"] = config["url"] + "enter"
                    browser = Doubao(enter_config)
                    try:
                        browser.restore()
                        self.assertEqual(browser.page.local_storage("local-probe"), "value")
                        self.assertEqual(browser.page.session_storage("session-probe"), "value")
                        self.assertIn("probe", [cookie["name"] for cookie in browser.page.cookies()])
                        self.assertEqual(browser.generate("approach")["Word"], "approach")
                        self.assertEqual(browser.page.session_storage("session-probe"), "value")
                    finally:
                        browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
import base64
