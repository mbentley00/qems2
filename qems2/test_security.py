"""Who may reach what, and what user text may do to a page."""
import json
import time
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, RequestFactory
from django.utils import timezone

from qems2.qsub.model_utils import mark_discord_comments
from qems2.qsub.models import *
from qems2.qsub.utils import (ACF_STYLE_TOSSUP, ACF_STYLE_BONUS, QUESTION_CREATE, get_formatted_question_html,
                              http_url, safe_next_url, sanitize_html)

XSS = '<script>alert(1)</script>'
IMG = '<img src=x onerror=alert(1)>'


class SecurityBase(TestCase):
    def setUp(self):
        self.tu_type, _ = QuestionType.objects.get_or_create(question_type=ACF_STYLE_TOSSUP)
        self.bs_type, _ = QuestionType.objects.get_or_create(question_type=ACF_STYLE_BONUS)
        self.owner, self.editor, self.writer, self.outsider = [
            self._user(n) for n in ('owner', 'editor', 'writer', 'outsider')]
        self.qset, self.entry = self._set('Mine', self.owner)
        self.qset.editor.add(self.editor)
        self.qset.writer.add(self.writer)
        self.other, self.other_entry = self._set('Secret Set', self.outsider)
        self.tu = self._tossup(self.qset, self.entry, self.writer)
        self.other_tu = self._tossup(self.other, self.other_entry, self.outsider)

    def _user(self, name):
        return Writer.objects.get(user=User.objects.create_user(name, password='pw', email=name + '@t.com'))

    def _set(self, name, owner):
        dist = Distribution.objects.create(name=name + ' dist', created_by=owner)
        entry = DistributionEntry.objects.create(distribution=dist, category='History', subcategory='World',
                                                 min_tossups=1, min_bonuses=1)
        qset = QuestionSet.objects.create(name=name, date=timezone.now(), host='h', address='', owner=owner,
                                          num_packets=1, distribution=dist)
        qset.editor.add(owner)
        SetWideDistributionEntry.objects.create(question_set=qset, dist_entry=entry, num_tossups=5, num_bonuses=5)
        return qset, entry

    def _tossup(self, qset, entry, author, text='A clue.', answer='_Thing_'):
        tu = Tossup(question_set=qset, category=entry, author=author, question_type=self.tu_type,
                    tossup_text=text, tossup_answer=answer, question_number=1)
        tu.save_question(edit_type=QUESTION_CREATE, changer=author)
        return tu

    def _as(self, writer):
        self.client.logout()
        self.assertTrue(self.client.login(username=writer.user.username, password='pw'))


class CrossSetTests(SecurityBase):
    def _formset(self, prefix, **row):
        data = {prefix + '-TOTAL_FORMS': 1, prefix + '-INITIAL_FORMS': 1}
        data.update({'{0}-0-{1}'.format(prefix, k): v for k, v in row.items()})
        return data

    def test_a_distribution_page_only_edits_its_own_categories(self):
        self._as(self.owner)
        data = self._formset('distentry', entry_id=self.other_entry.id, category='Hacked', subcategory='x',
                             min_tossups=9, min_bonuses=9)
        data['name'] = 'Mine dist'
        self.client.post('/edit_distribution/{0}/'.format(self.qset.distribution_id), data)
        self.other_entry.refresh_from_db()
        self.assertEqual(self.other_entry.category, 'History')
        data['distentry-0-entry_id'] = self.entry.id
        self.client.post('/edit_distribution/{0}/'.format(self.qset.distribution_id), data)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.category, 'Hacked')

    def test_the_old_tiebreak_editor_is_gone(self):
        self._as(self.owner)
        self.assertEqual(self.client.get('/edit_tiebreak/1/').status_code, 404)

    def test_set_quotas_are_only_the_sets_own(self):
        self._as(self.owner)
        row = self.other.setwidedistributionentry_set.get()
        self.client.post('/edit_set_distribution/{0}/'.format(self.qset.id), self._formset(
            'distentry', entry_id=row.id, num_tossups=99, num_bonuses=99, category='a', subcategory='b'))
        row.refresh_from_db()
        self.assertEqual(row.num_tossups, 5)

    def test_notification_settings_are_only_your_own(self):
        theirs = WriterQuestionSetSettings.objects.filter(question_set=self.qset, writer=self.editor).first()
        if theirs is None:
            theirs = WriterQuestionSetSettings.objects.create(question_set=self.qset, writer=self.editor)
            theirs.create_per_category_writer_settings()
        row = theirs.percategorywritersettings_set.first()
        before = row.email_on_new_comments
        self._as(self.writer)
        data = self._formset('form', entry_id=row.id, distribution_entry_string='x')
        if not before:
            data['form-0-email_on_new_comments'] = 'on'
        self.client.post('/writer_question_set_settings/{0}/'.format(self.qset.id), data)
        row.refresh_from_db()
        self.assertEqual(row.email_on_new_comments, before)

    def test_a_question_cannot_be_added_to_another_sets_packet(self):
        theirs = Packet.objects.create(question_set=self.other, packet_name='R1', created_by=self.outsider)
        mine = Packet.objects.create(question_set=self.qset, packet_name='R1', created_by=self.owner)
        post = {'tossup_text': 'New clue.', 'tossup_answer': '_New_', 'category': self.entry.id,
                'question_type': self.tu_type.id}
        for who, packet, expected in ((self.owner, theirs, None), (self.owner, mine, mine.id),
                                      (self.writer, mine, None)):
            self._as(who)
            for url, extra in (('/add_tossups/{0}/{1}/'.format(self.qset.id, packet.id), {}),
                               ('/add_tossups/{0}/'.format(self.qset.id), {'packet': packet.id})):
                Tossup.objects.filter(tossup_answer='_New_').delete()
                self.client.post(url, dict(post, author=who.id, **extra))
                made = Tossup.objects.filter(tossup_answer='_New_').first()
                if made is not None:
                    self.assertEqual(made.packet_id, expected, (who, url, extra))
                self.assertFalse(Tossup.objects.filter(packet=theirs).exists())
                if expected or who is self.writer:
                    self.assertIsNotNone(made, (who, url))

    def _api(self, path, body, qset):
        key, _ = SetApiKey.objects.get_or_create(question_set=qset, defaults={'key': 'k{0}'.format(qset.id)})
        url = next(u for u in ('/api/discord/' + path + '/', '/api/' + path + '/', '/api/v1/' + path + '/')
                   if self.client.post(u).status_code != 404)
        return self.client.post(url, json.dumps(body), content_type='application/json',
                                HTTP_AUTHORIZATION='Bearer ' + key.key)

    def test_one_sets_key_cannot_touch_another_sets_playtest(self):
        event = {'external_id': 'e1', 'qid': self.other_tu.id, 'player_name': 'A', 'correct': True}
        comment = {'external_id': 'c1', 'qid': self.other_tu.id, 'text': 'theirs', 'author_name': 'A'}
        self.assertEqual(self._api('buzzes', {'events': [event]}, self.other).json()['results'][0]['status'], 'recorded')
        self.assertEqual(self._api('comments', {'comments': [comment]}, self.other).json()['results'][0]['status'],
                         'recorded')
        event.update(qid=self.tu.id, player_name='B')
        comment.update(qid=self.tu.id, text='mine')
        self.assertEqual(self._api('buzzes', {'events': [event]}, self.qset).json()['results'][0]['status'], 'recorded')
        self.assertEqual(self._api('comments', {'comments': [comment]}, self.qset).json()['results'][0]['status'],
                         'recorded')
        self.assertEqual(TossupBuzz.objects.get(tossup=self.other_tu).player_name, 'A')
        self.assertEqual(DiscordCommentRef.objects.get(question_set=self.other).comment.comment, 'theirs')

    def test_a_discord_thread_must_be_a_web_address(self):
        thread = {'external_id': 't1', 'qid': self.tu.id, 'url': 'javascript:alert(1)', 'title': 'x'}
        self.assertEqual(self._api('threads', {'threads': [thread]}, self.qset).json()['results'][0]['status'], 'error')
        self.assertFalse(DiscordThread.objects.exists())
        # One stored before the check is not linked to.
        DiscordThread.objects.create(question_set=self.qset, tossup=self.tu, url='javascript:alert(1)')
        self._as(self.owner)
        self.assertNotContains(self.client.get('/edit_tossup/{0}/'.format(self.tu.id)), 'javascript:alert(1)')

    def test_a_question_links_to_everywhere_it_was_played(self):
        def send(**item):
            item = dict({'qid': self.tu.id, 'qtype': 'tossup'}, **item)
            return self._api('threads', {'threads': [item]}, self.qset).json()['results'][0]['status']
        cliff = 'https://cliff.example/sessions/s?q=1'
        self.assertEqual(send(external_id='w', url='https://discord.com/channels/1/2', title="Writers' thread: x"), 'recorded')
        self.assertEqual(send(external_id='p', url='https://discord.com/channels/1/3', title='Public: x'), 'recorded')
        self.assertEqual(send(external_id='c', url=cliff, title='Cliff session: Packet 5'), 'recorded')
        # Said again, it's the same link; renamed, it's that link renamed.
        self.assertEqual(send(external_id='p', url='https://discord.com/channels/1/3', title='Public: x'), 'duplicate')
        self.assertEqual(send(external_id='p', url='https://discord.com/channels/1/3', title='Public thread: x'), 'updated')
        self.assertEqual(send(external_id='p', url='javascript:alert(1)', title=''), 'duplicate')
        self.assertEqual(DiscordThread.objects.count(), 3)
        self._as(self.owner)
        page = self.client.get('/edit_tossup/{0}/'.format(self.tu.id))
        for want in (cliff, 'channels/1/2', 'channels/1/3', 'Public thread: x', 'Cliff session: Packet 5'):
            self.assertContains(page, want)

    def test_outsiders_learn_nothing_of_a_private_set(self):
        self._as(self.writer)
        for url in ('/categories/{0}/{1}/'.format(self.other.id, self.other_entry.id),
                    '/search/{0}/'.format(self.other.id), '/search/{0}'.format(self.other.id),
                    '/search/?q=x&models=qsub.tossup&qset={0}'.format(self.other.id),
                    '/edit_tossup/{0}/'.format(self.other_tu.id)):
            self.assertNotContains(self.client.get(url, follow=True), 'Secret Set')
        self.assertNotEqual(self.client.session.get('nav_active_set'), self.other.id)


class QuestionRightsTests(SecurityBase):
    def _attempts(self):
        th = TossupHistory.objects.filter(question_history=self.tu.question_history).first()
        self.client.post('/restore_tossup/', {'th_id': th.id})
        self.client.post('/convert_tossup/', {'tossup_id': self.tu.id, 'target_type': ACF_STYLE_BONUS})
        s = SuggestedEdit.objects.create(question_set=self.qset, question_type='tossup', question_id=self.tu.id,
                                         field='tossup_text', new_value='Changed.', status='pending')
        self.client.post('/resolve_suggestion/', {'suggestion_id': s.id, 'action': 'accept'})
        self.client.post('/edit_tossup/{0}/'.format(self.tu.id), {
            'tossup_text': 'Changed.', 'tossup_answer': '_Changed_', 'category': self.entry.id,
            'author': self.writer.id, 'question_type': self.tu_type.id})
        self.client.post('/delete_tossup/', {'tossup_id': self.tu.id})

    def _untouched(self):
        tu = Tossup.objects.get(id=self.tu.id)
        self.assertEqual((tu.tossup_text, tu.tossup_answer), ('A clue.', '_Thing_'))
        self.assertEqual(TossupHistory.objects.filter(question_history=tu.question_history).count(), 1)

    def test_a_locked_question_is_closed_to_its_author(self):
        Tossup.objects.filter(id=self.tu.id).update(locked=True)
        self._as(self.writer)
        self._attempts()
        self._untouched()

    def test_an_author_taken_off_the_set_loses_the_question(self):
        self.qset.writer.remove(self.writer)
        self._as(self.writer)
        self._attempts()
        self._untouched()
        self.assertNotContains(self.client.get('/edit_tossup/{0}/'.format(self.tu.id)), 'A clue.')
        self.qset.proofreader.add(self.writer)
        self._attempts()
        self._untouched()

    def test_an_author_still_on_the_set_can_delete_an_unlocked_question(self):
        self._as(self.writer)
        self.client.post('/delete_tossup/', {'tossup_id': self.tu.id})
        self.assertFalse(Tossup.objects.filter(id=self.tu.id).exists())

    def test_a_writer_cannot_post_an_editors_fields(self):
        packet = Packet.objects.create(question_set=self.qset, packet_name='R1', created_by=self.owner)
        post = {'tossup_text': 'Better clue.', 'tossup_answer': '_Thing_', 'category': self.entry.id,
                'author': self.writer.id, 'question_type': self.tu_type.id,
                'locked': 'on', 'edited': 'on', 'packet': packet.id}
        url = '/edit_tossup/{0}/'.format(self.tu.id)
        self._as(self.writer)
        self.client.post(url, post)
        self.tu.refresh_from_db()
        self.assertEqual((self.tu.tossup_text, self.tu.locked, self.tu.edited, self.tu.packet_id),
                         ('Better clue.', False, False, None))
        self._as(self.editor)
        self.client.post(url, post)
        self.tu.refresh_from_db()
        # The edit page places nobody's question: only the grid and the bulk tools do,
        # and they number it.
        self.assertEqual((self.tu.locked, self.tu.edited, self.tu.packet_id), (True, True, None))


class SetRightsTests(SecurityBase):
    def test_only_owners_remove_editors_and_never_an_owner(self):
        co = self._user('co')
        self.qset.co_owners.add(co)
        self.qset.editor.add(co)
        self._as(self.editor)
        for target in (self.owner, co, self.editor):
            self.client.post('/delete_editor/', {'qset_id': self.qset.id, 'editor_id': target.id})
        self.assertEqual(self.qset.editor.count(), 3)
        self._as(self.owner)
        for target in (co, self.editor):
            self.client.post('/delete_editor/', {'qset_id': self.qset.id, 'editor_id': target.id})
        self.assertEqual(set(self.qset.editor.all()), {self.owner, co})

    def _settings(self, **extra):
        data = {'name': 'Mine', 'date': '01/01/2027', 'distribution': self.qset.distribution_id, 'num_packets': 1,
                'archived': 'on', 'packet_credits': 'posted', 'archived_shown': 1, 'credits_shown': 1,
                'head_edit_shown': 1, 'head_edit_status': 'on'}
        for field in QuestionSet._meta.fields:
            if field.name not in data and field.get_internal_type() in ('PositiveIntegerField', 'IntegerField'):
                data[field.name] = field.value_from_object(self.qset)
        data.update(extra)
        return self.client.post('/edit_question_set/{0}/'.format(self.qset.id), data)

    def test_owner_only_settings_need_an_owner(self):
        QuestionSet.objects.filter(id=self.qset.id).update(packet_credits='kept')
        self._as(self.editor)
        resp = self._settings()
        self.assertTrue(resp.context['form'].is_valid(), resp.context['form'].errors)
        self.qset.refresh_from_db()
        self.assertEqual((self.qset.archived, self.qset.packet_credits, self.qset.head_edit_status),
                         (False, 'kept', False))
        self._as(self.owner)
        self._settings()
        self.qset.refresh_from_db()
        self.assertEqual((self.qset.archived, self.qset.packet_credits, self.qset.head_edit_status),
                         (True, 'posted', True))
        # An editor saving the rest leaves them as the owner set them.
        self._as(self.editor)
        self._settings(archived='', packet_credits='', archived_shown='', credits_shown='', head_edit_shown='')
        self.qset.refresh_from_db()
        self.assertEqual((self.qset.archived, self.qset.packet_credits), (True, 'posted'))

    def test_other_peoples_role_groups_stay_private(self):
        group = RoleGroup.objects.create(name='Their Group', created_by=self.outsider)
        group.members.add(self.outsider)
        self._as(self.owner)
        url = '/attach_role_group/{0}/'.format(self.qset.id)
        self.assertNotContains(self.client.get(url), 'Their Group')
        self.client.post(url, {'role_group_id': group.id, 'role': 'editor'})
        self.assertFalse(self.qset.role_group_assignments.exists())

    def test_user_search_keeps_addresses_to_itself(self):
        self._as(self.writer)
        self.assertNotIn('@t.com', self.client.get('/user_search/', {'q': 'outsider'}).content.decode())
        self.assertEqual(self.client.get('/user_search/', {'q': '@t.com'}).json()['results'], [])
        self.assertEqual(len(self.client.get('/user_search/', {'q': 'outsider@t.com'}).json()['results']), 1)

    def test_tidying_leaves_a_shared_distributions_categories(self):
        debris = DistributionEntry.objects.create(distribution=self.other.distribution, category='RMP',
                                                  subcategory='World Mythology&gt; ~25806~ &lt;Editor: Someone')
        self.qset.distribution = self.other.distribution
        self.qset.save()
        self._as(self.owner)
        url = '/tidy_categories/{0}/'.format(self.qset.id)
        self.client.post(url, {'action': 'apply', 'target_{0}'.format(debris.id): self.other_entry.id})
        self.assertTrue(DistributionEntry.objects.filter(id=debris.id).exists())
        self.other.delete()
        self.client.post(url, {'action': 'apply', 'target_{0}'.format(debris.id): self.other_entry.id})
        self.assertFalse(DistributionEntry.objects.filter(id=debris.id).exists())


class MarkupTests(SecurityBase):
    def test_the_suggested_count_is_a_number(self):
        self._as(self.owner)
        url = '/edit_tossup/{0}/'.format(self.tu.id)
        self.assertNotContains(self.client.get(url, {'suggested': XSS}), 'alert(1)')
        self.assertContains(self.client.get(url, {'suggested': '2'}), '2 change(s) saved')

    def test_angle_brackets_in_a_question_are_text(self):
        html = get_formatted_question_html('~a~ <b onclick=x> ("PG") 1 < 2 &lt;', False, True, False, False)
        self.assertNotIn('<b ', html)
        self.assertIn('<i>a</i>', html)
        self.assertIn('1 &lt; 2 &lt;', html)

    def test_names_and_categories_cannot_carry_markup(self):
        DistributionEntry.objects.filter(id=self.entry.id).update(category='C' + IMG)
        User.objects.filter(id=self.writer.user_id).update(first_name='F' + IMG, last_name='L')
        Tossup.objects.filter(id=self.tu.id).update(tossup_text='Q' + IMG, tossup_answer='_A' + IMG + '_')
        TossupHistory.objects.filter(question_history=self.tu.question_history).update(tossup_text='Q' + IMG)
        bonus = Bonus(question_set=self.qset, category=self.entry, author=self.writer, question_type=self.bs_type,
                      leadin='L' + IMG, part1_text='P' + IMG, part1_answer='_A' + IMG + '_', part2_text='P',
                      part2_answer='_B_', part3_text='P', part3_answer='_C_', question_number=1)
        bonus.save_question(edit_type=QUESTION_CREATE, changer=self.writer)
        packet = Packet.objects.create(question_set=self.qset, packet_name='R' + IMG, created_by=self.owner)
        Tossup.objects.filter(id=self.tu.id).update(packet=packet)
        Bonus.objects.filter(id=bonus.id).update(packet=packet)
        self._as(self.owner)
        s, e = self.qset.id, self.entry.id
        for url in ('/edit_tossup/{0}/'.format(self.tu.id), '/edit_bonus/{0}/'.format(bonus.id),
                    '/tossup_history/{0}/'.format(self.tu.id), '/bonus_history/{0}/'.format(bonus.id),
                    '/edit_question_set/{0}/'.format(s), '/view_all_questions/{0}/'.format(s),
                    '/categories/{0}/{1}/'.format(s, e), '/edit_packet/{0}/'.format(packet.id),
                    '/view_packet/{0}/'.format(packet.id), '/packet_grid/{0}/'.format(s),
                    '/contributor/{0}/{1}/'.format(s, self.writer.id), '/bulk_change_set/{0}/'.format(s),
                    '/duplicate_check/{0}/'.format(s), '/activity/{0}/'.format(s),
                    '/search/?q=clue&models=qsub.tossup&qset={0}'.format(s)):
            resp = self.client.get(url, follow=True)
            self.assertEqual(resp.status_code, 200, url)
            self.assertNotIn('<img src=x', resp.content.decode(), url)
            self.assertNotIn('&amp;lt;img', resp.content.decode(), url)   # escaped once, not twice

    def test_sanitize_html_keeps_bare_tags_only(self):
        self.assertEqual(sanitize_html('<b onclick="x()">a</b><span onmouseover=x>c</span>' + XSS
                                       + '<span style="text-decoration: underline">d</span><!--x-->'),
                         '<b>a</b>c<u>d</u>')


class RequestTests(SecurityBase):
    def test_headers(self):
        resp = self.client.get('/accounts/login/')
        self.assertEqual(resp['X-Frame-Options'], 'DENY')
        self.assertEqual(resp['X-Content-Type-Options'], 'nosniff')

    def test_redirects_stay_here(self):
        req = RequestFactory().get('/')
        for bad in ('//evil.com', 'https://evil.com/x', '/\\evil.com', 'javascript:alert(1)', '', None):
            self.assertEqual(safe_next_url(req, bad, '/d/'), '/d/', bad)
        self.assertEqual(safe_next_url(req, '/a/?b=1', '/d/'), '/a/?b=1')
        self._as(self.owner)
        resp = self.client.post('/add_packet/{0}/'.format(self.qset.id), HTTP_REFERER='https://evil.com/')
        self.assertEqual(resp['Location'], '/packet_grid/{0}/'.format(self.qset.id))
        resp = self.client.get('/merge_category/{0}/'.format(self.qset.id), {'next': '//evil.com'})
        if resp.status_code == 302:
            self.assertNotIn('evil', resp['Location'])

    def test_http_url(self):
        self.assertEqual(http_url('https://discord.com/x'), 'https://discord.com/x')
        for bad in ('javascript:alert(1)', 'JaVaScript://x/%0aalert(1)', 'data:text/html,x', '//x.com', None):
            self.assertEqual(http_url(bad), '')

    def test_a_get_neither_signs_out_nor_runs_the_ai_check(self):
        self._as(self.owner)
        self.client.get('/logout/')
        self.assertIn('_auth_user_id', self.client.session)
        self.client.post('/logout/')
        self.assertNotIn('_auth_user_id', self.client.session)
        User.objects.filter(id=self.owner.user_id).update(is_superuser=True)
        self._as(self.owner)
        with mock.patch('qems2.qsub.ai.grammar_check_questions') as run:
            self.assertEqual(self.client.get('/ai_grammar_check/{0}/'.format(self.qset.id)).status_code, 405)
        run.assert_not_called()

    def test_the_profile_page_cannot_rename_an_account(self):
        self._as(self.writer)
        self.client.post('/profile/', {'username': 'owner', 'first_name': 'New', 'last_name': 'Name',
                                       'email': 'writer@t.com'})
        user = User.objects.get(id=self.writer.user_id)
        self.assertEqual((user.username, user.first_name), ('writer', 'New'))

    def test_subscribers_do_not_see_each_others_addresses(self):
        for w in (self.owner, self.editor):
            s, _ = WriterQuestionSetSettings.objects.get_or_create(question_set=self.qset, writer=w)
            s.email_on_all_new_questions = True
            s.save()
        mail.outbox = []
        self._tossup(self.qset, self.entry, self.writer)
        end = time.time() + 5
        while time.time() < end and len(mail.outbox) < 2:
            time.sleep(0.02)
        self.assertEqual(sorted(m.to for m in mail.outbox), [['editor@t.com'], ['owner@t.com']])
        self.assertTrue(all(not m.cc and not m.bcc for m in mail.outbox))
