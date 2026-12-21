"""Delete seven spam accounts found on Dec 21 2026: advert or gibberish names,
throwaway addresses, nothing ever done after signing up. Each goes only if it
still has nothing to its name -- no set, question, comment or role -- so a
username reused by a real person later is never touched."""

from django.db import migrations

SPAM = ['aster23as', 'ast2345678s', 'ast2345679s', 'tmtqklqyqf', 'wyuxoskdis',
        'vqrlsxuxwi', 'rwgqsmespf']


def delete_spam(apps, schema_editor):
    User = apps.get_model('auth', 'User')
    Writer = apps.get_model('qsub', 'Writer')
    Tossup = apps.get_model('qsub', 'Tossup')
    Bonus = apps.get_model('qsub', 'Bonus')
    QuestionSet = apps.get_model('qsub', 'QuestionSet')
    Comment = apps.get_model('django_comments', 'Comment')
    gone = []
    for user in User.objects.filter(username__in=SPAM, is_staff=False, is_superuser=False):
        writer = Writer.objects.filter(user=user).first()
        if writer is not None and (
                Tossup.objects.filter(author=writer).exists() or Bonus.objects.filter(author=writer).exists()
                or QuestionSet.objects.filter(owner=writer).exists()
                or writer.question_set_writer.exists() or writer.question_set_editor.exists()
                or writer.question_set_proofreader.exists()):
            continue
        if Comment.objects.filter(user=user).exists():
            continue
        gone.append(user.username)
        user.delete()
    print('  deleted spam accounts: {0}'.format(', '.join(gone) or 'none'))


class Migration(migrations.Migration):

    dependencies = [
        ('qsub', '0095_writer_email_unconfirmed'),
        ('django_comments', '__latest__'),
    ]

    operations = [migrations.RunPython(delete_spam, migrations.RunPython.noop)]
