"""A set's packetization template, uploaded as a spreadsheet.

One row per packet slot, with a header row. Columns are found by header name,
in any order, and any other column is ignored:

    Packet | Question Number | Type | Category | Subcategory (optional)

The template is a plan for empty slots. Saving one moves no question. From
then on the packet grid labels each empty slot with its planned category, and
"Assign unpacketized to packets" puts an unpacketized question only into an
empty slot planned for its category. A question already in a packet is never
moved, so the usual flow -- start from the template, then adjust by hand --
cannot be undone by the template.
"""

import csv
import io
import re

from django.db import transaction

from . import distribution_lines as dl
from . import packet_structure
from .distribution_importer import DistributionImportError, _rows_from_upload
from .model_utils import sorted_packets
from .models import Bonus, Packet, PacketTemplateSlot, Tossup
from .utils import EXTRAS_PACKET_NAME


class PacketTemplateError(DistributionImportError):
    pass


COLUMNS = ['Packet', 'Question Number', 'Type', 'Category']

# Header spellings, most exact first: a sheet with both "Packet" and
# "New Packet" is read by its "Packet" column.
_HEADERS = {
    'packet': ('packet', 'packet name', 'packet number', 'packet no', 'round', 'pkt'),
    'number': ('question number', 'question no', 'question', 'number', 'position',
               'slot', 'num', 'no', 'q'),
    'type': ('question type', 'type', 'tossup bonus', 'kind'),
    'category': ('category', 'cat'),
    'subcategory': ('subcategory', 'sub category', 'subcat'),
}

# The categories the example falls back on for a set with none of its own.
_GENERIC = ['Literature - American', 'History - European', 'Science - Biology',
            'Fine Arts - Visual', 'Literature - British', 'History - American',
            'Science - Chemistry', 'Fine Arts - Audio', 'Religion', 'Geography',
            'Literature - World', 'History - World', 'Science - Physics',
            'Mythology', 'Philosophy', 'Social Science', 'Science - Other',
            'Fine Arts - Other', 'Current Events', 'Trash']


# --------------------------------------------------------------------------
# Reading the sheet
# --------------------------------------------------------------------------

def _norm_header(text):
    raw = (text or '').strip().lower()
    if raw in ('#', 'no.', 'q#', 'question #'):
        return 'number'
    return re.sub(r'[^a-z]+', ' ', raw).strip()


def _columns(header_row):
    header = [_norm_header(c) for c in header_row]
    col = {}
    for key, names in _HEADERS.items():
        for name in names:
            if name in header:
                col[key] = header.index(name)
                break
    return col


def _whole(text):
    """'13' or '13.0' -> 13; anything else -> None."""
    try:
        n = float((text or '').strip())
    except ValueError:
        return None
    return int(n) if n == int(n) else None


def parse_template_sheet(name, data, tossups_only=False):
    """-> list of {packet, type, number, category, subcategory}.
    Raises PacketTemplateError with a line-numbered message on bad input."""
    try:
        rows = _rows_from_upload(name, data)
    except DistributionImportError as ex:
        raise PacketTemplateError(str(ex))
    numbered = [(n, r) for n, r in enumerate(rows, start=1) if any((c or '').strip() for c in r)]
    if not numbered:
        raise PacketTemplateError('The sheet is empty.')
    col = _columns(numbered[0][1])
    missing = [label for key, label in (('packet', 'Packet'), ('number', 'Question Number'),
                                        ('category', 'Category')) if key not in col]
    if missing:
        raise PacketTemplateError('The first row must name the columns. Missing: {0}.'.format(
            ', '.join(missing)))
    if 'type' not in col and not tossups_only:
        raise PacketTemplateError(
            'The sheet needs a Type column saying whether each row is a tossup or a bonus.')

    def cell(row, key):
        i = col.get(key)
        return row[i].strip() if i is not None and i < len(row) else ''

    out, seen, skipped_bonuses = [], set(), 0
    for n, row in numbered[1:]:
        packet = cell(row, 'packet')
        category, subcategory = cell(row, 'category'), cell(row, 'subcategory')
        if not packet and not category and not subcategory:
            continue
        if not packet:
            raise PacketTemplateError('Line {0}: the packet is blank'.format(n))
        if not category and not subcategory:
            raise PacketTemplateError('Line {0}: the category is blank'.format(n))
        whole = _whole(packet)
        if whole is not None:
            packet = str(whole)
        number = _whole(cell(row, 'number'))
        if number is None or number < 1:
            raise PacketTemplateError('Line {0}: the question number should be a whole number, not "{1}"'.format(
                n, cell(row, 'number')))
        kind = re.sub(r'[^a-z]', '', cell(row, 'type').lower()) if 'type' in col else 'tossup'
        if kind.startswith('t'):
            qtype = 'tossup'
        elif kind.startswith('b'):
            qtype = 'bonus'
        else:
            raise PacketTemplateError('Line {0}: the type should be Tossup or Bonus, not "{1}"'.format(
                n, cell(row, 'type')))
        if qtype == 'bonus' and tossups_only:
            skipped_bonuses += 1
            continue
        key = (packet.lower(), qtype, number)
        if key in seen:
            raise PacketTemplateError('Line {0}: packet {1} {2} {3} appears more than once'.format(
                n, packet, qtype, number))
        seen.add(key)
        out.append({'packet': packet[:200], 'type': qtype, 'number': number,
                    'category': category[:300], 'subcategory': subcategory[:300]})
    if not out:
        raise PacketTemplateError('The sheet has a header but no rows under it.')
    return out


# --------------------------------------------------------------------------
# Matching the sheet's categories to the set's
# --------------------------------------------------------------------------

_SPLIT = re.compile(r'\s+[-–—]\s+|\s*[:>]\s+')


def _parts(text):
    return tuple(p.strip() for p in _SPLIT.split(text or '') if p.strip())


def _key(parts):
    return tuple(dl._norm(p) for p in parts)


def path_index(qset):
    """{normalised parts: parts as the set spells them}, for every category of
    the set and every level above it."""
    index = {}
    if not qset.distribution_id:
        return index
    for e in dl.set_entries(qset):
        parts = dl.entry_parts(e)
        for i in range(1, len(parts) + 1):
            index.setdefault(_key(parts[:i]), parts[:i])
    return index


def resolve(category, subcategory, index):
    """The set's category a template row means, as a tuple of parts, or None.

    Only the set's own categories, and only by name: the most specific one
    the row spells out, then each level above it. "Arts - Audio - Opera" lands
    on "Arts - Audio" in a set that goes no deeper, and a row is never folded
    into a category for merely sharing a word with it."""
    cat, sub = _parts(category), _parts(subcategory)
    tries = []
    if cat and sub:
        joined = cat + sub
        tries += [joined[:i] for i in range(len(joined), len(cat), -1)]
    tries += [sub[:i] for i in range(len(sub), 0, -1)]
    tries += [cat[:i] for i in range(len(cat), 0, -1)]
    for t in tries:
        key = _key(t)
        hit = index.get(key)
        if hit is None:
            # A sheet narrows a category with trailing words: "Science - Math
            # any" and "Science - Physics mechanics" are the set's "Science -
            # Math" and "Science - Physics". Whole leading words only, and the
            # longest such name, so "Computer Science" is still not "Science".
            best = None
            for other in index:
                if (len(other) == len(key) and other[:-1] == key[:-1] and other[-1]
                        and key[-1].startswith(other[-1] + ' ')
                        and (best is None or len(other[-1]) > len(best[-1]))):
                    best = other
            if best is not None:
                hit = index[best]
        if hit is not None:
            return hit
    return None


# --------------------------------------------------------------------------
# Saving
# --------------------------------------------------------------------------

def has_template(qset):
    return PacketTemplateSlot.objects.filter(question_set=qset).exists()


def _packets_for(qset, labels, user):
    """{label (lower case): Packet}, creating the packets the set lacks.
    -> (mapping, how many were created)"""
    existing = [p for p in sorted_packets(qset) if p.packet_name != EXTRAS_PACKET_NAME]
    by_name = {(p.packet_name or '').strip().lower(): p for p in existing}
    by_num = {}
    for p in existing:
        m = re.search(r'(\d+)\D*$', p.packet_name or '')
        if m:
            n = int(m.group(1))
            by_num[n] = None if n in by_num else p
    base = 'Packet'
    if existing:
        m = re.match(r'^(.*?)\s*\d+$', existing[-1].packet_name or '')
        if m and m.group(1).strip():
            base = m.group(1).strip()

    mapping, created = {}, 0
    ordered = sorted(labels, key=lambda s: (not s.isdigit(), int(s) if s.isdigit() else 0, s.lower()))
    for label in ordered:
        packet = by_name.get(label.lower())
        if packet is None and label.isdigit():
            packet = by_num.get(int(label))
        if packet is None:
            name = '{0} {1:02d}'.format(base, int(label)) if label.isdigit() else label
            packet = by_name.get(name.lower())
            if packet is None:
                packet = Packet.objects.create(question_set=qset, packet_name=name, created_by=user)
                by_name[name.lower()] = packet
                created += 1
        mapping[label.lower()] = packet
    return mapping, created


def save_template(qset, rows, user):
    """Replace the set's template with `rows`. Moves no question.
    -> (slots saved, packets created)"""
    with transaction.atomic():
        labels = []
        for r in rows:
            if r['packet'] not in labels:
                labels.append(r['packet'])
        mapping, created = _packets_for(qset, labels, user)
        PacketTemplateSlot.objects.filter(question_set=qset).delete()
        slots, seen = [], set()
        for r in rows:
            packet = mapping[r['packet'].lower()]
            key = (packet.id, r['type'], r['number'])
            if key in seen:      # two labels for one packet ("1" and "Packet 01")
                continue
            seen.add(key)
            slots.append(PacketTemplateSlot(
                question_set=qset, packet=packet, question_type=r['type'],
                question_number=r['number'], category=r['category'],
                subcategory=r['subcategory']))
        PacketTemplateSlot.objects.bulk_create(slots)
        if created:
            count = qset.packet_set.exclude(packet_name=EXTRAS_PACKET_NAME).count()
            if count > (qset.num_packets or 0):
                qset.num_packets = count
                qset.save(update_fields=['num_packets'])
            dl.derive(qset)
    return len(slots), created


def remove_template(qset):
    return PacketTemplateSlot.objects.filter(question_set=qset).delete()[0]


# --------------------------------------------------------------------------
# Using it
# --------------------------------------------------------------------------

def plan_labels(qset, qtype):
    """{(packet id, number): the planned category as the sheet wrote it}"""
    return {(s.packet_id, s.question_number): s.label()
            for s in PacketTemplateSlot.objects.filter(question_set=qset, question_type=qtype)}


def max_number(qset, qtype):
    """The last question number the template plans for, so the grid has a row
    for it. 0 with no template."""
    numbers = PacketTemplateSlot.objects.filter(
        question_set=qset, question_type=qtype).values_list('question_number', flat=True)
    return max(numbers, default=0)


def fill(qset):
    """Put unpacketized questions into the empty slots planned for their
    category. Nothing already in a packet moves.

    The most specific slots choose first, so a "Science" slot does not take
    the one Physics question a "Science - Physics" slot is waiting for; and a
    slot prefers a question filed under exactly its category.

    -> {'placed', 'prior' (undo states), 'open' (planned slots still empty),
        'left' (questions still unpacketized)}"""
    index = path_index(qset)
    order = {p.id: i for i, p in enumerate(sorted_packets(qset))}
    slots = list(PacketTemplateSlot.objects.filter(question_set=qset).select_related('packet'))
    out = {'placed': 0, 'prior': [], 'open': 0, 'left': 0}
    with transaction.atomic():
        for qtype, model in (('tossup', Tossup), ('bonus', Bonus)):
            taken = set(model.objects.filter(question_set=qset).exclude(packet=None)
                        .values_list('packet_id', 'question_number'))
            waiting = []
            for s in slots:
                if s.question_type != qtype or (s.packet_id, s.question_number) in taken:
                    continue
                parts = resolve(s.category, s.subcategory, index)
                if parts is None:
                    out['open'] += 1
                else:
                    waiting.append((s, _key(parts)))
            waiting.sort(key=lambda x: (-len(x[1]), order.get(x[0].packet_id, len(order)),
                                        x[0].question_number))
            pool = [(q, _key(dl.entry_parts(q.category)) if q.category_id else ())
                    for q in model.objects.filter(question_set=qset, packet=None)
                    .select_related('category').order_by('id')]
            used, moved = set(), []
            for s, key in waiting:
                pick = None
                for i, (q, qkey) in enumerate(pool):
                    if i in used or qkey[:len(key)] != key:
                        continue
                    if qkey == key:
                        pick = i
                        break
                    if pick is None:
                        pick = i
                if pick is None:
                    out['open'] += 1
                    continue
                used.add(pick)
                q = pool[pick][0]
                out['prior'].append({'qtype': qtype, 'id': q.id, 'packet_id': None, 'number': None})
                q.packet = s.packet
                q.question_number = s.question_number
                moved.append(q)
            if moved:
                model.objects.bulk_update(moved, ['packet', 'question_number'])
            out['placed'] += len(moved)
            out['left'] += len(pool) - len(moved)
    return out


def summary(qset):
    """What the template page shows: totals, and how each category the sheet
    names was matched to the set's own."""
    index = path_index(qset)
    slots = list(PacketTemplateSlot.objects.filter(question_set=qset))
    if not slots:
        return None
    rows = {}
    for s in slots:
        row = rows.get(s.label().lower())
        if row is None:
            parts = resolve(s.category, s.subcategory, index)
            row = rows[s.label().lower()] = {
                'label': s.label(), 'matched': ' - '.join(parts) if parts else '',
                'tossups': 0, 'bonuses': 0}
        row['tossups' if s.question_type == 'tossup' else 'bonuses'] += 1
    ordered = sorted(rows.values(), key=lambda r: (bool(r['matched']), r['label'].lower()))
    return {
        'slots': len(slots),
        'tossups': sum(1 for s in slots if s.question_type == 'tossup'),
        'bonuses': sum(1 for s in slots if s.question_type == 'bonus'),
        'packets': len(set(s.packet_id for s in slots)),
        'rows': ordered,
        'unmatched': sum(1 for r in ordered if not r['matched']),
    }


# --------------------------------------------------------------------------
# The example to follow
# --------------------------------------------------------------------------

def _per_packet(qset, field, count):
    """`count` categories for one packet of the example: the set's own, as
    many of each as its distribution asks for when that adds up to a packet,
    otherwise each in turn; spread so no top-level category sits in a block."""
    entries = dl.set_entries(qset) if qset.distribution_id else []
    paths = [dl.entry_path(e) for e in entries if dl.entry_path(e)]
    picked = []
    if paths:
        try:
            wanted = [int(getattr(e, field) or 0) for e in entries if dl.entry_path(e)]
        except (TypeError, ValueError):
            wanted = []
        if wanted and sum(wanted) == count:
            for path, n in zip(paths, wanted):
                picked += [path] * n
    if not picked and count:
        source = paths or _GENERIC
        picked = [source[i % len(source)] for i in range(count)]
    if not picked:
        return []
    by_top = {}
    for path in picked:
        by_top.setdefault(path.split(' - ')[0], []).append(path)
    groups = sorted(by_top.values(), key=len, reverse=True)
    spread = []
    for i in range(len(groups[0])):
        spread += [g[i] for g in groups if i < len(g)]
    return spread


def example_rows(qset):
    """Header plus a whole template for this set: every packet, every slot,
    in the set's own category names."""
    packets = [p.packet_name for p in sorted_packets(qset) if p.packet_name != EXTRAS_PACKET_NAME]
    if not packets:
        packets = [str(n) for n in range(1, (qset.num_packets or 2) + 1)]
    kinds = [('Tossup', _per_packet(qset, 'min_tossups', packet_structure.per_packet(qset, 'tossup')))]
    if not qset.tossups_only:
        kinds.append(('Bonus', _per_packet(qset, 'min_bonuses', packet_structure.per_packet(qset, 'bonus'))))
    kinds = [(kind, cats) for kind, cats in kinds if cats]
    rows = [list(COLUMNS)]
    for i, packet in enumerate(packets):
        for k, (kind, cats) in enumerate(kinds):
            # Turn the order a little each packet, and the bonuses against
            # the tossups, so the example is not thirteen copies of one packet.
            shift = (i * 3 + k * (len(cats) // 2)) % len(cats)
            for n, cat in enumerate(cats[shift:] + cats[:shift], start=1):
                rows.append([packet, n, kind, cat])
    return rows


def example_csv(qset):
    out = io.StringIO()
    w = csv.writer(out)
    for row in example_rows(qset):
        w.writerow(row)
    return out.getvalue()


def example_xlsx(qset):
    import openpyxl
    from openpyxl.styles import Font
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Packet template'
    for row in example_rows(qset):
        ws.append(row)
    for c in ws[1]:
        c.font = Font(bold=True)
    for col, width in zip('ABCD', (14, 18, 10, 40)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = 'A2'
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
