from django.db import migrations


def seed_reporting_years(apps, schema_editor):
    year_model = apps.get_model("core", "Year")
    for year in (2024, 2025, 2026, 2027):
        year_model.objects.using(schema_editor.connection.alias).get_or_create(value=year)


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(seed_reporting_years, migrations.RunPython.noop)]
