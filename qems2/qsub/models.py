from __future__ import unicode_literals

from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from allauth.account.signals import password_changed
from django.dispatch import receiver
from django.contrib import messages

from datetime import datetime
from django.utils import timezone
import json

from collections import OrderedDict
from .utils import *
from . import special_questions

# Create your models here.

CATEGORIES = (('S-P', 'Science - physics'),
              ('S-C', 'Science - chemistry'),
              ('S-B', 'Science - biology'),
              ('S-O', 'Science - other'),
              ('L-AM', 'Literature - American'),
              ('L-EU', 'Literature - European'),
              ('L-BR', 'Literature - British'),
              ('L-W', 'Literature - World'),
              ('H-AM', 'History - American'),
              ('H-EU', 'History - European'),
              ('H-W', 'History - World'),
              ('R', 'Religion'),
              ('M', 'Myth'),
              ('P', 'Philosophy'),
              ('FA', 'Fine arts'),
              ('SS', 'Social science'),
              ('G', 'Geography'),
              ('O', 'Other'),
              ('PC', 'Pop culture'))

RELIGION_SUBTYPES = (('R-J', 'Religion - Judaism'),
                     ('R-C', 'Religion - Christianity'),
                     ('R-B', 'Religion - Buddhism'),
                     ('R-H', 'Religion - Hinduism'),
                     ('R-I', 'Religion - Islam'),
                     ('R-O', 'Religion - Other'),)

MYTH_SUBTYPES = (('M-GR', 'Myth - Greek'),
                 ('M-R', 'Myth - Roman'),
                 ('M-N', 'Myth - Norse'),
                 ('M-BR', 'Myth - British Isles'),
                 ('M-EE', 'Myth - Eastern Europe'),
                 ('M-IN', 'Myth - India'),
                 ('M-CH', 'Myth - China'),
                 ('M-JP', 'Myth - Japan'),
                 ('M-O', 'Myth - Other'),)

PHILOSOPHY_SUBTYPES = (('P-AN', 'Philosophy - Analytic'),
                       ('P-CO', 'Philosophy - Continental'),
                       ('P-EN', 'Philosophy - Enlightenment'),
                       ('P-CL', 'Philosophy - Classical'),
                       ('P-O', 'Philosophy - Other'),)

FINE_ARTS_SUBTYPES = (('FA-M', 'Fine arts - Music'),
                      ('FA-SC', 'Fine arts - Sculpture'),
                      ('FA-OP', 'Fine arts - Opera'),
                      ('FA-F', 'Fine arts - Film'),
                      ('FA-P', 'Fine arts - Painting'),
                      ('FA-AR', 'Fine arts - Architecture'),
                      ('FA-O', 'Fine arts - Other'),)

SOCIAL_SCIENCE_SUBTYPES = (('SS-SOC', 'Social science - Sociology'),
                           ('SS-EC', 'Social science - Economics'),
                           ('SS-PS', 'Social science - Psychology'),
                           ('SS-O', 'Social science - Other'),)

LIT_SUBTYPES = (('L-PL', 'Literature - play'),
                ('L-PO', 'Literature - poem'),
                ('L-NO', 'Literature - novel'),
                ('L-CR', 'Literature - criticism'),
                ('L-O', 'Literature - other'),)

SCIENCE_SUBTYPES = (('S-P-QM', 'Science - physics - quantum mechanics'),
                    ('S-P-SM', 'Science - physics - statistical mechanics'),
                    ('S-P-M', 'Science - physics - classical mechanics'),
                    ('S-P-R', 'Science - physics - relativity'),
                    ('S-P-MP', 'Science - physics - mathematical physics'),
                    ('S-P-EM', 'Science - physics - electrodynamics'),
                    ('S-P-SS', 'Science - physics - solid state'),
                    ('S-P-MSC', 'Science - physics - miscellaneous'),
                    ('S-C-O', 'Science - chemistry - organic'),
                    ('S-C-P', 'Science - chemistry - physical'),
                    ('S-C-B', 'Science - chemistry - biochem'),
                    ('S-C-MSC', 'Science - chemistry - miscellaneous'),
                    ('S-B-C', 'Science - biology - biochem'),
                    ('S-B-G', 'Science - biology - genetics'),
                    ('S-B-E', 'Science - biology - evolutionary bio'),
                    ('S-B-MSC', 'Science - biology - miscellaneous'),
                    ('S-O-A', 'Science - other - astronomy'),
                    ('S-O-M', 'Science - other - mathematics'),
                    ('S-O-CS', 'Science - other - computer science'),
                    ('S-O-ENG', 'Science - other - engineering'),
                    ('S-O-ES', 'Science - other - earth science'),)

ACF_DISTRO = OrderedDict([('S', (5, 5)),
                          ('L', (5, 5)),
                          ('H', (5, 5)),
                          ('R', (1, 1)),
                          ('M', (1, 1)),
                          ('P', (1, 1)),
                          ('FA', (3, 3)),
                          ('SS', (1, 1)),
                          ('G', (1, 1)),
                          ('PC', (1, 1))])

class Writer (models.Model):

    user = models.OneToOneField(User, on_delete=models.CASCADE)

    question_set_writer = models.ManyToManyField('QuestionSet', related_name='writer')
    question_set_editor = models.ManyToManyField('QuestionSet', related_name='editor')
    # Proofreaders read a set's questions, comment on them and suggest edits,
    # but never edit a question or write one of their own.
    question_set_proofreader = models.ManyToManyField('QuestionSet', related_name='proofreader',
                                                      blank=True)

    administrator = models.BooleanField(default=False)

    # Lifts the new-account wait for this one person. A brand-new account can't
    # create sets, distributions or role groups for two days (anti-spam); tick
    # this in the Django admin and they can do all three straight away. It's the
    # vouching-for-someone lever: nothing else about the account changes.
    can_create_early = models.BooleanField(default=False)

    # Set by signing up, cleared by clicking the emailed link. Until then the
    # account can't sign in and isn't offered in any list of writers. Untick it
    # in the Django admin for someone whose email never arrives.
    email_unconfirmed = models.BooleanField(default=False)

    send_mail_on_comments = models.BooleanField(default=False)

    # The Discord playtest bot posts its own comments (see DISCORD_BOT_NAME),
    # and a busy playtest can outnumber everything a person writes. Untick this
    # and comment mail covers only what people wrote here; everything else about
    # the bot's comments is unchanged — they still appear on the question.
    email_on_discord_comments = models.BooleanField(default=True)

    # Whether the top-bar search opens its results in a new tab. On by default:
    # you usually search from a question you are in the middle of, and losing
    # that page to the results is the worse trade. Off suits people who search
    # from the sidebar and would rather not collect tabs. Either way the search
    # page itself navigates in place -- a new tab per refinement is nobody's
    # preference.
    search_in_new_tab = models.BooleanField(default=True)

    # Site news. Everything posted after news_seen_at is unread; dismissing the
    # bar or opening the News page moves it to now. The bar is a nudge, not a
    # wall: for the newest unread announcement (news_nudge_id) it counts the
    # pages it has been shown on and when it first appeared, and stops showing
    # after a few of either (see Announcement.NUDGE_*), read or not.
    news_seen_at = models.DateTimeField(null=True, blank=True)
    news_nudge_id = models.PositiveIntegerField(null=True, blank=True)
    news_nudge_count = models.PositiveSmallIntegerField(default=0)
    news_nudge_started = models.DateTimeField(null=True, blank=True)

    # The set this person last moved a question to. The edit page's Move set
    # menu lists it first: moves tend to come in runs to the same place.
    last_move_set = models.ForeignKey('QuestionSet', null=True, blank=True,
                                      on_delete=models.SET_NULL, related_name='+')

    def get_real_name(self):
        return '{0!s} {1!s} '.format(self.user.first_name, self.user.last_name)
        
    def get_last_name(self):
        return self.user.last_name

    def __str__(self):
        return '{0!s} {1!s} ({2!s})'.format(self.user.first_name, self.user.last_name, self.user.username)

def touch_set_activity(qset_id):
    """Note that something happened to a question in this set.

    Read by the nav's activity badge, which is cached: without a stamp to key
    on, a change made a moment ago would not show until the cache expired.
    """
    if not qset_id:
        return
    from django.core.cache import cache
    import time as _time
    cache.set('activityver:{0}'.format(qset_id), repr(_time.time()), 24 * 60 * 60)


def set_activity_version(qset_id):
    """The current stamp for a set, or '-' if nothing has been saved since the
    cache was last cleared."""
    from django.core.cache import cache
    return cache.get('activityver:{0}'.format(qset_id)) or '-'


def split_visible_sets(sets, writer):
    """(the sets `writer` may be told the names of, how many more there are).

    A distribution is shared, so who is building on it is worth knowing before
    changing it -- but a set's name is the set's to publish. Someone on the set,
    or a set that has published itself, is fair to name; anything else is
    counted."""
    if writer is None:
        return [], sets.count()
    visible = sets.filter(
        models.Q(owner=writer) | models.Q(co_owners=writer)
        | models.Q(editor=writer) | models.Q(writer=writer) | models.Q(proofreader=writer)
        | models.Q(public=True, approval_status='approved')
    ).distinct()
    return list(visible.order_by('name')), sets.count() - visible.count()


def describe_sets(sets, writer, limit=3):
    """The same, as a phrase to put in a sentence: a few names and a count of
    whatever `writer` has no business seeing."""
    visible, hidden = split_visible_sets(sets, writer)
    names = sorted((qs.name or 'Untitled') for qs in visible)
    shown, extra = names[:limit], len(names) - limit
    parts = list(shown)
    if extra > 0:
        parts.append('{0} more'.format(extra))
    if hidden:
        parts.append("{0} you can't see".format(hidden))
    return ', '.join(parts) if parts else 'none'


#: The notes a set starts with, one per line. Each set edits its own copy.
DEFAULT_NOTE_TEMPLATES = '\n'.join([
    'Description acceptable.',
    'Two answers required.',
    'Specific term required.',
    'Original-language term required.',
    'English translation acceptable.',
    'Full name required.',
    'Creator and title required.',
    'Pencil and paper ready.',
    'Note to moderator: Read the answerline carefully.',
    'Note to moderator: Read this question slowly.',
])


class QuestionSet (models.Model):
    name = models.CharField(max_length=200)
    date = models.DateField()
    host = models.CharField(max_length=200)
    address = models.TextField(max_length=200)
    owner = models.ForeignKey('Writer', on_delete=models.CASCADE, related_name='owner')
    co_owners = models.ManyToManyField('Writer', related_name='co_owned_sets', blank=True)
    # Head editors are editors (they stay in `editor`, with every right that
    # gives) who can also mark a question head-edited: the pass after the
    # subject editors'. Owners can always do it too.
    head_editors = models.ManyToManyField('Writer', related_name='head_edited_sets', blank=True)
    # Whether questions carry the head-edited status at all. Making someone a
    # head editor turns it on; an owner who head-edits alone turns it on in
    # the settings.
    head_edit_status = models.BooleanField(default=False)
    # When public, the set is listed for all logged-in users, who can request to
    # join it (which emails the owner). It does not grant any access by itself.
    public = models.BooleanField(default=False)

    # Type Questions shows what it parsed and asks for confirmation before
    # anything is saved. For a set whose writers type questions in one at a
    # time, and correctly, that screen is a click between them and the next
    # question. With this on, a batch that parsed cleanly -- no parse error, no
    # missing category, and nothing the set asked to be warned about -- is saved
    # straight away, and the screen still appears the moment there is something
    # on it worth reading. Off by default: the confirmation is what makes a
    # mis-parse recoverable, and a set should choose to give it up.
    skip_type_questions_preview = models.BooleanField(default=False)

    # Front matter for the exported packets, written by the set's owner and
    # printed above the first tossup of each one. Two of them, because the
    # first packet is where a tournament introduces itself -- the whole list of
    # who wrote and edited it -- while every packet after that wants a line or
    # two. An empty first_packet_credits means the first packet is credited like
    # the rest; an empty packet_credits means only the first one is.
    #
    # The text is plain, apart from the {tokens} below, which are filled in at
    # export time so a set that gains a writer does not need its credits
    # rewritten.
    packet_credits = models.TextField(blank=True, default='')
    first_packet_credits = models.TextField(blank=True, default='')

    # (token, label, what it fills in with). The settings page lists these and
    # credit_values() below is what fills them.
    CREDIT_TOKENS = [
        ('{writers}', 'Writers', 'Everyone with a writer role on the set.'),
        ('{editors}', 'Editors', 'Everyone with an editor role on the set.'),
        ('{proofreaders}', 'Proofreaders',
         'Everyone who has marked a question in the set proofread.'),
        ('{authors}', 'Authors',
         'Everyone who actually wrote a question in the set, which is not always '
         'the same list as the writers.'),
        ('{packet_authors}', 'Authors of this packet',
         'Everyone who wrote a question in the packet this is printed in.'),
        ('{owner}', 'Owner', 'Whoever owns the set.'),
        ('{set}', 'Set name', 'The name of the set.'),
        ('{packet}', 'Packet name', 'The name of the packet this is printed in.'),
    ]

    @staticmethod
    def _credit_names(writers):
        """Real names, alphabetically, with the blanks and the duplicates out.
        Takes Writers or names already worked out (strings)."""
        seen = set()
        for writer in writers:
            if writer is None:
                continue
            if isinstance(writer, str):
                name = writer.strip()
            else:
                try:
                    name = (writer.get_real_name() or '').strip()
                except Exception:
                    name = str(writer).strip()
            if name:
                seen.add(name)
        return sorted(seen, key=lambda n: n.lower())

    def credit_values(self, packet=None):
        """What each {token} stands for, as a plain string."""
        related = ('author', 'proofreader')
        prefetch = ('co_authors__user',)
        questions = [q for model in (Tossup, Bonus)
                     for q in model.every.filter(question_set=self)
                     .select_related(*related).prefetch_related(*prefetch)]
        names = self._credit_names
        # Each question's credited names (its freeform credit when it has one,
        # then any co-authors), one person at a time.
        packet_authors = ([n for q in questions if q.packet_id == packet.id
                           for n in q.author_names()]
                          if packet is not None else [])
        return {
            '{writers}': ', '.join(names(self.writer.all())),
            '{editors}': ', '.join(names(self.editor.all())),
            '{proofreaders}': ', '.join(names(
                q.proofreader for q in questions if q.proofread and q.proofreader_id)),
            '{authors}': ', '.join(names(n for q in questions for n in q.author_names())),
            '{packet_authors}': ', '.join(names(packet_authors)),
            '{owner}': ', '.join(names([self.owner])),
            '{set}': self.name or '',
            '{packet}': (packet.packet_name if packet is not None else ''),
        }

    def credits_for_packet(self, packet=None, first=False):
        """The credits to print above this packet's first tossup, tokens filled
        in; '' when there are none to print.

        A line whose every token came back empty is dropped rather than printed
        as a label with nothing after it -- 'Proofreaders:' on a set nobody has
        proofread -- so one set of credits suits a set at any stage of its life.
        A line naming several lists survives as long as one of them has names,
        and a line with no tokens at all is always printed."""
        if first:
            text = self.first_packet_credits or self.packet_credits or ''
        else:
            text = self.packet_credits or ''
        if not text.strip():
            return ''
        values = self.credit_values(packet)
        lines = []
        for line in text.strip().splitlines():
            filled, had_token, filled_any = line, False, False
            for token, value in values.items():
                if token in filled:
                    had_token = True
                    filled_any = filled_any or bool(value)
                    filled = filled.replace(token, value)
            if had_token and not filled_any:
                continue
            lines.append(filled.rstrip())
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        return '\n'.join(lines)

    # An archived set is finished with, but not to be deleted: a tournament that
    # has been played, kept for its questions. It keeps working exactly as it did
    # -- everyone on it can still open, search and export it -- but it stops being
    # offered in the pickers that list your sets (where to move a question to,
    # most of all), and it is listed on the home page under its own heading
    # instead of among the sets still being written.
    archived = models.BooleanField(default=False)

    # Anti-spam review state. A set made by an account too new to create one
    # outright isn't refused — it's created 'pending' and an administrator is
    # emailed to approve it. A pending set belongs to its owner and works
    # normally for them; what it can't do is reach anyone else, so it stays out
    # of the public list and off its own join links until it's approved.
    APPROVAL_APPROVED = 'approved'
    APPROVAL_PENDING = 'pending'
    APPROVAL_DECLINED = 'declined'
    APPROVAL_CHOICES = ((APPROVAL_APPROVED, 'Approved'),
                        (APPROVAL_PENDING, 'Pending review'),
                        (APPROVAL_DECLINED, 'Declined'))
    approval_status = models.CharField(max_length=10, default=APPROVAL_APPROVED,
                                       choices=APPROVAL_CHOICES)
    # When the administrator acted, for the record. Null while pending.
    approval_date = models.DateTimeField(null=True, blank=True)
    # Comma-separated style-check rule codes turned off for this set (e.g. a team
    # that allows contractions). Empty = run every rule the guide enables.
    disabled_style_rules = models.TextField(blank=True, default='')
    num_packets = models.PositiveIntegerField()
    distribution = models.ForeignKey('Distribution', on_delete=models.CASCADE) # TODO: This needs to be deleted eventually
    #teams = models.ForeignKey('Team')
    #tiebreak_dist = models.ForeignKey('TieBreakDistribution')
    max_acf_tossup_length = models.PositiveIntegerField(default=725)
    max_acf_bonus_length = models.PositiveIntegerField(default=650)
    char_count_ignores_pronunciation_guides = models.BooleanField(default=True)

    # When true, only a parenthetical with quotation marks in it — ("DID-er-OW")
    # — is a pronunciation guide; a plain "(see also Wilson)" is ordinary text
    # that renders normally, counts toward the length, and is left alone by the
    # \P rules. Off by default, which is QEMS's long-standing behaviour of
    # treating every parenthetical as a guide.
    guides_require_quotes = models.BooleanField(default=False)
    # The house style for a guide's respelling: ("DID-er-OW") when on, the
    # default, or (DID-er-OW). Decides what the style check's suggested guides
    # look like. Off can't be combined with guides_require_quotes, which would
    # read the set's own guides as plain text (QuestionSetForm.clean).
    pg_quotes = models.BooleanField(default=True)

    # Ready-made notes to the players or moderator, one per line, offered by the
    # editor's Note button so a set words them the same way every time.
    note_templates = models.TextField(blank=True, default=DEFAULT_NOTE_TEMPLATES)

    def note_template_list(self):
        return [line.strip() for line in (self.note_templates or '').splitlines()
                if line.strip()]

    # When true, this is a tossup-only tournament: bonuses are not expected and
    # bonus requirements/UI are suppressed.
    tossups_only = models.BooleanField(default=False)

    # Regular (non-tiebreaker) questions per packet, used by auto-packetization
    tossups_per_packet = models.PositiveIntegerField(default=20)
    bonuses_per_packet = models.PositiveIntegerField(default=20)

    # The per-packet distribution (DistributionLine rows, edited on the
    # Distribution page). While this is off the set runs exactly as it always
    # has, on its set totals and packetizer quotas. Once on, those tables are
    # no longer typed into: they are written from the lines every time the
    # distribution or the set's size changes (distribution_lines.derive).
    # None of these are on QuestionSetForm -- a field the settings form does
    # not render would be saved as off/blank by every settings save.
    per_packet_distribution = models.BooleanField(default=False)
    # Links between the per-packet distribution's top-level lines are worked
    # out from their counts (lines whose shares only make a whole number
    # together); off, each line's `link` is as an editor set it.
    top_links_auto = models.BooleanField(default=True)
    # Tiebreakers ride in every packet, after its regular questions.
    tiebreak_tossups_per_packet = models.PositiveIntegerField(default=0)
    tiebreak_bonuses_per_packet = models.PositiveIntegerField(default=0)
    # Spares for the whole set, written like anything else and never placed.
    extra_tossups = models.PositiveIntegerField(default=0)
    extra_bonuses = models.PositiveIntegerField(default=0)

    # The special question types (see special_questions.py), each off until the
    # set asks for it. They are counted and numbered apart from the tossups and
    # bonuses above.
    lightning_rounds = models.BooleanField(default=False)
    lightning_parts = models.PositiveIntegerField(default=8, blank=True)
    lightning_per_packet = models.PositiveIntegerField(default=1, blank=True)
    related_bonuses = models.BooleanField(default=False)
    related_per_packet = models.PositiveIntegerField(default=1, blank=True)
    single_bonuses = models.BooleanField(default=False)
    single_per_packet = models.PositiveIntegerField(default=1, blank=True)
    lightning_tiebreak_per_packet = models.PositiveIntegerField(default=0)
    related_tiebreak_per_packet = models.PositiveIntegerField(default=0)
    single_tiebreak_per_packet = models.PositiveIntegerField(default=0)
    extra_lightning = models.PositiveIntegerField(default=0)
    extra_related = models.PositiveIntegerField(default=0)
    extra_single = models.PositiveIntegerField(default=0)
    # A custom set's sections, as JSON (see packet_structure.py). Blank for the
    # rest: tossups and bonuses, or tossups only.
    packet_structure = models.TextField(blank=True, default='')

    @property
    def special_kinds(self):
        """The special types this set's pages mention: none, for most sets."""
        return special_questions.shown_kinds(self)

    @property
    def enabled_special_kinds(self):
        return special_questions.enabled_kinds(self)
    # What the set had before it switched (set totals, tiebreak entries and
    # packetizer quotas, by category path), so the switch can be undone.
    # Empty for a set that never switched or was created per packet.
    legacy_requirements = models.TextField(blank=True, default='')

    # When true, tossups may carry a 20-point superpower mark "(+)" (before the
    # 15-point power "(*)"). Off by default: a stray (+) then renders as plain
    # text and never scores 20.
    enable_superpower = models.BooleanField(default=False)

    # "Copy for Discord" spoilers every sentence of a tossup and every line of a
    # bonus. With this on, a bonus's opening -- its leadin and first part, never
    # its answer -- is left readable, the way a playtest channel shows what a
    # question is about before anyone buzzes.
    #
    # Bonuses only. It once did the same to a tossup's first sentence, but the
    # playtest bot (ani-per/playtesting-bot) builds a tossup's clue list out of
    # the ||spoilered|| runs alone, so unspoilered text is not read as an
    # unhidden clue -- it is dropped. That shifted every buzz index by one and
    # inflated the buzz percentages, which are computed over the clues it did
    # see. Tossups are fully spoilered until the bot handles it.
    discord_show_first_clue = models.BooleanField(default=False)
    # How long a ||spoiler|| may run before "Copy for Discord" cuts a sentence
    # at its next clause break, in characters. A channel that wants finer buzz
    # data sets it shorter; one that would rather open whole clues sets it
    # longer. The floor below which a piece is kept with its neighbour instead
    # of standing alone as a fragment follows it down.
    # blank=True, and the form fills the default in: a required number on a
    # settings form is a trap. The set form is posted from more than the one
    # page that renders this input, and a field those posts don't carry fails
    # validation and silently saves nothing -- which is what happened to
    # the packetization counts (see forms.py).
    discord_spoiler_chunk_max = models.PositiveIntegerField(default=160, blank=True)
    # Bold the power region as ONE **...** run spanning its spoilers, rather
    # than bolding each spoiler's own text. Off by default, and deliberately:
    # Discord parses a spoiler as a node of its own, and when the copy was
    # built this way a ** spanning several of them mis-paired -- the bold ran
    # past the power mark and swallowed a ** from the answer line, rendering
    # "Keith Haring [or Keith Allen Haring**]" in a real playtest (fixed in
    # 30ecb48). It is here so a channel can try it against Discord as it
    # renders today; if it behaves, this can become the default.
    discord_bold_power_run = models.BooleanField(default=False)
    # The duplicate and repeat reports read every question in the set and
    # compare them with each other, so what they cost grows with the set. An
    # archive of thousands of questions can afford them; it may also not want
    # them, since "this answer appears twice" is the point of an archive rather
    # than a fault in it. Off means the pages say so instead of running.
    enable_duplicate_checks = models.BooleanField(default=True)
    # A colour for this set's browser tab. Anyone editing two sets at once has
    # two identical tabs; a colour tells them apart without reading the title.
    # Blank means the ordinary icon.
    favicon_color = models.CharField(max_length=7, blank=True, default='')

    # Which columns the category question tables show, as a comma-separated
    # list of the keys below, and whether those tables open in a random order.
    # A set writing to a length limit wants the length column; one that never
    # marks questions proofread does not want an empty Proofread column on
    # every row. Blank means the default set.
    question_table_columns = models.TextField(blank=True, default='')
    question_table_random_order = models.BooleanField(default=False)
    # How many tossups and how many bonuses the set page's Recent Questions
    # tab lists.
    recent_questions_count = models.PositiveIntegerField(default=30, blank=True)

    # (key, label, on by default). Order here is the order on screen.
    QUESTION_TABLE_COLUMNS = [
        ('author', 'Author', True),
        ('preview', 'Preview', True),
        ('answer', 'Answer', True),
        ('category', 'Category', True),
        ('tags', 'Tags', True),
        ('length', 'Length', False),
        ('power', 'Power', False),
        ('packet', 'Packet', True),
        ('created', 'Created', True),
        ('modified', 'Modified', True),
        ('edited', 'Edited', True),
        ('proofread', 'Proofread', True),
        ('head_edited', 'Head edited', False),
        ('comments', 'Comments', True),
        ('last_comment', 'Last Comment', True),
    ]

    def question_table_column_keys(self):
        """The columns to show, in screen order, ignoring anything unknown."""
        known = [k for k, _label, _on in self.QUESTION_TABLE_COLUMNS]
        chosen = (self.question_table_columns or '').strip()
        if not chosen:
            return [k for k, _label, on in self.QUESTION_TABLE_COLUMNS if on]
        wanted = {c.strip() for c in chosen.split(',') if c.strip()}
        return [k for k in known if k in wanted]

    def question_table_column_choices(self):
        """(key, label, shown) for the settings page."""
        shown = set(self.question_table_column_keys())
        return [{'key': k, 'label': label, 'shown': k in shown}
                for k, label, _on in self.QUESTION_TABLE_COLUMNS]

    def question_table_headers(self):
        """The labels to print, in order."""
        labels = dict((k, label) for k, label, _on in self.QUESTION_TABLE_COLUMNS)
        return [{'key': k, 'label': labels[k]} for k in self.question_table_column_keys()]


    # What the settings page offers. Named so the page can label them, and far
    # enough apart to tell apart at sixteen pixels.
    FAVICON_COLORS = [
        ('#5b34d6', 'Purple'), ('#c026d3', 'Fuchsia'), ('#1e3a8a', 'Navy'),
        ('#2563eb', 'Blue'), ('#0891b2', 'Teal'), ('#166534', 'Forest'),
        ('#16a34a', 'Green'), ('#65a30d', 'Lime'), ('#ca8a04', 'Amber'),
        ('#ea580c', 'Orange'), ('#92400e', 'Brown'), ('#dc2626', 'Red'),
        ('#9f1239', 'Maroon'), ('#db2777', 'Pink'), ('#4b5563', 'Slate'),
        ('#111827', 'Black'),
    ]

    def favicon_svg(self):
        """This set's tab icon as an SVG data URI, or '' for the ordinary one.

        The colour goes into markup, so it is checked against the offered list
        rather than trusted: a value that is not one of them is no colour at
        all. That keeps anything else that could be stored in the field out of
        the page.
        """
        colour = (self.favicon_color or '').strip().lower()
        if colour not in {c for c, _label in self.FAVICON_COLORS}:
            return ''
        return (
            "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' "
            "viewBox='0 0 64 64'><rect width='64' height='64' rx='12' fill='%23"
            + colour[1:] +
            "'/><text x='31.4' y='45.9' font-size='42' font-weight='bold' fill='white' "
            "text-anchor='middle' font-family='Arial,sans-serif'>Q</text></svg>")


    # When true, answer lines are recorded as structure - a required primary
    # answer plus optional accepts and directed prompts - instead of only as
    # prose. Off by default. The prose line stays canonical either way, so
    # turning this on never changes what a packet looks like; it adds a
    # structured editor, and derives the structure for questions that arrive as
    # prose. See qsub/answer_structure.py.
    structured_answers = models.BooleanField(default=False)

    # Whether category tag names are printed beside each question in exported
    # packets (Word, PDF, YAPP). On by default. Turning it off hides every tag
    # from every export at once; hiding one tag at a time is CategoryTag's own
    # show_in_output. Neither touches the document view, which always shows the
    # tags -- that is where the people writing the set look at them.
    export_category_tags = models.BooleanField(default=True)

    # Whether submitting typed questions stops to ask about the ones carrying no
    # category tag. On by default: forgetting the tags is the usual way a batch
    # arrives untagged, and the preview is the last screen where ticking one is
    # a click. A set that doesn't use tags -- or tags them later, in bulk, on
    # the Category Tags page -- turns this off and submits without the dialog.
    # It has nothing to do with a question's category, which is required either
    # way and is fixed on the preview itself.
    warn_missing_category_tags = models.BooleanField(default=True)

    # Superuser-only: run an AI review (grammar, style, fact check) on every
    # newly submitted question, in the background. Off by default; it costs
    # API money per question. Kept out of QuestionSetForm so only a superuser
    # can turn it on (edit_question_set saves it separately). See ai_review.py.
    ai_auto_review = models.BooleanField(default=False)

    class Admin: pass

    def is_owner(self, writer):
        """True if the writer is the primary owner or a co-owner of this set."""
        if writer is None:
            return False
        return writer == self.owner or self.co_owners.filter(id=writer.id).exists()

    def is_proofreader(self, writer):
        """True if the writer proofreads this set (and holds no other role)."""
        if writer is None:
            return False
        return self.proofreader.filter(id=writer.id).exists()

    def all_owners(self):
        """The primary owner followed by any co-owners."""
        return [self.owner] + list(self.co_owners.all())

    def is_head_editor(self, writer):
        """True if the writer may mark questions head-edited: a designated
        head editor or an owner. Only meaningful when head_edit_status is on."""
        if writer is None:
            return False
        # Still an editor too: someone taken off the set (by whichever of the
        # several removal paths) keeps no head-editing right from a leftover
        # head_editors row.
        return self.is_owner(writer) or (
            self.head_editors.filter(id=writer.id).exists()
            and self.editor.filter(id=writer.id).exists())

    def disabled_style_rule_set(self):
        """Style-check rule codes turned off for this set."""
        return set(c for c in (self.disabled_style_rules or '').split(',') if c)

    @property
    def pg_missing_hint(self):
        """Whether the style check flags words that may need a pronunciation
        guide (an opt-in rule, stored as "+pg_missing")."""
        return '+pg_missing' in self.disabled_style_rule_set()

    @property
    def awaiting_approval(self):
        """True while an administrator has yet to review this set."""
        return self.approval_status == self.APPROVAL_PENDING

    @property
    def approval_declined(self):
        return self.approval_status == self.APPROVAL_DECLINED

    @property
    def visible_to_strangers(self):
        """True if the set may be shown to, or joined by, people who aren't
        already members. Only an approved set qualifies — that is the whole
        point of holding a new account's first set for review."""
        return self.approval_status == self.APPROVAL_APPROVED

    def __str__(self):
        return '{0!s}'.format(self.name)

class Role(models.Model):

    writer = models.ForeignKey(Writer, on_delete=models.CASCADE)
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    category = models.CharField(max_length=500)
    can_view_others = models.BooleanField(default=False)
    can_edit_others = models.BooleanField(default=False)


class EditorTag(models.Model):
    """A tag on an editor of a set showing what they're responsible for. Either
    a category tag (``category`` is a category-overview path such as "Science"
    or "Science - Physics", so it lines up with the overview rows) or a freeform
    tag (``label`` is arbitrary text). Exactly one of the two is set."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='editor_tags')
    editor = models.ForeignKey(Writer, on_delete=models.CASCADE,
                               related_name='editor_tags')
    category = models.CharField(max_length=500, blank=True, default='')
    label = models.CharField(max_length=200, blank=True, default='')
    created_date = models.DateTimeField(default=timezone.now)

    def is_category(self):
        return bool(self.category)

    def text(self):
        return self.category or self.label

    def __str__(self):
        return '{0}: {1}'.format(self.editor, self.text())

class Packet (models.Model):
    packet_name = models.CharField(max_length=200)
    # A note printed at the top of this packet's exported copy, under the set's
    # credits and above the first tossup: what this packet is, who submitted it,
    # anything a room needs told before it is read. One packet's, where
    # QuestionSet.packet_credits is the whole set's.
    header_note = models.TextField(blank=True, default='')
    date_submitted = models.DateField(auto_now_add=True)
    # authors = models.ManyToManyField(Player)
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    #team = models.ForeignKey(Team)
    # Explicit display order set by the user (drag-to-reorder on the packet
    # grid). When null, packets fall back to a natural sort by name.
    sort_order = models.PositiveIntegerField(null=True, blank=True)

    created_by = models.ForeignKey(Writer, on_delete=models.CASCADE, related_name='packet_creator')

    def __str__(self):
        return '{0!s}'.format(self.packet_name)

class PacketGridLog(models.Model):
    """A change made on the packet grid (move/swap/reorder), recorded with the
    prior state of each affected question (as JSON) so it can be undone."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    changer = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True,
                                related_name='packet_grid_changes')
    change_date = models.DateTimeField(auto_now_add=True)
    description = models.TextField()
    # JSON list of prior states: [{"qtype","id","packet_id","number"}, ...]
    undo_data = models.TextField(default='[]')
    undone = models.BooleanField(default=False)

    def __str__(self):
        return '{0!s}: {1!s}'.format(self.change_date, self.description)

class PacketSlotVacancy(models.Model):
    """The category of the question most recently removed from a packet slot, so
    the now-empty grid cell can hint what used to fill it. One row per
    (packet, number, type); overwritten on each removal and ignored while the
    slot is filled."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    packet = models.ForeignKey(Packet, on_delete=models.CASCADE)
    question_number = models.PositiveIntegerField()
    question_type = models.CharField(max_length=10)  # 'tossup', 'bonus' or a special kind
    category = models.TextField(blank=True, default='')

    class Meta:
        unique_together = ('packet', 'question_number', 'question_type')

class PacketTemplateSlot(models.Model):
    """One line of a set's packetization template: the category planned for a
    packet slot. The uploaded text is kept as written and matched to the set's
    categories each time it is used (see packet_template.py), so a category
    added or renamed later is picked up without a new upload.

    A template is a plan for EMPTY slots only. It labels them on the packet
    grid and says where an unpacketized question goes; it never moves a
    question that is already in a packet, so hand changes on the grid stand."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='template_slots')
    packet = models.ForeignKey(Packet, on_delete=models.CASCADE,
                               related_name='template_slots')
    question_type = models.CharField(max_length=10)  # 'tossup' or 'bonus'
    question_number = models.PositiveIntegerField()
    category = models.CharField(max_length=300, blank=True, default='')
    subcategory = models.CharField(max_length=300, blank=True, default='')

    class Meta:
        unique_together = ('packet', 'question_type', 'question_number')

    def label(self):
        return self.subcategory or self.category

class StyleIssueDismissal(models.Model):
    """Records that a style-check issue was dismissed for a question, so it is
    hidden on future runs. Identified by (question, rule code, token) where the
    token distinguishes issues of the same rule (e.g. the term for a missing
    pronunciation guide, or the field label for a mechanical issue)."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    question_type = models.CharField(max_length=10)  # 'tossup' | 'bonus'
    question_id = models.PositiveIntegerField()
    code = models.CharField(max_length=40)
    token = models.CharField(max_length=255, blank=True, default='')
    dismissed_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True)
    dismissed_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('question_type', 'question_id', 'code', 'token')

    def __str__(self):
        return 'dismissed {0} {1}/{2} [{3}]'.format(
            self.question_type, self.question_id, self.code, self.token)


class StyleRuleDismissal(models.Model):
    """A set-wide style dismissal: hides every example of one style suggestion
    (rule code + token, e.g. a pronunciation guide for a given term) across the
    whole question set, including questions written later."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    code = models.CharField(max_length=40)
    token = models.CharField(max_length=255, blank=True, default='')
    dismissed_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True)
    dismissed_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('question_set', 'code', 'token')

    def __str__(self):
        return 'set-wide dismissed {0}/{1} [{2}]'.format(
            self.question_set_id, self.code, self.token)


class RoleGroup(models.Model):
    """A named group of writers (e.g. 'PACE Editor'). A group can be attached to
    a question set with a role; every member then holds that role on the set.
    Membership is live: members added later gain the role on all sets the group
    is attached to, and members removed lose it."""
    name = models.CharField(max_length=120, unique=True)
    members = models.ManyToManyField('Writer', related_name='role_groups', blank=True)
    created_by = models.ForeignKey('Writer', on_delete=models.SET_NULL, null=True,
                                   related_name='created_role_groups')
    # Members who may run the group alongside its creator: add and remove
    # people, answer join requests, and make other members owners. Always
    # members themselves; the creator is an owner without being listed here.
    owners = models.ManyToManyField('Writer', related_name='owned_role_groups', blank=True)
    created_date = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    def is_owner(self, writer):
        return (writer is not None and
                (self.created_by_id == writer.id or
                 self.owners.filter(id=writer.id).exists()))

    def can_manage(self, writer):
        return (writer is not None and
                (self.is_owner(writer) or (writer.user and writer.user.is_superuser)))

    def can_delete(self, writer):
        """Deleting takes every role the group grants away from every member of
        every set it is on, so it stays with the creator -- owners run the
        group; they don't get to end it."""
        return (writer is not None and
                (self.created_by_id == writer.id or (writer.user and writer.user.is_superuser)))

    def owner_writers(self):
        """The creator and every listed owner: who hears about join requests."""
        people = list(self.owners.all())
        if self.created_by is not None and all(w.id != self.created_by_id for w in people):
            people.insert(0, self.created_by)
        return people


class RoleGroupJoinRequest(models.Model):
    """A pending request from a writer to join a role group. Created when someone
    clicks "Request to join"; removed when a manager approves (the writer becomes
    a member) or declines, or when the writer is added by other means."""
    role_group = models.ForeignKey(RoleGroup, on_delete=models.CASCADE,
                                   related_name='join_requests')
    requester = models.ForeignKey('Writer', on_delete=models.CASCADE,
                                  related_name='role_group_join_requests')
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('role_group', 'requester')
        ordering = ['created_date']

    def __str__(self):
        return 'join request: writer {0} -> group {1}'.format(
            self.requester_id, self.role_group_id)


class SetRoleGroupAssignment(models.Model):
    """Attaches a RoleGroup to a QuestionSet with a role (editor or writer)."""
    ROLE_CHOICES = (('editor', 'Editor'), ('writer', 'Writer'))
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='role_group_assignments')
    role_group = models.ForeignKey(RoleGroup, on_delete=models.CASCADE,
                                   related_name='set_assignments')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)

    class Meta:
        unique_together = ('question_set', 'role_group')

    def __str__(self):
        return '{0} -> set {1} as {2}'.format(self.role_group_id, self.question_set_id, self.role)


class GroupRoleGrant(models.Model):
    """Provenance marker: a (writer, set, role) membership that exists because of
    a role group, so reconciliation can revoke it without touching members who
    were assigned directly."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    writer = models.ForeignKey('Writer', on_delete=models.CASCADE)
    role = models.CharField(max_length=10)

    class Meta:
        unique_together = ('question_set', 'writer', 'role')

    def __str__(self):
        return 'group-granted {0} to writer {1} on set {2}'.format(
            self.role, self.writer_id, self.question_set_id)


class SetJoinLink(models.Model):
    """A shareable invite link for a question set. Anyone logged in who opens it
    can *request* access; the link never grants a role by itself — an owner still
    has to approve every request. One link per set; regenerating replaces the
    token so the old URL stops working."""
    ROLE_CHOICES = (('writer', 'Writer'), ('editor', 'Editor'))
    question_set = models.OneToOneField(QuestionSet, on_delete=models.CASCADE,
                                        related_name='join_link')
    token = models.CharField(max_length=64, unique=True, db_index=True)
    # The role pre-selected on the approval screen. A suggestion only — the
    # approving owner picks the actual role.
    default_role = models.CharField(max_length=10, default='writer', choices=ROLE_CHOICES)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey('Writer', on_delete=models.SET_NULL, null=True,
                                   related_name='created_join_links')
    created_date = models.DateTimeField(auto_now_add=True)

    @staticmethod
    def new_token():
        import secrets
        return secrets.token_urlsafe(18)

    def url(self):
        from django.conf import settings
        return '{0}/join/{1}/'.format(settings.BASE_URL.rstrip('/'), self.token)

    def __str__(self):
        return 'join link for set {0}'.format(self.question_set_id)


class SetJoinRequest(models.Model):
    """A pending request from a writer for access to a question set. Recorded so
    an owner can approve or decline it on the set's page (email is a convenience,
    not the system of record). Deleted once resolved."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='join_requests')
    requester = models.ForeignKey('Writer', on_delete=models.CASCADE,
                                  related_name='set_join_requests')
    message = models.TextField(blank=True, default='')
    # True when the request came in through a join link rather than the public
    # set list, so the owner can see how the person found the set.
    via_link = models.BooleanField(default=False)
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('question_set', 'requester')
        ordering = ['created_date']

    def __str__(self):
        return 'join request: writer {0} -> set {1}'.format(
            self.requester_id, self.question_set_id)


class SuggestedEdit(models.Model):
    """A proposed change to one field of a question (track-changes style). Any
    set member can suggest, even on questions they didn't write; the question's
    author or an editor accepts or rejects each one."""
    STATUS_CHOICES = (('pending', 'Pending'), ('accepted', 'Accepted'),
                      ('rejected', 'Rejected'), ('superseded', 'Superseded'))
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    question_type = models.CharField(max_length=10)  # 'tossup' | 'bonus'
    question_id = models.PositiveIntegerField()
    field = models.CharField(max_length=40)          # e.g. 'tossup_text'
    field_label = models.CharField(max_length=60)
    old_value = models.TextField(blank=True, default='')
    new_value = models.TextField(blank=True, default='')
    note = models.CharField(max_length=255, blank=True, default='')
    suggested_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True,
                                     related_name='suggested_edits')
    created_date = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=10, default='pending', choices=STATUS_CHOICES)
    resolved_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='resolved_suggestions')
    resolved_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_date']

    def __str__(self):
        return 'suggested {0} on {1} {2} ({3})'.format(
            self.field, self.question_type, self.question_id, self.status)


class AIGrammarFinding(models.Model):
    """A grammar/spelling suggestion produced by the AI grammar check for one
    question in a set. Persisted so the results survive a page reload; a whole
    set's findings are replaced on each rerun, and a single finding disappears
    when dismissed."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='ai_grammar_findings')
    question_type = models.CharField(max_length=10)  # 'tossup' | 'bonus'
    question_id = models.PositiveIntegerField()
    # 'grammar' (a grammar/spelling fix) or 'answer' (a suggested alternate
    # acceptable/promptable answer to add to the answer line). The automatic
    # review of new submissions also writes 'style' and 'fact', and 'error'
    # when the review itself failed.
    kind = models.CharField(max_length=10, default='grammar')
    # 'manual' (the whole-set AI check button) or 'auto' (the per-submission
    # review). Rerunning the manual check replaces only manual findings.
    source = models.CharField(max_length=10, default='manual')
    severity = models.CharField(max_length=10, default='warning')  # 'error' | 'warning' | 'info'
    excerpt = models.TextField(blank=True, default='')
    suggestion = models.TextField(blank=True, default='')
    explanation = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True)
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return 'ai grammar finding on {0} {1}'.format(
            self.question_type, self.question_id)


class AIReviewRun(models.Model):
    """The last automatic AI review of one question: queued, done or failed.
    Without it a question with no findings can't be told apart from one that
    was never reviewed."""
    QUEUED, DONE, FAILED = 'queued', 'done', 'failed'
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='ai_review_runs')
    question_type = models.CharField(max_length=10)  # 'tossup' | 'bonus'
    question_id = models.PositiveIntegerField()
    status = models.CharField(max_length=10, default=QUEUED)
    updated_date = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [('question_type', 'question_id')]

    def __str__(self):
        return 'ai review of {0} {1}: {2}'.format(self.question_type, self.question_id, self.status)


class AITagSuggestion(models.Model):
    """A category tag the AI thinks a question should carry.

    A proposal, never an assignment: it shows on the question's row on the
    Category Tags page until an editor accepts it (which assigns the tag and
    deletes the row) or dismisses it (which just deletes the row). Suggestions
    for a category are replaced wholesale on each run, the way the AI grammar
    findings are.
    """
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='ai_tag_suggestions')
    question_type = models.CharField(max_length=10)  # 'tossup' | 'bonus'
    question_id = models.PositiveIntegerField()
    tag = models.ForeignKey('CategoryTag', on_delete=models.CASCADE,
                            related_name='ai_suggestions')
    confidence = models.CharField(max_length=10, default='medium')  # 'high' | 'medium'
    explanation = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True)
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        # One live proposal per tag per question: a rerun replaces rather than
        # piles a second copy of the same suggestion onto the row.
        unique_together = ('question_type', 'question_id', 'tag')

    def __str__(self):
        return 'ai tag suggestion {0} on {1} {2}'.format(
            self.tag_id, self.question_type, self.question_id)


class Announcement(models.Model):
    """A piece of site news, posted by an administrator on the News page and
    shown once, unobtrusively, to each person on their next visit."""

    # How long the bar keeps showing an announcement someone neither opens
    # nor dismisses: this many pages, or this many days after it first
    # appeared to them, whichever comes first.
    NUDGE_PAGES = 5
    NUDGE_DAYS = 3

    title = models.CharField(max_length=200)
    body = models.TextField(blank=True, default='')
    created_by = models.ForeignKey('Writer', null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='announcements')
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_date', '-id']

    def __str__(self):
        return self.title


class DistributionPerPacket(models.Model):

    #packet = models.ManyToManyField(Packet)

    question_set = models.ManyToManyField(QuestionSet)
    category = models.CharField(max_length=10, choices=CATEGORIES)
    subcategory = models.CharField(max_length=10)
    num_tossups = models.PositiveIntegerField()
    num_bonuses = models.PositiveIntegerField()
    
    def __str__(self):
        return str("Distribution total for " + str(self.question_set))     

class Distribution(models.Model):

    name = models.CharField(max_length=100)
    acf_tossup_per_period_count = models.PositiveIntegerField(default=20)
    acf_bonus_per_period_count = models.PositiveIntegerField(default=20)
    # Who created this distribution. Lets the creator view/edit it before it's
    # attached to any of their question sets (a brand-new distribution belongs
    # to no set yet, so set-membership alone wouldn't grant access).
    created_by = models.ForeignKey('Writer', null=True, blank=True,
                                   on_delete=models.SET_NULL,
                                   related_name='created_distributions')
    # Null on distributions that predate this field — shown as unknown rather
    # than backfilled with a misleading migration timestamp.
    created_date = models.DateTimeField(null=True, blank=True)
    # A public distribution is offered to everyone in the create-a-set picker
    # and can be previewed and cloned by any logged-in user; a private one is
    # visible only to people on a set that uses it, and to whoever made it.
    # Editing is always restricted to the latter group either way.
    # Distributions that predate this field were all effectively public, so the
    # migration that adds it leaves them public.
    public = models.BooleanField(default=False)

    # Out of the pickers, still on its sets. A distribution accumulates over
    # years -- one per tournament, most of them never used again -- and the
    # create-a-set list is where that is felt. Archiving takes it out of that
    # list without touching the sets already built on it.
    archived = models.BooleanField(default=False)

    # The set this distribution belongs to, when it is a set's own copy
    # rather than one of the shared templates. A set on a per-packet
    # distribution owns its categories, so changing them can never reach
    # another set; see distribution_lines.give_set_own_distribution.
    owner_set = models.ForeignKey('QuestionSet', null=True, blank=True,
                                  on_delete=models.SET_NULL,
                                  related_name='owned_distributions')

    def __str__(self):
        return '{0!s}'.format(self.name)

    @staticmethod
    def member_ids(writer):
        """Ids of the distributions `writer` may view *and edit*: those attached
        to a set they belong to (owner, co-owner, editor or writer), plus any
        they created but haven't attached to a set yet."""
        sets = (QuestionSet.objects.filter(owner=writer)
                | writer.question_set_editor.all()
                | writer.question_set_writer.all()
                | writer.co_owned_sets.all())
        ids = set(sets.values_list('distribution_id', flat=True))
        ids |= set(Distribution.objects.filter(created_by=writer).values_list('id', flat=True))
        ids.discard(None)
        return ids

    @classmethod
    def visible_to(cls, writer):
        """Distributions `writer` may pick, preview or clone: their own plus
        every public one."""
        return cls.objects.filter(models.Q(public=True) | models.Q(id__in=cls.member_ids(writer)))

    def sets_using(self):
        """Every set built on this distribution."""
        return self.questionset_set.all()

    def sets_visible_to(self, writer):
        """(sets `writer` may know about, how many more there are)."""
        return split_visible_sets(self.sets_using(), writer)

    def deletion_blockers(self, writer=None):
        """Why this distribution cannot be deleted, as sentences for whoever is
        trying. An empty list means it can go.

        The delete cascades a long way: to the distribution's categories, and
        from each of those to every question filed under it and every set's
        quota rows. So a distribution any set is built on is not deletable at
        all -- not by whoever made it, and not even when the sets are theirs.
        Emptying it first is the way through, and that is a decision per set
        rather than one click here."""
        blockers = []
        sets = self.sets_using()
        count = sets.count()
        if count:
            blockers.append('{0} set{1} built on this distribution ({2}).'.format(
                count, ' is' if count == 1 else 's are', describe_sets(sets, writer)))
        questions = (Tossup.every.filter(category__distribution=self).count()
                     + Bonus.every.filter(category__distribution=self).count())
        if questions:
            blockers.append('{0} question{1} filed in its categories.'.format(
                questions, ' is' if questions == 1 else 's are'))
        return blockers

    @classmethod
    def selectable_by(cls, writer, keep=None):
        """The distributions to offer in a picker, by name: the ones `writer`
        may use, minus the archived ones.

        Archiving is about the list, not the distribution -- an archived one
        still runs every set built on it -- so `keep` (the distribution a set
        already uses) is offered whatever its state, or editing that set's
        settings would silently move it onto something else."""
        qs = cls.visible_to(writer)
        keep_id = getattr(keep, 'id', keep)
        if keep_id is None:
            qs = qs.filter(archived=False)
        else:
            qs = qs.filter(models.Q(archived=False) | models.Q(id=keep_id))
        return qs.order_by('name')

    def entry_summary(self):
        """Per-top-level-category totals of the per-packet minimums/maximums,
        for the distribution preview. Returns rows sorted by category."""
        totals = {}
        for e in self.distributionentry_set.all():
            row = totals.setdefault(e.category or 'Uncategorized',
                                    {'category': e.category or 'Uncategorized',
                                     'subcategories': 0, 'min_tossups': 0, 'max_tossups': 0,
                                     'min_bonuses': 0, 'max_bonuses': 0})
            row['subcategories'] += 1
            row['min_tossups'] += e.min_tossups or 0
            row['max_tossups'] += e.max_tossups or 0
            row['min_bonuses'] += e.min_bonuses or 0
            row['max_bonuses'] += e.max_bonuses or 0
        return sorted(totals.values(), key=lambda r: r['category'].lower())

# This class represents a category (i.e. History - European - British)
# It contains no distribution or set specific information
class CategoryEntry(models.Model):
    category_name = models.CharField(max_length=200)
    sub_category_name = models.CharField(max_length=200, null=True)
    sub_sub_category_name = models.CharField(max_length=200, null=True)
    category_type = models.CharField(max_length=200) # i.e. "Category", "SubCategory" or "SubSubCategory"
    
    def __str__(self):
        if (self.sub_sub_category_name is not None):
            return '{0!s} - {1!s} - {2!s}'.format(self.category_name, self.sub_category_name, self.sub_sub_category_name)
        elif (self.sub_category_name is not None):
            return '{0!s} - {1!s}'.format(self.category_name, self.sub_category_name)
        else:
            return '{0!s}'.format(self.category_name)

# This class links a Category Entry to a specific distribution.
# It contains data on how many questions per period this category entry
# should have.
class CategoryEntryForDistribution (models.Model):
    distribution = models.ForeignKey(Distribution, on_delete=models.CASCADE)
    category_entry = models.ForeignKey(CategoryEntry, on_delete=models.CASCADE)
    
    # Min/max questions of this type for one period
    # i.e. 2.2, which means between 2 and 3 weighted towards 2
    acf_tossup_fraction = models.DecimalField(null=True, max_digits=5, decimal_places=1)
    acf_bonus_fraction = models.DecimalField(null=True, max_digits=5, decimal_places=1)

    # Min/max questions of all types in one period for this category      
    min_total_questions_in_period = models.PositiveIntegerField(null=True)
    max_total_questions_in_period = models.PositiveIntegerField(null=True)
        
    def get_acf_tossup_integer(self):
        return int(self.acf_tossup_fraction)
        
    def get_acf_tossup_remainder(self):
        return round(self.acf_tossup_fraction - self.get_acf_tossup_integer(), 3)
    
    # Returns the maximum number of acf tossups based on the fraction.  For instance,
    # if you have a fraction of 4, it's 4.  If it's 4.2, it's 5 (since some packets can
    # legally have 5 tossups).
    def get_acf_tossup_upper_bound(self):
        if (self.get_acf_tossup_remainder() > 0):
            return self.get_acf_tossup_integer() + 1
        else:
            return self.get_acf_tossup_integer()

    def get_acf_bonus_integer(self):
        return int(self.acf_bonus_fraction)
        
    def get_acf_bonus_remainder(self):
        return round(self.acf_bonus_fraction - self.get_acf_bonus_integer(), 3)

    def get_acf_bonus_upper_bound(self):
        if (self.get_acf_bonus_remainder() > 0):
            return self.get_acf_bonus_integer() + 1
        else:
            return self.get_acf_bonus_integer()

    def __str__(self):
        return str(self.category_entry)

# This class corresponds to all periods of this type in the set.  For instance,
# you'd have 10 ACFTossupBonusPeriods corresponding to this one PeriodWideEntry,
# and 10 ACFTossupBonusTiebreakerPeriods corresponding to a different PeriodWideEntry
class PeriodWideEntry (models.Model):
    period_type = models.CharField(max_length=200) # i.e. "ACF Regular Period"
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    distribution = models.ForeignKey(Distribution, on_delete=models.CASCADE)

    # Current number of questions across all categories
    acf_tossup_cur = models.PositiveIntegerField(default=0) 
    acf_bonus_cur = models.PositiveIntegerField(default=0) 
    
    # Total needed number of questions across all categories
    acf_tossup_total = models.PositiveIntegerField(null=True) 
    acf_bonus_total = models.PositiveIntegerField(null=True) 
    
    def reset_current_values(self):
        self.acf_tossup_cur = 0  
        self.acf_bonus_cur = 0
        self.save()
        
    def reset_total_values(self):
        self.acf_tossup_total = 0
        self.acf_bonus_total = 0
        self.save()

    def __str__(self):
        return str(self.period_type) + ' for ' + str(self.question_set)

# A period is a part of a packet.  For instance, it might be the regular tossup/bonus
# part of an mACF set.  It could also be a tiebreaker period.
class Period (models.Model):
    name = models.CharField(max_length=200) # i.e. "ACF Regular Period"
    packet = models.ForeignKey(Packet, on_delete=models.CASCADE)
    period_wide_entry = models.ForeignKey(PeriodWideEntry, on_delete=models.CASCADE)
    
    acf_tossup_cur = models.PositiveIntegerField(default=0) 
    acf_bonus_cur = models.PositiveIntegerField(default=0) 
 
    def reset_current_values(self):
        self.acf_tossup_cur = 0  
        self.acf_bonus_cur = 0
        self.save()
        
    def __str__(self):
        return str(self.name) 

# This class tracks the requirements for a particular category across all periods of this type
# in the set.  For instance, this might track how many History questions have currently been written
# and are still needed for the tiebreaker rounds in an ACF tournament.
class PeriodWideCategoryEntry(models.Model):
    period_wide_entry = models.ForeignKey(PeriodWideEntry, on_delete=models.CASCADE)
    category_entry_for_distribution = models.ForeignKey(CategoryEntryForDistribution, on_delete=models.CASCADE, null=True)
        
    # Current number of tossups/bonuses across all periods (with this distribution) for this category
    acf_tossup_cur_across_periods = models.PositiveIntegerField(default=0) 
    acf_bonus_cur_across_periods = models.PositiveIntegerField(default=0) 
    
    # Total expected number of tossups/bonuses across all periods (with this distribution) for this category
    acf_tossup_total_across_periods = models.PositiveIntegerField(null=True) 
    acf_bonus_total_across_periods = models.PositiveIntegerField(null=True) 
            
    def reset_current_values(self):
        self.acf_tossup_cur_across_periods = 0
        self.acf_bonus_cur_across_periods = 0
        self.save()
        
    def reset_total_values(self):
        self.acf_tossup_total_across_periods = 0
        self.acf_bonus_total_across_periods = 0
        self.save()
        
    def get_category_type(self):
        return self.category_entry_for_distribution.category_entry.category_type

    def __str__(self):
        return 'Period-Wide {0!s}'.format(str(self.category_entry_for_distribution))

# This class tracks the requirements for a particular category in one period.
# For instance, it could track how many literature questions are needed in
# the regular period of Round 5 of a tournament.
class OnePeriodCategoryEntry(models.Model):
    period = models.ForeignKey(Period, on_delete=models.CASCADE)
    period_wide_category_entry = models.ForeignKey(PeriodWideCategoryEntry, on_delete=models.CASCADE)
    
    # Current number of tossups/bonuses in this period for this category
    acf_tossup_cur_in_period = models.PositiveIntegerField(default=0) 
    acf_bonus_cur_in_period = models.PositiveIntegerField(default=0) 

    def get_linked_category_entry_for_distribution(self):
        return self.period_wide_category_entry.category_entry_for_distribution
        
    def get_total_questions_all_types(self):
        return self.acf_tossup_cur_in_period + self.acf_bonus_cur_in_period
        
    def is_under_max_total_questions_limit(self):
        max_total_questions = self.get_linked_category_entry_for_distribution().max_total_questions_in_period
        return (self.get_total_questions_all_types() <= max_total_questions)
        
    def is_over_min_total_questions_limit(self):
        min_total_questions = self.get_linked_category_entry_for_distribution().min_total_questions_in_period
        return (self.get_total_questions_all_types() >= min_total_questions)
        
    # TODO: This method should probably be renamed "is_over_max_acf_tossup_limit"
    def is_over_min_acf_tossup_limit(self):
        return (self.acf_tossup_cur_in_period > self.get_linked_category_entry_for_distribution().get_acf_tossup_upper_bound())

    def is_over_min_acf_bonus_limit(self):
        return (self.acf_bonus_cur_in_period > self.get_linked_category_entry_for_distribution().get_acf_bonus_upper_bound())

    def reset_current_values(self):
        self.acf_tossup_cur_in_period = 0
        self.acf_bonus_cur_in_period = 0
        self.save()
    
    def __str__(self):
        return 'Period {0!s}'.format(str(self.get_linked_category_entry_for_distribution()))


class TieBreakDistribution(models.Model):

    name = models.CharField(max_length=100)

    def __str__(self):
        return '{0!s}'.format(self.name)

# TODO: This should be deleted eventually
class DistributionEntry(models.Model):

    distribution = models.ForeignKey(Distribution, on_delete=models.CASCADE)
    category = models.TextField()
    subcategory = models.TextField()
    min_tossups = models.PositiveIntegerField(null=True)
    min_bonuses = models.PositiveIntegerField(null=True)
    max_tossups = models.PositiveIntegerField(null=True)
    max_bonuses = models.PositiveIntegerField(null=True)

    #fin_tossups = models.CharField(max_length=500, null=True)
    #fin_bonuses = models.CharField(max_length=500, null=True)

    def __str__(self):
        return '{0!s} - {1!s}'.format(self.category, self.subcategory)

    def owned_by(self, writer):
        """True if `writer` made the distribution this entry belongs to.

        Deleting a category is the one thing on a distribution that cannot be
        undone, so it stays with whoever created the distribution rather than
        with everyone who may edit it (a distribution is shared, and a plain
        writer on one set using it should not be able to take a category away
        from the others).
        """
        return (writer is not None and self.distribution.created_by_id is not None
                and self.distribution.created_by_id == writer.id)

    def deletion_blockers(self, writer=None):
        """Reasons this entry must not be deleted, as sentences for the person
        trying to delete it. An empty list means it is safe to remove.

        Both reasons exist because the delete cascades further than it looks:
        Tossup.category and Bonus.category are CASCADE, so removing a category
        takes every question filed under it with it, and SetWideDistributionEntry
        is CASCADE too, so it takes the quota rows of every set on the
        distribution. Sets owned by `writer` are not "somebody else's" and do
        not block; questions block wherever they live, including in the
        writer's own sets, since nothing here can bring them back.
        """
        blockers = []
        others = self.distribution.questionset_set.all()
        if writer is not None:
            others = others.exclude(owner=writer).exclude(co_owners=writer)
        others = others.distinct()
        count = others.count()
        if count:
            blockers.append('{0} other set{1} use{2} this distribution ({3}).'.format(
                count, '' if count == 1 else 's', 's' if count == 1 else '',
                describe_sets(others, writer)))
        questions = (Tossup.every.filter(category=self).count()
                     + Bonus.every.filter(category=self).count())
        if questions:
            blockers.append('{0} question{1} {2} filed in {3}; move them first.'.format(
                questions, '' if questions == 1 else 's',
                'is' if questions == 1 else 'are', self))
        return blockers

# TODO: This should be deleted eventually
class TieBreakDistributionEntry(models.Model):

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    dist_entry = models.ForeignKey(DistributionEntry, on_delete=models.CASCADE)
    num_tossups = models.PositiveIntegerField(null=True)
    num_bonuses = models.PositiveIntegerField(null=True)

    def __str__(self):
        return '{0!s} - {1!s}'.format(self.dist_entry.category, self.dist_entry.subcategory)

# TODO: This should be deleted eventually
class SetWideDistributionEntry(models.Model):

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    dist_entry = models.ForeignKey(DistributionEntry, on_delete=models.CASCADE)
    num_tossups = models.PositiveIntegerField()
    num_bonuses = models.PositiveIntegerField()

    def __str__(self):
        return '{0!s} - {1!s}'.format(self.dist_entry.category, self.dist_entry.subcategory)

# Per-packet quota for a category path (e.g. "History" or "History - American")
# used by auto-packetization.  Values are per-packet and may be fractional:
# min/max of 1.5 tossups and 1.5 bonuses means each packet gets 3 questions
# from the category, sometimes 2 tossups + 1 bonus, sometimes the reverse.
# Two decimal places, like DistributionLine, whose quarter counts (1.25 a
# packet) are copied here.
class PacketizationEntry(models.Model):

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    path = models.CharField(max_length=500)
    depth = models.PositiveIntegerField(default=0)
    min_tossups = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    max_tossups = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    min_bonuses = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    max_bonuses = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)

    def __str__(self):
        return '{0!s}: {1!s}'.format(self.question_set, self.path)

# An editor-defined tag under a category path of a set, e.g. "Asian
# Literature" under "Literature - World", with optional required tossup and
# bonus counts that writers fulfill by tagging their questions.
class CategorySuperGroup(models.Model):
    """Several top-level categories read as one line on the category overview.

    A set's distribution is the unit questions are written against, but the
    thing an editor wants to see finished is often a handful of them together
    -- "Visual Arts" spanning painting, sculpture and architecture. A
    super-group is that view and nothing more: it changes no quota and owns no
    questions, it adds up the categories it names. It belongs to the set
    rather than to whoever made it, so everybody editing the set sees the same
    ones.
    """

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='super_groups')
    name = models.CharField(max_length=100)
    # The top-level categories it covers, one per line, held by the name the
    # overview shows them under. A category that later leaves the
    # distribution simply stops being found, which is why this is stored by
    # name rather than as a relation: a super-group outliving a category it
    # named is not worth a broken page.
    categories = models.TextField(blank=True, default='')
    sort_order = models.IntegerField(default=0)
    created_by = models.ForeignKey(Writer, null=True, blank=True,
                                   on_delete=models.SET_NULL)
    # Written from a pool line of the per-packet distribution, and rewritten
    # (or removed) with it. Groups an editor made by hand are never touched.
    from_distribution = models.BooleanField(default=False)

    class Meta:
        ordering = ['sort_order', 'name']
        unique_together = ('question_set', 'name')

    def __str__(self):
        return '{0!s}: {1!s}'.format(self.question_set, self.name)

    def category_list(self):
        return [c.strip() for c in (self.categories or '').splitlines() if c.strip()]

    def set_category_list(self, names):
        self.categories = '\n'.join(n.strip() for n in names if n and n.strip())


class DistributionLine(models.Model):
    """One line of a set's per-packet distribution: "4 / 4 Literature".

    Counts are per packet and may be fractional (1.25 Biology is five every
    four packets). A line covers one top-level category, or -- a pool --
    several, which then share the line's count between them ("1 / 1 Geo / CE
    / Other Academic"). Everything a set needs in total is worked out from
    these and the set's size; see distribution_lines.derive.
    """

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='distribution_lines')
    name = models.CharField(max_length=200)
    # Top-level category names, one per line. One for an ordinary line.
    categories = models.TextField(blank=True, default='')
    is_pool = models.BooleanField(default=False)
    tossups = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    bonuses = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    # The line's share of the set's extras when an editor set it by hand.
    # Null means "its proportional share", which is what every line starts as.
    extra_tossups = models.PositiveIntegerField(null=True, blank=True)
    extra_bonuses = models.PositiveIntegerField(null=True, blank=True)
    # The same for its share of the set's tiebreakers (across all packets).
    tiebreak_tossups = models.PositiveIntegerField(null=True, blank=True)
    tiebreak_bonuses = models.PositiveIntegerField(null=True, blank=True)
    # A rule the numbers can't say ("one audio and one visual Other Arts
    # question in each packet"), shown with the line.
    rule = models.TextField(blank=True, default='')
    # A packet's tossup and bonus never come from the same sub-category (for
    # a combined line, the same category).
    groups_differ = models.BooleanField(default=False)
    # No one sub-category (for a combined line, no one category) gives a
    # packet more than this many questions, tossups and bonuses together.
    child_max = models.PositiveSmallIntegerField(null=True, blank=True)
    # Links between sibling rows are worked out from their counts (siblings
    # whose shares only make a whole number together); off, each row's
    # `link` is as an editor set it.
    links_auto = models.BooleanField(default=True)
    # Lines sharing a number are linked: 0.5 / 0.5 Philosophy and 0.5 / 0.5
    # Social Science share one slot a packet. Null: not linked.
    link = models.PositiveSmallIntegerField(null=True, blank=True)
    # When this line ties with others for an extra question across the set
    # (0.5 / 0.5 Philosophy and Social Science over 13 packets), it takes the
    # extra bonus and leaves the extra tossup: 6 / 7 rather than 7 / 6.
    tie_takes_bonus = models.BooleanField(default=False)
    sort_order = models.IntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']

    def __str__(self):
        return '{0!s}: {1!s}'.format(self.question_set, self.name)

    def category_list(self):
        return [c.strip() for c in (self.categories or '').splitlines() if c.strip()]

    def set_category_list(self, names):
        seen, keep = set(), []
        for n in names:
            n = (n or '').strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                keep.append(n)
        self.categories = '\n'.join(keep)


class SpecialTarget(models.Model):
    """How many of a special question type a set wants from one top-level
    category, over the whole set. A category without a row has no target."""

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='special_targets')
    kind = models.CharField(max_length=20)
    category = models.CharField(max_length=200)
    count = models.PositiveIntegerField()

    class Meta:
        unique_together = [('question_set', 'kind', 'category')]

    def __str__(self):
        return '{0!s}: {1} {2}'.format(self.question_set, self.category, self.kind)


class DistributionLineItem(models.Model):
    """A row of a line's breakdown: a subcategory of the line's category
    ("Science - Biology", 1.25 / 1.25), or for a pool one of its member
    categories with its rough share. Counts are per packet; a blank count
    leaves that type to the rest of the line.

    Rows nest by path: "Fine Arts - Auditory - Opera" sits under a "Fine Arts
    - Auditory" row when there is one. Siblings with the same `link` share
    one per-packet slot between them (0.5 / 0.5 Opera and 0.5 / 0.5 Ballet:
    one of the two a packet)."""

    line = models.ForeignKey(DistributionLine, on_delete=models.CASCADE,
                             related_name='items')
    path = models.CharField(max_length=500)
    tossups = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    bonuses = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    # Siblings sharing a number are linked. Null: not linked.
    link = models.PositiveSmallIntegerField(null=True, blank=True)
    # No one sub-category under this row gives a packet more than this many
    # questions, tossups and bonuses together.
    child_max = models.PositiveSmallIntegerField(null=True, blank=True)
    sort_order = models.IntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'id']

    def __str__(self):
        return '{0!s} / {1!s}'.format(self.line.name, self.path)


class CategoryTag(models.Model):

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    # The category this tag belongs to, as a distribution path
    # ("Literature - World"). BLANK MEANS THE WHOLE SET: a tag that applies to
    # every question whatever its category, for the things that cut across the
    # distribution -- a time period, a region, the notebook a question came
    # from. Such a tag is offered on every question and counts every question
    # carrying it, rather than being created once per category.
    category_path = models.CharField(max_length=500, blank=True, default='')
    name = models.CharField(max_length=200)
    # What kind of tag this is — "Time", "Location", "Subject". A category's
    # tags usually run along more than one axis at once (19th Century and
    # Europe are both History tags but answer different questions about a
    # packet), and without a name for the axis a long list reads as one flat
    # pile. Blank means ungrouped, which is what every tag made before this
    # was.
    group_name = models.CharField(max_length=100, blank=True, default='')
    # num_* are minimums: how many the tag needs before it is satisfied, with
    # 0 meaning "no minimum". max_* are the ceilings, and are null when the tag
    # does not cap that type -- which is not the same as 0, a cap of none at
    # all. A tag may set either end or both: "at least two tossups", "at most
    # 7/0", or a range.
    num_tossups = models.PositiveIntegerField(default=0)
    num_bonuses = models.PositiveIntegerField(default=0)
    # Questions of either type. "Two on European politics" does not care
    # whether they come as tossups or bonuses, and a tag that only asked for
    # tossups and bonuses separately could not say so. Counted against every
    # question on the tag, so it sits alongside the typed quotas rather than
    # on top of them: num_tossups=1, num_questions=2 means at least one
    # tossup and at least two questions overall.
    num_questions = models.PositiveIntegerField(default=0)
    max_tossups = models.PositiveIntegerField(null=True, blank=True)
    max_bonuses = models.PositiveIntegerField(null=True, blank=True)
    max_questions = models.PositiveIntegerField(null=True, blank=True)
    # Where the tag sits among its group's tags when the editor has put them
    # in an order of their own (chronological periods, say). Ties -- and
    # everything made before this existed, all at 0 -- fall back to the name.
    sort_order = models.IntegerField(default=0)
    # Whether this tag's name is printed beside the question in exported
    # packets. Most tags are the editors' own bookkeeping ("This Empire
    # Indicator") and have no business in a packet a field reads, but some
    # ("19th Century") are worth publishing, so it is per tag. Off here hides
    # the tag from every export; the working pages and the document view show
    # it either way.
    show_in_output = models.BooleanField(default=True)
    tossups = models.ManyToManyField('Tossup', blank=True, related_name='category_tags')
    bonuses = models.ManyToManyField('Bonus', blank=True, related_name='category_tags')

    class Meta:
        ordering = ['category_path', 'group_name', 'sort_order', 'name']

    def __str__(self):
        return '{0!s}: {1!s} ({2!s})'.format(self.question_set, self.name, self.category_path)

    @property
    def is_set_wide(self):
        """Whether this tag applies to the whole set rather than one category."""
        return not (self.category_path or '').strip()

    @property
    def scope_label(self):
        return self.category_path if not self.is_set_wide else 'Whole set'

    @property
    def has_quota(self):
        return bool(self.num_tossups or self.num_bonuses or self.num_questions
                    or self.max_tossups is not None or self.max_bonuses is not None
                    or self.max_questions is not None)

    def quota_pairs(self):
        """(minimum, maximum) for tossups, bonuses and any-type, in that
        order. A maximum of None means the tag does not cap that type."""
        return ((self.num_tossups, self.max_tossups),
                (self.num_bonuses, self.max_bonuses),
                (self.num_questions, self.max_questions))

    def progress(self, tu_done=None, bs_done=None):
        """How this tag stands against what it asks for.

        Pass the counts when the caller already has them (it usually does,
        from the same queryset) so this does not hit the database again.

        Each of the three quotas is judged on its own: it can fall short of its
        minimum or run past its maximum, and ``complete`` wants all three
        inside their range. A tag with a ceiling and no floor ("at most 7
        tossups") starts out complete and stops being so once it overflows.
        """
        if tu_done is None:
            tu_done = self.tossups.filter(question_set_id=self.question_set_id, kind='').count()
        if bs_done is None:
            bs_done = self.bonuses.filter(question_set_id=self.question_set_id, kind='').count()
        q_done = tu_done + bs_done
        tu_ok = self.num_tossups == 0 or tu_done >= self.num_tossups
        bs_ok = self.num_bonuses == 0 or bs_done >= self.num_bonuses
        q_ok = self.num_questions == 0 or q_done >= self.num_questions
        tu_over = self.max_tossups is not None and tu_done > self.max_tossups
        bs_over = self.max_bonuses is not None and bs_done > self.max_bonuses
        q_over = self.max_questions is not None and q_done > self.max_questions
        return {
            'tu_done': tu_done, 'bs_done': bs_done, 'q_done': q_done,
            'tu_complete': tu_ok and not tu_over,
            'bs_complete': bs_ok and not bs_over,
            'q_complete': q_ok and not q_over,
            'tu_over': tu_over, 'bs_over': bs_over, 'q_over': q_over,
            'over': tu_over or bs_over or q_over,
            'complete': tu_ok and bs_ok and q_ok and not (tu_over or bs_over or q_over),
        }

    def quota_summary(self):
        """The requirement in words: "2 tossups, 1 bonus, 2 of any type", and
        with ceilings, "2 to 4 tossups, no bonuses, at most 7 of any type"."""
        parts = []
        forms = (('tossup', 'tossups', 'no tossups'),
                 ('bonus', 'bonuses', 'no bonuses'),
                 ('of any type', 'of any type', 'nothing of any type'))
        for (lo, hi), (one, many, none_at_all) in zip(self.quota_pairs(), forms):
            def noun(n):
                return one if n == 1 else many
            if lo and hi is not None:
                if lo == hi:
                    parts.append('exactly {0} {1}'.format(lo, noun(lo)))
                else:
                    parts.append('{0} to {1} {2}'.format(lo, hi, noun(hi)))
            elif lo:
                parts.append('{0} {1}'.format(lo, noun(lo)))
            elif hi == 0:
                parts.append(none_at_all)
            elif hi is not None:
                parts.append('at most {0} {1}'.format(hi, noun(hi)))
        return ', '.join(parts)

class CategoryComment(models.Model):
    """A note about a category rather than about a question.

    "Keep the 20th-century tossups away from the Cold War, we have three
    already" belongs to Fine Arts - Audio itself, not to any one question in
    it, and needs to be where the people writing that category are looking:
    the category page, its tags, and its document view.

    Keyed by the same category path string the tags use, so a comment survives
    a distribution entry being renamed or rebuilt.
    """
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='category_comments')
    category_path = models.CharField(max_length=500, db_index=True)
    author = models.ForeignKey('Writer', on_delete=models.CASCADE,
                               related_name='category_comments')
    comment = models.TextField()
    created_date = models.DateTimeField(auto_now_add=True)
    # Set only when the author rewords the note, so the page can say so
    edited_date = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_date']

    def __str__(self):
        return '{0!s} on {1!s}'.format(self.author, self.category_path)


class QuestionType(models.Model):

    question_type = models.CharField(max_length=500)

    def __str__(self):
        return '{0!s}'.format(self.question_type)

# Tossups and tossup history will both reference this, it's how you link
class QuestionHistory(models.Model):
    pass

def fancy_answer_html(question, line, structure):
    """One answer line as an expandable answer-fancy breakdown (see
    answer_structure.fancy_html), formatted with the question's own rules."""
    from .answer_structure import fancy_html
    quoted = question.guides_require_quotes()
    return fancy_html(line, structure, lambda text: get_formatted_question_html(
        text, True, True, False, False, guidesRequireQuotes=quoted))


def join_names(names):
    """"A", "A and B", "A, B, and C" -- how a byline lists several people."""
    names = [n for n in names if n]
    if len(names) <= 2:
        return ' and '.join(names)
    return '{0}, and {1}'.format(', '.join(names[:-1]), names[-1])


def _writer_display(writer, real):
    if writer is None:
        return ''
    if not real:
        return str(writer).strip()
    try:
        return (writer.get_real_name() or '').strip()
    except Exception:
        return str(writer).strip()


class CoCreditMixin(object):
    """Who a question is credited to, for Tossup and Bonus.

    A question has one author account (it owns the row and decides who may
    edit) and, when it has been edited, one editor stamp. Rarely, a question is
    the work of more than one person; ``co_authors`` and ``co_editors`` list
    the others. They are credit only: they add names wherever the author or
    editor is shown or exported, and change nothing about who may edit.
    """

    def _co(self, field):
        """The co-credited writers, by name. Uses a prefetch when the list was
        loaded with one, so a table of questions costs no query per row."""
        if not self.pk:
            return []
        writers = list(getattr(self, field).all())
        return sorted(writers, key=lambda w: (w.user.last_name.lower(), w.user.first_name.lower(),
                                              w.user.username.lower()))

    def co_author_list(self):
        return [w for w in self._co('co_authors') if w.pk != self.author_id]

    def co_editor_list(self):
        return self._co('co_editors')

    def has_co_credits(self):
        return bool(self.co_author_list() or self.co_editor_list())

    def _primary_credit(self, real):
        credited = (self.author_text or '').strip()
        if credited:
            return credited
        return _writer_display(self.author, real) if self.author_id else ''

    def author_names(self, real=True):
        """Everyone the question is credited to, the author first. A freeform
        credit stands in for the author account."""
        names = []
        for name in [self._primary_credit(real)] + [_writer_display(w, real)
                                                    for w in self.co_author_list()]:
            if name and name not in names:
                names.append(name)
        return names

    def author_name(self):
        """Who this question is credited to, for anything that shows a name.

        A freeform credit wins over the account: the account is who owns the
        row, which is not always who wrote the question. Co-authors follow.
        """
        return join_names(self.author_names(real=False))

    def author_real_name(self):
        """The same, in the form exports want: people's names, without the
        accounts' usernames after them."""
        return join_names(self.author_names(real=True))

    def credited_editor(self):
        """The one editor a question is credited to: its subject editor once
        it is marked edited, as always; failing that, the head editor who
        head-edited it. Never both -- a packet names one editor per question."""
        if self.edited and self.editor_id:
            return self.editor
        if getattr(self, 'head_edited', False) and getattr(self, 'head_editor_id', None):
            return self.head_editor
        return None

    def editor_names(self, real=True, head_fallback=True):
        """Everyone credited with editing: the credited editor (see
        credited_editor) and any co-editors. `head_fallback=False` leaves out a
        head editor standing in for a subject editor, for the question page,
        which credits the head edit on a line of its own."""
        primary = (self.credited_editor() if head_fallback
                   else (self.editor if self.edited and self.editor_id else None))
        writers = ([primary] if primary else []) + self.co_editor_list()
        names = []
        for writer in writers:
            name = _writer_display(writer, real)
            if name and name not in names:
                names.append(name)
        return names

    def editor_name(self):
        return join_names(self.editor_names(real=False))

    def page_editor_names(self):
        """For the question page's "Edited by" line: the subject editor and
        co-editors only (the head edit has its own line there)."""
        return self.editor_names(real=False, head_fallback=False)

    def page_editor_name(self):
        return join_names(self.page_editor_names())

    def editor_real_name(self):
        return join_names(self.editor_names(real=True))


def stamp_review_fields(question, edit_type, changer):
    """Who edited / proofread a question and when, kept in step with the flags.

    The stamp follows the flag and nothing else. QUESTION_EDIT used to stamp an
    edit on its own, and bulk lock/unlock and bulk "mark unedited" all save
    with it -- so a question nobody had edited got an edited date and an editor
    while its flag said unedited, and the question table (which prints the
    date) and the question page and CSV (which read the flag) disagreed.

    A flag that is set and unstamped is stamped (it can arrive without its own
    edit_type, e.g. edited + proofread checked in one save); an explicit
    QUESTION_EDIT / QUESTION_PROOFREAD re-stamps; a flag that is cleared clears
    its stamp."""
    now = timezone.now()
    if question.edited:
        if edit_type == QUESTION_EDIT or question.editor_id is None or question.edited_date is None:
            question.editor = changer
            question.edited_date = now
    else:
        question.editor = None
        question.edited_date = None
    if question.proofread:
        if (edit_type == QUESTION_PROOFREAD or question.proofreader_id is None
                or question.proofread_date is None):
            question.proofreader = changer
            question.proofread_date = now
    else:
        question.proofreader = None
        question.proofread_date = None
    # The head-edit flag is only ever set by a head editor (see
    # views._apply_head_edit, which stamps who and when as it sets it); this
    # backfills a missing stamp and clears a stale one, like the others.
    if question.head_edited:
        if question.head_editor_id is None or question.head_edited_date is None:
            question.head_editor = question.head_editor or changer
            question.head_edited_date = question.head_edited_date or now
    else:
        question.head_editor = None
        question.head_edited_date = None


class OrdinaryManager(models.Manager):
    """A model's ordinary questions, leaving out the special types. This is
    the default manager, so qset.tossup_set and packet.bonus_set are filtered
    the same way: what counts, places and numbers questions never sees a
    special one unless it asks for it (special_questions.py)."""

    def get_queryset(self):
        rows = super(OrdinaryManager, self).get_queryset()
        # A category tag or a co-credit is on a question whatever its type, so
        # the managers behind those links (which have a `through`) see all.
        return rows if hasattr(self, 'through') else rows.filter(kind='')


class Tossup (CoCreditMixin, models.Model):
    #: Ordinary tossups. `every` adds the related tossup/bonus pairs; use it to
    #: look a question up by id, and for anything about all of a set's rows.
    objects = OrdinaryManager()
    every = models.Manager()

    kind = models.CharField(max_length=10, blank=True, default='', db_index=True)
    # The follow-up of a related tossup/bonus.
    bonus_text = models.TextField(blank=True, default='')
    bonus_answer = models.TextField(blank=True, default='')

    # SET_NULL: deleting a packet sends its questions back to unpacketized.
    packet = models.ForeignKey(Packet, on_delete=models.SET_NULL, null=True)
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    tossup_text = models.TextField()
    tossup_answer = models.TextField()
    # The answer line's structure, for sets with structured_answers on: a
    # primary answer plus optional accepts and prompts. Null when the set
    # doesn't use it. tossup_answer stays the canonical printed line.
    tossup_answer_structure = models.JSONField(null=True, blank=True, default=None)
    period = models.ForeignKey(Period, on_delete=models.CASCADE, null=True)

    category = models.ForeignKey(DistributionEntry, on_delete=models.CASCADE, null=True) # TODO: Delete this later
    subtype = models.CharField(max_length=500)

    #category_entry = models.ForeignKey(CategoryEntry, null=True)

    time_period = models.CharField(max_length=500)
    location = models.CharField(max_length=500)
    question_type = models.ForeignKey(QuestionType, on_delete=models.CASCADE, null=True)
    author = models.ForeignKey(Writer, on_delete=models.CASCADE)
    #: Who the question is credited to when that is not a QEMS account: a guest
    #: writer, or a question carried in from another set. Empty means the author
    #: above speaks for itself. The foreign key keeps its job either way -- it is
    #: what decides who may edit the question and whose work it counts as.
    author_text = models.CharField(max_length=200, blank=True, default='')

    locked = models.BooleanField(default=False)
    edited = models.BooleanField(default=False)
    proofread = models.BooleanField(default=False)
    read_carefully = models.BooleanField(default=False)

    # "All power": the whole stem is bold and every correct buzz is a power.
    # None = auto (bold when the stem says "for 15 points" and has no explicit
    # (*)/(+) mark); True/False = an explicit editor override. See
    # compute_all_power() and is_all_power().
    all_power = models.BooleanField(null=True, blank=True, default=None)

    #order = models.PositiveIntegerField(null=True)
    question_number = models.PositiveIntegerField(null=True)

    search_question_content = models.TextField(default='')
    search_question_answers = models.TextField(default='')

    question_history = models.ForeignKey(QuestionHistory, on_delete=models.CASCADE, null=True)

    created_date = models.DateTimeField()
    last_changed_date = models.DateTimeField()
    edited_date = models.DateTimeField(null=True)
    editor = models.ForeignKey(Writer, on_delete=models.CASCADE, null=True, related_name='tossup_editor')
    # Rarely, more than one person wrote or edited a question. Credit only --
    # see CoCreditMixin; the author and editor fields above keep their jobs.
    co_authors = models.ManyToManyField(Writer, blank=True, related_name='tossup_co_authored')
    co_editors = models.ManyToManyField(Writer, blank=True, related_name='tossup_co_edited')
    proofread_date = models.DateTimeField(null=True)
    proofreader = models.ForeignKey(Writer, on_delete=models.CASCADE, null=True, related_name='tossup_proofreader')
    # The head editor's pass, for sets with head_edit_status on. Stamped by
    # stamp_review_fields like `edited`.
    head_edited = models.BooleanField(default=False)
    head_editor = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='tossup_head_editor')
    head_edited_date = models.DateTimeField(null=True, blank=True)
    # Whether the text carries a power (*) / superpower (+) mark, worked out
    # on every save (power_marks) so lists and searches can filter on it. Read
    # from the text whatever the set allows: a mark in a set without powers is
    # exactly what an editor filtering on this wants to find.
    has_power = models.BooleanField(default=False)
    has_superpower = models.BooleanField(default=False)

    # Calculates character count, ignoring special characters
    def character_count(self):
        char_count_ignores_pronunciation_guides = True
        if (self.get_question_set() is not None):
            char_count_ignores_pronunciation_guides = self.question_set.char_count_ignores_pronunciation_guides

        return get_character_count(self.tossup_text, char_count_ignores_pronunciation_guides,
                                   self.guides_require_quotes())

    def character_count_exclusions(self):
        """Text excluded from this tossup's character count (moderator
        instructions, directives, pronunciation guides)."""
        ignore = True
        if self.get_question_set() is not None:
            ignore = self.question_set.char_count_ignores_pronunciation_guides
        return get_char_count_exclusions(self.tossup_text, ignore,
                                         self.guides_require_quotes())

    def save(self, *args, **kwargs):
        # However the text arrived -- editor, upload, API -- a formatted span
        # never takes in the space or comma beside it.
        self.tossup_text = tidy_format_edges(self.tossup_text)
        self.tossup_answer = tidy_format_edges(self.tossup_answer)
        self.bonus_text = tidy_format_edges(self.bonus_text)
        self.bonus_answer = tidy_format_edges(self.bonus_answer)
        self.has_power, self.has_superpower = power_marks(self.tossup_text)
        # A save that names its fields still has to carry these along.
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and 'tossup_text' in update_fields:
            kwargs['update_fields'] = set(update_fields) | {'has_power', 'has_superpower'}
        self.setup_search_fields()
        super(Tossup, self).save(*args, **kwargs)

    def __str__(self):
        return '{0!s}...'.format(strip_markup(self.tossup_answer)[0:40]) #.decode('utf-8')

    def to_json(self):

        if self.packet is None:
            packet_id = None
        else:
            packet_id = self.packet.id
        if self.category is None:
            category_id = None
            category_name = ''
        else:
            category_id = self.category.id
            category_name = str(DistributionEntry.objects.get(id=self.category.id))
        return {'id': self.id,
                'packet': packet_id,
                'tossup_text': self.tossup_text.strip(),
                'tossup_answer': self.tossup_answer.strip(),
                'category': category_id,
                'category_name': category_name.strip(),
                'author': self.author.id,
                'question_number': self.question_number,
                **({'kind': self.kind, 'bonus_text': self.bonus_text,
                    'bonus_answer': self.bonus_answer} if self.kind else {})}

    def to_latex(self):

        html_to_latex_dict = {'u': 'uline', 'b': 'bf', 'strong': 'bf', 'i': 'it'}

        tossup_text = html_to_latex(self.tossup_text, html_to_latex_dict)
        tossup_answer = html_to_latex(self.tossup_answer, html_to_latex_dict)

        return r'\tossup{{{0}}}{{{1}}}'.format(tossup_text, tossup_answer) + '\n'

    def to_plain_text(self, include_category=False, include_character_count=False):
        output = self.tossup_text + "\nANSWER: " + self.tossup_answer + "\n"
        if self.kind:
            output = special_questions.format_text(self) + "\n"
        if (include_category and self.category is not None):
            output = output + str(self.category) + "\n"
        if (include_character_count):
            output = output + str(self.character_count()) + "\n"
        
        return output

    def is_all_power(self):
        """Effective all-power state: the stored override, or auto-detection
        from the stem text when unset. See utils.compute_all_power."""
        return compute_all_power(self.all_power, self.tossup_text)

    def superpower_enabled(self):
        qset = self.get_question_set()
        return bool(qset and qset.enable_superpower)

    def guides_require_quotes(self):
        """True when this set only reads a parenthetical as a pronunciation
        guide if it has quotation marks in it (see QuestionSet)."""
        qset = self.get_question_set()
        return bool(qset and qset.guides_require_quotes)

    def guides_use_quotes(self):
        """Whether a guide written for this question is quoted (see
        QuestionSet.pg_quotes). Quoted unless the set says otherwise."""
        qset = self.get_question_set()
        return True if qset is None else bool(qset.pg_quotes)

    def structured_answers_enabled(self):
        """True when this set records answer lines as structure (see
        QuestionSet.structured_answers)."""
        qset = self.get_question_set()
        return bool(qset and qset.structured_answers)

    def answer_structure(self):
        """This tossup's answer structure, derived from the prose line when
        nothing has been stored yet — a set that switches the setting on gets
        structure for the questions already in it, without a migration.

        A stored structure is only used while it still describes the line: the
        structured editor writes the two together, so anything that edits the
        line on its own (a bulk edit, an import, a reverted history entry)
        leaves them disagreeing, and the line is the one to believe."""
        from .answer_structure import describes, normalize, parse_line
        if self.tossup_answer_structure:
            stored = normalize(self.tossup_answer_structure)
            if describes(stored, self.tossup_answer):
                return stored
        return parse_line(self.tossup_answer)

    def answer_structure_problems(self):
        """Editor-facing warnings about this tossup's answer structure."""
        from .answer_structure import validate
        if not self.structured_answers_enabled():
            return []
        return validate(self.answer_structure(), self.tossup_text)

    def to_html(self, include_category=False, include_character_count=False, fancy_answers=False):
        """The question as HTML. With `fancy_answers`, a set that records
        structured answers prints the answer line as an expandable answer-fancy
        breakdown (the proof pane and the document views ask for that)."""
        output = ''
        quoted = self.guides_require_quotes()
        text_html = get_formatted_question_html(self.tossup_text, False, True, False, True, allPower=self.is_all_power(), allowSuperpower=self.superpower_enabled(), guidesRequireQuotes=quoted)
        if self.kind:
            def fmt(text, answer=False):
                return get_formatted_question_html(text, answer, True, False, False, guidesRequireQuotes=quoted)
            output = special_questions.body_html(self, fmt, lambda t: fmt(t, True), lambda t: text_html)
        elif fancy_answers and self.structured_answers_enabled():
            output = ('<div class="af-question"><p>' + text_html + '</p>'
                      + fancy_answer_html(self, self.tossup_answer, self.answer_structure()) + '</div>')
        else:
            output = output + "<p>" + text_html + "<br />"
            output = output + "ANSWER: " + get_formatted_question_html(self.tossup_answer, True, True, False, False, guidesRequireQuotes=quoted) + "</p>"
        if (include_category and self.category is not None):
            output = output + "<p><strong>Category:</strong> " + label_html(self.category) + "</p>"
        else:
            output = output

        if (include_character_count):
            char_count = self.character_count()
            css_class = ''
            if (self.get_question_set() is not None):
                if (self.character_count() > self.question_set.max_acf_tossup_length):
                    css_class = "class='over-char-limit'"
                output = output + "<p><strong " + css_class + ">Character Count:</strong> " + str(self.character_count()) + "/" + str(self.question_set.max_acf_tossup_length) + "</p>"
            else:
                output = output + "<p><strong>Character Count:</strong> " + str(char_count) + "</p>"

        return output

    def is_valid(self):

        if self.kind:
            found = special_questions.problem(self)
            if found:
                raise InvalidTossup(found[0], found[1], self.question_number, reason=found[2])
            return True

        if self.tossup_text == '':
            raise InvalidTossup('question', self.tossup_text, self.question_number,
                                reason='The question text is empty.')

        if self.tossup_answer == '':
            raise InvalidTossup('answer', self.tossup_answer, self.question_number,
                                reason='The answer line is empty.')

        text_reason = special_character_imbalance_reason(self.tossup_text)
        if text_reason is not None:
            raise InvalidTossup('question', self.tossup_text, self.question_number,
                                reason=text_reason)

        answer_reason = special_character_imbalance_reason(self.tossup_answer)
        if answer_reason is not None:
            raise InvalidTossup('answer', self.tossup_answer, self.question_number,
                                reason=answer_reason)

        if (not does_answerline_have_underlines(self.tossup_answer)):
            raise InvalidTossup('answer', self.tossup_answer, self.question_number,
                                reason='The answer line has no underlined portion. Wrap '
                                       'the required part in underscores, like "_hole_s".')

        return True

    def setup_search_fields(self, remove_unicode=True):
        self.search_question_content = search_text(self.tossup_text, remove_unicode)
        self.search_question_answers = search_text(self.tossup_answer, remove_unicode)
        if self.kind:
            self.search_question_content += ' ' + search_text(self.bonus_text, remove_unicode)
            self.search_question_answers += ' ' + search_text(self.bonus_answer, remove_unicode)

    def get_question_set(self):
        try:
            return self.question_set
        except:
            return None

    def get_question_history(self):
        tossups = TossupHistory.objects.none()
        bonuses = BonusHistory.objects.none()

        if (self.question_history is not None):
            tossups = TossupHistory.objects.filter(question_history=self.question_history)
            bonuses = BonusHistory.objects.filter(question_history=self.question_history)

        return tossups, bonuses

    def latest_history(self):
        """The most recent TossupHistory row (the version current right now), or
        None if this tossup has no history yet."""
        if self.question_history_id is None:
            return None
        return (TossupHistory.objects.filter(question_history_id=self.question_history_id)
                .order_by('-id').first())

    def save_question(self, edit_type, changer):
        touch_set_activity(self.question_set_id)

        if (self.question_history is None):
            qh = QuestionHistory()
            qh.save()
            self.question_history = qh
            self.created_date = timezone.now()

        self.last_changed_date = timezone.now()
        stamp_review_fields(self, edit_type, changer)

        self.tossup_answer = strip_answer_from_answer_line(self.tossup_answer)
        self.tossup_text = repair_pg_anchors(collapse_nested_markup(self.tossup_text))
        self.tossup_answer = repair_pg_anchors(collapse_nested_markup(self.tossup_answer))
        self.bonus_text = repair_pg_anchors(collapse_nested_markup(self.bonus_text))
        self.bonus_answer = repair_pg_anchors(collapse_nested_markup(
            strip_answer_from_answer_line(self.bonus_answer)))
        tossup_history = TossupHistory()
        tossup_history.kind = self.kind
        tossup_history.bonus_text = self.bonus_text
        tossup_history.bonus_answer = self.bonus_answer
        tossup_history.tossup_text = self.tossup_text
        tossup_history.tossup_answer = self.tossup_answer
        tossup_history.question_type = self.question_type
        tossup_history.question_history = self.question_history
        tossup_history.changer = changer
        tossup_history.change_date = timezone.now()
        tossup_history.save()
        self.setup_search_fields()

        self.save()

    def get_tossup_type(self):
        return get_tossup_type_from_question_type(self.question_type)

class ExtraPartsMixin(object):
    """Parts past the third, for lightning rounds. They are kept in the
    ``extra_parts`` list and read and written as part4_text, part4_answer,
    part4_difficulty, part5_text... like the first three, which are columns."""

    def get_extra_part(self, n, name):
        parts = self.extra_parts or []
        return (parts[n - 4].get(name) or '') if n - 4 < len(parts) else ''

    def set_extra_part(self, n, name, value):
        # A new list: the old one may be another instance's, or a default
        parts = [dict(p) for p in (self.extra_parts or [])]
        while len(parts) < n - 3:
            parts.append({'text': '', 'answer': '', 'difficulty': ''})
        parts[n - 4][name] = value or ''
        self.extra_parts = parts


def _extra_part_property(n, name):
    return property(lambda self: self.get_extra_part(n, name),
                    lambda self, value: self.set_extra_part(n, name, value))


for _n in range(4, special_questions.MAX_PARTS + 1):
    for _name in ('text', 'answer', 'difficulty'):
        setattr(ExtraPartsMixin, 'part{0}_{1}'.format(_n, _name), _extra_part_property(_n, _name))
del _n, _name


class Bonus(ExtraPartsMixin, CoCreditMixin, models.Model):
    #: As on Tossup: `every` adds lightning rounds and single-part bonuses.
    objects = OrdinaryManager()
    every = models.Manager()

    kind = models.CharField(max_length=10, blank=True, default='', db_index=True)
    # A lightning round's title, and its parts from the fourth on.
    title = models.CharField(max_length=200, blank=True, default='')
    extra_parts = models.JSONField(blank=True, default=list)

    # SET_NULL: deleting a packet sends its questions back to unpacketized.
    packet = models.ForeignKey(Packet, on_delete=models.SET_NULL, null=True)
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    period = models.ForeignKey(Period, on_delete=models.CASCADE, null=True)

    # Nullable in the database; the is_valid method makes sure they are there.
    leadin = models.CharField(max_length=500, null=True)
    part1_text = models.TextField()
    part1_answer = models.TextField()
    part2_text = models.TextField(null=True)
    part2_answer = models.TextField(null=True)
    part3_text = models.TextField(null=True)
    part3_answer = models.TextField(null=True)

    # Each part's answer-line structure, for sets with structured_answers on.
    # Null when the set doesn't use it. A bonus part has no shared text to read
    # up to, so these never carry an "until". See qsub/answer_structure.py.
    part1_answer_structure = models.JSONField(null=True, blank=True, default=None)
    part2_answer_structure = models.JSONField(null=True, blank=True, default=None)
    part3_answer_structure = models.JSONField(null=True, blank=True, default=None)

    DIFFICULTY_CHOICES = [('', '-'), ('e', 'Easy'), ('m', 'Medium'), ('h', 'Hard')]
    part1_difficulty = models.CharField(max_length=1, blank=True, default='', choices=DIFFICULTY_CHOICES)
    part2_difficulty = models.CharField(max_length=1, blank=True, default='', choices=DIFFICULTY_CHOICES)
    part3_difficulty = models.CharField(max_length=1, blank=True, default='', choices=DIFFICULTY_CHOICES)

    category = models.ForeignKey(DistributionEntry, on_delete=models.CASCADE, null=True) # TODO: Delete this later
    subtype = models.CharField(max_length=500)
    time_period = models.CharField(max_length=500)
    location = models.CharField(max_length=500)
    question_type = models.ForeignKey(QuestionType, on_delete=models.CASCADE, null=True)

    #category_entry = models.ForeignKey(CategoryEntry, null=True)

    question_history = models.ForeignKey(QuestionHistory, on_delete=models.CASCADE, null=True)

    author = models.ForeignKey(Writer, on_delete=models.CASCADE)
    #: Who the question is credited to when that is not a QEMS account: a guest
    #: writer, or a question carried in from another set. Empty means the author
    #: above speaks for itself. The foreign key keeps its job either way -- it is
    #: what decides who may edit the question and whose work it counts as.
    author_text = models.CharField(max_length=200, blank=True, default='')

    locked = models.BooleanField(default=False)
    edited = models.BooleanField(default=False)
    proofread = models.BooleanField(default=False)
    read_carefully = models.BooleanField(default=False)

    #order = models.PositiveIntegerField(null=True)
    question_number = models.PositiveIntegerField(null=True)

    search_question_content = models.TextField(default='')
    search_question_answers = models.TextField(default='')

    created_date = models.DateTimeField()
    last_changed_date = models.DateTimeField()
    edited_date = models.DateTimeField(null=True)
    editor = models.ForeignKey(Writer, on_delete=models.CASCADE, null=True, related_name='bonus_editor')
    # Credit only -- see CoCreditMixin.
    co_authors = models.ManyToManyField(Writer, blank=True, related_name='bonus_co_authored')
    co_editors = models.ManyToManyField(Writer, blank=True, related_name='bonus_co_edited')
    proofread_date = models.DateTimeField(null=True)
    proofreader = models.ForeignKey(Writer, on_delete=models.CASCADE, null=True, related_name='bonus_proofreader')
    # See Tossup.head_edited.
    head_edited = models.BooleanField(default=False)
    head_editor = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='bonus_head_editor')
    head_edited_date = models.DateTimeField(null=True, blank=True)

    # Calculates character count, ignoring special characters
    def character_count(self):
        char_count_ignores_pronunciation_guides = True
        if (self.get_question_set() is not None):
            char_count_ignores_pronunciation_guides = self.question_set.char_count_ignores_pronunciation_guides  
        
        quoted = self.guides_require_quotes()
        if self.kind:
            return sum(get_character_count(t, char_count_ignores_pronunciation_guides, quoted)
                       for t in special_questions.prose(self))
        leadin_count = get_character_count(self.leadin, char_count_ignores_pronunciation_guides, quoted)
        part1_count = get_character_count(self.part1_text, char_count_ignores_pronunciation_guides, quoted)
        part2_count = get_character_count(self.part2_text, char_count_ignores_pronunciation_guides, quoted)
        part3_count = get_character_count(self.part3_text, char_count_ignores_pronunciation_guides, quoted)
        return leadin_count + part1_count + part2_count + part3_count

    def character_count_exclusions(self):
        """Text excluded from this bonus's character count across leadin/parts."""
        ignore = True
        if self.get_question_set() is not None:
            ignore = self.question_set.char_count_ignores_pronunciation_guides
        quoted = self.guides_require_quotes()
        out = []
        fields = (special_questions.prose(self) if self.kind else
                  (self.leadin, self.part1_text, self.part2_text, self.part3_text))
        for field in fields:
            out.extend(get_char_count_exclusions(field, ignore, quoted))
        seen = set()
        deduped = []
        for s in out:
            if s.lower() not in seen:
                seen.add(s.lower())
                deduped.append(s)
        return deduped

    def prose_fields(self):
        """Every text and answer field this bonus has, by name."""
        if self.kind:
            return [f for f, _label in special_questions.text_fields(self)]
        return ['leadin', 'part1_text', 'part1_answer', 'part2_text',
                'part2_answer', 'part3_text', 'part3_answer']

    def save(self, *args, **kwargs):
        for field in self.prose_fields():
            setattr(self, field, tidy_format_edges(getattr(self, field)))
        # part4_text and on are not columns; they are saved as their list
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and self.kind:
            columns = {f.name for f in self._meta.concrete_fields}
            kwargs['update_fields'] = {f if f in columns else 'extra_parts' for f in update_fields}
        self.setup_search_fields()
        super(Bonus, self).save(*args, **kwargs)

    def __str__(self):
        name = self.title if self.kind and self.title else self.part1_answer
        return '{0!s}...'.format(strip_markup(get_answer_no_formatting(name))[0:40])

    def to_json(self):

        if self.packet is None:
            packet_id = None
        else:
            packet_id = self.packet.id
        if self.category is None:
            category_id = None
            category_name = ''
        else:
            category_id = self.category.id
            category_name = str(DistributionEntry.objects.get(id=self.category.id))

        special = {}
        if self.kind:
            special = {'kind': self.kind, 'title': self.title,
                       'parts': [{'text': text, 'answer': answer}
                                 for _label, text, answer in special_questions.pairs(self)]}
        return {**special,
                'id': self.id,
                'packet': packet_id,
                'leadin': (self.leadin or '').strip(),
                'part1_text': self.part1_text,
                'part1_answer': self.part1_answer,
                'part2_text': self.part2_text,
                'part2_answer': self.part2_answer,
                'part3_text': self.part3_text,
                'part3_answer': self.part3_answer,
                'category': category_id,
                'category_name': category_name.strip(),
                'author': self.author.id,
                'question_number': self.question_number}

    def to_latex(self):

        html_to_latex_dict = {'u': 'uline', 'b': 'bf', 'strong': 'bf', 'i': 'it'}

        leadin = html_to_latex(self.leadin, html_to_latex_dict)
        leadin = r'\begin{{bonus}}{{{0}}}'.format(leadin) + '\n'

        parts = [self.part1_text, self.part2_text, self.part3_text]
        answers = [self.part1_answer, self.part2_answer, self.part3_answer]

        parts_latex = ''

        for part, answer in zip(parts, answers):
            answer = html_to_latex(answer, html_to_latex_dict)
            part = html_to_latex(part, html_to_latex_dict)
            parts_latex += r'\bonuspart{{{0}}}{{{1}}}{{{2}}}'.format(10, part, answer) + '\n'

        return leadin + parts_latex + r'\end{bonus}' + '\n'

    def guides_require_quotes(self):
        """True when this set only reads a parenthetical as a pronunciation
        guide if it has quotation marks in it (see QuestionSet)."""
        qset = self.get_question_set()
        return bool(qset and qset.guides_require_quotes)

    def guides_use_quotes(self):
        """Whether a guide written for this question is quoted (see
        QuestionSet.pg_quotes). Quoted unless the set says otherwise."""
        qset = self.get_question_set()
        return True if qset is None else bool(qset.pg_quotes)

    def structured_answers_enabled(self):
        """True when this set records answer lines as structure (see
        QuestionSet.structured_answers)."""
        qset = self.get_question_set()
        return bool(qset and qset.structured_answers)

    def answer_structure(self, part):
        """Part `part`'s (1-3) answer structure, derived from the prose line
        when nothing has been stored yet. A bonus part never carries an
        "until" — there is no shared text to read up to."""
        from .answer_structure import describes, normalize, parse_line
        answer = getattr(self, 'part{0}_answer'.format(part), '') or ''
        stored = getattr(self, 'part{0}_answer_structure'.format(part), None)
        if stored:
            # Only while it still describes the line — see Tossup.answer_structure
            normalized = normalize(stored, is_tossup=False)
            if describes(normalized, answer):
                return normalized
        return parse_line(answer, is_tossup=False)

    def answer_structure_problems(self):
        """Editor-facing warnings about this bonus's answer structures, each
        labelled with the part it came from."""
        from .answer_structure import validate
        if not self.structured_answers_enabled():
            return []
        problems = []
        for part in (1, 2, 3):
            if not (getattr(self, 'part{0}_answer'.format(part), '') or '').strip():
                continue
            problems.extend(
                'Answer {0}: {1}'.format(part, problem)
                for problem in validate(self.answer_structure(part), is_tossup=False))
        return problems

    def leadin_to_html(self):
        return get_formatted_question_html(self.leadin, False, True, False, False,
                                           guidesRequireQuotes=self.guides_require_quotes())

    def to_plain_text(self, include_category=False, include_character_count=False):
        if self.kind:
            output = special_questions.format_text(self) + "\n"
            if (include_category and self.category is not None):
                output = output + str(self.category) + "\n"
            if (include_character_count):
                output = output + str(self.character_count()) + "\n"
            return output

        output = ''

        output = output + self.leadin + "\n"
        output = output + "[10" + self.part1_difficulty + "] " + self.part1_text + "\n"
        output = output + "ANSWER: " + self.part1_answer + "\n"
        output = output + "[10" + self.part2_difficulty + "] " + self.part2_text + "\n"
        output = output + "ANSWER: " + self.part2_answer + "\n"
        output = output + "[10" + self.part3_difficulty + "] " + self.part3_text + "\n"
        output = output + "ANSWER: " + self.part3_answer + "\n"
        if (include_category and self.category is not None):
            output = output + str(self.category) + "\n"
        if (include_character_count):
            output = output + str(self.character_count()) + "\n"
        
        return output

    def _fancy_parts_html(self, quoted):
        """The bonus with each answer as an answer-fancy breakdown -- block
        elements, so each part gets a paragraph of its own."""
        def fmt(text):
            return get_formatted_question_html(text, False, True, False, False, guidesRequireQuotes=quoted)

        out = '<div class="af-question">'
        out += '<p>' + fmt(self.leadin) + '</p>'
        for part in (1, 2, 3):
            out += '<p>[10{0}] {1}</p>'.format(getattr(self, 'part{0}_difficulty'.format(part)),
                                               fmt(getattr(self, 'part{0}_text'.format(part))))
            out += fancy_answer_html(self, getattr(self, 'part{0}_answer'.format(part)),
                                     self.answer_structure(part))
        return out + '</div>'

    def to_html(self, include_category=False, include_character_count=False, fancy_answers=False):
        """The bonus as HTML. `fancy_answers` as on Tossup.to_html."""
        output = ''
        quoted = self.guides_require_quotes()
        fancy = fancy_answers and self.structured_answers_enabled()

        if self.kind:
            def fmt(text, answer=False):
                return get_formatted_question_html(text, answer, True, False, False, guidesRequireQuotes=quoted)
            output = special_questions.body_html(self, fmt, lambda t: fmt(t, True))
            if include_category and self.category is not None:
                output += "<p><strong>Category:</strong> " + label_html(self.category) + "</p>"
            if include_character_count:
                # The set's bonus limit is for three-part bonuses.
                output += "<p><strong>Character Count:</strong> " + str(self.character_count()) + "</p>"
            return output

        if fancy:
            output = self._fancy_parts_html(quoted)
            if include_category and self.category is not None:
                output = output + "<p><strong>Category:</strong> " + label_html(self.category) + "</p>"
            if include_character_count:
                limit = self.question_set.max_acf_bonus_length
                char_count = self.character_count()
                css_class = "class='over-char-limit'" if char_count > limit else ''
                output = output + "<p><strong " + css_class + ">Character Count:</strong> " + str(char_count) + "/" + str(limit) + "</p>"
        else:
            output = output + "<p>" + get_formatted_question_html(self.leadin, False, True, False, False, guidesRequireQuotes=quoted) + "<br />"
            output = output + "[10" + self.part1_difficulty + "] " + get_formatted_question_html(self.part1_text, False, True, False, False, guidesRequireQuotes=quoted) + "<br />"
            output = output + "ANSWER: " + get_formatted_question_html(self.part1_answer, True, True, False, False, guidesRequireQuotes=quoted) + "<br />"
            output = output + "[10" + self.part2_difficulty + "] " + get_formatted_question_html(self.part2_text, False, True, False, False, guidesRequireQuotes=quoted) + "<br />"
            output = output + "ANSWER: " + get_formatted_question_html(self.part2_answer, True, True, False, False, guidesRequireQuotes=quoted) + "<br />"
            output = output + "[10" + self.part3_difficulty + "] " + get_formatted_question_html(self.part3_text, False, True, False, False, guidesRequireQuotes=quoted) + "<br />"
            output = output + "ANSWER: " + get_formatted_question_html(self.part3_answer, True, True, False, False, guidesRequireQuotes=quoted) + "</p>"

            if (include_category and self.category is not None):
                output = output + "<p><strong>Category:</strong> " + label_html(self.category) + "</p>"

            if (include_character_count):
                char_count = self.character_count()
                css_class = ''
                if (self.get_question_set() is not None):
                    if (self.character_count() > self.question_set.max_acf_bonus_length):
                        css_class = "class='over-char-limit'"
                    output = output + "<p><strong " + css_class + ">Character Count:</strong> " + str(char_count) + "/" + str(self.question_set.max_acf_bonus_length) + "</p>"
                else:
                    output = output + "<p><strong>Character Count:</strong> " + str(char_count) + "</p>"

        return output

    def is_valid(self):

        if self.kind:
            found = special_questions.problem(self)
            if found:
                raise InvalidBonus(found[0], found[1], self.question_number, reason=found[2])
            return True

        if self.leadin == '':
            raise InvalidBonus('leadin', self.leadin, self.question_number,
                               reason='The leadin is empty.')

        leadin_reason = special_character_imbalance_reason(self.leadin)
        if leadin_reason is not None:
            raise InvalidBonus('leadin', self.leadin, self.question_number,
                               reason=leadin_reason)

        answers = [self.part1_answer, self.part2_answer, self.part3_answer]
        for answer in answers:
            answer_reason = special_character_imbalance_reason(answer)
            if answer_reason is not None:
                raise InvalidBonus('answers', answer, self.question_number,
                                   reason=answer_reason)
            if (not does_answerline_have_underlines(answer)):
                raise InvalidBonus('answers', answer, self.question_number,
                                   reason='This answer has no underlined portion. Mark '
                                          'the required part(s) with underscores, e.g. "_France_".')

        parts = [self.part1_text, self.part2_text, self.part3_text]
        for part in parts:
            if part == '':
                raise InvalidBonus('parts', part, self.question_number,
                                   reason='A bonus part is empty.')
            part_reason = special_character_imbalance_reason(part)
            if part_reason is not None:
                raise InvalidBonus('parts', part, self.question_number,
                                   reason=part_reason)

        return True

    def setup_search_fields(self, remove_unicode=True):
        if self.kind:
            self.search_question_content = " ".join(
                search_text(t, remove_unicode) for t in special_questions.prose(self))
            self.search_question_answers = " ".join(
                search_text(t, remove_unicode)
                for t in [self.title] + special_questions.answers(self) if t)
            return
        self.search_question_content = " ".join(
            search_text(t, remove_unicode)
            for t in (self.leadin, self.part1_text, self.part2_text, self.part3_text))
        self.search_question_answers = " ".join(
            search_text(t, remove_unicode)
            for t in (self.part1_answer, self.part2_answer, self.part3_answer))

    def get_question_set(self):
        try:
            return self.question_set
        except:
            return None

    def get_question_history(self):
        tossups = TossupHistory.objects.none()
        bonuses = BonusHistory.objects.none()

        if (self.question_history is not None):
            tossups = TossupHistory.objects.filter(question_history=self.question_history)
            bonuses = BonusHistory.objects.filter(question_history=self.question_history)

        return tossups, bonuses

    def latest_history(self):
        """The most recent BonusHistory row (the version current right now), or
        None if this bonus has no history yet."""
        if self.question_history_id is None:
            return None
        return (BonusHistory.objects.filter(question_history_id=self.question_history_id)
                .order_by('-id').first())

    def save_question(self, edit_type, changer):
        touch_set_activity(self.question_set_id)
        if (self.question_history is None):
            qh = QuestionHistory()
            qh.save()
            self.question_history = qh
            self.created_date = timezone.now()

        self.last_changed_date = timezone.now()
        stamp_review_fields(self, edit_type, changer)

        self.part1_answer = strip_answer_from_answer_line(self.part1_answer)
        self.part2_answer = strip_answer_from_answer_line(self.part2_answer)
        self.part3_answer = strip_answer_from_answer_line(self.part3_answer)
        for field in self.prose_fields():
            setattr(self, field, repair_pg_anchors(collapse_nested_markup(getattr(self, field))))

        bonus_history = BonusHistory()
        bonus_history.kind = self.kind
        bonus_history.title = self.title
        bonus_history.extra_parts = self.extra_parts
        bonus_history.leadin = self.leadin
        bonus_history.part1_text = self.part1_text
        bonus_history.part1_answer = self.part1_answer
        bonus_history.part2_text = self.part2_text
        bonus_history.part2_answer = self.part2_answer
        bonus_history.part3_text = self.part3_text
        bonus_history.part3_answer = self.part3_answer
        bonus_history.part1_difficulty = self.part1_difficulty
        bonus_history.part2_difficulty = self.part2_difficulty
        bonus_history.part3_difficulty = self.part3_difficulty
        bonus_history.question_type = self.question_type
        bonus_history.question_history = self.question_history
        bonus_history.changer = changer
        bonus_history.change_date = timezone.now()
        bonus_history.save()
        self.setup_search_fields()
        self.save()

class TossupHistory(models.Model):
    kind = models.CharField(max_length=10, blank=True, default='')
    bonus_text = models.TextField(blank=True, default='')
    bonus_answer = models.TextField(blank=True, default='')
    tossup_text = models.TextField()
    tossup_answer = models.TextField()
    changer = models.ForeignKey(Writer, on_delete=models.CASCADE)
    change_date = models.DateTimeField()
    question_history = models.ForeignKey(QuestionHistory, on_delete=models.CASCADE)
    question_type = models.ForeignKey(QuestionType, on_delete=models.CASCADE, null=True)

    def __str__(self):
        return '{0!s}...'.format(strip_markup(self.tossup_answer)[0:40]) #.decode('utf-8')

    def to_html(self):
        if self.kind:
            return special_questions.history_html(self)
        output = ''
        output = output + "<p>" + get_formatted_question_html(self.tossup_text, False, True, False, True) + "<br />"
        # "ANSWER:" the same as everywhere else the question is shown: without
        # it a stored version reads as though the answer were another sentence
        # of the stem. (BonusHistory always labelled its parts.)
        output = output + "ANSWER: " + get_formatted_question_html(self.tossup_answer, True, True, False, False) + "<br />"
        output = output + "Changed by " + label_html(self.changer) + " on " + str(self.change_date) + "</p>"
        return output

class BonusHistory(ExtraPartsMixin, models.Model):
    kind = models.CharField(max_length=10, blank=True, default='')
    title = models.CharField(max_length=200, blank=True, default='')
    extra_parts = models.JSONField(blank=True, default=list)
    leadin = models.CharField(max_length=500, null=True)
    part1_text = models.TextField()
    part1_answer = models.TextField()
    part2_text = models.TextField(null=True)
    part2_answer = models.TextField(null=True)
    part3_text = models.TextField(null=True)
    part3_answer = models.TextField(null=True)
    part1_difficulty = models.CharField(max_length=1, blank=True, default='')
    part2_difficulty = models.CharField(max_length=1, blank=True, default='')
    part3_difficulty = models.CharField(max_length=1, blank=True, default='')
    changer = models.ForeignKey(Writer, on_delete=models.CASCADE)
    change_date = models.DateTimeField()
    question_history = models.ForeignKey(QuestionHistory, on_delete=models.CASCADE)
    question_type = models.ForeignKey(QuestionType, on_delete=models.CASCADE, null=True)

    def to_html(self):
        if self.kind:
            return special_questions.history_html(self)
        output = ''
        output = output + "<p>" + get_formatted_question_html(self.leadin, False, True, False, False) + "<br />"
        output = output + "[10" + self.part1_difficulty + "] " + get_formatted_question_html(self.part1_text, False, True, False, False) + "<br />"
        output = output + "ANSWER: " + get_formatted_question_html(self.part1_answer, True, True, False, False) + "<br />"
        output = output + "[10" + self.part2_difficulty + "] " + get_formatted_question_html(self.part2_text, False, True, False, False) + "<br />"
        output = output + "ANSWER: " + get_formatted_question_html(self.part2_answer, True, True, False, False) + "<br />"
        output = output + "[10" + self.part3_difficulty + "] " + get_formatted_question_html(self.part3_text, False, True, False, False) + "<br />"
        output = output + "ANSWER: " + get_formatted_question_html(self.part3_answer, True, True, False, False) + "<br />"
        output = output + "Changed by <strong>" + label_html(self.changer) + "</strong> on <strong>" + str(self.change_date) + "</strong></p>"
        return output

    def __str__(self):
        name = (self.title or self.part1_answer) if self.kind else self.leadin
        return '{0!s}...'.format(strip_markup(get_answer_no_formatting(name))[0:40])

class Tag(models.Model):

    pass

class WriterQuestionSetSettings(models.Model):
    writer = models.ForeignKey(Writer, on_delete=models.CASCADE)
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    email_on_all_new_comments = models.BooleanField(default=False)
    email_on_all_new_questions = models.BooleanField(default=False)
    
    # Creates new per category writer settings for this object
    def create_per_category_writer_settings(self):
        print("self id: " + str(self.id))
        for de in self.question_set.distribution.distributionentry_set.all():
            pcws = PerCategoryWriterSettings(writer_question_set_settings=self, distribution_entry=de)
            pcws.save()
            
class PerCategoryWriterSettings(models.Model):
    writer_question_set_settings = models.ForeignKey(WriterQuestionSetSettings, on_delete=models.CASCADE)
    distribution_entry = models.ForeignKey(DistributionEntry, on_delete=models.CASCADE)
    email_on_new_questions = models.BooleanField(default=False)
    email_on_new_comments = models.BooleanField(default=False)
    # Show anyone's new or changed questions in this category on My Activity --
    # a way to follow a category without having written every question in it.
    # No email, and off by default: on a large set this is a lot of traffic, so
    # it is opted into one category at a time.
    activity_on_question_changes = models.BooleanField(default=False)

def create_user_profile(sender, instance, created, **kwargs):
    if created:
        Writer.objects.create(user=instance)

@receiver(password_changed)
def password_change_callback(sender, request, user, **kwargs):
    messages.success(request, 'You have Successfully changed your Password!')

post_save.connect(create_user_profile, sender=User)


class QuestionOrderConstraint(models.Model):
    """A rule about where one question may sit relative to another.

    Two questions on the same answer, or one that gives away another, cannot
    share a packet or must be read in a particular order. That is knowledge a
    writer has at the moment they notice it and nowhere to put, so it lives in
    somebody's head until the set is packetized and it is too late.

    Questions are addressed by type and id rather than by two foreign keys,
    because either end may be a tossup or a bonus. Nothing cascades from the
    question, so a constraint can outlive what it points at; the checker treats
    a missing question as nothing to check, and the edit page offers to remove
    it.
    """
    BEFORE = 'before'
    AFTER = 'after'
    APART = 'apart'
    KINDS = [
        (BEFORE, 'must come in an earlier packet than'),
        (AFTER, 'must come in a later packet than'),
        (APART, 'must be at least this many packets away from'),
    ]

    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='order_constraints')
    source_type = models.CharField(max_length=6)
    source_id = models.PositiveIntegerField()
    target_type = models.CharField(max_length=6)
    target_id = models.PositiveIntegerField()
    kind = models.CharField(max_length=8, choices=KINDS, default=APART)
    # Only meaningful for APART: how many packets have to separate them.
    packets = models.PositiveIntegerField(default=1)
    note = models.CharField(max_length=200, blank=True, default='')
    created_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True, blank=True)
    created_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=['question_set', 'source_type', 'source_id']),
                   models.Index(fields=['question_set', 'target_type', 'target_id'])]

    def kind_label(self):
        return dict(self.KINDS).get(self.kind, self.kind)

    def describe(self):
        if self.kind == self.APART:
            return 'at least {0} packet{1} away from'.format(
                self.packets, '' if self.packets == 1 else 's')
        return 'in an earlier packet than' if self.kind == self.BEFORE else 'in a later packet than'


class CommentReply(models.Model):
    """Links a comment to its parent comment, enabling threaded discussions."""
    comment = models.OneToOneField(
        'django_comments.Comment',
        on_delete=models.CASCADE,
        related_name='reply_info'
    )
    parent = models.ForeignKey(
        'django_comments.Comment',
        on_delete=models.CASCADE,
        related_name='replies'
    )


class CommentMention(models.Model):
    """Records that a comment @mentioned a writer, for their activity feed."""
    comment = models.ForeignKey(
        'django_comments.Comment', on_delete=models.CASCADE, related_name='mentions')
    mentioned = models.ForeignKey(Writer, on_delete=models.CASCADE, related_name='mentions')
    created_date = models.DateTimeField(auto_now_add=True)
    seen = models.BooleanField(default=False)

    def __str__(self):
        return 'mention of {0!s}'.format(self.mentioned)


class ActivitySeen(models.Model):
    """When a writer last viewed their activity feed for a set, so unseen
    activity (mentions + changes to their questions) can be flagged."""
    writer = models.ForeignKey(Writer, on_delete=models.CASCADE, related_name='activity_seen')
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    last_seen = models.DateTimeField()

    class Meta:
        unique_together = ('writer', 'question_set')


class SetVisit(models.Model):
    """When a writer last loaded a set's dashboard. Distinct from ActivitySeen
    (which tracks the activity feed): this is what the first-load-of-the-day
    "what changed while you were away" summary measures against."""
    writer = models.ForeignKey(Writer, on_delete=models.CASCADE, related_name='set_visits')
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)
    last_visit = models.DateTimeField()

    class Meta:
        unique_together = ('writer', 'question_set')


class CommentResolution(models.Model):
    """Marks a comment as resolved (a discussion that's been dealt with).
    A comment is resolved when a row exists here with resolved=True."""
    comment = models.OneToOneField(
        'django_comments.Comment', on_delete=models.CASCADE, related_name='resolution')
    resolved = models.BooleanField(default=True)
    resolved_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True)
    resolved_date = models.DateTimeField(auto_now=True)


class CommentAnchor(models.Model):
    """Anchors a comment to a selected span of the rendered question text,
    like a Google Docs comment. Prefix/suffix store surrounding context so
    the span can be re-located (or detected as stale) after edits."""
    comment = models.OneToOneField(
        'django_comments.Comment',
        on_delete=models.CASCADE,
        related_name='anchor_info'
    )
    selected_text = models.TextField()
    prefix = models.CharField(max_length=100, blank=True, default='')
    suffix = models.CharField(max_length=100, blank=True, default='')


# Source of a playtest record: questions played in-app vs. imported from a
# Discord playtest server in a future change.
PLAYTEST_SOURCE_WEB = 'web'
PLAYTEST_SOURCE_DISCORD = 'discord'
PLAYTEST_SOURCES = ((PLAYTEST_SOURCE_WEB, 'Web'), (PLAYTEST_SOURCE_DISCORD, 'Discord'))

# Display name the Discord playtest bot posts comments under (so its comments
# can be recognized and styled apart from human ones even without a stored ref).
DISCORD_BOT_NAME = 'Cliff'


class PlaytestSession(models.Model):
    """One play-through of a set's questions, grouping the buzzes and bonus
    results recorded during it. A session may belong to a logged-in Writer or,
    for imported Discord playtests, just carry a free-text player name."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='playtest_sessions')
    player = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='playtest_sessions')
    # Used when the player is not a Writer (e.g. a Discord username on import).
    player_name = models.CharField(max_length=200, blank=True, default='')
    source = models.CharField(max_length=20, choices=PLAYTEST_SOURCES,
                              default=PLAYTEST_SOURCE_WEB)
    # Optional external id (e.g. a Discord message/game id) so a future importer
    # can avoid creating duplicate sessions.
    external_id = models.CharField(max_length=200, blank=True, default='')
    created_date = models.DateTimeField(auto_now_add=True)

    def get_player_name(self):
        if self.player is not None:
            name = self.player.get_real_name().strip()
            return name or self.player.user.username
        return self.player_name or 'Anonymous'

    def __str__(self):
        return 'Playtest by {0!s} on {1!s}'.format(self.get_player_name(), self.question_set)


class TossupBuzz(models.Model):
    """A buzz on a tossup at a particular point in the question, recording
    where the player buzzed and whether they got it right. Buzzes come from
    in-app play now and from a Discord playtest server in a future change."""
    tossup = models.ForeignKey(Tossup, on_delete=models.CASCADE, related_name='buzzes')
    session = models.ForeignKey(PlaytestSession, on_delete=models.CASCADE, null=True,
                                blank=True, related_name='buzzes')
    player = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='tossup_buzzes')
    player_name = models.CharField(max_length=200, blank=True, default='')

    # 0-based index of the word the player had heard when they buzzed, and the
    # total number of words in the tossup, so a buzz fraction can be computed
    # even after the question text is edited.
    buzz_word_index = models.PositiveIntegerField(default=0)
    total_words = models.PositiveIntegerField(default=0)
    # Character offset into the (plain-text) tossup at the buzz point.
    char_position = models.PositiveIntegerField(default=0)

    correct = models.BooleanField(default=False)
    # Whether the buzz was inside the power mark (before "(*)").
    powered = models.BooleanField(default=False)
    # Whether the buzz was inside the 20-point superpower mark (before "(+)").
    # A superpowered buzz is also powered.
    superpowered = models.BooleanField(default=False)
    # The player heard the question and knew they couldn't answer it, rather
    # than buzzing with a wrong answer. Never correct, never a neg, worth 0.
    dont_know = models.BooleanField(default=False)
    # Score: 20 superpower, 15 power, 10 get, -5 neg, 0 otherwise.
    value = models.IntegerField(default=0)
    answer_given = models.TextField(blank=True, default='')

    source = models.CharField(max_length=20, choices=PLAYTEST_SOURCES,
                              default=PLAYTEST_SOURCE_WEB)
    # The version of the tossup that was current when this buzz was recorded, so
    # results can link straight to the exact text the player saw even after the
    # question is later edited. Set on record (web and Discord import).
    tossup_history = models.ForeignKey('TossupHistory', on_delete=models.SET_NULL,
                                       null=True, blank=True, related_name='buzzes')
    # Stable id supplied by an external recorder (e.g. the Discord bot) so the
    # same buzz can be re-sent without being recorded twice. Blank for web play.
    external_id = models.CharField(max_length=200, blank=True, default='', db_index=True)
    # Defaults to now (web play) but is overridable so an importer can record
    # when the buzz actually happened (e.g. the Discord results message time).
    buzz_date = models.DateTimeField(default=timezone.now)

    def history_url(self):
        """Deep link to the version of the tossup this buzz was recorded on."""
        if self.tossup_history_id is None:
            return ''
        return '/tossup_history/{0}/?v={1}#version-{1}'.format(
            self.tossup_id, self.tossup_history_id)

    def buzz_fraction(self):
        """How far into the tossup the buzz happened, 0.0-1.0."""
        if not self.total_words:
            return 0.0
        return min(1.0, float(self.buzz_word_index) / float(self.total_words))

    def get_player_name(self):
        if self.player is not None:
            name = self.player.get_real_name().strip()
            return name or self.player.user.username
        return self.player_name or 'Anonymous'

    def __str__(self):
        return 'Buzz on {0!s} ({1!s})'.format(self.tossup, 'correct' if self.correct else 'incorrect')


class BonusResult(models.Model):
    """A play-through of one bonus, recording which parts the player got and
    the total points. Comes from in-app play now and a future Discord import."""
    bonus = models.ForeignKey(Bonus, on_delete=models.CASCADE, related_name='results')
    session = models.ForeignKey(PlaytestSession, on_delete=models.CASCADE, null=True,
                                blank=True, related_name='bonus_results')
    player = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='bonus_results')
    player_name = models.CharField(max_length=200, blank=True, default='')

    part1_correct = models.BooleanField(default=False)
    part2_correct = models.BooleanField(default=False)
    part3_correct = models.BooleanField(default=False)
    # Total points (0-30 for a 3-part bonus).
    total = models.PositiveIntegerField(default=0)

    source = models.CharField(max_length=20, choices=PLAYTEST_SOURCES,
                              default=PLAYTEST_SOURCE_WEB)
    # The version of the bonus current when this result was recorded. See
    # TossupBuzz.tossup_history.
    bonus_history = models.ForeignKey('BonusHistory', on_delete=models.SET_NULL,
                                      null=True, blank=True, related_name='results')
    # See TossupBuzz.external_id.
    external_id = models.CharField(max_length=200, blank=True, default='', db_index=True)
    # See TossupBuzz.buzz_date — overridable so an import can set the real time.
    answered_date = models.DateTimeField(default=timezone.now)

    def history_url(self):
        """Deep link to the version of the bonus this result was recorded on."""
        if self.bonus_history_id is None:
            return ''
        return '/bonus_history/{0}/?v={1}#version-{1}'.format(
            self.bonus_id, self.bonus_history_id)

    def get_player_name(self):
        if self.player is not None:
            name = self.player.get_real_name().strip()
            return name or self.player.user.username
        return self.player_name or 'Anonymous'

    def __str__(self):
        return 'Bonus result on {0!s} ({1!s})'.format(self.bonus, self.total)


class SetApiKey(models.Model):
    """A secret token that grants an external service (e.g. the Discord playtest
    bot) permission to write buzzes/results/comments to one question set. One
    key per set; regenerating replaces the token and revokes the old one. Owners
    and co-owners manage it."""
    question_set = models.OneToOneField(QuestionSet, on_delete=models.CASCADE,
                                        related_name='api_key')
    key = models.CharField(max_length=64, unique=True, db_index=True)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(Writer, on_delete=models.SET_NULL, null=True)
    created_date = models.DateTimeField(auto_now=True)

    @staticmethod
    def generate_token():
        import secrets
        return secrets.token_urlsafe(32)

    def __str__(self):
        return 'API key for {0!s}'.format(self.question_set)


class SuggestionFeedback(models.Model):
    """How often one style-check suggestion has been taken or thrown out.

    A suggestion an editor keeps rejecting is usually a bad suggestion — the
    bundled pronunciation dictionary offering a guide for a name that doesn't
    need one, or an answer-line alternate nobody wants. Counting the verdicts
    is the only way to see that from the outside.

    Deliberately carries no question, no set and no writer: it is a fact about
    the suggestion, and rolling it up per set would turn a quality signal into
    a report on somebody's tournament. `code` and `token` are the same pair the
    dismissal tables key on, so a row means one specific suggestion (one term's
    guide, one answer line's alternates), not a whole rule.
    """
    code = models.CharField(max_length=50, db_index=True)
    token = models.CharField(max_length=300)
    accepted = models.PositiveIntegerField(default=0)
    rejected = models.PositiveIntegerField(default=0)
    last_action_date = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('code', 'token')

    def total(self):
        return self.accepted + self.rejected

    def rejection_rate(self):
        total = self.total()
        return (100.0 * self.rejected / total) if total else 0.0

    def __str__(self):
        return '{0}/{1}: {2} taken, {3} rejected'.format(
            self.code, self.token, self.accepted, self.rejected)


class DiscordCommentRef(models.Model):
    """Links a comment created by the Discord bot to the external id it was sent
    with, so the same comment isn't posted twice on retries/re-syncs."""
    external_id = models.CharField(max_length=200, db_index=True)
    comment = models.OneToOneField('django_comments.Comment', on_delete=models.CASCADE,
                                   related_name='discord_ref')
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE)

    class Meta:
        # Ids are the sending bot's own, so two sets may use the same one.
        constraints = [models.UniqueConstraint(fields=['question_set', 'external_id'],
                                               name='unique_discord_comment_per_set')]

    def __str__(self):
        return 'Discord comment {0!s}'.format(self.external_id)


class DiscordThread(models.Model):
    """A link to the Discord playtest thread for a question, recorded by the bot
    so editors can jump straight to the discussion. Attached to the question
    itself (not embedded in a comment). Exactly one of tossup/bonus is set."""
    question_set = models.ForeignKey(QuestionSet, on_delete=models.CASCADE,
                                     related_name='discord_threads')
    tossup = models.ForeignKey(Tossup, on_delete=models.CASCADE, null=True, blank=True,
                               related_name='discord_threads')
    bonus = models.ForeignKey(Bonus, on_delete=models.CASCADE, null=True, blank=True,
                              related_name='discord_threads')
    url = models.URLField(max_length=500)
    title = models.CharField(max_length=300, blank=True, default='')
    # Stable id from the bot so the same thread link isn't stored twice.
    external_id = models.CharField(max_length=200, blank=True, default='', db_index=True)
    created_date = models.DateTimeField(auto_now_add=True)

    def question(self):
        return self.tossup or self.bonus

    def __str__(self):
        return 'Discord thread {0!s}'.format(self.url)



class ReferenceDataOverride(models.Model):
    """An admin correction to one of the bundled reference datasets — the
    verified pronunciation dictionary (``qsub/data/pronunciations.json``) and the
    standard answer lines (``qsub/data/answer_alternates.jsonl``) that the style
    checker reads.

    Those files are generated offline and shipped with the app, so they can't be
    edited in place. A row here layers on top of one: it adds an entry the file
    doesn't have, replaces a wrong one, or (with ``suppressed``) withdraws a
    bundled entry that shouldn't fire at all. The loaders in ``pron_dict`` and
    ``answer_db`` merge these in and notice new edits within a minute.

    ``key`` is the dataset's own lookup key — ``pron_dict.normalize_term(term)``
    for pronunciations, ``answer_db.norm_key(answer)`` for answer lines — so an
    override lines up with the bundled entry it is correcting.
    """

    PRONUNCIATION = 'pron'
    ANSWER_LINE = 'answer'
    DATASET_CHOICES = ((PRONUNCIATION, 'Pronunciation guide'),
                       (ANSWER_LINE, 'Answer line'))

    dataset = models.CharField(max_length=10, choices=DATASET_CHOICES)
    key = models.CharField(max_length=300)
    # Pronunciations: the headword as it should display, and its respelling.
    # Answer lines: the head answer, and the full standard line in `value`
    # ("France [or the French Republic or ...]") — the same shape as the
    # bundled file's best_core, so the parsing is shared.
    term = models.CharField(max_length=300, blank=True, default='')
    value = models.TextField(blank=True, default='')
    # A suppressed row hides the bundled entry instead of replacing it.
    suppressed = models.BooleanField(default=False)
    note = models.TextField(blank=True, default='')
    changed_by = models.ForeignKey('Writer', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='reference_data_edits')
    changed_date = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('dataset', 'key')
        ordering = ['dataset', 'key']

    def __str__(self):
        return '{0} override: {1}'.format(self.get_dataset_display(), self.term or self.key)


class UsageEvent(models.Model):
    """One use of the site, for the admins' usage page (qsub/usage.py).

    Holds no question content by construction: a view's function name, the
    set id from the URL, and for clicks only identifiers that already appear
    in the site's own templates or scripts. Never a path, query string, form
    field or any text a person typed. Pruned after USAGE_RETENTION_DAYS.
    """

    VIEW = 'view'
    UI = 'ui'
    KIND_CHOICES = ((VIEW, 'Request'), (UI, 'Interaction'))

    at = models.DateTimeField(db_index=True)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+')
    kind = models.CharField(max_length=4, choices=KIND_CHOICES)
    # Requests: the view. Interactions: "<action> <kind>:<identifier>".
    name = models.CharField(max_length=100)
    # Interactions: the view that rendered the page the click happened on.
    page = models.CharField(max_length=60, blank=True, default='')
    qset_id = models.IntegerField(null=True, blank=True)
    method = models.CharField(max_length=7, blank=True, default='')
    status = models.SmallIntegerField(null=True, blank=True)
    ms = models.PositiveIntegerField(null=True, blank=True)
    ajax = models.BooleanField(default=False)
    mobile = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=['kind', 'at'])]

    def __str__(self):
        return '{0} {1} {2}'.format(self.at, self.kind, self.name)
