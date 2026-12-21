# Generated for SMS.ir OTP login.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0007_reclassify_legacy_empty_homework"),
    ]

    operations = [
        migrations.CreateModel(
            name="SmsOtpChallenge",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("mobile", models.CharField(db_index=True, max_length=11)),
                ("code_hash", models.CharField(max_length=128)),
                ("session_key_hash", models.CharField(max_length=64)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("expires_at", models.DateTimeField(db_index=True)),
                ("attempts", models.PositiveSmallIntegerField(default=0)),
                ("consumed_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddIndex(
            model_name="smsotpchallenge",
            index=models.Index(fields=["mobile", "created_at"], name="core_smsotp_mobile_created_idx"),
        ),
        migrations.AddIndex(
            model_name="smsotpchallenge",
            index=models.Index(fields=["session_key_hash", "expires_at"], name="core_smsotp_session_exp_idx"),
        ),
    ]
