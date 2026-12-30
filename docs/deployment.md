# Install Magpie Console

English · [简体中文](deployment.zh-CN.md) · [User guide](user-guide.md) · [Home](../README.md)

## Before you start

Have a running Magpie gateway, **a dedicated management key and its ID**, and Python 3.10+ on the host. Get both values from Magpie's gateway key management screen or CLI. A client key cannot manage the gateway. Run the installer from a trusted checkout in an interactive terminal.

Cloning selects the current main branch. For a tagged build, use [GitHub Releases](https://github.com/myradish/magpie-console/releases/latest). Check `app/VERSION` before installing. The guides on main may describe features newer than your release.

```sh
git clone https://github.com/myradish/magpie-console.git
cd magpie-console
```

## Run one command

| Your setup | Command |
| --- | --- |
| Docker with the Compose plugin | `bash install.sh` |
| Linux with systemd, curl and Python 3.10+ at `/usr/bin/python3` | `sudo bash install.sh --systemd` |

Append `--lang zh` for Chinese prompts. For a fresh install, press Enter to accept each matching default.

| Prompt | What to enter |
| --- | --- |
| Docker network | The trusted network containing Magpie, often `magpie_default`. Use `docker network ls` to check. Enter `-` for a remote HTTPS gateway. |
| Console origin | Keep `http://localhost:18425` for local or SSH access. For an existing proxy use a lowercase origin such as `https://console.example.org`, without a path, trailing slash or default port. |
| Magpie URL | Use `http://magpie:3425` for the Docker service named magpie, `http://127.0.0.1:3425` for a same-host systemd install, or a trusted HTTPS URL for a remote gateway. Omit `/v1`. |
| Node name | Accept `local` or give each node a distinct name. |
| Key ID and key | Enter the management key's ID first, then its full secret. |
| Password | Create a unique random password of 16–256 characters for `madmin`. Enter it twice. |

The installer builds the service, starts it, checks its version and reads the gateway key list to check access and the supplied ID. It never prints that list. After both checks pass, [sign in](user-guide.md). Keep the generated `console.env` private (mode 600). Only join a trusted network, as other containers there can reach the service.

## Open the console

- **Same computer** — Open [localhost](http://localhost:18425/magpie-console/) in a current browser such as Chrome. Use the exact hostname `localhost` for the secure session cookie.
- **Remote server** — Run the following on your computer with your server's SSH login. Keep the terminal open and visit the same localhost link. The service stays bound to loopback on the host.
- **Existing HTTPS origin** — Follow the proxy steps below. Do not expose port 18425 on a public interface.

```sh
ssh -N -L 127.0.0.1:18425:127.0.0.1:18425 user@server
```

### HTTPS proxy

Use a dedicated TLS site. For Compose, copy the supplied snippet with `sudo install -D -m 0644 deploy/console.inc /opt/magpie-console/console.inc`. The systemd installer already does this. Add the following line inside the existing Nginx HTTPS server block on the same host.

```nginx
include /opt/magpie-console/console.inc;
```

Run `sudo nginx -t && sudo systemctl reload nginx`. Open `https://console.example.org/magpie-console/` with your domain. The installer leaves certificates, DNS, firewall and proxy configuration to you.

## OIDC setup

This is optional. Start with a working password login, a backup and an HTTPS origin matching the browser address. Keep **madmin** available while testing. Restarting the console ends active sessions.

**Compose.** In the existing project, run `WITH_SSO=1 docker compose up -d --build console`. Keep the build argument for subsequent rebuilds.

**systemd.** Run these commands in a trusted source checkout. The first command needs Python's venv module and pip bootstrap support. If the dedicated environment already exists, check that it has pip and skip its creation. Check the existing service override before editing.

```sh
sudo /usr/bin/python3 -m venv /opt/magpie-console/venv
sudo /opt/magpie-console/venv/bin/python -m pip install -r requirements-sso.txt
sudo /opt/magpie-console/venv/bin/python -I -c 'import jwt, cryptography; print(jwt.__version__, cryptography.__version__)'
sudo systemctl edit magpie-console.service
```

For the standard installation, set the following override. Preserve other service settings and adjust paths for custom installations. After saving, run the commands below the override.

```ini
[Service]
ExecStart=
ExecStart=/opt/magpie-console/venv/bin/python -I /opt/magpie-console/console.pyz
```

```sh
sudo systemctl daemon-reload
sudo systemctl restart magpie-console.service
sudo systemctl is-active magpie-console.service
curl -fsS http://127.0.0.1:18425/magpie-console/health
```

Open [Sign-in security](user-guide.md#single-sign-on-in-v0170) on the sign-in node. A dependency warning usually means the running service uses a different interpreter or an older package. Check `systemctl show magpie-console.service -p ExecStart`. Copy the exact callback URL, test discovery, then verify a regular account in another browser session. Keep password sign-in enabled until that succeeds.

## Troubleshooting and upgrades

| Symptom | Next step |
| --- | --- |
| Network missing or wrong | Check the existing Magpie service name and Docker network. Use only a network you trust. Docker's loopback points to the container itself. |
| Service won't start | Check `docker compose ps` and `docker compose logs --tail=50 console` or `sudo journalctl -u magpie-console -n 50`. Verify port 18425 is free. Redact logs before sharing. |
| Gateway check failed | The console may be running. Check the URL, key and ID, then apply the changes below. Verify **Subscriptions** after signing in. |
| Login does not persist | Match `ORIGIN` exactly, including port. Use localhost over SSH or a dedicated HTTPS site. |
| Need to retry | Repeating setup preserves the generated files. Compose keeps existing containers. Existing systemd service files or installation directories stop setup. Back up and review any partial installation before retrying. |

**Change settings** in `console.env` for Compose or `/etc/magpie-console/console.env` for systemd. Apply with `docker compose up -d --force-recreate console` or `sudo systemctl restart magpie-console`. The systemd copy is authoritative. Store the original securely outside the checkout after installation.

**Before upgrades**, stop writes and back up the environment, gateway configuration, application and state together. Preserve the Compose `console-state` volume or systemd's `/var/lib/magpie-console`, including SQLite and any `backup.key` and `oidc.key` files. Store backups securely. Never use `down -v` to update.

- Compose — Use the same project directory and network configuration with reviewed sources, then run `docker compose up -d --build`. For OIDC, retain the [SSO build argument](#oidc-setup).
- systemd — Build with `python3 -I build.py`, install with `sudo install -m 0644 dist/console.pyz /opt/magpie-console/console.pyz` and restart the service.
- Check `curl -fsS http://127.0.0.1:18425/magpie-console/health`, then verify sign-in, access scope and key states. On failure, restrict access and restore the matching snapshot before reopening. Standalone installs disable in-browser updates.

See the [advanced operations reference in Chinese](operations.zh-CN.md) for manual installs, optional OIDC, signed updates and older migrations.

**Upgrading to v0.18.0.** Pause routing edits and back up as above. Update managed consoles before the entry node. Compare the installed gateway with the saved status or `MAGPIE_VERSION`. Basic routing edits require a compatible console, a reported stable 0.1.x gateway from 0.1.7819 onward and no pending update. Older or unknown nodes are read-only for routing. Verify member labels and available actions on each node. Update API clients to include the [revision](api-guide.md) on edits and deletes. No new dependency or database migration is required. If rolling back, restore the matching snapshot and keep routing edits paused because older consoles lack these checks.

**Upgrading to v0.17.0.** Back up the application, environment and node state. Startup creates oidc_settings, oidc_links and oidc_blocked. Password-only installs need no additional packages. SSO requires PyJWT with crypto support from 2.10.1 to below 3. Follow the [Compose or systemd setup](#oidc-setup) before enabling SSO.

Web settings take priority after the first save. Register a trusted HTTPS provider with authorization code, PKCE S256 and RS256. List internal provider hosts explicitly in OIDC_PRIVATE_HOSTS, separated by commas. The first client secret creates a service-owned oidc.key with mode 0600 in the state directory. Secure this key separately from the matching database snapshot. Policy exports omit OIDC configuration, bindings and password policy. Old code can restore environment login settings and re-enable blocked passwords. Restrict access during rollback and verify permissions before reopening.

**Upgrading to v0.16.0.** Check the clock, free space and bot settings. Avoid delivery and retry windows. Back up the application, configuration, node state and a consistent SQLite snapshot. Upgrade managed nodes first. Startup adds daily_options, daily_reports, daily_attempts and an index. Existing deliveries stay in place subject to retention. No new dependency is needed. Existing bots keep 22:00 Beijing time. New ones default to 22:05. Enabled reports store future cards in plain text locally by default. Retention defaults to 90 days. Protect the database and backups accordingly.

Check health, settings, history and preview. Before rollback pause delivery to cancel retries and check the group. Older versions ignore the new tables and use 22:00. Keep the database for deduplication. If restoring a snapshot, stop the service and restore matching code, state and configuration. Reconcile subsequent changes and deliveries before restarting and enabling the schedule.

**Upgrading to v0.15.0.** Update every console that serves personal sign-ins. Each instance filters its own personal limit responses. Older instances and rollbacks can expose upstream identifiers in advanced limits. Restrict personal access during rollback. Verify the version on each instance and check a sample personal response with synthetic rules. No schema, permission or background network changes are required.

**Upgrading to v0.14.0.** Check native key groups and account access before upgrading. Upgrade every Console peer before editing shared settings. Older peers do not enforce these checks. Verify the key list and scope errors after restart. No schema migration is needed. If rolling back, keep shared-key edits on hold and restore the previous snapshot as described above.

## Sponsorship visibility

Version 0.13.0 bundles two public QR images. No migration, extra dependency or outbound server connection is required. Links are visible by default. Administrators can hide them under **About the project**. Include `support-visible.json` in full state backups. Earlier versions ignore this file. Hiding links does not remove images from source or distributed packages.

## Reset the built-in password

Starting with 0.13.1, new installations and resets use PBKDF2-HMAC-SHA256 with 600,000 iterations and a fresh 16-byte salt. Existing 64-character lowercase SHA-256 records still work. Upgrading leaves the file untouched. Migrate each node by explicitly resetting its password **after** the upgraded application is running.

1. Keep an operator shell open. Confirm the active configuration path and back up the previous application and configuration in a private location outside the checkout. Keep the file owner-only (0600). Avoid concurrent edits.
2. From a trusted 0.13.1 or newer source tree, run the command for your deployment as the file owner. Enter a new unique password twice. The tool updates only the single PASSWORD_HASH entry. Do not send passwords as arguments.

   **Compose**

   ```sh
   python3 -I deploy/configure.py --reset-admin console.env
   docker compose up -d --build --force-recreate console
   ```

   **systemd**

   ```sh
   sudo python3 -I deploy/configure.py --reset-admin /etc/magpie-console/console.env
   sudo systemctl restart magpie-console.service
   ```

3. Check `/magpie-console/health`, then sign in as `madmin` in a private window. A restart ends existing sessions. Your second factor stays enabled. If login fails, restore the saved configuration and restart or recreate the service. Before downgrading to a version below 0.13.1, restore a compatible configuration and the previous application together. Retire any restored old password promptly.
