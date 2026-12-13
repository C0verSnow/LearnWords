"""Observe Doubao login inside the Docker Chromium container and upload the encrypted profile.

参考 C0verSnow/TGMusic (https://github.com/C0verSnow/TGMusic/blob/main/scripts/docker_session.py)
的设计：在独立容器观察登录态，由宿主正常停止整个浏览器容器后再加密归档上传。
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.request import urlopen

from src.config import load_config
from src.session import check_profile_storage, save_profile

STATE = Path("/state")
PROFILE = STATE / "browser-config" / ".config" / "chromium"
INI_INPUT = Path("/input/chrome.ini")
BLOCK_MESSAGES = ("受区域限制", "当前地区暂不支持", "访问过于频繁")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["prepare", "observe", "upload", "probe"])
    args = parser.parse_args()
    if args.mode == "probe":
        probe()
        return
    if args.mode == "observe":
        observe()
        return
    if args.mode == "prepare":
        prepare()
        return
    upload()


def prepare():
    check_profile_storage()
    (STATE / "login-ready.json").unlink(missing_ok=True)
    (STATE / "upload-result.json").unlink(missing_ok=True)
    (STATE / "preflight.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
    print("Supabase 存储连接和加密密钥已检查；开始人工登录。", flush=True)


def connect_browser(timeout=90):
    from DrissionPage import ChromiumOptions, ChromiumPage

    for _ in range(timeout):
        try:
            with urlopen("http://127.0.0.1:9222/json/version", timeout=2) as response:
                version = json.load(response)["Browser"]
            break
        except OSError:
            time.sleep(1)
    else:
        raise RuntimeError("Chromium 调试连接未就绪；未上传任何档案。")
    options = ChromiumOptions(read_file=False).set_address("127.0.0.1:9222").existing_only(True)
    page = ChromiumPage(options)
    return page, version


def probe():
    page, version = connect_browser()
    with urlopen("http://127.0.0.1:3000/", timeout=10) as response:
        if response.status != 200:
            raise RuntimeError("Docker browser GUI is unavailable")
    if "HeadlessChrome" in page.run_js("return navigator.userAgent"):
        raise RuntimeError("Expected a headed browser")
    print("Prebuilt Docker GUI and DevTools attachment verified: " + version, flush=True)


def detect_doubao_state(page, config):
    try:
        body = page.ele("tag:body", timeout=0).text or ""
    except Exception:
        body = ""
    for message in BLOCK_MESSAGES:
        if message in body:
            return "BLOCKED:" + message
    auth_ele = page.ele(config["authenticated"], timeout=0)
    if auth_ele and auth_ele.states.is_displayed:
        return "VALID"
    if page.ele('css:[role="dialog"]', timeout=0):
        return "LOGIN_MODAL"
    if page.ele('css:[data-testid="to_login_button"]', timeout=0):
        return "LOGGED_OUT"
    return "UNKNOWN"


def open_login_modal_once(page):
    button = page.ele('css:[data-testid="to_login_button"]', timeout=0) or page.ele(
        'xpath://button[normalize-space(.)="登录"]', timeout=0
    )
    if button and button.states.is_displayed:
        button.click()
        return True
    return False


def observe():
    config = load_config()["doubao"]
    page, version = connect_browser()
    if "doubao.com" not in (page.url or ""):
        page.get(config["url"])
    deadline = time.monotonic() + int(os.getenv("LEARNWORDS_LOGIN_TIMEOUT", "1800"))
    previous = None
    modal_opened = False
    unknown_since = None
    hint_printed = False
    while time.monotonic() < deadline:
        state = detect_doubao_state(page, config)
        if state != previous:
            print("豆包登录状态：" + state, flush=True)
            previous = state
        if state == "LOGGED_OUT" and not modal_opened:
            modal_opened = open_login_modal_once(page)
        if state == "VALID":
            # 稍等页面写入 Cookie 与存储后再通知宿主停容器，避免刚跳转就退出。
            time.sleep(3)
            if detect_doubao_state(page, config) == "VALID":
                (STATE / "login-ready.json").write_text(
                    json.dumps({
                        "state": "VALID",
                        "browser_version": version,
                        "authenticated": config["authenticated"],
                    }),
                    encoding="utf-8",
                )
                # 宿主随后停止整个浏览器容器，避免镜像的守护进程在归档时重新启动 Chromium。
                print("登录已验证，正在关闭浏览器容器并自动加密归档。", flush=True)
                return
        if state == "UNKNOWN":
            unknown_since = unknown_since or time.monotonic()
            if not hint_printed and time.monotonic() - unknown_since >= 15:
                testids = collect_account_testids(page)
                if testids:
                    print("提示：未见登录按钮但未命中 authenticated 选择器，页面相关 testid：" + ", ".join(testids), flush=True)
                    hint_printed = True
        else:
            unknown_since = None
        time.sleep(2)
    raise RuntimeError("等待登录超时；未上传失效或空白档案。")


def collect_account_testids(page):
    try:
        items = page.run_js("""
            return [...document.querySelectorAll('[data-testid]')].map(e => e.getAttribute('data-testid'))
              .filter(t => t && /avatar|account|user|profile|login/i.test(t));
        """) or []
        return sorted(set(items))[:20]
    except Exception:
        return []


def upload():
    ready_path = STATE / "login-ready.json"
    if not ready_path.is_file():
        raise RuntimeError("尚未确认有效登录，拒绝上传；请先完成浏览器登录。")
    ready = json.loads(ready_path.read_text(encoding="utf-8"))
    if ready.get("state") != "VALID":
        raise RuntimeError("登录状态无效，拒绝上传；保留已有备份。")
    if not PROFILE.is_dir():
        raise RuntimeError("未找到容器 Chromium 用户目录，无法归档。")
    if not INI_INPUT.is_file():
        raise RuntimeError("未找到浏览器 ini 配置文件，无法归档。")
    encrypted_copy = STATE / "doubao-profile.latest.enc"
    archived = save_profile(None, profile_dir=PROFILE, ini_path=INI_INPUT, encrypted_copy=encrypted_copy)
    bucket = os.getenv("SUPABASE_SESSION_BUCKET", "browser-sessions")
    obj = os.getenv("SUPABASE_PROFILE_OBJECT", "doubao-profile.tar.gz.enc")
    (STATE / "upload-result.json").write_text(
        json.dumps({
            "object": f"{bucket}/{obj}",
            "files": len(archived),
            "browser_version": ready.get("browser_version"),
        }),
        encoding="utf-8",
    )


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
