"""
Pipeline Orchestrator Settings.

Contains configuration for the DecisionPipelineOrchestrator and related settings.
"""

import os

# Import from base module for FRONTEND_HOSTNAMES and DEBUG
from .base import DEBUG, FRONTEND_HOSTNAMES

# ============================================================================
# Pipeline Orchestrator Settings
# ============================================================================

# Use DecisionPipelineOrchestrator as single source of truth
# When True: Disables legacy signals that auto-process documents/entities
# When False: Uses old signal-based approach (for backward compatibility)
USE_ORCHESTRATOR_MODE = (
    os.environ.get("USE_ORCHESTRATOR_MODE", "True").lower() == "true"
)

# Enable legacy signals for backward compatibility
# Only used when USE_ORCHESTRATOR_MODE=False
ENABLE_LEGACY_DOCUMENT_SIGNALS = not USE_ORCHESTRATOR_MODE

if USE_ORCHESTRATOR_MODE:

    # logger.debug("=" * 50,
    # "[TARGET] Orchestrator Mode ENABLED:",
    # "   - Legacy document processing signals DISABLED",
    # "   - Use run_decision_pipeline_task for processing",
    # "   - No automatic document/entity processing on save",
    # "=" * 50)
    ...

# ============================================================================
# Clerk Authentication Settings
# ============================================================================

# Note: Settings files load before Django apps are ready, so we cannot use
# the feature flag service here (it would try to access the database).
# Instead, we use environment variables directly. The feature flag service
# can still be used elsewhere in the application once Django is initialized.
USE_CLERK_AUTH = os.getenv("USE_CLERK_AUTH", "False").lower() == "true"

CLERK_SECRET_KEY = os.getenv("CLERK_SECRET_KEY")

# Publishable (browser) key for the same Clerk instance. Not a secret — it is
# embedded in every Clerk browser bundle anyway. The backend owns it so the
# frontend can receive it at runtime via /api/system/config/auth/ instead of
# relying on a build-time REACT_APP_* variable.
CLERK_PUBLISHABLE_KEY = os.getenv("CLERK_PUBLISHABLE_KEY", "")

# Raw value; validation/formatting happens lazily in api.utils.auth_methods so
# processes that never touch Clerk auth (shell, migrations, workers) don't pay
# for it and misconfiguration is reported with the exact reason when needed.
CLERK_JWT_PUBLIC_KEY = os.getenv("CLERK_JWT_PUBLIC_KEY") if USE_CLERK_AUTH else None

# Use the first frontend hostname, or localhost:3000 in debug
# Auto-derive from frontend domains
if FRONTEND_HOSTNAMES:
    default_clerk_audience = FRONTEND_HOSTNAMES[0]
else:
    default_clerk_audience = "localhost:3000" if DEBUG else "your-domain.com"

CLERK_JWT_AUDIENCE = os.getenv("CLERK_JWT_AUDIENCE", default_clerk_audience)
