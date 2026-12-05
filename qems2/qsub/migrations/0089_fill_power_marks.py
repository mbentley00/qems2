import re

from django.db import migrations

# has_power / has_superpower are worked out on save (utils.power_marks); this
# fills them in for the tossups saved before they existed. The patterns are
# repeated here rather than imported, so the migration keeps meaning what it
# meant when it ran.
POWER = re.compile(r'(?<!\\)\(\*\)')
SUPERPOWER = re.compile(r'(?<!\\)\(\+\)')


def fill(apps, schema_editor):
    Tossup = apps.get_model('qsub', 'Tossup')
    power, superpower = [], []
    for tid, text in Tossup.objects.values_list('id', 'tossup_text').iterator():
        text = text or ''
        if POWER.search(text):
            power.append(tid)
        if SUPERPOWER.search(text):
            superpower.append(tid)
    for start in range(0, len(power), 500):
        Tossup.objects.filter(id__in=power[start:start + 500]).update(has_power=True)
    for start in range(0, len(superpower), 500):
        Tossup.objects.filter(id__in=superpower[start:start + 500]).update(has_superpower=True)


class Migration(migrations.Migration):

    dependencies = [
        ('qsub', '0088_pg_quotes_and_power_marks'),
    ]

    operations = [
        migrations.RunPython(fill, migrations.RunPython.noop),
    ]
