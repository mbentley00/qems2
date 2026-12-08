"""Usage instrumentation: what people use on the site, with no question content.

Two sources feed UsageEvent:

* UsageMiddleware records every resolved request: the view's name, the set id
  if the URL names one, method, status, time taken, whether it was a page load
  or a background call, and whether it came from a phone. Never the path, the
  query string, the body or the referrer.
* static/js/usage.js reports clicks, changes and form submits, naming each
  element only by its data-track / id / name / data-cmd / class or, for a
  link, the first segment of its path. The server keeps an identifier only if
  every word of it appears in the site's own templates or scripts (see
  `_vocabulary`), so anything built from what people have written (a tag, an
  answer, a search) is dropped rather than stored.

The admins' page is /usage/.
"""
import csv
import json
import os
import re
import time
from collections import defaultdict
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db.models import Avg, Count, Max, Q
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.shortcuts import render
from django.urls import get_resolver, URLPattern, URLResolver
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import UsageEvent, QuestionSet

# Background polling would drown out everything people actually do.
SKIP_VIEWS = {
    'usage_beacon', 'serve', 'packet_grid_state', 'packet_revision',
    'packet_mp3_status', 'api_ping',
}

UI_ACTIONS = {'click', 'change', 'submit', 'key'}
UI_KINDS = {'track', 'id', 'name', 'cmd', 'action', 'class', 'link', 'form'}
MAX_BEACON_EVENTS = 40
MAX_BEACON_BYTES = 8000

_MOBILE_RE = re.compile(r'Mobi|Android|iPhone|iPad', re.I)
_WORD_RE = re.compile(r'[A-Za-z_-]+')
_IDENT_RE = re.compile(r'^[A-Za-z0-9_#-]{1,64}$')


def tracking_on():
    return getattr(settings, 'USAGE_TRACKING', False)


def view_name(match):
    """A view's name: its function name, or a class-based view's class."""
    if match is None:
        return ''
    func = match.func
    cls = getattr(func, 'view_class', None)
    if cls is not None:
        return match.url_name or cls.__name__
    return getattr(func, '__name__', '') or match.url_name or ''


def _qset_from(request):
    """The set the URL names, directly or through a packet or question."""
    from .context_processors import _active_set_id
    try:
        return _active_set_id(request)
    except Exception:  # noqa: BLE001
        return None


def _is_admin_site(match):
    return 'admin' in (match.namespaces or []) or match.app_name == 'admin'


class UsageMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        response = self.get_response(request)
        if tracking_on():
            try:
                self._record(request, response, start)
            except Exception:  # noqa: BLE001 - instrumentation must never break a page
                pass
        return response

    @staticmethod
    def _record(request, response, start):
        match = getattr(request, 'resolver_match', None)
        if match is None or request.method in ('HEAD', 'OPTIONS') or _is_admin_site(match):
            return
        name = view_name(match)
        if not name or name in SKIP_VIEWS:
            return
        user = getattr(request, 'user', None)
        dest = request.headers.get('Sec-Fetch-Dest', '')
        UsageEvent.objects.create(
            at=timezone.now(),
            user=user if user is not None and user.is_authenticated else None,
            kind=UsageEvent.VIEW,
            name=name[:100],
            qset_id=_qset_from(request),
            method=request.method[:7],
            status=getattr(response, 'status_code', None),
            ms=int((time.perf_counter() - start) * 1000),
            ajax=bool(request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                      or (dest and dest != 'document')),
            mobile=bool(_MOBILE_RE.search(request.headers.get('User-Agent', ''))),
        )


# ---------------------------------------------------------------------------
# The vocabulary guard

_VOCAB = None
_KNOWN_VIEWS = None


def _source_files():
    here = os.path.dirname(os.path.abspath(__file__))
    roots = [os.path.join(here, 'templates'), os.path.join(here, 'static', 'js')]
    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            for fname in files:
                # Sample questions are content, not code.
                if fname.startswith('example') or not fname.endswith(('.html', '.js')):
                    continue
                yield os.path.join(dirpath, fname)
    yield os.path.join(os.path.dirname(here), 'urls.py')


def _vocabulary():
    """Every word the site's own templates and scripts contain, digits removed."""
    global _VOCAB
    if _VOCAB is None:
        words = set()
        for path in _source_files():
            try:
                with open(path, encoding='utf-8', errors='ignore') as fh:
                    words.update(_WORD_RE.findall(fh.read()))
            except OSError:
                continue
        _VOCAB = words
    return _VOCAB


def known_views():
    """{view name: module} for every view the URL conf routes to, admin aside."""
    global _KNOWN_VIEWS
    if _KNOWN_VIEWS is None:
        found = {}

        def walk(patterns, admin=False):
            for p in patterns:
                if isinstance(p, URLResolver):
                    walk(p.url_patterns, admin or p.app_name == 'admin' or p.namespace == 'admin')
                elif isinstance(p, URLPattern) and not admin:
                    cb = p.callback
                    cls = getattr(cb, 'view_class', None)
                    name = (p.name or cls.__name__) if cls else getattr(cb, '__name__', '')
                    if name and name not in SKIP_VIEWS:
                        found.setdefault(name, getattr(cb, '__module__', ''))
        walk(get_resolver().url_patterns)
        _KNOWN_VIEWS = found
    return _KNOWN_VIEWS


def clean_identifier(raw):
    """`raw` with digit runs as '#', or None unless every word in it is the
    site's own. Element ids built from a question id survive ("reply-form-#");
    anything carrying a word people wrote does not."""
    if not isinstance(raw, str):
        return None
    value = re.sub(r'\d+', '#', raw.strip())
    if not _IDENT_RE.match(value):
        return None
    words = _WORD_RE.findall(value)
    if not words:
        return None
    vocab = _vocabulary()
    if all(w in vocab for w in words):
        return value
    return None


def clean_ui_event(item):
    """[action, "kind:identifier"] -> "action kind:identifier", or None."""
    if not (isinstance(item, (list, tuple)) and len(item) == 2):
        return None
    action, target = item
    if action not in UI_ACTIONS or not isinstance(target, str) or ':' not in target:
        return None
    kind, ident = target.split(':', 1)
    if kind not in UI_KINDS:
        return None
    ident = clean_identifier(ident)
    if ident is None:
        return None
    return '{0} {1}:{2}'.format(action, kind, ident)


@csrf_exempt
@require_POST
def usage_beacon(request):
    """Interaction batches from usage.js (sent with navigator.sendBeacon,
    which can't carry a CSRF header; the worst a forged post can do is add a
    validated click to the counts)."""
    if not tracking_on() or not request.user.is_authenticated:
        return HttpResponse(status=204)
    if len(request.body) > MAX_BEACON_BYTES:
        return HttpResponse(status=413)
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return HttpResponse(status=400)
    if not isinstance(data, dict):
        return HttpResponse(status=400)
    page = data.get('page')
    if page not in known_views():
        return HttpResponse(status=204)
    qset = data.get('qset')
    qset = qset if isinstance(qset, int) and qset > 0 else None
    mobile = bool(_MOBILE_RE.search(request.headers.get('User-Agent', '')))
    now = timezone.now()
    rows = []
    for item in (data.get('events') or [])[:MAX_BEACON_EVENTS]:
        name = clean_ui_event(item)
        if name:
            rows.append(UsageEvent(at=now, user=request.user, kind=UsageEvent.UI, name=name[:100],
                                   page=page, qset_id=qset, mobile=mobile))
    if rows:
        UsageEvent.objects.bulk_create(rows)
    return HttpResponse(status=204)


def usage_page_context(request):
    """Template context for the usage.js include."""
    if not tracking_on():
        return {}
    user = getattr(request, 'user', None)
    if not (user and user.is_authenticated):
        return {}
    name = view_name(getattr(request, 'resolver_match', None))
    if not name or name not in known_views():
        return {}
    return {'usage_page': name, 'usage_qset': _qset_from(request)}


def prune(days=None):
    days = days if days is not None else getattr(settings, 'USAGE_RETENTION_DAYS', 400)
    cutoff = timezone.now() - timedelta(days=days)
    deleted, _ = UsageEvent.objects.filter(at__lt=cutoff).delete()
    return deleted


# ---------------------------------------------------------------------------
# The admins' page

RANGES = [(7, '7 days'), (30, '30 days'), (90, '90 days'), (365, 'Year')]
ROLES = ['Owner', 'Head editor', 'Editor', 'Writer', 'Proofreader', 'Admin', 'Other', 'No set',
         'Signed out']

# First match wins; checked against the view's name.
AREAS = [
    ('Accounts', ('login', 'logout', 'signup', 'password', 'account', 'profile', 'forgot',
                  'settings', 'confirm', 'email')),
    ('Search', ('search',)),
    ('Comments', ('comment', 'thread', 'discord')),
    ('Packets', ('packet', 'packetiz', 'grid', 'tiebreak')),
    ('Distribution', ('distribution', 'categor', 'tag')),
    ('Export', ('export', 'csv', 'pdf', 'docx', 'yapp', 'download', 'mp3')),
    ('Import', ('import', 'upload', 'parse')),
    ('Playtest', ('play', 'buzz', 'bonus_result', 'recap')),
    ('Members', ('member', 'writer', 'editor', 'owner', 'proofreader', 'join', 'role', 'group')),
    ('AI', ('ai_', 'suggest')),
    ('Checks', ('style', 'check', 'duplicate', 'repeat', 'reference', 'pron')),
    ('Questions', ('tossup', 'bonus', 'question', 'history', 'lock', 'revision')),
    ('Sets', ('set',)),
    ('News', ('news',)),
]


def area_of(name):
    low = name.lower()
    for area, keys in AREAS:
        if any(k in low for k in keys):
            return area
    return 'Other'


def _roles_for(pairs):
    """{(user_id, qset_id): role} from today's set membership."""
    qset_ids = {q for _u, q in pairs if q}
    user_ids = {u for u, _q in pairs if u}
    member = {}
    if qset_ids:
        sets = (QuestionSet.objects.filter(id__in=qset_ids)
                .prefetch_related('co_owners', 'head_editors', 'editor', 'writer', 'proofreader')
                .select_related('owner'))
        for qs in sets:
            ranks = [('Proofreader', qs.proofreader.all()), ('Writer', qs.writer.all()),
                     ('Editor', qs.editor.all()), ('Head editor', qs.head_editors.all()),
                     ('Owner', qs.co_owners.all())]
            for role, writers in ranks:  # later, higher roles overwrite
                for w in writers:
                    member[(w.user_id, qs.id)] = role
            if qs.owner_id:
                member[(qs.owner.user_id, qs.id)] = 'Owner'
    supers = set(User.objects.filter(id__in=user_ids, is_superuser=True).values_list('id', flat=True))
    out = {}
    for u, q in pairs:
        if not u:
            out[(u, q)] = 'Signed out'
        elif not q:
            out[(u, q)] = 'No set'
        else:
            out[(u, q)] = member.get((u, q)) or ('Admin' if u in supers else 'Other')
    return out


def _csv(filename, header, rows):
    resp = HttpResponse(content_type='text/csv')
    resp['Content-Disposition'] = 'attachment; filename="{0}"'.format(filename)
    w = csv.writer(resp)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return resp


@login_required
def usage_dashboard(request):
    if not request.user.is_superuser:
        return render(request, 'failure.html',
                      {'message': 'Only a site administrator can see site usage.',
                       'message_class': 'alert-box alert'})

    days = request.GET.get('days', '30')
    days = int(days) if days.isdigit() and int(days) in dict(RANGES) else 30
    since = timezone.now() - timedelta(days=days)
    qset_filter = request.GET.get('qset', '')
    qset_filter = int(qset_filter) if qset_filter.isdigit() else None
    include_admins = request.GET.get('admins') == '1'

    base = UsageEvent.objects.filter(at__gte=since)
    if qset_filter:
        base = base.filter(qset_id=qset_filter)
    if not include_admins:
        base = base.exclude(user__is_superuser=True)
    views = base.filter(kind=UsageEvent.VIEW)
    ui = base.filter(kind=UsageEvent.UI)

    # Features
    feats = list(views.values('name').annotate(
        hits=Count('id'),
        pages=Count('id', filter=Q(ajax=False, method='GET')),
        users=Count('user', distinct=True),
        sets=Count('qset_id', distinct=True),
        mobile=Count('id', filter=Q(mobile=True)),
        errors=Count('id', filter=Q(status__gte=500)),
        avg_ms=Avg('ms'),
        last=Max('at'),
    ).order_by('-hits'))
    for f in feats:
        f['area'] = area_of(f['name'])
        f['mobile_pct'] = round(100.0 * f['mobile'] / f['hits']) if f['hits'] else 0
        f['avg_ms'] = int(f['avg_ms'] or 0)

    # Areas
    area_totals = defaultdict(lambda: {'hits': 0, 'features': 0})
    for f in feats:
        area_totals[f['area']]['hits'] += f['hits']
        area_totals[f['area']]['features'] += 1
    area_users = defaultdict(set)
    for row in views.values('name', 'user_id').distinct():
        if row['user_id']:
            area_users[area_of(row['name'])].add(row['user_id'])
    areas = sorted(({'area': a, 'hits': t['hits'], 'features': t['features'],
                     'users': len(area_users[a])} for a, t in area_totals.items()),
                   key=lambda r: -r['hits'])

    # Roles
    grouped = list(views.values('name', 'user_id', 'qset_id').annotate(n=Count('id')))
    role_of = _roles_for({(g['user_id'], g['qset_id']) for g in grouped})
    by_role = defaultdict(lambda: defaultdict(int))
    role_users = defaultdict(set)
    for g in grouped:
        role = role_of[(g['user_id'], g['qset_id'])]
        by_role[g['name']][role] += g['n']
        if g['user_id']:
            role_users[role].add(g['user_id'])
    roles_present = [r for r in ROLES if any(r in v for v in by_role.values())]
    role_rows = sorted(({'name': n, 'cells': [counts.get(r, 0) for r in roles_present],
                         'total': sum(counts.values())} for n, counts in by_role.items()),
                       key=lambda r: -r['total'])
    role_summary = [{'role': r, 'users': len(role_users[r]),
                     'hits': sum(by_role[n].get(r, 0) for n in by_role)} for r in roles_present]

    # Interactions
    actions = list(ui.values('page', 'name').annotate(
        hits=Count('id'), users=Count('user', distinct=True), last=Max('at')).order_by('-hits'))

    # Daily
    daily = list(base.annotate(day=TruncDate('at')).values('day').annotate(
        requests=Count('id', filter=Q(kind=UsageEvent.VIEW)),
        pages=Count('id', filter=Q(kind=UsageEvent.VIEW, ajax=False, method='GET')),
        actions=Count('id', filter=Q(kind=UsageEvent.UI)),
        users=Count('user', distinct=True),
    ).order_by('day'))
    peak = max([d['users'] for d in daily] or [0]) or 1
    for d in daily:
        d['bar'] = round(100.0 * d['users'] / peak, 1)

    # People
    people = list(base.filter(user__isnull=False).values('user_id', 'user__username').annotate(
        requests=Count('id', filter=Q(kind=UsageEvent.VIEW)),
        actions=Count('id', filter=Q(kind=UsageEvent.UI)),
        days=Count(TruncDate('at'), distinct=True),
        features=Count('name', filter=Q(kind=UsageEvent.VIEW), distinct=True),
        mobile=Count('id', filter=Q(mobile=True)),
        last=Max('at'),
    ).order_by('-days', '-requests')[:200])

    # Never used
    used = {f['name'] for f in feats}
    unused = sorted(({'name': n, 'area': area_of(n)} for n, mod in known_views().items()
                     if n not in used and mod.startswith('qems2.')),
                    key=lambda r: (r['area'], r['name']))

    export = request.GET.get('csv')
    if export == 'features':
        return _csv('usage_features_{0}d.csv'.format(days),
                    ['area', 'view', 'requests', 'page_loads', 'users', 'sets', 'mobile_pct',
                     'errors', 'avg_ms', 'last'],
                    [[f['area'], f['name'], f['hits'], f['pages'], f['users'], f['sets'],
                      f['mobile_pct'], f['errors'], f['avg_ms'], f['last'].isoformat()] for f in feats])
    if export == 'roles':
        return _csv('usage_roles_{0}d.csv'.format(days), ['view'] + roles_present + ['total'],
                    [[r['name']] + r['cells'] + [r['total']] for r in role_rows])
    if export == 'interactions':
        return _csv('usage_interactions_{0}d.csv'.format(days),
                    ['page', 'interaction', 'count', 'users', 'last'],
                    [[a['page'], a['name'], a['hits'], a['users'], a['last'].isoformat()]
                     for a in actions])
    if export == 'people':
        return _csv('usage_people_{0}d.csv'.format(days),
                    ['username', 'days_active', 'requests', 'interactions', 'features', 'mobile',
                     'last'],
                    [[p['user__username'], p['days'], p['requests'], p['actions'], p['features'],
                      p['mobile'], p['last'].isoformat()] for p in people])

    set_choices = (QuestionSet.objects.filter(
        id__in=UsageEvent.objects.filter(at__gte=since, qset_id__isnull=False)
        .values('qset_id').distinct()).order_by('-date', 'name').values('id', 'name'))

    totals = {
        'requests': sum(f['hits'] for f in feats),
        'pages': sum(f['pages'] for f in feats),
        'actions': sum(a['hits'] for a in actions),
        'users': base.filter(user__isnull=False).values('user_id').distinct().count(),
        'sets': views.filter(qset_id__isnull=False).values('qset_id').distinct().count(),
    }
    query = 'days={0}{1}{2}'.format(days, '&qset={0}'.format(qset_filter) if qset_filter else '',
                                     '&admins=1' if include_admins else '')
    return render(request, 'usage.html', {
        'user': request.user.writer, 'days': days, 'ranges': RANGES,
        'qset_filter': qset_filter, 'set_choices': set_choices,
        'include_admins': include_admins, 'query': query,
        'tracking_on': tracking_on(),
        'retention': getattr(settings, 'USAGE_RETENTION_DAYS', 400),
        'totals': totals, 'daily': daily, 'areas': areas, 'feats': feats,
        'roles_present': roles_present, 'role_rows': role_rows, 'role_summary': role_summary,
        'actions': actions[:300], 'people': people, 'unused': unused,
    })
