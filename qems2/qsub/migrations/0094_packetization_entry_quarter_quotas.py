from decimal import Decimal

from django.db import migrations, models


def restore_quarters(apps, schema_editor):
    """Quotas copied from a per-packet distribution while the column held one
    decimal place were rounded (0.25 to 0.3, 1.25 to 1.3). The distribution
    still has the real counts, so copy those again. A quota that differs by
    more than rounding didn't come from the distribution and stays."""
    PacketizationEntry = apps.get_model('qsub', 'PacketizationEntry')
    DistributionLine = apps.get_model('qsub', 'DistributionLine')

    def unround(entry, field, count):
        saved = getattr(entry, field)
        if saved is not None and count is not None and abs(saved - count) <= Decimal('0.05'):
            setattr(entry, field, count)

    def key(path):
        return ' - '.join(p.strip() for p in (path or '').split(' - ') if p.strip()).lower()

    lines = (DistributionLine.objects
             .filter(question_set__per_packet_distribution=True, is_pool=False)
             .prefetch_related('items'))
    by_set = {}
    for line in lines:
        by_set.setdefault(line.question_set_id, []).append(line)
    for qset_id, set_lines in by_set.items():
        entries = {key(e.path): e for e in PacketizationEntry.objects.filter(question_set_id=qset_id)}
        for line in set_lines:
            names = [c.strip() for c in (line.categories or '').splitlines() if c.strip()]
            entry = entries.get(key(names[0])) if names else None
            if entry is not None:
                for end in ('min', 'max'):
                    unround(entry, end + '_tossups', line.tossups)
                    unround(entry, end + '_bonuses', line.bonuses)
                entry.save()
            for item in line.items.all():
                entry = entries.get(key(item.path))
                if entry is not None and ' - ' in key(item.path):
                    unround(entry, 'max_tossups', item.tossups)
                    unround(entry, 'max_bonuses', item.bonuses)
                    entry.save()


class Migration(migrations.Migration):

    dependencies = [
        ('qsub', '0093_discord_ref_id_per_set'),
    ]

    operations = [
        migrations.AlterField(
            model_name='packetizationentry',
            name=name,
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=6, null=True),
        )
        for name in ('min_tossups', 'max_tossups', 'min_bonuses', 'max_bonuses')
    ] + [
        migrations.RunPython(restore_quarters, migrations.RunPython.noop),
    ]
