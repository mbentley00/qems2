from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('qsub', '0096_delete_spam_accounts'),
    ]

    operations = [
        migrations.AddField(
            model_name='questionset',
            name='note_templates',
            field=models.TextField(blank=True, default=(
                'Description acceptable.\n'
                'Two answers required.\n'
                'Specific term required.\n'
                'Original-language term required.\n'
                'English translation acceptable.\n'
                'Full name required.\n'
                'Creator and title required.\n'
                'Pencil and paper ready.\n'
                'Note to moderator: Read the answerline carefully.\n'
                'Note to moderator: Read this question slowly.')),
        ),
    ]
