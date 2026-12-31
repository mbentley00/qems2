"""Create a new QuestionSet from an uploaded TSV/CSV in the same format that
export_question_set produces: a tossup section, a bonus section, and a
distribution section, each introduced by its header row and separated by a
blank row. Comments (including threaded replies) and category tags are
recreated, and the new set's questions are pushed into the search index.

Wired up in views.import_set, open to anyone allowed to create a set (and,
for an existing set, to its owners and editors). Only an administrator's
import makes placeholder accounts.
"""

import csv
import io
import re

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.contrib.sites.models import Site
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django_comments.models import Comment

from qems2.qsub.models import (QuestionSet, Distribution, DistributionEntry,
                               SetWideDistributionEntry, Tossup, Bonus,
                               QuestionType, CommentReply, Writer, CategoryTag, QuestionHistory)
from qems2.qsub.utils import (ACF_STYLE_TOSSUP, ACF_STYLE_BONUS,
                              QUESTION_CREATE)
from qems2.qsub import signals as qems_signals
from qems2.qsub import distribution_lines, special_questions


TOSSUP_HEADER = 'Tossup Question'
BONUS_HEADER = 'Bonus Leadin'
REPLY_PREFIX = '  > '


class SetImportError(Exception):
    pass


def _to_bool(val):
    return str(val).strip().lower() in ('true', '1', 'yes', 'on')


def _to_int(val, default=0):
    try:
        return int(str(val).strip())
    except (ValueError, TypeError):
        return default


def _difficulty(val):
    """Bonus part difficulty is a CharField(max_length=1) limited to e/m/h.
    Postgres rejects anything longer (SQLite silently truncates), so pull the
    difficulty letter out of whatever the column holds (e.g. 'e', 'E', '10e')
    and otherwise return ''."""
    text = (val or '').strip().lower()
    if text in ('e', 'm', 'h'):
        return text
    for ch in text:
        if ch in 'emh':
            return ch
    return ''


def _clamp(val, max_length):
    """Truncate a value to fit a CharField, since Postgres errors on overflow."""
    text = val if val is not None else ''
    return text[:max_length]


def _row_is_blank(row):
    return not row or all((cell or '').strip() == '' for cell in row)


def _split_sections(rows):
    """Bucket data rows into tossup/bonus/distribution sections by their header
    rows, and capture each section's header so columns can be read by name
    (export formats differ: older files lack the per-part difficulty columns)."""
    sections = {'tossup': [], 'bonus': [], 'dist': []}
    headers = {'tossup': [], 'bonus': [], 'dist': []}
    special = {}
    for kind in special_questions.KINDS:
        special[special_questions.sheet_columns(kind.key)[0][0]] = kind.key
        sections[kind.key], headers[kind.key] = [], []
    current = None
    for row in rows:
        if _row_is_blank(row):
            current = None
            continue
        head = (row[0] or '').strip()
        if head == TOSSUP_HEADER:
            current = 'tossup'
            headers['tossup'] = row
            continue
        if head == BONUS_HEADER:
            current = 'bonus'
            headers['bonus'] = row
            continue
        if head in special:
            current = special[head]
            headers[current] = row
            continue
        if head == 'Category' and len(row) >= 2 and (row[1] or '').strip() == 'Subcategory':
            current = 'dist'
            headers['dist'] = row
            continue
        if current is not None:
            sections[current].append(row)
    return sections, headers


def _special_question(kind, row, cmap):
    """An unsaved special question from its row (special_questions.sheet_columns)."""
    question = kind.model(kind=kind.key)
    parts = {}
    for heading, field in special_questions.sheet_columns(kind.key):
        value = _cell(row, cmap, heading)
        if field.endswith('_difficulty'):
            value = _difficulty(value)
        n = re.match(r'part(\d+)_(\w+)$', field)
        if n and int(n.group(1)) > 3:
            parts.setdefault(int(n.group(1)), {})[n.group(2)] = value
        else:
            setattr(question, field, value)
    for n in sorted(parts):
        if any(parts[n].values()):
            for name, value in parts[n].items():
                question.set_extra_part(n, name, value)
    problem = special_questions.problem(question)
    if problem:
        raise ValueError(problem[2])
    return question


def _col_map(header_row):
    """Map normalized column name -> index for a section's header row."""
    return {(h or '').strip().lower(): i for i, h in enumerate(header_row)}


def _cell(row, colmap, name, default=''):
    """Read a field from a row by column name, tolerant of missing columns."""
    idx = colmap.get(name.strip().lower())
    if idx is None or idx >= len(row):
        return default
    val = row[idx]
    return val if val is not None else default


def _parse_comment_cell(cell):
    """Parse an exported comment cell into [(username, text, is_reply), ...].
    Export format: top-level "user: text", replies "  > user: text", joined
    by "||"."""
    cell = cell or ''
    parsed = []
    for piece in cell.split('||'):
        if not piece.strip():
            continue
        if piece.startswith(REPLY_PREFIX):
            is_reply = True
            body = piece[len(REPLY_PREFIX):]
        else:
            is_reply = False
            body = piece.strip()
        if ': ' in body:
            username, text = body.split(': ', 1)
        else:
            username, text = '', body
        parsed.append((username.strip(), text, is_reply))
    return parsed


def parse_tag_cell(cell):
    """An exported Tags cell -> [(group_name, tag_name), ...].

    Pieces are joined by "||" and spelled "Group: Name", or just "Name" when
    the tag has no group -- the same shape as the Comments column.
    """
    out = []
    for piece in (cell or '').split('||'):
        piece = piece.strip()
        if not piece:
            continue
        if ': ' in piece:
            group, name = piece.split(': ', 1)
            out.append((group.strip(), name.strip()))
        else:
            out.append(('', piece))
    return out


def resolve_tag(qset, group, name, question_path, cache):
    """The CategoryTag this piece means, creating it if the set has no such tag.

    A set can hold the same tag name under more than one category, so the one
    whose path matches the question wins, then a set-wide one, then whatever
    is left. A tag that has to be created is created set-wide: a tag arriving
    with a question rather than with the distribution is the kind that applies
    across categories, and it can always be given a category afterwards.
    """
    key = (group, name)
    if key in cache:
        candidates = cache[key]
    else:
        candidates = list(CategoryTag.objects.filter(question_set=qset, name=name))
        # A name written with a colon in it ("Note: read carefully") splits
        # wrongly, so fall back to matching the whole piece as the name.
        if not candidates and group:
            whole = '{0}: {1}'.format(group, name)
            candidates = list(CategoryTag.objects.filter(question_set=qset, name=whole))
            if candidates:
                cache[(group, name)] = candidates
                return candidates[0]
        if group:
            grouped = [t for t in candidates if (t.group_name or '') == group]
            if grouped:
                candidates = grouped
        cache[key] = candidates
    if not candidates:
        tag = CategoryTag.objects.create(
            question_set=qset, category_path='', group_name=group[:100], name=name[:200])
        cache[key] = [tag]
        return tag
    for tag in candidates:
        if question_path and tag.category_path == question_path:
            return tag
    for tag in candidates:
        if not tag.category_path:
            return tag
    return candidates[0]


def apply_tags(qset, question, is_tossup, cell, cache):
    """Attach the tags named in an exported Tags cell. Returns how many."""
    n = 0
    for group, name in parse_tag_cell(cell):
        tag = resolve_tag(qset, group, name,
                          str(question.category) if question.category_id else '', cache)
        (tag.tossups if is_tossup else tag.bonuses).add(question)
        n += 1
    return n


LEGACY_SUFFIX = '-legacy'


def legacy_username(username):
    """The placeholder name for an imported handle: the handle plus
    ``-legacy``, so a stand-in account is never mistaken for the real person
    of the same name (and never turns up in a picker)."""
    name = (username or '').strip()
    if name.endswith(LEGACY_SUFFIX):
        return name[:150]
    return (name + LEGACY_SUFFIX)[:150]


def _set_member_writers(qset, importer):
    """Who a non-administrator's import may credit: the importer and the people
    already on `qset` (owner, co-owners, editors, writers) -- just the importer
    for a set the import is creating.

    Matching an imported name against every account on the site guesses: a
    common name, or a handle someone else happens to hold, would hand the
    question (or put the comment) under a stranger's name, in a set they never
    joined. An administrator's import still matches site-wide; anyone else's
    credits a name it can't place among the set's own people by text instead."""
    if qset is None:
        return Writer.objects.filter(id=importer.id).select_related('user')
    return Writer.objects.filter(
        Q(id=importer.id) | Q(id=qset.owner_id) | Q(co_owned_sets=qset)
        | Q(question_set_editor=qset) | Q(question_set_writer=qset)
    ).distinct().select_related('user')


def _user_resolver(fallback_user, create_accounts=True, members=None):
    """Returns a function that maps an exported username to a User, creating an
    inactive placeholder for unknown commenters (preserving attribution), and
    caching results.

    An account that already exists under the exported handle is a real person
    and is used as-is. Otherwise the placeholder is named ``<handle>-legacy``,
    the same convention imported authors use, and a re-import finds it again
    rather than making a second one.

    `members` (Writers), when given, is the only pool an existing account is
    matched from; see _set_member_writers."""
    cache = {}
    member_user_ids = (None if members is None
                       else set(w.user_id for w in members))

    def resolve(username):
        if not username:
            return fallback_user
        if username in cache:
            return cache[username]
        username = username[:150]
        user = (User.objects.filter(username=username).first()
                or User.objects.filter(username=legacy_username(username)).first())
        if (user is not None and member_user_ids is not None
                and user.id not in member_user_ids):
            user = None
        if user is None and not create_accounts:
            # Someone who isn't an administrator is importing: no accounts are
            # made for them. The comment is theirs, and says who wrote it.
            user = fallback_user
            resolve.unknown.add(username)
        elif user is None:
            try:
                # Its own savepoint: on Postgres a failed INSERT leaves the
                # import's whole transaction unusable until rolled back.
                with transaction.atomic():
                    user = User(username=legacy_username(username), is_active=False)
                    user.set_unusable_password()
                    user.save()
            except Exception:
                user = fallback_user
        cache[username] = user
        return user

    resolve.unknown = set()
    return cache, resolve


def _norm_name(s):
    return ' '.join((s or '').split()).lower()


def _make_legacy_writer(author_name):
    """Create (or reuse) an inactive placeholder Writer for an imported author
    with no current account, marked legacy via a '-legacy' username so it's
    clearly distinguishable from a real, current account of the same person."""
    parts = author_name.split()
    first = parts[0] if parts else author_name
    last = ' '.join(parts[1:]) if len(parts) > 1 else ''
    base = re.sub(r'[^A-Za-z0-9._-]+', '-', author_name.strip().lower()).strip('-') or 'author'
    username = '{0}-legacy'.format(base)[:150]
    user = User.objects.filter(username=username).first()
    if user is None:
        try:
            with transaction.atomic():
                user = User(username=username, first_name=first[:150], last_name=last[:150], is_active=False)
                user.set_unusable_password()
                user.save()
        except IntegrityError:
            # Another import made the same placeholder in the meantime.
            user = User.objects.filter(username=username).first()
            if user is None:
                raise
    writer, _ = Writer.objects.get_or_create(user=user)
    return writer


def _author_resolver(owner, create_accounts=True, members=None):
    """Returns (legacy_ids, resolve). resolve(author_name) -> the Writer to
    attribute an imported question to: an existing account whose real name or
    username matches, otherwise a legacy placeholder Writer (whose id is added
    to legacy_ids). Empty author falls back to the importing owner.

    `members` (Writers), when given, is the only pool an existing account is
    matched from; see _set_member_writers."""
    by_name = {}
    pool = Writer.objects.select_related('user').all() if members is None else members
    for w in pool:
        rn = _norm_name(w.get_real_name())
        if rn:
            by_name.setdefault(rn, w)
        un = _norm_name(w.user.username)
        if un:
            by_name.setdefault(un, w)

    cache = {}
    legacy_ids = set()
    uncredited = {}

    def credit(author_name):
        """The "credit to" text for a question whose author has no account
        and couldn't be given one; '' otherwise."""
        key = (author_name or '').strip()
        resolve(key)
        return key[:200] if key in uncredited else ''

    def resolve(author_name):
        key = (author_name or '').strip()
        if not key:
            return owner
        if key in cache:
            return cache[key]
        norm = _norm_name(key)
        writer = by_name.get(norm)
        if writer is None and not create_accounts:
            # No account made: the question is the importer's, credited to
            # the named author in its "credit to" text (see credit()).
            uncredited[key] = True
            cache[key] = owner
            return owner
        if writer is None:
            writer = _make_legacy_writer(key)
            legacy_ids.add(writer.id)
            by_name[norm] = writer  # reuse for other questions by the same author
        cache[key] = writer
        return writer

    resolve.credit = credit
    return legacy_ids, resolve


def _create_comments(question, content_type, site, comment_cell, resolve):
    """Recreate a question's comments and threaded replies. Returns the number
    of comments created."""
    entries = _parse_comment_cell(comment_cell)
    created = 0
    last_top = None
    for username, text, is_reply in entries:
        comment = Comment.objects.create(
            content_type=content_type,
            object_pk=str(question.id),
            site=site,
            user=resolve(username),
            comment=('[{0}] {1}'.format(username, text)
                     if username in getattr(resolve, 'unknown', ()) else text),
            is_public=True,
            is_removed=False,
            submit_date=timezone.now(),
        )
        created += 1
        if is_reply and last_top is not None:
            CommentReply.objects.create(comment=comment, parent=last_top)
        else:
            last_top = comment
    return created


def _build_distribution(dist_rows, qset, merge=False):
    """Create DistributionEntry + SetWideDistributionEntry rows from the
    distribution section, attached to the set's distribution. Returns a
    {str(dist_entry): dist_entry} lookup.

    With `merge`, the set already has a distribution and it is the authority:
    a category it already has is reused as it stands, quotas untouched, and
    only a genuinely new one is added. Importing a second batch must not
    renumber the quotas an editor has set, nor create a duplicate category
    that would split a category's questions in two.
    """
    distribution = qset.distribution
    lookup = {}
    if merge:
        for entry in DistributionEntry.objects.filter(distribution=distribution):
            lookup[str(entry)] = entry
    for row in dist_rows:
        category = (row[0] or '').strip() if len(row) > 0 else ''
        subcategory = (row[1] or '').strip() if len(row) > 1 else ''
        if not category:
            continue
        key = '{0} - {1}'.format(category, subcategory)
        if merge and key in lookup:
            continue
        # Minimums of 0, not nulls: the file says nothing about quotas, and a
        # row of empty boxes is what made an imported distribution refuse to save
        # until every one of them had been filled in. The maximums stay empty,
        # which means no cap rather than a cap of nothing.
        entry = DistributionEntry.objects.create(
            distribution=distribution, category=category, subcategory=subcategory,
            min_tossups=0, min_bonuses=0)
        SetWideDistributionEntry.objects.create(
            question_set=qset, dist_entry=entry,
            num_tossups=_to_int(row[2] if len(row) > 2 else 0),
            num_bonuses=_to_int(row[3] if len(row) > 3 else 0))
        lookup[key] = entry
    return lookup


def import_set_from_file(uploaded_file, set_name, owner, target_set=None, create_accounts=True):
    """Parse uploaded_file into a QuestionSet owned by `owner`.

    With no `target_set` a new set is created and named `set_name`. With one,
    the questions are added to that existing set instead -- which is what makes
    an archive importable a few thousand questions at a time, rather than
    forcing one upload to carry everything or leaving a set per file behind.

    Adding to a set leaves everything already in it alone: its name, its
    quotas, its packets. Categories are matched to the ones it already has and
    only genuinely new ones are created, so a second batch files its questions
    beside the first batch's rather than beside a duplicate category. Tags are
    matched the same way they always were (`resolve_tag`), so a tag sheet
    imported beforehand is picked up rather than duplicated.

    Returns a summary dict. Raises SetImportError on a fatal parse problem."""
    raw = uploaded_file.read()
    if isinstance(raw, bytes):
        raw = raw.decode('utf-8-sig', errors='replace')

    name = (uploaded_file.name or '').lower()
    delimiter = ',' if name.endswith('.csv') else '\t'
    rows = list(csv.reader(io.StringIO(raw), delimiter=delimiter))
    if not rows:
        raise SetImportError('The uploaded file is empty.')

    sections, headers = _split_sections(rows)
    if not any(rows for name, rows in sections.items() if name != 'dist'):
        raise SetImportError(
            'No tossup or bonus rows found. The file must be in the format '
            'produced by "Export" (with "Tossup Question" / "Bonus Leadin" headers).')

    # Read columns by header name so both export layouts work (older files have
    # no per-part difficulty columns, which shifted every later column).
    tmap = _col_map(headers['tossup'])
    bmap = _col_map(headers['bonus'])

    acf_tossup_type = QuestionType.objects.filter(question_type=ACF_STYLE_TOSSUP).first()
    acf_bonus_type = QuestionType.objects.filter(question_type=ACF_STYLE_BONUS).first()

    tossup_ct = ContentType.objects.get_for_model(Tossup)
    bonus_ct = ContentType.objects.get_for_model(Bonus)
    site = Site.objects.get_current()
    members = None if create_accounts else list(_set_member_writers(target_set, owner))
    user_cache, resolve = _user_resolver(owner.user, create_accounts, members)
    legacy_author_ids, resolve_author = _author_resolver(owner, create_accounts, members)

    summary = {'tossups': 0, 'bonuses': 0, 'comments': 0, 'tags': 0, 'errors': [],
               'added_to_existing': target_set is not None,
               'categories_created': 0}
    # (group, name) -> the set's matching tags, so a sheet of thousands of rows
    # resolves each distinct tag once rather than once per question.
    tag_cache = {}
    created_tossups = []
    created_bonuses = []
    parts_seen = 1      # the longest lightning round in the file

    # Search uses Postgres full-text over the maintained search_question_*
    # fields (set in save_question), so there's nothing to index here.
    # No per-save e-mail (nor the thread storm it would spawn) while importing.
    with qems_signals.suppress_email_notifications():
        with transaction.atomic():
            if target_set is not None:
                qset = target_set
                before = DistributionEntry.objects.filter(
                    distribution=qset.distribution).count()
                category_lookup = _build_distribution(sections['dist'], qset, merge=True)
                summary['categories_created'] = DistributionEntry.objects.filter(
                    distribution=qset.distribution).count() - before
            else:
                distribution = Distribution.objects.create(
                    name='{0} (imported)'.format(set_name)[:100],
                    created_by=owner, created_date=timezone.now())
                qset = QuestionSet.objects.create(
                    name=set_name, date=timezone.now().date(), host='', address='',
                    owner=owner, num_packets=0, distribution=distribution)
                # Add the owner as an editor too, matching create_question_set,
                # so the set is editable/deletable from the normal UI (not just
                # admin).
                owner.question_set_editor.add(qset)
                category_lookup = _build_distribution(sections['dist'], qset)
                summary['categories_created'] = len(category_lookup)

            # Pre-create placeholder commenter accounts in the outer transaction
            # (not inside a per-row savepoint), so a row rollback can't leave the
            # user cache pointing at a User that no longer exists.
            special_maps = [(k.key, _col_map(headers[k.key])) for k in special_questions.KINDS]
            for sec, cmap in [('tossup', tmap), ('bonus', bmap)] + special_maps:
                for crow in sections[sec]:
                    for uname, _text, _reply in _parse_comment_cell(_cell(crow, cmap, 'Comments')):
                        resolve(uname)
                    # Pre-create author writers (incl. legacy placeholders) in
                    # the outer transaction so a per-row rollback can't orphan them.
                    resolve_author(_cell(crow, cmap, 'Author'))

            for row in sections['tossup']:
                # Per-row savepoint: a failed row rolls back only itself, so it
                # can't poison the outer transaction (critical on Postgres).
                try:
                    with transaction.atomic():
                        tossup = Tossup(
                            question_set=qset,
                            tossup_text=_cell(row, tmap, 'Tossup Question'),
                            tossup_answer=_cell(row, tmap, 'Answer'),
                            category=category_lookup.get(_cell(row, tmap, 'Category').strip()),
                            author=resolve_author(_cell(row, tmap, 'Author')),
                            author_text=resolve_author.credit(_cell(row, tmap, 'Author')),
                            question_type=acf_tossup_type,
                            question_number=_to_int(_cell(row, tmap, 'Question Number')),
                            edited=_to_bool(_cell(row, tmap, 'Edited')),
                            proofread=bool(_cell(row, tmap, 'Proofreader').strip()),
                            read_carefully=_to_bool(_cell(row, tmap, 'Read Carefully')),
                            locked=False,
                        )
                        tossup.save_question(edit_type=QUESTION_CREATE, changer=owner)
                        n_comments = _create_comments(tossup, tossup_ct, site, _cell(row, tmap, 'Comments'), resolve)
                        n_tags = apply_tags(qset, tossup, True,
                                            _cell(row, tmap, 'Tags'), tag_cache)
                    summary['comments'] += n_comments
                    summary['tags'] += n_tags
                    created_tossups.append(tossup)
                    summary['tossups'] += 1
                except Exception as ex:
                    # A tag this row created went with its savepoint; don't
                    # hand the dead row to the ones after it.
                    tag_cache.clear()
                    summary['errors'].append('Tossup row skipped: {0}'.format(ex))

            for row in sections['bonus']:
                # Per-row savepoint (see tossup loop).
                try:
                    with transaction.atomic():
                        bonus = Bonus(
                            question_set=qset,
                            leadin=_clamp(_cell(row, bmap, 'Bonus Leadin'), 500),
                            part1_text=_cell(row, bmap, 'Bonus Part 1'),
                            part1_answer=_cell(row, bmap, 'Bonus Answer 1'),
                            part1_difficulty=_difficulty(_cell(row, bmap, 'Part 1 Difficulty')),
                            part2_text=_cell(row, bmap, 'Bonus Part 2'),
                            part2_answer=_cell(row, bmap, 'Bonus Answer 2'),
                            part2_difficulty=_difficulty(_cell(row, bmap, 'Part 2 Difficulty')),
                            part3_text=_cell(row, bmap, 'Bonus Part 3'),
                            part3_answer=_cell(row, bmap, 'Bonus Answer 3'),
                            part3_difficulty=_difficulty(_cell(row, bmap, 'Part 3 Difficulty')),
                            category=category_lookup.get(_cell(row, bmap, 'Category').strip()),
                            author=resolve_author(_cell(row, bmap, 'Author')),
                            author_text=resolve_author.credit(_cell(row, bmap, 'Author')),
                            question_type=acf_bonus_type,
                            question_number=_to_int(_cell(row, bmap, 'Question Number')),
                            edited=_to_bool(_cell(row, bmap, 'Edited')),
                            proofread=bool(_cell(row, bmap, 'Proofreader').strip()),
                            read_carefully=_to_bool(_cell(row, bmap, 'Read Carefully')),
                            locked=False,
                        )
                        bonus.save_question(edit_type=QUESTION_CREATE, changer=owner)
                        n_comments = _create_comments(bonus, bonus_ct, site, _cell(row, bmap, 'Comments'), resolve)
                        n_tags = apply_tags(qset, bonus, False,
                                            _cell(row, bmap, 'Tags'), tag_cache)
                    summary['comments'] += n_comments
                    summary['tags'] += n_tags
                    created_bonuses.append(bonus)
                    summary['bonuses'] += 1
                except Exception as ex:
                    tag_cache.clear()
                    summary['errors'].append('Bonus row skipped: {0}'.format(ex))

            for key, cmap in special_maps:
                kind = special_questions.BY_KEY[key]
                made = 0
                for row in sections[key]:
                    try:
                        with transaction.atomic():
                            question = _special_question(kind, row, cmap)
                            question.question_set = qset
                            question.question_type = (acf_tossup_type if kind.base == 'tossup'
                                                      else acf_bonus_type)
                            question.category = category_lookup.get(_cell(row, cmap, 'Category').strip())
                            question.author = resolve_author(_cell(row, cmap, 'Author'))
                            question.author_text = resolve_author.credit(_cell(row, cmap, 'Author'))
                            question.question_number = _to_int(_cell(row, cmap, 'Question Number'))
                            question.edited = _to_bool(_cell(row, cmap, 'Edited'))
                            question.proofread = bool(_cell(row, cmap, 'Proofreader').strip())
                            question.read_carefully = _to_bool(_cell(row, cmap, 'Read Carefully'))
                            question.locked = False
                            question.save_question(edit_type=QUESTION_CREATE, changer=owner)
                            is_tossup = kind.base == 'tossup'
                            n_comments = _create_comments(
                                question, tossup_ct if is_tossup else bonus_ct, site,
                                _cell(row, cmap, 'Comments'), resolve)
                            n_tags = apply_tags(qset, question, is_tossup,
                                                _cell(row, cmap, 'Tags'), tag_cache)
                        summary['comments'] += n_comments
                        summary['tags'] += n_tags
                        summary['tossups' if is_tossup else 'bonuses'] += 1
                        made += 1
                        parts_seen = max(parts_seen, special_questions.part_count(question)) \
                            if key == special_questions.LIGHTNING else parts_seen
                    except Exception as ex:
                        tag_cache.clear()
                        summary['errors'].append('{0} row skipped: {1}'.format(kind.label, ex))
                if made and not kind.enabled(qset):
                    # The file has them, so the set uses them.
                    setattr(qset, kind.enabled_field, True)
                    fields = [kind.enabled_field]
                    if key == special_questions.LIGHTNING:
                        qset.lightning_parts = parts_seen
                        fields.append('lightning_parts')
                    qset.save(update_fields=fields)

            # Estimate a packet count from the volume the set now holds
            # (default 20 questions/packet). Leaving num_packets at 0 would make
            # the packetize page's "recommended per packet" (set total /
            # packets) divide by 1 and show the whole set total per packet.
            # For a set being added to, count what is in it rather than what
            # this file brought, and never shrink a number an editor chose.
            total_t = Tossup.objects.filter(question_set=qset).count()
            total_b = Bonus.objects.filter(question_set=qset).count()
            est_packets = max(1, round(max(total_t, total_b) / 20.0))
            # A per-packet set's packet count is what its totals are built
            # from, so a guess from question volume doesn't get to change it.
            if target_set is None or (est_packets > (qset.num_packets or 0)
                                      and not qset.per_packet_distribution):
                qset.num_packets = est_packets
                qset.save(update_fields=['num_packets'])
            # Categories the file added get their totals from the set's
            # Distribution page, not from the counts in the file.
            distribution_lines.derive(qset)

            summary['question_set'] = qset
            summary['users_created'] = sum(1 for u in user_cache.values()
                                           if u.id and not u.is_active and u != owner.user)
            summary['legacy_authors'] = len(legacy_author_ids)
    return summary


def delete_question_set(qset):
    """Delete a set and all its content. Search is Postgres full-text over the
    questions' own fields, so deleting the rows is all that's needed (no index
    to purge). Also clears the questions' revision history, orphaned comments,
    and the set's distribution."""
    tossup_ct = ContentType.objects.get_for_model(Tossup)
    bonus_ct = ContentType.objects.get_for_model(Bonus)
    tossup_ids = [str(i) for i in Tossup.every.filter(question_set=qset).values_list('id', flat=True)]
    bonus_ids = [str(i) for i in Bonus.every.filter(question_set=qset).values_list('id', flat=True)]

    # Comments are keyed by content type + object id, not a FK, so the cascade
    # won't remove them -- do it explicitly.
    Comment.objects.filter(content_type=tossup_ct, object_pk__in=tossup_ids).delete()
    Comment.objects.filter(content_type=bonus_ct, object_pk__in=bonus_ids).delete()

    # A question points *at* its QuestionHistory, so the cascade runs the wrong
    # way: deleting the questions leaves the history behind, and every revision
    # row under it holds a full copy of the question's text. Left alone, a set
    # imported and deleted twice costs more storage than the set ever did.
    history_ids = set(Tossup.every.filter(question_set=qset)
                      .exclude(question_history=None)
                      .values_list('question_history_id', flat=True))
    history_ids |= set(Bonus.every.filter(question_set=qset)
                       .exclude(question_history=None)
                       .values_list('question_history_id', flat=True))

    distribution = qset.distribution
    with transaction.atomic():
        qset.delete()
        # Only histories nothing else still points at: a question moved between
        # sets keeps the history it arrived with, and that set still needs it.
        if history_ids:
            still_used = set(Tossup.every.filter(question_history_id__in=history_ids)
                             .values_list('question_history_id', flat=True))
            still_used |= set(Bonus.every.filter(question_history_id__in=history_ids)
                              .values_list('question_history_id', flat=True))
            QuestionHistory.objects.filter(
                id__in=history_ids - still_used).delete()
        # Drop the set's distribution unless another set shares it.
        if distribution is not None and not QuestionSet.objects.filter(distribution=distribution).exists():
            distribution.delete()
