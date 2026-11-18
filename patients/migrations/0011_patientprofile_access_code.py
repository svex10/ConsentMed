import secrets

from django.db import migrations, models

import patients.models


def populate_patient_codes(apps, schema_editor):
    profile_model = apps.get_model("patients", "PatientProfile")
    for profile in profile_model.objects.filter(access_code__isnull=True).iterator():
        profile_model.objects.filter(pk=profile.pk).update(
            access_code=f"CM-{secrets.token_hex(16).upper()}",
        )


class Migration(migrations.Migration):
    dependencies = [
        ("patients", "0010_consentprofessional_phone_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="patientprofile",
            name="access_code",
            field=models.CharField(
                max_length=35, null=True, unique=True, verbose_name="Code patient privé",
            ),
        ),
        migrations.RunPython(populate_patient_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="patientprofile",
            name="access_code",
            field=models.CharField(
                default=patients.models.generate_patient_access_code,
                max_length=35,
                unique=True,
                verbose_name="Code patient privé",
                editable=False,
            ),
        ),
    ]
