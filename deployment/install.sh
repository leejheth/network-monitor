#!/usr/bin/env bash
# Run from a trusted checkout, after installing OS dependencies and uv.
set -euo pipefail
if [[ $EUID -ne 0 || $# -ne 1 ]]; then
  echo 'Usage: sudo bash deployment/install.sh "$(command -v uv)"' >&2
  exit 2
fi
uv_bin="$(realpath "$1")"
[[ -x "$uv_bin" ]] || { echo "uv not executable: $uv_bin" >&2; exit 2; }
for cmd in arp-scan ip systemctl; do command -v "$cmd" >/dev/null || { echo "Missing $cmd" >&2; exit 2; }; done
system_python=/usr/bin/python3
"$uv_bin" run --offline --no-project --no-python-downloads --python "$system_python" \
  python -I -B -c 'import sys, sqlite3, zoneinfo; assert sys.version_info >= (3,9); zoneinfo.ZoneInfo("Europe/Zurich")'
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
app=/opt/home-network-monitor
config=/etc/home-network-monitor
state=/var/lib/home-network-monitor
if ! id home-monitor >/dev/null 2>&1; then
  useradd --system --user-group --home-dir "$state" --shell /usr/sbin/nologin home-monitor
fi
install -d -m 0755 "$app"
install -d -m 0750 -o root -g home-monitor "$config"
install -d -m 0750 -o root -g home-monitor "$state"
# Preserve local configuration and database on upgrades.
[[ -e "$config/monitor.env" ]] || install -m 0640 -o root -g home-monitor "$repo/deployment/monitor.env" "$config/monitor.env"
[[ -e "$config/names.json" ]] || install -m 0640 -o root -g home-monitor "$repo/names.example.json" "$config/names.json"
if [[ ! -e "$config/password.hash" ]]; then
  (
    cd "$repo/src"
    "$uv_bin" run --offline --no-project --no-python-downloads --python "$system_python" \
      python -E -B -m network_monitor set-password \
      --password-file "$config/password.hash" --group home-monitor
  )
fi
systemctl stop home-monitor-web.service home-monitor-scanner.service 2>/dev/null || true
# Build from the checkout and reinstall even when an update keeps the same version.
UV_PROJECT_ENVIRONMENT="$app/.venv" "$uv_bin" sync --project "$repo" \
  --locked --offline --no-dev --no-editable --reinstall-package home-network-monitor \
  --python "$system_python" --no-python-downloads
install -m 0644 "$repo"/deployment/*.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now home-monitor-scanner.service home-monitor-web.service
printf '\nConfiguration: %s/monitor.env\n' "$config"
printf 'Check: systemctl status home-monitor-scanner home-monitor-web --no-pager\n'
printf 'Private HTTPS: sudo tailscale serve --bg 8080 (adjust if port changed)\n'
