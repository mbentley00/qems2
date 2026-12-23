from django.db import migrations


def retire_vhsl(apps, schema_editor):
    """VHSL bonuses are gone. Anything still filed as one, old versions
    included, becomes an ordinary bonus with its text untouched -- the question
    type's foreign keys cascade, so deleting the type first would take those
    rows with it."""
    QuestionType = apps.get_model('qsub', 'QuestionType')
    vhsl = QuestionType.objects.filter(question_type='VHSL bonus')
    if not vhsl.exists():
        return

    def acf(name):
        found = QuestionType.objects.filter(question_type=name).first()
        return found or QuestionType.objects.create(question_type=name)

    ids = list(vhsl.values_list('id', flat=True))
    for model_name in ('Bonus', 'BonusHistory'):
        rows = apps.get_model('qsub', model_name).objects.filter(question_type_id__in=ids)
        # A VHSL bonus could leave these null; an ordinary one is printed
        # with all of them.
        for field in ('leadin', 'part2_text', 'part2_answer', 'part3_text', 'part3_answer'):
            rows.filter(**{field + '__isnull': True}).update(**{field: ''})
        rows.update(question_type=acf('ACF-style bonus'))
    for model_name in ('Tossup', 'TossupHistory'):
        rows = apps.get_model('qsub', model_name).objects.filter(question_type_id__in=ids)
        if rows.exists():
            rows.update(question_type=acf('ACF-style tossup'))
    vhsl.delete()


class Migration(migrations.Migration):

    dependencies = [
        ('qsub', '0097_questionset_note_templates'),
    ]

    operations = [
        migrations.RunPython(retire_vhsl, migrations.RunPython.noop),
    ]
