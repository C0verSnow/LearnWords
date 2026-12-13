import argparse
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import time
from collections import Counter
from urllib.parse import urlsplit
from pathlib import Path

import requests

from scripts.tailscale_split import target_addresses
from src.config import load_config, required_env
from src.content import parse_content
from src.doubao import Doubao, SendFailed
from src.session import restore_profile, save_profile


def main():
    config = load_config()
    parser = argparse.ArgumentParser(description="人工登录与会话恢复实验，不输出凭据")
    parser.add_argument("action", choices=("capture", "probe", "migrate", "domains"))
    parser.add_argument("--profile", help="包含 ini 和完整用户目录的独立实验目录")
    args = parser.parse_args()
    if args.action == "migrate":
        migrate_legacy_profile()
        return
    if args.action == "domains":
        inspect_page_domains(config["doubao"])
        return
    directory = Path(args.profile or ".session/doubao-browser")
    browser = Doubao(config["doubao"],
                     profile=directory / "profile" if args.action == "capture" else None,
                     ini_path=directory / "chrome.ini" if args.action == "capture" else None)
    ws_events = []
    try:
        if args.action == "capture":
            browser.page.get(config["doubao"]["url"])
            input("请在浏览器登录豆包，确认可以发消息后按回车：")
            browser.check_login()
            browser.close()
            browser = None
            save_profile(directory)
            print("ini 和完整用户目录已加密保存至私有 Supabase。")
        else:
            started = time.monotonic()
            browser.page.listen.start(("doubao.com", "bytedance.com", "zijieapi.com"), method="POST")
            ws_events = attach_ws_observer(browser.page)
            browser.restore()
            print("Doubao login restore confirmed.", flush=True)
            try:
                browser.generate("approach")
                attempt_used = 1
            except SendFailed as first_error:
                print(f"Probe attempt 1 SendFailed ({first_error}); retrying with reopen=True.", flush=True)
                browser.generate("approach", reopen=True)
                attempt_used = 2
            editor_tag = browser.last_diag.get("editor_tag") or "unknown"
            dns_direct, dns_tun = parse_dnsmasq_queries()
            print(f"登录恢复及完整内容查询通过，用时 {time.monotonic() - started:.1f} 秒（尝试 {attempt_used} 次，编辑器：{editor_tag}）。", flush=True)
            print("Probe DNS/WS summary: " + json.dumps(
                {"dns_direct": dns_direct, "dns_tun": dns_tun, "ws_events": ws_events[-20:]},
                ensure_ascii=False,
            ), flush=True)
    except Exception as error:
        from scripts.remote_login import snapshot, storage

        browser.persist = False
        page_state = snapshot(browser.page)
        network = request_status(browser.page)
        print("Probe failure summary: " + json.dumps(
            safe_failure_summary(browser.page, page_state, network, config["doubao"], "approach", error,
                                 browser.last_diag, ws_events if args.action == "probe" else None),
            ensure_ascii=False,
        ), flush=True)
        storage("POST", "probe/doubao-diagnostic.json", {
            "mode": os.getenv("SESSION_MODE", "profile"), **page_state,
            "network": network})
        print("Probe failed; page diagnostic saved privately.", flush=True)
        raise
    finally:
        if browser is not None:
            browser.close()


def inspect_page_domains(config):
    directory = Path(".session/domain-observation")
    browser = Doubao(config, profile=directory / "profile", ini_path=directory / "chrome.ini")
    try:
        browser.page.listen.start(True)
        browser.page.get(config["url"])
        time.sleep(15)
        hosts = {}
        for packet in browser.page.listen.steps(timeout=1):
            host = urlsplit(packet.url).hostname
            if not host:
                continue
            hosts.setdefault(host, set()).add("failed" if packet.is_failed else str(packet.response.status))
        print("豆包匿名页面实际请求域名与状态（无路径、正文或凭据）：", flush=True)
        print(json.dumps({host: sorted(statuses) for host, statuses in sorted(hosts.items())}, ensure_ascii=False), flush=True)
    finally:
        browser.close()


def migrate_legacy_profile():
    url = (required_env("SUPABASE_URL").rstrip("/") + "/storage/v1/object/authenticated/"
           + os.getenv("SUPABASE_SESSION_BUCKET", "browser-sessions") + "/doubao-profile.tar.gz")
    try:
        response = requests.get(url, headers={
            "Authorization": "Bearer " + required_env("SUPABASE_SERVICE_ROLE_KEY"),
            "apikey": required_env("SUPABASE_SERVICE_ROLE_KEY"),
        }, timeout=120)
    except requests.RequestException:
        raise RuntimeError("旧浏览器目录下载失败") from None
    if not response.ok:
        raise RuntimeError(f"旧浏览器目录下载失败（HTTP {response.status_code}）")
    with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as restored:
        with tarfile.open(fileobj=io.BytesIO(response.content), mode="r:gz") as archive:
            archive.extractall(source, filter="data")
        archived_files = save_profile(source)
        restore_profile(restored)
        source_files = {path: (Path(source) / path).read_bytes() for path in archived_files}
        restored_files = {p.relative_to(restored): p.read_bytes() for p in Path(restored).rglob("*") if p.is_file()}
        if source_files != restored_files:
            raise RuntimeError("加密迁移后的回读不一致，请保留旧对象排查")
    print("旧 profile 已加密迁移并回读核对一致；旧对象保留，登录有效性仍须独立 Probe。", flush=True)


def request_status(page):
    targets = target_addresses()
    pending = [{"host": urlsplit(packet.url).hostname, "path": urlsplit(packet.url).path,
                "completion": "completion" in urlsplit(packet.url).path}
               for packet in list(page.listen._request_ids.values())]
    results = []
    for packet in page.listen.steps(count=500, timeout=1):
        response = packet._raw_response or {}
        body = None if packet.is_failed else packet.response.body
        code = next((body[key] for key in ("code", "status_code", "statusCode", "error_code")
                     if isinstance(body.get(key), int)), None) if isinstance(body, dict) else None
        stream = str(body) if "completion" in urlsplit(packet.url).path else ""
        stream_codes = sorted({int(match) for match in re.findall(r'"(?:error_code|status_code|code)"\s*:\s*(\d+)', stream)})
        results.append({"host": urlsplit(packet.url).hostname, "path": urlsplit(packet.url).path,
                        "network_failed": packet.is_failed,
                        "http_status": response.get("status"), "code": code,
                        "stream_codes": stream_codes,
                        "stream_error": "STREAM_ERROR" in stream,
                        "rate_limited": "rate limited" in stream,
                        "error_710022004": "710022004" in stream,
                        "semantic_verification": "semantic_reasoning" in stream,
                        "error": (packet._raw_fail_info or {}).get("errorText"),
                        "protocol": response.get("protocol"), "ip": response.get("remoteIPAddress"),
                        "worker": response.get("fromServiceWorker", False),
                        "cached": response.get("fromDiskCache", False),
                        "in_target_set": response.get("remoteIPAddress") in targets,
                        "send_gate": status_fields(body) if urlsplit(packet.url).path == "/im/message/send_rate_limit" else None})
    return {"completed": results, "inflight": pending}


def safe_failure_summary(page, page_state, network, config, word, error, last_diag=None, ws_events=None):
    body = page_state.get("notice") or ""
    terms = (
        "验证码", "验证失败", "操作频繁", "拖动", "滑块", "安全验证", "人机验证",
        "发送失败", "重新生成", "网络异常", "网络错误", "请稍后重试", "访问过于频繁",
        "请求过于频繁", "受区域限制", "当前地区暂不支持", "登录", "上限",
    )
    answers = page.eles(config["answer"], timeout=0)
    last_text = answers[-1].text if answers else ""
    parse_error = None
    if last_text:
        try:
            parse_content(last_text, word)
        except ValueError as exc:
            parse_error = str(exc)
    textareas = page.run_js("""
        return [...document.querySelectorAll('textarea')].map(e => ({
          testid: e.getAttribute('data-testid'),
          placeholder: e.getAttribute('placeholder'),
          disabled: e.disabled,
          readonly: e.readOnly,
          valueLength: (e.value || '').length,
          visible: !!e.getClientRects().length,
          focused: e === document.activeElement,
        }));
    """)
    send_probe = page.run_js("""
        const btn = document.querySelector('[data-testid="chat_input_send_button"]');
        if (!btn) return null;
        const r = btn.getBoundingClientRect();
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return {
          readyState: document.readyState,
          dialogs: document.querySelectorAll('[role="dialog"]').length,
          rect: {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)},
          hitTag: hit ? hit.tagName.toLowerCase() : null,
          hitTestid: hit ? hit.getAttribute('data-testid') : null,
          hitInsideBtn: !!(hit && (hit === btn || btn.contains(hit))),
        };
    """)
    completed = [
        {k: item[k] for k in (
            "host", "path", "network_failed", "http_status", "code", "stream_codes",
            "stream_error", "rate_limited", "error_710022004", "semantic_verification",
            "error", "in_target_set", "send_gate",
        ) if item.get(k) not in (None, False, [])}
        for item in network.get("completed", [])
        if any(token in (item.get("path") or "") for token in ("completion", "send", "verify", "captcha", "risk", "chat", "im"))
        or item.get("network_failed")
        or (item.get("http_status") or 200) >= 400
        or item.get("stream_error")
    ]
    inflight = Counter((x.get("host"), x.get("path"), x.get("completion")) for x in network.get("inflight", []))
    dns_direct, dns_tun = parse_dnsmasq_queries()
    return {
        "error_type": type(error).__name__,
        "error_msg": str(error),
        "url_path": urlsplit(page_state.get("url") or "").path,
        "authenticated": bool(page.ele(config["authenticated"], timeout=0)),
        "failed_icon": bool(config.get("failed") and page.ele(config["failed"], timeout=0)),
        "generating": bool(config.get("generating") and page.ele(config["generating"], timeout=0)),
        "answer_count": len(answers),
        "last_answer_len": len(last_text),
        "parse_error": parse_error,
        "editor_lengths": [e.get("textLength") for e in page_state.get("editors", []) if e.get("visible")],
        "textareas": textareas,
        "send_probe": send_probe,
        "last_diag": last_diag or {},
        "signals": {term: term in body for term in terms if term in body},
        "frames": [frame.get("src") for frame in page_state.get("frames", []) if frame.get("displayed")],
        "dns_direct": dns_direct,
        "dns_tun": dns_tun,
        "ws_events": (ws_events or [])[-20:],
        "network_completed": completed[-40:],
        "network_inflight": [{"host": k[0], "path": k[1], "completion": k[2], "count": v} for k, v in inflight.items()],
    }


def attach_ws_observer(page):
    events, urls = [], {}

    def on_created(**kwargs):
        url = kwargs.get("url") or ""
        parts = urlsplit(url)
        urls[kwargs.get("requestId")] = (parts.hostname, parts.path)
        events.append({"event": "created", "host": parts.hostname, "path": parts.path})

    def on_response(**kwargs):
        host, path = urls.get(kwargs.get("requestId"), (None, None))
        status = (kwargs.get("response") or {}).get("status")
        events.append({"event": "handshake", "host": host, "path": path, "status": status})

    def on_error(**kwargs):
        host, path = urls.get(kwargs.get("requestId"), (None, None))
        events.append({"event": "error", "host": host, "path": path, "error": kwargs.get("errorMessage")})

    def on_closed(**kwargs):
        host, path = urls.get(kwargs.get("requestId"), (None, None))
        events.append({"event": "closed", "host": host, "path": path})

    try:
        page._enable_domain("Network")
        page._set_callback("Network.webSocketCreated", on_created)
        page._set_callback("Network.webSocketHandshakeResponseReceived", on_response)
        page._set_callback("Network.webSocketFrameError", on_error)
        page._set_callback("Network.webSocketClosed", on_closed)
    except Exception:
        pass
    return events


def parse_dnsmasq_queries():
    log_path = Path(".session/network/dnsmasq.log")
    if not log_path.exists():
        return [], []
    try:
        result = subprocess.run(["sudo", "cat", str(log_path)], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return [], []
        content = result.stdout
    except Exception:
        return [], []
    direct, tun = set(), set()
    for line in content.splitlines():
        match = re.search(r"forwarded (\S+) to (\S+)", line)
        if not match:
            continue
        domain, upstream = match.group(1), match.group(2)
        if upstream in ("114.114.114.114", "223.5.5.5"):
            tun.add(domain)
        else:
            direct.add(domain)
    return sorted(direct), sorted(tun)


def status_fields(value):
    # Rate decisions can contain verification credentials; retain only status data.
    if isinstance(value, dict):
        return {key: status_fields(item) for key, item in value.items()}
    if isinstance(value, list):
        return [status_fields(item) for item in value[:10]]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if value in ("verify", "normal", "allow", "deny", "semantic_reasoning", "doubao_message_web"):
        return value
    return {"string_length": len(value)}


if __name__ == "__main__":
    main()
