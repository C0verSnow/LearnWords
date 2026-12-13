import argparse
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import time
from urllib.parse import urlsplit
from pathlib import Path

import requests

from scripts.tailscale_split import target_addresses
from src.config import load_config, required_env
from src.content import parse_content
from src.doubao import Doubao
from src.session import restore_profile, save_profile


def main():
    config = load_config()
    parser = argparse.ArgumentParser(description="人工登录与会话恢复实验，不输出凭据")
    parser.add_argument("action", choices=("capture", "probe", "migrate", "domains", "diagnostic"))
    parser.add_argument("--profile", help="包含 ini 和完整用户目录的独立实验目录")
    args = parser.parse_args()
    if args.action == "migrate":
        migrate_legacy_profile()
        return
    if args.action == "domains":
        inspect_page_domains(config["doubao"])
        return
    if args.action == "diagnostic":
        inspect_saved_diagnostic()
        return
    directory = Path(args.profile or ".session/doubao-browser")
    browser = Doubao(config["doubao"],
                     profile=directory / "profile" if args.action == "capture" else None,
                     ini_path=directory / "chrome.ini" if args.action == "capture" else None)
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
            browser.page.listen.start(True)
            browser.restore()
            print("Doubao login restore confirmed.", flush=True)
            browser.generate("approach")
            print(f"登录恢复及完整内容查询通过，用时 {time.monotonic() - started:.1f} 秒。")
    except (TimeoutError, RuntimeError) as error:
        from scripts.remote_login import snapshot, storage

        browser.persist = False
        page_state = snapshot(browser.page)
        network = request_status(browser.page)
        print("Probe failure summary: " + json.dumps(
            safe_failure_summary(browser.page, page_state, network, config["doubao"], "approach", error, browser.last_diag),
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


def inspect_saved_diagnostic():
    from collections import Counter
    from scripts.remote_login import storage

    data = storage("GET", "probe/doubao-diagnostic.json")
    if not data:
        print("No saved probe/doubao-diagnostic.json found.", flush=True)
        return
    controls = [
        {k: c.get(k) for k in ("tag", "testid", "role", "checked", "class")}
        for c in data.get("controls", [])
        if any(token in (c.get("testid") or "") + " " + (c.get("class") or "")
               for token in ("chat", "input", "send", "login", "avatar", "fail", "stop", "message", "verify", "captcha", "modal"))
    ]
    fields = [
        {k: f.get(k) for k in ("type", "placeholder", "class", "value_length")}
        for f in data.get("fields", [])
    ]
    network = data.get("network") or {}
    inflight = Counter((x.get("host"), x.get("path"), x.get("completion")) for x in network.get("inflight", []))
    out = {
        "mode": data.get("mode"),
        "url": data.get("url"),
        "signals": data.get("signals"),
        "frames": data.get("frames"),
        "editors": data.get("editors"),
        "fields": fields,
        "controls": controls[:60],
        "network_completed_count": len(network.get("completed", [])),
        "network_completed": network.get("completed", [])[:80],
        "network_inflight_summary": [{"host": k[0], "path": k[1], "completion": k[2], "count": v} for k, v in inflight.items()],
    }
    print("SAVED_DIAGNOSTIC " + json.dumps(out, ensure_ascii=False), flush=True)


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
    for packet in page.listen.steps(count=5000, timeout=1):
        response = packet._raw_response or {}
        method = (packet._raw_request or {}).get("method")
        body = None if packet.is_failed else (packet.response.body if method == "POST" else None)
        code = next((body[key] for key in ("code", "status_code", "statusCode", "error_code")
                     if isinstance(body.get(key), int)), None) if isinstance(body, dict) else None
        stream = str(body) if "completion" in urlsplit(packet.url).path else ""
        stream_codes = sorted({int(match) for match in re.findall(r'"(?:error_code|status_code|code)"\s*:\s*(\d+)', stream)})
        results.append({"host": urlsplit(packet.url).hostname, "path": urlsplit(packet.url).path,
                        "method": method,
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


def safe_failure_summary(page, page_state, network, config, word, error, last_diag=None):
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
    completed = [
        {k: item[k] for k in (
            "host", "path", "method", "network_failed", "http_status", "code", "stream_codes",
            "stream_error", "rate_limited", "error_710022004", "semantic_verification",
            "error", "in_target_set", "send_gate",
        ) if item.get(k) not in (None, False, [])}
        for item in network.get("completed", [])
        if any(token in (item.get("path") or "") for token in ("completion", "send", "verify", "captcha", "risk", "chat", "im", "ws", "frontier", "uplink"))
        or item.get("network_failed")
        or (item.get("http_status") or 200) >= 400
        or item.get("stream_error")
        or (item.get("host") and item.get("in_target_set") is False and not item.get("cached"))
    ]
    hosts = {}
    for item in network.get("completed", []):
        host = item.get("host")
        if not host:
            continue
        status = item.get("error") if item.get("network_failed") else f"{item.get('http_status')}:in_set={item.get('in_target_set')}"
        hosts.setdefault(host, set()).add(status)
    from collections import Counter
    inflight = Counter((x.get("host"), x.get("path"), x.get("completion")) for x in network.get("inflight", []))
    dns_direct, dns_tun = parse_dnsmasq_queries()
    try:
        targets_info = [
            {"type": t.get("type"), "url": (t.get("url") or "").split("?")[0]}
            for t in (page.run_cdp("Target.getTargets").get("targetInfos") or [])
        ]
    except Exception:
        targets_info = []
    return {
        "error_type": type(error).__name__,
        "error_msg": str(error),
        "url_path": urlsplit(page_state.get("url") or "").path,
        "authenticated": bool(page.ele(config["authenticated"], timeout=0)),
        "failed_icon": bool(config.get("failed") and page.ele(config["failed"], timeout=0)),
        "generating": bool(config.get("generating") and page.ele(config["generating"], timeout=0)),
        "answer_count": len(answers),
        "last_answer_len": len(last_text),
        "last_answer_is_prompt": last_text.startswith("请为英语单词 "),
        "last_answer_has_json_brace": "{" in last_text and "}" in last_text,
        "parse_error": parse_error,
        "editor_lengths": [e.get("textLength") for e in page_state.get("editors", []) if e.get("visible")],
        "textareas": textareas,
        "last_diag": last_diag or {},
        "signals": {term: term in body for term in terms if term in body},
        "frames": [frame.get("src") for frame in page_state.get("frames", []) if frame.get("displayed")],
        "cdp_targets": targets_info,
        "dns_direct": dns_direct,
        "dns_tun": dns_tun,
        "hosts": {h: sorted(s) for h, s in sorted(hosts.items())},
        "network_completed": completed[-60:],
        "network_inflight": [{"host": k[0], "path": k[1], "completion": k[2], "count": v} for k, v in inflight.items()],
    }


def parse_dnsmasq_queries():
    log_path = Path(".session/network/dnsmasq.log")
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
