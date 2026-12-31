"""Adding and editing the special question types (special_questions.py).

Each is written as one text in one box rather than as a field per part, so one
page serves all three. Everything around the box -- category, author, flags,
tags, comments, suggestions, checks -- is what the tossup and bonus pages use.
"""

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.utils.html import format_html

from . import ai_review, special_questions
from .forms import BonusForm, TossupForm
from .models import QuestionSet, QuestionType
from .utils import (ACF_STYLE_BONUS, ACF_STYLE_TOSSUP, QUESTION_CHANGE, QUESTION_CREATE,
                    QUESTION_EDIT, QUESTION_PROOFREAD, QUESTION_READ_CAREFULLY,
                    InvalidBonus, InvalidTossup)
from . import views

NOT_ALLOWED = {'message': 'You are not authorized to view or edit this question!',
               'message_class': 'alert-box alert'}


def new_question(qset, kind):
    """An unsaved question of a special type."""
    name = ACF_STYLE_TOSSUP if kind.base == 'tossup' else ACF_STYLE_BONUS
    return kind.model(kind=kind.key, question_set=qset, question_number=999,
                      question_type=QuestionType.objects.filter(question_type=name).first())


def _form(kind, question, data=None, **kwargs):
    """The question's own form without its text fields: those come from the
    one box."""
    form = (TossupForm if kind.base == 'tossup' else BonusForm)(data, instance=question, **kwargs)
    for name in list(form.fields):
        if (name.startswith('part') or name in ('leadin', 'tossup_text', 'tossup_answer', 'question_type')) \
                and name != 'packet':
            del form.fields[name]
    return form


@login_required
def add_special(request, qset_id, kind, packet_id=None):
    user = request.user.writer
    qset = get_object_or_404(QuestionSet, id=qset_id)
    kind = special_questions.BY_KEY.get(kind)
    if kind is None or not kind.enabled(qset):
        raise Http404('This set does not use that question type')
    may_place = views._may_edit_set(user, qset)
    if not (may_place or user in qset.writer.all()):
        return render(request, 'failure.html',
                      {'message': 'You are not authorized to add questions to this tournament!',
                       'message_class': 'alert-box warning'})
    # A writer's question is placed by an editor, wherever the link came from.
    if packet_id is not None and not (may_place and qset.packet_set.filter(id=packet_id).exists()):
        packet_id = None

    question = new_question(qset, kind)
    role = 'editor' if may_place else 'writer'
    options = {'qset_id': qset.id, 'packet_id': packet_id, 'role': role, 'writer': user.user.username}
    message = ''
    text = special_questions.skeleton(qset, kind.key)

    if request.method == 'POST':
        text = request.POST.get('special_text', '')
        form = _form(kind, question, request.POST, **options)
        if form.is_valid():
            question = form.save(commit=False)
            chosen = form.cleaned_data.get('packet')
            packet_id = chosen.id if chosen is not None else packet_id
            if question.author is None:
                question.author = user
            question.locked = False
            special_questions.apply_text(question, text)
            try:
                question.is_valid()
                if packet_id:
                    question.packet_id = packet_id
                    question.question_number = views._next_question_number(kind.key, packet_id)
                else:
                    question.question_number = 999
                question.save_question(edit_type=QUESTION_CREATE, changer=user)
                ai_review.queue_review(qset, writer=user, **{
                    'tossups' if kind.base == 'tossup' else 'bonuses': [question]})
                views.save_tag_selection(request, qset, question, question.category,
                                         is_tossup=kind.base == 'tossup')
                cache.clear()
                return HttpResponseRedirect('/edit_{0}/{1}/?new=1'.format(kind.base, question.id))
            except (InvalidTossup, InvalidBonus) as ex:
                message = ex.reason or str(ex)
        else:
            message = format_html('There was an error with the form: {0}', form.errors)
    else:
        form = _form(kind, question, initial=views._add_initial(
            user, qset, None, views._requested_category(qset, request)), **options)

    return render(request, 'add_special.html', {
        'kind': kind, 'form': form, 'special_text': text, 'message': message,
        'message_class': 'alert-box warning', 'qset': qset, 'user': user})


def edit_special(request, question):
    """The edit page for a special question. edit_tossup and edit_bonus hand
    over to it, so its address is the same as any question's."""
    user = request.user.writer
    qset = question.question_set
    kind = special_questions.BY_KEY[question.kind]
    qtype = kind.base
    may_edit_set = views._may_edit_set(user, qset)
    may_edit = may_edit_set or views._is_active_author(user, qset, question)
    if not views._is_set_member(user, qset):
        return render(request, 'failure.html', NOT_ALLOWED)

    role = 'editor' if may_edit_set else 'writer'
    can_change = may_edit and (may_edit_set or not question.locked)
    text = special_questions.format_text(question)
    message, message_class = '', ''
    dup_matches, new_checks = [], None

    if request.method == 'POST' and 'save_as_suggestion' in request.POST:
        note = (request.POST.get('suggestion_note') or '').strip()[:255]
        created = views._record_suggestions(
            qset, question, qtype, user, {'special_text': request.POST.get('special_text', '')}, note)
        return HttpResponseRedirect('/edit_{0}/{1}/?suggested={2}#suggested-changes'.format(
            qtype, question.id, created))

    if request.method == 'POST' and not can_change:
        form = _form(kind, question, qset_id=qset.id, role=role)
        message = ('This question is locked and can only be changed by an editor!' if may_edit
                   else 'You are only authorized to view, not to edit, this question!')
        message_class = 'alert-box warning'
    elif request.method == 'POST':
        was = {f: getattr(question, f) for f in ('edited', 'proofread', 'read_carefully')}
        text = request.POST.get('special_text', '')
        form = _form(kind, question, request.POST, qset_id=qset.id, role=role)
        views._add_co_credit_fields(form, qset, user)
        if form.is_valid():
            for name in ('category', 'packet', 'locked', 'edited', 'proofread', 'read_carefully', 'author'):
                setattr(question, name, form.cleaned_data[name])
            special_questions.apply_text(question, text)
            if qtype == 'tossup':
                question.all_power = 'all_power' in request.POST
            views._apply_head_edit(request, qset, question, user)
            try:
                question.is_valid()
                change = QUESTION_CHANGE
                for name, code in (('edited', QUESTION_EDIT), ('proofread', QUESTION_PROOFREAD),
                                   ('read_carefully', QUESTION_READ_CAREFULLY)):
                    if getattr(question, name) and not was[name]:
                        change = code
                question.save_question(edit_type=change, changer=user)
                views._apply_co_credits(request, form, question)
                views.save_tag_selection(request, qset, question, question.category,
                                         is_tossup=qtype == 'tossup')
                cache.clear()
                text = special_questions.format_text(question)
                message, message_class = 'Your changes have been saved!', 'alert-box success'
                dup_matches = views._post_submit_dup_matches(qset, question, qtype)
            except (InvalidTossup, InvalidBonus) as ex:
                message, message_class = ex.reason or str(ex), 'alert-box warning'
        else:
            message = format_html('There was an error with the form: {0}', form.errors)
            message_class = 'alert-box warning'
    else:
        form = _form(kind, question, qset_id=qset.id, role=role)
        if can_change:
            views._add_co_credit_fields(form, qset, user)
        elif may_edit:
            message = 'This question has been locked by an editor. It cannot be changed except by another editor.'
            message_class = 'alert-box warning'
        if request.GET.get('new'):
            new_checks = views._new_question_checks(qset, question, qtype)
        suggested = request.GET.get('suggested', '')
        if suggested.isdecimal():
            if int(suggested):
                message, message_class = 'Saved as a suggestion for the author or an editor.', 'alert-box success'
            else:
                message = 'No changes were detected, so nothing was suggested.'
                message_class = 'alert-box warning'

    # What is on show, and what the packet links and comments read, is the
    # question as saved -- not the half-applied one a refused save leaves.
    saved = kind.model.every.select_related('packet', 'question_set').get(id=question.id)
    return render(request, 'edit_special.html', {
        'q': saved, 'kind': kind, 'qtype': qtype, 'form': form, 'special_text': text,
        'char_count': saved.character_count(),
        'max_length': qset.max_acf_tossup_length if qtype == 'tossup' else 0,
        'part_shortfall': special_questions.part_shortfall(saved, qset),
        'packet_nav': views._packet_neighbors(saved, qtype),
        'new_checks': new_checks, 'dup_matches': dup_matches,
        'qset': qset, 'packet': saved.packet,
        'available_tags': views.build_tag_checkboxes(qset, saved, saved.category),
        'message': message, 'message_class': message_class,
        'read_only': not can_change, 'role': views.get_role_no_owner(user, qset),
        'playtest': views._question_buzz_data(saved, qtype),
        'discord_threads': saved.discord_threads.order_by('created_date'),
        'user': user,
        **views._constraint_ctx(qset, qtype, saved),
        **views._head_edit_ctx(qset, user),
        **views._suggestion_render_ctx(user, saved, qtype, qset)})
