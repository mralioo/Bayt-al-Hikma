#!/usr/bin/env bash
# Installs the API and the worker as services of the current user (no root).
# Run again after moving the repo. Remove with: infra/install-services.sh --remove
set -euo pipefail

api_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../apps/api" && pwd)"
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

if [[ "${1:-}" == "--remove" ]]; then
  systemctl --user disable --now hikma-api hikma-worker
  rm -f "$units/hikma-api.service" "$units/hikma-worker.service"
  systemctl --user daemon-reload
  exit
fi

(cd "$api_dir" && uv sync --quiet)
mkdir -p "$units"

write_unit() { # name, description, command
  cat > "$units/hikma-$1.service" <<UNIT
[Unit]
Description=$2

[Service]
ExecStart="$api_dir/.venv/bin/hikma" $3
# Optional settings: MADINA_VAULT, HIKMA_DATA, HIKMA_PAID_SOURCES_USD
EnvironmentFile=-%h/.config/hikma.env
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
UNIT
}
write_unit api "Bayt al-Hikma API and page" serve
write_unit worker "Bayt al-Hikma worker" worker

systemctl --user daemon-reload
systemctl --user enable hikma-api hikma-worker
systemctl --user restart hikma-api hikma-worker
echo "Open http://localhost:8020"
