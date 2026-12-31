"""The question types a set can switch on beyond ordinary tossups and bonuses.

* A **lightning round**: a title, a leadin, and a numbered run of short parts.
* A **related tossup/bonus**: a tossup and one follow-up bonus part on the same
  theme. It is one question everywhere -- one row, one author, one category.
* A **single-part bonus**: a bonus with one part and no leadin, for replacing a
  question that was misread.

A set has none of them until its settings turn one on.

They are stored as Tossup and Bonus rows with a ``kind``, so comments, history,
tags, suggestions, search and permissions work on them unchanged. What is NOT
shared is counting: ``Tossup.objects`` / ``Bonus.objects`` (and so
``qset.tossup_set``, ``packet.bonus_set``...) hold ordinary questions only,
because everything that fills a quota or numbers a packet reads those. Code that
means "whatever this id is" or "every question" uses ``.every``.

Each kind has one text layout, used by the edit page, the document view and
Type Questions alike (format_text / parse_text)::

    U.K. IN THE 1990S                       stem
    In the 1990s, who or what was the...    ANSWER: ...
    1. Labour Party Prime Minister?         BONUS: follow-up
    ANSWER: Tony Blair                      ANSWER: ...
    2m. ...
"""

import re

LIGHTNING = 'lightning'
RELATED = 'related'
SINGLE = 'single'

#: Parts past the third live in Bonus.extra_parts; this many can be reached as
#: part4_text, part5_answer...
MAX_PARTS = 20
#: Bonus.leadin and Bonus.title are bounded columns.
MAX_LEADIN = 500
MAX_TITLE = 200


class Kind(object):
    """One special question type."""

    def __init__(self, key, label, plural, base, enabled_field, per_packet_field,
                 tiebreak_field, extra_field):
        self.key = key
        self.label = label
        self.plural = plural
        #: 'tossup' or 'bonus': which model it is, and its URLs and comments
        self.base = base
        self.enabled_field = enabled_field
        self.per_packet_field = per_packet_field
        self.tiebreak_field = tiebreak_field
        self.extra_field = extra_field

    @property
    def model(self):
        from .models import Bonus, Tossup
        return Tossup if self.base == 'tossup' else Bonus

    def questions(self, **filters):
        return self.model.every.filter(kind=self.key, **filters)

    def enabled(self, qset):
        return bool(getattr(qset, self.enabled_field, False))

    def per_packet(self, qset):
        return getattr(qset, self.per_packet_field, 0) if self.enabled(qset) else 0

    def room(self, qset):
        """Slots in each packet, tiebreakers included."""
        return self.per_packet(qset) + (getattr(qset, self.tiebreak_field) if self.enabled(qset) else 0)

    def required(self, qset):
        """How many the whole set needs: every packet's, and the extras."""
        if not self.enabled(qset):
            return 0
        return self.room(qset) * (qset.num_packets or 0) + getattr(qset, self.extra_field)


KINDS = [
    Kind(LIGHTNING, 'Lightning round', 'Lightning rounds', 'bonus',
         'lightning_rounds', 'lightning_per_packet',
         'lightning_tiebreak_per_packet', 'extra_lightning'),
    Kind(RELATED, 'Tossup with related 1-part bonus', 'Tossups with related 1-part bonuses', 'tossup',
         'related_bonuses', 'related_per_packet',
         'related_tiebreak_per_packet', 'extra_related'),
    Kind(SINGLE, 'Single-part bonus', 'Single-part bonuses', 'bonus',
         'single_bonuses', 'single_per_packet',
         'single_tiebreak_per_packet', 'extra_single'),
]
BY_KEY = {k.key: k for k in KINDS}


def enabled_kinds(qset):
    return [k for k in KINDS if k.enabled(qset)]


def shown_kinds(qset):
    """The kinds a set's pages mention: those switched on, and any switched off
    again after questions of it were written, which would otherwise vanish."""
    return [k for k in KINDS
            if k.enabled(qset) or k.questions(question_set=qset).exists()]


def kind_label(question):
    """What to call a question: 'Tossup', 'Bonus', or its special type."""
    kind = BY_KEY.get(getattr(question, 'kind', ''))
    if kind:
        return kind.label
    return 'Tossup' if hasattr(question, 'tossup_text') else 'Bonus'


def slot_questions(qtype):
    """A queryset over one of a packet's number sequences: 'tossup', 'bonus' or
    a special kind. Each is numbered on its own."""
    from .models import Bonus, Tossup
    if qtype in BY_KEY:
        return BY_KEY[qtype].questions()
    return (Tossup if qtype == 'tossup' else Bonus).objects.all()


def next_number(slot, packet_id):
    """The next free question number in a packet: one past the current highest.
    `slot` is 'tossup', 'bonus' or a special type; each is numbered on its own.

    Using max+1 (not count+1) avoids colliding with an existing tiebreaker when
    a middle question was unassigned — count+1 would reuse a number already held
    by the tiebreaker, and the packet grid (keyed by number) would then hide one
    of the two."""
    from django.db.models import Max
    return (slot_questions(slot).filter(packet_id=packet_id)
            .aggregate(m=Max('question_number'))['m'] or 0) + 1


def slot_type(question):
    """Which number sequence a question belongs to."""
    if question.kind:
        return question.kind
    return 'tossup' if hasattr(question, 'tossup_text') else 'bonus'


def split(tossups, bonuses):
    """(ordinary tossups, ordinary bonuses, [(Kind, questions)]) out of lists
    that may hold special ones, order kept."""
    tossups, bonuses = list(tossups), list(bonuses)
    if not any(getattr(q, 'kind', '') for q in tossups + bonuses):
        return tossups, bonuses, []
    special = []
    for kind in KINDS:
        rows = [q for q in tossups + bonuses if q.kind == kind.key]
        if rows:
            special.append((kind, rows))
    return ([q for q in tossups if not q.kind], [q for q in bonuses if not q.kind], special)


def heading(kind, questions):
    """The heading over a packet's questions of one kind."""
    return kind.label if len(questions) == 1 else kind.plural


def number_prefix(question, number, alone):
    """What is printed ahead of a special question in a packet. A lightning
    round goes by its title, and one alone in its section needs no number."""
    if question.kind == LIGHTNING or alone:
        return ''
    return '{0}. '.format(number)


def slot_name(qtype):
    """A slot type as a sentence says it."""
    return BY_KEY[qtype].label.lower() if qtype in BY_KEY else qtype


def place_loose(qset, extras=None):
    """Put unpacketized special questions into the packets that are short of
    them, every packet getting its first before any gets a second. No packet is created
    for them. The one category rule is that a packet's lightning rounds, which teams
    choose between, are on different subjects: a round with nowhere to go stays
    unpacketized. With `extras`, what is left goes there. -> undo states"""
    from .models import Packet
    from .utils import EXTRAS_PACKET_NAME
    prior = []
    packets = None
    for kind in enabled_kinds(qset):
        loose = list(kind.questions(question_set=qset, packet=None).order_by('id'))
        if not loose:
            continue
        if packets is None:
            from .model_utils import sorted_packets
            packets = [p for p in sorted_packets(qset) if p.packet_name != EXTRAS_PACKET_NAME]
        taken = set(kind.questions(packet__in=packets).values_list('packet_id', 'question_number'))
        slots = [(p, n) for n in range(1, kind.room(qset) + 1) for p in packets
                 if (p.id, n) not in taken]
        pairs = (_different_subjects(loose, slots, packets) if kind.key == LIGHTNING
                 else list(zip(loose, slots)))
        if extras is not None:
            done = {q.id for q, _slot in pairs}
            pairs += [(q, (extras, n)) for n, q in enumerate(
                (q for q in loose if q.id not in done), 1)]
        placed = []
        for question, (packet, number) in pairs:
            prior.append({'qtype': kind.key, 'id': question.id, 'packet_id': None, 'number': None})
            question.packet, question.question_number = packet, number
            placed.append(question)
        kind.model.every.bulk_update(placed, ['packet', 'question_number'], batch_size=200)
    return prior


def _different_subjects(loose, slots, packets):
    """[(question, slot)] with no top-level category twice in a packet. The subject
    with the most rounds left goes first, so the common ones are spread out."""
    from .models import Bonus
    from .packetizer import get_path_parts

    def subject(question):
        return get_path_parts(question.category)[0].lower() if question.category_id else None
    held = {p.id: set() for p in packets}
    for q in (Bonus.every.filter(kind=LIGHTNING, packet__in=packets).select_related('category')):
        held[q.packet_id].add(subject(q))
    waiting = {}
    for q in loose:
        waiting.setdefault(subject(q), []).append(q)
    out = []
    for slot in slots:
        # Rounds with no category say nothing about their subject.
        free = [s for s in waiting if s is None or s not in held[slot[0].id]]
        if not free:
            continue
        pick = max(free, key=lambda s: len(waiting[s]))
        out.append((waiting[pick].pop(0), slot))
        held[slot[0].id].add(pick)
        if not waiting[pick]:
            del waiting[pick]
    return out


def valid_slot_type(qtype):
    return qtype in ('tossup', 'bonus') or qtype in BY_KEY


#########################################################################
# Reading a question's parts
#########################################################################

def part_count(question):
    kind = getattr(question, 'kind', '')
    if kind == SINGLE:
        return 1
    if kind == LIGHTNING:
        filled = [n for n in range(1, 4)
                  if getattr(question, 'part{0}_text'.format(n))
                  or getattr(question, 'part{0}_answer'.format(n))]
        return 3 + len(question.extra_parts or []) if question.extra_parts else max(filled or [0])
    return 3


def text_fields(question):
    """(field, label) for every prose field of a question, in reading order.
    Works on history rows too."""
    kind = getattr(question, 'kind', '')
    if hasattr(question, 'tossup_text'):
        out = [('tossup_text', 'Question'), ('tossup_answer', 'Answer')]
        if kind == RELATED:
            out += [('bonus_text', 'Bonus'), ('bonus_answer', 'Bonus answer')]
        return out
    out = []
    if kind == LIGHTNING:
        out.append(('title', 'Title'))
    if kind != SINGLE:
        out.append(('leadin', 'Leadin'))
    for n in range(1, part_count(question) + 1):
        out.append(('part{0}_text'.format(n), 'Part {0}'.format(n)))
        out.append(('part{0}_answer'.format(n), 'Answer {0}'.format(n)))
    return out


def is_answer_field(field):
    return field.endswith('_answer')


def answers(question):
    """A question's answer lines, in order, blanks left out."""
    return [a for a in (getattr(question, f) for f, _l in text_fields(question)
                        if is_answer_field(f)) if a]


def headline(question):
    """The one line of markup a question is known by in a list: a lightning
    round's title, anything else's first answer."""
    if hasattr(question, 'tossup_text'):
        return question.tossup_answer or ''
    if getattr(question, 'kind', '') == LIGHTNING:
        return question.title or ''
    return question.part1_answer or ''


def labelled_answers(question):
    """[(label, answer, text)] for each answer line, the label being None for a
    tossup's own."""
    if hasattr(question, 'tossup_text'):
        out = [(None, question.tossup_answer, question.tossup_text)]
        if getattr(question, 'kind', '') == RELATED:
            out.append(('Bonus', question.bonus_answer, question.bonus_text))
        return out
    return [('Part {0}'.format(n), getattr(question, 'part{0}_answer'.format(n)),
             getattr(question, 'part{0}_text'.format(n)))
            for n in range(1, part_count(question) + 1)]


def prose(question):
    """Everything in a question that is not an answer line."""
    return [t for t in (getattr(question, f) for f, _l in text_fields(question)
                        if not is_answer_field(f)) if t]


def pairs(question):
    """[(what precedes the part, text, answer)] for a special question."""
    if question.kind == RELATED:
        return [('', question.tossup_text or '', question.tossup_answer or ''),
                ('BONUS:', question.bonus_text or '', question.bonus_answer or '')]
    out = []
    for n in range(1, part_count(question) + 1):
        diff = getattr(question, 'part{0}_difficulty'.format(n)) or ''
        if question.kind == SINGLE:
            label = 'BONUS: [{0}]'.format(diff) if diff else 'BONUS:'
        else:
            label = '{0}{1}.'.format(n, diff)
        out.append((label, getattr(question, 'part{0}_text'.format(n)) or '',
                    getattr(question, 'part{0}_answer'.format(n)) or ''))
    return out


#########################################################################
# The text layout
#########################################################################

def format_text(question):
    """A special question as its one editable text."""
    lines = []
    if question.kind == LIGHTNING:
        lines += [x.strip() for x in (question.title, question.leadin) if x and x.strip()]
    for label, text, answer in pairs(question):
        lines.append('{0} {1}'.format(label, text.strip()).strip())
        lines.append('ANSWER: ' + answer.strip())
    return '\n'.join(lines)


# A label may arrive bold, underlined or italic from Word.
_WRAP = r'^\s*(\\B|__|_|~)?\s*'
_ANSWER_RE = re.compile(_WRAP + r'(answers?\s*:)\s*(.*)$', re.I | re.S)
# "2. BONUS:" is how a packet with several single-part bonuses prints them.
_BONUS_RE = re.compile(_WRAP + r'(?:\d{1,2}[.)]\s*)?(bonus\s*:)\s*(.*)$', re.I | re.S)
# "2.", or "2m." with a difficulty; "2. [m]" is read too (_take_difficulty).
_PART_RE = re.compile(_WRAP + r'(\d{1,2}[emh]?)[.)](?!\d)\s*(.*)$', re.I | re.S)
_DIFF_RE = re.compile(r'^\[\d*([emh]?)\]\s*', re.I)
_ACF_PART_RE = re.compile(r'^\s*\[\d+([emh]?)\]\s*(.*)$', re.I | re.S)
# What packets call a related pair; "related tossup/bonus" is its older name.
_PAIR = r'tossups? with related 1-part bonus(es)?|related tossup/bonus( pairs)?'
_SPECIAL_SECTION_RE = re.compile(
    r'^[\s\\B_~]*(' + _PAIR + r'|single-part bonus(es)?)[\s\\B_~:]*$', re.I)
_CATEGORY_RE = re.compile(r'\{([^{}]+)\}')
_SECTION_RE = re.compile(r'^[\s\\B_~]*(tossups?|bonus(es)?|lightning rounds?|' + _PAIR + r'|single-part bonus(es)?)[\s\\B_~:]*$', re.I)


def _unwrap(match):
    """(label, rest of the line), formatting that covered the label put right."""
    mark, label, rest = match.groups()
    if mark:
        if rest.startswith(mark):
            rest = rest[len(mark):].lstrip()
        else:
            rest = mark + rest
    return label, rest


def _answer(line):
    m = _ANSWER_RE.match(line)
    return _unwrap(m)[1] if m else None


def _bonus(line):
    m = _BONUS_RE.match(line)
    return _unwrap(m)[1] if m else None


def _part(line):
    m = _PART_RE.match(line)
    if not m:
        return None
    number, rest = _unwrap(m)
    if not number.isdigit():
        number, rest = number[:-1], '[{0}] {1}'.format(number[-1], rest)
    return int(number), rest


def _take_difficulty(text):
    m = _DIFF_RE.match(text)
    return (m.group(1).lower(), text[m.end():]) if m else ('', text)


def _joined(lines, sep='\n'):
    return sep.join(x.strip() for x in lines if x.strip())


def parse_text(kind, text):
    """The fields a special question's text holds. Whatever is missing comes
    back blank; is_valid says what that is."""
    lines = [x for x in (text or '').splitlines() if x.strip()]
    if kind == RELATED:
        return _parse_related(lines)
    if kind == SINGLE:
        return _parse_single(lines)
    return _parse_lightning(lines)


def _parse_related(lines):
    boxes = {'tossup_text': [], 'tossup_answer': [], 'bonus_text': [], 'bonus_answer': []}
    where = 'tossup_text'
    for line in lines:
        answer, bonus = _answer(line), _bonus(line)
        if answer is not None and where in ('tossup_text', 'bonus_text'):
            where = where.replace('_text', '_answer')
            line = answer
        elif bonus is not None and where == 'tossup_answer':
            where = 'bonus_text'
            line = _take_difficulty(bonus)[1]
        elif where == 'tossup_answer' and _ACF_PART_RE.match(line):
            where = 'bonus_text'
            line = _ACF_PART_RE.match(line).group(2)
        boxes[where].append(line)
    return {f: _joined(v, ' ' if is_answer_field(f) else '\n') for f, v in boxes.items()}


def _parse_single(lines):
    text, answer, diff = [], [], ''
    for i, line in enumerate(lines):
        found = _answer(line)
        if found is not None and not answer:
            answer.append(found)
        elif answer:
            answer.append(line)
        else:
            if i == 0:
                line = _bonus(line) if _bonus(line) is not None else line
                diff, line = _take_difficulty(line)
            text.append(line)
    return {'part1_text': _joined(text), 'part1_answer': _joined(answer, ' '),
            'part1_difficulty': diff}


def _parse_lightning(lines):
    head, parts = [], []
    for line in lines:
        found, part = _answer(line), _part(line)
        last = parts[-1] if parts else None
        if part and (part[0] == len(parts) + 1 or (last and last['answer'])):
            diff, rest = _take_difficulty(part[1])
            parts.append({'text': [rest], 'answer': [], 'difficulty': diff})
        elif last is None:
            head.append(line)
        elif found is not None and not last['answer']:
            last['answer'].append(found)
        else:
            last['answer' if last['answer'] else 'text'].append(line)
    out = {'title': _joined(head[:1]), 'leadin': _joined(head[1:]), 'parts': [
        {'text': _joined(p['text']), 'answer': _joined(p['answer'], ' '),
         'difficulty': p['difficulty']} for p in parts]}
    return out


def apply_text(question, text):
    """Write a special question's text into its fields. -> whether any changed.
    The question is not saved."""
    from .utils import escape_answer_note_parens, strip_markup
    fields = parse_text(question.kind, strip_markup(text or ''))
    before = format_text(question)
    if question.kind == LIGHTNING:
        parts = fields.pop('parts')
        question.extra_parts = []
        for n in range(1, max(3, len(parts)) + 1):
            part = parts[n - 1] if n <= len(parts) else {'text': '', 'answer': '', 'difficulty': ''}
            for name, value in part.items():
                if name == 'answer':
                    value = escape_answer_note_parens(value)
                if n <= 3:
                    setattr(question, 'part{0}_{1}'.format(n, name), value)
                else:
                    question.set_extra_part(n, name, value)
    for name, value in fields.items():
        setattr(question, name, escape_answer_note_parens(value) if is_answer_field(name) else value)
    return format_text(question) != before


def skeleton(qset, kind):
    """The empty layout a new question of this kind starts from."""
    if kind == LIGHTNING:
        lines = ['', '']
        for n in range(1, (qset.lightning_parts or 1) + 1):
            lines += ['{0}. '.format(n), 'ANSWER: ']
        return '\n'.join(lines)
    if kind == RELATED:
        return '\nANSWER: \nBONUS: \nANSWER: '
    return 'BONUS: \nANSWER: '


#########################################################################
# Checking
#########################################################################

def problem(question):
    """(field, value, reason) for the first thing that stops a special question
    being saved, or None."""
    from .utils import special_character_imbalance_reason
    if question.kind == LIGHTNING:
        if not question.title:
            return 'title', '', 'The lightning round has no title.'
        if len(question.title) > MAX_TITLE:
            return ('title', question.title,
                    'The title is over {0} characters. The first line is the title and the '
                    'next is the leadin.'.format(MAX_TITLE))
        if len(question.leadin or '') > MAX_LEADIN:
            return ('leadin', question.leadin,
                    'The leadin is over {0} characters.'.format(MAX_LEADIN))
        if not part_count(question):
            return 'parts', '', 'The lightning round has no parts. Number them 1., 2., and so on.'
        if part_count(question) > MAX_PARTS:
            return 'parts', '', 'A lightning round can have at most {0} parts.'.format(MAX_PARTS)
    for field, label in text_fields(question):
        value = getattr(question, field) or ''
        if not value.strip():
            if field == 'leadin':
                continue
            return field, value, '{0} is empty.'.format(label)
        reason = special_character_imbalance_reason(value)
        if reason is not None:
            return field, value, '{0}: {1}'.format(label, reason)
    return None


def part_shortfall(question, qset=None):
    """'8 of 10 parts' when a lightning round isn't the set's length, else ''."""
    if question.kind != LIGHTNING:
        return ''
    want = (qset or question.question_set).lightning_parts
    have = part_count(question)
    return '' if have == want else '{0} of {1} parts'.format(have, want)


#########################################################################
# Printing
#########################################################################

def plain(markup):
    """Text alone, for a title printed in one bold run."""
    from .utils import get_answer_no_formatting
    return get_answer_no_formatting(markup or '').strip()


def body_html(question, prose_html, answer_html, stem_html=None):
    """A special question's HTML, one paragraph with line breaks like an
    ordinary question's. The formatters take raw markup."""
    lines = []
    if question.kind == LIGHTNING:
        if question.title:
            lines.append('<strong>{0}</strong>'.format(prose_html(question.title)))
        if question.leadin:
            lines.append(prose_html(question.leadin))
    for i, (label, text, answer) in enumerate(pairs(question)):
        fmt = stem_html if (stem_html and question.kind == RELATED and i == 0) else prose_html
        lines.append((label + ' ' if label else '') + fmt(text))
        lines.append('ANSWER: ' + answer_html(answer))
    return '<p>' + '<br />'.join(lines) + '</p>'


def history_html(row):
    from .utils import get_formatted_question_html, label_html
    body = body_html(
        row, lambda t: get_formatted_question_html(t, False, True, False, False),
        lambda t: get_formatted_question_html(t, True, True, False, False),
        lambda t: get_formatted_question_html(t, False, True, False, True))
    return body[:-4] + '<br />Changed by <strong>' + label_html(row.changer) + \
        '</strong> on <strong>' + str(row.change_date) + '</strong></p>'


#########################################################################
# A set's spreadsheet
#########################################################################

def sheet_columns(kind, parts=MAX_PARTS):
    """[(column heading, field)] for one kind's section of the CSV export. The
    first heading names the section, so the import knows it again."""
    if kind == RELATED:
        return [('Related Tossup', 'tossup_text'), ('Answer', 'tossup_answer'),
                ('Related Bonus', 'bonus_text'), ('Bonus Answer', 'bonus_answer')]
    if kind == SINGLE:
        return [('Single-Part Bonus', 'part1_text'), ('Answer', 'part1_answer'),
                ('Difficulty', 'part1_difficulty')]
    out = [('Lightning Round Title', 'title'), ('Leadin', 'leadin')]
    for n in range(1, parts + 1):
        out += [('Part {0}'.format(n), 'part{0}_text'.format(n)),
                ('Answer {0}'.format(n), 'part{0}_answer'.format(n)),
                ('Part {0} Difficulty'.format(n), 'part{0}_difficulty'.format(n))]
    return out


#########################################################################
# Reading them out of a pasted document
#########################################################################

class Found(object):
    """One special question found in pasted text."""

    def __init__(self, kind, lines):
        text = '\n'.join(lines)
        tag = None
        for m in _CATEGORY_RE.finditer(text):
            tag = m
            break
        self.kind = kind
        self.category = tag.group(1).strip() if tag else ''
        self.text = _CATEGORY_RE.sub('', text) if tag else text


def _is_acf_part(line):
    return _ACF_PART_RE.match(line) is not None


def extract(lines, qset):
    """Take the special questions a set allows out of typed lines.

    -> (the remaining lines, [Found]). With no special types switched on the
    lines come back as they were.

    A "BONUS:" line straight under a tossup's answer makes the two a related
    pair. After a blank line it stands alone, when the set takes single-part
    bonuses; when it only takes pairs, the blank line is ignored."""
    lines = list(lines)
    kinds = {k.key for k in enabled_kinds(qset)}
    if not kinds:
        return lines, []

    found, out = [], []
    pending = []            # lines since the last finished question
    i = 0

    def flush():
        out.extend(pending)
        del pending[:]

    while i < len(lines):
        line = lines[i]

        if _SPECIAL_SECTION_RE.match(line):
            i += 1
            continue

        if LIGHTNING in kinds and _starts_lightning(lines, i, pending):
            end = _lightning_end(lines, i)
            head = _headings(pending)
            del pending[:]
            found.append(Found(LIGHTNING, head + lines[i:end]))
            i = end
            continue

        if _bonus(line) is not None and _answer_follows(lines, i):
            end = _after_answer(lines, i)
            stem = _tossup_above(out, pending)
            gap = bool(pending or out) and not (lines[i - 1].strip() if i else '')
            pair = stem is not None and RELATED in kinds and (not gap or SINGLE not in kinds)
            if pair:
                rows = out[stem:] + pending
                del out[stem:]
                del pending[:]
                found.append(Found(RELATED, [x for x in rows if x.strip()] + lines[i:end]))
                i = end
                continue
            if SINGLE in kinds:
                flush()
                found.append(Found(SINGLE, lines[i:end]))
                # Without it the line after would read as more of what came before
                out.append('')
                i = end
                continue

        pending.append(line)
        if _answer(line) is not None:
            flush()
        i += 1
    flush()
    return out, found


def _headings(pending):
    """The lines that could be a lightning round's title and leadin: not a
    section heading, nor the last question's credit line."""
    return [x for x in pending if x.strip() and not _SECTION_RE.match(x)
            and not x.strip().startswith('<')]


def _starts_lightning(lines, i, pending):
    """A "1." under a heading of its own, answered, with a "2." to follow. A
    numbered list of tossups has no heading above its first question, or only
    "Tossups"."""
    part = _part(lines[i])
    if not part or part[0] != 1:
        return False
    head = _headings(pending)
    if not head or len(head) > 6 or any(_is_acf_part(x) for x in head):
        return False
    answered = False
    for line in lines[i + 1:]:
        if _answer(line) is not None:
            answered = True
        elif _part(line) and answered:
            return _part(line)[0] == 2
        elif answered and line.strip():
            return False
    return False


def _lightning_end(lines, i):
    """The index after a lightning round's last answer line."""
    expected, end, j = 1, i, i
    while j < len(lines):
        part = _part(lines[j])
        if part and part[0] == expected and (expected == 1 or end > i):
            expected += 1
            j = _after_answer(lines, j)
            end = j
            while j < len(lines) and not lines[j].strip():
                j += 1
            continue
        break
    return end


def _answer_follows(lines, i):
    for line in lines[i + 1:]:
        if _answer(line) is not None:
            return True
        if _bonus(line) is not None or _is_acf_part(line):
            return False
    return False


def _after_answer(lines, i):
    """The index after the answer line that closes what starts at `i`."""
    for j in range(i + 1, len(lines)):
        if _answer(lines[j]) is not None:
            return j + 1
    return len(lines)


def _tossup_above(out, pending):
    """Where in `out` the tossup just before this point starts, or None."""
    if any(x.strip() for x in pending):
        return None
    j = len(out) - 1
    while j >= 0 and not out[j].strip():
        j -= 1
    if j < 0 or _answer(out[j]) is None:
        return None
    start = j
    while start > 0 and _answer(out[start - 1]) is None:
        start -= 1
    rows = out[start:j]
    if not any(x.strip() for x in rows) or any(_is_acf_part(x) for x in rows):
        return None
    return start


#########################################################################
# Searching
#########################################################################

def kinds_by_set(question_sets):
    """{set id: [kind keys its pages mention]} over many sets at once, sets with
    none left out. See shown_kinds."""
    from .models import Bonus, Tossup
    question_sets = list(question_sets)
    used = {s.id: {k.key for k in enabled_kinds(s)} for s in question_sets}
    for model in (Tossup, Bonus):
        for set_id, kind in (model.every.filter(question_set_id__in=list(used)).exclude(kind='')
                             .order_by().values_list('question_set_id', 'kind').distinct()):
            used[set_id].add(kind)
    return {set_id: [k.key for k in KINDS if k.key in keys] for set_id, keys in used.items() if keys}


def search_querysets(types, exact):
    """[('tossup' or 'bonus', queryset)] for the question types a search asks for.
    `exact` says the search offered the special types by name; when it didn't, they
    are found along with the tossups and bonuses they are kept with."""
    from .models import Bonus, Tossup
    out = []
    for base, model in (('tossup', Tossup), ('bonus', Bonus)):
        if exact:
            keys = [''] if base in types else []
            keys += [k.key for k in KINDS if k.base == base and k.key in types]
            if keys:
                out.append((base, model.every.filter(kind__in=keys)))
        elif base in types:
            out.append((base, model.every.all()))
    return out


def tally(questions):
    """'2 tossups', '1 bonus' and so on for a list of results: always tossups and
    bonuses, and a special type when there are any."""
    counts = {}
    for q in questions:
        counts[slot_type(q)] = counts.get(slot_type(q), 0) + 1
    names = [('tossup', 'tossup', 'tossups'), ('bonus', 'bonus', 'bonuses')] + [
        (k.key, k.label.lower(), k.plural.lower()) for k in KINDS if k.key in counts]
    return ['{0} {1}'.format(counts.get(key, 0), one if counts.get(key) == 1 else many)
            for key, one, many in names]


#########################################################################
# Counting
#########################################################################

def counted(qset):
    """(written, required) over the kinds a set has switched on, for its overall
    completion; what is over one kind's number doesn't stand in for another's."""
    done = required = 0
    for kind in enabled_kinds(qset):
        need = kind.required(qset)
        required += need
        done += min(need, kind.questions(question_set=qset).count())
    return done, required


def progress(qset):
    """How many of each kind a set has against what it asks for, for the pages
    that summarize a set. Empty when the set uses none."""
    out = []
    for kind in shown_kinds(qset):
        need = kind.required(qset)
        have = kind.questions(question_set=qset).count()
        out.append({'kind': kind, 'written': have, 'required': need,
                    'needed': max(0, need - have)})
    return out
