"""Launch the prebuilt Linux browser in Docker, then archive only after the container stops.

参考 C0verSnow/TGMusic (https://github.com/C0verSnow/TGMusic/blob/main/scripts/docker_login.py)
实现本机 Docker 扫码登录豆包、正常停容器落盘并加密上传私有 Supabase 的流程。
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = ("BROWSER_PROFILE_KEY", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")
OPTIONAL = ("SUPABASE_SESSION_BUCKET", "SUPABASE_PROFILE_OBJECT")


def main():
    parser = argparse.ArgumentParser(description="在 Docker 的 Linux Chromium 扫码登录豆包，自动加密归档并上传 Supabase。")
    parser.add_argument("--ini", default=str(ROOT / "configs/dp.ini"))
    parser.add_argument("--state-dir", default=str(ROOT / ".session/docker-login"))
    parser.add_argument("--env-file", default=str(ROOT / ".env"))
    parser.add_argument("--port", type=int, default=3000)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--upload-only", action="store_true", help="重试上传上次已关闭浏览器的档案")
    args = parser.parse_args()
    env = load_environment(Path(args.env_file))
    check_dependencies()
    secrets = load_secrets(env)
    state = Path(args.state_dir).expanduser().resolve()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    state.chmod(0o700)
    ini = Path(args.ini).expanduser().resolve()
    if not ini.is_file() or not 1 <= args.port <= 65535 or args.timeout <= 0:
        raise RuntimeError("请提供存在的 ini 文件、有效端口和正数超时秒数。")
    env.update(secrets)
    env.update(
        LEARNWORDS_STATE_DIR=str(state),
        LEARNWORDS_INI_PATH=str(ini),
        LEARNWORDS_UID=str(os.getuid()),
        LEARNWORDS_GID=str(os.getgid()),
        LEARNWORDS_LOGIN_PORT=str(args.port),
        LEARNWORDS_LOGIN_TIMEOUT=str(args.timeout),
    )
    compose = ["docker", "compose", "--project-name", "learnwords-login", "--file", str(ROOT / "docker-compose.login.yml")]
    try:
        if not args.upload_only:
            run(compose + ["run", "--rm", "--no-deps", "uploader", "prepare"], env)
            run(compose + ["up", "--detach", "browser"], env)
            wait_for_gui(args.port)
            print(f"请打开 http://127.0.0.1:{args.port} ，直接用豆包/飞书 App 扫码登录豆包。", flush=True)
            print("登录有效后会自动关闭浏览器容器、打包 chrome.ini 与完整用户目录，再加密上传 Supabase。", flush=True)
            run(compose + ["run", "--rm", "--no-deps", "observer", "observe"], env)
        stop_browser(compose, env)
        run(compose + ["run", "--rm", "--no-deps", "uploader", "upload"], env)
        result = json.loads((state / "upload-result.json").read_text(encoding="utf-8"))
        print("上传成功：" + result["object"] + f"（共 {result['files']} 个文件）", flush=True)
        print("chrome.ini 与完整浏览器用户目录已一起加密归档；未上传明文。", flush=True)
        shutil.rmtree(state / "browser-config", ignore_errors=True)
        print("本次明文浏览器目录已清理；加密副本保存在 " + str(state / "doubao-profile.latest.enc"), flush=True)
    finally:
        subprocess.run(compose + ["down", "--remove-orphans"], env=env, cwd=ROOT, check=False)


def load_environment(env_file=None):
    env = os.environ.copy()
    path = Path(env_file).expanduser() if env_file is not None else ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env.setdefault(key.strip(), value.strip().strip("\"'"))
    return env


def check_dependencies():
    for executable in ("docker", "infisical"):
        if not shutil.which(executable):
            raise RuntimeError("请先安装并登录 " + executable + "。")
    result = subprocess.run(["docker", "info"], capture_output=True, timeout=20)
    if result.returncode:
        raise RuntimeError("Docker 没有启动，请先打开 OrbStack 或 Docker Desktop。")


def load_secrets(env):
    if all(env.get(key) for key in REQUIRED):
        return {key: env.get(key, "") for key in (*REQUIRED, *OPTIONAL) if env.get(key)}
    client_id, client_secret = env.get("INFISICAL_CLIENT_ID"), env.get("INFISICAL_CLIENT_SECRET")
    if bool(client_id) != bool(client_secret):
        raise RuntimeError("Infisical Client ID 和 Secret 需要同时填写，或使用现有的 CLI 登录。")
    domain = env.get("INFISICAL_API_URL") or env.get("INFISICAL_URL") or "https://app.infisical.com"
    if client_id:
        env["INFISICAL_UNIVERSAL_AUTH_CLIENT_ID"] = client_id
        env["INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET"] = client_secret
        result = subprocess.run(
            ["infisical", "login", "--method=universal-auth", "--silent", "--plain", "--domain=" + domain],
            env=env, capture_output=True, text=True, timeout=40,
        )
        if result.returncode or not result.stdout.strip():
            raise RuntimeError("Infisical 认证失败，尚未启动浏览器。")
        env["INFISICAL_TOKEN"] = result.stdout.strip()
    project = env.get("INFISICAL_PROJECT_ID")
    if not project:
        raise RuntimeError("请在仓库 .env 填写 INFISICAL_PROJECT_ID。")
    command = [
        "infisical", "secrets-manager", "secrets", "get", "--output=json", "--silent", "--expand=false",
        "--include-imports=false", "--domain=" + domain,
        "--projectId=" + project,
        "--env=" + env.get("INFISICAL_ENVIRONMENT", "dev"),
        "--path=" + env.get("INFISICAL_SECRET_PATH", "/learnwords/github-actions"),
    ]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=40)
    if result.returncode:
        raise RuntimeError("无法读取 Infisical 配置，请先核对 .env 或运行 infisical login。")
    rows = json.loads(result.stdout) or []
    values = {row["secretKey"]: row["secretValue"] for row in rows}
    merged = {key: env.get(key) or values.get(key, "") for key in (*REQUIRED, *OPTIONAL)}
    missing = [key for key in REQUIRED if not merged[key]]
    if missing:
        raise RuntimeError("Infisical 尚缺配置：" + ", ".join(missing) + "。尚未启动浏览器。")
    return {key: value for key, value in merged.items() if value}


def wait_for_gui(port, timeout=60):
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/"
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError(f"Docker 浏览器界面 {url} 未在 {timeout} 秒内就绪。")


def run(command, env):
    subprocess.run(command, env=env, cwd=ROOT, check=True)


def stop_browser(compose, env):
    run(compose + ["stop", "browser"], env)
    result = subprocess.run(
        compose + ["ps", "--all", "--quiet", "browser"],
        env=env, cwd=ROOT, capture_output=True, text=True, check=True,
    )
    for container in result.stdout.splitlines():
        status = subprocess.run(
            ["docker", "inspect", "--format", "{{json .State}}", container],
            env=env, capture_output=True, text=True, check=True,
        )
        data = json.loads(status.stdout)
        if data["Running"] or data["ExitCode"] == 137:
            raise RuntimeError("浏览器未正常关闭，停止归档；保留原有 Supabase 备份。")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except KeyboardInterrupt:
        print("已取消；未覆盖 Supabase 备份。", file=sys.stderr)
        sys.exit(130)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print("操作未完成：" + type(error).__name__ + "。敏感详情已隐藏；可修复后用 --upload-only 重试。", file=sys.stderr)
        sys.exit(1)
