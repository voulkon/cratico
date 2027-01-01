"""
Base Django settings.

Contains core settings like SECRET_KEY, DEBUG, ALLOWED_HOSTS, and other fundamental configurations.
"""

import os
from pathlib import Path
from urllib.parse import urlparse

from django.core.exceptions import ImproperlyConfigured

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent


# Quick-start development settings - unsuitable for production
# See https://docs.djangoproject.com/en/5.0/howto/deployment/checklist/

# SECURITY WARNING: keep the secret key used in production secret!
default_unsafe_secret_key = "django-insecure-_qy*f$4zd#u_)lt_v%2t*29g9f$rr0=u!-g=t#+6g+z0)u6zsi"  # nosec: B105 - Default key for development only, overridden in production

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG_ENV = os.getenv("DEBUG", "False")  # Get it as a string
DEBUG = DEBUG_ENV.lower() in ("true", "1", "t")  # Convert to boolean

# The test settings module imports this module first and flips DEBUG=True
# afterwards, so tests would otherwise look like a production boot here.
_running_test_settings = os.getenv("DJANGO_SETTINGS_MODULE", "").endswith(
    ("autodetect_test_settings", "test_settings", "pg_test_settings")
)

_secret_key_env = os.getenv("DJANGO_SECRET_KEY")
if not DEBUG and not _running_test_settings:
    if not _secret_key_env:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be set when DEBUG is false. "
            "Generate one with: openssl rand -hex 50"
        )
    if _secret_key_env == default_unsafe_secret_key:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must not use the committed development fallback "
            "when DEBUG is false."
        )

SECRET_KEY = _secret_key_env or default_unsafe_secret_key

# Anonymous (unauthenticated) per-IP daily API request limit applied by
# RateLimitMiddleware (backend/api/middleware/rate_limit.py).
from api.constants import DEFAULT_ANON_API_DAILY_LIMIT

ANON_API_DAILY_LIMIT = int(
    os.getenv("ANON_API_DAILY_LIMIT", str(DEFAULT_ANON_API_DAILY_LIMIT))
)

# When True, /api/system/config/auth/ includes a read-only "throttle" block
# (anon limit + live security thresholds) for the throttling/auto-ban E2E
# stacks. Keep OFF in production.
EXPOSE_E2E_OPERATIONAL_CONFIG = os.getenv(
    "EXPOSE_E2E_OPERATIONAL_CONFIG", "False"
).lower() in ("true", "1", "t")

# Stealth mode - requires authentication for all API endpoints
STEALTH_MODE = os.getenv("STEALTH_MODE", "False").lower() in ("true", "1", "t")

# Stealth allowlist - when enabled with STEALTH_MODE, only users in AllowedUser table can access
STEALTH_ALLOWLIST = os.getenv("STEALTH_ALLOWLIST", "False").lower() in (
    "true",
    "1",
    "t",
)


FRONTEND_DOMAINS: list[str] = os.getenv(
    "FRONTEND_DOMAINS", "http://localhost:3000"
).split(",")
# Importable from this module, but NOT exposed as settings.FRONTEND_DOMAINS_clean:
# Django only copies all-uppercase module attributes into the settings object.
FRONTEND_DOMAINS_clean: list[str] = [d.strip() for d in FRONTEND_DOMAINS]

if not FRONTEND_DOMAINS_clean and not DEBUG:
    raise ValueError("FRONTEND_DOMAINS must be set in production")
FRONTEND_HOSTNAMES = [
    urlparse(d).netloc for d in FRONTEND_DOMAINS_clean if urlparse(d).netloc
]

# Last-resort fallback origins used by core.services.frontend_url when no
# FRONTEND_DOMAINS are configured. Overridable via env for local workflows
# (e.g. FRONTEND_DEV_BASE=http://localhost when the frontend runs on port 80).
FRONTEND_DEV_BASE = os.getenv("FRONTEND_DEV_BASE", "http://localhost:3000")
FRONTEND_PROD_BASE = os.getenv("FRONTEND_PROD_BASE", "https://crati.co")

# Start with frontend hostnames
ALLOWED_HOSTS = FRONTEND_HOSTNAMES.copy()

# Add any additional hosts from environment
ALLOWED_HOSTS_ENV = os.getenv("ALLOWED_HOSTS")
if ALLOWED_HOSTS_ENV:
    ALLOWED_HOSTS.extend([host.strip() for host in ALLOWED_HOSTS_ENV.split(",")])

# If DEBUG is True, you might want to add common local hosts for convenience
if DEBUG:
    ALLOWED_HOSTS.extend(["localhost", "127.0.0.1"])

# Default primary key field type
# https://docs.djangoproject.com/en/5.0/ref/settings/#default-auto-field
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# WSGI application
WSGI_APPLICATION = "diavgeia_project.wsgi.application"

# Root URL configuration
ROOT_URLCONF = "diavgeia_project.urls"

# Let's document here which parts change:
INDEX_THE_OPENSEARCH = os.getenv("INDEX_THE_OPENSEARCH", "True").lower() == "true"
# If False:
#   the DecisionPipelineOrchestrator will skip indexing steps
#   the search api view will be omitting to ask opensearch
#   we need some task to be ensuring that all extracted documents will get indexed if we change this to True
HAVE_AFM_FETCH_JOB = os.getenv("HAVE_AFM_FETCH_JOB", "True").lower() == "true"
# If False:
#   the DecisionPipelineOrchestrator will skip registering afm tasks
#   the decisions api view(s) will be omitting to return afm data
#   we need some task to be ensuring that all companies extracted as Entities that DON'T have afm data will get it if we change this to True
#   on this critical is the mechanism that keeps the afm data ASKED updated (either found or not found)
EXTRACT_THE_DOCS_FROM_PDFS = (
    os.getenv("EXTRACT_THE_DOCS_FROM_PDFS", "True").lower() == "true"
)
# If False:
#   the DecisionPipelineOrchestrator will skip pdf text extraction steps
#   the decisions api view(s) will be omitting to return afm data
#   we need some task to be ensuring that all documents that DON'T have text extracted will start getting extracted (aka create the respective tasks)

TRANSMIT_TO_JAEGER = os.getenv("TRANSMIT_TO_JAEGER", "False").lower() == "true"
# If False:
#   OpenTelemetry/Jaeger tracing is disabled
#   No spans will be sent to Jaeger

ENABLE_SILK = os.getenv("ENABLE_SILK", "False").lower() in ("true", "1", "t")
# If True:
#   Silk profiling middleware and UI are enabled at /api/silk/
#   Off by default; enable only for local debugging.


def _silk_superuser_only(user):
    return bool(getattr(user, "is_superuser", False))


SILKY_AUTHENTICATION = True
SILKY_AUTHORISATION = True
SILKY_PERMISSIONS = _silk_superuser_only

LIGHT_WORKER = os.getenv("LIGHT_WORKER", "False").lower() == "true"
# If True:
#   Celery worker uses lightweight mode without PDF processing dependencies (Docling)
#   Only PyMuPDF extractor is available
#   Reduces Docker image size and memory footprint

RETRY_AFM_FETCHES_AFTER_NUMBER_OF_DAYS = int(
    os.getenv("RETRY_AFM_FETCHES_AFTER_NUMBER_OF_DAYS", "60")
)

# Import Job Queue Concurrency Control
# Maximum number of ImportJobs that can run simultaneously
# Set to 1 for sequential processing (prevents Redis/OpenSearch memory exhaustion)
# Set to higher values for parallel processing (requires more memory)
IMPORT_MAX_CONCURRENT_JOBS = int(os.getenv("IMPORT_MAX_CONCURRENT_JOBS", "1"))

# RabbitMQ consumer_timeout from docker/rabbitmq-config/rabbitmq.conf (seconds).
# Every acks_late Celery task must declare a hard task_time_limit below this,
# otherwise RabbitMQ closes the channel (PRECONDITION_FAILED 406) and kills the
# consumer silently.
CONSUMER_TIMEOUT_SECONDS = int(os.getenv("CONSUMER_TIMEOUT_SECONDS", "1800"))

# AI summary ceiling: at most this many AI-summarised notification batches per
# subscription per calendar day (Europe/Athens).  Further batches are still
# created and emailed, without a summary (ai_summary_status = SKIPPED).
# Post-import verification/notifications can create one batch per hour; prod
# runs at ~0.7 batches/subscription/day, so 2 keeps the AI bill near today's.
NOTIFICATION_AI_SUMMARIES_PER_SUBSCRIPTION_PER_DAY = int(
    os.getenv("NOTIFICATION_AI_SUMMARIES_PER_SUBSCRIPTION_PER_DAY", "2")
)

# Cache-aware allowance: at most this many *uncached* decisions per
# subscription per calendar day may require a provider call.  Decisions
# already present in the shared one-liner cache cost nothing and are not
# counted, so a mostly-cached batch is allowed even when this is exhausted.
NOTIFICATION_AI_NEW_DECISIONS_PER_SUBSCRIPTION_PER_DAY = int(
    os.getenv("NOTIFICATION_AI_NEW_DECISIONS_PER_SUBSCRIPTION_PER_DAY", "25")
)

# Notification email size caps.  The email is a teaser: long digests clip in
# Gmail and make browsers sluggish, so each subscription section renders only
# the first items and the footer links to the in-app period page for the rest.
NOTIFICATION_EMAIL_MAX_ITEMS_PER_SECTION = int(
    os.getenv("NOTIFICATION_EMAIL_MAX_ITEMS_PER_SECTION", "5")
)
NOTIFICATION_EMAIL_MAX_SECTIONS = int(
    os.getenv("NOTIFICATION_EMAIL_MAX_SECTIONS", "10")
)
