"""Interactive first install. Never source an environment file as shell code."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import warnings
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import admin_password

CONFIG = Path("console.env")
OVERRIDE = Path("compose.override.yaml")
LOCAL = "http://localhost:18425"
LOOPBACK = "http://127.0.0.1:3425"
NETWORK = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
FIELDS = {
    "NODE_NAME": r"[\w.-]{1,64}",
    "CONTROL_ID": r"[a-zA-Z0-9_.-]{1,128}",
    "GATEWAY_KEY": r"[a-zA-Z0-9_.=-]{12,512}",
    "PASSWORD_HASH": admin_password.FORMAT,
    "PEER_TOKEN": r"[A-Za-z0-9_-]{32,128}",
}
zh = False


def msg(en, cn):
    return cn if zh else en


def stop(en, cn):
    raise SystemExit(msg(en, cn))


def ask(en, cn, default="", private=False, valid=bool):
    label = msg(en, cn) + (f" [{default}]" if default else "") + ": "
    while True:
        value = (getpass.getpass if private else input)(label)
        value = value if private else value.strip()
        value = value or default
        if valid(value):
            return value
        print(msg("Invalid value. Try again.", "输入无效，请重试。"))


def valid_url(value, origin=False):
    if origin and value == LOCAL:
        return True
    if not re.fullmatch(r"https?://[a-zA-Z0-9.-]+(?::[1-9][0-9]{0,4})?", value):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    if origin and (parsed.scheme != "https" or port == 443 or value != value.lower()):
        return False
    return all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
               for label in parsed.hostname.split("."))


def write_new(path, text):
    # Exclusive creation also rejects dangling symlinks.
    with open(path, "x", encoding="utf-8", opener=lambda file, flags: os.open(file, flags, 0o600)) as out:
        out.write(text)


def read_safe(path):
    st = path.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
            or st.st_mode & 0o077 or st.st_nlink != 1 or st.st_size > 8192):
        stop("Unsafe configuration. Check owner and mode 600.", "配置不安全，请检查属主和 600 权限。")
    return path.read_text(encoding="utf-8")


def read_config():
    values = {}
    for line in read_safe(CONFIG).splitlines():
        name, sep, value = line.partition("=")
        if not sep or name in values:
            raise ValueError
        values[name] = value
    if (values.keys() != set(FIELDS) | {"ORIGIN", "GATEWAY"}
            or not valid_url(values["ORIGIN"], True) or not valid_url(values["GATEWAY"])
            or not all(re.fullmatch(pattern, values[k]) for k, pattern in FIELDS.items())):
        stop("Custom console.env found. Use the manual procedure.", "检测到自定义配置，请按手动部署文档操作。")
    return values


def new_admin_hash():
    while True:
        password = ask("New madmin password (16–256 characters)", "设置 madmin 密码（16 至 256 位）",
                       private=True, valid=lambda s: 16 <= len(s) <= 256 and s.strip() == s and s.isprintable())
        if password == getpass.getpass(msg("Confirm password: ", "确认密码: ")):
            return admin_password.encode(password)
        print(msg("Passwords differ. Try again.", "两次密码不同，请重试。"))


def reset_admin(path):
    """Replace only the admin record in a private, operator-owned file."""
    original = read_safe(path)
    lines = original.splitlines(keepends=True)
    indexes = [i for i, line in enumerate(lines)
               if re.match(r"^\s*(?:export\s+)?PASSWORD_HASH\s*=", line)]
    if len(indexes) != 1:
        stop("Expected one PASSWORD_HASH entry.", "需要唯一的 PASSWORD_HASH 配置。")
    i = indexes[0]
    key, _, value = lines[i].rstrip("\n").partition("=")
    if key != "PASSWORD_HASH" or (value and not re.fullmatch(admin_password.FORMAT, value)):
        stop("Unsupported PASSWORD_HASH entry.", "无法识别 PASSWORD_HASH 配置。")
    lines[i] = "PASSWORD_HASH=" + new_admin_hash() + "\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".admin-", mode="w",
                                     encoding="utf-8", delete=False) as output:
        temp = Path(output.name)
        try:
            output.writelines(lines)
            output.flush()
            os.fsync(output.fileno())
            output.close()
            if read_safe(path) != original:
                stop("Configuration changed. Retry.", "配置已变化，请重试。")
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def configure(default_gateway="", quick=False):
    origin = ask("Console origin (lowercase HTTPS, no path, omit :443)", "控制台地址（小写 HTTPS，不含路径和 :443）",
                 LOCAL if quick else "", valid=lambda s: valid_url(s, True))
    gateway = ask("Trusted Magpie URL, without /v1", "可信 Magpie 根地址，不含 /v1",
                  default_gateway, valid=valid_url)
    name = ask("Node name", "节点名称", "local", valid=lambda s: re.fullmatch(FIELDS["NODE_NAME"], s))
    kid = ask("Management key ID", "管理密钥 ID", valid=lambda s: re.fullmatch(FIELDS["CONTROL_ID"], s))
    key = ask("Management key (hidden)", "网关管理密钥（隐藏）", private=True,
              valid=lambda s: re.fullmatch(FIELDS["GATEWAY_KEY"], s))
    return dict(ORIGIN=origin, GATEWAY=gateway, NODE_NAME=name, CONTROL_ID=kid, GATEWAY_KEY=key,
                PASSWORD_HASH=new_admin_hash(), PEER_TOKEN=secrets.token_urlsafe(36))


def override(network):
    return ('services:\n  console:\n    networks: [default, gateway]\n'
            'networks:\n  gateway:\n    external: true\n    name: "' + network + '"\n')


def select_network():
    if os.path.lexists(OVERRIDE):
        raw = read_safe(OVERRIDE)
        match = re.search('name: "(' + NETWORK + ')"', raw)
        if not match or raw != override(match[1]):
            stop("Existing Compose override. Use manual setup.", "检测到自定义 Compose 配置，请手动部署。")
        return match[1]
    return ask("Trusted Magpie Docker network (- for an external HTTPS gateway)",
               "Magpie 所在的可信 Docker 网络（外部 HTTPS 网关填 -）",
               "magpie_default", valid=lambda s: s == "-" or re.fullmatch(NETWORK, s))


def check_gateway(url, docker, network):
    host = urlsplit(url).hostname
    if docker and host in ("localhost", "127.0.0.1", "0.0.0.0"):
        stop("Use a gateway service name inside Docker.", "容器内请使用网关服务名。")
    if url.startswith("http://") and not (
        (not docker and host in ("127.0.0.1", "localhost"))
        or (docker and network != "-" and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]*", host))
    ):
        stop("Use HTTPS for remote gateways.", "远程网关请使用 HTTPS。")


# Reuse the shipped gateway client, including its redirect and proxy protections.
# No key, URL, or response is passed as an argument or written to the terminal.
PROBE = """
import os, sys
sys.path.insert(0, sys.argv[1])
import gateway
keys = gateway.keys()
raise SystemExit(0 if any(k.get('id') == os.environ['CONTROL_ID'] and k.get('admin')
                          for k in keys) else 1)
"""


def verify_management(cmd, values):
    if cmd:
        probe = cmd + ["exec", "-T", "console", "python", "-I", "-c", PROBE, "/opt/console.pyz"]
        env = None
    else:
        probe = ["/usr/bin/python3", "-I", "-c", PROBE, "/opt/magpie-console/console.pyz"]
        env = {**os.environ, **values}
    return subprocess.run(probe, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def compose(network):
    cmd = ["docker", "compose", "--env-file", os.devnull, "-f", "compose.yaml"]
    if network != "-":
        cmd.extend(["-f", str(OVERRIDE)])
    return cmd


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def health():
    direct = build_opener(ProxyHandler({}), NoRedirect())
    version = (ROOT / "app/VERSION").read_text().strip()
    for _ in range(30):
        try:
            with direct.open("http://127.0.0.1:18425/magpie-console/health", timeout=2) as response:
                if json.loads(response.read(1024)) == {"version": version}:
                    return
        except (ValueError, OSError):
            pass
        time.sleep(1)
    stop("Health check failed. See the installation guide.", "健康检查失败，请查看安装指南。")


def main():
    global zh
    parser = argparse.ArgumentParser(description="Magpie Console · Docker Compose / systemd")
    parser.add_argument("--lang", choices=("en", "zh"), default="en")
    parser.add_argument("--install", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--systemd", action="store_true", help="Linux systemd instead of Docker Compose")
    parser.add_argument("--reset-admin", type=Path, metavar="FILE", help="Reset madmin in a private env file")
    args = parser.parse_args()
    zh = args.lang == "zh"
    if sys.version_info < (3, 10):
        stop("Python 3.10+ required.", "需要 Python 3.10+。")
    warnings.simplefilter("error", getpass.GetPassWarning)
    os.umask(0o077)
    if args.reset_admin:
        if args.install or args.systemd:
            parser.error("--reset-admin requires a separate invocation of deploy/configure.py")
        reset_admin(args.reset_admin)
        print(msg("Updated madmin. Recreate the container or restart the service.",
                  "madmin 密码已更新。请重建容器或重启服务。"))
        return
    docker = args.install and not args.systemd
    network = "-"
    if args.install:
        os.chdir(ROOT)
        if docker and any(os.path.lexists(p) for p in (".env", "compose.override.yml", "compose.yml", "docker-compose.override.yml")):
            stop("Custom Compose files detected. Use manual setup.", "检测到自定义 Compose 文件，请按手动部署文档操作。")
        if docker:
            if not shutil.which("docker"):
                stop("Install Docker Compose or use --systemd.", "请先安装 Docker Compose 或选择 --systemd。")
            subprocess.run(["docker", "compose", "version"], check=True)
            subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, check=True)
            network = select_network()
            if network != "-":
                subprocess.run(["docker", "network", "inspect", network], check=True, stdout=subprocess.DEVNULL)
        else:
            if not sys.platform.startswith("linux") or os.geteuid() != 0 or not Path("/run/systemd/system").is_dir():
                stop("Use sudo bash install.sh --systemd on a Linux systemd host.", "请在 Linux systemd 主机上用 sudo 运行。")
            if os.path.lexists("/etc/magpie-console/console.env"):
                stop("Already installed. Existing service preserved.", "已有安装，保留现有服务。")
            subprocess.run(["bash", "deploy/standalone.sh", "--check"], check=True)
            subprocess.run(["/usr/bin/python3", "-I", "-c", "import sys; sys.exit(sys.version_info < (3,10))"], check=True)
            if not shutil.which("curl"):
                stop("Install curl first.", "请先安装 curl。")
    existing = os.path.lexists(CONFIG)
    if existing:
        if not args.install:
            stop("console.env already exists.", "console.env 已存在。")
        values = read_config()
        print(msg("Reusing console.env without changing it.", "复用已有 console.env，保留原配置。"))
    else:
        if args.install:
            import socket
            with socket.socket() as port:
                try:
                    port.bind(("127.0.0.1", 18425))
                except OSError:
                    stop("Port 18425 unavailable. Check for an existing service.", "18425 端口不可用，请检查已有服务。")
        if not sys.stdin.isatty():
            stop("Use an interactive terminal to enter credentials.", "请在交互式终端输入凭据。")
        if docker:
            default = "http://magpie:3425" if network != "-" else ""
        else:
            default = LOOPBACK
        values = configure(default, args.install)
    if args.install:
        check_gateway(values["GATEWAY"], docker, network)
        if docker and not existing and os.path.lexists(OVERRIDE):
            stop("Existing override without console.env. Use manual setup.", "已有网络覆盖配置但缺少 console.env，请手动部署。")
    if not existing:
        write_new(CONFIG, "".join(k + "=" + v + "\n" for k, v in values.items()))
        print(msg("Keep console.env private.", "请妥善保管 console.env。"))
    if not args.install:
        return
    cmd = None
    if docker:
        if network != "-" and not os.path.lexists(OVERRIDE):
            write_new(OVERRIDE, override(network))
        cmd = compose(network)
        subprocess.run(cmd + ["config", "--quiet"], check=True)
        subprocess.run(cmd + ["up", "-d", "--build", "--no-recreate", "console"], check=True)
    else:
        subprocess.run(["bash", "deploy/standalone.sh"], check=True)
    health()
    print(msg("Console healthy. Sign in as madmin at ", "控制台健康。用 madmin 登录 ") +
          values["ORIGIN"] + "/magpie-console/")
    if values["ORIGIN"] == LOCAL:
        print(msg("Remote host? Run on your computer:", "远程服务器请在电脑上运行："),
              "ssh -N -L 127.0.0.1:18425:127.0.0.1:18425 user@server")
    else:
        print(msg("Check your HTTPS proxy. See deploy/console.inc.", "请检查 HTTPS 代理，参见 deploy/console.inc。"))
    if not verify_management(cmd, values):
        stop("Console is running. Gateway check failed. Verify network, URL, management key and ID. See docs/deployment.md.",
             "控制台已运行，但网关检查失败。请检查网络、地址、管理密钥及 ID。详见 docs/deployment.zh-CN.md。")
    print(msg("Gateway management access verified. Open Subscriptions.", "网关管理接口检查通过，请打开「订阅账号」。"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError, EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        stop("Setup stopped. Check prerequisites and configuration. See docs/deployment.md.",
             "安装已停止，请核对依赖和配置，参见 docs/deployment.zh-CN.md。")
