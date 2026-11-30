import re

from django.db import migrations
from django.db.migrations.operations.base import Operation

# Django appends a short digest to generated names (``..._5f4c75_idx``). The
# digest is an implementation detail, so match its shape rather than its value.
META_INDEX_RE = re.compile(r"^core_decisi_[a-z0-9]+_[0-9a-zA-Z]{6}_idx$")

INDEX_DEF_RE = re.compile(
    r"^CREATE (?:UNIQUE )?INDEX (?P<name>\S+) ON \S+ USING (?P<method>\w+) "
    r"\((?P<columns>.*?)\)(?: WHERE (?P<predicate>.*))?$"
)


def _normalize(expression):
    return " ".join((expression or "").split())


def _duplicates_implicit_index(model_state, index):
    if len(index.fields) != 1:
        return False
    field = model_state.get_field(index.fields[0])
    return field.unique or field.db_index


def _catalog_indexes(cursor, table):
    cursor.execute(
        "SELECT indexname, indexdef FROM pg_indexes "
        "WHERE schemaname = current_schema() AND tablename = %s",
        [table],
    )
    indexes = {}
    for name, definition in cursor.fetchall():
        match = INDEX_DEF_RE.match(definition)
        if match is None:
            continue
        indexes[name] = (
            match.group("method"),
            _normalize(match.group("columns")),
            _normalize(match.group("predicate")),
        )
    return indexes


def _duplicate_meta_indexes(indexes, columns):
    """Return Meta-pattern indexes with a non-Meta twin access path."""
    candidates = {
        name
        for name, (method, index_columns, predicate) in indexes.items()
        if META_INDEX_RE.match(name)
        and method == "btree"
        and not predicate
        and index_columns in columns
    }
    return [
        name
        for name in candidates
        if any(
            other != name
            and other not in candidates
            and indexes[other] == indexes[name]
            for other in indexes
        )
    ]


def _drop_indexes(django_connection, table, columns):
    if django_connection.vendor != "postgresql":
        return

    import psycopg2

    db = django_connection.settings_dict
    conn = psycopg2.connect(
        dbname=db["NAME"],
        user=db["USER"],
        password=db["PASSWORD"],
        host=db.get("HOST") or None,
        port=db.get("PORT") or None,
    )
    conn.autocommit = True
    try:
        with conn.cursor() as cursor:
            indexes = _catalog_indexes(cursor, table)
            for name in _duplicate_meta_indexes(indexes, columns):
                quoted = django_connection.ops.quote_name(name)
                cursor.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {quoted}")
    finally:
        conn.close()


class RemoveDuplicateDecisionIndexes(Operation):
    """Drop single-column Meta indexes that duplicate an implicit field index.

    The field's ``unique`` / ``db_index`` flags decide which Meta entries are
    redundant. ``DROP INDEX CONCURRENTLY`` cannot run inside a transaction, so
    the drop happens on a fresh autocommit connection instead of the
    migration's own.
    """

    atomic = False

    def __init__(self, model_name):
        self.model_name = model_name

    @property
    def model_name_lower(self):
        return self.model_name.lower()

    def state_forwards(self, app_label, state):
        model_state = state.models[app_label, self.model_name_lower]
        for index in list(model_state.options["indexes"]):
            if _duplicates_implicit_index(model_state, index):
                state.remove_index(app_label, self.model_name_lower, index.name)

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        model = from_state.apps.get_model(app_label, self.model_name)
        model_state = from_state.models[app_label, self.model_name_lower]
        columns = {
            model._meta.get_field(index.fields[0]).column
            for index in model_state.options["indexes"]
            if _duplicates_implicit_index(model_state, index)
        }
        _drop_indexes(schema_editor.connection, model._meta.db_table, columns)

    def database_backwards(self, app_label, schema_editor, from_state, to_state):
        connection = schema_editor.connection
        if connection.vendor != "postgresql":
            return

        model = to_state.apps.get_model(app_label, self.model_name)
        model_state = to_state.models[app_label, self.model_name_lower]
        with connection.cursor() as cursor:
            existing = set(_catalog_indexes(cursor, model._meta.db_table))

        for index in model_state.options["indexes"]:
            if (
                _duplicates_implicit_index(model_state, index)
                and index.name not in existing
            ):
                schema_editor.add_index(model, index)


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ("core", "0111_drop_discovery_indexes"),
    ]

    operations = [
        RemoveDuplicateDecisionIndexes(model_name="decision"),
    ]
