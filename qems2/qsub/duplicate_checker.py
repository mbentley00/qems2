import re
import string
from collections import defaultdict

from . import special_questions
from .utils import get_answer_no_formatting, get_primary_answer, strip_markup

# Common English stopwords to exclude from clue comparison. Kept deliberately
# broad: high-frequency, low-specificity words (including quizbowl boilerplate
# and vague qualifiers like "great"/"grand") create a lot of false topic-repeat
# noise, so they're excluded from similarity and topic-term detection.
STOPWORDS = frozenset({
    'a', 'an', 'the', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
    'of', 'with', 'by', 'from', 'is', 'was', 'are', 'were', 'be', 'been',
    'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would',
    'could', 'should', 'may', 'might', 'shall', 'can', 'not', 'no', 'nor',
    'so', 'if', 'then', 'than', 'that', 'this', 'these', 'those', 'it',
    'its', 'he', 'she', 'they', 'them', 'his', 'her', 'their', 'my', 'your',
    'our', 'we', 'you', 'me', 'him', 'us', 'who', 'whom', 'which', 'what',
    'where', 'when', 'how', 'why', 'all', 'each', 'every', 'both', 'few',
    'more', 'most', 'other', 'some', 'such', 'only', 'own', 'same', 'also',
    'as', 'about', 'up', 'out', 'into', 'over', 'after', 'before', 'between',
    'under', 'again', 'further', 'once', 'here', 'there', 'just', 'very',
    'one', 'two', 'name', 'work', 'title', 'answer', 'question', 'bonus',
    'tossup', 'ten', 'points', 'part',
    # Vague qualifiers / high-noise content words
    'great', 'grand', 'first', 'second', 'third', 'last', 'early', 'late',
    'later', 'earlier', 'modern', 'ancient', 'large', 'small', 'big', 'new',
    'old', 'high', 'low', 'long', 'short', 'major', 'minor', 'main', 'whole',
    'many', 'much', 'several', 'various', 'certain', 'another', 'others',
    'first', 'three', 'four', 'five', 'half',
    # Common verbs and connectives that aren't topic-distinctive
    'found', 'founded', 'like', 'made', 'make', 'makes', 'become', 'became',
    'said', 'says', 'including', 'include', 'included', 'includes', 'named',
    'called', 'known', 'know', 'used', 'using', 'often', 'given', 'gives',
    'give', 'take', 'takes', 'taken', 'took', 'while', 'during', 'around',
    'near', 'against', 'among', 'along', 'throughout', 'through', 'within',
    'without', 'because', 'since', 'until', 'upon', 'whose', 'began', 'begin',
    'begun', 'ended', 'ends', 'features', 'feature', 'featured', 'wrote',
    'written', 'describes', 'described', 'depicts', 'depicted', 'contains',
    'created', 'create', 'developed', 'produced', 'appears', 'appeared',
    'became', 'leads', 'leader', 'follows', 'following', 'followed',
    # Common nouns that flood as shared terms
    'time', 'times', 'year', 'years', 'day', 'days', 'world', 'people',
    'area', 'group', 'groups', 'member', 'members', 'form', 'forms', 'type',
    'types', 'way', 'ways', 'place', 'places', 'century', 'centuries',
    'number', 'numbers', 'state', 'states', 'city', 'cities', 'country',
    'countries', 'system', 'systems', 'series', 'event', 'events', 'point',
})

LEADING_ARTICLES = re.compile(r'^(the|a|an)\s+', re.IGNORECASE)
PUNCTUATION_TABLE = str.maketrans('', '', string.punctuation)
PLACEHOLDER_ANSWERS = frozenset({'incomplete'})


def normalize_answer(raw_answer):
    """Normalize an answer for duplicate grouping.

    Pipeline: strip markup/underscores → take primary answer (before '[') →
    lowercase → strip leading articles → strip punctuation → collapse whitespace.
    """
    if not raw_answer:
        return ''
    text = get_answer_no_formatting(raw_answer)
    text = get_primary_answer(text)
    text = text.lower().strip()
    text = LEADING_ARTICLES.sub('', text)
    text = text.translate(PUNCTUATION_TABLE)
    text = ' '.join(text.split())
    # A bonus written with placeholder parts carries "INCOMPLETE" as the answer
    # (thousands of them in some sets). That isn't an answer, so it can't be a
    # repeat of anything; every caller already skips an empty answer.
    if text in PLACEHOLDER_ANSWERS:
        return ''
    return text


def extract_clue_words(text):
    """Extract a set of content words from question text for similarity comparison."""
    if not text:
        return set()
    plain = strip_markup(text).lower()
    plain = plain.translate(PUNCTUATION_TABLE)
    words = plain.split()
    return {w for w in words if len(w) > 3 and w not in STOPWORDS}


def clue_similarity(words_a, words_b):
    """Jaccard similarity between two word sets. Returns float 0.0-1.0."""
    if not words_a or not words_b:
        return 0.0
    intersection = words_a & words_b
    union = words_a | words_b
    return len(intersection) / len(union)


# Severity constants
CRITICAL = 'critical'
WARNING = 'warning'
INFO = 'info'

SEVERITY_ORDER = {CRITICAL: 0, WARNING: 1, INFO: 2}


def _get_category_str(obj):
    """Get a display string for a question's category."""
    if obj.category is not None:
        return str(obj.category)
    return ''


def _with_parts(qset, *related):
    """Every question of a set with parts to look at one by one."""
    from .models import Tossup, Bonus
    yield from Bonus.every.filter(question_set=qset).select_related(*related)
    yield from Tossup.every.filter(question_set=qset, kind=special_questions.RELATED).select_related(*related)


def _parts(question):
    """[(label, answer, text)] for a question's bonus parts. A tossup has none,
    unless it is a related pair."""
    return [p for p in special_questions.labelled_answers(question) if p[0]]


def _qtype(question):
    return 'tossup' if hasattr(question, 'tossup_text') else 'bonus'


def find_duplicates(qset):
    """Find duplicate answers across all questions in a question set.

    Returns a list of duplicate groups sorted by severity (critical first).
    Each group is a dict with:
        - answer: the normalized answer string
        - severity: 'critical', 'warning', or 'info'
        - entries: list of question entry dicts
        - pairs: list of pairwise comparison dicts
    """
    from .models import Tossup, Bonus

    entries = []

    # Collect tossups. author__user, not just author: Writer.__str__ reads
    # its User, so stopping at the Writer costs a query per question -- 10,722
    # of them on the archive, which was most of this function's runtime.
    for tu in Tossup.every.filter(question_set=qset).select_related('category', 'author__user'):
        norm = normalize_answer(tu.tossup_answer)
        if not norm:
            continue
        entries.append({
            'type': 'tossup',
            'id': tu.id,
            'answer_raw': tu.tossup_answer,
            'answer_normalized': norm,
            'text': tu.tossup_text,
            'category_str': _get_category_str(tu),
            'author': str(tu.author),
            'part_label': None,
        })

    # Collect bonus parts, and the follow-ups of related tossup/bonus pairs
    for bonus in _with_parts(qset, 'category', 'author__user'):
        parts = _parts(bonus)
        for part_label, answer, text in parts:
            if not answer:
                continue
            norm = normalize_answer(answer)
            if not norm:
                continue
            entries.append({
                'type': _qtype(bonus),
                'id': bonus.id,
                'answer_raw': answer,
                'answer_normalized': norm,
                'text': text or '',
                'category_str': _get_category_str(bonus),
                'author': str(bonus.author),
                'part_label': part_label,
            })

    # Group by normalized answer
    groups_by_answer = defaultdict(list)
    for entry in entries:
        groups_by_answer[entry['answer_normalized']].append(entry)

    # Comparing every pair in a group is k*(k-1)/2 work, which is fine for the
    # handful of questions that usually share an answer and ruinous for a group
    # that does not. One set had 3,185 questions answering "INCOMPLETE" (the
    # placeholder an unwritten bonus part carries), and the five million pairs
    # that produced were 780 MB of page and most of a three-minute request.
    #
    # Past this many entries the group is reported as a group -- these all share
    # an answer, go and look -- and only the first PAIR_SAMPLE of them are
    # compared, which is enough to say how bad it is.
    PAIR_SAMPLE = 40

    # Build result groups for answers with 2+ entries
    result = []
    for answer, group_entries in groups_by_answer.items():
        if len(group_entries) < 2:
            continue

        sampled = len(group_entries) > PAIR_SAMPLE
        compared = group_entries[:PAIR_SAMPLE] if sampled else group_entries

        # Precompute clue words for each entry
        clue_words = [extract_clue_words(e['text']) for e in compared]

        # Compute pairwise comparisons
        pairs = []
        group_severity = INFO
        for i in range(len(compared)):
            for j in range(i + 1, len(compared)):
                sim = clue_similarity(clue_words[i], clue_words[j])
                same_category = (
                    compared[i]['category_str'] != '' and
                    compared[i]['category_str'] == compared[j]['category_str']
                )

                if sim >= 0.3:
                    pair_severity = CRITICAL
                elif same_category:
                    pair_severity = WARNING
                else:
                    pair_severity = INFO

                # Promote group severity
                if SEVERITY_ORDER[pair_severity] < SEVERITY_ORDER[group_severity]:
                    group_severity = pair_severity

                pairs.append({
                    'entry_a': i,
                    'entry_b': j,
                    'similarity': round(sim, 2),
                    'same_category': same_category,
                    'severity': pair_severity,
                })

        result.append({
            'answer': answer,
            'severity': group_severity,
            'entries': group_entries,
            'pairs': pairs,
            'pairs_sampled': sampled,
            'compared_count': len(compared),
        })

    # Sort by severity (critical first), then by how many questions share the
    # answer (biggest duplicate clusters first within a severity), then answer.
    result.sort(key=lambda g: (SEVERITY_ORDER[g['severity']], -len(g['entries']), g['answer']))
    return result


def answer_norms(question, qtype):
    """The normalized answers a question is matched on: one for a tossup, one
    per non-empty part for a bonus. Works on an unsaved question too."""
    return set(n for n in (normalize_answer(a) for a in special_questions.answers(question)) if n)


def build_answer_index(qset):
    """Map each normalized answer used in `qset` to the saved questions that use
    it (a bonus contributes one entry per part).

    Scanning the set once and reusing the index is what makes checking a whole
    batch of questions affordable -- the upload preview checks every question a
    writer typed, and re-reading the set for each of them does not scale.
    Entries carry a `seq` so lookups can report them in set order.
    """
    from .models import Tossup, Bonus

    index = {}
    seq = 0

    def add(norm, entry):
        index.setdefault(norm, []).append(entry)

    for tu in Tossup.every.filter(question_set=qset).select_related('category', 'author__user', 'packet'):
        n = normalize_answer(tu.tossup_answer)
        if not n:
            continue
        add(n, {'type': 'tossup', 'id': tu.id, 'answer_raw': tu.tossup_answer,
                'category_str': _get_category_str(tu), 'author': str(tu.author),
                'part_label': None, 'seq': seq,
                'packet': tu.packet.packet_name if tu.packet else ''})
        seq += 1

    for bonus in _with_parts(qset, 'category', 'author__user', 'packet'):
        for label, ans, _text in _parts(bonus):
            n = normalize_answer(ans)
            if not n:
                continue
            add(n, {'type': _qtype(bonus), 'id': bonus.id, 'answer_raw': ans,
                    'category_str': _get_category_str(bonus), 'author': str(bonus.author),
                    'part_label': label, 'seq': seq,
                    'packet': bonus.packet.packet_name if bonus.packet else ''})
            seq += 1

    return index


def lookup_answer_matches(index, norms, exclude=None):
    """Entries from `build_answer_index` matching any of `norms`, in set order.

    `exclude` is an optional (qtype, id) pair, so a saved question being checked
    against its own set doesn't report itself.
    """
    hits = {}
    for norm in norms:
        for entry in index.get(norm, ()):
            if exclude is not None and (entry['type'], entry['id']) == exclude:
                continue
            hits[entry['seq']] = entry
    return [hits[seq] for seq in sorted(hits)]


def find_answer_matches(qset, question, qtype):
    """Find other questions in `qset` whose normalized answer matches any answer
    of `question` (a Tossup or Bonus). Used for the "you may have created a
    duplicate" check. Returns a list of lightweight entry dicts.

    One question against one set, so this does NOT go through
    `build_answer_index`: that builds a model instance per question in the set
    (plus its category, author and packet), which on a few thousand questions
    costs most of a second and swamped the edit page. Answers are scanned as
    raw column values, and only the handful that match are loaded properly.
    """
    from .models import Tossup, Bonus

    norms = answer_norms(question, qtype)
    if not norms:
        return []
    qid = getattr(question, 'id', None)
    exclude = (qtype, qid) if qid is not None else None

    hits = []  # (seq, type, id, answer_raw, part_label), in set order
    seq = 0
    for tu_id, answer in Tossup.every.filter(question_set=qset).values_list('id', 'tossup_answer'):
        if normalize_answer(answer) in norms and exclude != ('tossup', tu_id):
            hits.append((seq, 'tossup', tu_id, answer, None))
        seq += 1
    for b_id, a1, a2, a3, extra in Bonus.every.filter(question_set=qset).values_list(
            'id', 'part1_answer', 'part2_answer', 'part3_answer', 'extra_parts'):
        for label, answer in [('Part 1', a1), ('Part 2', a2), ('Part 3', a3)] + [
                ('Part {0}'.format(n), part.get('answer')) for n, part in enumerate(extra or [], 4)]:
            if normalize_answer(answer) in norms and exclude != ('bonus', b_id):
                hits.append((seq, 'bonus', b_id, answer, label))
            seq += 1
    for tu_id, answer in Tossup.every.filter(
            question_set=qset, kind=special_questions.RELATED).values_list('id', 'bonus_answer'):
        if normalize_answer(answer) in norms and exclude != ('tossup', tu_id):
            hits.append((seq, 'tossup', tu_id, answer, 'Bonus'))
        seq += 1
    if not hits:
        return []

    found = {}
    for tu in Tossup.every.filter(
            id__in=[h[2] for h in hits if h[1] == 'tossup']).select_related(
            'category', 'author__user', 'packet'):
        found[('tossup', tu.id)] = tu
    for bonus in Bonus.every.filter(
            id__in=[h[2] for h in hits if h[1] == 'bonus']).select_related(
            'category', 'author__user', 'packet'):
        found[('bonus', bonus.id)] = bonus

    entries = []
    for seq, qt, q_id, answer, label in hits:
        obj = found[(qt, q_id)]
        entries.append({'type': qt, 'id': q_id, 'answer_raw': answer,
                        'category_str': _get_category_str(obj), 'author': str(obj.author),
                        'part_label': label, 'seq': seq,
                        'packet': obj.packet.packet_name if obj.packet else ''})
    return entries


SENTENCE_SPLIT = re.compile(r'[.;!?]+')


def _split_sentences(text):
    """Split question text into sentence-like chunks for clue reuse detection."""
    plain = strip_markup(text).lower()
    sentences = SENTENCE_SPLIT.split(plain)
    return [s.strip() for s in sentences if len(s.strip()) > 20]


def find_internal_issues(qset):
    """Find within-question issues: bonus part answer repeats and tossup clue reuse.

    Returns a list of issue dicts sorted by severity, each with:
        - issue_type: 'bonus_repeat_answer' or 'tossup_clue_reuse'
        - severity: 'critical' or 'warning'
        - question_type: 'bonus' or 'tossup'
        - question_id: int
        - author: str
        - category_str: str
        - description: human-readable explanation
        - details: dict with issue-specific info
    """
    from .models import Tossup, Bonus

    issues = []

    # Check bonuses for repeated part answers
    for bonus in Bonus.every.filter(question_set=qset).select_related('category', 'author__user'):
        parts = []
        for label, answer, _text in _parts(bonus):
            if answer:
                parts.append((label, normalize_answer(answer), answer))

        # Check all pairs of parts for matching normalized answers
        matches = []
        for i in range(len(parts)):
            for j in range(i + 1, len(parts)):
                if parts[i][1] and parts[i][1] == parts[j][1]:
                    matches.append((parts[i][0], parts[j][0], parts[i][2]))

        if matches:
            matched_parts = []
            for a, b, raw in matches:
                matched_parts.append(f'{a} and {b}')
            issues.append({
                'issue_type': 'bonus_repeat_answer',
                'severity': CRITICAL,
                'question_type': 'bonus',
                'question_id': bonus.id,
                'author': str(bonus.author),
                'category_str': _get_category_str(bonus),
                'description': f'Bonus has the same answer for {", ".join(matched_parts)}: '
                               f'"{matches[0][2][:60]}"',
                'details': {
                    'matched_parts': [(a, b, raw) for a, b, raw in matches],
                },
            })

    # Check tossups for clue reuse (repeated content across sentences)
    for tu in Tossup.every.filter(question_set=qset).select_related('category', 'author__user'):
        sentences = _split_sentences(tu.tossup_text)
        if len(sentences) < 2:
            continue

        sent_words = [extract_clue_words(s) for s in sentences]
        reused_pairs = []
        for i in range(len(sent_words)):
            for j in range(i + 1, len(sent_words)):
                sim = clue_similarity(sent_words[i], sent_words[j])
                if sim >= 0.3:
                    reused_pairs.append((i + 1, j + 1, sim))

        if reused_pairs:
            pair_strs = [f'sentences {a} and {b} ({int(s * 100)}% overlap)'
                         for a, b, s in reused_pairs]
            issues.append({
                'issue_type': 'tossup_clue_reuse',
                'severity': WARNING,
                'question_type': 'tossup',
                'question_id': tu.id,
                'author': str(tu.author),
                'category_str': _get_category_str(tu),
                'description': f'Tossup has similar clues in {", ".join(pair_strs)}',
                'details': {
                    'reused_pairs': reused_pairs,
                    'answer': tu.tossup_answer[:80],
                },
            })

    issues.sort(key=lambda i: (SEVERITY_ORDER[i['severity']], i['question_type']))
    return issues


#########################################################################
# Topic repeat checker
#
# Beyond exact duplicate answers (find_duplicates), flag questions that
# repeat very specific topics:
#   - containment: one answer is wholly contained in another
#     ("Jericho" vs "Battle of Jericho")
#   - shared rare term: two different answers share a distinctive token
#     ("Jose Saramago" vs "Blindness [by Saramago]")
#   - mention: an answer appears verbatim in another question's text
#########################################################################

def _plain_words(text):
    """Lowercased, punctuation-free rendering of question text."""
    if not text:
        return ''
    plain = strip_markup(text).lower().translate(PUNCTUATION_TABLE)
    return ' '.join(plain.split())


def _distinctive_tokens(norm, min_length=4):
    return [t for t in norm.split()
            if len(t) >= min_length and t not in STOPWORDS and not t.isdigit()]


def _collect_repeat_entries(qset):
    """Answer-line entries with location info for the repeat checker."""
    from .models import Tossup, Bonus

    entries = []

    def location(question):
        if question.packet is None:
            return 'Unassigned'
        return '{0} #{1}'.format(question.packet.packet_name, question.question_number or '?')

    for tu in Tossup.every.filter(question_set=qset).select_related('category', 'author__user', 'packet'):
        norm = normalize_answer(tu.tossup_answer)
        if not norm:
            continue
        entries.append({
            'type': 'tossup', 'id': tu.id, 'part_label': None,
            'answer_raw': tu.tossup_answer, 'answer_normalized': norm,
            'tokens': frozenset(_distinctive_tokens(norm)),
            'all_tokens': frozenset(w for w in norm.split() if w not in STOPWORDS),
            'text': tu.tossup_text, 'category_str': _get_category_str(tu),
            'author': str(tu.author), 'location': location(tu),
        })

    for bonus in _with_parts(qset, 'category', 'author__user', 'packet'):
        for part_label, answer, text in _parts(bonus):
            norm = normalize_answer(answer) if answer else ''
            if not norm:
                continue
            entries.append({
                'type': _qtype(bonus), 'id': bonus.id, 'part_label': part_label,
                'answer_raw': answer, 'answer_normalized': norm,
                'tokens': frozenset(_distinctive_tokens(norm)),
                'all_tokens': frozenset(w for w in norm.split() if w not in STOPWORDS),
                'text': text or '', 'category_str': _get_category_str(bonus),
                'author': str(bonus.author), 'location': location(bonus),
            })

    for entry in entries:
        preview = strip_markup(entry['text'])
        entry['text_preview'] = preview[:120] + '...' if len(preview) > 120 else preview

    return entries


def _pair_severity(entry_a, entry_b, base, promoted):
    same_cat = (entry_a['category_str'] != '' and
                entry_a['category_str'] == entry_b['category_str'])
    return promoted if same_cat else base


def find_topic_repeats(qset):
    """Find repeated specific topics across different answer lines.

    Returns a list of group dicts: {'kind', 'label', 'severity', 'entries',
    'note'}, sorted by severity.  Pairs whose normalized answers are equal
    are excluded -- find_duplicates already reports those.
    """
    from .models import Tossup, Bonus

    entries = _collect_repeat_entries(qset)

    # Token index for candidate generation, plus per-token document frequency
    # so generic words ("minor", "symphony") don't count as specific topics
    token_index = {}
    for i, entry in enumerate(entries):
        for token in entry['tokens']:
            token_index.setdefault(token, []).append(i)
    token_df = {token: len(set(idxs)) for token, idxs in token_index.items()}

    def same_question(a, b):
        return a['type'] == b['type'] and a['id'] == b['id']

    groups = []
    covered_pairs = set()

    # --- 1. Containment: one answer's tokens are a subset of another's ---
    containment_groups = {}
    checked = set()
    for token, idxs in token_index.items():
        if len(idxs) < 2 or len(idxs) > 50:
            continue
        for x in range(len(idxs)):
            for y in range(x + 1, len(idxs)):
                i, j = idxs[x], idxs[y]
                key = (min(i, j), max(i, j))
                if key in checked:
                    continue
                checked.add(key)
                a, b = entries[i], entries[j]
                if same_question(a, b) or a['answer_normalized'] == b['answer_normalized']:
                    continue
                inner, outer = (a, b) if len(a['all_tokens']) <= len(b['all_tokens']) else (b, a)
                if not inner['all_tokens'] or not inner['all_tokens'] <= outer['all_tokens']:
                    continue
                # The contained answer must carry at least one distinctive
                # (set-rare) token, so "G minor" doesn't match every "minor"
                if not any(token_df.get(t, 0) <= 5 for t in inner['tokens']):
                    continue
                covered_pairs.add(key)
                label = inner['answer_normalized']
                group = containment_groups.setdefault(label, {
                    'kind': 'containment', 'label': label,
                    'severity': INFO, 'members': {}, })
                group['members'][i] = entries[i]
                group['members'][j] = entries[j]
                sev = _pair_severity(a, b, WARNING, CRITICAL)
                if SEVERITY_ORDER[sev] < SEVERITY_ORDER[group['severity']]:
                    group['severity'] = sev

    for label, group in containment_groups.items():
        groups.append({
            'kind': 'Answer contained in another answer',
            'label': label,
            'severity': group['severity'],
            'entries': list(group['members'].values()),
            'note': 'One of these answer lines is wholly contained in the other; '
                    'they may be the same topic.',
        })

    # --- 2. Shared rare term across different answers ---
    for token, idxs in sorted(token_index.items()):
        if len(token) < 5 or len(idxs) < 2 or len(idxs) > 4:
            continue
        distinct = {entries[i]['answer_normalized'] for i in idxs}
        if len(distinct) < 2:
            continue
        member_idx = sorted(set(idxs))
        # Skip if every cross-answer pair is already covered (exact or containment)
        new_pair_severity = None
        for x in range(len(member_idx)):
            for y in range(x + 1, len(member_idx)):
                i, j = member_idx[x], member_idx[y]
                a, b = entries[i], entries[j]
                if same_question(a, b) or a['answer_normalized'] == b['answer_normalized']:
                    continue
                if (min(i, j), max(i, j)) in covered_pairs:
                    continue
                sev = _pair_severity(a, b, INFO, WARNING)
                if new_pair_severity is None or SEVERITY_ORDER[sev] < SEVERITY_ORDER[new_pair_severity]:
                    new_pair_severity = sev
        if new_pair_severity is None:
            continue
        for x in range(len(member_idx)):
            for y in range(x + 1, len(member_idx)):
                covered_pairs.add((member_idx[x], member_idx[y]))
        groups.append({
            'kind': 'Shared specific term',
            'label': token,
            'severity': new_pair_severity,
            'entries': [entries[i] for i in member_idx],
            'note': 'These answer lines share the distinctive term "{0}".'.format(token),
        })

    # --- 3. Answer mentioned in another question's text ---
    question_texts = []
    for tu in Tossup.every.filter(question_set=qset).select_related('category', 'author__user', 'packet'):
        question_texts.append({
            'type': 'tossup', 'id': tu.id, 'part_label': None,
            'plain': ' {0} '.format(_plain_words(' '.join(special_questions.prose(tu)))),
            'answer_raw': tu.tossup_answer,
            'category_str': _get_category_str(tu), 'author': str(tu.author),
            'location': '{0} #{1}'.format(tu.packet.packet_name, tu.question_number) if tu.packet else 'Unassigned',
            'text_preview': '', 'text': tu.tossup_text,
        })
    for bonus in Bonus.every.filter(question_set=qset).select_related('category', 'author__user', 'packet'):
        text = ' '.join(special_questions.prose(bonus))
        question_texts.append({
            'type': 'bonus', 'id': bonus.id, 'part_label': '',
            'plain': ' {0} '.format(_plain_words(text)),
            'answer_raw': bonus.part1_answer,
            'category_str': _get_category_str(bonus), 'author': str(bonus.author),
            'location': '{0} #{1}'.format(bonus.packet.packet_name, bonus.question_number) if bonus.packet else 'Unassigned',
            'text_preview': '', 'text': text,
        })

    # Index question texts by top-level category, with one combined blob per
    # category, so an answer not mentioned anywhere in its category is skipped
    # with a single substring check instead of scanning every question.
    cat_question_texts = defaultdict(list)
    for qt in question_texts:
        top = qt['category_str'].split(' - ')[0] if qt['category_str'] else ''
        cat_question_texts[top].append(qt)
    cat_blob = {top: ' '.join(q['plain'] for q in qts) for top, qts in cat_question_texts.items()}

    seen_mention_labels = set()
    for entry in entries:
        norm = entry['answer_normalized']
        if len(norm) < 6 or not any(len(t) >= 5 for t in entry['tokens']):
            continue
        # Only specific answers: at least one set-rare token, so routine
        # clue vocabulary ("hydrogen", "symphony") doesn't flood the report
        if not any(token_df.get(t, 0) <= 3 and len(t) >= 5 for t in entry['tokens']):
            continue
        if norm in seen_mention_labels:
            continue
        needle = ' {0} '.format(norm)
        entry_top = entry['category_str'].split(' - ')[0] if entry['category_str'] else ''
        # Short-circuit: skip unless the answer appears somewhere in its category
        if not entry_top or needle not in cat_blob.get(entry_top, ''):
            continue
        mentions = [qt for qt in cat_question_texts[entry_top]
                    if needle in qt['plain']
                    and not (qt['type'] == entry['type'] and qt['id'] == entry['id'])]
        if not mentions:
            continue
        seen_mention_labels.add(norm)
        severity = WARNING
        mention_entries = []
        for qt in mentions:
            qt2 = dict(qt)
            preview = strip_markup(qt2['text'])
            qt2['text_preview'] = preview[:120] + '...' if len(preview) > 120 else preview
            qt2['part_label'] = qt2['part_label'] or None
            mention_entries.append(qt2)
        groups.append({
            'kind': 'Answer mentioned in another question',
            'label': norm,
            'severity': severity,
            'entries': [entry] + mention_entries,
            'note': 'The answer "{0}" also appears in the text of the other question(s) below.'.format(norm),
        })

    groups.sort(key=lambda g: (SEVERITY_ORDER[g['severity']], g['kind'], g['label']))
    return groups
