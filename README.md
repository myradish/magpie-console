# Magpie Console

[简体中文](README.zh-CN.md) · [Screenshots](docs/screenshots.md) · [Installation](docs/deployment.md) · [User guide](docs/user-guide.md) · [API (中文)](docs/api-guide.md)

An independent web console for self-hosted [Magpie](https://github.com/yetone/magpie) gateways. Check subscription capacity across nodes, assign access to a team, and trace requests and estimated costs back to a user or key.

![Overview in dark mode with example traffic and model usage](docs/screenshots/english.png)

## How it works

Install one console per node. Connect peers over HTTPS from the node you want to use as your central console. Clients continue to send inference traffic to Magpie. The console reads the gateway's own usage records and keeps ownership, policy and audit data in a local SQLite database.

- **Administrators** manage subscriptions, providers, models, groups, key ownership and access. Preview changes before applying them. Export cost reports and review audit events.
- **Group administrators** can inspect their assigned groups and issue personal keys locked to a single managed group. **Users** can review their own usage and secure their login.
- **Limits** apply per node. A user's rolling 5-hour, 24-hour or 7-day limit combines their keys. Shared limits synchronize periodically and may overshoot. Native per-key limits are enforced by Magpie.
- **Security** includes two-step sign-in, session revocation, network restrictions and optional OIDC. Use the globe icon to switch to English or import a [JSON language pack](docs/language-packs.md).

## Quick install

Have Magpie running, a dedicated management key and its ID, Python 3.10+ and Docker Compose ready. Run this in a trusted checkout.

```sh
bash install.sh
```

Accept the network and service defaults if they match your Magpie installation. Set an administrator password. Once both checks pass, open the [local console](http://localhost:18425/magpie-console/) and sign in as `madmin`. Use the globe icon to select **English**. For a Linux host with systemd, use `sudo bash install.sh --systemd`.

[Get the source, connect over SSH or set up HTTPS](docs/deployment.md) · [Issue your first key](docs/user-guide.md)

## Explore the console

| Subscription capacity | Group administration |
| --- | --- |
| ![Time windows and resets](docs/screenshots/accounts.png) | ![A group administrator's view](docs/screenshots/managed.png) |
| **Usage by key** | **Estimated costs** |
| ![Request and model usage](docs/screenshots/usage.png) | ![Cost trends and rankings](docs/screenshots/costs.png) |

[All screenshots](docs/screenshots.md) use fictional accounts and traffic. The console also supports alerts, scheduled Feishu reports, policy backups, and signed updates on managed nodes. The base service uses Python's standard library, SQLite and native JavaScript. Neither a separate database server nor a frontend toolchain is required.

## License and attribution

[MIT](LICENSE). Keep the copyright and permission notices, including the source URL, with copies or substantial portions of the software. The original project is [myradish/magpie-console](https://github.com/myradish/magpie-console).

This community project is independent of Magpie. It includes no gateway binaries or subscriptions. See [Contributing](CONTRIBUTING.md) and [Security](SECURITY.md).
