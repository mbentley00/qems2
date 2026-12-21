"""Signing up: names without links, the bot traps, and confirming an address
before the first sign-in."""
import re
import time
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail, signing
from django.core.cache import cache
from django.test import TestCase

from qems2.qsub.forms import RegistrationFormWithName, validate_person_name
from qems2.qsub.models import Writer
from qems2.qsub.views import pickable_writers


class SignupTests(TestCase):

    def setUp(self):
        cache.clear()           # allauth's rate limits

    def sign_up(self, waited=60, **over):
        data = {'email': 'new@example.com', 'username': 'newperson', 'first_name': 'Ana',
                'last_name': "St. John-O'Neil", 'password1': 'long-Enough-9', 'password2': 'long-Enough-9',
                'homepage': '', 'opened': signing.dumps(time.time() - waited, salt='signup')}
        data.update(over)
        return self.client.post('/accounts/signup/', data)

    def made(self):
        return User.objects.filter(username='newperson').exists()

    def signed_in(self):
        return '_auth_user_id' in self.client.session

    def sign_in(self, login='newperson'):
        return self.client.post('/accounts/login/', {'login': login, 'password': 'long-Enough-9'})

    def link(self):
        return re.search(r'https?://[^/]+(/accounts/confirm-email/\S+)', mail.outbox[-1].body).group(1)

    def test_the_page_has_the_traps_and_no_label_for_them(self):
        page = self.client.get('/accounts/signup/').content.decode()
        self.assertRegex(page, r'<div class="auth-trap" aria-hidden="true"><input type="text" name="homepage"')
        self.assertRegex(page, r'<input type="hidden" name="opened" value="[^"]+"')

    def test_a_new_account_confirms_its_address_first(self):
        resp = self.sign_up()
        self.assertRedirects(resp, '/accounts/confirm-email/')
        self.assertTrue(self.made())
        self.assertFalse(self.signed_in())
        writer = Writer.objects.get(user__username='newperson')
        self.assertTrue(writer.email_unconfirmed)
        self.assertNotIn(writer, pickable_writers())
        self.assertEqual(mail.outbox[0].to, ['new@example.com'])
        for typed in ('newperson', 'Ana', 'John'):
            self.assertNotIn(typed, mail.outbox[0].body + mail.outbox[0].subject)
        self.sign_in()
        self.assertFalse(self.signed_in())

        link = self.link()
        self.assertContains(self.client.get(link), 'Confirm')
        self.assertTrue(Writer.objects.get(id=writer.id).email_unconfirmed)
        self.assertRedirects(self.client.post(link), '/accounts/login/')
        self.assertIn(Writer.objects.get(id=writer.id), pickable_writers())
        self.sign_in('new@example.com')
        self.assertTrue(self.signed_in())

    def test_the_link_remembers_where_they_were_going(self):
        self.sign_up(next='/join/abc/')
        self.assertIn('?next=%2Fjoin%2Fabc%2F', self.link())
        page = self.client.get(self.link()).content.decode()
        self.assertInHTML('<input type="hidden" name="next" value="/join/abc/">', page)
        resp = self.client.post(self.link(), {'next': '/join/abc/'})
        self.assertEqual(resp['Location'], '/join/abc/')

    def test_a_bad_link(self):
        self.assertContains(self.client.get('/accounts/confirm-email/nonsense/'), 'This link has expired')

    def test_an_existing_account_is_never_asked(self):
        User.objects.create_user('oldhand', 'old@example.com', 'long-Enough-9')
        for login in ('oldhand', 'old@example.com'):
            self.client.logout()
            self.sign_in(login)
            self.assertTrue(self.signed_in(), login)
        self.assertEqual(mail.outbox, [])

    def test_resetting_the_password_confirms_it_too(self):
        self.sign_up()
        self.client.post('/accounts/password/reset/', {'email': 'new@example.com'})
        link = re.search(r'https?://[^/]+(/accounts/password/reset/key/\S+)', mail.outbox[-1].body).group(1)
        form = self.client.get(link)['Location']
        self.client.post(form, {'password1': 'other-Enough-9', 'password2': 'other-Enough-9'})
        self.client.post('/accounts/login/', {'login': 'newperson', 'password': 'other-Enough-9'})
        self.assertTrue(self.signed_in())

    def test_names_with_links_or_emoji_are_refused(self):
        for name in ('Win at https://bit.ly/4zcT4El', 'www.example.xyz', 'bit.ly/abc', 'casino.com',
                     'a@b.co', '\N{FIRE} Go', 'x' * 51):
            self.assertEqual(self.sign_up(first_name=name).status_code, 200, name)
            self.assertFalse(self.made(), name)

    def test_real_names_are_allowed(self):
        for name in ('J.R.', 'St.John', 'Emma :3', 'Nguyễn', '王小明', "O'Neil-Smith Jr.", 'Test 3'):
            validate_person_name(name)

    def test_a_filled_trap_makes_no_account(self):
        self.assertRedirects(self.sign_up(homepage='http://x.com'), '/accounts/confirm-email/')
        self.assertFalse(self.made())
        self.assertEqual(mail.outbox, [])

    def test_too_quick_or_unsigned_is_refused(self):
        for over in ({}, {'opened': ''}, {'opened': '123'}):
            with mock.patch.object(RegistrationFormWithName, 'MIN_SECONDS', 600):
                self.assertContains(self.sign_up(**over), 'too quick')
            self.assertFalse(self.made())

    def test_the_spam_cleanup_spares_anyone_who_did_anything(self):
        import importlib
        from django.apps import apps
        from qems2.qsub.models import QuestionSet, Distribution
        from django.utils import timezone
        cleanup = importlib.import_module('qems2.qsub.migrations.0096_delete_spam_accounts')
        User.objects.create_user('aster23as', 'salavat@ya.ru', 'pw')
        busy = User.objects.create_user('tmtqklqyqf', 'x@x.info', 'pw')
        QuestionSet.objects.create(name='Real', date=timezone.now(), host='h', address='',
                                   owner=busy.writer, num_packets=1,
                                   distribution=Distribution.objects.create(name='d'))
        User.objects.create_user('homani1545@divahd.com', 'homani1545@divahd.com', 'pw')
        cleanup.delete_spam(apps, None)
        self.assertEqual(set(User.objects.values_list('username', flat=True)),
                         {'tmtqklqyqf', 'homani1545@divahd.com'})

    def test_the_profile_page_refuses_a_link_too(self):
        user = User.objects.create_user('oldhand', 'old@example.com', 'pw', first_name='Old')
        self.client.force_login(user)
        self.client.post('/profile/', {'first_name': 'www.spam.xyz', 'last_name': 'H', 'email': 'old@example.com'})
        user.refresh_from_db()
        self.assertEqual(user.first_name, 'Old')
