"""Admin SOC operations dashboard.

Shows the current security state in one page and lets a superuser ban,
unban, or extend forensic observation for an IP. Raw visitors are grouped
into three traffic classes (malicious/spam, bots/crawlers, valid users) so
the page stays readable instead of listing every IP in a sidebar.
"""

import ipaddress
from datetime import datetime, time, timedelta

from admin_custom.admin_classes.analytics import EndpointAccessLogAdmin
from admin_custom.decorators import require_superuser
from admin_custom.security_traffic import (
    BOT_USER_AGENT_PATTERN,
    TRAFFIC_CATEGORIES,
    TRAFFIC_CATEGORY_KEYS,
    classify_traffic,
)
from api.models import EndpointAccessLog, FlaggedIP
from api.services.security_service import security_service
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count, Max, Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from loguru import logger

_RECENT_FLAGGED_LIMIT = 25
_TOP_IPS_LIMIT = 10
_TRAFFIC_TOP_LIMIT = 8


def _normalize_ip(value):
    try:
        return str(ipaddress.ip_address((value or "").strip()))
    except ValueError:
        return None


def _safe_call(label, callback, default):
    try:
        return callback()
    except Exception as exc:
        logger.error(f"Security dashboard: {label} failed: {exc}")
        return default


@staff_member_required
def security_operations_view(request):
    if request.method == "POST":
        return _handle_action(request)
    return _render_dashboard(request)


def _handle_action(request):
    require_superuser(request)

    action = request.POST.get("action", "")
    ip = _normalize_ip(request.POST.get("ip"))
    if not ip:
        messages.error(request, "Enter a valid IPv4 or IPv6 address.")
        return redirect("admin:security_operations")

    actor = request.user.get_username()

    if action == "ban":
        reason = request.POST.get("reason") or FlaggedIP.FlagReason.MANUAL
        valid_reasons = {choice[0] for choice in FlaggedIP.FlagReason.choices}
        if reason not in valid_reasons:
            reason = FlaggedIP.FlagReason.MANUAL
        duration_raw = (request.POST.get("duration_hours") or "").strip()
        duration_hours = None
        if duration_raw:
            try:
                duration_hours = int(duration_raw)
                if duration_hours < 0:
                    raise ValueError
            except ValueError:
                messages.error(
                    request, "Duration must be a whole number of hours (0 = permanent)."
                )
                return redirect("admin:security_operations")
        security_service.ban_ip(ip, reason, duration_hours=duration_hours)
        logger.warning(
            f"Security admin action: ban ip={ip} reason={reason} actor={actor}"
        )
        messages.success(request, f"Banned {ip} (reason={reason}).")

    elif action == "unban":
        security_service.unban_ip(ip)
        logger.warning(f"Security admin action: unban ip={ip} actor={actor}")
        messages.success(request, f"Unbanned {ip}.")

    elif action == "extend_forensics":
        security_service._flag_for_forensics(ip)
        logger.warning(f"Security admin action: extend_forensics ip={ip} actor={actor}")
        messages.success(request, f"Extended forensic observation for {ip}.")

    else:
        messages.error(request, "Unknown action.")

    return redirect("admin:security_operations")


def _render_dashboard(request):
    from core.services.feature_flag_service import feature_flags

    now = timezone.now()
    since_24h = now - timedelta(hours=24)

    banned_rows = _banned_ip_rows()
    velocity_rows = _top_ip_rows(
        _safe_call(
            "top velocity IPs",
            lambda: security_service.get_top_velocity_ips(limit=_TOP_IPS_LIMIT),
            [],
        )
    )
    strike_rows = _top_ip_rows(
        _safe_call(
            "top strike IPs",
            lambda: security_service.get_top_strike_ips(limit=_TOP_IPS_LIMIT),
            [],
        )
    )

    recent_flagged = list(
        EndpointAccessLog.objects.filter(is_flagged=True)
        .select_related("user")
        .order_by("-timestamp")[:_RECENT_FLAGGED_LIMIT]
    )

    counts_24h = EndpointAccessLog.objects.filter(timestamp__gte=since_24h).aggregate(
        total=Count("id"),
        client_errors=Count("id", filter=Q(status_code__gte=400, status_code__lt=500)),
        server_errors=Count("id", filter=Q(status_code__gte=500)),
        flagged=Count("id", filter=Q(is_flagged=True)),
    )

    feature_state = {
        "SECURITY_MONITORING_ENABLED": feature_flags.is_enabled(
            "SECURITY_MONITORING_ENABLED"
        ),
        "SECURITY_AUTO_BAN_ENABLED": feature_flags.is_enabled(
            "SECURITY_AUTO_BAN_ENABLED"
        ),
        "SECURITY_FORENSIC_LOGGING_ENABLED": feature_flags.is_enabled(
            "SECURITY_FORENSIC_LOGGING_ENABLED"
        ),
    }

    thresholds = {
        "velocity": feature_flags.get_value("SECURITY_VELOCITY_THRESHOLD", 300),
        "strikes": feature_flags.get_value("SECURITY_STRIKE_THRESHOLD", 5),
        "scan": feature_flags.get_value("SECURITY_SCAN_THRESHOLD", 80),
        "errors": feature_flags.get_value("SECURITY_ERROR_THRESHOLD", 60),
        "ban_duration_hours": feature_flags.get_value(
            "SECURITY_BAN_DURATION_HOURS", 24
        ),
    }

    traffic_categories = _safe_call(
        "traffic breakdown", lambda: _traffic_breakdown(timezone.localdate()), []
    )

    from admin_custom.sites import admin_site

    context = {
        **admin_site.each_context(request),
        "title": "Security Operations",
        "banned_rows": banned_rows,
        "velocity_rows": velocity_rows,
        "strike_rows": strike_rows,
        "recent_flagged": recent_flagged,
        "counts_24h": counts_24h,
        "feature_state": feature_state,
        "thresholds": thresholds,
        "traffic_categories": traffic_categories,
        "reason_choices": FlaggedIP.FlagReason.choices,
        "links": {
            "operations": reverse("admin:security_operations"),
            "ip_summary": reverse("admin:endpointaccesslog_ip_summary"),
            "endpoint_summary": reverse("admin:endpointaccesslog_endpoint_summary"),
            "flagged_ips": reverse("admin:api_flaggedip_changelist"),
            "access_logs": reverse("admin:api_endpointaccesslog_changelist"),
        },
    }
    return render(request, "admin/security_operations.html", context)


def _banned_ip_rows():
    banned_raw = _safe_call("banned IPs", lambda: security_service.get_banned_ips(), [])
    ips = [ip for ip, _ in banned_raw]
    flags = FlaggedIP.objects.in_bulk(ips, field_name="ip_address")
    rows = []
    for ip, expiry in banned_raw:
        flag = flags.get(ip)
        rows.append(
            {
                "ip": ip,
                "expiry": expiry,
                "reason": flag.reason if flag else "",
                "strikes": flag.strike_count if flag else 0,
                "is_active": flag.is_active if flag else True,
                "notes": flag.notes if flag else "",
                "detail_url": reverse("admin:endpointaccesslog_ip_detail")
                + "?"
                + urlencode({"ip": ip}),
            }
        )
    return rows


def _top_ip_rows(rows):
    return [
        {
            "ip": ip,
            "count": count,
            "detail_url": reverse("admin:endpointaccesslog_ip_detail")
            + "?"
            + urlencode({"ip": ip}),
        }
        for ip, count in rows
    ]


def _traffic_breakdown(day):
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(day, time.min), tz)
    end = start + timedelta(days=1)
    logs = EndpointAccessLog.objects.filter(timestamp__gte=start, timestamp__lt=end)
    suspicious_q = EndpointAccessLogAdmin._suspicious_q()

    rows = list(
        logs.values("ip_address")
        .annotate(
            request_count=Count("id"),
            unique_endpoints=Count("endpoint", distinct=True),
            error_count=Count(
                "id",
                filter=Q(status_code__gte=400) | Q(status_code__isnull=True),
            ),
            notfound_count=Count("id", filter=Q(status_code=404)),
            suspicious_hits=Count("id", filter=suspicious_q),
            suspicious_endpoints=Count("endpoint", distinct=True, filter=suspicious_q),
            logged_in_requests=Count("id", filter=Q(user__isnull=False)),
            bot_requests=Count(
                "id", filter=Q(user_agent__iregex=BOT_USER_AGENT_PATTERN)
            ),
            last_seen=Max("timestamp"),
        )
        .annotate(
            error_ratio=EndpointAccessLogAdmin._ratio("error_count"),
            notfound_ratio=EndpointAccessLogAdmin._ratio("notfound_count"),
        )
    )

    flags = FlaggedIP.objects.in_bulk(
        [row["ip_address"] for row in rows], field_name="ip_address"
    )
    buckets = {
        key: {
            "key": key,
            "label": label,
            "description": description,
            "ip_count": 0,
            "request_count": 0,
            "top": [],
        }
        for key, label, description in TRAFFIC_CATEGORIES
    }

    for row in rows:
        ip = row["ip_address"]
        flag = flags.get(ip)
        row["classification"] = EndpointAccessLogAdmin._classify_ip(
            {
                **row,
                "error_rate": round((row["error_ratio"] or 0) * 100, 1),
                "notfound_rate": round((row["notfound_ratio"] or 0) * 100, 1),
            }
        )
        row["ban_status"] = (
            ("banned" if flag.is_active else "flagged") if flag else "none"
        )
        category = classify_traffic(row)
        if category not in TRAFFIC_CATEGORY_KEYS:
            category = "user"
        bucket = buckets[category]
        bucket["ip_count"] += 1
        bucket["request_count"] += row["request_count"]
        row["traffic_category"] = category
        row["detail_url"] = (
            reverse("admin:endpointaccesslog_ip_detail") + "?" + urlencode({"ip": ip})
        )
        bucket["top"].append(row)

    categories = []
    for key, label, description in TRAFFIC_CATEGORIES:
        bucket = buckets[key]
        bucket["top"].sort(
            key=lambda r: (r.get("suspicious_hits", 0), r["request_count"]),
            reverse=True,
        )
        bucket["top"] = bucket["top"][:_TRAFFIC_TOP_LIMIT]
        bucket["visitors_url"] = (
            reverse("admin:endpointaccesslog_ip_summary")
            + "?"
            + urlencode({"category": key})
        )
        bucket["logs_url"] = (
            reverse("admin:api_endpointaccesslog_changelist")
            + "?"
            + urlencode({"traffic_class": key})
        )
        categories.append(bucket)
    return categories
