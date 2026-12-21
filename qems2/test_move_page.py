"""The page after a move says which question moved."""
from datetime import datetime

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from qems2.qsub.models import (Bonus, Distribution, DistributionEntry, QuestionSet, QuestionType,
                               SetWideDistributionEntry, Tossup, Writer)
from qems2.qsub.utils import ACF_STYLE_BONUS, ACF_STYLE_TOSSUP


class MoveSuccessNamesTheQuestionTests(TestCase):

    def setUp(self):
        tu_type, _ = QuestionType.objects.get_or_create(question_type=ACF_STYLE_TOSSUP)
        bn_type, _ = QuestionType.objects.get_or_create(question_type=ACF_STYLE_BONUS)
        user = User.objects.create_user('mvs_owner', password='pw', email='mvs@t.com')
        self.owner = Writer.objects.get(user=user)
        dist = Distribution.objects.create(name='Mvs dist')
        self.bare = DistributionEntry.objects.create(distribution=dist, category='Film and TV',
                                                     subcategory='', min_tossups=1, min_bonuses=1)
        sets = []
        for name in ('Mvs Source', 'Mvs Destination'):
            qset = QuestionSet.objects.create(name=name, date=timezone.now(), host='h', address='',
                                              owner=self.owner, num_packets=1, distribution=dist)
            qset.editor.add(self.owner)
            sets.append(qset)
        self.src, self.dest = sets
        SetWideDistributionEntry.objects.create(question_set=self.dest, dist_entry=self.bare,
                                                num_tossups=1, num_bonuses=1)
        self.tu = Tossup.objects.create(
            author=self.owner, question_set=self.src, question_type=tu_type, category=self.bare,
            tossup_text='This director made a film about a shark.', tossup_answer='_Spielberg_',
            created_date=datetime.now(), last_changed_date=datetime.now())
        self.bn = Bonus.objects.create(
            author=self.owner, question_set=self.src, question_type=bn_type, category=self.bare,
            leadin='Name these sitcoms.', part1_text='P1', part1_answer='_Seinfeld_',
            part2_text='P2', part2_answer='_Frasier_', part3_text='P3', part3_answer='_Cheers_',
            created_date=datetime.now(), last_changed_date=datetime.now())
        self.client.login(username='mvs_owner', password='pw')

    def moved(self, kind, question):
        resp = self.client.post('/move_{0}/{1}/{2}/'.format(kind, self.src.id, question.id),
                                {'move_sets': self.dest.id, 'confirm': '1',
                                 'category': self.bare.id})
        self.assertTemplateUsed(resp, 'move_question_success.html')
        return resp.content.decode()

    def test_a_tossup_shows_its_text_and_answer(self):
        body = self.moved('tossup', self.tu)
        self.assertIn('made a film about a shark', body)
        self.assertIn('Spielberg', body)
        dd = body[body.index('<dt>Category</dt>'):].split('</dd>')[0]
        self.assertIn('Film and TV', dd)
        self.assertNotIn('Film and TV -', dd)

    def test_a_bonus_shows_its_leadin_and_answers(self):
        body = self.moved('bonus', self.bn)
        self.assertIn('Name these sitcoms', body)
        for answer in ('Seinfeld', 'Frasier', 'Cheers'):
            self.assertIn(answer, body)
