"""Node-local OpenID Connect settings, discovery and identity policy."""

from http.client import HTTPSConnection
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import stat
import time
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler

import gateway as gw
import management as m

STALE = "OIDC 设置或绑定已变化，请刷新后重试"
COMPONENTS = "请在节点安装 requirements-sso.txt 并重启控制台"
KEY_ERROR = "节点无法读取 OIDC 密钥，请恢复密钥文件或重新填写"
DISCOVERY = "/.well-known/openid-configuration"
DEFAULTS = dict(enabled=False, label="", issuer="", client="", scopes="openid email",
                matchEmail=False, createUser=False, domains="", orgClaim="org_id", organizations="")


def dependencies():
    try:
        import jwt
        from cryptography.fernet import Fernet
        version = tuple(map(int, jwt.__version__.split(".")))
        if version[0] == 2 and version >= (2, 10, 1) and jwt.algorithms.has_crypto:
            return Fernet
    except (AttributeError, ValueError, ImportError, OSError):
        pass
    raise gw.Problem(COMPONENTS, 503)


def cipher(create=False):
    factory = dependencies()
    path = m.DB.parent / "oidc.key"
    try:
        if create:
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as f:
                    f.write(factory.generate_key())
                    f.flush()
                    os.fsync(f.fileno())
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
                raise ValueError
            return factory(f.read(64))
    except (ValueError, OSError):
        raise gw.Problem(KEY_ERROR, 503) from None


def settings(c):
    row = c.execute("SELECT * FROM oidc_settings").fetchone()
    if row:
        return dict(json.loads(row["body"]), revision=row["revision"], hasSecret=bool(row["secret"]))
    issuer, client = os.getenv("OIDC_ISSUER", ""), os.getenv("OIDC_CLIENT_ID", "")
    enabled = bool(issuer and client and os.getenv("OIDC_USERS"))
    return dict(DEFAULTS, issuer=issuer, client=client, enabled=enabled, revision="env",
                scopes="openid" if issuer else DEFAULTS["scopes"],
                hasSecret=bool(os.getenv("OIDC_CLIENT_SECRET")))


def current():
    with m.db() as c:
        return settings(c)


def secret(c, cfg):
    if cfg["revision"] == "env":
        if c.execute("SELECT 1 FROM oidc_settings").fetchone():
            raise gw.Problem(STALE, 409)
        return os.getenv("OIDC_CLIENT_SECRET", "")
    row = c.execute("SELECT revision,secret FROM oidc_settings").fetchone()
    if not row or row[0] != cfg["revision"]:
        raise gw.Problem(STALE, 409)
    if not row[1]:
        return ""
    key = cipher()
    from cryptography.fernet import InvalidToken
    try:
        return key.decrypt(row[1]).decode()
    except (InvalidToken, ValueError):
        raise gw.Problem(KEY_ERROR, 503) from None


def endpoint(value):
    try:
        url = urlsplit(value)
        if (not value.isascii() or len(value) > 2048 or re.search(r"[\x00-\x20\x7f\\@?#]", value)
                or url.port == 0 or not url.hostname or "%" in url.netloc
                or any(part in (".", "..") for part in url.path.split("/"))):
            raise ValueError
        gw.secure_url(value)
        return value
    except (ValueError, TypeError, AttributeError, gw.Problem):
        raise gw.Problem("OIDC 地址必须是完整的 HTTPS 地址，不能包含凭据、查询或片段") from None


def redirect():
    return endpoint(os.getenv("ORIGIN", "")).rstrip("/") + "/magpie-console/"


class ProviderConnection(HTTPSConnection):
    """Resolve once, check the numeric destination and preserve TLS hostname checks."""

    def __init__(self, host, **kwargs):
        super().__init__(host, **kwargs)
        self._create_connection = self.connect_provider

    @staticmethod
    def connect_provider(address, timeout, source_address):
        host, port = address
        private = {v.strip().lower() for v in os.getenv("OIDC_PRIVATE_HOSTS", "").split(",")}
        for family, kind, protocol, _, target in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
            ip = ipaddress.ip_address(target[0])
            if ip.version == 6 and ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            if ip.is_multicast or (not ip.is_global and host.lower() not in private):
                continue
            sock = socket.socket(family, kind, protocol)
            try:
                sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(target)
                return sock
            except OSError:
                sock.close()
        raise OSError("Provider connection failed")


class ProviderHandler(HTTPSHandler):
    def https_open(self, req):
        return self.do_open(ProviderConnection, req)


def handlers(revision):
    # A legacy provider is already trusted through deployment configuration.
    return () if revision == "env" else (ProviderHandler(),)


def fetch(url, limit, failure, revision):
    try:
        data = gw.request(url, timeout=6, limit=limit, handlers=handlers(revision))
        if isinstance(data, dict):
            return data
    except gw.Problem as exc:
        if getattr(exc, "failure", "") == "SSLCertVerificationError":
            raise gw.Problem("身份平台的 HTTPS 证书验证失败", 502) from None
    except (ValueError, RecursionError, OSError):
        pass
    raise gw.Problem(failure, 502)


def discover(cfg):
    dependencies()
    callback = redirect()
    issuer = endpoint(cfg["issuer"])
    metadata = fetch(issuer.rstrip("/") + DISCOVERY, 262144, "无法读取 OIDC 发现文档", cfg["revision"])
    if metadata.get("issuer") != issuer:
        raise gw.Problem("SSO 签发方不匹配")
    required = dict(response_types_supported="code", id_token_signing_alg_values_supported="RS256",
                    code_challenge_methods_supported="S256", grant_types_supported="authorization_code",
                    token_endpoint_auth_methods_supported="client_secret_basic" if cfg["hasSecret"] else "none")
    for name, expected in required.items():
        if name in metadata and (not isinstance(metadata[name], list) or expected not in metadata[name]):
            raise gw.Problem("身份平台不支持所选客户端认证方式、授权码、S256 或 RS256")
    return dict(issuer=issuer, client=cfg["client"], redirect=callback, revision=cfg["revision"],
                auth=endpoint(metadata.get("authorization_endpoint")),
                token=endpoint(metadata.get("token_endpoint")), keys=endpoint(metadata.get("jwks_uri")))


def signing_keys(url, revision):
    data = fetch(url, 524288, "无法读取 OIDC 签名公钥", revision)
    keys = data.get("keys")
    if not isinstance(keys, list) or len(keys) > 256:
        raise gw.Problem("OIDC 签名公钥无效或重复")
    return [k for k in keys if isinstance(k, dict) and isinstance(k.get("kid"), str)
            and k["kid"] and k.get("kty") == "RSA" and k.get("use", "sig") == "sig"
            and k.get("alg", "RS256") == "RS256" and "d" not in k]


def public_key(jwk):
    import jwt
    key = jwt.PyJWK.from_dict(jwk, algorithm="RS256").key
    if key.key_size < 2048:
        raise ValueError
    return key


def probe(cfg):
    if not cfg["issuer"] or not cfg["client"]:
        raise gw.Problem("请填写 Issuer 和 Client ID")
    urls = discover(dict(cfg, revision="probe"))
    keys = signing_keys(urls["keys"], "probe")
    try:
        if not keys or len({k["kid"] for k in keys}) != len(keys):
            raise ValueError
        for k in keys:
            public_key(k)
    except Exception:
        raise gw.Problem("OIDC 签名公钥无效或重复") from None
    return dict(keyCount=len(keys), redirect=urls["redirect"])


def text(value, size):
    if not isinstance(value, str) or len(value) > size or not value.isprintable():
        raise gw.Problem("OIDC 参数格式错误")
    return value.strip()


def domain(value):
    if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", value):
        raise gw.Problem("请填写完整的邮箱域名")
    return value


def email(value):
    address = text(value, 254).lower()
    local, _, host = address.partition("@")
    if not re.fullmatch(r"[a-z0-9._+%-]{1,64}", local):
        raise gw.Problem("邮箱格式无效")
    domain(host)
    return address


def subject(value):
    if not isinstance(value, str) or not re.fullmatch(r"[!-~]{1,255}", value):
        raise gw.Problem("请填写有效的 OIDC Subject")
    return value


def prepare(args):
    old = current()
    if args.get("revision") != old["revision"]:
        raise gw.Problem(STALE, 409)
    cfg = {}
    for k, default in DEFAULTS.items():
        v = args.get(k, default)
        if isinstance(default, bool):
            if type(v) is not bool:
                raise gw.Problem("OIDC 参数格式错误")
            cfg[k] = v
        else:
            cfg[k] = text(v, 2048 if k == "issuer" else 512)
    if cfg["issuer"]:
        endpoint(cfg["issuer"])
    if cfg["enabled"] and not (cfg["issuer"] and cfg["client"]):
        raise gw.Problem("请填写 Issuer 和 Client ID")
    cfg["label"] = text(cfg["label"], 64)
    scopes = list(dict.fromkeys(cfg["scopes"].split()))
    if "openid" not in scopes or any(not re.fullmatch(r"[\x21\x23-\x5B\x5D-\x7E]+", s) for s in scopes):
        raise gw.Problem("Scopes 必须包含 openid，并以空格分隔")
    cfg["scopes"] = " ".join(scopes)
    cfg["domains"] = ",".join(domain(d.strip().lower()) for d in cfg["domains"].split(",") if d.strip())
    cfg["organizations"] = ",".join(s.strip() for s in cfg["organizations"].split(",") if s.strip())
    if cfg["organizations"] and not cfg["orgClaim"]:
        raise gw.Problem("请设置组织声明名称")
    if cfg["createUser"] and not (cfg["domains"] or cfg["organizations"]):
        raise gw.Problem("自动开户必须限制邮箱域名或组织")
    if (cfg["matchEmail"] or cfg["createUser"] or cfg["domains"]) and "email" not in scopes:
        raise gw.Problem("邮箱策略需要在 Scopes 中加入 email")
    changed = any(old[k] != cfg[k] for k in ("issuer", "client"))
    mode = args.get("secretMode", "keep")
    if mode not in ("keep", "replace", "clear"):
        raise gw.Problem("OIDC 参数格式错误")
    if changed and old["hasSecret"] and mode == "keep":
        raise gw.Problem("更换身份平台或客户端时，请重新填写或清除密钥")
    cfg.update(revision=old["revision"], hasSecret=mode == "replace" or mode == "keep" and old["hasSecret"])
    return cfg, changed, mode


def environment_links():
    try:
        links = json.loads(os.getenv("OIDC_USERS") or "{}")
        if isinstance(links, dict) and all(isinstance(uid, str) and uid for uid in links.values()):
            return links
    except (ValueError, RecursionError):
        pass
    raise gw.Problem("请检查环境中的 OIDC_USERS 映射")


def save(c, args, prepared):
    cfg, changed, mode = prepared
    old = settings(c)
    if old["revision"] != cfg["revision"]:
        raise gw.Problem(STALE, 409)
    if changed and (old["issuer"] or old["client"]) and args.get("confirmReset") is not True:
        raise gw.Problem("请确认清除原平台的绑定和匹配邮箱")
    if mode != "replace" and args.get("secret"):
        raise gw.Problem("OIDC 参数格式错误")
    if mode == "replace":
        raw = args.get("secret")
        if not text(raw, 4096):
            raise gw.Problem("请填写客户端密钥")
        encrypted = cipher(True).encrypt(raw.encode())
    elif mode == "keep" and old["hasSecret"]:
        if old["revision"] == "env":
            encrypted = cipher(True).encrypt(secret(c, old).encode())
        else:
            encrypted = c.execute("SELECT secret FROM oidc_settings").fetchone()[0]
            if cfg["enabled"]:
                secret(c, old)
    else:
        encrypted = None
    if changed:
        c.execute("UPDATE oidc_links SET subject=NULL,email=NULL")
    elif old["revision"] == "env" and old["enabled"]:
        try:
            for sub, uid in environment_links().items():
                c.execute("INSERT INTO oidc_links VALUES(?,?,NULL,0)", (uid, subject(sub)))
        except (m.sqlite3.IntegrityError, gw.Problem):
            raise gw.Problem("请检查环境中的 OIDC_USERS 映射") from None
    body = {k: cfg[k] for k in DEFAULTS}
    c.execute("INSERT OR REPLACE INTO oidc_settings VALUES(1,?,?,?)",
              (json.dumps(body), encrypted, secrets.token_hex(16)))


def inspect():
    with m.db() as c:
        cfg = settings(c)
        problem, callback = "", ""
        try:
            callback = redirect()
            dependencies()
            if cfg["hasSecret"]:
                secret(c, cfg)
        except gw.Problem as exc:
            problem = str(exc)
        legacy = {}
        if cfg["revision"] == "env" and cfg["enabled"]:
            try:
                legacy = {uid: sub for sub, uid in environment_links().items()}
            except gw.Problem as exc:
                problem = str(exc)
        users = [dict(r, subject=legacy.get(r["id"], r["subject"])) for r in c.execute("""
            SELECT u.id,u.name,u.enabled,l.role,l.revision AS loginRevision,
                   b.subject,b.email,COALESCE(b.password_disabled,0) AS passwordDisabled,
                   length(l.hash)>0 AS hasPassword
            FROM users u LEFT JOIN logins l ON u.id=l.uid LEFT JOIN oidc_links b ON u.id=b.uid
            WHERE l.uid IS NOT NULL OR b.uid IS NOT NULL ORDER BY u.name""")]
        return dict(cfg, redirect=callback, diagnostic=problem, users=users,
                    discovery=cfg["issuer"].rstrip("/") + DISCOVERY if cfg["issuer"] else "")


def identity(cfg, sub):
    return hashlib.sha256(json.dumps([cfg["issuer"], cfg["client"], sub]).encode()).hexdigest()


def remove_user(c, uid):
    row = c.execute("SELECT subject FROM oidc_links WHERE uid=?", (uid,)).fetchone()
    if row and row[0]:
        c.execute("INSERT OR IGNORE INTO oidc_blocked VALUES(?)", (identity(settings(c), row[0]),))
    c.execute("DELETE FROM oidc_links WHERE uid=?", (uid,))


def bind(c, args):
    cfg = settings(c)
    if cfg["revision"] == "env":
        raise gw.Problem("请先保存本机 OIDC 配置")
    uid = args["id"]
    row = c.execute("""SELECT l.revision,l.role,length(l.hash),b.subject,b.password_disabled
                       FROM logins l LEFT JOIN oidc_links b ON l.uid=b.uid WHERE l.uid=?""",
                    (uid,)).fetchone()
    if not row or not uid or cfg["revision"] != args.get("revision") or row[0] != args.get("loginRevision"):
        raise gw.Problem(STALE, 409)
    sub = subject(args["subject"]) if args.get("subject") else None
    address = email(args["email"]) if args.get("email") else None
    disabled = args["passwordDisabled"]
    if (sub or address) and not (cfg["issuer"] and cfg["client"]):
        raise gw.Problem("请先保存本机 OIDC 配置")
    if type(disabled) is not bool:
        raise gw.Problem("OIDC 参数格式错误")
    if not disabled and not row[2]:
        raise gw.Problem("请先在用户管理设置本地密码")
    if disabled and not sub and not row[4]:
        raise gw.Problem("关闭密码登录前请先绑定 Subject")
    if address and row[1] != "user":
        raise gw.Problem("管理员仅支持手动绑定 Subject")
    if row[3] and sub != row[3]:
        remove_user(c, uid)
    if sub:
        c.execute("DELETE FROM oidc_blocked WHERE identity=?", (identity(cfg, sub),))
    try:
        c.execute("""INSERT INTO oidc_links VALUES(?,?,?,?) ON CONFLICT(uid) DO UPDATE SET
                     subject=excluded.subject,email=excluded.email,password_disabled=excluded.password_disabled""",
                  (uid, sub, address, disabled))
    except m.sqlite3.IntegrityError:
        raise gw.Problem("Subject 或邮箱已绑定其他用户", 409) from None
    c.execute("UPDATE logins SET revision=? WHERE uid=?", (secrets.token_hex(16), uid))
    return "unbind" if row[3] and not sub else "update"


def resolve(c, cfg, claims):
    sub = subject(claims["sub"])
    if cfg["revision"] == "env":
        return environment_links().get(sub), ""
    if cfg["organizations"]:
        org = claims.get(cfg["orgClaim"])
        if not isinstance(org, str) or org not in cfg["organizations"].split(","):
            raise PermissionError
    row = c.execute("SELECT uid FROM oidc_links WHERE subject=?", (sub,)).fetchone()
    if row and not cfg["domains"]:
        return row[0], ""
    address = email(claims["email"]) if claims.get("email_verified") is True and claims.get("email") else ""
    if cfg["domains"] and (not address or address.split("@")[1] not in cfg["domains"].split(",")):
        raise PermissionError
    if row:
        return row[0], ""
    if not address or c.execute("SELECT 1 FROM oidc_blocked WHERE identity=?", (identity(cfg, sub),)).fetchone():
        return None, ""
    row = c.execute("""SELECT b.uid,b.subject,l.role FROM oidc_links b
                       LEFT JOIN logins l ON b.uid=l.uid WHERE b.email=?""", (address,)).fetchone()
    if row:
        if not cfg["matchEmail"] or row[1] or row[2] != "user":
            return None, ""
        c.execute("UPDATE oidc_links SET subject=? WHERE uid=?", (sub, row[0]))
        c.execute("UPDATE logins SET revision=? WHERE uid=?", (secrets.token_hex(16), row[0]))
        return row[0], "oidc-match"
    if not cfg["createUser"] or c.execute("SELECT 1 FROM users WHERE name=?", (address,)).fetchone():
        return None, ""
    uid = secrets.token_hex(8)
    # Keep provider claims out of general user listings, audits and policy exports.
    name = "sso-" + uid
    c.execute("INSERT INTO user_created VALUES(?,?)", (uid, int(time.time())))
    c.execute("INSERT INTO users(id,name,note,enabled) VALUES(?,?,'',1)", (uid, name))
    # No password verifier is issued until an administrator sets a password.
    c.execute("INSERT INTO logins VALUES(?, 'user', ?, ?, ?)", (uid, secrets.token_bytes(16), b"", secrets.token_hex(16)))
    c.execute("INSERT INTO oidc_links VALUES(?,?,?,1)", (uid, sub, address))
    return uid, "oidc-create"
