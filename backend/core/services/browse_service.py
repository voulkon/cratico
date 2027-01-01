"""
Browse Service

Provides alphabetical browsing of entities (organizations, signers, units,
companies, company persons, and AFM entities).

Uses BROWSABLE_ENTITIES from core.constants.search_service as the single
source of truth for which entities are browsable.

Single-type queries use the Django ORM with functional indexes.
The "all" type uses a SQL UNION ALL query so that pagination and sorting
happen at the database level (avoids loading every row into Python).
"""

from typing import Any, Dict, List, Optional

from api.redis_keys import BROWSE_AVAILABLE_LETTERS_PREFIX, BROWSE_CACHE_TIMEOUT
from core.constants.search_service import (
    BROWSABLE_ENTITIES,
    BrowsableEntityConfig,
    ENTITY_AFM_ENTITY,
    ENTITY_COMPANY,
    ENTITY_COMPANY_PERSON,
    ENTITY_ORGANIZATION,
    ENTITY_SIGNER,
    ENTITY_UNIT,
    SearchMethod,
)
from core.models.companies import Company, CompanyPerson
from core.models.entities import AFMEntity
from core.models.organizations import Organization, Signer, Unit
from core.services.feature_flag_service import feature_flags
from core.services.search_service import SearchService
from django.core.cache import cache
from django.db import connection
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When


# Mapping from BROWSABLE_ENTITIES key → Django model class.
# All models from POSTGRES_FTS_MODELS that also appear in BROWSABLE_ENTITIES
# must have an entry here.
_ENTITY_MODEL_MAP = {
    ENTITY_ORGANIZATION: Organization,
    ENTITY_UNIT: Unit,
    ENTITY_SIGNER: Signer,
    ENTITY_COMPANY: Company,
    ENTITY_COMPANY_PERSON: CompanyPerson,
    ENTITY_AFM_ENTITY: AFMEntity,
}


class BrowseService:
    """Service for alphabetical browsing of entities."""

    def __init__(self):
        self._search_service = SearchService()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def browse_entities(
        self,
        entity_type: str = "all",
        letter: Optional[str] = None,
        query: Optional[str] = None,
        sort: str = "asc",
        offset: int = 0,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """
        Return paginated alphabetical entity listings.

        Args:
            entity_type: One of BROWSABLE_ENTITY_TYPES ('all', 'organization', ...).
            letter: First-letter filter (Greek Α-Ω or Latin A-Z). None = all letters.
            query: Free-text substring filter (e.g. "ΚΑΠΟΔΙΣΤΡΙΑΚΟ" matches "ΕΘΝΙΚΟ & ΚΑΠΟΔΙΣΤΡΙΑΚΟ ΠΑΝΕΠΙΣΤΗΜΙΟ ΑΘΗΝΩΝ").
                   Applied on top of letter filtering. Case-insensitive.
            sort: 'asc' or 'desc'.
            offset: Pagination offset.
            limit: Page size (capped at 200).

        Returns:
            {
                "results": [...],
                "has_more": bool,
                "total_count": int,
                "available_letters": [...],
            }
        """
        limit = min(limit, 200)

        # Validate entity_type
        if entity_type not in BROWSABLE_ENTITIES and entity_type != "all":
            raise ValueError(
                f"Invalid entity_type '{entity_type}'. "
                f"Valid types: {list(BROWSABLE_ENTITIES.keys()) + ['all']}"
            )

        # ----------------------------------------------------------
        # Single entity type: straightforward ORM query
        # ----------------------------------------------------------
        if entity_type != "all":
            qs = self._build_browse_queryset(entity_type, letter, query, sort)
            total_count = qs.count()
            page = qs[offset : offset + limit + 1]  # fetch one extra
            has_more = len(page) > limit
            results = [
                self._serialize_result(entity_type, obj)
                for obj in page[:limit]
            ]
            available_letters = self._get_available_letters(entity_type)

            return {
                "results": results,
                "has_more": has_more,
                "total_count": total_count,
                "available_letters": available_letters,
            }

        # ----------------------------------------------------------
        # "all" — UNION ALL across every browsable entity type.
        # Pagination and sorting happen in SQL to avoid loading
        # every row into Python.
        # ----------------------------------------------------------
        union_sql, params = self._build_union_query(letter, query, sort)
        direction = "DESC" if sort == "desc" else "ASC"

        with connection.cursor() as cursor:
            # Total count across all types
            cursor.execute(
                f"SELECT COUNT(*) FROM ({union_sql}) AS merged", params
            )
            total_count = cursor.fetchone()[0]

            # Fetch one extra row to determine has_more.
            # Rows without a sort key (e.g. unnamed signers) always sort last,
            # in both directions. type/id break ties for stable pagination.
            cursor.execute(
                f"SELECT id, text, type, sort_key FROM ({union_sql}) AS merged "
                f"ORDER BY (sort_key IS NULL OR sort_key = '') ASC, "
                f"sort_key {direction}, type ASC, id ASC LIMIT %s OFFSET %s",
                [*params, limit + 1, offset],
            )
            rows = cursor.fetchall()

        has_more = len(rows) > limit
        results = [
            {
                "id": row[0],
                "text": row[1] or "",
                "type": row[2],
                "sort_key": row[3] or "",
            }
            for row in rows[:limit]
        ]

        available_letters = self._get_available_letters("all")

        return {
            "results": results,
            "has_more": has_more,
            "total_count": total_count,
            "available_letters": available_letters,
        }

    # ------------------------------------------------------------------
    # Queryset building (single-type path)
    # ------------------------------------------------------------------

    def _build_browse_queryset(
        self, entity_key: str, letter: Optional[str],
        query: Optional[str], sort: str
    ) -> QuerySet:
        """Build a filtered, ordered queryset for a single entity type."""
        config = BROWSABLE_ENTITIES[entity_key]
        model = self._get_model(entity_key)

        qs = model.objects.all()

        # Companies: exclude rows without an AFM (id_field is "afm" and the
        # frontend navigates to /entity/afm/<afm>, so empty AFM is useless).
        if entity_key == ENTITY_COMPANY:
            qs = qs.exclude(afm__isnull=True).exclude(afm="")

        # --- Free-text filter ---
        # Routes through SearchService: FTS when configured and query is long
        # enough, otherwise falls back to ILIKE substring matching.
        if query and query.strip():
            q_term = query.strip()
            requested_method = feature_flags.get_value(
                "ENTITY_SEARCH_METHOD", SearchMethod.DEFAULT
            )
            method = self._search_service._get_validated_search_method(requested_method)

            # OpenSearch entity search is not yet implemented in SearchService
            # either — its _search_*_opensearch methods all fall back to FTS.
            # Follow the same pattern here.
            use_fts = method in (
                SearchMethod.POSTGRES_FTS,
                SearchMethod.OPENSEARCH,
            ) and not SearchService._is_query_too_short_for_fts(q_term)

            if use_fts:
                fts_q = SearchService._build_prefix_search_query(q_term)
                qs = qs.filter(search_vector=fts_q)
            else:
                pattern = f"%{q_term}%"
                if entity_key == ENTITY_COMPANY:
                    qs = qs.extra(
                        where=[
                            "(co_name_el ILIKE %s OR co_names_en::text ILIKE %s)"
                        ],
                        params=[pattern, pattern],
                    )
                elif entity_key == ENTITY_AFM_ENTITY:
                    qs = qs.extra(
                        where=[
                            "COALESCE(NULLIF(name, ''), 'AFM ' || afm) ILIKE %s"
                        ],
                        params=[pattern],
                    )
                else:
                    clauses = [
                        f"{field} ILIKE %s" for field in config.display_fields
                    ]
                    qs = qs.extra(
                        where=["(" + " OR ".join(clauses) + ")"],
                        params=[pattern] * len(clauses),
                    )

        # --- Letter filter ---
        # Uses functional index on UPPER(immutable_unaccent(LEFT(field, 1))).
        # immutable_unaccent() collapses accented Greek (Ά→Α, Ί→Ι) so letter=Α
        # matches both "Αθήνα" and "Άργος". The IMMUTABLE wrapper is required
        # because raw unaccent() is only STABLE and cannot be indexed.
        if letter and len(letter) == 1:
            letter_field = config.letter_field
            upper_letter = letter.upper()

            if entity_key == ENTITY_COMPANY:
                # Greek name first letter OR English name first letter.
                # Both conditions are OR-ed so a company discoverable only via
                # its English name is still returned.
                qs = qs.extra(
                    where=[
                        f"UPPER(immutable_unaccent(LEFT({letter_field}, 1))) = UPPER(immutable_unaccent(%s))"
                        f" OR EXISTS ("
                        f"  SELECT 1 FROM jsonb_array_elements_text(co_names_en) elem"
                        f"  WHERE UPPER(LEFT(elem, 1)) = UPPER(%s))"
                    ],
                    params=[upper_letter, upper_letter],
                )
            else:
                if entity_key == ENTITY_AFM_ENTITY:
                    letter_field = (
                        f"COALESCE(NULLIF({letter_field}, ''), 'AFM ' || afm)"
                    )
                qs = qs.extra(
                    where=[
                        f"UPPER(immutable_unaccent(LEFT({letter_field}, 1))) = UPPER(immutable_unaccent(%s))"
                    ],
                    params=[upper_letter],
                )

        # Sorting
        # Rows whose sort fields are all empty (e.g. unnamed signers) sort
        # last, in both directions.
        empty_filter = Q()
        for field in config.sort_fields:
            empty_filter |= Q(**{f"{field}__isnull": True}) | Q(**{field: ""})
        qs = qs.annotate(
            _empty=Case(
                When(empty_filter, then=Value(1)),
                default=Value(0),
                output_field=IntegerField(),
            )
        )
        sort_fields = list(config.sort_fields)
        if sort == "desc":
            sort_fields = [f"-{f}" for f in sort_fields]
        qs = qs.order_by("_empty", *sort_fields)

        return qs

    # ------------------------------------------------------------------
    # UNION query building ("all" path)
    # ------------------------------------------------------------------

    def _build_union_query(
        self, letter: Optional[str], query: Optional[str], sort: str
    ) -> tuple[str, list]:
        """
        Build a UNION ALL SQL query across all browsable entity types.

        Returns (sql, params) for the inner union (without ORDER BY / LIMIT).
        Each subquery selects: id, text, type, sort_key.

        The display text and sort key are built with array_to_string so that
        NULL / empty fields are skipped — matching the Python serialization
        in _serialize_result.
        """
        subqueries: List[str] = []
        params: list = []

        # Resolve method once — same logic as the single-type path.
        _requested = feature_flags.get_value("ENTITY_SEARCH_METHOD", SearchMethod.DEFAULT)
        _method = self._search_service._get_validated_search_method(_requested)
        union_use_fts = (
            query
            and query.strip()
            and _method in (SearchMethod.POSTGRES_FTS, SearchMethod.OPENSEARCH)
            and not SearchService._is_query_too_short_for_fts(query.strip())
        )

        for key in BROWSABLE_ENTITIES:
            config = BROWSABLE_ENTITIES[key]
            model = self._get_model(key)
            table = model._meta.db_table
            id_field = config.id_field
            display_fields = config.display_fields
            sort_fields = config.sort_fields
            type_label = config.type_label
            letter_field = config.letter_field

            # Display text: array_to_string skips NULL elements
            display_expr = "array_to_string(ARRAY[" + ", ".join(
                f"NULLIF({f}, '')" for f in display_fields
            ) + "], ', ')"

            # Sort key: lowercase, space-separated
            sort_expr = "array_to_string(ARRAY[" + ", ".join(
                f"LOWER(NULLIF({f}, ''))" for f in sort_fields
            ) + "], ' ')"

            if key == ENTITY_AFM_ENTITY:
                display_expr = (
                    f"COALESCE(NULLIF(name, ''), 'AFM ' || {id_field})"
                )
                sort_expr = (
                    f"COALESCE(LOWER(NULLIF(name, '')), "
                    f"'afm ' || LOWER({id_field}))"
                )

            where_clauses: List[str] = []

            # Free-text filter — method resolved once outside the loop (see above)
            if query and query.strip():
                q_term = query.strip()

                if union_use_fts:
                    words = q_term.strip().lower().split()
                    raw_tsquery = " & ".join(f"{w}:*" for w in words if w)
                    where_clauses.append("search_vector @@ to_tsquery('greek', %s)")
                    params.append(raw_tsquery)
                else:
                    if key == ENTITY_COMPANY:
                        prefix_clauses = [
                            "co_name_el ILIKE %s",
                            "co_names_en::text ILIKE %s",
                        ]
                    elif key == ENTITY_AFM_ENTITY:
                        prefix_clauses = [f"{display_expr} ILIKE %s"]
                    else:
                        prefix_clauses = [f"{f} ILIKE %s" for f in display_fields]
                    where_clauses.append("(" + " OR ".join(prefix_clauses) + ")")
                    params.extend([f"%{q_term}%"] * len(prefix_clauses))

            # Letter filter
            if letter and len(letter) == 1:
                upper_letter = letter.upper()
                if key == ENTITY_COMPANY:
                    where_clauses.append(
                        f"(UPPER(immutable_unaccent(LEFT({letter_field}, 1))) = UPPER(immutable_unaccent(%s))"
                        f" OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(co_names_en) elem"
                        f" WHERE UPPER(LEFT(elem, 1)) = UPPER(%s)))"
                    )
                    params.extend([upper_letter, upper_letter])
                else:
                    if key == ENTITY_AFM_ENTITY:
                        letter_field = (
                            f"COALESCE(NULLIF({letter_field}, ''), 'AFM ' || afm)"
                        )
                    where_clauses.append(
                        f"UPPER(immutable_unaccent(LEFT({letter_field}, 1))) = UPPER(immutable_unaccent(%s))"
                    )
                    params.append(upper_letter)

            # Companies: exclude null/empty AFM
            if key == ENTITY_COMPANY:
                where_clauses.append("afm IS NOT NULL AND afm != ''")

            where_sql = (
                " AND ".join(f"({c})" for c in where_clauses)
                if where_clauses
                else "TRUE"
            )

            subqueries.append(
                f"SELECT {id_field}::text AS id, {display_expr} AS text, "
                f"'{type_label}' AS type, {sort_expr} AS sort_key "
                f"FROM {table} WHERE {where_sql}"
            )

        union_sql = " UNION ALL ".join(subqueries)
        return union_sql, params

    # ------------------------------------------------------------------
    # Available letters
    # ------------------------------------------------------------------

    def _get_available_letters(self, entity_type: str) -> List[str]:
        """
        Return distinct first letters that actually have results.

        For entity_type="all", this is the union across all browsable types.
        Results are cached for 5 minutes.
        """
        cache_key = f"{BROWSE_AVAILABLE_LETTERS_PREFIX}{entity_type}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        keys = (
            list(BROWSABLE_ENTITIES.keys())
            if entity_type == "all"
            else [entity_type]
        )

        letters: set[str] = set()
        for key in keys:
            config = BROWSABLE_ENTITIES[key]
            model = self._get_model(key)
            letter_field = config.letter_field
            if key == ENTITY_AFM_ENTITY:
                letter_field = (
                    f"COALESCE(NULLIF({letter_field}, ''), 'AFM ' || afm)"
                )

            # Collect first letters from the primary letter field.
            # Uses immutable_unaccent() so Ά→Α, Ί→Ι etc. (matches the index).
            qs = (
                model.objects.extra(
                    select={"_fl": f"UPPER(immutable_unaccent(LEFT({letter_field}, 1)))"}
                )
                .values_list("_fl", flat=True)
                .distinct()
            )
            letters.update(l for l in qs if l)

            # Companies: also include first letters from English names
            if key == ENTITY_COMPANY:
                # Use raw SQL to extract first letters from co_names_en JSON array
                # This is much faster than iterating all company rows in Python
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT DISTINCT UPPER(LEFT(elem, 1))
                        FROM companies,
                             jsonb_array_elements_text(co_names_en) AS elem
                        WHERE co_names_en IS NOT NULL
                          AND jsonb_array_length(co_names_en) > 0
                          AND elem IS NOT NULL
                          AND LEFT(elem, 1) ~ '^[A-Za-z]'
                        """
                    )
                    for (ch,) in cursor.fetchall():
                        if ch:
                            letters.add(ch)

        result = sorted(letters)
        cache.set(cache_key, result, BROWSE_CACHE_TIMEOUT)
        return result

    # ------------------------------------------------------------------
    # Serialization (single-type path)
    # ------------------------------------------------------------------

    def _serialize_result(
        self, entity_key: str, instance: Any
    ) -> Dict[str, Any]:
        """Convert a model instance into the API response dict."""
        config = BROWSABLE_ENTITIES[entity_key]
        id_field = config.id_field
        display_fields = config.display_fields
        sort_fields = config.sort_fields
        type_label = config.type_label

        # Build display text from display_fields
        display_parts = []
        for f in display_fields:
            val = getattr(instance, f, None)
            if val:
                display_parts.append(str(val))
        if not display_parts and entity_key == ENTITY_AFM_ENTITY:
            display_parts.append(f"AFM {getattr(instance, id_field, '')}")
        display_text = ", ".join(display_parts) if display_parts else ""

        # Build sort key from sort_fields (without direction prefix)
        sort_parts = []
        for f in sort_fields:
            val = getattr(instance, f, None)
            if val:
                sort_parts.append(str(val).lower())
        if not sort_parts and entity_key == ENTITY_AFM_ENTITY:
            sort_parts.append(f"afm {getattr(instance, id_field, '')}".lower())
        sort_key = " ".join(sort_parts) if sort_parts else ""

        return {
            "id": str(getattr(instance, id_field, "")),
            "text": display_text,
            "type": type_label,
            "sort_key": sort_key,
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _get_model(entity_key: str):
        """Resolve a BROWSABLE_ENTITIES key to a Django model class."""
        if entity_key not in _ENTITY_MODEL_MAP:
            raise KeyError(
                f"Unknown entity key '{entity_key}'. "
                f"Known keys: {list(_ENTITY_MODEL_MAP.keys())}"
            )
        return _ENTITY_MODEL_MAP[entity_key]
