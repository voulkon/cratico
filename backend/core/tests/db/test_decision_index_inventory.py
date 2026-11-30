import importlib
import re
from collections import defaultdict

import pytest
from django.db import connection

from core.models import Decision

pytestmark = [pytest.mark.django_db, pytest.mark.requires_postgresql]

TABLE = "core_decision"

SINGLE_COLUMN_FIELDS = {
    "ada",
    "status",
    "organization",
    "publish_timestamp",
    "publish_date_day",
}

SINGLE_COLUMN_ACCESS_PATHS = {
    Decision._meta.get_field(field).column for field in SINGLE_COLUMN_FIELDS
}

# Django appends a six-character digest to Meta.indexes names.
META_INDEX_RE = re.compile(r"^core_decisi_[a-z0-9]+_[0-9a-zA-Z]{6}_idx$")

INDEX_DEF_RE = re.compile(
    r"^CREATE (?:UNIQUE )?INDEX \S+ ON \S+ USING (?P<method>\w+) "
    r"\((?P<columns>.*?)\)(?: WHERE (?P<predicate>.*))?$"
)

migration = importlib.import_module(
    "core.migrations.0112_remove_duplicate_decision_indexes"
)


def _index_definitions(table):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE schemaname = current_schema() AND tablename = %s",
            [table],
        )
        return cursor.fetchall()


def _parsed_indexes(table):
    parsed = {}
    for name, definition in _index_definitions(table):
        match = INDEX_DEF_RE.match(definition)
        assert match, f"Unparsed index definition for {name}: {definition}"
        parsed[name] = (
            match.group("method"),
            " ".join(match.group("columns").split()),
            " ".join((match.group("predicate") or "").split()),
        )
    return parsed


def test_duplicate_detection_requires_a_twin():
    indexes = {
        "core_decisi_status_aaaaaa_idx": ("btree", "status", ""),
        "core_decision_status_10e3701a": ("btree", "status", ""),
        "core_decisi_publish_bbbbbb_idx": ("btree", "publish_timestamp", ""),
        "core_decision_publish_timestamp_c2082d75": (
            "btree",
            "publish_timestamp",
            "",
        ),
        # A Meta-pattern name without any twin must survive.
        "core_decisi_orphan_cccccc_idx": ("btree", "orphan_column", ""),
    }

    dropped = migration._duplicate_meta_indexes(
        indexes, {"status", "publish_timestamp", "orphan_column"}
    )

    assert set(dropped) == {
        "core_decisi_status_aaaaaa_idx",
        "core_decisi_publish_bbbbbb_idx",
    }


def test_no_meta_index_remains_for_single_column_access_paths():
    for name, (method, columns, predicate) in _parsed_indexes(TABLE).items():
        if method != "btree" or predicate:
            continue
        if columns not in SINGLE_COLUMN_ACCESS_PATHS:
            continue
        assert not META_INDEX_RE.match(
            name
        ), f"{name} duplicates the implicit index on {columns}"


def test_single_column_access_paths_still_exist_once():
    indexes = _parsed_indexes(TABLE)
    plain_btree_columns = [
        columns
        for method, columns, predicate in indexes.values()
        if method == "btree" and not predicate
    ]
    for column in SINGLE_COLUMN_ACCESS_PATHS:
        assert plain_btree_columns.count(column) == 1, (
            f"Expected exactly one plain btree index on {column}, "
            f"found {plain_btree_columns.count(column)}"
        )


def test_meta_does_not_redeclare_single_column_indexes():
    declared = {tuple(index.fields) for index in Decision._meta.indexes}
    for field in SINGLE_COLUMN_FIELDS:
        assert (field,) not in declared


def test_no_index_definitions_duplicate_each_other():
    # Uniqueness is deliberately ignored: a unique index and a plain btree on
    # the same columns are still two index insertion costs per write. The
    # operator class stays in the comparison, so ``ada`` and its
    # ``varchar_pattern_ops`` sibling are distinct.
    groups = defaultdict(list)
    for name, definition in _parsed_indexes(TABLE).items():
        groups[definition].append(name)

    duplicates = {
        definition: names for definition, names in groups.items() if len(names) > 1
    }
    assert not duplicates, f"Duplicate index definitions on {TABLE}: {duplicates}"
