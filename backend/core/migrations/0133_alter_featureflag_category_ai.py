from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0132_counterpart_recovery_job_chain"),
    ]

    operations = [
        migrations.AlterField(
            model_name="featureflag",
            name="category",
            field=models.CharField(
                choices=[
                    ("authentication", "Authentication & Access"),
                    ("ai", "AI Spend Controls"),
                    ("data_indexing", "Data Indexing"),
                    ("data_extraction", "Data Extraction"),
                    ("data_enrichment", "Data Enrichment"),
                    ("data_ingestion", "Data Ingestion"),
                    ("api", "API Features"),
                    ("frontend", "Frontend Features"),
                    ("system", "System Features"),
                ],
                default="system",
                help_text="Category for organizing flags",
                max_length=50,
            ),
        ),
    ]
