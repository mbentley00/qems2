from django.db import migrations
from django.db.models import Q

# Bulk lock/unlock and bulk "mark unedited" saved with QUESTION_EDIT, which
# stamped an editor and an edited date on questions whose `edited` flag stayed
# False. The question tables print the date, while the question page and the
# CSV export read the flag, so the same question looked edited in one place
# and not in the other. The stamp now follows the flag on every save
# (models.stamp_review_fields); this clears the stamps already left behind.
# Proofread gets the same treatment, since un-proofreading left its stamp too.


def clear(apps, schema_editor):
    for name in ('Tossup', 'Bonus'):
        Model = apps.get_model('qsub', name)
        Model.objects.filter(edited=False).filter(
            Q(edited_date__isnull=False) | Q(editor__isnull=False)
        ).update(edited_date=None, editor=None)
        Model.objects.filter(proofread=False).filter(
            Q(proofread_date__isnull=False) | Q(proofreader__isnull=False)
        ).update(proofread_date=None, proofreader=None)


class Migration(migrations.Migration):

    dependencies = [
        ('qsub', '0085_questionset_recent_questions_count'),
    ]

    operations = [
        migrations.RunPython(clear, migrations.RunPython.noop),
    ]
