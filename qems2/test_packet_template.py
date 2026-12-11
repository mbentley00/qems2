import io
import json
from datetime import datetime

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from qems2.qsub.models import *


class PacketTemplateTests(TestCase):
    """An editor uploads a packetization template: a sheet saying which
    category goes in each slot of each packet. It plans empty slots and never
    moves a question that is already placed."""

    HEADER = 'Packet,New Packet,Half,Rand,Category,Position,Question Type,Sequence,Subcategory\n'

    def setUp(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        self.Upload = SimpleUploadedFile
        self.ou = User.objects.create_user('ptpl_owner', password='pw', email='ptpl@t.com')
        self.owner = Writer.objects.get(user=self.ou)
        self.wu = User.objects.create_user('ptpl_writer', password='pw', email='ptplw@t.com')
        self.dist = Distribution.objects.create(name='Packet Template Dist')
        self.e = {}
        for cat, sub in [('Science', 'Physics'), ('Science', 'Math'), ('Literature', 'American'),
                         ('History', ''), ('Arts', 'Audio')]:
            self.e[(cat, sub)] = DistributionEntry.objects.create(
                distribution=self.dist, category=cat, subcategory=sub)
        self.qset = QuestionSet.objects.create(
            name='Template Set', date=timezone.now(), host='h', address='', owner=self.owner,
            num_packets=2, distribution=self.dist, tossups_per_packet=3, bonuses_per_packet=3)
        self.owner.question_set_editor.add(self.qset)
        self.client.login(username='ptpl_owner', password='pw')
        self.url = '/packet_template/{0}/'.format(self.qset.id)

    def _tossup(self, key, text='t'):
        return Tossup.objects.create(
            author=self.owner, question_set=self.qset, tossup_text=text, tossup_answer='_a_',
            category=self.e[key], created_date=datetime.now(), last_changed_date=datetime.now())

    def _bonus(self, key):
        return Bonus.objects.create(
            author=self.owner, question_set=self.qset, leadin='l',
            part1_text='p1', part1_answer='_a1_', part2_text='p2', part2_answer='_a2_',
            part3_text='p3', part3_answer='_a3_', category=self.e[key],
            created_date=datetime.now(), last_changed_date=datetime.now())

    def _sheet(self):
        # The layout of the real thing: extra columns, a broad Category and a
        # full-path Subcategory, packets as bare numbers.
        return self.HEADER + (
            '1,9,1,0.5,Science,1,Tossup,4,Science - Physics mechanics\n'
            '1,9,1,0.5,Science,2,Tossup,4,Science - Math any\n'
            '1,9,1,0.5,History,3,Tossup,4,History - World South Asia\n'
            '1,9,1,0.5,Thought,1,Bonus,4,Literature - American poetry\n'
            '2,7,1,0.5,Science,1,Tossup,4,Science - Physics any\n'
            '2,7,1,0.5,Arts,2,Tossup,4,Arts - Audio - Opera any\n'
            '2,7,1,0.5,Thought,4,Tossup,4,Philosophy - 500-1600\n')

    def _upload(self, text=None, name='tpl.csv'):
        return self.client.post(self.url, {'sheet': self.Upload(name, (text or self._sheet()).encode('utf-8'))})

    def _slot(self, packet, qtype, number):
        return PacketTemplateSlot.objects.get(packet__packet_name=packet, question_type=qtype,
                                              question_number=number)

    def test_parsing_reads_the_named_columns_and_ignores_the_rest(self):
        from qems2.qsub import packet_template as pt
        rows = pt.parse_template_sheet('t.csv', self._sheet().encode('utf-8'))
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[0], {'packet': '1', 'type': 'tossup', 'number': 1,
                                   'category': 'Science', 'subcategory': 'Science - Physics mechanics'})
        self.assertEqual(rows[3]['type'], 'bonus')

    def test_parsing_errors_name_the_line(self):
        from qems2.qsub import packet_template as pt
        for text, needle in [
                ('Packet,Category\n1,Science\n', 'Question Number'),
                ('Packet,Number,Category\n1,1,Science\n', 'Type column'),
                ('Packet,Number,Type,Category\n1,x,Tossup,Science\n', 'Line 2'),
                ('Packet,Number,Type,Category\n1,1,Essay,Science\n', 'Line 2'),
                ('Packet,Number,Type,Category\n1,1,Tossup,Science\n1,1,TU,History\n', 'more than once'),
                ('Packet,Number,Type,Category\n1,1,Tossup,\n', 'category is blank')]:
            with self.assertRaises(pt.PacketTemplateError) as cm:
                pt.parse_template_sheet('t.csv', text.encode('utf-8'))
            self.assertIn(needle, str(cm.exception))

    def test_xlsx_numbers_are_read_as_whole_packets(self):
        import openpyxl
        from qems2.qsub import packet_template as pt
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['Packet', 'Question Number', 'Type', 'Category'])
        ws.append([13.0, 2.0, 'Bonus', 'History'])
        buf = io.BytesIO()
        wb.save(buf)
        rows = pt.parse_template_sheet('t.xlsx', buf.getvalue())
        self.assertEqual((rows[0]['packet'], rows[0]['number']), ('13', 2))

    def test_upload_saves_slots_creates_packets_and_moves_nothing(self):
        placed = Packet.objects.create(question_set=self.qset, packet_name='Packet 01', created_by=self.owner)
        tu = self._tossup(('History', ''))
        tu.packet, tu.question_number = placed, 1
        tu.save()
        loose = self._tossup(('Science', 'Physics'))
        resp = self._upload()
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(PacketTemplateSlot.objects.filter(question_set=self.qset).count(), 7)
        # "1" is the existing Packet 01; "2" continues its naming.
        self.assertEqual(sorted(p.packet_name for p in self.qset.packet_set.all()),
                         ['Packet 01', 'Packet 02'])
        self.assertEqual(self._slot('Packet 01', 'tossup', 1).label(), 'Science - Physics mechanics')
        tu.refresh_from_db(); loose.refresh_from_db()
        self.assertEqual((tu.packet_id, tu.question_number), (placed.id, 1))
        self.assertIsNone(loose.packet_id)

    def test_a_second_upload_replaces_the_first(self):
        self._upload()
        self._upload('Packet,Number,Type,Category\n1,1,Tossup,History\n')
        self.assertEqual(PacketTemplateSlot.objects.filter(question_set=self.qset).count(), 1)
        self.assertEqual(self.qset.packet_set.count(), 2)

    def test_a_bad_sheet_leaves_the_template_alone(self):
        self._upload()
        resp = self._upload('Packet,Number,Type,Category\n1,zero,Tossup,History\n')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(PacketTemplateSlot.objects.filter(question_set=self.qset).count(), 7)

    def test_categories_match_the_sets_own_by_name_most_specific_first(self):
        from qems2.qsub import packet_template as pt
        index = pt.path_index(self.qset)
        r = lambda cat, sub: pt.resolve(cat, sub, index)
        self.assertEqual(r('Science', 'Science - Physics mechanics'), ('Science', 'Physics'))
        self.assertEqual(r('Science', 'Science - Math any'), ('Science', 'Math'))
        self.assertEqual(r('Science', 'Physics'), ('Science', 'Physics'))
        self.assertEqual(r('Arts', 'Arts - Audio - Opera any'), ('Arts', 'Audio'))
        # The subcategory says where it belongs even when the broad column differs.
        self.assertEqual(r('Thought', 'Literature - American poetry'), ('Literature', 'American'))
        self.assertEqual(r('science: physics', ''), ('Science', 'Physics'))
        self.assertEqual(r('History', ''), ('History',))
        # Never by a shared word, and never a category the set lacks.
        self.assertIsNone(r('Thought', 'Philosophy - 500-1600'))
        self.assertIsNone(r('Computer Science', ''))

    def test_assigning_unpacketized_follows_the_template(self):
        self._upload()
        physics1 = self._tossup(('Science', 'Physics'))
        physics2 = self._tossup(('Science', 'Physics'))
        physics3 = self._tossup(('Science', 'Physics'))
        math = self._tossup(('Science', 'Math'))
        history = self._tossup(('History', ''))
        audio = self._tossup(('Arts', 'Audio'))
        lit_bonus = self._bonus(('Literature', 'American'))
        sci_bonus = self._bonus(('Science', 'Math'))
        resp = self.client.post('/assign_unpacketized/', {'qset_id': self.qset.id})
        body = json.loads(resp.content)
        self.assertTrue(body['success'])
        self.assertIn('Placed 6', body['message'])
        self.assertIn('2 left unpacketized', body['message'])

        def where(q):
            q.refresh_from_db()
            return (q.packet.packet_name, q.question_number) if q.packet_id else None
        self.assertEqual(where(physics1), ('Packet 01', 1))
        self.assertEqual(where(physics2), ('Packet 02', 1))
        self.assertIsNone(where(physics3))          # no third Physics slot
        self.assertEqual(where(math), ('Packet 01', 2))
        self.assertEqual(where(history), ('Packet 01', 3))
        self.assertEqual(where(audio), ('Packet 02', 2))
        self.assertEqual(where(lit_bonus), ('Packet 01', 1))
        self.assertIsNone(where(sci_bonus))         # the template plans no Science bonus
        self.assertEqual(self.qset.packet_set.count(), 2)   # no overflow packets

        # One undo puts all of them back.
        undo = json.loads(self.client.post('/undo_packet_grid_change/', {'qset_id': self.qset.id}).content)
        self.assertTrue(undo['success'])
        self.assertEqual(Tossup.objects.filter(question_set=self.qset, packet=None).count(), 6)
        self.assertEqual(Bonus.objects.filter(question_set=self.qset, packet=None).count(), 2)

    def test_a_hand_placed_question_keeps_its_slot(self):
        self._upload()
        p1 = Packet.objects.get(question_set=self.qset, packet_name='Packet 01')
        squatter = self._tossup(('History', ''))
        squatter.packet, squatter.question_number = p1, 1    # a Physics slot
        squatter.save()
        physics = self._tossup(('Science', 'Physics'))
        self.client.post('/assign_unpacketized/', {'qset_id': self.qset.id})
        squatter.refresh_from_db(); physics.refresh_from_db()
        self.assertEqual((squatter.packet_id, squatter.question_number), (p1.id, 1))
        self.assertEqual((physics.packet.packet_name, physics.question_number), ('Packet 02', 1))

    def test_a_broad_slot_does_not_take_what_a_specific_slot_wants(self):
        self._upload('Packet,Number,Type,Category\n1,1,Tossup,Science\n1,2,Tossup,Science - Physics\n')
        physics = self._tossup(('Science', 'Physics'))
        math = self._tossup(('Science', 'Math'))
        self.client.post('/assign_unpacketized/', {'qset_id': self.qset.id})
        physics.refresh_from_db(); math.refresh_from_db()
        self.assertEqual(physics.question_number, 2)
        self.assertEqual(math.question_number, 1)

    def test_without_a_template_assigning_works_as_before(self):
        self._tossup(('History', ''))
        body = json.loads(self.client.post('/assign_unpacketized/', {'qset_id': self.qset.id}).content)
        self.assertTrue(body['success'])
        self.assertNotIn('template', body['message'])
        self.assertEqual(Tossup.objects.filter(question_set=self.qset, packet=None).count(), 0)

    def test_the_grid_labels_empty_planned_slots_and_has_their_rows(self):
        self._upload()
        html = self.client.get('/packet_grid/{0}/'.format(self.qset.id)).content.decode('utf-8')
        self.assertIn('data-plan="Science - Physics mechanics"', html)
        self.assertIn('<div class="cell-plan" title="Planned by the packet template">Philosophy - 500-1600</div>', html)
        # Slot 4 is past the set's three per packet; the row exists, and the
        # live poll agrees about it so the page does not reload forever.
        state = json.loads(self.client.get('/packet_grid_state/{0}/'.format(self.qset.id)).content)
        self.assertEqual(state['shape']['tossup_rows'], 4)
        self.assertIn('data-qtype="tossup" data-num="4" data-plan="Philosophy - 500-1600"', html)

    def test_the_page_shows_the_matches_and_what_did_not_match(self):
        self._upload()
        html = self.client.get(self.url).content.decode('utf-8')
        self.assertIn('7 slots in 2 packets', html)
        self.assertIn('1 category in the template is not in this set', html)
        self.assertIn('Replace template', html)

    def test_remove_drops_the_template_and_moves_nothing(self):
        self._upload()
        physics = self._tossup(('Science', 'Physics'))
        self.client.post('/assign_unpacketized/', {'qset_id': self.qset.id})
        self.client.post(self.url, {'action': 'remove'})
        self.assertFalse(PacketTemplateSlot.objects.filter(question_set=self.qset).exists())
        physics.refresh_from_db()
        self.assertIsNotNone(physics.packet_id)

    def test_deleting_a_packet_takes_its_slots(self):
        self._upload()
        Packet.objects.get(question_set=self.qset, packet_name='Packet 02').delete()
        self.assertEqual(PacketTemplateSlot.objects.filter(question_set=self.qset).count(), 4)

    def test_the_example_is_this_sets_and_uploads_cleanly(self):
        from qems2.qsub import packet_template as pt
        rows = pt.example_rows(self.qset)
        self.assertEqual(rows[0], ['Packet', 'Question Number', 'Type', 'Category'])
        self.assertEqual(len(rows) - 1, 2 * (3 + 3))
        index = pt.path_index(self.qset)
        self.assertTrue(all(pt.resolve(r[3], '', index) for r in rows[1:]))
        for fmt in ('csv', 'xlsx'):
            resp = self.client.get('/packet_template_example/{0}/{1}/'.format(self.qset.id, fmt))
            self.assertEqual(resp.status_code, 200)
            self.assertIn('attachment', resp['Content-Disposition'])
            parsed = pt.parse_template_sheet('e.' + fmt, resp.content)
            self.assertEqual(len(parsed), 12)

    def test_a_tossups_only_set_needs_no_type_column_and_skips_bonuses(self):
        from qems2.qsub import packet_template as pt
        rows = pt.parse_template_sheet('t.csv', b'Packet,Number,Category\n1,1,History\n', tossups_only=True)
        self.assertEqual(rows[0]['type'], 'tossup')
        rows = pt.parse_template_sheet(
            't.csv', b'Packet,Number,Type,Category\n1,1,Tossup,History\n1,1,Bonus,History\n', tossups_only=True)
        self.assertEqual(len(rows), 1)

    def test_only_editors_can_see_or_set_a_template(self):
        self.client.logout()
        self.client.login(username='ptpl_writer', password='pw')
        self.assertContains(self.client.get(self.url), 'Only an owner or editor')
        self._upload()
        self.assertFalse(PacketTemplateSlot.objects.filter(question_set=self.qset).exists())
        resp = self.client.get('/packet_template_example/{0}/csv/'.format(self.qset.id))
        self.assertNotIn('Content-Disposition', resp)

    # --- Removing every question from one packet --------------------------

    def _filled_packet(self):
        packet = Packet.objects.create(question_set=self.qset, packet_name='Packet 01', created_by=self.owner)
        other = Packet.objects.create(question_set=self.qset, packet_name='Packet 02', created_by=self.owner)
        placed = [self._tossup(('History', '')), self._tossup(('Science', 'Math')),
                  self._bonus(('Arts', 'Audio'))]
        for n, q in enumerate(placed, start=1):
            q.packet, q.question_number = packet, n
            q.save()
        stays = self._tossup(('History', ''))
        stays.packet, stays.question_number = other, 1
        stays.save()
        return packet, placed, stays

    def test_clearing_a_packet_unpacketizes_only_its_questions_and_undoes(self):
        packet, placed, stays = self._filled_packet()
        body = json.loads(self.client.post('/clear_packet/', {'packet_id': packet.id}).content)
        self.assertTrue(body['success'])
        self.assertIn('Removed 3', body['message'])
        for q in placed:
            q.refresh_from_db()
            self.assertIsNone(q.packet_id)
            self.assertIsNone(q.question_number)
        stays.refresh_from_db()
        self.assertIsNotNone(stays.packet_id)
        self.assertTrue(Packet.objects.filter(id=packet.id).exists())
        self.assertEqual(PacketSlotVacancy.objects.filter(packet=packet).count(), 3)

        self.client.post('/undo_packet_grid_change/', {'qset_id': self.qset.id})
        for n, q in enumerate(placed, start=1):
            q.refresh_from_db()
            self.assertEqual((q.packet_id, q.question_number), (packet.id, n))

    def test_only_editors_can_clear_a_packet(self):
        packet, placed, _ = self._filled_packet()
        self.client.logout()
        self.client.login(username='ptpl_writer', password='pw')
        body = json.loads(self.client.post('/clear_packet/', {'packet_id': packet.id}).content)
        self.assertFalse(body['success'])
        placed[0].refresh_from_db()
        self.assertEqual(placed[0].packet_id, packet.id)

    def test_the_grid_offers_to_clear_each_packet(self):
        self._filled_packet()
        html = self.client.get('/packet_grid/{0}/'.format(self.qset.id)).content.decode('utf-8')
        self.assertIn('clear-packet-btn', html)
        self.assertIn('grid-toolbar', html)


class AssignWithinRulesTests(TestCase):
    """"Assign unpacketized to packets" obeys the quotas and rules the
    packetizer obeys, against what each packet already holds; the second
    button places everything regardless."""

    def setUp(self):
        self.ou = User.objects.create_user('awr_owner', password='pw', email='awr@t.com')
        self.owner = Writer.objects.get(user=self.ou)
        self.dist = Distribution.objects.create(name='Assign Rules Dist')
        self.e = {c: DistributionEntry.objects.create(distribution=self.dist, category=c, subcategory='')
                  for c in ('History', 'Science', 'Literature')}
        self.qset = QuestionSet.objects.create(
            name='Assign Rules Set', date=timezone.now(), host='h', address='', owner=self.owner,
            num_packets=2, distribution=self.dist, tossups_per_packet=3, bonuses_per_packet=3)
        self.owner.question_set_editor.add(self.qset)
        self.p1 = Packet.objects.create(question_set=self.qset, packet_name='Packet 01', created_by=self.owner)
        self.p2 = Packet.objects.create(question_set=self.qset, packet_name='Packet 02', created_by=self.owner)
        self.client.login(username='awr_owner', password='pw')

    def _quota(self, path, low, high):
        PacketizationEntry.objects.create(
            question_set=self.qset, path=path, depth=0,
            min_tossups=low, max_tossups=high, min_bonuses=low, max_bonuses=high)

    def _tu(self, cat, packet=None, number=None):
        return Tossup.objects.create(
            author=self.owner, question_set=self.qset, tossup_text='t', tossup_answer='_a_',
            category=self.e[cat], packet=packet, question_number=number,
            created_date=datetime.now(), last_changed_date=datetime.now())

    def _assign(self, **extra):
        data = {'qset_id': self.qset.id}
        data.update(extra)
        return json.loads(self.client.post('/assign_unpacketized/', data).content)

    def _packets_of(self, questions):
        out = []
        for q in questions:
            q.refresh_from_db()
            out.append(q.packet.packet_name if q.packet_id else None)
        return out

    def test_a_category_at_its_maximum_takes_no_more(self):
        for cat in ('History', 'Science', 'Literature'):
            self._quota(cat, 1, 1)
        placed = self._tu('History', self.p1, 1)
        history = [self._tu('History'), self._tu('History')]
        science = [self._tu('Science'), self._tu('Science')]
        body = self._assign()
        self.assertTrue(body['success'])
        self.assertIn('Placed 3', body['message'])
        self.assertIn('1 left unpacketized', body['message'])
        # One Science to each packet; the only History slot left is Packet 02's.
        self.assertEqual(sorted(self._packets_of(science)), ['Packet 01', 'Packet 02'])
        self.assertEqual(sorted(self._packets_of(history), key=str), [None, 'Packet 02'])
        placed.refresh_from_db()
        self.assertEqual((placed.packet_id, placed.question_number), (self.p1.id, 1))
        self.assertEqual(self.qset.packet_set.count(), 2)

    def test_a_slot_owed_to_another_category_is_not_taken(self):
        self._quota('History', 1, 2)
        self._quota('Science', 1, 1)
        self._quota('Literature', 1, 1)
        self._tu('History', self.p1, 1)
        self._tu('Science', self.p1, 2)        # Packet 01's last slot is Literature's
        history = [self._tu('History'), self._tu('History')]
        body = self._assign()
        # One goes where History is short (Packet 02). The other is within
        # History's maximum everywhere, but every free slot is owed elsewhere.
        self.assertEqual(sorted(self._packets_of(history), key=str), [None, 'Packet 02'])
        self.assertIn('1 left unpacketized', body['message'])

    def test_question_order_rules_are_kept(self):
        anchor = self._tu('History', self.p1, 1)
        loose = self._tu('Science')
        QuestionOrderConstraint.objects.create(
            question_set=self.qset, source_type='tossup', source_id=loose.id,
            target_type='tossup', target_id=anchor.id,
            kind=QuestionOrderConstraint.APART, packets=1)
        for _ in range(4):
            Tossup.objects.filter(id=loose.id).update(packet=None, question_number=None)
            self._assign()
            self.assertEqual(self._packets_of([loose]), ['Packet 02'])

    def test_new_questions_avoid_their_neighbours_category(self):
        self.qset.tossups_per_packet = 5
        self.qset.save()
        self._tu('History', self.p1, 1)
        self._tu('Science', self.p1, 3)
        self._tu('Literature', self.p1, 5)
        for n in range(1, 6):
            self._tu('Science', self.p2, n)          # Packet 02 is full
        for _ in range(4):
            Tossup.objects.filter(packet=self.p1, question_number__in=(2, 4)).delete()
            self._tu('History')
            self._tu('Literature')
            self._assign()
            row = {q.question_number: q.category.category
                   for q in Tossup.objects.filter(packet=self.p1).select_related('category')}
            # History beside History, or Literature beside Literature, is the
            # other way round; this is the one with no two alike touching.
            self.assertEqual((row[2], row[4]), ('Literature', 'History'))

    def test_missing_packets_are_made_up_to_the_sets_count_and_no_further(self):
        self.p2.delete()
        loose = [self._tu('History') for _ in range(8)]
        body = self._assign()
        self.assertIn('Created 1 packet', body['message'])
        self.assertIn('Placed 6', body['message'])
        self.assertIn('2 left unpacketized', body['message'])
        self.assertEqual(self.qset.packet_set.count(), 2)
        self.assertEqual(self._packets_of(loose).count(None), 2)

    def test_one_undo_takes_them_all_back_out(self):
        loose = [self._tu('History'), self._tu('Science'), self._tu('Literature')]
        self._assign()
        self.assertNotIn(None, self._packets_of(loose))
        self.client.post('/undo_packet_grid_change/', {'qset_id': self.qset.id})
        self.assertEqual(self._packets_of(loose), [None, None, None])

    def test_the_other_button_places_everything_whatever_the_rules(self):
        for cat in ('History', 'Science', 'Literature'):
            self._quota(cat, 1, 1)
        loose = [self._tu('History') for _ in range(8)]
        self.assertIn('6 left unpacketized', self._assign()['message'])
        body = self._assign(mode='any')
        self.assertTrue(body['success'])
        self.assertNotIn(None, self._packets_of(loose))
        self.assertEqual(self.qset.packet_set.count(), 3)    # overflow opened a packet

    # --- Randomizing the order within a packet -----------------------------

    CATS = ('History', 'Science', 'Literature')

    def _full_packet(self):
        """Packet 01 with 12 tossups and 12 bonuses, four of each category,
        written a category at a time; plus a tiebreaker tossup at 13."""
        self.qset.tossups_per_packet = self.qset.bonuses_per_packet = 12
        self.qset.save()
        n = 0
        for cat in self.CATS:
            for _ in range(4):
                n += 1
                self._tu(cat, self.p1, n)
                Bonus.objects.create(
                    author=self.owner, question_set=self.qset, leadin='l',
                    part1_text='p', part1_answer='_a_', part2_text='p', part2_answer='_a_',
                    part3_text='p', part3_answer='_a_', category=self.e[cat],
                    packet=self.p1, question_number=n,
                    created_date=datetime.now(), last_changed_date=datetime.now())
        return self._tu('History', self.p1, 13)

    def _row(self, model):
        return {q.question_number: q.category.category
                for q in model.objects.filter(packet=self.p1).select_related('category')}

    def test_randomizing_spreads_categories_and_keeps_bonuses_off_their_tossup(self):
        from qems2.qsub.packetizer import shuffle_packet
        tiebreaker = self._full_packet()
        before = set(Tossup.objects.filter(packet=self.p1).values_list('id', flat=True))
        orders, clashes = set(), 0
        for seed in range(12):
            shuffle_packet(self.p1, 12, 12, seed=seed)
            tossups, bonuses = self._row(Tossup), self._row(Bonus)
            self.assertEqual(sorted(tossups), list(range(1, 14)))
            self.assertEqual(sorted(bonuses), list(range(1, 13)))
            for row in (tossups, bonuses):
                regular = [row[n] for n in range(1, 13)]
                for cat in self.CATS:      # two in each half, one in each quarter
                    self.assertEqual(regular[:6].count(cat), 2, regular)
                    self.assertEqual(regular[:3].count(cat), 1, regular)
            regular = [tossups[n] for n in range(1, 13)]
            self.assertFalse(any(a == b for a, b in zip(regular, regular[1:])), regular)
            clashes += sum(1 for n in range(1, 13) if tossups[n] == bonuses[n])
            orders.add(tuple(tossups[n] for n in range(1, 13)))
        self.assertGreater(len(orders), 6)           # it does shuffle
        self.assertEqual(clashes, 0)                 # no bonus on its tossup's category
        self.assertEqual(set(Tossup.objects.filter(packet=self.p1).values_list('id', flat=True)), before)
        tiebreaker.refresh_from_db()
        self.assertEqual(tiebreaker.question_number, 13)

    def test_randomizing_leaves_empty_slots_empty_and_other_packets_alone(self):
        from qems2.qsub.packetizer import shuffle_packet
        for n, cat in ((1, 'History'), (2, 'Science'), (5, 'Literature')):
            self._tu(cat, self.p1, n)
        elsewhere = self._tu('History', self.p2, 2)
        for seed in range(5):
            shuffle_packet(self.p1, 20, 20, seed=seed)
            self.assertEqual(sorted(self._row(Tossup)), [1, 2, 5])
        elsewhere.refresh_from_db()
        self.assertEqual((elsewhere.packet_id, elsewhere.question_number), (self.p2.id, 2))

    def test_the_grid_randomizes_a_packet_and_one_undo_restores_it(self):
        self._full_packet()
        order = lambda: list(Tossup.objects.filter(packet=self.p1).order_by('question_number')
                             .values_list('id', flat=True))
        before = order()
        body = json.loads(self.client.post('/randomize_packet/', {'packet_id': self.p1.id}).content)
        self.assertTrue(body['success'])
        self.assertNotEqual(order(), before)
        self.client.post('/undo_packet_grid_change/', {'qset_id': self.qset.id})
        self.assertEqual(order(), before)
        html = self.client.get('/packet_grid/{0}/'.format(self.qset.id)).content.decode('utf-8')
        self.assertIn('randomize-packet-btn', html)

    def test_only_editors_can_randomize_a_packet(self):
        self._full_packet()
        User.objects.create_user('awr_writer', password='pw', email='awrw@t.com')
        self.client.logout()
        self.client.login(username='awr_writer', password='pw')
        body = json.loads(self.client.post('/randomize_packet/', {'packet_id': self.p1.id}).content)
        self.assertFalse(body['success'])
        self.assertEqual(self._row(Tossup)[1], 'History')
        self.assertEqual(self._row(Tossup)[12], 'Literature')

    def test_the_grid_has_both_buttons(self):
        html = self.client.get('/packet_grid/{0}/'.format(self.qset.id)).content.decode('utf-8')
        self.assertIn('id="assign-unpacketized-btn"', html)
        self.assertIn('id="assign-unpacketized-any-btn"', html)
        self.assertIn('data-mode="any"', html)


class GridByCategoryTests(TestCase):
    """The packet grid's other layout: a block of rows per top-level category,
    each packet's questions listed down it in sub-category order."""

    def setUp(self):
        self.ou = User.objects.create_user('gbc_owner', password='pw', email='gbc@t.com')
        self.owner = Writer.objects.get(user=self.ou)
        self.dist = Distribution.objects.create(name='By Category Dist')
        self.e = {key: DistributionEntry.objects.create(distribution=self.dist, category=key[0], subcategory=key[1])
                  for key in (('Literature', 'American'), ('Literature', 'British'), ('History', ''))}
        self.qset = QuestionSet.objects.create(
            name='By Category Set', date=timezone.now(), host='h', address='', owner=self.owner,
            num_packets=2, distribution=self.dist, tossups_per_packet=3, bonuses_per_packet=3)
        self.owner.question_set_editor.add(self.qset)
        self.p1 = Packet.objects.create(question_set=self.qset, packet_name='Packet 01', created_by=self.owner)
        self.p2 = Packet.objects.create(question_set=self.qset, packet_name='Packet 02', created_by=self.owner)
        self.client.login(username='gbc_owner', password='pw')
        # Packet 01 reads British, American, History; Packet 02 History, American.
        self.british = self._tu(('Literature', 'British'), self.p1, 1)
        self.american1 = self._tu(('Literature', 'American'), self.p1, 2)
        self.history1 = self._tu(('History', ''), self.p1, 3)
        self.history2 = self._tu(('History', ''), self.p2, 1)
        self.american2 = self._tu(('Literature', 'American'), self.p2, 2)

    def _tu(self, key, packet=None, number=None):
        return Tossup.objects.create(
            author=self.owner, question_set=self.qset, tossup_text='t', tossup_answer='_a_',
            category=self.e[key] if key else None, packet=packet, question_number=number,
            created_date=datetime.now(), last_changed_date=datetime.now())

    def _rows(self):
        resp = self.client.get('/packet_grid/{0}/?view=category'.format(self.qset.id))
        self.assertTrue(resp.context['by_category'])
        return resp, [(row['label'], row['first'],
                       [(c.get('id'), c.get('num')) for c in row['cells']])
                      for row in resp.context['tossup_rows']]

    def test_rows_are_categories_and_subcategories_line_up_across_packets(self):
        resp, rows = self._rows()
        self.assertEqual(rows, [
            ('History', True, [(self.history1.id, 3), (self.history2.id, 1)]),
            ('Literature', True, [(self.american1.id, 2), (self.american2.id, 2)]),
            # Packet 02 has no second Literature: an empty cell, carrying the
            # packet's first free number for whatever is placed there.
            ('Literature', False, [(self.british.id, 1), (None, 3)]),
        ])
        html = resp.content.decode('utf-8')
        self.assertIn('data-top="Literature"', html)
        self.assertIn('id="grid-view-category" class="grid-view is-active"', html)
        self.assertIn('#2</span>', html)

    def test_tiebreakers_and_uncategorized_questions_are_shown(self):
        tiebreaker = self._tu(('History', ''), self.p2, 4)
        loose_cat = self._tu(None, self.p2, 3)
        resp, rows = self._rows()
        self.assertEqual(rows[0], ('History', True, [(self.history1.id, 3), (self.history2.id, 1)]))
        self.assertEqual(rows[1], ('History', False, [(None, 4), (tiebreaker.id, 4)]))
        self.assertEqual(rows[-1], ('No category', True, [(None, 4), (loose_cat.id, 3)]))
        cells = {c.get('id'): c for row in resp.context['tossup_rows'] for c in row['cells']}
        self.assertTrue(cells[tiebreaker.id]['tb'])
        self.assertFalse(cells[self.history2.id]['tb'])

    def test_the_numbered_grid_is_unchanged(self):
        resp = self.client.get('/packet_grid/{0}/'.format(self.qset.id))
        self.assertFalse(resp.context['by_category'])
        self.assertEqual([row['num'] for row in resp.context['tossup_rows']], [1, 2, 3, 4])
        html = resp.content.decode('utf-8')
        self.assertIn('id="grid-view-number" class="grid-view is-active"', html)
        self.assertNotIn('data-top=', html)

    def test_swapping_between_packets_from_a_cells_number(self):
        # What the page sends when Packet 01's British is dropped on Packet
        # 02's American: the two trade packets and numbers.
        body = json.loads(self.client.post('/move_packet_question/', {
            'question_type': 'tossup', 'question_id': self.british.id,
            'target_packet_id': self.p2.id, 'target_number': 2}).content)
        self.assertTrue(body['success'])
        _, rows = self._rows()
        # Packet 01 now holds both American tossups, in number order.
        self.assertEqual(rows[1], ('Literature', True, [(self.american2.id, 1), (self.british.id, 2)]))
        self.assertEqual(rows[2], ('Literature', False, [(self.american1.id, 2), (None, 3)]))

    def test_an_empty_cell_offers_that_categorys_unpacketized_questions(self):
        lit = self._tu(('Literature', 'British'))
        self._tu(('History', ''))
        nothing = self._tu(None)
        ids = lambda **extra: [c['id'] for c in json.loads(self.client.get('/swap_candidates/', dict(
            {'question_type': 'tossup', 'qset_id': self.qset.id}, **extra)).content)['candidates']]
        self.assertEqual(ids(top='Literature'), [lit.id])
        self.assertEqual(ids(top=''), [nothing.id])
        self.assertEqual(len(ids()), 3)

    def test_a_reader_sees_the_layout_without_the_controls(self):
        ru = User.objects.create_user('gbc_writer', password='pw', email='gbcw@t.com')
        self.qset.writer.add(Writer.objects.get(user=ru))
        self.client.logout()
        self.client.login(username='gbc_writer', password='pw')
        html = self.client.get('/packet_grid/{0}/?view=category'.format(self.qset.id)).content.decode('utf-8')
        tables = ''.join(chunk.split('</table>')[0] for chunk in html.split('<table class="packet-grid"')[1:])
        self.assertIn('data-top="Literature"', tables)
        self.assertNotIn('swap-btn', tables)
        self.assertNotIn('grid-fill', tables)

    def test_the_extras_packet_is_left_out_of_this_layout(self):
        extras = Packet.objects.create(question_set=self.qset, packet_name='Extras', created_by=self.owner)
        for n in range(1, 6):
            self._tu(('History', ''), extras, n)
        resp, rows = self._rows()
        self.assertEqual([p.packet_name for p in resp.context['packets']], ['Packet 01', 'Packet 02'])
        self.assertEqual([r for r in rows if r[0] == 'History'],
                         [('History', True, [(self.history1.id, 3), (self.history2.id, 1)])])
        self.assertNotIn('reorder-packets-btn"', resp.content.decode('utf-8').split('<script>')[0])
        # The numbered grid still has it.
        numbered = self.client.get('/packet_grid/{0}/'.format(self.qset.id))
        self.assertIn('Extras', [p.packet_name for p in numbered.context['packets']])
