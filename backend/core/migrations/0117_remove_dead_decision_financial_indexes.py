from django.contrib.postgres.operations import RemoveIndexConcurrently
from django.db import migrations


class Migration(migrations.Migration):
    """Drop three financial indexes with no query-path readers.

    ``pg_stat_user_indexes`` on the dev database shows lifetime scans of
    0 / 1 / 0 for ``(amount, issue_date)``, ``(financial_year,
    organization_id)`` and ``(issue_date_month, amount)`` against a table
    whose primary key alone records 25M scans, so the zeroes are real and not
    a reset window. ``financial_year`` is never filtered or sorted, and the
    amounts used by the month aggregates come from the amount tables, not
    ``core_decision.amount``.

    Drops run concurrently: unlinking an index does not scan or rewrite the
    table, and concurrent drops avoid the ``ACCESS EXCLUSIVE`` lock a plain
    ``DROP INDEX`` would take on ``core_decision``.
    """

    atomic = False

    dependencies = [
        ("core", "0116_amount_sync_trigger"),
    ]

    operations = [
        RemoveIndexConcurrently(
            model_name="decision",
            name="core_decisi_amount_581d2b_idx",
        ),
        RemoveIndexConcurrently(
            model_name="decision",
            name="core_decisi_financi_fc7582_idx",
        ),
        RemoveIndexConcurrently(
            model_name="decision",
            name="core_decisi_issue_d_93d05a_idx",
        ),
    ]
