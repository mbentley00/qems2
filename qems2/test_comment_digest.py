"""Long comments in the comment lists: a line per message, the rest folded."""
from django.test import SimpleTestCase

from qems2.qsub.templatetags.filters import comment_digest


class CommentDigestTests(SimpleTestCase):

    def test_a_short_comment_is_shown_whole(self):
        html = comment_digest('Ganon: probably needs to deal with an answer of just "babel"')
        self.assertIn('<span class="cd-who">Ganon:</span>', html)
        self.assertNotIn('<details', html)

    def test_a_thread_shows_three_lines_and_folds_the_rest(self):
        thread = '\n'.join('Person{0}: message {0}'.format(i) for i in range(10))
        html = comment_digest(thread)
        shown, folded = html.split('<details')
        self.assertIn('Person2:', shown)
        self.assertNotIn('Person3:', shown)
        self.assertIn('Show 7 more lines', folded)
        self.assertIn('Person9:', folded)

    def test_one_long_paragraph_is_cut_at_a_word(self):
        html = comment_digest('word ' * 200)
        shown, folded = html.split('<details')
        self.assertLess(len(shown), 500)
        self.assertIn('Show more', folded)

    def test_markup_and_names_are_escaped(self):
        html = comment_digest('<b>Eve</b>: <script>x</script>')
        self.assertNotIn('<script>', html)
        self.assertNotIn('<b>Eve', html)

    def test_a_colon_in_the_middle_is_not_a_speaker(self):
        html = comment_digest('Note that the answer should be: London, not Paris, as this is about a long thing')
        self.assertNotIn('cd-who', html)
