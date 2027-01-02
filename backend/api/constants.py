DEFAULT_ANON_API_DAILY_LIMIT = 300

# Reverse proxies whose forwarding headers (X-Forwarded-For, X-Real-IP, ...)
# are believed by api.utils.ip. Loopback + private ranges cover local Docker
# and Coolify bridge networks; narrow this with TRUSTED_PROXY_CIDRS in prod.
DEFAULT_TRUSTED_PROXY_CIDRS = (
    "127.0.0.0/8",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "::1/128",
    "fc00::/7",
    "fe80::/10",
)

# Auth endpoint throttles: requests/window, applied per IP and per normalized
# email/account (or token). Window units: s, m, h, d.
DEFAULT_AUTH_THROTTLE_RATES = {
    "login": "10/15m",
    "register": "5/h",
    "password_reset": "5/h",
    "reset_password": "10/15m",
    "verify_email": "20/15m",
    "verify_email_token": "20/15m",
    "verify_reset_token": "20/15m",
}

# Search-history selection tracking throttle: requests/window per identity and
# per IP. Window units: s, m, h, d.
DEFAULT_SEARCH_HISTORY_TRACK_THROTTLE_RATES = {
    "identity": "60/m",
    "ip": "300/m",
}

# Notification summary override throttle: requests/window per user.
DEFAULT_AI_OVERRIDE_THROTTLE_RATE = "5/h"

# Manual notification check throttle: requests/window per user.
DEFAULT_NOTIFICATION_CHECK_THROTTLE_RATE = "10/h"

# Worker greeting test endpoint throttle: requests/window per user.
DEFAULT_SAY_HI_THROTTLE_RATE = "20/h"

# Public SSE search stream throttle: requests/window per identity and per IP.
DEFAULT_SEARCH_STREAM_THROTTLE_RATES = {
    "identity": "30/m",
    "ip": "60/m",
}

# Public AFM/GEMI fetch-request throttle: requests/window per identity and IP.
DEFAULT_AFM_FETCH_THROTTLE_RATES = {
    "identity": "10/m",
    "ip": "30/m",
}
