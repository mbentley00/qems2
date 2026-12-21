"""Sign-up rules on top of allauth's: a new account has to click a link sent to
its address before it can sign in. Accounts that existed before the rule, and
those made by an import or by an administrator, are never asked -- only a
Writer flagged `email_unconfirmed`, which signing up sets."""

from urllib.parse import urlencode

from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.models import EmailAddress
from allauth.account.signals import email_confirmed, password_reset
from allauth.account.stages import EmailVerificationStage
from allauth.account.utils import get_next_redirect_url
from django.dispatch import receiver

from qems2.qsub.models import Writer


def _confirmed(user):
    Writer.objects.filter(user=user, email_unconfirmed=True).update(email_unconfirmed=False)


class NewAccountEmailStage(EmailVerificationStage):

    def handle(self):
        user = self.login.user
        # No user: allauth is pretending, so as not to give away that the
        # address already has an account.
        if user is not None:
            if not Writer.objects.filter(user=user, email_unconfirmed=True).exists():
                return None, True
            if EmailAddress.objects.filter(user=user, verified=True).exists():
                _confirmed(user)
                return None, True
        return super().handle()


class AccountAdapter(DefaultAccountAdapter):

    def get_login_stages(self):
        ours = '{0}.{1}'.format(__name__, NewAccountEmailStage.__name__)
        return [ours if s == 'allauth.account.stages.EmailVerificationStage' else s
                for s in super().get_login_stages()]

    def get_email_confirmation_url(self, request, emailconfirmation):
        """Carries where the person was headed (a set's join link, say), which
        would otherwise be lost between signing up and opening the email."""
        url = super().get_email_confirmation_url(request, emailconfirmation)
        onward = get_next_redirect_url(request) if request is not None else None
        return '{0}?{1}'.format(url, urlencode({'next': onward})) if onward else url


@receiver(email_confirmed)
def _on_email_confirmed(sender, request, email_address, **kwargs):
    _confirmed(email_address.user)


@receiver(password_reset)
def _on_password_reset(sender, request, user, **kwargs):
    # The reset link went to the account's address, which proves the same thing.
    _confirmed(user)
