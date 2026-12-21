"""A link to something deleted is "not found", not a server error."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone

from qems2.qsub.models import Distribution, QuestionSet, Writer


class NotFoundTests(TestCase):

    def setUp(self):
        user = User.objects.create_user('nf_owner', 'nf@t.com', 'pw')
        self.qset = QuestionSet.objects.create(name='Nf', date=timezone.now(), host='h', address='',
                                               owner=Writer.objects.get(user=user), num_packets=1,
                                               distribution=Distribution.objects.create(name='Nf d'))
        self.qset.editor.add(Writer.objects.get(user=user))
        self.client.login(username='nf_owner', password='pw')

    def test_a_deleted_category_or_question_is_not_found(self):
        for url in ('/categories/{0}/999999/'.format(self.qset.id), '/edit_tossup/999999/',
                    '/edit_packet/999999/', '/view_packet/999999/'):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 404, url)
            self.assertContains(resp, 'Not found', status_code=404)

    def test_a_server_error_page_renders(self):
        from django.template.loader import render_to_string
        self.assertIn('Something went wrong', render_to_string('500.html'))
