"""Privileged one-shot worker. Install root-owned, separately from the web process."""
import base64
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path("/opt/magpie-console")
STATE = Path("/var/lib/magpie-console")
COMPOSE = Path("/opt/magpie/compose.yaml")
IMAGE = "ghcr.io/yetone/magpie"
APP = ROOT / "console.pyz"
OLD = ROOT / "previous.pyz"
PREVIOUS = ROOT / "previous.yaml"
PUBLIC = "/etc/magpie-console/release.pem"
VERSION = r"[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,8}"


def run(*args, timeout=30):
    return subprocess.run(args, check=True, timeout=timeout, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True).stdout.strip()


def atomic(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        os.fchmod(f.fileno(), mode)
    os.replace(f.name, path)


def installed():
    return run("docker", "exec", "magpie", "magpie", "version").split()[-1].lstrip("v")


def status(message):
    try:
        current = installed()
    except Exception:
        current = "未知"
    data = dict(magpie=current, message=message, updated=int(time.time()),
                previousConsole=OLD.exists(), previousMagpie=PREVIOUS.exists())
    atomic(STATE / "status.json", json.dumps(data).encode(), 0o644)


def validate(bundle):
    raw = base64.b64decode(bundle["payload"], validate=True)
    signature = base64.b64decode(bundle["signature"], validate=True)
    with tempfile.TemporaryDirectory() as tmp:
        sig, pkg = Path(tmp) / "sig", Path(tmp) / "pkg"
        sig.write_bytes(signature)
        pkg.write_bytes(raw)
        run("openssl", "dgst", "-sha256", "-verify", PUBLIC, "-signature", sig, pkg)
    return raw


def version(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        value = z.read("VERSION").decode().strip()
    if not re.fullmatch(VERSION, value):
        raise ValueError
    return tuple(map(int, value.split(".")))


def restart_console(raw):
    atomic(APP, raw, 0o644)
    run("systemctl", "restart", "magpie-console.service")
    for _ in range(20):
        try:
            with urllib.request.urlopen("http://127.0.0.1:18425/magpie-console/health", timeout=2) as f:
                if json.load(f)["version"] == ".".join(map(str, version(raw))):
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError


def update_console(job):
    before = APP.read_bytes()
    if job["action"] == "rollback":
        after = OLD.read_bytes()
    else:
        after = validate(job)
        if version(after) <= version(before):
            raise ValueError
    atomic(OLD, before)
    try:
        restart_console(after)
    except Exception:
        restart_console(before)
        raise


def activate(config, target):
    atomic(COMPOSE, config, stat.S_IMODE(COMPOSE.stat().st_mode))
    run("docker", "compose", "-f", COMPOSE, "up", "-d", "--no-deps", "magpie", timeout=120)
    for _ in range(30):
        try:
            run("docker", "exec", "magpie", "magpie", "healthcheck", timeout=5)
            if not target or installed() == target:
                return
        except subprocess.SubprocessError:
            pass
        time.sleep(1)
    raise RuntimeError


def update_magpie(job):
    before = COMPOSE.read_bytes()
    target = None
    if job["action"] == "rollback":
        after = PREVIOUS.read_bytes()
    else:
        target = job["version"]
        if not re.fullmatch(VERSION, target) or target == installed():
            raise ValueError
        tag = IMAGE + ":" + target
        run("docker", "pull", tag, timeout=300)
        digests = json.loads(run("docker", "image", "inspect", "-f", "{{json .RepoDigests}}", tag))
        ref = next(d for d in digests if re.fullmatch(re.escape(IMAGE) + "@sha256:[a-f0-9]{64}", d))
        pattern = r"(?m)^( +image: +)" + re.escape(IMAGE) + r"(?:@sha256:[a-f0-9]{64}|:[\w.-]+) *$"
        text, count = re.subn(pattern, lambda m: m[1] + ref, before.decode())
        after = text.encode()
        if count != 1 or after == before:
            raise ValueError
    backup = ROOT / ("backup-" + str(time.time_ns()))
    backup.mkdir(mode=0o700)
    (backup / "compose.yaml").write_bytes(before)
    run("tar", "-C", "/var/lib/docker/volumes/magpie_config/_data", "-czf",
        backup / "config.tar.gz", ".", timeout=180)
    if COMPOSE.read_bytes() != before:
        raise RuntimeError
    atomic(PREVIOUS, before)
    try:
        activate(after, target)
    except Exception:
        activate(before, None)
        raise


def execute():
    path = STATE / "job"
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise ValueError
            job = json.loads(f.read((2 << 20) + 1))
        action = job["action"]
        status("正在校验升级任务")
        if action == "install" or (action == "rollback" and job["target"] == "console"):
            update_console(job)
        elif action == "upgrade" or (action == "rollback" and job["target"] == "magpie"):
            update_magpie(job)
        else:
            raise ValueError
        status("回退完成" if action == "rollback" else "升级完成")
    except Exception as exc:
        status("操作失败，请核对版本、签名与服务状态 · " + type(exc).__name__)
        raise
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["init"]:
        status("已连接")
    else:
        execute()
