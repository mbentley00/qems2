"""Advanced search: every question field as a filter, and the columns chosen
by the person searching.

The plain search page asks one question -- "where have we used this word?" --
and lays its results out as the set's own question table. This one is for
the questions a word can't answer: every unedited History tossup in packets
1-4, everything one writer turned in last week, bonuses with no proofreader.
So it filters on fields, the text filters among them, and leaves the layout
to the reader.

Everything here reads GET parameters and returns plain data; the view in
views.py renders it.
"""
from datetime import datetime, time

from django.db.models import Q, TextField
from django.db.models.functions import Cast
from django.utils import timezone

from . import special_questions
from .models import Tossup, Bonus, QuestionSet, CategoryTag, Packet
from .model_utils import QUESTION_LIST_RELATED, QUESTION_LIST_PREFETCH, attach_question_comments
from .utils import search_text

#: (key, label) of every column on offer, in table order. The first block is
#: QuestionSet.QUESTION_TABLE_COLUMNS (rendered by _question_table_cells.html);
#: the rest exist only here.
EXTRA_COLUMNS = [
    ('type', 'Type'),
    ('number', 'No.'),
    ('editor', 'Editor'),
    ('proofreader', 'Proofreader'),
    ('status', 'Status'),
    ('tournament', 'Tournament'),
]


def all_columns():
    base = [(k, label) for k, label, _on in QuestionSet.QUESTION_TABLE_COLUMNS]
    return base + EXTRA_COLUMNS


def chosen_columns(keys, qset):
    """[{'key', 'label'}] for `keys` in table order; the set's own question
    table columns when nothing usable was asked for."""
    offered = all_columns()
    wanted = {k for k in keys if k}
    picked = [{'key': k, 'label': label} for k, label in offered if k in wanted]
    if picked:
        return picked
    return qset.question_table_headers() if qset else [
        {'key': k, 'label': label} for k, label, on in QuestionSet.QUESTION_TABLE_COLUMNS if on]


#: Tri-state status filters: GET name -> model field.
FLAG_FILTERS = [
    ('edited', 'Edited'),
    ('head_edited', 'Head edited'),
    ('proofread', 'Proofread'),
    ('locked', 'Locked'),
    ('read_carefully', 'Read carefully'),
]


#: The power-mark filter (tossups only): GET value -> condition.
POWER_FILTERS = {
    'any': Q(has_power=True) | Q(has_superpower=True),
    'power': Q(has_power=True),
    'superpower': Q(has_superpower=True),
    'none': Q(has_power=False, has_superpower=False),
}


def _person_label(writer):
    u = writer.user
    name = '{0} {1}'.format(u.first_name, u.last_name).strip()
    return '{0} ({1})'.format(name, u.username) if name else u.username


def set_choices(question_sets):
    """Per set: its categories (top level and full), tags, packets and people,
    for the selects that follow the Set select."""
    from .models import DistributionEntry
    out = {}
    sets = list(question_sets.select_related('owner__user'))
    dist_entries = {}
    for dist_id, cat, sub in DistributionEntry.objects.filter(
            distribution_id__in={s.distribution_id for s in sets}).values_list(
            'distribution_id', 'category', 'subcategory'):
        dist_entries.setdefault(dist_id, set()).add((cat, sub))
    for s in sets:
        pairs = dist_entries.get(s.distribution_id, set())
        cats = []
        for top in sorted({c for c, _sub in pairs}):
            cats.append({'value': top, 'label': top})
            for _c, sub in sorted(p for p in pairs if p[0] == top):
                cats.append({'value': '{0} - {1}'.format(top, sub),
                             'label': ' {0}'.format(sub)})
        people = {}
        for w in (list(s.all_owners()) + list(s.editor.all()) + list(s.writer.all())
                  + list(s.proofreader.all())):
            people[w.id] = _person_label(w)
        out[s.id] = {
            'categories': cats,
            'tags': [{'value': t.id, 'label': ('{0}: {1}'.format(t.group_name, t.name)
                                               if t.group_name else t.name)}
                     for t in CategoryTag.objects.filter(question_set=s).order_by('group_name', 'name')],
            'packets': [{'value': p.id, 'label': p.packet_name}
                        for p in Packet.objects.filter(question_set=s)],
            'people': [{'value': wid, 'label': label}
                       for wid, label in sorted(people.items(), key=lambda kv: kv[1].lower())],
        }
    for data in out.values():
        data['packets'].sort(key=lambda p: _natural(p['label']))
    # "All my tournaments": every set's categories and people. A tag or a
    # packet belongs to one set, so there are none to offer across them.
    cats, people = {}, {}
    for data in out.values():
        for c in data['categories']:
            cats[c['value']] = c
        for p in data['people']:
            people[p['value']] = p
    top_first = sorted(cats.values(), key=lambda c: (c['value'].split(' - ')[0],
                                                      ' - ' in c['value'], c['value']))
    out['all'] = {'categories': top_first, 'tags': [], 'packets': [],
                  'people': sorted(people.values(), key=lambda p: p['label'].lower())}
    return out


def _natural(s):
    import re
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r'(\d+)', s or '')]


def _date(value, end=False):
    try:
        d = datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None
    return timezone.make_aware(datetime.combine(d, time.max if end else time.min))


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def run(params, set_ids):
    """The questions matching `params` (a QueryDict) within `set_ids`."""
    wanted = params.get('type', 'both')
    text = search_text(params.get('text', '').strip())
    answer = search_text(params.get('answer', '').strip())
    category = params.get('category', '')
    found = []
    everything = wanted == 'both'
    for kind, qs in special_questions.search_querysets(
            ['tossup', 'bonus'] if everything else [wanted], not everything):
        # Only a bonus has part difficulties, so asking for one rules tossups
        # out; only a tossup carries power marks, so the reverse.
        if kind == 'tossup' and params.get('difficulty', '') in ('e', 'm', 'h'):
            continue
        power = params.get('power', '')
        if kind == 'bonus' and power in POWER_FILTERS:
            continue
        qs = qs.filter(question_set_id__in=set_ids)
        if text:
            qs = qs.filter(Q(search_question_content__icontains=text)
                           | Q(search_question_answers__icontains=text))
        if answer:
            qs = qs.filter(search_question_answers__icontains=answer)
        if category:
            if ' - ' in category:
                cat, sub = category.split(' - ', 1)
                qs = qs.filter(category__category=cat, category__subcategory=sub)
            else:
                qs = qs.filter(category__category=category)
        tag = _int(params.get('tag'))
        if tag:
            qs = qs.filter(category_tags__id=tag)
        for field in ('author', 'editor', 'proofreader'):
            wid = _int(params.get(field))
            if wid:
                qs = qs.filter(**{field + '_id': wid})
        packet = params.get('packet', '')
        if packet == 'none':
            qs = qs.filter(packet__isnull=True)
        elif packet == 'any':
            qs = qs.filter(packet__isnull=False)
        elif _int(packet):
            qs = qs.filter(packet_id=_int(packet))
        for field, _label in FLAG_FILTERS:
            v = params.get(field, '')
            if v in ('yes', 'no'):
                qs = qs.filter(**{field: v == 'yes'})
        for field, name in (('created_date', 'created'), ('last_changed_date', 'modified'),
                            ('edited_date', 'edited_on')):
            start, end = _date(params.get(name + '_from')), _date(params.get(name + '_to'), end=True)
            if start:
                qs = qs.filter(**{field + '__gte': start})
            if end:
                qs = qs.filter(**{field + '__lte': end})
        if kind == 'tossup' and power in POWER_FILTERS:
            qs = qs.filter(POWER_FILTERS[power])
        if kind == 'bonus':
            diff = params.get('difficulty', '')
            if diff in ('e', 'm', 'h'):
                # A lightning round's later parts are in a JSON list
                qs = qs.annotate(later_parts=Cast('extra_parts', TextField())).filter(
                    Q(part1_difficulty=diff) | Q(part2_difficulty=diff) | Q(part3_difficulty=diff)
                    | Q(later_parts__contains='"difficulty": "{0}"'.format(diff)))
        qs = (qs.distinct().select_related(*QUESTION_LIST_RELATED, 'proofreader__user')
              .prefetch_related(*QUESTION_LIST_PREFETCH).prefetch_related('category_tags')
              .order_by('question_set__name', 'packet__packet_name', 'question_number', 'id'))
        found.extend(qs)

    attach_question_comments({q.id: q for q in found if isinstance(q, Tossup)},
                             {q.id: q for q in found if isinstance(q, Bonus)})

    # What the database can't answer: the length is computed, the comments
    # are attached above.
    lo, hi = _int(params.get('length_min')), _int(params.get('length_max'))
    if lo is not None or hi is not None:
        def fits(q):
            n = q.character_count()
            return (lo is None or n >= lo) and (hi is None or n <= hi)
        found = [q for q in found if fits(q)]
    comments = params.get('comments', '')
    if comments in ('yes', 'no'):
        found = [q for q in found if bool(getattr(q, 'cached_comments', None)) == (comments == 'yes')]
    return found


#: GET names that are filters. Anything else (columns, new-tab) is layout, so
#: a URL carrying only layout is a form still to be filled in, not a search.
FILTER_PARAMS = (['text', 'answer', 'category', 'tag', 'author', 'editor', 'proofreader',
                  'packet', 'difficulty', 'power', 'length_min', 'length_max', 'comments']
                 + [f for f, _l in FLAG_FILTERS]
                 + ['{0}_{1}'.format(d, e) for d in ('created', 'modified', 'edited_on')
                    for e in ('from', 'to')])


def has_filters(params):
    return params.get('run') == '1' or any(params.get(p) for p in FILTER_PARAMS)
