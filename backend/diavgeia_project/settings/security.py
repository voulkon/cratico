"""
Security settings.

Contains CORS, CSP, and cookie security configurations.
"""

import os

from corsheaders.defaults import default_headers

from api.constants import DEFAULT_TRUSTED_PROXY_CIDRS

# Import from base module for FRONTEND_DOMAINS_clean and DEBUG
from .base import DEBUG, FRONTEND_DOMAINS_clean

# Explicit SSL flag — decoupled from DEBUG so you can run with
# DEBUG=False locally (to test production-like behaviour) without
# accidentally enabling HTTPS redirects.
ENABLE_SSL = os.getenv("ENABLE_SSL", "False").lower() == "true"

# Comma-separated CIDRs of reverse proxies whose forwarding headers are
# trusted by api.utils.ip.get_client_ip. Cloudflare edge ranges are always
# trusted for CF-Connecting-IP / True-Client-IP. Keep in sync with
# nginx/snippets/real-ip.conf.
TRUSTED_PROXY_CIDRS = [
    cidr.strip()
    for cidr in (
        os.getenv("TRUSTED_PROXY_CIDRS") or ",".join(DEFAULT_TRUSTED_PROXY_CIDRS)
    ).split(",")
    if cidr.strip()
]

#####CORS Settings#####

CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = FRONTEND_DOMAINS_clean
CORS_ALLOW_HEADERS = (*default_headers, "x-auth-mode")

# CSRF
CSRF_TRUSTED_ORIGINS = FRONTEND_DOMAINS_clean

# Important: Allow CORS headers for rate limiting responses
CORS_EXPOSE_HEADERS = [
    "X-RateLimit-Limit",
    "X-RateLimit-Remaining",
    "X-RateLimit-Reset",
]

#####CORS Settings#####

# Clerk loads its browser bundle and API from per-instance hosts
# (<instance>.clerk.accounts.dev or a custom clerk.<domain>).
CLERK_CSP_SOURCES = [
    "'self'",
    "https://api.clerk.com",
    "https://*.clerk.accounts.dev",
    "https://*.clerk.com",
    "https://clerk-telemetry.com",
    *FRONTEND_DOMAINS_clean,
]

# Admin dashboards still use inline scripts/handlers and CDN bundles, so
# Django's own CSP cannot drop 'unsafe-inline'; the SPA CSP is enforced by
# nginx (nginx/snippets/frontend-csp.conf) with no inline scripts.
ADMIN_CSP_CDN_SOURCES = [
    "https://cdn.jsdelivr.net",
    "https://cdnjs.cloudflare.com",
    "https://code.jquery.com",
    "https://unpkg.com",
]

#####Content Security Policy#####
CONTENT_SECURITY_POLICY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        "script-src": ["'self'", "'unsafe-inline'", *ADMIN_CSP_CDN_SOURCES],
        "style-src": ["'self'", "'unsafe-inline'", *ADMIN_CSP_CDN_SOURCES],
        "img-src": ["'self'", "data:", "https://img.clerk.com"],
        "font-src": ["'self'", "data:"],
        "connect-src": CLERK_CSP_SOURCES,
        "frame-src": [
            "'self'",
            "https://accounts.clerk.dev",
            "https://*.clerk.accounts.dev",
        ],
        "worker-src": ["'self'", "blob:"],
        "object-src": ["'none'"],
        "base-uri": ["'self'"],
        "form-action": ["'self'"],
        "frame-ancestors": ["'self'"],
    }
}
#####Content Security Policy#####


#####Cookies#####
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

if ENABLE_SSL:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
#####Cookies#####
