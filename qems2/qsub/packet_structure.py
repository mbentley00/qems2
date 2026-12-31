"""What a set's packets hold: tossups and bonuses, tossups only, or a custom
run of sections ("First quarter: 8 tossups with powers").

Only a custom set stores anything here (``QuestionSet.packet_structure``, JSON).
Everything else reads the counts `apply` works out from it: tossups and bonuses
per packet, and the special question types with theirs.

    [{"name": "First quarter", "rows": [{"type": "tossup", "count": 8, "powers": true}]},
     {"name": "Second quarter", "rows": [{"type": "lightning", "count": 3}]}]

A row's type is a slot type ('tossup', 'bonus' or a special kind) or 'both': that
many tossups and that many bonuses. Each slot type is numbered
through the whole packet, so the fourth quarter's tossups follow on from the first's.
"""

import json

from . import special_questions

STANDARD = 'standard'
TOSSUP_ONLY = 'tossup'
CUSTOM = 'custom'
TYPES = [(STANDARD, 'Tossups + bonuses'), (TOSSUP_ONLY, 'Tossup only'), (CUSTOM, 'Custom')]

BOTH = 'both'
ROW_TYPES = [(BOTH, 'Tossups + bonuses'), ('tossup', 'Tossups'), ('bonus', 'Bonuses'),
             (special_questions.RELATED, 'Tossups with related 1-part bonuses'),
             (special_questions.SINGLE, 'Single-part bonuses'),
             (special_questions.LIGHTNING, 'Lightning rounds')]
SLOTS = ['tossup', 'bonus', special_questions.RELATED, special_questions.SINGLE,
         special_questions.LIGHTNING]
#: Whose questions can carry powers
POWERED = (BOTH, 'tossup', special_questions.RELATED)
#: (one, several), as a sentence says them
NAMES = {'tossup': ('tossup', 'tossups'), 'bonus': ('bonus', 'bonuses'),
         special_questions.RELATED: ('tossup with related 1-part bonus', 'tossups with related 1-part bonuses'),
         special_questions.SINGLE: ('single-part bonus', 'single-part bonuses'),
         special_questions.LIGHTNING: ('lightning round', 'lightning rounds')}

MAX_SECTIONS = 20
MAX_ROWS = 10
MAX_COUNT = 100
MAX_NAME = 60


def slots_of(row_type):
    return ['tossup', 'bonus'] if row_type == BOTH else [row_type]


def stored(qset):
    """The set's sections, or [] when it isn't a custom set."""
    if not qset.packet_structure:
        return []
    try:
        return json.loads(qset.packet_structure)
    except ValueError:
        return []


def tournament_type(qset):
    """A set can also have special types without a structure: an import that
    held them switches them on."""
    if stored(qset) or special_questions.enabled_kinds(qset):
        return CUSTOM
    return TOSSUP_ONLY if qset.tossups_only else STANDARD


def sections_for_editing(qset):
    """The set's sections, or one that says what its packets hold now."""
    sections = stored(qset)
    if sections:
        return sections
    tu, bs = qset.tossups_per_packet, 0 if qset.tossups_only else qset.bonuses_per_packet
    if tu and tu == bs:
        rows = [{'type': BOTH, 'count': tu, 'powers': True}]
    else:
        rows = [{'type': t, 'count': n, 'powers': t == 'tossup'}
                for t, n in (('tossup', tu), ('bonus', bs)) if n]
    rows += [{'type': k.key, 'count': k.per_packet(qset), 'powers': k.key in POWERED}
             for k in special_questions.enabled_kinds(qset)]
    return [{'name': 'Packet', 'rows': rows}]


def counts(sections):
    """{slot type: how many a packet holds}, for the types the sections use.
    A type listed with none is still used: it can be all tiebreakers and extras."""
    out = {}
    for section in sections:
        for row in section['rows']:
            for slot in slots_of(row['type']):
                out[slot] = out.get(slot, 0) + row['count']
    return {slot: out[slot] for slot in SLOTS if slot in out}


def _whole(raw, low, high, what):
    try:
        value = int(str(raw).strip() or '0')
    except ValueError:
        raise ValueError('"{0}" is not a whole number.'.format(raw))
    if not low <= value <= high:
        raise ValueError('{0} must be between {1} and {2}.'.format(what, low, high))
    return value


def parse(raw):
    """(sections, parts in a lightning round or None) out of the JSON the structure
    editor posts. Raises ValueError saying what is wrong with it."""
    try:
        data = json.loads(raw or '[]')
        rows_in = [(str(s.get('name') or '').strip(), list(s.get('rows') or [])) for s in data]
        known = {t for t, _label in ROW_TYPES}
        if any(r.get('type') not in known for _name, rows in rows_in for r in rows):
            raise TypeError
    except (ValueError, TypeError, AttributeError):
        raise ValueError('The packet structure could not be read.')
    sections, parts = [], None
    for i, (name, rows) in enumerate(rows_in):
        name = name[:MAX_NAME] or 'Section {0}'.format(i + 1)
        kept = []
        for r in rows:
            row = {'type': r['type'], 'count': _whole(r.get('count', ''), 0, MAX_COUNT,
                                                      '{0}: the number of questions'.format(name))}
            if row['type'] in POWERED:
                row['powers'] = bool(r.get('powers'))
            if row['type'] == special_questions.LIGHTNING:
                parts = _whole(r.get('parts', ''), 1, special_questions.MAX_PARTS,
                               'Parts in a lightning round')
            kept.append(row)
        if kept:
            sections.append({'name': name, 'rows': kept})
    if len(sections) > MAX_SECTIONS or any(len(s['rows']) > MAX_ROWS for s in sections):
        raise ValueError('That is too many sections.')
    if not sum(counts(sections).values()):
        raise ValueError('A packet needs at least one question.')
    return sections, parts


def apply(qset, kind, sections=(), parts=None):
    """Make `qset` that type of tournament. Sets fields; saves nothing."""
    if kind != CUSTOM:
        qset.packet_structure = ''
        qset.tossups_only = kind == TOSSUP_ONLY
        for k in special_questions.KINDS:
            setattr(qset, k.enabled_field, False)
        return
    held = counts(sections)
    qset.packet_structure = json.dumps(sections)
    qset.tossups_per_packet = held.get('tossup', 0)
    qset.bonuses_per_packet = held.get('bonus', 0)
    # What "tossups only" switches off is everything about plain bonuses.
    qset.tossups_only = 'bonus' not in held
    for k in special_questions.KINDS:
        setattr(qset, k.enabled_field, k.key in held)
        setattr(qset, k.per_packet_field, held.get(k.key, 0))
    if parts:
        qset.lightning_parts = parts


def per_packet(qset, slot):
    """How many tossups or bonuses a packet has room for. An unset count means
    20, but a custom set can mean none."""
    n = qset.tossups_per_packet if slot == 'tossup' else qset.bonuses_per_packet
    return n if stored(qset) else (n or 20)


def used_slots(qset):
    """The slot types whose tiebreakers and extras a set is asked about."""
    slots = ['tossup'] + ([] if qset.tossups_only else ['bonus'])
    sections = stored(qset)
    if sections:
        slots = [s for s in SLOTS[:2] if s in counts(sections)]
    return slots + [s for s in SLOTS[2:] if special_questions.BY_KEY[s].enabled(qset)]


#: slot -> (tiebreakers per packet, extras in the set, per packet), as fields
FIELDS = {'tossup': ('tiebreak_tossups_per_packet', 'extra_tossups', 'tossups_per_packet'),
          'bonus': ('tiebreak_bonuses_per_packet', 'extra_bonuses', 'bonuses_per_packet')}
FIELDS.update({k.key: (k.tiebreak_field, k.extra_field, k.per_packet_field)
               for k in special_questions.KINDS})


def read_counts(post, qset, slots):
    """Set the tiebreakers and extras posted for `slots` (tiebreak_lightning,
    extras_lightning...), leaving out any the page didn't have. Raises ValueError."""
    for slot in slots:
        for prefix, field, high in (('tiebreak_', FIELDS[slot][0], 100), ('extras_', FIELDS[slot][1], 1000)):
            if prefix + slot in post:
                setattr(qset, field, _whole(post[prefix + slot], 0, high,
                                            '{0} {1}'.format('Tiebreak' if prefix == 'tiebreak_' else 'Extra',
                                                             NAMES[slot][1])))


def describe(section):
    """'8 tossups with powers, 3 lightning rounds'"""
    out = []
    for row in section['rows']:
        n = row['count']
        names = {s: NAMES[s][0 if n == 1 else 1] for s in SLOTS}
        # It is the tossup of a pair that has the powers.
        powered = ' with powers' if row.get('powers') else ''
        if row['type'] == special_questions.RELATED:
            text = '{0} {1}{2} and a related 1-part bonus'.format(n, names['tossup'], powered)
        elif row['type'] == BOTH:
            text = '{0} {1}{2} and {0} {3}'.format(n, names['tossup'], powered, names['bonus'])
        else:
            text = '{0} {1}{2}'.format(n, names[row['type']], powered)
        out.append(text)
    return ', '.join(out)


def overflow(qset, before):
    """[(slot type, question)] placed in packets with no slot for them any more,
    going by the counts `before` had. Only types whose number went down are looked
    at: a packet that already ran long was somebody's choice."""
    from .utils import EXTRAS_PACKET_NAME
    out = []
    for slot in SLOTS:
        now = room(qset, slot)
        if now >= before[slot]:
            continue
        out += [(slot, q) for q in special_questions.slot_questions(slot)
                .filter(question_set=qset, packet__isnull=False, question_number__gt=now)
                .exclude(packet__packet_name=EXTRAS_PACKET_NAME).select_related('packet', 'category')]
    return out


def room(qset, slot):
    """How many of a type each packet has slots for, tiebreakers included."""
    if slot == 'bonus' and qset.tossups_only:
        return 0
    if slot in special_questions.BY_KEY and not special_questions.BY_KEY[slot].enabled(qset):
        return 0
    tiebreak, _extra, per = FIELDS[slot]
    return getattr(qset, per) + getattr(qset, tiebreak)


def arrange(qset, tossups, bonuses, special):
    """A packet's questions in reading order: [{'heading', 'tossups', 'bonuses',
    'special': [(Kind, questions)], 'mixed': more than one type}], a block for each
    section and one more for whatever has no place in them. None when the set isn't a
    custom one."""
    sections = stored(qset)
    if not sections or not (tossups or bonuses or special):
        return None
    pools = {'tossup': list(tossups), 'bonus': list(bonuses)}
    pools.update({kind.key: list(questions) for kind, questions in special})
    start = dict.fromkeys(SLOTS, 0)

    def take(slot, low, high):
        pool = pools.get(slot, [])
        got = [q for q in pool if low < (q.question_number or 0) <= high]
        pools[slot] = [q for q in pool if not low < (q.question_number or 0) <= high]
        return got

    def block(heading, got):
        return {'heading': heading, 'tossups': got.get('tossup', []), 'bonuses': got.get('bonus', []),
                'special': [(k, got[k.key]) for k in special_questions.KINDS if got.get(k.key)],
                'mixed': sum(1 for questions in got.values() if questions) > 1}
    out = []
    for section in sections:
        got = {}
        for row in section['rows']:
            for slot in slots_of(row['type']):
                got.setdefault(slot, []).extend(take(slot, start[slot], start[slot] + row['count']))
                start[slot] += row['count']
        if any(got.values()):
            out.append(block('{0}: {1}'.format(section['name'], describe(section)), got))
    if any(pools.values()):
        out.append(block('Tiebreakers', pools))
    return out
