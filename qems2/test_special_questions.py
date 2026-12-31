import csv
import io
import json
import re

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from qems2.qsub import special_questions as sq
from qems2.qsub.models import *
from qems2.qsub.packetizer import auto_packetize
from qems2.qsub.utils import ACF_STYLE_BONUS, ACF_STYLE_TOSSUP, QUESTION_CREATE

ROUND = """U.K. IN THE 1990S
In the 1990s, who or what was the…
1. Labour Party Prime Minister that took office in 1997?
ANSWER: Tony Blair [Anthony Charles Lynton Blair]

2. [m] Ecstasy-fuelled parties?
ANSWER: _rave_s

3. Sheep born in 1996?
ANSWER: Dolly

4. [e] River with a new barrier?
ANSWER: Thames"""

PAIR = """This man wrote ~Zebra Crossing~.
ANSWER: _Smith_
BONUS: Smith lived in this city.
ANSWER: _Leeds_"""

LOOSE = """BONUS: Name this element with symbol Xq.
ANSWER: _xeqium_"""

#: Words that may not appear anywhere in a set with no special types
TRACES = re.compile(r'lightning|related tossup|related 1-part|related_bonus|single-part|single_bonus|add_special', re.I)


class SpecialQuestionCase(TestCase):
    ENABLED = True

    def setUp(self):
        self.tu_type = QuestionType.objects.get_or_create(question_type=ACF_STYLE_TOSSUP)[0]
        self.bs_type = QuestionType.objects.get_or_create(question_type=ACF_STYLE_BONUS)[0]
        self.owner = Writer.objects.get(user=User.objects.create_user('sq_owner', password='pw', email='o@t.com'))
        self.writer = Writer.objects.get(user=User.objects.create_user('sq_writer', password='pw', email='w@t.com'))
        self.dist = Distribution.objects.create(name='SQ dist')
        self.cat = DistributionEntry.objects.create(
            distribution=self.dist, category='History', subcategory='British')
        self.qset = QuestionSet.objects.create(
            name='SQ Set', date=timezone.now(), host='h', address='', owner=self.owner, num_packets=2,
            distribution=self.dist, tossups_per_packet=2, bonuses_per_packet=2,
            lightning_rounds=self.ENABLED, related_bonuses=self.ENABLED, single_bonuses=self.ENABLED,
            lightning_parts=4, lightning_per_packet=1, related_per_packet=2, single_per_packet=1)
        SetWideDistributionEntry.objects.create(question_set=self.qset, dist_entry=self.cat,
                                                num_tossups=4, num_bonuses=4)
        self.owner.question_set_editor.add(self.qset)
        self.writer.question_set_writer.add(self.qset)
        self.p1, self.p2 = [Packet.objects.create(question_set=self.qset, packet_name='Packet 0%d' % n,
                                                  created_by=self.owner) for n in (1, 2)]
        self.client.login(username='sq_owner', password='pw')

    def make(self, kind, text, packet=None, number=None):
        kind = sq.BY_KEY[kind]
        q = kind.model(kind=kind.key, question_set=self.qset, author=self.writer, category=self.cat,
                       packet=packet, question_number=number,
                       question_type=self.tu_type if kind.base == 'tossup' else self.bs_type)
        sq.apply_text(q, text)
        q.save_question(edit_type=QUESTION_CREATE, changer=self.writer)
        return q

    def make_all(self, packet=None, number=None):
        return (self.make('lightning', ROUND, packet, number), self.make('related', PAIR, packet, number),
                self.make('single', LOOSE, packet, number))

    def ordinary(self, packet=None, number=None):
        t = Tossup(question_set=self.qset, author=self.writer, category=self.cat, packet=packet,
                   question_number=number, tossup_text='An ordinary clue.', tossup_answer='_plain_',
                   question_type=self.tu_type)
        t.save_question(edit_type=QUESTION_CREATE, changer=self.writer)
        b = Bonus(question_set=self.qset, author=self.writer, category=self.cat, packet=packet,
                  question_number=number, leadin='For ten.', part1_text='a', part1_answer='_one_',
                  part2_text='b', part2_answer='_two_', part3_text='c', part3_answer='_three_',
                  question_type=self.bs_type)
        b.save_question(edit_type=QUESTION_CREATE, changer=self.writer)
        return t, b

    def get(self, url, status=200):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, status, url)
        return resp.content.decode() if not resp.streaming else b''.join(resp.streaming_content)

    def post_json(self, url, data):
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 200, url)
        return json.loads(resp.content)


class TextLayoutTests(SpecialQuestionCase):

    def test_round_trip(self):
        for kind, text in (('lightning', ROUND), ('related', PAIR), ('single', LOOSE)):
            q = self.make(kind, text)
            again = sq.BY_KEY[kind].model(kind=kind)
            once = sq.format_text(q)
            sq.apply_text(again, once)
            self.assertEqual(sq.format_text(again), once)
            self.assertIsNone(sq.problem(q))

    def test_lightning_fields(self):
        q = Bonus.every.get(id=self.make('lightning', ROUND).id)
        self.assertEqual(q.title, 'U.K. IN THE 1990S')
        self.assertTrue(q.leadin.startswith('In the 1990s'))
        self.assertEqual(sq.part_count(q), 4)
        self.assertEqual(q.part4_answer, 'Thames')
        self.assertEqual((q.part2_difficulty, q.part4_difficulty), ('m', 'e'))

    def test_difficulty_goes_with_the_number(self):
        q = self.make('lightning', ROUND)
        self.assertIn('\n2m. Ecstasy', sq.format_text(q))
        self.assertIn('\n3. Sheep', sq.format_text(q))
        for typed in ('2m. Ecstasy', '\\B2m.\\B Ecstasy', '2M) Ecstasy', '2. [m] Ecstasy'):
            again = Bonus(kind='lightning')
            sq.apply_text(again, ROUND.replace('2. [m] Ecstasy', typed))
            self.assertEqual((again.part2_difficulty, again.part2_text),
                             ('m', 'Ecstasy-fuelled parties?'), typed)
        rest, found = sq.extract(sq.format_text(q).split('\n'), self.qset)
        self.assertEqual([f.kind for f in found], ['lightning'])

    def test_a_missing_piece_is_named(self):
        q = Bonus(kind='lightning')
        sq.apply_text(q, 'Title\n1. Something?\n2. Another?\nANSWER: x')
        self.assertIsNotNone(sq.problem(q))
        q = Tossup(kind='related')
        sq.apply_text(q, 'Stem\nANSWER: x')
        self.assertIn('Bonus', sq.problem(q)[2])

    def test_extract(self):
        text = '\n\n'.join(['Ordinary clue.\nANSWER: _plain_ {History - British}', ROUND, PAIR, LOOSE,
                            'Leadin. For 10 points each:\n[10] a\nANSWER: b\n[10] c\nANSWER: d\n[10] e\nANSWER: f'])
        rest, found = sq.extract(text.split('\n'), self.qset)
        self.assertEqual([f.kind for f in found], ['lightning', 'related', 'single'])
        rest = '\n'.join(rest)
        self.assertIn('Ordinary clue', rest)
        self.assertIn('[10] e', rest)
        self.assertNotIn('Zebra', rest)
        self.assertNotIn('Xq', rest)


class OffByDefaultTests(SpecialQuestionCase):
    ENABLED = False

    def test_new_sets_have_none(self):
        fresh = QuestionSet(name='x')
        self.assertEqual(sq.enabled_kinds(fresh), [])

    def test_no_page_mentions_them(self):
        t, b = self.ordinary(self.p1, 1)
        s, p = self.qset.id, self.p1.id
        for url in ['/question_sets/', '/packet_grid/%d/' % s, '/packet_grid/%d/?view=category' % s,
                    '/view_packet/%d/' % p, '/edit_packet/%d/' % p, '/view_all_questions/%d/' % s,
                    '/categories/%d/%d/' % (s, self.cat.id), '/category_doc/%d/%d/' % (s, self.cat.id),
                    '/category_tags/%d/' % s, '/questions_remaining/%d/' % s, '/bulk_change_set/%d/' % s,
                    '/contributor/%d/%d/' % (s, self.writer.id), '/type_questions/%d/' % s,
                    '/edit_tossup/%d/' % t.id, '/edit_bonus/%d/' % b.id, '/add_tossups/%d/' % s,
                    '/add_bonuses/%d/ACF/' % s, '/packetize_set/%d/' % s, '/style_check/%d/' % s,
                    '/search/%d/' % s, '/advanced_search/%d/' % s, '/quick_search/%d/' % s,
                    '/search/?q=clue&models=qsub.tossup&qset=%d' % s,
                    '/activity/%d/' % s, '/recap/%d/' % s, '/packet_grid_state/%d/' % s]:
            resp = self.client.get(url)
            self.assertIn(resp.status_code, (200,), url)
            body = re.sub(r'<script src=.*?</script>', '', resp.content.decode())
            found = TRACES.search(body)
            self.assertIsNone(found, '%s: %s' % (url, found and body[max(0, found.start() - 80):found.end() + 40]))
        for fmt in ('csv', 'yapp-json'):
            self.assertIsNone(TRACES.search(self.client.get(
                '/export_question_set/%d/%s/' % (s, fmt)).content.decode('utf-8', 'replace')), fmt)

    def test_cannot_be_added(self):
        for kind in sq.BY_KEY:
            self.get('/add_special/%d/%s/' % (self.qset.id, kind), 404)

    def test_typed_text_is_read_as_before(self):
        lines = PAIR.split('\n')
        self.assertEqual(sq.extract(lines, self.qset), (lines, []))

    def _settings(self, **extra):
        self.client.post('/edit_question_set/%d/' % self.qset.id, dict({
            'name': 'SQ Set', 'date': '01/01/2026', 'num_packets': '2', 'distribution': str(self.dist.id),
            'max_acf_tossup_length': '750', 'max_acf_bonus_length': '650'}, **extra))
        self.qset.refresh_from_db()

    def test_settings_leave_them_alone(self):
        self.qset.lightning_rounds = True
        self.qset.save()
        self._settings()
        self.assertTrue(self.qset.lightning_rounds)
        self.assertIn('Lightning', self.get('/question_sets/') + self.get('/packet_grid/%d/' % self.qset.id))

    def test_create_page(self):
        resp = self.client.post('/create_question_set/', {
            'name': 'Made', 'date': '2026-08-01', 'distribution': self.dist.id, 'num_packets': 2,
            'max_acf_tossup_length': 750, 'max_acf_bonus_length': 400})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(sq.enabled_kinds(QuestionSet.objects.get(name='Made')), [])


class PagesTests(SpecialQuestionCase):

    def test_every_listing_shows_them(self):
        self.ordinary(self.p1, 1)
        self.make_all(self.p1, 1)
        s = self.qset.id
        for url in ['/packet_grid/%d/' % s, '/packet_grid/%d/?view=category' % s, '/view_packet/%d/' % self.p1.id,
                    '/edit_packet/%d/' % self.p1.id, '/view_all_questions/%d/' % s,
                    '/categories/%d/%d/' % (s, self.cat.id), '/category_doc/%d/%d/' % (s, self.cat.id),
                    '/contributor/%d/%d/' % (s, self.writer.id), '/edit_question_set/%d/' % s,
                    '/bulk_change_set/%d/' % s]:
            body = self.get(url)
            for text in ('IN THE 1990S', 'Smith', 'xeqium'):
                if 'view=category' in url and text != 'plain':
                    continue
                self.assertIn(text, body, url)
        for url in ['/questions_remaining/%d/' % s, '/question_sets/', '/category_tags/%d/' % s,
                    '/style_check/%d/' % s, '/activity/%d/' % s, '/recap/%d/' % s,
                    '/view_packet/%d/?order=interleaved' % self.p1.id, '/packet_issues/%d/' % self.p1.id,
                    '/packet_style_issues/%d/' % self.p1.id, '/view_all_comments/%d/' % s,
                    '/search/%d/?q=1990S&qset=%d&models=qsub.bonus&category=All' % (s, s),
                    '/quick_search_results/?q=1990S&qset=%d' % s, '/type_questions/%d/' % s]:
            self.get(url)

    def search(self, **extra):
        resp = self.client.get('/search/', dict({'qset': self.qset.id,
                                                 'category': 'All'}, **extra))
        return sorted(sq.slot_type(q) for q in resp.context['result'])

    def one_of_each(self):
        self.ordinary()
        self.make_all()
        for model in (Tossup, Bonus):       # one word that finds them all
            model.every.update(search_question_content='everyword')

    def test_search_by_type(self):
        self.one_of_each()
        q = {'q': 'everyword'}
        self.assertEqual(self.search(models=['qsub.tossup', 'qsub.bonus'], **q),
                         ['bonus', 'lightning', 'related', 'single', 'tossup'])
        self.assertEqual(self.search(models=['qsub.tossup', 'qsub.bonus'], types_shown=1, **q), ['bonus', 'tossup'])
        for kind in sq.BY_KEY:
            self.assertEqual(self.search(models=['qsub.' + kind], types_shown=1, **q), [kind])
        body = self.get('/search/%d/' % self.qset.id)
        self.assertIn('qsub.lightning', body)

    def test_a_round_is_found_by_its_title_among_answers(self):
        self.make_all()
        self.assertEqual(self.search(q='1990S', models=['qsub.bonus'], answers_only=1), ['lightning'])
        got = json.loads(self.get('/quick_search_results/?q=u.k. in&qset=%d&types=bonus' % self.qset.id))
        self.assertEqual([r['label'] for r in got['results']], ['Lightning round'])

    def test_advanced_and_quick_search_by_type(self):
        self.one_of_each()
        for kind in ['tossup', 'bonus'] + list(sq.BY_KEY):
            resp = self.client.get('/advanced_search/', {'qset': self.qset.id, 'type': kind, 'run': 1})
            self.assertEqual([sq.slot_type(q) for q in resp.context['result']], [kind])
            got = json.loads(self.get('/quick_search_results/?qset=%d&types=%s&types_shown=1&writer=%d' % (
                self.qset.id, kind, self.writer.id)))
            self.assertEqual(len(got['results']), 1, kind)
        resp = self.client.get('/advanced_search/', {'qset': self.qset.id, 'type': 'both', 'run': 1, 'text': 'everyword'})
        self.assertEqual(len(resp.context['result']), 5)
        # an easy part past the third
        resp = self.client.get('/advanced_search/', {'qset': self.qset.id, 'difficulty': 'e', 'run': 1})
        self.assertEqual([sq.slot_type(q) for q in resp.context['result']], ['lightning'])
        self.get('/quick_search/%d/' % self.qset.id)

    def test_jump_links_reach_every_type(self):
        for url in ('/edit_question_set/%d/', '/view_all_questions/%d/', '/categories/%d/{0}/'.format(self.cat.id)):
            body = self.get(url % self.qset.id)
            for target in ['tossups', 'bonuses'] + ['special-' + k for k in sq.BY_KEY]:
                self.assertEqual(body.count('id="%s"' % target), 1, (url, target))
                # above each of the five tables but its own, and once at the end
                self.assertEqual(body.count('href="#%s"' % target), 5, (url, target))

    def test_counted_apart_from_tossups_and_bonuses(self):
        self.ordinary()
        self.make_all()
        self.assertEqual((self.qset.tossup_set.count(), self.qset.bonus_set.count()), (1, 1))
        self.assertEqual([(p['kind'].key, p['written'], p['required']) for p in sq.progress(self.qset)],
                         [('lightning', 1, 2), ('related', 1, 4), ('single', 1, 2)])

    def test_add_edit_and_history(self):
        for kind, text, new in (('lightning', ROUND, ROUND.replace('Dolly', 'Molly')),
                                ('related', PAIR, PAIR.replace('Leeds', 'Hull')),
                                ('single', LOOSE, LOOSE.replace('xeqium', 'yodium'))):
            url = '/add_special/%d/%s/' % (self.qset.id, kind)
            self.get(url)
            resp = self.client.post(url, {'special_text': text, 'category': self.cat.id,
                                          'author': self.owner.id})
            self.assertEqual(resp.status_code, 302, kind + str(re.findall(r'alert-box.*?</div>', resp.content.decode(), re.S)))
            q = sq.BY_KEY[kind].questions(question_set=self.qset).get()
            self.assertEqual((q.author, q.category), (self.owner, self.cat))
            self.get(resp['Location'])
            edit = '/edit_%s/%d/' % (sq.BY_KEY[kind].base, q.id)
            body = self.client.post(edit, {'special_text': new, 'category': self.cat.id,
                                           'author': self.owner.id, 'edited': 'on'}).content.decode()
            self.assertIn('Your changes have been saved', body)
            q.refresh_from_db()
            self.assertTrue(q.edited)
            changed = {'lightning': 'Molly', 'related': 'Hull', 'single': 'yodium'}[kind]
            self.assertIn(changed, sq.format_text(q))
            hist = self.get('/%s_history/%d/' % (sq.BY_KEY[kind].base, q.id))
            self.assertIn(changed, hist)
            old = {'lightning': 'Dolly', 'related': 'Leeds', 'single': 'xeqium'}[kind]
            self.assertIn(old, hist)
            # a save with something missing is refused and keeps what was typed
            bad = self.client.post(edit, {'special_text': 'only this', 'category': self.cat.id,
                                          'author': self.owner.id}).content.decode()
            self.assertIn('only this', bad)
            q.refresh_from_db()
            self.assertIn(changed, sq.format_text(q))

    def test_restore(self):
        q = self.make('lightning', ROUND)
        sq.apply_text(q, ROUND.replace('Thames', 'Severn'))
        q.save_question(edit_type=1, changer=self.owner)
        first = BonusHistory.objects.filter(question_history=q.question_history).order_by('id').first()
        self.client.post('/restore_bonus/', {'bh_id': first.id, 'qset_id': self.qset.id})
        q.refresh_from_db()
        self.assertEqual(q.part4_answer, 'Thames')

    def test_inline_save_and_suggestion(self):
        q = self.make('related', PAIR)
        got = self.post_json('/inline_save_question/', {
            'question_type': 'tossup', 'question_id': q.id, 'special_text': PAIR.replace('Leeds', 'York')})
        self.assertTrue(got['ok'], got)
        q.refresh_from_db()
        self.assertEqual(q.bonus_answer, '_York_')
        self.client.post('/suggest_edit/', {'question_type': 'tossup', 'question_id': q.id,
                                                'field_special_text': PAIR.replace('Leeds', 'Bath')})
        s = SuggestedEdit.objects.get()
        self.assertIn('York', self.get('/edit_tossup/%d/' % q.id))
        got = self.post_json('/resolve_suggestion/', {'suggestion_id': s.id, 'action': 'accept'})
        self.assertTrue(got['ok'], got)
        q.refresh_from_db()
        self.assertEqual(q.bonus_answer, '_Bath_')

    def test_delete(self):
        for q, url, field in ((self.make('related', PAIR), '/delete_tossup/', 'tossup_id'),
                              (self.make('lightning', ROUND), '/delete_bonus/', 'bonus_id')):
            self.client.post(url, {field: q.id})
            self.assertFalse(type(q).every.filter(id=q.id).exists())

    def test_delete_set(self):
        self.make_all(self.p1, 1)
        self.client.post('/delete_set/', {'qset_id': self.qset.id})
        self.assertEqual(Tossup.every.count() + Bonus.every.count(), 0)


class GridTests(SpecialQuestionCase):

    def state(self):
        return json.loads(self.client.get('/packet_grid_state/%d/' % self.qset.id).content)

    def test_move_swap_unassign_undo(self):
        t, b = self.ordinary(self.p1, 1)
        for kind, text in (('lightning', ROUND), ('related', PAIR), ('single', LOOSE)):
            q, other = self.make(kind, text, self.p1, 1), self.make(kind, text, self.p2, 1)
            self.assertIn('%s|%d|1' % (kind, self.p1.id), self.state()['cells'])
            got = self.post_json('/move_packet_question/', {
                'question_type': kind, 'question_id': q.id, 'target_packet_id': self.p2.id, 'target_number': 1})
            self.assertTrue(got['success'], got)
            q.refresh_from_db(), other.refresh_from_db()
            self.assertEqual((q.packet, other.packet), (self.p2, self.p1))
            self.assertTrue(self.post_json('/undo_packet_grid_change/', {'qset_id': self.qset.id})['success'])
            q.refresh_from_db(), other.refresh_from_db()
            self.assertEqual((q.packet, other.packet), (self.p1, self.p2))
            self.assertTrue(self.post_json('/unassign_packet_question/', {
                'question_type': kind, 'question_id': q.id})['success'])
            q.refresh_from_db()
            self.assertIsNone(q.packet)
            self.assertEqual(self.state()['shape']['unpacketized_' + kind], 1)
        # the ordinary questions sharing number 1 never moved
        t.refresh_from_db(), b.refresh_from_db()
        self.assertEqual((t.packet, b.packet), (self.p1, self.p1))

    def test_assign_and_clear(self):
        self.make_all()
        self.assertTrue(self.post_json('/assign_unpacketized/', {'qset_id': self.qset.id})['success'])
        for k in sq.KINDS:
            q = k.questions().get()
            self.assertEqual((q.packet, q.question_number), (self.p1, 1), k.key)
        self.post_json('/clear_packet/', {'packet_id': self.p1.id})
        for k in sq.KINDS:
            self.assertIsNone(k.questions().get().packet)

    def test_packetize(self):
        for _ in range(3):
            self.make_all()
        auto_packetize(self.qset, 2, 2, 2, {}, created_by=self.owner, seed=1)
        for k in sq.KINDS:
            placed = list(k.questions().order_by('packet__packet_name', 'question_number')
                          .values_list('packet__packet_name', 'question_number'))
            self.assertNotIn(None, [p for p, _n in placed], k.key)
            self.assertEqual(len(set(placed)), 3)

    def test_swap_candidates(self):
        a, b = self.make('single', LOOSE, self.p1, 1), self.make('single', LOOSE.replace('xeq', 'zeq'))
        self.ordinary()
        resp = self.client.get('/swap_candidates/', {'question_type': 'single', 'question_id': a.id,
                                                     'qset_id': self.qset.id})
        self.assertIn('zeqium', resp.content.decode())
        self.assertNotIn('plain', resp.content.decode())


class InOutTests(SpecialQuestionCase):

    def test_exports(self):
        self.ordinary(self.p1, 1)
        self.make_all(self.p1, 1)
        s = self.qset.id
        for fmt in ('csv', 'tsv', 'docx', 'docx-by-category', 'docx-packetized', 'pdf', 'yapp-json', 'yapp2-json'):
            data = self.get('/export_question_set/%d/%s/' % (s, fmt)) if fmt in ('csv', 'tsv') else \
                self.client.get('/export_question_set/%d/%s/' % (s, fmt))
            if fmt in ('csv', 'tsv'):
                self.assertIn('Lightning Round Title', data)
                self.assertIn('Zebra Crossing', data)
            else:
                self.assertEqual(data.status_code, 200, fmt)
                self.assertNotIn('text/html', data['Content-Type'], fmt)

    def test_packet_documents_hold_them(self):
        import zipfile
        from docx import Document
        self.ordinary(self.p1, 1)
        self.make_all(self.p1, 1)
        resp = self.client.get('/export_question_set/%d/docx-packetized/' % self.qset.id)
        raw = b''.join(resp.streaming_content) if resp.streaming else resp.content
        z = zipfile.ZipFile(io.BytesIO(raw))
        docs = [io.BytesIO(z.read(n)) for n in z.namelist() if n.endswith('.docx')] or [io.BytesIO(raw)]
        text = '\n'.join(p.text for d in docs for p in Document(d).paragraphs)
        for want in ('U.K. IN THE 1990S', '4e. River', 'BONUS: Smith lived', 'symbol Xq'):
            self.assertIn(want, text)

    def test_csv_round_trip(self):
        from qems2.qsub.set_importer import import_set_from_file
        originals = self.make_all(self.p1, 1)
        self.ordinary(self.p1, 1)
        data = self.client.get('/export_question_set/%d/csv/' % self.qset.id).content
        summary = import_set_from_file(SimpleUploadedFile('s.csv', data), 'Copy', self.owner)
        self.assertEqual(summary['errors'], [])
        copy = summary['question_set']
        self.assertEqual([k.key for k in sq.enabled_kinds(copy)], ['lightning', 'related', 'single'])
        self.assertEqual(copy.lightning_parts, 4)
        for q in originals:
            got = sq.BY_KEY[q.kind].questions(question_set=copy).get()
            self.assertEqual(sq.format_text(got), sq.format_text(q))
            self.assertEqual(str(got.category), str(q.category))
        self.assertEqual((copy.tossup_set.count(), copy.bonus_set.count()), (1, 1))

    def test_plain_csv_import_switches_nothing_on(self):
        from qems2.qsub.set_importer import import_set_from_file
        self.ordinary()
        data = self.client.get('/export_question_set/%d/csv/' % self.qset.id).content
        copy = import_set_from_file(SimpleUploadedFile('s.csv', data), 'Copy', self.owner)['question_set']
        self.assertEqual(sq.enabled_kinds(copy), [])

    def typed(self):
        tag = ' {History - British}'
        return '\n\n'.join(['Ordinary clue.\nANSWER: _plain_' + tag, ROUND + tag, PAIR + tag, LOOSE])

    def test_type_questions(self):
        body = self.client.post('/type_questions/', {'questions': self.typed(), 'qset_id': self.qset.id}).content.decode()
        fields = {}
        for name, value in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', body, re.S):
            import html
            fields[name] = html.unescape(value)
        self.assertEqual(fields['num-specials'], '3')
        self.assertEqual(fields['num-tossups'], '1')
        # the last has no category: refused, then given one
        self.client.post('/complete_upload/', fields)
        self.assertEqual(Bonus.every.count(), 0)
        fields['special-category-2'] = 'History - British'
        resp = self.client.post('/complete_upload/', fields)
        self.assertEqual(resp.status_code, 302)
        for k in sq.KINDS:
            self.assertEqual(k.questions().get().category, self.cat)
        self.assertEqual(sq.part_count(Bonus.every.get(kind='lightning')), 4)

    def test_type_questions_without_the_preview(self):
        QuestionSet.objects.filter(id=self.qset.id).update(skip_type_questions_preview=True, warn_missing_category_tags=False)
        self.client.post('/type_questions/', {'questions': self.typed() + ' {History - British}',
                                              'qset_id': self.qset.id})
        self.assertEqual([k.questions().count() for k in sq.KINDS], [1, 1, 1])

    def test_live_counts(self):
        got = self.post_json('/live_question_counts/', {'qset_id': self.qset.id, 'text': self.typed()})
        self.assertEqual(got['tossups'], 1)
        self.assertEqual(got['specials'], ['1 lightning round', '1 tossup with related 1-part bonus', '1 single-part bonus'])


class ActivityTests(SpecialQuestionCase):

    def test_an_edit_outside_the_first_three_parts_is_described(self):
        from qems2.qsub.views import _describe_change
        for kind, text, old, new, where in (
                ('lightning', ROUND, 'new barrier', 'newer barrier', 'in the text'),
                ('lightning', ROUND, 'U.K. IN', 'BRITAIN IN', 'in the text'),
                ('related', PAIR, 'Leeds', 'Hull', 'in the answer line')):
            q = self.make(kind, text)
            sq.apply_text(q, text.replace(old, new))
            q.save_question(edit_type=1, changer=self.owner)
            history = TossupHistory if kind == 'related' else BonusHistory
            rows = list(history.objects.filter(question_history=q.question_history).order_by('id'))
            self.assertIn(where, _describe_change(type(q), rows[0], rows[-1:]))

    def test_dropping_a_part(self):
        from qems2.qsub.views import _describe_change
        q = self.make('lightning', ROUND)
        sq.apply_text(q, ROUND[:ROUND.index('4. ')])
        q.save_question(edit_type=1, changer=self.owner)
        rows = list(BonusHistory.objects.filter(question_history=q.question_history).order_by('id'))
        self.assertIn('in the text', _describe_change(Bonus, rows[0], rows[-1:]))
