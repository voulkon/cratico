#!/bin/sh
set -eu

password="${GF_SECURITY_ADMIN_PASSWORD:-}"

case "$password" in
    ""|admin|password|changeme)
        echo "GRAFANA_ADMIN_PASSWORD is required and must not be a weak default when the observability profile is enabled." >&2
        exit 1
        ;;
esac

email="${SECURITY_ALERT_EMAIL:-}"

case "$email" in
    ""|*@)
        echo "SECURITY_ALERT_EMAIL is required when the observability profile is enabled: the provisioned security-email contact point fails to load without a recipient address." >&2
        exit 1
        ;;
esac

exec /run.sh "$@"
