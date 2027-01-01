#!/bin/sh
set -eu

password="${GF_SECURITY_ADMIN_PASSWORD:-}"

case "$password" in
    ""|admin|password|changeme)
        echo "GRAFANA_ADMIN_PASSWORD is required and must not be a weak default when the observability profile is enabled." >&2
        exit 1
        ;;
esac

exec /run.sh "$@"
