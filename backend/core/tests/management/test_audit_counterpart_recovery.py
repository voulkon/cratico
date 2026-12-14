"""Tests for the read-only ``audit_counterpart_recovery`` census command.

The command must classify the repairable pool and the structured-answer gate
without writing attempts, text-process rows or entities.  The real dry-run
scorer is exercised only through ``--score-sample`` and must stay read-only.
"""

import json
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from conftest import (
    AFMEntityFactory,
    DecisionEntityRelationshipFactory,
    DecisionFactory,
    DocumentExtractionFactory,
    OrganizationFactory,
)
from core.management.commands.audit_counterpart_recovery import (
    STAGE_COMPLETED_SHORT,
    STAGE_EXTRACTION_FAILED,
    STAGE_IN_FLIGHT,
    STAGE_NO_EXTRACTION,
    STAGE_SCORABLE,
    STAGE_VISION_OR_CORRUPT,
)
from core.models.counterpart_recovery import CounterpartRecoveryAttempt
from core.models.decisions import Attachment
from core.models.document_analysis import TextProcessRun, TextSpan
from core.models.entities import AFMEntity
from core.services.counterpart_recovery_service import CounterpartRecoveryService

pytestmark = pytest.mark.django_db

ORG_VAT = "090064864"
ORG_VAT_PREFIX = "09000980"
CANDIDATE_A = "998701519"
CANDIDATE_B = "899972873"


# ----------------------------------------------------------------------
# Fixture helpers
# ----------------------------------------------------------------------


def _org(vat=ORG_VAT, uid=None):
    kwargs = {"vat_number": vat}
    if uid is not None:
        kwargs["uid"] = uid
    return OrganizationFactory(**kwargs)


def _self_entity_afm(org):
    """A 9-digit counterpart AFM that is a self match for *org*."""
    if len(org.vat_number) == 9:
        return org.vat_number
    return org.vat_number + "2"


def _add_self_relationship(decision, afm, role="person", path="self[0]"):
    entity = AFMEntityFactory(afm=afm, name="Self")
    return DecisionEntityRelationshipFactory(
        decision=decision, entity=entity, role=role, parent_key_path=path
    )


def _self_decision(org, ada, *, role="person", self_afm=None, extra_json=None):
    decision = DecisionFactory(
        organization=org, ada=ada, extra_field_values_json=extra_json or {}
    )
    _add_self_relationship(decision, self_afm or _self_entity_afm(org), role=role)
    return decision


def _scorable_text(*afms):
    text = (
        "Η παρούσα απόφαση αφορά την ανάθεση προμήθειας σε εταιρεία. "
        "Η σύμβαση εγκρίθηκε από την αρμόδια επιτροπή και καταχωρήθηκε. "
    )
    for afm in afms:
        text += f"Ο ανάδοχος με ΑΦΜ {afm} θα παραδώσει το υλικό και θα πληρωθεί. "
    text += "Το συνολικό ποσό ανέρχεται σε 1.000,00 ευρώ με ΦΠΑ."
    return text


def _run(path: Path, *args):
    call_command(
        "audit_counterpart_recovery",
        *args,
        "--json",
        str(path),
        stdout=StringIO(),
    )
    return json.loads(Path(path).read_text())


def _row(payload, ada):
    return next(row for row in payload["decisions"] if row["ada"] == ada)


def _writes_snapshot():
    return {
        "attempts": CounterpartRecoveryAttempt.objects.count(),
        "runs": TextProcessRun.objects.count(),
        "spans": TextSpan.objects.count(),
        "entities": AFMEntity.objects.count(),
    }


# ----------------------------------------------------------------------
# Contract: stage names match the SQL funnel
# ----------------------------------------------------------------------


def test_stage_names_match_sql_funnel():
    assert (
        STAGE_NO_EXTRACTION,
        STAGE_EXTRACTION_FAILED,
        STAGE_IN_FLIGHT,
        STAGE_VISION_OR_CORRUPT,
        STAGE_COMPLETED_SHORT,
        STAGE_SCORABLE,
    ) == (
        "s1_no_extraction",
        "s2_extraction_failed",
        "s3_in_flight",
        "s4_vision_or_corrupt",
        "s5_completed_short",
        "s6_scorable",
    )


# ----------------------------------------------------------------------
# Mixed fixture: stages, OCR split, candidate distribution, no writes
# ----------------------------------------------------------------------


def test_mixed_fixture_stage_buckets_and_candidates(tmp_path):
    org = _org(uid="org-mixed")

    d_no_extraction = _self_decision(org, "ADA-MIX-NO")
    Attachment.objects.create(
        decision=d_no_extraction,
        attachment_id="att-1",
        filename="doc.pdf",
        mime_type="application/pdf",
        checksum="checksum-1",
    )

    d_failed = _self_decision(org, "ADA-MIX-FAILED")
    DocumentExtractionFactory(
        decision=d_failed, extraction_status="FAILED", raw_text=None
    )

    d_scanned = _self_decision(org, "ADA-MIX-SCANNED")
    DocumentExtractionFactory(
        decision=d_scanned,
        extraction_status="COMPLETED",
        raw_text="Σύντομο κείμενο.",
        is_scanned_document=True,
        ocr_applied=False,
        page_count=3,
    )

    d_exhausted = _self_decision(org, "ADA-MIX-EXH")
    DocumentExtractionFactory(
        decision=d_exhausted,
        extraction_status="COMPLETED",
        raw_text="Σύντομο κείμενο.",
        is_scanned_document=True,
        ocr_applied=True,
        page_count=4,
    )

    d_zero = _self_decision(org, "ADA-MIX-ZERO")
    DocumentExtractionFactory(
        decision=d_zero,
        extraction_status="COMPLETED",
        raw_text=_scorable_text(),
    )

    d_single = _self_decision(org, "ADA-MIX-SINGLE")
    DocumentExtractionFactory(
        decision=d_single,
        extraction_status="COMPLETED",
        raw_text=_scorable_text(CANDIDATE_A),
    )

    d_ambiguous = _self_decision(org, "ADA-MIX-AMB")
    DocumentExtractionFactory(
        decision=d_ambiguous,
        extraction_status="COMPLETED",
        raw_text=_scorable_text(CANDIDATE_A, CANDIDATE_B),
    )

    before = _writes_snapshot()
    payload = _run(tmp_path / "mixed.json", "--limit", "0")
    after = _writes_snapshot()

    assert before == after, "the audit command must be strictly read-only"

    summary = payload["summary"]
    assert summary["stages"] == {
        STAGE_NO_EXTRACTION: 1,
        STAGE_EXTRACTION_FAILED: 1,
        STAGE_IN_FLIGHT: 0,
        STAGE_VISION_OR_CORRUPT: 0,
        STAGE_COMPLETED_SHORT: 2,
        STAGE_SCORABLE: 3,
    }
    assert summary["ocr_split"] == {
        "pending_scanned": 1,
        "retry_not_scanned": 0,
        "exhausted": 1,
    }
    assert summary["candidates"] == {
        "no_candidate": 1,
        "single_candidate": 1,
        "ambiguous": 1,
    }

    assert _row(payload, "ADA-MIX-NO")["fetch_now"] is True
    assert _row(payload, "ADA-MIX-NO")["has_attachment"] is True
    assert _row(payload, "ADA-MIX-FAILED")["fetch_now"] is True
    assert _row(payload, "ADA-MIX-SCANNED")["ocr_split"] == "pending_scanned"
    assert _row(payload, "ADA-MIX-EXH")["ocr_split"] == "exhausted"
    assert _row(payload, "ADA-MIX-ZERO")["candidate_count"] == 0
    assert _row(payload, "ADA-MIX-SINGLE")["candidate_afms"] == [CANDIDATE_A]
    assert _row(payload, "ADA-MIX-SINGLE")["near_keyword"] is True
    assert _row(payload, "ADA-MIX-AMB")["candidate_count"] == 2


# ----------------------------------------------------------------------
# Gate 0
# ----------------------------------------------------------------------


def test_gate0_json_only_and_relationship_other(tmp_path):
    org = _org(uid="org-gate0")

    d_json = DecisionFactory(
        organization=org,
        ada="ADA-G0-JSON",
        extra_field_values_json={"sponsor": [{"afm": CANDIDATE_A}]},
    )
    _add_self_relationship(d_json, ORG_VAT)

    d_rel = DecisionFactory(organization=org, ada="ADA-G0-REL")
    _add_self_relationship(d_rel, ORG_VAT)
    DecisionEntityRelationshipFactory(
        decision=d_rel,
        entity=AFMEntityFactory(afm=CANDIDATE_B),
        role="sponsorAFMName",
        parent_key_path="sponsor[1]",
    )

    payload = _run(tmp_path / "gate0.json", "--limit", "0")

    json_row = _row(payload, "ADA-G0-JSON")
    assert json_row["structured_answer"] == "one"
    assert json_row["json_only_other"] == 1
    assert json_row["relationship_other"] == 0
    assert json_row["self_json_only"] is False

    rel_row = _row(payload, "ADA-G0-REL")
    assert rel_row["structured_answer"] == "one"
    assert rel_row["relationship_other"] == 1
    assert rel_row["json_only_other"] == 0

    gate0 = payload["summary"]["gate0"]
    assert gate0["structured_one"] == 2
    assert gate0["relationship_other"] == 1
    assert gate0["json_only_other"] == 1


def test_gate0_org_role_is_self_match_not_a_valid_other(tmp_path):
    org = _org(uid="org-orgrole")
    org_only = _self_decision(org, "ADA-G0-ORG-ONLY", role="org")
    mixed = _self_decision(org, "ADA-G0-ORG-MIX", role="person")
    _add_self_relationship(mixed, ORG_VAT, role="org", path="org[0]")

    payload = _run(tmp_path / "orgrole.json", "--limit", "0")

    reported = {row["decision_id"] for row in payload["decisions"]}
    assert mixed.id in reported
    assert org_only.id not in reported

    row = _row(payload, "ADA-G0-ORG-MIX")
    assert row["self_match_role"] == ["org", "person"]
    assert row["structured_answer"] == "none"
    assert row["relationship_other"] == 0
    assert row["json_only_other"] == 0
    assert payload["summary"]["gate0"]["self_match_roles"] == {
        "org": 1,
        "person": 1,
    }


# ----------------------------------------------------------------------
# Raw-JSON-only pass (self AFM with no relationship to repoint)
# ----------------------------------------------------------------------


def test_include_raw_json_only_counts_self_json_only_without_scoring(tmp_path):
    org = _org(vat=ORG_VAT_PREFIX, uid="org-rjo")

    raw_json_only = DecisionFactory(
        organization=org,
        ada="ADA-RJO-JSON",
        extra_field_values_json={"sponsor": [{"afm": "090009802"}]},
    )
    repairable = _self_decision(org, "ADA-RJO-REP")

    payload = _run(tmp_path / "rjo.json", "--limit", "0", "--include-raw-json-only")

    raw = payload["raw_json_only"]
    assert raw["evaluated"] == 2
    assert raw["self_decisions"] == 2
    assert raw["repairable"] == 1
    assert raw["self_json_only"] == 1

    reported_adas = {row["ada"] for row in payload["decisions"]}
    assert reported_adas == {"ADA-RJO-REP"}
    assert raw_json_only.ada not in reported_adas
    assert repairable.ada in reported_adas


# ----------------------------------------------------------------------
# Cursor and filters
# ----------------------------------------------------------------------


def test_since_id_cursor_resumes_without_gaps_or_duplicates(tmp_path):
    org = _org(uid="org-cursor")
    decisions = [_self_decision(org, f"ADA-CURSOR-{index}") for index in range(5)]
    expected = sorted(decision.id for decision in decisions)

    first = _run(tmp_path / "page1.json", "--limit", "2")
    second = _run(
        tmp_path / "page2.json",
        "--limit",
        "2",
        "--since-id",
        str(first["decisions"][-1]["decision_id"]),
    )
    third = _run(
        tmp_path / "page3.json",
        "--limit",
        "2",
        "--since-id",
        str(second["decisions"][-1]["decision_id"]),
    )

    seen = [
        row["decision_id"]
        for page in (first, second, third)
        for row in page["decisions"]
    ]
    assert seen == expected


def test_every_is_deterministic(tmp_path):
    org = _org(uid="org-every")
    decisions = [_self_decision(org, f"ADA-EVERY-{index}") for index in range(6)]
    expected = sorted(decision.id for decision in decisions if decision.id % 2 == 0)

    first = _run(tmp_path / "every1.json", "--every", "2", "--limit", "0")
    second = _run(tmp_path / "every2.json", "--every", "2", "--limit", "0")

    assert [row["decision_id"] for row in first["decisions"]] == expected
    assert [row["decision_id"] for row in second["decisions"]] == expected


def test_limit_offset_org_uid_and_imported_since_restrict_the_set(tmp_path):
    org_a = _org(uid="org-filter-a")
    org_b = _org(uid="org-filter-b")
    decisions_a = [_self_decision(org_a, f"ADA-FILTER-A-{index}") for index in range(3)]
    _self_decision(org_b, "ADA-FILTER-B-0")
    _self_decision(org_b, "ADA-FILTER-B-1")

    by_org = _run(tmp_path / "org.json", "--limit", "0", "--org-uid", "org-filter-a")
    assert sorted(row["decision_id"] for row in by_org["decisions"]) == sorted(
        decision.id for decision in decisions_a
    )

    limited = _run(tmp_path / "limit.json", "--limit", "2")
    assert len(limited["decisions"]) == 2

    offset = _run(tmp_path / "offset.json", "--limit", "0", "--offset", "1")
    assert len(offset["decisions"]) == 4

    future = _run(tmp_path / "future.json", "--imported-since", "2999-01-01")
    assert future["decisions"] == []


def test_unknown_org_uid_raises_command_error(tmp_path):
    _org(vat=ORG_VAT, uid="org-known")

    with pytest.raises(CommandError, match="not found"):
        _run(tmp_path / "badorg.json", "--org-uid", ORG_VAT)


# ----------------------------------------------------------------------
# Score sample and the read-only / no-OCR invariants
# ----------------------------------------------------------------------


def test_score_sample_runs_real_dry_run_only_n_times(tmp_path, monkeypatch):
    org = _org(uid="org-score")
    for index, afm in enumerate((None, CANDIDATE_A, CANDIDATE_A)):
        decision = _self_decision(org, f"ADA-SCORE-{index}")
        DocumentExtractionFactory(
            decision=decision,
            extraction_status="COMPLETED",
            raw_text=_scorable_text(afm) if afm else _scorable_text(),
        )

    calls = []
    original = CounterpartRecoveryService.recover_decision

    def spy(self, decision, **kwargs):
        calls.append((decision.id, kwargs))
        return original(self, decision, **kwargs)

    monkeypatch.setattr(CounterpartRecoveryService, "recover_decision", spy)

    before = _writes_snapshot()
    payload = _run(tmp_path / "score.json", "--limit", "0", "--score-sample", "2")
    after = _writes_snapshot()

    assert len(calls) == 2
    for _, kwargs in calls:
        assert kwargs["dry_run"] is True
        assert kwargs["allow_ocr"] is False
        assert kwargs["force"] is True
    assert before == after

    sample = payload["score_sample"]
    assert sample["evaluated"] == 2
    assert sum(sample["statuses"].values()) == 2
    assert sample["wall_seconds"] is not None
    scored_rows = [row for row in payload["decisions"] if row["status"] is not None]
    assert len(scored_rows) == 2


def test_extract_decision_text_is_never_called(tmp_path, monkeypatch):
    import core.tasks.tasks_decision_ai as tasks_decision_ai

    org = _org(uid="org-noextract")
    decision = _self_decision(org, "ADA-NOEXTRACT")
    DocumentExtractionFactory(
        decision=decision,
        extraction_status="COMPLETED",
        raw_text=_scorable_text(CANDIDATE_A),
    )

    def boom(*_args, **_kwargs):
        raise AssertionError("extract_decision_text must never be called")

    monkeypatch.setattr(tasks_decision_ai, "extract_decision_text", boom)

    payload = _run(tmp_path / "noextract.json", "--limit", "0", "--score-sample", "1")
    assert payload["self_decisions"] == 1


# ----------------------------------------------------------------------
# CSV export
# ----------------------------------------------------------------------


def test_csv_export_writes_one_row_per_decision(tmp_path):
    org = _org(uid="org-csv")
    _self_decision(org, "ADA-CSV")

    csv_path = tmp_path / "audit.csv"
    call_command(
        "audit_counterpart_recovery",
        "--limit",
        "0",
        "--csv",
        str(csv_path),
        stdout=StringIO(),
    )

    lines = csv_path.read_text().strip().splitlines()
    assert lines[0].split(",")[0] == "decision_id"
    assert len(lines) == 2
    assert "ADA-CSV" in lines[1]
