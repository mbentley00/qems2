"""The set's ready-made notes, offered by the editor's Note button."""
from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase

from qems2.qsub.forms import QuestionSetForm
from qems2.qsub.models import DEFAULT_NOTE_TEMPLATES, Distribution, QuestionSet


class NoteTemplateTests(TestCase):

    def setUp(self):
        self.owner = User.objects.create_user('notes_owner', password='x').writer
        self.dist = Distribution.objects.create(name='Notes dist')
        self.qset = QuestionSet.objects.create(
            name='Notes set', date=date(2026, 1, 1), owner=self.owner,
            num_packets=1, distribution=self.dist)

    def cleaned(self, instance=None, **data):
        form = QuestionSetForm(data=data, writer=self.owner, instance=instance)
        form.is_valid()
        return form.cleaned_data['note_templates']

    def test_a_set_starts_with_the_defaults(self):
        self.assertEqual(self.qset.note_template_list(), DEFAULT_NOTE_TEMPLATES.split('\n'))
        self.assertEqual(self.cleaned(name='New'), DEFAULT_NOTE_TEMPLATES)

    def test_saving_tidies_the_list(self):
        self.assertEqual(
            self.cleaned(self.qset, note_templates='\\NOne note.\\N\r\n\r\n  Two   notes. \r\nOne note.'),
            'One note.\nTwo notes.')

    def test_a_set_can_clear_its_notes(self):
        self.assertEqual(self.cleaned(self.qset, note_templates=''), '')

    def test_a_save_without_the_box_keeps_them(self):
        self.qset.note_templates = 'Ours.'
        self.assertEqual(self.cleaned(self.qset, name='x'), 'Ours.')

    def test_pages_carry_the_notes_escaped(self):
        self.qset.note_templates = 'Ours </script><b>.'
        self.qset.save()
        self.client.force_login(self.owner.user)
        page = self.client.get('/type_questions/%d/' % self.qset.id).content.decode()
        self.assertIn('id="qems-note-templates"', page)
        self.assertIn('["Ours ', page)
        self.assertNotIn('Ours </script>', page)
        settings_page = self.client.get('/edit_question_set/%d/' % self.qset.id).content.decode()
        self.assertIn('name="note_templates"', settings_page)
