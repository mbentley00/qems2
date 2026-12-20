"""Unused categories on a set's Distribution page, the old distributions
list leaving out sets' own copies, and add_tossups needing a login."""
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from qems2.qsub import distribution_lines as dl
from qems2.qsub.models import (Bonus, CategoryTag, Distribution, DistributionEntry, QuestionSet,
                               QuestionType, Tossup, Writer)
from qems2.qsub.utils import ACF_STYLE_BONUS, ACF_STYLE_TOSSUP, VHSL_BONUS


class UnusedCategoryTests(TestCase):

    def setUp(self):
        for name in (ACF_STYLE_TOSSUP, ACF_STYLE_BONUS, VHSL_BONUS):
            QuestionType.objects.get_or_create(question_type=name)
        self.user = User.objects.create_user('cleanup_owner', 'c@t.com', 'pw')
        self.writer = Writer.objects.get(user=self.user)
        self.dist = Distribution.objects.create(name='Cleanup dist', created_by=self.writer)
        for cat, sub in (('Geography', ''), ('Geography and Current Events', ''),
                         ('Geography/Current Events', ''), ('Science', 'Biology'),
                         ('Literature', ''), ('Fine Arts', 'Opera')):
            DistributionEntry.objects.create(distribution=self.dist, category=cat, subcategory=sub,
                                             min_tossups=0, min_bonuses=0)
        self.qset = self.make_set('Cleanup Set')
        self.biology = self.entry('Science')
        Tossup.objects.create(question_set=self.qset, author=self.writer, category=self.biology,
                              tossup_text='A clue.', tossup_answer='_It_',
                              created_date=timezone.now(), last_changed_date=timezone.now())
        CategoryTag.objects.create(question_set=self.qset, category_path='Literature', name='Poetry')
        dl.switch_set(self.qset, [{'name': 'Geography', 'categories': ['Geography'],
                                   'tu': Decimal(1), 'bs': Decimal(1)}])
        self.qset.refresh_from_db()
        self.client.login(username='cleanup_owner', password='pw')

    def make_set(self, name, dist=None):
        qset = QuestionSet.objects.create(name=name, date=timezone.now(), host='h', address='',
                                          owner=self.writer, num_packets=2,
                                          distribution=dist or self.dist)
        qset.editor.add(self.writer)
        return qset

    def entry(self, category, qset=None):
        return DistributionEntry.objects.get(distribution=(qset or self.qset).distribution,
                                             category=category)

    def unused(self):
        return [dl.entry_path(e) for e in dl.unused_categories(self.qset)]

    def test_only_empty_categories_no_line_asks_for(self):
        # Geography has a line; Science holds a question; Literature has a tag.
        self.assertEqual(self.unused(), ['Fine Arts - Opera', 'Geography and Current Events',
                                         'Geography/Current Events'])

    def test_the_page_lists_them_and_deletes_the_ticked_ones(self):
        page = self.client.get('/set_distribution/{0}/'.format(self.qset.id)).content.decode()
        self.assertIn('Unused categories', page)
        self.assertNotIn('Unbudgeted: Geography/Current Events', page)
        ids = [self.entry('Geography and Current Events').id, self.entry('Geography/Current Events').id,
               self.biology.id]
        resp = self.client.post('/set_distribution/{0}/unused/'.format(self.qset.id), {'entry': ids})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.unused(), ['Fine Arts - Opera'])
        # A category in use is never deleted, whatever is posted.
        self.assertTrue(DistributionEntry.objects.filter(id=self.biology.id).exists())
        self.assertEqual(Tossup.objects.filter(category=self.biology).count(), 1)

    def test_a_writer_cannot_delete(self):
        other = User.objects.create_user('cleanup_writer', 'w@t.com', 'pw')
        self.qset.writer.add(Writer.objects.get(user=other))
        self.client.login(username='cleanup_writer', password='pw')
        gce = self.entry('Geography and Current Events')
        page = self.client.get('/set_distribution/{0}/'.format(self.qset.id)).content.decode()
        self.assertNotIn('Unused categories', page)
        self.client.post('/set_distribution/{0}/unused/'.format(self.qset.id), {'entry': [gce.id]})
        self.assertTrue(DistributionEntry.objects.filter(id=gce.id).exists())

    def test_a_shared_distribution_keeps_its_categories(self):
        shared = Distribution.objects.create(name='Shared', created_by=self.writer)
        DistributionEntry.objects.create(distribution=shared, category='Trash', subcategory='',
                                         min_tossups=0, min_bonuses=0)
        DistributionEntry.objects.create(distribution=shared, category='History', subcategory='',
                                         min_tossups=0, min_bonuses=0)
        first, second = self.make_set('First', shared), self.make_set('Second', shared)
        first.per_packet_distribution = True
        first.save(update_fields=['per_packet_distribution'])
        trash = DistributionEntry.objects.get(distribution=shared, category='Trash')
        self.assertEqual(dl.delete_unused(first, {trash.id}), 1)
        first.refresh_from_db()
        self.assertNotEqual(first.distribution_id, shared.id)
        self.assertFalse(first.distribution.distributionentry_set.filter(category='Trash').exists())
        self.assertTrue(shared.distributionentry_set.filter(category='Trash').exists())
        self.assertEqual(second.distribution_id, shared.id)

    def test_old_distributions_leave_out_sets_own_copies(self):
        legacy = Distribution.objects.create(name='Legacy template', created_by=self.writer)
        self.make_set('Old-style set', legacy)
        page = self.client.get('/distributions/').content.decode()
        self.assertIn('Legacy template', page)
        self.assertNotIn('Cleanup dist', page)

    def test_add_tossups_asks_a_visitor_to_log_in(self):
        self.client.logout()
        resp = self.client.get('/add_tossups/{0}/'.format(self.qset.id))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('login', resp['Location'])
