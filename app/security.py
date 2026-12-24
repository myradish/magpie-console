"""Local authentication controls and optional OIDC authorization code flow."""

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from urllib.parse import quote_plus, urlencode
from urllib.request import ProxyHandler, Request, build_opener

import accounts
import gateway as gw
import management as m

pending = {}
mutex = threading.Lock()


def networks(name, default=""):
    try:
        raw = os.getenv(name, default).strip()
        return [ipaddress.ip_network(v.strip()) for v in raw.split(",")] if raw else []
    except ValueError:
        raise gw.Problem("IP 网络配置错误", 503) from None


def client_ip(address, headers):
    try:
        source = ipaddress.ip_address(address)
        if any(source in n for n in networks("TRUSTED_PROXIES", "127.0.0.1/32,::1/128")):
            source = ipaddress.ip_address(headers.get("X-Real-IP", address))
    except ValueError:
        raise gw.Problem("客户端 IP 无效", 403) from None
    allowed = networks("ALLOWED_NETWORKS")
    if allowed and not any(source in n for n in allowed):
        raise gw.Problem("来源 IP 未获授权", 403)
    return str(source)


def factor(uid):
    with m.db() as c:
        return c.execute("SELECT secret,last FROM factors WHERE uid=?", (uid,)).fetchone()


def code(secret, step):
    message = step.to_bytes(8, "big")
    data = hmac.digest(base64.b32decode(secret), message, "sha1")
    offset = data[-1] & 15
    value = int.from_bytes(data[offset : offset + 4], "big") & 0x7FFFFFFF
    return f"{value % 1000000:06d}"


def check(uid, otp, new=None):
    row = factor(uid)
    if not new and not row:
        return
    secret = new or row[0]
    current = int(time.time()) // 30
    if not isinstance(otp, str) or not re.fullmatch("[0-9]{6}", otp):
        raise gw.Problem("请输入六位动态口令", 401)
    for step in (current, current - 1, current + 1):
        if hmac.compare_digest(code(secret, step), otp):
            with m.db() as c:
                if new:
                    if c.execute(
                        "INSERT OR IGNORE INTO factors VALUES(?,?,?)", (uid, new, step)
                    ).rowcount:
                        return
                elif c.execute(
                    "UPDATE factors SET last=? WHERE uid=? AND secret=? AND last<?",
                    (step, uid, secret, step),
                ).rowcount:
                    return
    raise gw.Problem("动态口令无效或已使用", 401)


def reauth(person, password):
    verified = accounts.verify(person["name"], password)
    if not verified or verified["id"] != person["id"] or verified["revision"] != person["revision"]:
        raise gw.Problem("当前密码有误", 403)


def options():
    return bool(os.getenv("OIDC_ISSUER") and os.getenv("OIDC_CLIENT_ID") and os.getenv("OIDC_USERS"))


def endpoint(value):
    gw.secure_url(value)
    return value


def config():
    issuer = os.environ["OIDC_ISSUER"]
    gw.secure_url(issuer)
    client = os.environ["OIDC_CLIENT_ID"]
    redirect = gw.secure_url(os.environ["ORIGIN"]) + "/magpie-console/"
    metadata = gw.request(
        issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=6, limit=262144
    )
    if metadata.get("issuer") != issuer:
        raise gw.Problem("SSO 签发方不匹配")
    return dict(
        issuer=issuer,
        client=client,
        redirect=redirect,
        auth=endpoint(metadata["authorization_endpoint"]),
        token=endpoint(metadata["token_endpoint"]),
        keys=endpoint(metadata["jwks_uri"]),
    )


def stash(item, ttl=300):
    now = time.monotonic()
    with mutex:
        for k in [k for k, v in pending.items() if v["expires"] <= now]:
            pending.pop(k)
        if len(pending) >= 128:
            raise gw.Problem("待处理登录过多，请稍后重试", 429)
        key = secrets.token_urlsafe(32)
        pending[key] = dict(item, expires=now + ttl)
        return key


def take(key, kind, proof, *, consume=True):
    with mutex:
        item = pending.get(key)
        if (
            not item
            or item["kind"] != kind
            or item["expires"] <= time.monotonic()
            or not isinstance(proof, str)
            or not proof.isascii()
            or not hmac.compare_digest(item["proof"], proof)
        ):
            raise gw.Problem("登录确认已过期或无效", 403)
        return pending.pop(key) if consume else item


def begin():
    if not options():
        raise gw.Problem("未启用单点登录", 403)
    try:
        import jwt

        if not jwt.algorithms.has_crypto:
            raise ImportError
    except ImportError:
        raise gw.Problem("节点未安装单点登录组件", 503) from None
    cfg = config()
    proof, nonce, verifier = (secrets.token_urlsafe(36) for _ in range(3))
    state = stash(dict(kind="oidc", proof=proof, cfg=cfg, nonce=nonce, verifier=verifier))
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    query = urlencode(
        dict(
            response_type="code",
            client_id=cfg["client"],
            scope="openid",
            state=state,
            redirect_uri=cfg["redirect"],
            nonce=nonce,
            code_challenge=challenge,
            code_challenge_method="S256",
        )
    )
    return dict(url=cfg["auth"] + "?" + query, proof=proof)


def exchange(item, auth_code):
    import jwt

    cfg = item["cfg"]
    body = dict(
        code=auth_code,
        code_verifier=item["verifier"],
        redirect_uri=cfg["redirect"],
        grant_type="authorization_code",
    )
    secret = os.getenv("OIDC_CLIENT_SECRET")
    headers = {"Accept": "application/json"}
    if secret:
        basic = quote_plus(cfg["client"]) + ":" + quote_plus(secret)
        headers["Authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    else:
        body["client_id"] = cfg["client"]
    req = Request(cfg["token"], data=urlencode(body).encode(), headers=headers)
    with build_opener(ProxyHandler({}), gw.Direct()).open(req, timeout=8) as r:
        token = json.loads(r.read(262144))["id_token"]
    header = jwt.get_unverified_header(token)
    keys = gw.request(cfg["keys"], limit=524288, timeout=6)["keys"]
    choices = [
        k
        for k in keys
        if k.get("kid") == header["kid"]
        and k.get("kty") == "RSA"
        and k.get("use", "sig") == "sig"
        and k.get("alg", "RS256") == "RS256"
    ]
    if len(choices) != 1 or header.get("alg") != "RS256":
        raise ValueError
    claims = jwt.decode(
        token,
        jwt.PyJWK.from_dict(choices[0], algorithm="RS256").key,
        algorithms=["RS256"],
        issuer=cfg["issuer"],
        audience=cfg["client"],
        options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
    )
    if (
        not isinstance(claims["sub"], str)
        or not claims["sub"]
        or claims["iss"] != cfg["issuer"]
        or claims["nonce"] != item["nonce"]
        or claims.get("azp", cfg["client"]) != cfg["client"]
        or isinstance(claims["aud"], list)
        and len(claims["aud"]) > 1
        and "azp" not in claims
    ):
        raise ValueError
    return claims["sub"]


def finish(args):
    if not options():
        raise gw.Problem("未启用单点登录", 403)
    item = take(args["state"], "oidc", args["proof"])
    try:
        sub = exchange(item, args["code"])
        uid = json.loads(os.environ["OIDC_USERS"])[sub]
        with m.db() as c:
            row = c.execute(
                """SELECT u.id,u.name,l.revision,l.role FROM users u JOIN logins l
                               ON u.id=l.uid WHERE u.enabled=1 AND u.id=?""",
                (uid,),
            ).fetchone()
        if row and uid:
            return dict(row)
    except Exception:
        # Provider exceptions can contain codes or token responses. Do not log these.
        pass
    raise gw.Problem("单点登录失败，请核对身份映射和账号状态", 403)
