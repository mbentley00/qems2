__author__ = 'jerry'

import re
import json
import string

from qems2.qsub.models import *
from qems2.qsub.utils import *
from qems2.qsub.model_utils import sanitize_html
from django.utils.html import escape


def escape_question_text(s):
    """Store parsed question text the way hand-written and YAPP-imported
    questions are stored: keep literal apostrophes, quotes and ampersands (the
    renderer treats the text as safe HTML) and escape only angle brackets so a
    stray ``<...>`` can't inject a tag. QEMS markup chars (``_ ~``) are left
    untouched. Using Django's escape() here instead would leave ``&#x27;`` and
    ``&quot;`` visible in the editor and exports."""
    return (s or '').replace('<', '&lt;').replace('>', '&gt;')

ansregex = r'(?i)a..?wers?:\s*'
bpart_regex = r'^\[\d+[emh]?\]'
vhsl_bpart_regex = r'^\[V\d+\]'
category_regex = r'\{(.+)}'
bonus_value_regex = r'\[|\]|\(|\)'
difficulty_regex = r'\[(\d+)([emh]?)\]'
# A shorthand for a whole bonus's part difficulties, written at the end of the
# last answer line: "(emh)" means part 1 easy, part 2 medium, part 3 hard. Two
# letters minimum so an ordinary parenthetical at the end of an answer (a note,
# a date) isn't mistaken for one.
bonus_difficulty_tag_regex = r'\(([emh]{2,3})\)\s*$'

def is_answer(line):

    return re.search(ansregex, line) is not None

def is_bpart(line):
    
    return re.search(bpart_regex, line) is not None
    
def is_vhsl_bpart(line):
    
    return re.search(vhsl_bpart_regex, line) is not None

def is_category(line):
    
    return re.search(category_regex, line) is not None

def get_category(line):
    
    if (is_category(line)):
        return re.search(category_regex, line).group(1)
    else:
        return ''

def remove_category(line):
    
    return re.sub(category_regex, '', line)
    
def remove_answer_label(line):
    
    return re.sub(ansregex, '', line)

def get_bonus_part_value(line):

    match = re.search(difficulty_regex, line)
    if match:
        return match.group(1)
    match = re.search(bpart_regex, line)
    return re.sub(bonus_value_regex, '', match.group(0))

def get_bonus_part_difficulty(line):

    match = re.search(difficulty_regex, line)
    if match:
        return match.group(2)
    return ''

def get_bonus_difficulty_tag(line):
    """The "(emh)" shorthand at the end of an answer line, as the string 'emh',
    or '' when there isn't one."""

    match = re.search(bonus_difficulty_tag_regex, line.rstrip())
    return match.group(1) if match else ''

def remove_bonus_difficulty_tag(line):

    return re.sub(bonus_difficulty_tag_regex, '', line.rstrip()).rstrip()

def outline(data):
    """What a block of typed lines contains, question by question.

    `parse_packet_data` builds real Tossup/Bonus objects and rejects anything
    malformed; this reports the same reading of the same lines without needing
    them to be finished, so the entry box can count characters for a question
    that is still being typed. One dict per question:

        {'kind': 'tossup'|'bonus', 'text': [counted text, ...],
         'answer': first answer line seen, 'complete': bool}

    `text` is what the character count applies to — the stem for a tossup, the
    leadin and part texts for a bonus — matching Tossup.character_count and
    Bonus.character_count. A question is `complete` once its answer has been
    typed; an unfinished one still reports what it has so far, which is the
    whole point of counting as you type.

    The rules are the parser's own: an ANSWER line closes a tossup, a ``[10]``
    (or ``[V10]``) marker means the block is a bonus, and a bonus runs until a
    line arrives that is neither a part nor an answer.
    """
    questions = []
    pending = None      # {'kind', 'text', 'answer', 'complete'}

    def start(line):
        return {'kind': 'tossup', 'text': [line], 'answer': '', 'complete': False}

    for raw in data:
        line = (raw or '').strip()
        if not line:
            continue

        if pending is None:
            if is_bpart(line) or is_vhsl_bpart(line):
                # A part with no leadin above it: still a bonus, just headless.
                pending = {'kind': 'bonus', 'text': [strip_bonus_part_marker(line)],
                           'answer': '', 'complete': False}
            elif is_answer(line):
                # An answer with nothing above it — keep it rather than drop it,
                # so the writer sees a question they haven't finished.
                pending = {'kind': 'tossup', 'text': [], 'answer': line, 'complete': True}
                questions.append(pending)
                pending = None
            else:
                pending = start(line)
            continue

        if is_bpart(line) or is_vhsl_bpart(line):
            pending['kind'] = 'bonus'
            pending['complete'] = False
            pending['text'].append(strip_bonus_part_marker(line))
            continue

        if is_answer(line):
            if not pending['answer']:
                pending['answer'] = line
            if pending['kind'] == 'tossup':
                pending['complete'] = True
                questions.append(pending)
                pending = None
            else:
                # A bonus answer closes its part but not the bonus: more parts
                # may follow.
                pending['complete'] = True
            continue

        # An ordinary line: it continues a tossup stem that wrapped, or the
        # part of a bonus that wrapped, or it starts the next question after a
        # finished bonus. A bonus is finished only once its last part has an
        # answer, so a line under a part that hasn't got one yet belongs to
        # that part rather than to a question of its own.
        if pending['kind'] == 'bonus' and pending['complete']:
            questions.append(pending)
            pending = start(line)
        else:
            pending['text'].append(line)

    if pending is not None:
        questions.append(pending)
    return questions


INCOMPLETE_PART = 'INCOMPLETE'
INCOMPLETE_ANSWER = '_INCOMPLETE_'
_bpart_marker = re.compile(r'^\s*(\[V?\d+[emh]?\])\s*$')
_blank_answer = re.compile(r'^(\s*a..?wers?:)\s*((?:\{[^}]*\}\s*)?)$', re.IGNORECASE)


def fill_incomplete_bonus_parts(lines):
    """Bonus lines submitted blank (a Bonus skeleton's "[10]" and "ANSWER:"
    that were never written) filled with INCOMPLETE, so the bonus still
    parses and can be finished later. Only a bonus's lines: an empty ANSWER
    under a tossup stem is left for the parser to reject. A category tag on
    a blank answer line stays put, after the placeholder."""
    out = []
    in_part = False
    for line in lines:
        part = _bpart_marker.match(line or '')
        if part:
            line = part.group(1) + ' ' + INCOMPLETE_PART
            in_part = True
        elif is_bpart(line.strip()) or is_vhsl_bpart(line.strip()):
            in_part = True
        elif is_answer(line):
            blank = _blank_answer.match(line)
            if in_part and blank:
                tag = blank.group(2).strip()
                line = blank.group(1) + ' ' + INCOMPLETE_ANSWER + (' ' + tag if tag else '')
            in_part = False
        out.append(line)
    return out


def strip_bonus_part_marker(line):
    """A bonus part line without its ``[10]`` / ``[V10]`` marker."""
    line = re.sub(bpart_regex, '', line)
    line = re.sub(vhsl_bpart_regex, '', line)
    return line.strip()


def _category_key(text):
    """A category tag as compared: "History - ", "History -" and "History" all
    name the top-level category."""
    return re.sub(r'\s+-\s*$', '', (text or '').strip()).strip()


def find_category(category_text, question_set, category_lookup=None):
    """The distribution entry a question's category tag names, or None.

    An importer passes ``category_lookup`` -- {(category, subcategory): entry},
    with the incoming names it has already mapped onto the set's own -- and it
    is then the only thing consulted."""
    key = _category_key(category_text)
    if not key:
        return None
    if category_lookup is not None:
        named = category_lookup.items()
    else:
        named = (((e.category, e.subcategory), e) for e in
                 DistributionEntry.objects.filter(distribution=question_set.distribution))
    for (category, subcategory), entry in named:
        if _category_key('{0} - {1}'.format(category, subcategory or '')) == key:
            return entry
    return None


def _unanswered_vhsl_bonus(lines, number):
    text = ' '.join(strip_bonus_part_marker(line) for line in lines).strip()
    return InvalidBonus('answers', text, number,
                        reason='This bonus part has no ANSWER line under it.')


def parse_packet_data(data, question_set, category_lookup=None):
    """Questions from lines of text: (tossups, bonuses, tossup_errors,
    bonus_errors).

    A category tag that names nothing in the set's distribution is an error --
    unless ``category_lookup`` is given (see find_category), in which case the
    caller has already reported it and the question comes back uncategorized."""

    data = [line for line in data if line.strip() != '']

    tossups = []
    bonuses = []

    tossup_errors = []
    bonus_errors = []

    tossup_flag = False
    bonus_flag = False
    vhsl_bonus_flag = False
    
    question_stack = []

    # What the line before this one was, so a plain line can be told apart from
    # the start of the next question: inside a bonus, only a line that follows
    # an answer begins something new.
    prev_line_was_answer = False

    for i in range(len(data)):

        this_line = data[i].strip()

        # push current line onto the stack
        question_stack.append(this_line)

        if not tossup_flag and not bonus_flag and not vhsl_bonus_flag:
            if is_answer(this_line):
                # if no flags have been set, and we encounter an ANSWER: then we
                # know that this is a tossup
                tossup_flag = True
            elif is_bpart(this_line):
                # if no flags have been set and we encounter a [10] then we
                # know that this is a bonus
                bonus_flag = True
            elif is_vhsl_bpart(this_line):
                # if not flags have been set and we encounter a [V10] then we
                # know that this is a VHSL bonus
                vhsl_bonus_flag = True

        # print this_line
        # print tossup_flag, bonus_flag, vhsl_bonus_flag

        # The ANSWER line closes a tossup: it is what set the flag on this same
        # pass, so the stack now holds the whole question. Everything above the
        # answer is the stem, kept line for line -- a tossup written across
        # several lines is one question, not one line of a question.
        #
        # This used to wait for a stack of exactly two lines. A stem split in
        # two never made that count, so it fell through to the last-line arm,
        # which popped a single line and dropped the rest -- and a split tossup
        # with another question after it went in the bin entirely, because the
        # flag stayed set until the end of the box.
        if tossup_flag:
            if (len(question_stack) < 2):
                # An ANSWER line with nothing above it.
                tossup_errors.append(InvalidTossup(
                    'question', question_stack.pop(), len(tossups) + len(tossup_errors) + 1,
                    reason='This answer line has no question above it.'))
            else:
                tossup_answer = question_stack.pop()
                tossup_category = get_category(tossup_answer)
                tossup_answer = remove_category(tossup_answer)

                tossup_text = '\n'.join(question_stack)
                del question_stack[:]
                tossup = None
                try:
                    tossup = create_tossup(tossup_text, tossup_answer, tossup_category, question_set=question_set,
                                           category_lookup=category_lookup)
                    if category_lookup is None:
                        validate_tossup_category(tossup, tossup_category)
                    tossup.is_valid()
                    tossups.append(tossup)
                except InvalidTossup as ex:
                    # print ex
                    tossup_errors.append(ex)
            tossup_flag = False

        # A bonus ends at the line that starts the next question: a plain line
        # arriving after an answer. A plain line under a part that has no
        # answer yet is that part carrying on, not a new question -- reading it
        # as one broke the bonus in half and lost the rest of the part.
        # On the last line of the box there is no next question to start, so a
        # plain line there stays with the bonus -- except a [V10] part, which
        # is always a question of its own.
        elif bonus_flag and ((not is_answer(this_line) and not is_bpart(this_line)
                              and prev_line_was_answer) or i == len(data) - 1):

            starts_next = i < len(data) - 1 or (
                prev_line_was_answer and is_vhsl_bpart(this_line))

            # If there are still lines to read, the top of the stack represents the first line
            # in the next question.  Otherwise, it's the last part of the bonus and we don't
            # want to pop it
            next_question_line = ''
            if starts_next:
                next_question_line = question_stack.pop()
                
            parts = []
            values = []
            answers = []
            difficulties = []
            leadin_lines = []
            category = ''
            difficulty_tag = ''
            # Read the block in the order it was written. A line that is
            # neither a part marker nor an answer continues whatever came
            # before it: the leadin at the top of the bonus, otherwise the part
            # or answer it sits under. Popping the stack bottom-up instead kept
            # only one line of a leadin written across two, and made a split
            # part into a question of its own.
            where = 'leadin'
            for bonus_line in question_stack:
                # print "Bonus Line from question stack: " + bonus_line
                if is_bpart(bonus_line):
                    # print "Is BPart"
                    values.append(get_bonus_part_value(bonus_line))
                    difficulties.append(get_bonus_part_difficulty(bonus_line))
                    parts.append(re.sub(bpart_regex, '', bonus_line).strip())
                    where = 'part'
                elif is_answer(bonus_line):
                    # print "Is Answer"
                    answers.append(bonus_line)
                    where = 'answer'
                elif where == 'answer' and answers:
                    answers[-1] += '\n' + bonus_line
                elif where == 'part' and parts:
                    parts[-1] += '\n' + bonus_line
                else:
                    # print "Is Leadin"
                    leadin_lines.append(bonus_line)
            del question_stack[:]
            leadin = '\n'.join(leadin_lines)

            # The category tag and the "(emh)" difficulty shorthand ride on the
            # answer lines, and are pulled off once the lines are whole. The
            # first category tag in the bonus wins (as it did when the stack
            # was read bottom-up) and the last "(emh)" does -- the last answer
            # line is where that one is meant to go.
            for idx, answer in enumerate(answers):
                tempCategory = get_category(answer)
                # print "Answer Line: " + answer
                # print "TempCategory: " + tempCategory
                if (tempCategory != ''):
                    if category == '':
                        category = tempCategory
                    answer = remove_category(answer)

                tag = get_bonus_difficulty_tag(answer)
                if tag:
                    answer = remove_bonus_difficulty_tag(answer)
                    difficulty_tag = tag

                answers[idx] = answer

            # Fill in from the "(emh)" shorthand, one letter per part in order.
            # A per-part marker ([10e]) is more specific, so it stays put.
            for idx, letter in enumerate(difficulty_tag):
                while len(difficulties) <= idx:
                    difficulties.append('')
                if not difficulties[idx]:
                    difficulties[idx] = letter

            # print leadin
            # print parts
            # print answers

            if starts_next:
                question_stack.append(next_question_line)

            bonus = None
            try:
                bonus = create_bonus(leadin, parts, answers, values, question_type_text=ACF_STYLE_BONUS, category_text=category, question_set=question_set, difficulties=difficulties, category_lookup=category_lookup)
                if category_lookup is None:
                    validate_bonus_category(bonus, category)
                bonus.is_valid()
                bonuses.append(bonus)
            except InvalidBonus as ex:
                # print ex
                bonus_errors.append(ex)
            bonus_flag = False
            # The line that ended this bonus may itself be a [V10] part.
            vhsl_bonus_flag = starts_next and is_vhsl_bpart(this_line)

        # special case for vhsl bonuses
        # There isn't a great way to tell VHSL bonuses from other bonuses, so need to require a special
        # bonus part flag of [V10] rahter than just [10]
        elif vhsl_bonus_flag and is_vhsl_bpart(this_line) and any(
                is_vhsl_bpart(line) for line in question_stack[:-1]):
            # A second part before the first was answered: the first one is
            # incomplete, and must not take this one's answer.
            bonus_errors.append(_unanswered_vhsl_bonus(
                question_stack[:-1], len(bonuses) + len(bonus_errors) + 1))
            question_stack[:] = [this_line]

        elif vhsl_bonus_flag and is_answer(this_line):
            answer = question_stack.pop()
            # Everything above the answer is the question, kept line for line;
            # leaving any of it on the stack put it into the next question.
            question = '\n'.join(re.sub(vhsl_bpart_regex, '', line).strip()
                                 for line in question_stack).strip()
            del question_stack[:]
            answer = re.sub(ansregex, '', answer).strip()
            category = get_category(answer)
            answer = remove_category(answer)
            
            bonus = None
            try:
                bonus = create_bonus('', [question], [answer], [], question_type_text=VHSL_BONUS, category_text=category, question_set=question_set, category_lookup=category_lookup)
                if category_lookup is None:
                    validate_bonus_category(bonus, category)
                bonus.is_valid()
                bonuses.append(bonus)
            except InvalidBonus as ex:
                # print ex
                bonus_errors.append(ex)
            vhsl_bonus_flag = False

        prev_line_was_answer = is_answer(this_line)

    if vhsl_bonus_flag and question_stack:
        bonus_errors.append(_unanswered_vhsl_bonus(
            question_stack, len(bonuses) + len(bonus_errors) + 1))

    return tossups, bonuses, tossup_errors, bonus_errors

def validate_tossup_category(tossup, category_text):
    if (category_text is not None and category_text != '' and tossup.category is None):
        raise InvalidTossup('category', category_text, tossup.tossup_answer)

def validate_bonus_category(bonus, category_text):
    if (category_text is not None and category_text != '' and bonus.category is None):
        raise InvalidBonus('category', category_text, bonus.part1_answer)

def create_tossup(question='', answer='', category_text='', question_type_text='ACF-style tossup', question_set='', category_lookup=None):
    
    question = escape_question_text(question)
    answer = escape_question_text(remove_answer_label(answer))

    setCategory = find_category(category_text, question_set, category_lookup)

    questionTypes = QuestionType.objects.all()
    setQuestionType = None
    for questionType in questionTypes:
        if (str(questionType) == question_type_text):
            setQuestionType = questionType
            break;
    
    tossup = Tossup(tossup_text=question, tossup_answer=answer, category=setCategory, question_type=setQuestionType)
    return tossup

def create_bonus(leadin='', parts=[], answers=[], values=[], question_type_text=ACF_STYLE_BONUS, category_text='', question_set='', difficulties=[], category_lookup=None):

    leadin = escape_question_text(leadin)
    sanitizedParts = []
    for part in parts:
        sanitizedParts.append(escape_question_text(part))
    parts = sanitizedParts

    # For VHSL bonuses, make sure that we have enough data to pass into the bonus form
    while (len(parts) < 3):
        parts.append('')

    while (len(answers) < 3):
        answers.append('')

    while (len(difficulties) < 3):
        difficulties.append('')

    questionTypes = QuestionType.objects.all()
    setQuestionType = None
    for questionType in questionTypes:
        if (str(questionType) == question_type_text):
            # print "setQuestionType: " + str(questionType)
            setQuestionType = questionType
            break;

    setCategory = find_category(category_text, question_set, category_lookup)

    modifiedAnswers = []
    for answer in answers:
        formattedAnswer = escape_question_text(remove_answer_label(answer))
        modifiedAnswers.append(formattedAnswer)
    answers = modifiedAnswers

    bonus = Bonus(leadin=leadin, part1_text=parts[0], part1_answer=answers[0],
        part2_text=parts[1], part2_answer=answers[1], part3_text=parts[2],
        part3_answer=answers[2], category=setCategory, question_type=setQuestionType,
        part1_difficulty=difficulties[0], part2_difficulty=difficulties[1], part3_difficulty=difficulties[2])
    return bonus
