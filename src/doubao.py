import os
import time
from pathlib import Path

from src.content import parse_content, prompt
from src.config import ROOT
from src.network import verify_browser_exit
from src.session import read_session, restore_profile, restore_session, save_profile


class LoginExpired(RuntimeError):
    pass


class ChatInputUnavailable(RuntimeError):
    pass


class SendFailed(RuntimeError):
    pass


RISK_MESSAGES = (
    "受区域限制", "当前地区暂不支持", "访问过于频繁", "请求过于频繁", "操作频繁",
    "安全验证", "人机验证", "滑块", "拖动", "验证码", "验证失败",
)


class Doubao:
    def __init__(self, config, headless=False, profile=None, ini_path=None):
        from DrissionPage import ChromiumOptions, ChromiumPage

        self.config = config
        self.directory = Path(os.getenv("BROWSER_DIRECTORY", ".session/doubao-browser")).resolve()
        self.persist = False
        self.last_diag = {}
        if profile is None and os.getenv("SESSION_MODE") == "profile":
            restore_profile(self.directory)
            profile, ini_path = self.directory / "profile", self.directory / "chrome.ini"
        profile = Path(profile or self.directory / "profile").resolve()
        ini_path = Path(ini_path or self.directory / "chrome.ini").resolve()
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        options = ChromiumOptions(ini_path=str(ini_path if ini_path.exists() else ROOT / "configs/dp.ini"))
        options.set_user_data_path(str(profile))
        options.set_local_port(9222).headless(headless)
        options.set_argument("--no-sandbox")
        options.set_argument("--window-size=1440,1000")
        options.set_argument("--no-first-run")
        options.set_argument("--disable-quic")
        options.remove_argument("--proxy-server")
        options.set_argument("--no-proxy-server")
        # Linux runners have no shared desktop keyring; encryption at rest is handled by the archive.
        options.set_argument("--password-store=basic")
        # Eager mode returns on DOMContentLoaded so slow telemetry/CDN assets over Tailscale DERP
        # do not trigger DrissionPage's 30s page_load abort-and-reload loop.
        options.set_load_mode("eager")
        options.set_timeouts(page_load=max(60, int(self.config.get("page_timeout", 30)) * 2))
        if os.getenv("CHROME_PATH"):
            options.set_browser_path(os.environ["CHROME_PATH"])
        options.save(str(ini_path))
        options = ChromiumOptions(ini_path=str(ini_path))
        self.page = ChromiumPage(options)

    def restore(self):
        if os.getenv("TS_EXIT_NODE"):
            verify_browser_exit(self.page)
        self.page.get(self.config["url"])
        self._wait_page_ready(self.page)
        mode = os.getenv("SESSION_MODE", "none")
        if mode not in ("none", "cookies", "web_storage", "profile"):
            raise ValueError("SESSION_MODE 只能填 none、cookies、web_storage 或 profile")
        if mode in ("cookies", "web_storage"):
            restore_session(self.page, read_session(), mode)
        self.check_login()
        self.persist = mode == "profile"

    def generate(self, word, *, reopen=False):
        self.last_diag = {"word": word}
        if reopen:
            url = self.config["url"]
            if self.page.url == url:
                self.page.refresh()
            else:
                self.page.get(url)
            self._wait_page_ready(self.page)
        self.check_login()
        tab = self.page
        if self.config.get("new_chat"):
            self._click_new_chat(tab)
            self._wait_page_ready(tab)
        return self.wait_for_answer(tab, word)

    def wait_for_answer(self, tab, word):
        from DrissionPage.common import Keys
        from DrissionPage.errors import ElementLostError, NoRectError

        text_prompt = prompt(word)
        owned_listener = not tab.listen.listening
        if owned_listener:
            tab.listen.start(("chat/completion", "send_rate_limit"), method="POST")
        try:
            for attempt in range(3):
                editor = self.find_chat_input(tab)
                try:
                    previous = [ele.text for ele in tab.eles(self.config["answer"], timeout=0)]
                    previous_failed = self._visible_count(tab, self.config.get("failed"))
                    editor.click()
                    if editor.tag == "textarea":
                        time.sleep(0.2)
                        if not editor.run_js("return this.isConnected"):
                            editor = self.find_chat_input(tab)
                            editor.click()
                    self.last_diag = {
                        "word": word,
                        "editor_tag": editor.tag,
                        "editor_testid": editor.attr("data-testid"),
                        "editor_role": editor.attr("role"),
                        "editor_contenteditable": editor.attr("contenteditable"),
                        "editor_placeholder": editor.attr("placeholder"),
                    }
                    if editor.tag == "textarea":
                        editor.run_js("this.focus(); this.select();")
                    else:
                        # DrissionPage's Ctrl+A clear can retain contenteditable drafts; select only this editor.
                        editor.run_js("""this.focus();
                            const range = document.createRange(); range.selectNodeContents(this);
                            const selection = window.getSelection();
                            selection.removeAllRanges(); selection.addRange(range);""")
                    tab.actions.type(Keys.BACKSPACE)
                    editor.input(text_prompt)
                    self.last_diag["input_len_after"] = len(
                        (editor.value if editor.tag == "textarea" else editor.text) or ""
                    )
                    break
                except (ElementLostError, NoRectError):
                    if attempt == 2:
                        raise
                    time.sleep(0.5)
            if owned_listener:
                tab.listen.clear()
            if self.config.get("send"):
                self._click_send(tab, on_still_disabled=lambda: self._retrigger_input(tab, text_prompt))
                # Doubao can swap SSR <textarea> to TipTap mid-click, leaving the draft unsent.
                self._retry_send_if_draft_retained(tab, previous, previous_failed, text_prompt)
            else:
                editor.input(Keys.ENTER)
            deadline = time.monotonic() + self.config["timeout"]
            stable_since, last = time.monotonic(), ""
            while time.monotonic() < deadline:
                if self._visible_count(tab, self.config.get("failed")) > previous_failed:
                    rejection = self._detect_rejection_reason(tab, owned_listener)
                    self.last_diag["failed_icon"] = True
                    self.last_diag["rejection"] = rejection
                    if rejection:
                        self.persist = False
                        raise LoginExpired(f"豆包发送失败（{rejection}），请检查网络出口或页面验证后再重试")
                    raise SendFailed("豆包单次发送失败（未见登录失效或风控限制），请检查网络或重试")
                answers = tab.eles(self.config["answer"], timeout=0)
                try:
                    text = answers[-1].text if answers else ""
                except ElementLostError:
                    time.sleep(0.5)
                    continue
                if text != last:
                    stable_since, last = time.monotonic(), text
                busy = self._visible_count(tab, self.config.get("generating")) > 0
                if text and text not in previous and not busy and time.monotonic() - stable_since >= 4:
                    try:
                        return parse_content(text, word)
                    except ValueError as exc:
                        self.last_diag["parse_error"] = str(exc)
                time.sleep(1)
            raise TimeoutError("豆包未在时限内返回完整内容")
        finally:
            if owned_listener and tab.listen.listening:
                tab.listen.stop()

    def find_chat_input(self, tab, *, prefer_rich=True):
        from DrissionPage.errors import ElementLostError

        selectors = [self.config["input"], *self.config.get("input_fallbacks", [])]
        page_timeout = self.config.get("page_timeout", 30)
        started = time.monotonic()
        deadline = started + page_timeout
        has_rich = prefer_rich and any("contenteditable" in selector for selector in selectors)
        # Doubao initially renders an unhydrated SSR <textarea> and swaps it to TipTap after JS loads.
        textarea_after = started + min(20.0, page_timeout * 0.7) if has_rich else started
        while time.monotonic() < deadline:
            allow_textarea = time.monotonic() >= textarea_after
            for selector in selectors:
                if not allow_textarea and "textarea" in selector:
                    continue
                for editor in tab.eles(selector, timeout=0):
                    try:
                        if editor.states.has_rect and editor.states.is_displayed and editor.states.is_enabled:
                            return editor
                    except ElementLostError:
                        continue
            time.sleep(0.25)
        raise ChatInputUnavailable("豆包输入框不可用，请检查页面加载和输入框选择器")

    def _wait_page_ready(self, tab, timeout=None):
        deadline = time.monotonic() + (timeout or self.config.get("page_timeout", 30))
        while time.monotonic() < deadline:
            try:
                if tab.run_js("return document.readyState") == "complete":
                    break
            except Exception:
                pass
            time.sleep(0.2)
        settle = self.config.get("render_settle", 1.0)
        if settle > 0:
            time.sleep(settle)

    def _click_new_chat(self, tab):
        from DrissionPage.errors import ElementLostError, NoRectError

        page_timeout = self.config.get("page_timeout", 30)
        had_answers = any((ele.text or "").strip() for ele in tab.eles(self.config["answer"], timeout=0))
        deadline = time.monotonic() + page_timeout
        while time.monotonic() < deadline:
            remaining = max(0.5, deadline - time.monotonic())
            new_chat = tab.ele(self.config["new_chat"], timeout=min(2, remaining))
            if new_chat:
                try:
                    if new_chat.states.has_rect and new_chat.states.is_displayed and new_chat.click(timeout=min(2, remaining)):
                        if had_answers:
                            clear_deadline = time.monotonic() + 3
                            while time.monotonic() < clear_deadline:
                                if not any((ele.text or "").strip() for ele in tab.eles(self.config["answer"], timeout=0)):
                                    break
                                time.sleep(0.2)
                        return
                except (ElementLostError, NoRectError):
                    pass
            time.sleep(0.25)
        raise RuntimeError("未找到新建聊天按钮，请更新 new_chat 选择器")

    def _retry_send_if_draft_retained(self, tab, previous, previous_failed, text_prompt):
        from DrissionPage.common import Keys
        from DrissionPage.errors import ElementLostError, NoRectError

        prompt_length = len(text_prompt)
        if prompt_length < 20:
            return
        if self._wait_until_submitted(tab, previous, previous_failed, prompt_length, 2.5):
            return
        # If the send button is disabled after click, Doubao may be awaiting send_rate_limit over DERP;
        # wait patiently before disturbing the editor.
        if not self._has_ready_send_button(tab):
            wait_busy = min(15.0, float(self.config.get("page_timeout", 30)) * 0.5)
            if self._wait_until_submitted(tab, previous, previous_failed, prompt_length, wait_busy):
                return
        budget = max(8.5, float(self.config.get("page_timeout", 30)))
        deadline = time.monotonic() + max(6.0, budget - 2.5)
        attempt = 0
        while time.monotonic() < deadline:
            if self._is_submission_observed(tab, previous, previous_failed, prompt_length):
                return
            attempt += 1
            self.last_diag["send_retried_after_swap"] = True
            self.last_diag["send_retry_attempts"] = attempt
            try:
                self._click_send(tab, by_js=True if attempt >= 2 else None, timeout=2.0)
            except RuntimeError:
                if self._is_submission_observed(tab, previous, previous_failed, prompt_length):
                    return
                self._retrigger_input(tab, text_prompt)
                try:
                    self._click_send(tab, by_js=True if attempt >= 2 else None, timeout=2.0)
                except RuntimeError:
                    if self._is_submission_observed(tab, previous, previous_failed, prompt_length):
                        return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if self._wait_until_submitted(tab, previous, previous_failed, prompt_length, min(3.0, remaining)):
                return
            self.last_diag["send_retried_with_enter"] = True
            try:
                editor = self.find_chat_input(tab, prefer_rich=False)
                editor.click(timeout=2.0)
                tab.actions.type(Keys.ENTER)
            except (ElementLostError, NoRectError, ChatInputUnavailable):
                pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if self._wait_until_submitted(tab, previous, previous_failed, prompt_length, min(3.0, remaining)):
                return
        raise SendFailed("豆包消息未提交（草稿仍滞留在输入框中），请重试")

    def _has_ready_send_button(self, tab):
        from DrissionPage.errors import ElementLostError

        if not self.config.get("send"):
            return False
        for send_button in tab.eles(self.config["send"], timeout=0):
            try:
                if (send_button.states.has_rect
                        and send_button.states.is_displayed
                        and send_button.states.is_enabled
                        and send_button.attr("aria-disabled") != "true"
                        and send_button.attr("data-disabled") != "true"):
                    return True
            except ElementLostError:
                continue
        return False

    def _wait_until_submitted(self, tab, previous, previous_failed, prompt_length, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._is_submission_observed(tab, previous, previous_failed, prompt_length):
                return True
            time.sleep(0.25)
        return self._is_submission_observed(tab, previous, previous_failed, prompt_length)

    def _is_submission_observed(self, tab, previous, previous_failed, prompt_length):
        from DrissionPage.errors import ElementLostError

        if self._visible_count(tab, self.config.get("failed")) > previous_failed:
            return True
        if self._visible_count(tab, self.config.get("generating")) > 0:
            return True
        answers = tab.eles(self.config["answer"], timeout=0)
        if len(answers) > len(previous):
            return True
        for ele in answers:
            try:
                text = ele.text or ""
            except ElementLostError:
                continue
            if text and text not in previous:
                return True
        return self._current_input_length(tab) < int(prompt_length * 0.8)

    def _visible_count(self, tab, selector):
        from DrissionPage.errors import ElementLostError

        if not selector:
            return 0
        count = 0
        for ele in tab.eles(selector, timeout=0):
            try:
                if ele.states.is_displayed:
                    count += 1
            except ElementLostError:
                continue
        return count

    def _detect_rejection_reason(self, tab, owned_listener):
        if not tab.ele(self.config["authenticated"], timeout=0):
            return "登录状态已失效"
        try:
            body = tab.ele("tag:body", timeout=0).text or ""
        except Exception:
            body = ""
        for message in RISK_MESSAGES:
            if message in body:
                return "页面提示：" + message
        # CDP can deliver the SSE response body slightly after the DOM renders the failed icon.
        deadline = time.monotonic() + 1.5
        seen = []
        while True:
            if owned_listener:
                seen.extend(tab.listen.steps(count=50, timeout=0.1))
                packets = seen
            else:
                packets = list(tab.listen._caught.queue) if tab.listen._caught else []
            reason = _packet_rejection_reason(packets)
            if reason:
                return reason
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.15)

    def _current_input_length(self, tab):
        from DrissionPage.errors import ElementLostError

        selectors = [self.config["input"], *self.config.get("input_fallbacks", [])]
        max_len = 0
        for selector in selectors:
            for editor in tab.eles(selector, timeout=0):
                try:
                    if editor.states.has_rect and editor.states.is_displayed and editor.states.is_enabled:
                        content = editor.value if editor.tag == "textarea" else editor.text
                        max_len = max(max_len, len((content or "").strip()))
                except ElementLostError:
                    continue
        return max_len

    def _retrigger_input(self, tab, text_prompt):
        from DrissionPage.common import Keys
        from DrissionPage.errors import ElementLostError, NoRectError

        try:
            editor = self.find_chat_input(tab, prefer_rich=False)
            editor.click()
            content = (editor.value if editor.tag == "textarea" else editor.text) or ""
            if len(content.strip()) < int(len(text_prompt) * 0.8):
                if editor.tag == "textarea":
                    editor.run_js("this.focus(); this.select();")
                else:
                    editor.run_js("""this.focus();
                        const range = document.createRange(); range.selectNodeContents(this);
                        const selection = window.getSelection();
                        selection.removeAllRanges(); selection.addRange(range);""")
                tab.actions.type(Keys.BACKSPACE)
                editor.input(text_prompt)
            else:
                # Wake React's newly hydrated onChange handler after pre-hydration SSR input.
                if editor.tag == "textarea":
                    editor.run_js("this.focus(); this.setSelectionRange(this.value.length, this.value.length);")
                else:
                    editor.run_js("""this.focus();
                        const range = document.createRange(); range.selectNodeContents(this);
                        range.collapse(false);
                        const selection = window.getSelection();
                        selection.removeAllRanges(); selection.addRange(range);""")
                tab.actions.type(Keys.SPACE)
                tab.actions.type(Keys.BACKSPACE)
            self.last_diag["input_retriggered"] = True
        except (ElementLostError, NoRectError):
            pass

    def _click_send(self, tab, on_still_disabled=None, *, by_js=None, timeout=None):
        from DrissionPage.errors import ElementLostError, NoRectError

        page_timeout = self.config.get("page_timeout", 30) if timeout is None else timeout
        started = time.monotonic()
        deadline = started + page_timeout
        next_nudge = started + 5.0
        nudges = 0
        found = False
        while time.monotonic() < deadline:
            for send_button in tab.eles(self.config["send"], timeout=0):
                found = True
                try:
                    ready = (send_button.states.has_rect
                             and send_button.states.is_displayed
                             and send_button.states.is_enabled
                             and send_button.attr("aria-disabled") != "true"
                             and send_button.attr("data-disabled") != "true")
                    self.last_diag["send_button"] = {
                        "displayed": send_button.states.is_displayed,
                        "enabled": send_button.states.is_enabled,
                        "disabled_attr": send_button.attr("disabled"),
                        "aria_disabled": send_button.attr("aria-disabled"),
                        "data_disabled": send_button.attr("data-disabled"),
                        "class": send_button.attr("class"),
                    }
                    if ready and send_button.click(by_js=by_js, timeout=min(2, max(0.5, deadline - time.monotonic()))):
                        return
                except (ElementLostError, NoRectError):
                    pass
            if found and on_still_disabled and nudges < 2 and time.monotonic() >= next_nudge:
                on_still_disabled()
                nudges += 1
                next_nudge = time.monotonic() + 6.0
            time.sleep(0.25)
        if not found:
            raise RuntimeError("未找到发送按钮，请更新 send 选择器")
        raise RuntimeError("豆包发送按钮未就绪，消息未发送，请稍后重跑任务")

    def check_login(self):
        self._check_block_messages()
        if not self.page.ele(self.config["authenticated"], timeout=self.config.get("page_timeout", 30)):
            self._check_block_messages()
            self.persist = False
            raise LoginExpired("豆包登录未确认，请重新登录并检查 authenticated 选择器")

    def _check_block_messages(self):
        body = self.page.ele("tag:body").text
        for message in ("受区域限制", "当前地区暂不支持", "访问过于频繁"):
            if message in body:
                self.persist = False
                raise LoginExpired("豆包页面提示：" + message)

    def close(self):
        self.page.quit()
        if self.persist:
            save_profile(self.directory)


def _packet_rejection_reason(packets):
    for packet in packets:
        url = getattr(packet, "url", "") or ""
        if packet.is_failed or ("completion" not in url and "send_rate_limit" not in url):
            continue
        body = packet.response.body
        if "send_rate_limit" in url and _has_rate_limit_flag(body):
            return "触发发送频率限制"
        if "completion" in url:
            stream = str(body)
            if "710022004" in stream or "rate limited" in stream:
                return "服务端限流 710022004"
            if "semantic_reasoning" in stream:
                return "触发服务端语义验证"
            if "STREAM_ERROR" in stream:
                return "服务端返回 STREAM_ERROR"
    return None


def _has_rate_limit_flag(value):
    if isinstance(value, dict):
        if value.get("is_limit") is True:
            return True
        return any(_has_rate_limit_flag(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_rate_limit_flag(item) for item in value)
    return False
