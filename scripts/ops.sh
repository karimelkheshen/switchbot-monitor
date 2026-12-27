#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/karimelkheshen/switchbot-monitor"
DATA_DIR="${PROJECT_DIR}/data"
MONITOR_SERVICE="switchbot-monitor"
API_SERVICE="switchbot-api"

usage() {
    cat <<EOF
Usage: $(basename "$0") <command>

Commands:
  status      Show service status
  start       Start both services
  stop        Stop both services
  restart     Restart both services
  logs        Follow combined logs (pass -m or -a for one service)
  reset-db    Stop services, delete data/db files, restart services
EOF
}

stop_services() {
    sudo systemctl stop "$MONITOR_SERVICE" "$API_SERVICE"
}

start_services() {
    sudo systemctl start "$MONITOR_SERVICE" "$API_SERVICE"
}

restart_services() {
    sudo systemctl restart "$MONITOR_SERVICE" "$API_SERVICE"
}

show_status() {
    systemctl status "$MONITOR_SERVICE" "$API_SERVICE" --no-pager
}

follow_logs() {
    case "${1:-all}" in
        -m|--monitor) sudo journalctl -u "$MONITOR_SERVICE" -f ;;
        -a|--api)     sudo journalctl -u "$API_SERVICE" -f ;;
        all)          sudo journalctl -u "$MONITOR_SERVICE" -u "$API_SERVICE" -f ;;
        *)            usage; exit 1 ;;
    esac
}

reset_db() {
    stop_services
    rm -f "${DATA_DIR}"/switchbot-monitor.db*
    start_services
}

cmd="${1:-}"
shift || true

case "$cmd" in
    status)   show_status ;;
    start)    start_services ;;
    stop)     stop_services ;;
    restart)  restart_services ;;
    logs)     follow_logs "${1:-all}" ;;
    reset-db) reset_db ;;
    *)        usage; exit 1 ;;
esac
