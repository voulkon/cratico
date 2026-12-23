DEFAULT_ANON_API_DAILY_LIMIT = 300

# Auth endpoint throttles: requests/window, applied per IP and per normalized
# email/account (or token). Window units: s, m, h, d.
DEFAULT_AUTH_THROTTLE_RATES = {
    "login": "10/15m",
    "register": "5/h",
    "password_reset": "5/h",
    "reset_password": "10/15m",
    "verify_email": "20/15m",
    "verify_reset_token": "20/15m",
}
