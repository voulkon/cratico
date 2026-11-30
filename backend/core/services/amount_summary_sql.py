"""Shared SQL for the amount-summary tables.

The backfill command, the validator, and the trigger migrations must agree on
the table names and on the D1 canonical amount expression. Keeping them here is
what prevents the bulk writer and the reconciliation query from drifting apart.

``EFFECTIVE_AMOUNT_SQL`` contains ``%%`` because it is interpolated by psycopg
when a params list is supplied. Execute it through a Django cursor with params;
if it is ever embedded in a statement without params, collapse ``%%`` to ``%``.
"""

DECISION_PARENT_TABLE = "core_decision"
RELATIONSHIP_PARENT_TABLE = "core_decisionentityrelationship"
AMOUNT_TABLE = "core_decisionamountfield"
DECISION_SUMMARY_TABLE = "core_decisionamountsummary"
RELATIONSHIP_SUMMARY_TABLE = "core_relationshipamountsummary"

# D1 canonical effective amount: verified-aware, KAE rows and invalid rows
# excluded. The stored summary total must equal this expression's result.
EFFECTIVE_AMOUNT_SQL = """
    SUM(
        CASE
            WHEN invalid_amount_reason IS NULL
             AND parent_key_path NOT LIKE 'amountWithKae%%'
            THEN COALESCE(verified_amount, amount, 0)
            ELSE 0
        END
    )
"""
