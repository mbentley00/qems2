import io
import json

from docx import Document

from qems2.qsub import distribution_lines as dl
from qems2.qsub import packet_structure as ps
from qems2.qsub import pdf_export
from qems2.qsub import special_questions as sq
from qems2.qsub.model_utils import bonus_to_tossup
from qems2.qsub.models import *
from qems2.qsub.packetizer import auto_packetize
from qems2.qsub.utils import ACF_STYLE_TOSSUP
from qems2.test_special_questions import LOOSE, PAIR, ROUND, SpecialQuestionCase, TRACES

QUARTERS = [
    {'name': 'First quarter', 'rows': [{'type': 'tossup', 'count': 8, 'powers': True}]},
    {'name': 'Second quarter', 'rows': [{'type': 'lightning', 'count': 3, 'parts': 10}]},
    {'name': 'Third quarter', 'rows': [{'type': 'related', 'count': 6, 'powers': True}]},
    {'name': 'Fourth quarter', 'rows': [{'type': 'tossup', 'count': 8, 'powers': True}]}]


class StructureCase(SpecialQuestionCase):
    ENABLED = False

    def create(self, name='Made', **extra):
        resp = self.client.post('/create_question_set/', dict({
            'name': name, 'date': '2026-08-01', 'distribution': self.dist.id, 'num_packets': 2,
            'max_acf_tossup_length': 750, 'max_acf_bonus_length': 400}, **extra))
        if resp.status_code != 302:
            return resp
        return QuestionSet.objects.get(name=name)

    def quarters(self, name='Made', **extra):
        return self.create(name, **dict({'tournament_type': 'custom', 'packet_structure': json.dumps(QUARTERS)},
                                        **extra))

    def get(self, url, status=200):
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, status, url)
        return resp.content.decode('utf-8', 'replace')

    def structure(self, sections, qset=None, **extra):
        return self.client.post('/packet_structure/%d/' % (qset or self.qset).id, dict({
            'tournament_type': 'custom', 'packet_structure': json.dumps(sections)}, **extra))


class CreateTests(StructureCase):

    def test_standard_and_tossup_only(self):
        q = self.create(tournament_type='standard', packet_size_tu=18, packet_size_bs=17,
                        tiebreak_tu=1, tiebreak_bs=2, extras_tu=3, extras_bs=4)
        self.assertEqual((q.tossups_per_packet, q.bonuses_per_packet, q.tossups_only, q.packet_structure),
                         (18, 17, False, ''))
        self.assertEqual((q.tiebreak_tossups_per_packet, q.tiebreak_bonuses_per_packet,
                          q.extra_tossups, q.extra_bonuses), (1, 2, 3, 4))
        t = self.create('Only', tournament_type='tossup', packet_size_tu=24)
        self.assertEqual((t.tossups_per_packet, t.tossups_only, sq.enabled_kinds(t)), (24, True, []))
        for made in (q, t):
            for url in ('set_distribution', 'edit_question_set', 'packet_grid'):
                body = self.get('/%s/%d/' % (url, made.id))
                found = TRACES.search(body)
                self.assertIsNone(found, '%s: %s' % (url, found and body[found.start() - 80:found.end() + 40]))
            self.assertNotIn('class="sd-counts-head"', self.get('/set_distribution/%d/' % made.id))

    def test_four_quarters(self):
        q = self.quarters(tiebreak_tu=1, tiebreak_lightning=1, extras_tu=5, extras_related=4, extras_lightning=2,
                          extras_single=9)
        self.assertEqual((q.tossups_per_packet, q.bonuses_per_packet, q.tossups_only), (16, 0, True))
        self.assertEqual((q.lightning_rounds, q.lightning_per_packet, q.lightning_parts), (True, 3, 10))
        self.assertEqual((q.related_bonuses, q.related_per_packet, q.single_bonuses), (True, 6, False))
        self.assertEqual((q.tiebreak_tossups_per_packet, q.extra_tossups, q.lightning_tiebreak_per_packet,
                          q.extra_related, q.extra_lightning, q.extra_single), (1, 5, 1, 4, 2, 0))
        self.assertEqual(sq.BY_KEY['lightning'].required(q), 10)
        self.assertEqual(sq.BY_KEY['related'].required(q), 16)
        self.assertEqual([ps.describe(s) for s in ps.stored(q)], [
            '8 tossups with powers', '3 lightning rounds', '6 tossups with powers and a related 1-part bonus',
            '8 tossups with powers'])

    def test_tossups_and_bonuses_row(self):
        q = self.create(tournament_type='custom', packet_structure=json.dumps(
            [{'name': '', 'rows': [{'type': 'both', 'count': 10}, {'type': 'single', 'count': 2}]}]))
        self.assertEqual((q.tossups_per_packet, q.bonuses_per_packet, q.tossups_only, q.single_per_packet),
                         (10, 10, False, 2))

    def test_what_cannot_be_read_creates_nothing(self):
        for raw in ('', '[]', '{', '[1]', '[{"name":"A","rows":[{"type":"x","count":1}]}]',
                    '[{"name":"A","rows":[{"type":"tossup","count":"many"}]}]',
                    '[{"name":"A","rows":[{"type":"tossup","count":-1}]}]',
                    '[{"name":"A","rows":[{"type":"lightning","count":1,"parts":900}]}]'):
            resp = self.create(tournament_type='custom', packet_structure=raw)
            self.assertEqual(getattr(resp, 'status_code', None), 200, raw)
        self.assertFalse(QuestionSet.objects.filter(name='Made').exists())

    def test_only_a_custom_set_skips_the_paste_page(self):
        for i, (kind, tail) in enumerate((('custom', ''), ('standard', 'paste/?new=1'), ('tossup', 'paste/?new=1'))):
            resp = self.client.post('/create_question_set/', {
                'name': 'New %d' % i, 'date': '2026-08-01', 'distribution': self.dist.id, 'num_packets': 2,
                'max_acf_tossup_length': 750, 'max_acf_bonus_length': 400, 'source': 'write',
                'tournament_type': kind, 'packet_structure': json.dumps(QUARTERS)})
            q = QuestionSet.objects.get(name='New %d' % i)
            self.assertEqual(resp.url, '/set_distribution/{0}/{1}'.format(q.id, tail))
            self.get(resp.url)

    def test_copying_a_set(self):
        q = self.quarters(extras_lightning=2, tiebreak_related=1)
        self.save_targets(q, 'lightning', {'History': 4})
        body = self.get('/create_question_set/')
        self.assertIn('data-structure="[{&quot;name&quot;: &quot;First quarter', body)
        c = self.quarters('Copy', source='copy', copy_source=q.id, copy_extras='1')
        self.assertEqual((c.extra_lightning, c.related_tiebreak_per_packet), (2, 1))
        self.assertEqual({t.category: t.count for t in c.special_targets.all()}, {'History': 4})

    def save_targets(self, q, kind, counts):
        dl.save_special_targets(q, {kind: counts})


class EditTests(StructureCase):

    def test_overflow_is_asked_about_and_can_be_undone(self):
        for n in (1, 2):
            self.ordinary(self.p1, n)
        sections = [{'name': 'A', 'rows': [{'type': 'tossup', 'count': 1}, {'type': 'bonus', 'count': 2}]}]
        resp = self.structure(sections)
        self.assertContains(resp, 'no longer fits and will move')
        self.qset.refresh_from_db()
        self.assertEqual((self.qset.packet_structure, self.qset.tossups_per_packet), ('', 2))
        self.assertEqual(self.structure(sections, confirm_move='1').status_code, 302)
        self.qset.refresh_from_db()
        self.assertEqual(self.qset.tossups_per_packet, 1)
        self.assertEqual(Tossup.objects.filter(packet=self.p1).count(), 1)
        self.assertEqual(Bonus.objects.filter(packet=self.p1).count(), 2)
        self.client.post('/undo_packet_grid_change/', {'qset_id': self.qset.id})
        self.assertEqual(Tossup.objects.filter(packet=self.p1, question_number=2).count(), 1)

    def test_back_to_standard(self):
        self.structure(QUARTERS)
        self.qset.refresh_from_db()
        self.assertTrue(self.qset.lightning_rounds)
        self.client.post('/packet_structure/%d/' % self.qset.id, {
            'tournament_type': 'standard', 'packet_size_tu': 20, 'packet_size_bs': 20})
        self.qset.refresh_from_db()
        self.assertEqual((self.qset.packet_structure, sq.enabled_kinds(self.qset), self.qset.tossups_only,
                          self.qset.bonuses_per_packet), ('', [], False, 20))

    def test_only_editors(self):
        self.client.login(username='sq_writer', password='pw')
        self.assertContains(self.structure(QUARTERS), 'editors can change')
        self.qset.refresh_from_db()
        self.assertEqual(self.qset.packet_structure, '')

    def test_settings_do_not_undo_it(self):
        self.structure(QUARTERS)
        self.client.post('/edit_question_set/%d/' % self.qset.id, {
            'name': 'SQ Set', 'date': '01/01/2026', 'num_packets': '2', 'distribution': str(self.dist.id),
            'max_acf_tossup_length': '750', 'max_acf_bonus_length': '650'})
        self.qset.refresh_from_db()
        self.assertEqual((self.qset.tossups_only, self.qset.tossups_per_packet), (True, 16))
        self.assertTrue(self.qset.packet_structure)


class DistributionTests(StructureCase):

    def test_page_and_save(self):
        q = self.quarters()
        url = '/set_distribution/%d/' % q.id
        body = self.get(url)
        for text in ('sd-counts-head', '>Tossups</h4>', 'data-slot="lightning"', 'data-slot="related"',
                     'name="tiebreak_lightning"', 'name="extras_related"'):
            self.assertIn(text, body)
        self.assertNotIn('extras_single', body)
        line = q.distribution_lines.first()
        post = {'num_packets': 3, 'tiebreak_tu': 1, 'extras_tu': 2, 'tiebreak_lightning': 1, 'extras_lightning': 3,
                'tiebreak_related': 0, 'extras_related': 7,
                'target_category_lightning': ['History'], 'target_count_lightning': ['5'],
                'line_count': q.distribution_lines.count()}
        post.update(self.line_fields(body))
        resp = self.client.post(url, post)
        self.assertEqual(resp.status_code, 302, resp.content.decode()[:200] if resp.status_code != 302 else '')
        q.refresh_from_db()
        self.assertEqual((q.num_packets, q.tossups_per_packet, q.bonuses_per_packet), (3, 16, 0))
        self.assertEqual((q.extra_tossups, q.lightning_tiebreak_per_packet, q.extra_lightning, q.extra_related),
                         (2, 1, 3, 7))
        self.assertEqual({(t.kind, t.category): t.count for t in q.special_targets.all()},
                         {('lightning', 'History'): 5})
        self.assertEqual(q.distribution_lines.count(), 1 if line else 0)
        sections = {s['kind'].key: s for s in dl.special_sections(q)}
        self.assertEqual((sections['lightning']['required'], sections['lightning']['left']), (15, 10))

        post['target_count_lightning'] = ['lots']
        resp = self.client.post(url, post)
        self.assertContains(resp, 'is not a whole number')
        self.assertContains(resp, 'value="lots"')

    def line_fields(self, body):
        """What the page's own category boxes would post."""
        from html.parser import HTMLParser
        out = {}

        class P(HTMLParser):
            def handle_starttag(self, tag, attrs):
                a = dict(attrs)
                if tag == 'input' and a.get('name', '').startswith('line-') and '__' not in a['name'] and (
                        a.get('type') not in ('checkbox', 'radio') or 'checked' in a):
                    out[a['name']] = a.get('value', '')
        P().feed(body)
        return out


class PacketTests(StructureCase):

    def fill(self):
        self.structure([
            {'name': 'First half', 'rows': [{'type': 'tossup', 'count': 1, 'powers': True}]},
            {'name': 'Break', 'rows': [{'type': 'lightning', 'count': 1, 'parts': 4}]},
            {'name': 'Second half', 'rows': [{'type': 'tossup', 'count': 1}, {'type': 'related', 'count': 1}]}])
        self.qset.refresh_from_db()
        for n in (1, 2, 3):
            self.ordinary(self.p1, n)
        Bonus.objects.filter(question_set=self.qset).delete()
        self.make('lightning', ROUND, self.p1, 1)
        self.make('related', PAIR, self.p1, 1)

    ORDER = ['First half: 1 tossup with powers', 'Break: 1 lightning round',
             'Second half: 1 tossup, 1 tossup and a related 1-part bonus', 'Tiebreakers']

    def in_order(self, text):
        at = [text.find(h) for h in self.ORDER]
        self.assertNotIn(-1, at, text[:3000])
        self.assertEqual(at, sorted(at))

    def test_document_word_and_pdf_go_by_section(self):
        self.fill()
        for order in ('', '?order=interleaved'):
            body = self.get('/view_packet/%d/%s' % (self.p1.id, order))
            self.in_order(body)
            self.assertEqual(body.count('class="doc-question"'), 5)
        resp = self.client.get('/export_packet/%d/docx/' % self.p1.id)
        self.in_order('\n'.join(p.text for p in Document(io.BytesIO(resp.content)).paragraphs))
        seen, real = [], pdf_export._heading

        def heading(pdf, text, *args, **kwargs):
            seen.append(text)
            return real(pdf, text, *args, **kwargs)
        pdf_export._heading = heading
        try:
            resp = self.client.get('/export_packet/%d/pdf/' % self.p1.id)
        finally:
            pdf_export._heading = real
        self.assertEqual(resp.content[:4], b'%PDF')
        self.in_order('\n'.join(seen))

    def test_an_ordinary_set_keeps_its_two_lists(self):
        self.ordinary(self.p1, 1)
        body = self.get('/view_packet/%d/' % self.p1.id)
        self.assertIn('<h4 class="doc-section">Tossups</h4>', body)
        self.assertIn('id="doc-list-bonuses"', body)

    def test_lightning_rounds_in_a_packet_differ_in_category(self):
        other = DistributionEntry.objects.create(distribution=self.dist, category='Science', subcategory='Physics')
        self.structure([{'name': 'A', 'rows': [{'type': 'tossup', 'count': 1},
                                               {'type': 'lightning', 'count': 2, 'parts': 4}]}])
        self.qset.refresh_from_db()
        made = [self.make('lightning', ROUND) for _ in range(4)]
        for q in made[:2]:
            Bonus.every.filter(id=q.id).update(category=other)
        auto_packetize(self.qset, 2, 1, 0, {}, created_by=self.owner, seed=1)
        placed = sq.BY_KEY['lightning'].questions(question_set=self.qset, packet__isnull=False)
        self.assertEqual(placed.count(), 4)
        for packet in {q.packet for q in placed}:
            self.assertEqual(sorted(sq.BY_KEY['lightning'].questions(packet=packet)
                                    .values_list('category__category', flat=True)), ['History', 'Science'])


class NumberedWhenMovedTests(StructureCase):
    """Nothing may put a question in a packet without a number: the grid has
    nowhere to show it."""

    def test_converting_a_bonus(self):
        self.ordinary(self.p1, 1)
        bonus = Bonus.objects.get(packet=self.p1)
        tossup = bonus_to_tossup(bonus, ACF_STYLE_TOSSUP)
        self.assertEqual((tossup.packet, tossup.question_number), (self.p1, 2))

    def test_bulk_move(self):
        self.ordinary(self.p1, 1)
        self.ordinary(self.p2, 1)
        tu = Tossup.objects.get(packet=self.p1)
        self.client.post('/bulk_change_set/%d/' % self.qset.id, {
            'confirm': 'True', 'change-type': 'packet-step2',
            'num-tossups': 1, 'num-bonuses': 0, 'new-packet': self.p2.id, 'tossup-id-0': tu.id})
        tu.refresh_from_db()
        self.assertEqual((tu.packet, tu.question_number), (self.p2, 2))
