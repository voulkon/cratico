"""Tests for the read-only ``profile_counterpart_attempts`` command."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command

from conftest import (
    AFMEntityFactory,
    DecisionFactory,
    DecisionTypeFactory,
    DocumentExtractionFactory,
    OrganizationFactory,
)
from core.management.commands.profile_counterpart_attempts import (
    OUTPUT_COLUMNS,
    text_cross_tab_key,
)
from core.models.counterpart_recovery import CounterpartRecoveryAttempt
from core.models.document_analysis import (
    TextProcessResolution,
    TextProcessRun,
    TextSpan,
)
from core.models.entities import AFMEntity

pytestmark = pytest.mark.django_db

ORG_VAT = "090064864"
CANDIDATE_A = "998701519"
CANDIDATE_B = "899972873"


def _org(vat=ORG_VAT, uid=None):
    kwargs = {"vat_number": vat}
    if uid is not None:
        kwargs["uid"] = uid
    return OrganizationFactory(**kwargs)


def _attempt(decision, **kwargs):
    defaults = {
        "method": "REGEX_OCR",
        "status": "NO_TEXT",
    }
    defaults.update(kwargs)
    return CounterpartRecoveryAttempt.objects.create(decision=decision, **defaults)


def _run(tmp_path, *args, name="profile.json"):
    path = tmp_path / name
    call_command(
        "profile_counterpart_attempts",
        *args,
        "--json",
        str(path),
        stdout=StringIO(),
    )
    return json.loads(path.read_text())


def _filled_text(prefix: str, length: int) -> str:
    if len(prefix) >= length:
        return prefix[:length]
    return prefix + ("α" * (length - len(prefix)))


def test_counts_rows_and_distinct_decisions(tmp_path):
    org = _org(uid="org-count")
    d1 = DecisionFactory(organization=org, ada="ADA-COUNT-1")
    d2 = DecisionFactory(organization=org, ada="ADA-COUNT-2")

    _attempt(d1, evidence={"run_signature": "sig-1"})
    _attempt(d1, evidence={"run_signature": "sig-1"})
    _attempt(d2, evidence={"run_signature": "sig-2"})

    payload = _run(tmp_path)
    totals = payload["totals"]

    assert totals["attempt_rows"] == 3
    assert totals["distinct_decisions"] == 2
    assert totals["rows_per_decision_histogram"]["1"] == 1
    assert totals["rows_per_decision_histogram"]["2-5"] == 1
    assert totals["duplicate_run_signature_groups"] == 1
    assert totals["duplicate_run_signature_extra_rows"] == 1


def test_groups_by_status_method_reason(tmp_path):
    org = _org(uid="org-groups")
    d1 = DecisionFactory(organization=org, ada="ADA-GRP-1")
    d2 = DecisionFactory(organization=org, ada="ADA-GRP-2")
    d3 = DecisionFactory(organization=org, ada="ADA-GRP-3")

    _attempt(
        d1,
        status="APPLIED",
        method="AI_TEXT",
        evidence={"reason": "already_recovered"},
        error_message="  one   message ",
    )
    _attempt(
        d2,
        status="FAILED",
        method="REGEX_OCR",
        evidence={"reason": "no_usable_text"},
        error_message="one message",
    )
    _attempt(d3, status="FAILED", method="REGEX_OCR", evidence={})

    outcomes = _run(tmp_path)["outcomes"]

    assert outcomes["by_status"] == {"FAILED": 2, "APPLIED": 1}
    assert outcomes["by_method"] == {"REGEX_OCR": 2, "AI_TEXT": 1}
    assert outcomes["by_reason"]["no_usable_text"] == 1
    assert outcomes["by_reason"]["already_recovered"] == 1
    assert outcomes["by_reason"]["<none>"] == 1
    assert outcomes["top_error_messages"]["one message"] == 2
    assert outcomes["top_error_messages"]["<none>"] == 1


def test_candidate_signal_and_score_buckets(tmp_path):
    org = _org(uid="org-cand")
    decision = DecisionFactory(organization=org, ada="ADA-CAND")
    _attempt(
        decision,
        status="NEEDS_REVIEW",
        candidate_afms=[
            {
                "afm": "099370337",
                "score": 0.4,
                "signals": ["near_amount"],
            }
        ],
        span_text="99.370.337,00",
    )

    payload = _run(tmp_path)
    candidates = payload["candidates"]

    assert candidates["near_amount_only_candidates"] == 1
    assert candidates["near_amount_only_top"] == 1
    assert candidates["candidate_afm_matches_amount"] == 1
    assert candidates["score_buckets"]["<=0.4"] == 1
    assert candidates["top_signal_sets"]["near_amount"] == 1
    assert candidates["candidate_count_buckets"]["1"] == 1
    assert payload["outcomes"]["needs_review_with_candidates"] == 1
    assert payload["outcomes"]["needs_review_without_candidates"] == 0


def test_no_text_cross_tab_separates_readable_and_empty(tmp_path):
    org = _org(uid="org-text")
    d_empty = DecisionFactory(organization=org, ada="ADA-TXT-EMPTY")
    d_readable = DecisionFactory(organization=org, ada="ADA-TXT-READ")
    d_org = DecisionFactory(organization=org, ada="ADA-TXT-ORG")

    e_empty = DocumentExtractionFactory(
        decision=d_empty,
        extraction_status="COMPLETED",
        raw_text="",
        page_count=1,
    )
    e_readable = DocumentExtractionFactory(
        decision=d_readable,
        extraction_status="COMPLETED",
        raw_text=_filled_text("", 2000),
        page_count=1,
    )
    org_text = _filled_text(f"Η σύμβαση αφορά ΑΦΜ {ORG_VAT} ", 100)
    e_org = DocumentExtractionFactory(
        decision=d_org,
        extraction_status="COMPLETED",
        raw_text=org_text,
        page_count=1,
    )

    for decision, extraction in (
        (d_empty, e_empty),
        (d_readable, e_readable),
        (d_org, e_org),
    ):
        _attempt(
            decision,
            extraction=extraction,
            status="NEEDS_REVIEW",
            evidence={"reason": "no_usable_text"},
        )

    text = _run(tmp_path)["text"]

    empty_cell = text_cross_tab_key("no_usable_text", "COMPLETED", "0", False, False)
    readable_cell = text_cross_tab_key(
        "no_usable_text",
        "COMPLETED",
        "1001-5000",
        False,
        False,
    )
    org_cell = text_cross_tab_key("no_usable_text", "COMPLETED", "50-200", False, True)

    assert text["cross_tab"][empty_cell] == 1
    assert text["cross_tab"][readable_cell] == 1
    assert text["cross_tab"][org_cell] == 1
    assert text["considered_rows"] == 3
    assert text["only_org_afm"]["True"] == 1
    assert text["has_non_org_afm"]["False"] == 3
    assert text["text_has_greek"]["True"] == 2
    assert text["text_has_greek"]["False"] == 1


def test_decision_type_and_role_counts(tmp_path):
    org = _org(uid="org-types")
    decision_type = DecisionTypeFactory(uid="Δ-TYPE-1", label="Απόφαση Ανάθεσης")
    decision = DecisionFactory(
        organization=org,
        decision_type=decision_type,
        ada="ADA-TYPES",
        amount=Decimal("500.00"),
    )
    _attempt(
        decision,
        status="NEEDS_REVIEW",
        original_role="grantee",
        original_parent_key_path="sponsor[0]",
    )
    _attempt(
        decision,
        status="APPLIED",
        original_role="grantor",
        original_parent_key_path="sponsor[1]",
    )

    types = _run(tmp_path)["types"]

    first = types["by_decision_type"][0]
    assert first["uid"] == "Δ-TYPE-1"
    assert first["label"] == "Απόφαση Ανάθεσης"
    assert first["count"] == 2
    needs_review = types["by_decision_type_needs_review"][0]
    assert needs_review["uid"] == "Δ-TYPE-1"
    assert needs_review["count"] == 1
    assert types["by_original_role"]["grantee"] == 1
    assert types["by_original_role"]["grantor"] == 1
    assert types["by_original_parent_key_path"]["sponsor[0]"] == 1
    assert types["by_organization_uid"]["org-types"] == 2
    assert types["decision_amount_buckets"]["100-1000"] == 2


def test_template_anchor_detection(tmp_path):
    org = _org(uid="org-template")
    d_hit = DecisionFactory(organization=org, ada="ADA-TPL-HIT")
    d_miss = DecisionFactory(organization=org, ada="ADA-TPL-MISS")
    e_hit = DocumentExtractionFactory(
        decision=d_hit,
        raw_text="ΚΩΔΙΚΟΣ ΕΡΓΟΥ --> 2026ΕΠ06770020\nΤΙΤΛΟΣ ΕΡΓΟΥ: --> Έργο",
    )
    e_miss = DocumentExtractionFactory(
        decision=d_miss,
        raw_text="Κανονικό κείμενο χωρίς άγκυρες προτύπου.",
    )
    _attempt(d_hit, extraction=e_hit)
    _attempt(d_miss, extraction=e_miss)

    payload = _run(tmp_path)
    rows = {row["ada"]: row for row in payload["rows"]}

    assert rows["ADA-TPL-HIT"]["template_hit"] is True
    assert set(rows["ADA-TPL-HIT"]["template_keys"]) == {
        "ΚΩΔΙΚΟΣ ΕΡΓΟΥ",
        "ΤΙΤΛΟΣ ΕΡΓΟΥ",
    }
    assert rows["ADA-TPL-MISS"]["template_hit"] is False
    assert rows["ADA-TPL-MISS"]["template_keys"] == []
    assert payload["template"]["hit"] == 1
    assert payload["template"]["miss"] == 1
    assert payload["template"]["by_status"]["NO_TEXT"] == {"hit": 1, "miss": 1}


def test_candidate_eq_org_and_eq_original_counters(tmp_path):
    org = _org(uid="org-self")
    decision = DecisionFactory(organization=org, ada="ADA-SELF")
    _attempt(
        decision,
        status="NEEDS_REVIEW",
        original_afm=ORG_VAT,
        candidate_afms=[
            {"afm": ORG_VAT, "score": 0.7, "signals": ["near_afm_keyword"]}
        ],
    )

    match = _run(tmp_path)["self_match"]

    assert match["candidate_eq_org"] == 1
    assert match["candidate_self_match"] == 1
    assert match["candidate_eq_original"] == 1


def test_filters_by_status_date_every_and_limit(tmp_path):
    org = _org(uid="org-filter")
    decisions = [
        DecisionFactory(organization=org, ada=f"ADA-FLT-{index}") for index in range(4)
    ]
    attempts = [
        _attempt(decisions[0], status="APPLIED", method="REGEX_OCR"),
        _attempt(decisions[1], status="NEEDS_REVIEW", method="REGEX_OCR"),
        _attempt(decisions[2], status="APPLIED", method="AI_TEXT"),
        _attempt(decisions[3], status="APPLIED", method="REGEX_OCR"),
    ]

    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for index, attempt in enumerate(attempts):
        CounterpartRecoveryAttempt.objects.filter(pk=attempt.pk).update(
            created_at=base + timedelta(days=index)
        )

    by_status = _run(
        tmp_path,
        "--status",
        "APPLIED",
        "--status",
        "NEEDS_REVIEW",
        name="status.json",
    )
    assert len(by_status["rows"]) == 4

    applied = _run(tmp_path, "--status", "APPLIED", name="applied.json")
    assert {row["attempt_id"] for row in applied["rows"]} == {
        attempts[0].id,
        attempts[2].id,
        attempts[3].id,
    }

    by_method = _run(tmp_path, "--method", "AI_TEXT", name="method.json")
    assert [row["attempt_id"] for row in by_method["rows"]] == [attempts[2].id]

    by_date = _run(
        tmp_path,
        "--since",
        (base + timedelta(days=2)).isoformat(),
        "--until",
        (base + timedelta(days=3)).isoformat(),
        name="date.json",
    )
    assert [row["attempt_id"] for row in by_date["rows"]] == [
        attempts[2].id,
        attempts[3].id,
    ]

    sampled = _run(tmp_path, "--every", "2", name="every.json")
    expected = {attempt.id for attempt in attempts if attempt.id % 2 == 0}
    assert {row["attempt_id"] for row in sampled["rows"]} == expected

    limited = _run(tmp_path, "--limit", "2", name="limit.json")
    assert [row["attempt_id"] for row in limited["rows"]] == [
        attempts[0].id,
        attempts[1].id,
    ]


def test_since_id_cursor_pages_without_duplicates(tmp_path):
    org = _org(uid="org-cursor")
    decision = DecisionFactory(organization=org, ada="ADA-CURSOR")
    attempts = [_attempt(decision) for _ in range(5)]
    expected_ids = [attempt.id for attempt in attempts]

    collected = []
    cursor = None
    page = 0
    while True:
        page += 1
        args = ["--limit", "2"]
        if cursor is not None:
            args.extend(["--since-id", str(cursor)])
        payload = _run(tmp_path, *args, name=f"page-{page}.json")
        ids = [row["attempt_id"] for row in payload["rows"]]
        if not ids:
            break
        collected.extend(ids)
        cursor = ids[-1]

    assert collected == expected_ids
    assert len(collected) == len(set(collected))


def test_csv_and_json_outputs(tmp_path):
    org = _org(uid="org-output")
    decision = DecisionFactory(organization=org, ada="ADA-OUTPUT")
    extraction = DocumentExtractionFactory(
        decision=decision,
        raw_text="ΚΩΔΙΚΟΣ ΕΡΓΟΥ --> X",
    )
    _attempt(
        decision,
        extraction=extraction,
        status="NEEDS_REVIEW",
        candidate_afms=[{"afm": CANDIDATE_A, "score": 0.9, "signals": ["near_amount"]}],
    )

    csv_path = tmp_path / "profile.csv"
    json_path = tmp_path / "profile.json"
    call_command(
        "profile_counterpart_attempts",
        "--csv",
        str(csv_path),
        "--json",
        str(json_path),
        stdout=StringIO(),
    )

    lines = csv_path.read_text().strip().splitlines()
    assert lines[0].split(",") == list(OUTPUT_COLUMNS)
    assert len(lines) == 2

    payload = json.loads(json_path.read_text())
    for key in (
        "totals",
        "outcomes",
        "candidates",
        "self_match",
        "text",
        "types",
        "template",
        "rows",
    ):
        assert key in payload
    assert set(payload["rows"][0]) == set(OUTPUT_COLUMNS)
    assert payload["rows"][0]["attempt_id"] is not None


def test_sections_filter_json_output(tmp_path):
    org = _org(uid="org-section")
    decision = DecisionFactory(organization=org, ada="ADA-SECTION")
    _attempt(decision)

    payload = _run(tmp_path, "--section", "summary,text", name="section.json")

    assert "totals" in payload
    assert "outcomes" in payload
    assert "text" in payload
    assert "candidates" not in payload
    assert "types" not in payload
    assert "rows" in payload


def test_command_is_read_only(tmp_path, monkeypatch):
    import core.tasks.tasks_decision_ai as tasks_decision_ai

    org = _org(uid="org-readonly")
    decision = DecisionFactory(organization=org, ada="ADA-READONLY")
    extraction = DocumentExtractionFactory(
        decision=decision,
        raw_text=f"Η σύμβαση αφορά ΑΦΜ {CANDIDATE_A} και ποσό 1.000,00.",
    )
    AFMEntityFactory(afm=CANDIDATE_A)
    _attempt(
        decision,
        extraction=extraction,
        status="NEEDS_REVIEW",
        candidate_afms=[
            {"afm": CANDIDATE_A, "score": 0.9, "signals": ["near_afm_keyword"]}
        ],
    )

    def boom(*_args, **_kwargs):
        raise AssertionError("extract_decision_text must never be called")

    monkeypatch.setattr(tasks_decision_ai, "extract_decision_text", boom)

    def snapshot():
        return {
            "attempts": CounterpartRecoveryAttempt.objects.count(),
            "runs": TextProcessRun.objects.count(),
            "spans": TextSpan.objects.count(),
            "resolutions": TextProcessResolution.objects.count(),
            "entities": AFMEntity.objects.count(),
        }

    before = snapshot()
    payload = _run(tmp_path)
    after = snapshot()

    assert before == after
    assert payload["totals"]["attempt_rows"] == 1


def test_handles_missing_extraction_and_missing_org(tmp_path):
    decision = DecisionFactory(
        organization=None, decision_type=None, ada="ADA-MISSING", amount=None
    )
    _attempt(decision, status="NO_CANDIDATE", evidence={"reason": "no_candidate_afm"})

    payload = _run(tmp_path)
    row = payload["rows"][0]

    assert row["extraction_id"] is None
    assert row["extraction_status"] is None
    assert row["text_len"] is None
    assert row["ocr_applied"] is None
    assert row["scanned"] is None
    assert row["org_afm"] is None
    assert row["decision_type_uid"] is None
    assert row["decision_type_label"] is None
    assert row["amount"] is None
    assert row["candidate_count"] == 0
    assert payload["text"]["by_extraction_status"] == {"no_extraction": 1}
    assert payload["types"]["decision_amount_buckets"]["null"] == 1
