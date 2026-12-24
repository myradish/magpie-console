"""Interactive setup for Docker or a standalone systemd service."""

import getpass
import hashlib
import os
import re
import secrets
from pathlib import Path
from urllib.parse import urlsplit


def prompt(label, pattern, private=False):
    value = (getpass.getpass if private else input)(label).strip()
    if not re.fullmatch(pattern, value):
        raise SystemExit("输入格式不正确，未写入配置")
    return value


def main():
    path = Path("console.env")
    if path.exists():
        raise SystemExit("console.env 已存在，保留原配置")
    domain = prompt("控制台 HTTPS 源（不含路径）: ", r"https://[A-Za-z0-9.-]+(:[0-9]+)?")
    gateway = prompt("Magpie 地址（例 http://127.0.0.1:3425）: ", r"https?://[A-Za-z0-9.-]+(:[0-9]+)?")
    if not urlsplit(gateway).hostname:
        raise SystemExit("无效地址")
    name = prompt("本节点名称: ", r"[\w.-]{1,64}")
    kid = prompt("网关管理 Key ID: ", r"[a-zA-Z0-9_.-]{1,128}")
    key = prompt("网关管理 Key: ", r"[a-zA-Z0-9_.=-]{12,512}", True)
    password = prompt("设置 madmin 密码（至少 16 位）: ", r".{16,256}", True)
    if password != getpass.getpass("确认密码: "):
        raise SystemExit("两次密码不同")
    os.umask(0o077)
    values = dict(
        ORIGIN=domain,
        GATEWAY=gateway,
        NODE_NAME=name,
        CONTROL_ID=kid,
        GATEWAY_KEY=key,
        PASSWORD_HASH=hashlib.sha256(password.encode()).hexdigest(),
        PEER_TOKEN=secrets.token_urlsafe(36),
    )
    with path.open("x") as f:
        for k, v in values.items():
            print(k + "=" + v, file=f)
    print("已生成 console.env，请保护配置文件及备份。")


if __name__ == "__main__":
    main()
