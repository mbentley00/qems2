"""Exporting one packet from its own page, in each format."""
import io
import json
import zipfile

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from docx import Document
from pypdf import PdfReader

from qems2.qsub.models import (Bonus, Distribution, DistributionEntry, Packet, QuestionSet,
                               QuestionType, Tossup, Writer)
from qems2.qsub.utils import ACF_STYLE_BONUS, ACF_STYLE_TOSSUP


class PacketExportTests(TestCase):

    def setUp(self):
        tu_type, _ = QuestionType.objects.get_or_create(question_type=ACF_STYLE_TOSSUP)
        bn_type, _ = QuestionType.objects.get_or_create(question_type=ACF_STYLE_BONUS)
        self.owner = Writer.objects.get(user=User.objects.create_user('pe_owner', 'pe@t.com', 'pw'))
        self.writer = Writer.objects.get(user=User.objects.create_user('pe_writer', 'pw@t.com', 'pw'))
        dist = Distribution.objects.create(name='Pe dist')
        cat = DistributionEntry.objects.create(distribution=dist, category='Art', subcategory='',
                                               min_tossups=1, min_bonuses=1)
        self.qset = QuestionSet.objects.create(name='Pe Set', date=timezone.now(), host='h', address='',
                                               owner=self.owner, num_packets=2, distribution=dist,
                                               packet_credits='Every packet', first_packet_credits='First only')
        self.qset.editor.add(self.owner)
        self.qset.writer.add(self.writer)
        now = timezone.now()
        self.packets = []
        # The third holds questions in no packet.
        for name in ('Packet 1', 'Packet 2', None):
            packet = name and Packet.objects.create(packet_name=name, question_set=self.qset,
                                                    created_by=self.owner, header_note='Note for ' + name)
            word = (name or 'Loose').replace(' ', '')
            for n in (1, 2):
                Tossup.objects.create(
                    author=self.owner, question_set=self.qset, question_type=tu_type, category=cat, packet=packet,
                    question_number=n, tossup_text='{0}tossup{1} "quoted" clue.'.format(word, n),
                    tossup_answer='_answer_', created_date=now, last_changed_date=now)
                Bonus.objects.create(
                    author=self.owner, question_set=self.qset, question_type=bn_type, category=cat, packet=packet,
                    question_number=n, leadin='{0}bonus{1}.'.format(word, n), part1_text='P1', part1_answer='_a_',
                    part2_text='P2', part2_answer='_b_', part3_text='P3', part3_answer='_c_',
                    created_date=now, last_changed_date=now)
            self.packets.append(packet)
        self.client.login(username='pe_owner', password='pw')

    def get(self, fmt, packet=None, query=''):
        return self.client.get('/export_packet/{0}/{1}/{2}'.format((packet or self.packets[1]).id, fmt, query))

    def text(self, fmt, **kw):
        resp = self.get(fmt, **kw)
        if fmt == 'docx':
            return '\n'.join(p.text for p in Document(io.BytesIO(resp.content)).paragraphs)
        if fmt == 'pdf':
            return '\n'.join(p.extract_text() for p in PdfReader(io.BytesIO(resp.content)).pages)
        return resp.content.decode()

    def test_each_format_is_one_file_of_that_packet(self):
        for fmt, name in (('docx', 'Pe Set - Packet 2.docx'), ('pdf', 'Pe Set - Packet 2.pdf'),
                          ('yapp-json', 'Pe Set - Packet 2 - YAPP.json'),
                          ('yapp2-json', 'Pe Set - Packet 2 - YAPP2.json')):
            self.assertIn('filename="{0}"'.format(name), self.get(fmt)['Content-Disposition'])
            text = self.text(fmt)
            for want in ('Packet2tossup1', 'Packet2tossup2', 'Packet2bonus1', 'Packet2bonus2'):
                self.assertIn(want, text, fmt)
            for other in ('Packet1tossup', 'Loosetossup', 'Loosebonus'):
                self.assertNotIn(other, text, fmt)

    def test_yapp_matches_the_sets_export(self):
        for fmt in ('yapp-json', 'yapp2-json'):
            whole = self.client.get('/export_question_set/{0}/{1}/'.format(self.qset.id, fmt))
            inside = zipfile.ZipFile(io.BytesIO(whole.content)).read('Packet 2.json')
            self.assertEqual(json.loads(self.get(fmt).content), json.loads(inside))

    def test_yapp_says_which_question_each_is(self):
        for fmt in ('yapp-json', 'yapp2-json'):
            data = json.loads(self.get(fmt).content)
            self.assertEqual([t['qemsId'] for t in data['tossups']],
                             list(Tossup.objects.filter(packet=self.packets[1]).order_by('question_number')
                                  .values_list('id', flat=True)))
            self.assertTrue(all(b['qemsId'] for b in data['bonuses']))

    def test_credits_and_the_packets_own_note(self):
        for fmt in ('docx', 'pdf'):
            first, second = self.text(fmt, packet=self.packets[0]), self.text(fmt)
            self.assertIn('First only', first)
            self.assertIn('Every packet', second)
            self.assertNotIn('First only', second)
            self.assertIn('Note for Packet 2', second)

    def test_interlaced(self):
        for fmt in ('docx', 'pdf'):
            text = self.text(fmt, query='?interlace=1')
            self.assertLess(text.index('Packet2bonus1'), text.index('Packet2tossup2'), fmt)
            text = self.text(fmt)
            self.assertLess(text.index('Packet2tossup2'), text.index('Packet2bonus1'), fmt)

    def test_an_empty_packet_exports(self):
        empty = Packet.objects.create(packet_name='Empty', question_set=self.qset, created_by=self.owner)
        for fmt in ('docx', 'pdf', 'yapp-json', 'yapp2-json'):
            self.assertEqual(self.get(fmt, packet=empty).status_code, 200)

    def test_the_links_are_for_owners_and_editors(self):
        link = '/export_packet/{0}/pdf/'.format(self.packets[1].id)
        pages = ('/edit_packet/{0}/', '/view_packet/{0}/')
        for page in pages:
            self.assertContains(self.client.get(page.format(self.packets[1].id)), link)
        self.assertContains(self.client.get(pages[1].format(self.packets[1].id) + '?order=interleaved'),
                            link + '?interlace=1')
        self.client.login(username='pe_writer', password='pw')
        for page in pages:
            self.assertNotContains(self.client.get(page.format(self.packets[1].id)), link)
        self.assertContains(self.get('pdf'), 'Only an owner or editor can export a packet.')


class DocViewCopyAndResolvedTests(PacketExportTests):

    def test_the_copy_holds_the_packet_in_reading_order(self):
        page = self.client.get('/view_packet/{0}/'.format(self.packets[1].id)).content.decode()
        source = page[page.index('id="packet-copy-source"'):]
        self.assertIn('Pe Set Packet 2', source)
        self.assertLess(source.index('Packet2tossup2'), source.index('Packet2bonus1'))
        self.assertNotIn('Packet1tossup', source)
        page = self.client.get('/view_packet/{0}/?order=interleaved'.format(self.packets[1].id)).content.decode()
        source = page[page.index('id="packet-copy-source"'):]
        self.assertLess(source.index('Packet2bonus1'), source.index('Packet2tossup2'))

    def test_resolved_comments_get_a_show_link(self):
        from django.contrib.contenttypes.models import ContentType
        from django.contrib.sites.models import Site
        from django_comments.models import Comment
        from qems2.qsub.models import CommentResolution
        tossup = Tossup.objects.filter(packet=self.packets[1]).first()
        for text, resolved in (('Still open', False), ('Dealt with', True), ('Also dealt with', True)):
            c = Comment.objects.create(content_type=ContentType.objects.get_for_model(Tossup),
                                       object_pk=str(tossup.id), site=Site.objects.get_current(),
                                       user=self.owner.user, comment=text, submit_date=timezone.now())
            if resolved:
                CommentResolution.objects.create(comment=c, resolved=True)
        page = self.client.get('/edit_tossup/{0}/'.format(tossup.id)).content.decode()
        self.assertIn('<span class="rt-show">Show 2 resolved</span>', page)
