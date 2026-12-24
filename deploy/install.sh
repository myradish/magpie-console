#!/bin/bash
set -euo pipefail
umask 077
test "$(id -u)" = 0
test -s /etc/magpie-console/console.env
test -s /etc/magpie-console/release.pem
if ! id magpie-console >/dev/null 2>&1; then
    useradd --system --home-dir /var/lib/magpie-console --shell /usr/sbin/nologin magpie-console
fi
install -d -m 755 /opt/magpie-console
install -d -o magpie-console -g magpie-console -m 700 /var/lib/magpie-console
install -m 644 dist/console.pyz deploy/update.py deploy/console.inc /opt/magpie-console/
install -m 644 deploy/magpie-console*.service deploy/magpie-console-update.path /etc/systemd/system/
systemctl daemon-reload
python3 -I /opt/magpie-console/update.py init
systemctl enable --now magpie-console-update.path magpie-console.service
systemctl restart magpie-console.service
curl -fsS --retry 5 --retry-connrefused --retry-delay 1 http://127.0.0.1:18425/magpie-console/health
