# Magpie Console

[简体中文](README.md) · [Screenshots](docs/screenshots.md) · [Installation](docs/deployment.md) · [User guide](docs/user-guide.md) · [API](docs/api-guide.md)

An independent web console for self-hosted [Magpie](https://github.com/yetone/magpie) gateways. Check subscription capacity across nodes, assign access to a team, and trace requests and estimated costs back to a user or key.

![Overview in dark mode with example traffic and model usage](docs/screenshots/english.png)

## How it works

Install one console per node. Connect peers over HTTPS from the node you want to use as your central console. Clients continue to send inference traffic to Magpie. The console reads the gateway's own usage records and keeps ownership, policy and audit data in a local SQLite database.

- **Administrators** manage subscriptions, providers, models, groups, key ownership and access. Preview changes before applying them. Export cost reports and review audit events.
- **Group administrators** can inspect their assigned groups and issue personal keys locked to a single managed group. **Users** can review their own usage and secure their login.
- **Limits** apply per node. A user's rolling 5-hour, 24-hour or 7-day limit combines their keys. Shared limits synchronize periodically and may overshoot. Native per-key limits are enforced by Magpie.
- **Security** includes two-step sign-in, session revocation, network restrictions and optional OIDC. Use the globe icon to switch to English or import a [JSON language pack](docs/language-packs.md).

## Install on Linux

Prepare a running Magpie instance, a dedicated gateway management key and its ID, Python 3.10+, curl, and a dedicated HTTPS origin. For a host with systemd, run the following from a trusted checkout.

```sh
git clone https://github.com/myradish/magpie-console.git
cd magpie-console
python3 -I deploy/configure.py
sudo bash deploy/standalone.sh
curl -fsS http://127.0.0.1:18425/magpie-console/health
```

Enter an origin such as `https://console.example.org` without a path, a gateway URL reachable from the service, a node name, the key ID and key, and a new password of at least 16 characters. Keep `console.env` private.

For Docker Compose, replace the systemd install command with `docker compose up -d --build` after [joining the gateway network](docs/deployment.md#docker-compose). Use a service address such as `http://magpie:3425` within that network.

Include [console.inc](deploy/console.inc) in your host's HTTPS Nginx server block, test the configuration and reload Nginx. Open `/magpie-console/` on that origin and sign in as `madmin`. Keep the management key on the server. For client access, create a user, restrict the subscriptions available to that user, then issue a gateway key. Its owner is permanent.

Both setups disable in-browser upgrades by default. Back up the state, environment and gateway before replacing the application or rebuilding the container. The detailed operational guides are in Chinese.

## License and attribution

[MIT](LICENSE). Keep the copyright and permission notices, including the source URL, with copies or substantial portions of the software. Original project: [myradish/magpie-console](https://github.com/myradish/magpie-console).

This community project is independent of Magpie. It includes no gateway binaries or subscriptions. See [Contributing](CONTRIBUTING.md) and [Security](SECURITY.md).
