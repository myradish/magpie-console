#!/usr/bin/env bash
# Lightweight fresh install. Use deploy/install.sh for the privileged updater.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
test "$(id -u)" = 0 || { echo '请以 root 运行'; exit 1; }
# Even a partial managed installation may still have state or an active updater.
for target in /etc/magpie-console /opt/magpie-console /var/lib/magpie-console \
              /etc/systemd/system/magpie-console{,-update}.service \
              /etc/systemd/system/magpie-console-update.path; do
  if [[ -e "$target" || -L "$target" ]]; then
    echo "Existing installation path / 已有安装路径 $target" >&2
    exit 1
  fi
done
if [[ ${1:-} == --check ]]; then exit 0; fi
test ! -L console.env || { echo "Refusing a configuration symlink" >&2; exit 1; }
test -s console.env || python3 -I deploy/configure.py
test -f console.env && test "$(stat -c '%a' console.env)" = 600 || { echo "Require a regular console.env with mode 600" >&2; exit 1; }
test ! -L dist && test ! -L dist/console.pyz || { echo "Unsafe build directory" >&2; exit 1; }
if [[ -e dist/console.pyz ]]; then
  test -f dist/console.pyz && test "$(stat -c '%h' dist/console.pyz)" = 1 || exit 1
fi
python3 -I build.py
if ! id magpie-console >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/magpie-console --shell /usr/sbin/nologin magpie-console
fi
install -d -m 700 /etc/magpie-console
install -d -m 755 /opt/magpie-console
install -d -o magpie-console -g magpie-console -m 700 /var/lib/magpie-console
install -m 600 console.env /etc/magpie-console/console.env
printf '\nDISABLE_UPDATES=1\n' >> /etc/magpie-console/console.env
install -m 644 dist/console.pyz deploy/console.inc /opt/magpie-console/
install -m 644 deploy/magpie-console.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now magpie-console.service
curl -q --noproxy '*' -fsS --retry 6 --retry-connrefused --retry-delay 1 http://127.0.0.1:18425/magpie-console/health
