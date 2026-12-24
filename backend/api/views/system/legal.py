from django.core.cache import cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from api.redis_keys import LEGAL_DOCS_CACHE_NS, LEGAL_DOCS_CACHE_TTL, get_legal_docs_cache_key
from core.models import LegalDocument
from core.utils.default_legal_content import get_available_types


def invalidate_legal_document_cache() -> None:
    """Drop every cached legal-documents response (list + single documents)."""
    try:
        cache.delete_pattern(f"{LEGAL_DOCS_CACHE_NS}:*")
    except (AttributeError, NotImplementedError):
        cache_dict = getattr(cache, "_cache", None)
        if cache_dict is not None:
            for key in list(cache_dict.keys()):
                if LEGAL_DOCS_CACHE_NS in str(key):
                    del cache_dict[key]
    except Exception:
        pass


def _ensure_defaults_exist(language):
    """Create default legal documents for all known types if missing."""
    for doc_type in get_available_types():
        LegalDocument.get_or_create_default(doc_type, language)


def _serialize_document(doc):
    return {
        "type": doc.type,
        "title": doc.title,
        "language": doc.language,
        "content": doc.content,
        "updated_at": doc.updated_at,
    }


@api_view(["GET"])
@permission_classes([AllowAny])
def get_legal_documents(request):
    """
    Get legal page content as markdown.

    Query params:
        - language: 'en' or 'el' (default: 'en')
        - type: filter to a specific document slug (e.g. 'tos', 'privacy')

    Without ``type``, returns a list of all available documents (summary only,
    no full content).  With ``type``, returns the full single document.
    Unknown types are rejected with 400 so anonymous callers cannot create
    arbitrary LegalDocument rows.
    """
    language = request.query_params.get("language", "en")
    if language not in ["en", "el"]:
        language = "en"

    available_types = get_available_types()
    doc_type = (request.query_params.get("type") or "").strip()
    if doc_type and doc_type not in available_types:
        return Response(
            {
                "error": "Unknown legal document type.",
                "available_types": available_types,
            },
            status=400,
        )

    cache_key = get_legal_docs_cache_key(language, doc_type)
    cached = cache.get(cache_key)
    if cached is not None:
        return Response(cached)

    # Ensure default documents exist for this language
    _ensure_defaults_exist(language)

    if doc_type:
        doc = LegalDocument.get_or_create_default(doc_type, language)
        data = _serialize_document(doc)
        cache.set(cache_key, data, timeout=LEGAL_DOCS_CACHE_TTL)
        return Response(data)

    # Return list of all documents (summary only — no content).
    # Exclude legacy rows that have an empty type (from before the type/title migration).
    docs = (
        LegalDocument.objects.filter(language=language)
        .exclude(type="")
        .order_by("type")
    )
    data = [
        {
            "type": doc.type,
            "title": doc.title,
            "updated_at": doc.updated_at,
        }
        for doc in docs
    ]
    cache.set(cache_key, data, timeout=LEGAL_DOCS_CACHE_TTL)
    return Response(data)
