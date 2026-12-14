#!/usr/bin/env bash
# One-shot installer for the JADE HR office healer. Run on omsserver:  sudo bash install_office_healer_oneshot.sh
set -euo pipefail
APPDIR=${APPDIR:-/opt/jade-hr}; [ -f "$APPDIR/.env" ] || { echo "no $APPDIR/.env"; exit 1; }
cat > /usr/local/bin/office_healer.sh <<'HEALER_EOF'
#!/usr/bin/env bash
# Office-side self-healing agent (failback COPIES uploaded files from Supabase, so nothing uploaded during a failover is lost)
# for omsserver. Install once with scripts/install_office_healer.sh; runs every 2 min as root.
#  1. Tunnel: if the VPS cannot be reached through hr-tunnel, restart it (and make sure it auto-restarts).
#  2. Containers: if the HR docker stack is not running, bring it up.
#  3. Failback: when HR is running from Supabase and this server has been healthy for 60 min, fail back automatically inside
#     the quiet window (default 20:00-23:00 IST, or any time on Sunday), only if the dry run succeeds. Never during working hours.
# Logs: /var/log/office_healer.log. Disable auto failback: AUTO_FAILBACK=0 in /etc/default/office-healer.
set -uo pipefail
APP=/opt/jade-hr; LOG=/var/log/office_healer.log; ST=/var/lib/office_healer; mkdir -p "$ST"
AUTO_FAILBACK=1; QUIET_FROM=20; QUIET_TO=23; STABLE_MIN=60
[ -f /etc/default/office-healer ] && . /etc/default/office-healer
log(){ echo "$(date '+%F %T') $*" >> "$LOG"; }
cd "$APP" || exit 1
set -a; . ./.env; [ -f cutover.env ] && . ./cutover.env; set +a

# 1. tunnel
code=$(curl -s -m 15 -o /dev/null -w '%{http_code}' "${PUBLIC_URL:-https://hrdb.167-233-42-43.sslip.io}/rest/v1/" || true)
if [ "$code" = 000 ] || [ "${code:-0}" -ge 500 ]; then
  log "tunnel unhealthy (http $code): restarting hr-tunnel"; systemctl restart hr-tunnel; rm -f "$ST/ok_since"
fi
systemctl is-active --quiet hr-tunnel || { log "hr-tunnel inactive: starting"; systemctl start hr-tunnel; rm -f "$ST/ok_since"; }

# 2. containers
if ! docker compose exec -T db pg_isready -U postgres >/dev/null 2>&1; then
  log "db container not ready: docker compose up -d"; docker compose up -d >> "$LOG" 2>&1; rm -f "$ST/ok_since"; exit 0
fi
[ -f "$ST/ok_since" ] || date +%s > "$ST/ok_since"

# 3. failback
[ "$AUTO_FAILBACK" = 1 ] || exit 0
ACTIVE=$(docker run --rm --network host postgres:17-alpine psql "$SRC_DB_URL" -Atc "select active from hr_ha.control" </dev/null 2>/dev/null) || exit 0
[ "$ACTIVE" = local ] && { rm -f "$ST/failback_try"; exit 0; }
up_min=$(( ( $(date +%s) - $(cat "$ST/ok_since") ) / 60 )); [ "$up_min" -ge "$STABLE_MIN" ] || exit 0
H=$(TZ=Asia/Kolkata date +%-H); D=$(TZ=Asia/Kolkata date +%u)
if ! { [ "$H" -ge "$QUIET_FROM" ] && [ "$H" -lt "$QUIET_TO" ]; } && [ "$D" != 7 ]; then exit 0; fi
[ "$(cat "$ST/failback_try" 2>/dev/null || echo 0)" -ge 3 ] && { exit 0; }   # give up after 3 failed tries: a person looks
if ! ./scripts/ha_activate.sh >> "$LOG" 2>&1; then log "failback dry run failed; not proceeding"; echo $(( $(cat "$ST/failback_try" 2>/dev/null || echo 0) + 1 )) > "$ST/failback_try"; exit 0; fi
log "FAILBACK starting"
if HA_CONFIRM=CUTOVER ./scripts/ha_activate.sh --go >> "$LOG" 2>&1; then log "FAILBACK done"; rm -f "$ST/failback_try"
else log "FAILBACK failed (Supabase lease resumes on its own within 15 min)"; echo $(( $(cat "$ST/failback_try" 2>/dev/null || echo 0) + 1 )) > "$ST/failback_try"; fi
HEALER_EOF
chmod 755 /usr/local/bin/office_healer.sh; sed -i "s#^APP=/opt/jade-hr#APP=$APPDIR#" /usr/local/bin/office_healer.sh
mkdir -p /etc/systemd/system/hr-tunnel.service.d
printf '[Service]\nRestart=always\nRestartSec=5\n' > /etc/systemd/system/hr-tunnel.service.d/restart.conf
cat > /etc/systemd/system/office-healer.service <<U
[Unit]
Description=JADE HR office self-healing agent
[Service]
Type=oneshot
ExecStart=/usr/local/bin/office_healer.sh
U
cat > /etc/systemd/system/office-healer.timer <<U
[Unit]
Description=Run the JADE HR office healer every 2 minutes
[Timer]
OnBootSec=60
OnUnitActiveSec=120
[Install]
WantedBy=timers.target
U
systemctl daemon-reload; systemctl enable --now office-healer.timer; systemctl restart hr-tunnel
echo "installed. log: /var/log/office_healer.log"
