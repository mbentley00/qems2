"""The packetization template page: upload one, see how it matched, remove it."""

import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render

from . import packet_template as pt
from .models import QuestionSet


def _can_edit(qset, writer):
    return qset.is_owner(writer) or writer in qset.editor.all()


def _preview(rows):
    """A few rows of the example for the page: the first two of each type from
    the first two packets, so it shows the packet and the type changing. The
    first six rows alone are all one packet's tossups."""
    packets, seen, out = [], {}, []
    for row in rows:
        if row[0] not in packets:
            if len(packets) == 2:
                break
            packets.append(row[0])
        key = (row[0], row[2])
        seen[key] = seen.get(key, 0) + 1
        if seen[key] <= 2:
            out.append(row)
    return out


@login_required
def packet_template(request, qset_id):
    user = request.user.writer
    qset = get_object_or_404(QuestionSet, id=qset_id)
    if not _can_edit(qset, user):
        return render(request, 'failure.html',
                      {'message': 'Only an owner or editor can set a packet template.',
                       'message_class': 'alert-box alert'})
    here = '/packet_template/{0}/'.format(qset.id)

    if request.method == 'POST':
        if request.POST.get('action') == 'remove':
            if pt.remove_template(qset):
                cache.clear()
                messages.success(request, 'Removed the packet template. No question was moved.')
            return HttpResponseRedirect(here)
        upload = request.FILES.get('sheet')
        if upload is None:
            messages.error(request, 'Choose a file to upload.')
            return HttpResponseRedirect(here)
        try:
            rows = pt.parse_template_sheet(upload.name, upload.read(),
                                           tossups_only=qset.tossups_only)
        except pt.PacketTemplateError as ex:
            messages.error(request, str(ex))
            return HttpResponseRedirect(here)
        slots, created = pt.save_template(qset, rows, user)
        cache.clear()
        note = 'Saved a template of {0} slot{1} from {2}.'.format(
            slots, '' if slots == 1 else 's', upload.name)
        if created:
            note += ' Created {0} packet{1}.'.format(created, '' if created == 1 else 's')
        messages.success(request, note)
        return HttpResponseRedirect(here)

    example = pt.example_rows(qset)
    return render(request, 'packet_template.html',
                  {'qset': qset, 'user': user,
                   'summary': pt.summary(qset),
                   'columns': example[0], 'example_rows': _preview(example[1:]),
                   'extra_crumb': 'Packet Template', 'extra_crumb_url': here})


@login_required
def packet_template_example(request, qset_id, fmt):
    """A template for this set to fill in: its packets, its slot counts and
    its own category names."""
    user = request.user.writer
    qset = get_object_or_404(QuestionSet, id=qset_id)
    if not _can_edit(qset, user):
        return render(request, 'failure.html',
                      {'message': 'Only an owner or editor can set a packet template.',
                       'message_class': 'alert-box alert'})
    if fmt == 'xlsx':
        resp = HttpResponse(pt.example_xlsx(qset),
                            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    else:
        resp = HttpResponse(pt.example_csv(qset), content_type='text/csv; charset=utf-8')
        fmt = 'csv'
    safe = re.sub(r'[^A-Za-z0-9_-]+', '_', qset.name).strip('_') or 'set'
    resp['Content-Disposition'] = 'attachment; filename="{0}_packet_template.{1}"'.format(safe, fmt)
    return resp
