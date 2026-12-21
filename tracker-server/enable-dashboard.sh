#!/bin/sh
# Run as root after tracker.tmrs.dev points to this server.
set -eu
config=/etc/caddy/Caddyfile
backup=/etc/caddy/Caddyfile.before-tracker-studio
domain=tracker.tmrs.dev
[ "$(id -u)" -eq 0 ] || { echo 'Run with sudo.' >&2; exit 1; }
getent ahostsv4 "$domain" | awk '{print $1}' | grep -Fxq '192.82.93.74' || {
  echo 'DNS does not yet point tracker.tmrs.dev to 192.82.93.74.' >&2; exit 1;
}
if grep -Fq "$domain" "$config"; then
  echo 'The domain already exists in the Caddyfile; no changes made.' >&2
  exit 1
fi
if [ -e "$backup" ]; then
  echo 'A previous tracker backup already exists; no changes made.' >&2
  exit 1
fi
candidate=$(mktemp /etc/caddy/Caddyfile.tracker.XXXXXX)
trap 'rm -f "$candidate"' EXIT
cat "$config" > "$candidate"
cat >> "$candidate" <<'EOF'

tracker.tmrs.dev {
    reverse_proxy 127.0.0.1:18788
}
EOF
caddy validate --config "$candidate" --adapter caddyfile
cp -p "$config" "$backup"
install -o root -g root -m 644 "$candidate" "$config"
if ! systemctl reload caddy; then
  cp -p "$backup" "$config"
  systemctl reload caddy || true
  echo 'Caddy reload failed; restored the original configuration.' >&2
  exit 1
fi
echo 'Caddy reloaded. Check https://tracker.tmrs.dev after certificate issuance.'
