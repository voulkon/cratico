"""Traffic classification for admin security and SOC views.

The admin SOC views group visitors into three buckets so the operator can
look at one audience at a time:

    malicious  Banned/flagged IPs, attackers, and suspicious patterns
    bot        Known crawlers (Googlebot, Bingbot, ...) and scanners
    user       Valid/logged-in users and normal human traffic

The classification works on aggregate rows already produced by the SQL
queries (``ip_summary_view`` and the SOC dashboard) so it needs no extra
per-IP queries.
"""

import re

# Case-insensitive user-agent tokens for common crawlers and scanners.
# Kept as a plain alternation so it works in both PostgreSQL (~*) and
# SQLite (Django's REGEXP shim) through ``user_agent__iregex``.
BOT_USER_AGENT_PATTERN = (
    r"googlebot|bingbot|duckduckbot|yandexbot|baiduspider|applebot|slurp|"
    r"crawler|spider|semrushbot|ahrefsbot|mj12bot|dotbot|petalbot|gptbot|"
    r"claudebot|ccbot|amazonbot|bytespider|facebookexternalhit|twitterbot|"
    r"linkedinbot|telegrambot|slackbot|discordbot|whatsapp|curl/|wget/|"
    r"python-requests|python-urllib|httpx|scrapy|headlesschrome|phantomjs|"
    r"playwright|puppeteer|bot/|bot "
)

BOT_USER_AGENT_RE = re.compile(BOT_USER_AGENT_PATTERN, re.IGNORECASE)

TRAFFIC_CATEGORIES = (
    (
        "malicious",
        "Malicious / spam",
        "Banned, flagged, or suspicious IPs",
    ),
    (
        "bot",
        "Bots / crawlers",
        "Search crawlers and scanning bots (Googlebot, Bingbot, ...)",
    ),
    (
        "user",
        "Valid users",
        "Logged-in users and normal human traffic",
    ),
)

TRAFFIC_CATEGORY_KEYS = tuple(key for key, _, _ in TRAFFIC_CATEGORIES)
TRAFFIC_CATEGORY_LABELS = {key: label for key, label, _ in TRAFFIC_CATEGORIES}
TRAFFIC_CATEGORY_DESCRIPTIONS = {
    key: description for key, _, description in TRAFFIC_CATEGORIES
}
TRAFFIC_CATEGORY_BADGES = {
    "malicious": "badge-attacker",
    "bot": "badge-scanner",
    "user": "badge-normal",
}


def is_bot_user_agent(user_agent):
    """Return True when the user agent matches a known bot/crawler token."""
    return bool(user_agent and BOT_USER_AGENT_RE.search(user_agent))


def classify_traffic(row):
    """Classify an aggregate visitor row into malicious, bot, or user.

    ``row`` is expected to carry the fields produced by the admin visitor
    queries: ``classification`` (attacker/scanner/suspicious/normal),
    ``ban_status`` (banned/flagged/none), ``logged_in_requests`` and
    ``bot_requests``.

    Precedence: malicious first (a banned bot is still malicious), then
    logged-in traffic, then bot user agents/scanners, then normal users.
    """
    if row.get("ban_status") in ("banned", "flagged"):
        return "malicious"
    if row.get("classification") in ("attacker", "suspicious"):
        return "malicious"
    if row.get("logged_in_requests", 0) > 0:
        return "user"
    if row.get("classification") == "scanner" or row.get("bot_requests", 0) > 0:
        return "bot"
    return "user"
