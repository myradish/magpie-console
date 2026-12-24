"""Signed node policy exports. No login, webhook or provider credentials."""

import hashlib
import hmac
import json
import os
import secrets
import time

import gateway as gw
import management as m
import scopes
from insights import digest

TABLES = {
    "users": "id,name,note,enabled,budgets",
    "ownership": "key_id,user_id,key_name",
    "scope_users": "uid,refs,exclusive",
    "scope_keys": "kid,original",
    "pool_limits": "gid,budgets",
    "alert_config": "id,body",
    "daily_name": "id,name",
}


def signing_key():
    path = m.DB.parent / "backup.key"
    if not path.exists():
        with path.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) != 32:
        raise gw.Problem("备份签名密钥异常")
    return key


def sign(body):
    return hmac.new(signing_key(), digest(body).encode(), hashlib.sha256).hexdigest()


def read_tables(c):
    return {
        t: [list(row) for row in c.execute(f"SELECT {cols} FROM {t} ORDER BY 1")]
        for t, cols in TABLES.items()
    }


def topology(s):
    return digest(
        [
            os.environ["CONTROL_ID"],
            sorted(s.keys),
            {r: sorted(g.get("accounts") or []) for r, g in s.groups.items()},
            # Preserve old fingerprints on nodes without fixed group keys.
            *([s.fixed] if s.fixed else []),
        ]
    )


def export():
    with m.MUTEX:
        s = scopes.Snapshot()
        with m.db() as c:
            c.execute("BEGIN")
            tables = read_tables(c)
        if scopes.errors() or any(
            k in s.keys and m.owner_id(s.owners, k) not in s.rules for k in s.base
        ):
            raise gw.Problem("请先完成授权同步", 409)
        for row in tables["alert_config"]:
            settings = json.loads(row[1])
            settings.pop("notify", None)
            row[1] = json.dumps(settings)
        body = dict(schema=1, at=int(time.time()), topology=topology(s), tables=tables)
        result = dict(body=body, signature=sign(body))
        if len(json.dumps(result).encode()) > 1800000:
            raise gw.Problem("策略超过网页恢复上限，请使用离线备份")
        return result


def restore(args, apply):
    package = args["package"]
    body = package["body"]
    with m.MUTEX:
        if not (m.DB.parent / "backup.key").exists():
            raise gw.Problem("缺少本节点备份签名密钥，请先恢复 backup.key", 409)
        if not hmac.compare_digest(sign(body), package["signature"]) or body["schema"] != 1:
            raise gw.Problem("备份签名或版本无效", 409)
        s = scopes.Snapshot()
        if topology(s) != body["topology"]:
            raise gw.Problem("网关、密钥集合、固定组或组成员发生变化，无法安全恢复", 409)
        with m.db() as c:
            current = read_tables(c)
        data = dict(body["tables"])
        previous = current["alert_config"]
        notify = bool(previous and json.loads(previous[0][1]).get("notify"))
        if data["alert_config"]:
            settings = json.loads(data["alert_config"][0][1])
            settings["notify"] = notify
            data["alert_config"] = [[1, json.dumps(settings)]]
        elif notify:
            data["alert_config"] = [[1, json.dumps(dict(enabled=False, notify=True))]]
        if set(s.rules) - {r[0] for r in data["users"]}:
            raise gw.Problem("存在备份之外的受限用户，请先核对", 409)
        owners = {k: u for k, u, _ in data["ownership"]}
        if any(owners.get(k) != u for k, u, _ in current["ownership"]):
            raise gw.Problem("固定归属存在变化，拒绝覆盖", 409)
        if any(k in s.keys and u not in {r[0] for r in data["users"]} for k, u in owners.items()):
            raise gw.Problem("缺少有效的归属用户", 409)
        expected = digest([package["signature"], current, s.digest(None)])
        old_users = {row[0]: row for row in current["users"]}
        names = {row[1].casefold(): row[0] for row in current["users"]}
        changes = []
        for row in data["users"]:
            uid, name = row[:2]
            if names.get(name.casefold(), uid) != uid:
                raise gw.Problem("用户名冲突，拒绝覆盖", 409)
            if row != old_users.get(uid):
                changes.append(
                    dict(id=uid, name=name, created=uid not in old_users, enabled=bool(row[3]))
                )
        for kid, uid, keyname in data["ownership"]:
            s.owners[kid] = dict(user_id=uid, key_name=keyname)
        s.rules = {u: dict(refs=json.loads(r), exclusive=bool(e)) for u, r, e in data["scope_users"]}
        base = {k: json.loads(v) for k, v in data["scope_keys"]}
        # Keep current originals until the reconciler has restored released keys.
        for k, refs in s.base.items():
            base.setdefault(k, refs)
        s.base = base
        s.validate()
        targets = {
            k: s.effective(key, m.owner_id(s.owners, k), strict=True) for k, key in s.keys.items()
        }
        affected = [k for k, key in s.keys.items() if set(targets[k]) != set(key.get("accounts") or [])]
        preview = dict(
            expected=expected,
            at=body["at"],
            users=changes,
            keys=len(affected),
            tables=[t for t in TABLES if current[t] != data[t]],
        )
        if not apply:
            return preview
        if args.get("expected") != expected:
            raise gw.Problem("恢复预览已过期", 409)
        for kid in affected:
            scopes.pause(s.keys[kid])
        with m.db() as c:
            c.execute("BEGIN IMMEDIATE")
            if read_tables(c) != current:
                raise gw.Problem("配置已更改，请重新预览", 409)
            for row in data["users"]:
                c.execute(
                    """INSERT INTO users VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                           name=excluded.name,note=excluded.note,enabled=excluded.enabled,budgets=excluded.budgets""",
                    row,
                )
                c.execute("INSERT OR IGNORE INTO user_created VALUES(?,?)", (row[0], int(time.time())))
                if row != old_users.get(row[0]):
                    c.execute(
                        "UPDATE logins SET revision=? WHERE uid=?", (secrets.token_hex(16), row[0])
                    )
            for kid, uid, name in data["ownership"]:
                if not c.execute("SELECT 1 FROM ownership WHERE key_id=?", (kid,)).fetchone():
                    c.execute("INSERT INTO ownership VALUES(?,?,?)", (kid, uid, name))
                    c.execute("INSERT INTO personal_since VALUES(?,?,?)", (kid, uid, time.time_ns()))
            for t, columns in TABLES.items():
                if t in ("users", "ownership", "scope_keys"):
                    continue
                c.execute(f"DELETE FROM {t}")
                marks = ",".join("?" for _ in columns.split(","))
                c.executemany(f"INSERT INTO {t}({columns}) VALUES({marks})", data[t])
            c.execute("DELETE FROM scope_keys")
            c.executemany(
                "INSERT INTO scope_keys VALUES(?,?)", [(k, json.dumps(v)) for k, v in base.items()]
            )
        # The durable desired state and holds survive a restart between writes.
        preview.update(scopes.sync_result())
        return preview
