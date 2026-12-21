from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('qsub', '0094_packetization_entry_quarter_quotas'),
    ]

    operations = [
        migrations.AddField(
            model_name='writer',
            name='email_unconfirmed',
            field=models.BooleanField(default=False),
        ),
    ]
