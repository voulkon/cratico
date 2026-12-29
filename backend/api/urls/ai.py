"""
AI-related URL patterns.
"""

from django.urls import path

# URL prefix for this module
PREFIX = "ai/"

from api.views.ai.ai_decisions import (
    estimate_one_liner,
    estimate_one_liners,
    get_analysis,
    get_decision_status,
    get_one_liners_status,
    request_amount_verification,
    request_extraction,
    request_one_liner,
    request_one_liners_bulk,
    request_summary,
)
from api.views.ai.ai_interactions import (
    interactions_detail,
    interactions_list,
    interactions_summary,
    interactions_system_report,
)
from api.views.ai.ai_pipelines import pipelines_detail, pipelines_list
from api.views.ai.ai_settings import (
    ai_settings,
    ai_settings_create,
    ai_settings_row,
    list_models,
    model_preference,
    sync_models,
    test_key,
)

urlpatterns = [
    # Settings
    path("settings/", ai_settings, name="ai_settings"),
    path("settings/test-key/", test_key, name="ai_test_key"),
    path("settings/rows/", ai_settings_create, name="ai_settings_create"),
    path("settings/rows/<int:pk>/", ai_settings_row, name="ai_settings_row"),
    # Models
    path("models/", list_models, name="ai_models_list"),
    # Model preference (independent of key)
    path("model-preference/", model_preference, name="ai_model_preference"),
    path("models/sync/", sync_models, name="ai_models_sync"),
    # Interactions
    path("interactions/", interactions_list, name="ai_interactions_list"),
    path("interactions/summary/", interactions_summary, name="ai_interactions_summary"),
    path("interactions/system-report/", interactions_system_report, name="ai_system_report"),
    path("interactions/<int:pk>/", interactions_detail, name="ai_interaction_detail"),
    # Pipelines
    path("pipelines/", pipelines_list, name="ai_pipelines_list"),
    path("pipelines/<int:pk>/", pipelines_detail, name="ai_pipeline_detail"),
    # Decision AI (extraction + summarization)
    # ``decision_ref`` is either the integer PK or the ΑΔΑ.
    path("decisions/<str:decision_ref>/extract/", request_extraction, name="ai_decision_extract"),
    path("decisions/<str:decision_ref>/summarize/", request_summary, name="ai_decision_summarize"),
    path("decisions/one-liner/bulk/", request_one_liners_bulk, name="ai_decision_one_liner_bulk"),
    path("decisions/one-liner/estimate/", estimate_one_liners, name="ai_decision_one_liner_estimate_bulk"),
    path("decisions/one-liner/status/", get_one_liners_status, name="ai_decision_one_liner_status_bulk"),
    path("decisions/<str:decision_ref>/one-liner/", request_one_liner, name="ai_decision_one_liner"),
    path(
        "decisions/<str:decision_ref>/one-liner/estimate/",
        estimate_one_liner,
        name="ai_decision_one_liner_estimate",
    ),
    path("decisions/<str:decision_ref>/status/", get_decision_status, name="ai_decision_status"),
    path("decisions/<str:decision_ref>/verify-amount/", request_amount_verification, name="ai_decision_verify_amount"),
    path("decisions/<str:decision_ref>/analysis/", get_analysis, name="ai_decision_analysis"),
]
