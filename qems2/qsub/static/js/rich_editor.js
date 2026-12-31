/**
 * rich_editor.js — WYSIWYG entry for new tossups and bonuses.
 *
 * Replaces the question textareas on the add-tossup/add-bonus pages and the
 * Type Questions page with contenteditable editors so formatting pasted from
 * Google Docs/Word shows as real bold/italic/underline. The underlying
 * textareas stay in the form and are kept in sync with QEMS markup (converted
 * via paste_convert.js's htmlToQemsMarkup), so the server sees exactly what
 * it always has:
 *   bold + underline -> _text_      underline only -> __text__
 *   italic           -> ~text~      superscript/subscript -> \S \S / \s \s
 *
 * Single-question fields are single-paragraph (Enter disabled, whitespace
 * collapsed); the Type Questions box is multiline because the packet parser
 * is line-oriented.
 */
$(function () {

    if (!window.QemsMarkup) { return; }

    var FIELD_SELECTOR = '#id_tossup_text, #id_tossup_answer, #id_leadin, ' +
        '#id_part1_text, #id_part1_answer, #id_part2_text, #id_part2_answer, ' +
        '#id_part3_text, #id_part3_answer';

    function escapeHtml(s) {
        return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }

    // One line of QEMS markup -> minimal display HTML
    // (mirrors get_formatted_question_html)
    function qemsLineToHtml(line) {
        // An anchor caught around its own guide is put right before display,
        // the same repair the server makes on save, so what shows here is what
        // the Proof tab and the packet will show.
        var html = escapeHtml(window.QemsMarkup.repairPgAnchors(line || ''));
        // Protect escaped literals (\_ and \~) so they don't become markup.
        html = html.replace(/\\_/g, '@@QXUS@@').replace(/\\~/g, '@@QXTI@@');
        html = html.replace(/__([^_]+)__/g, '<u>$1</u>');
        html = html.replace(/_([^_]+)_/g, '<u><b>$1</b></u>');
        html = html.replace(/~([^~]+)~/g, '<i>$1</i>');
        html = html.replace(/\\B([\s\S]+?)\\B/g, '<b>$1</b>');
        html = html.replace(/\\S([\s\S]+?)\\S/g, '<sup>$1</sup>');
        html = html.replace(/\\s([\s\S]+?)\\s/g, '<sub>$1</sub>');
        // \Ntext\N — a note to the moderator/players. Shown the way it renders
        // on the saved question, so it's obvious which words are outside the
        // character count. Italic comes from CSS, not an <em>, so converting
        // back to markup doesn't add tildes inside the note.
        html = html.replace(/\\N([\s\S]+?)\\N/g, '<span class="q-note">$1</span>');
        // \Pword\P marks the target of a following pronunciation guide. The
        // guide itself is greyed whenever the pair is complete, so "anchored"
        // is something you can see rather than infer: amber word, grey guide.
        // Closing markup may sit between the two (~...\PDauphin\P~ ("DOFF-in")),
        // so the gap allows closing tags as well as spaces. A parenthetical
        // right after a marked word is its guide whether or not the set wants
        // quotes -- marking the word is what says so (utils.escape_unquoted_parens).
        html = html.replace(
            /\\P([\s\S]+?)\\P((?:<\/[a-z]+>|\s)*)(\(([^()]*)\))?/g,
            function (all, term, gap, guide, inner) {
                var marked = '<span class="pg-target">' + term + '</span>';
                gap = gap || '';
                if (guide && !window.QemsMarkup.isPowerMark(stripTags(inner))) {
                    return marked + gap + '<span class="pg-guide">' + guide + '</span>';
                }
                return marked + gap + (guide || '');
            });
        // A guide with no marked word is still a guide, and the Proof tab and
        // the packet grey it, so it greys here too (by the set's quotes rule:
        // an unmarked aside is not one). The orange word is what says a guide
        // is anchored.
        html = html.replace(/(<span class="pg-guide">)?(\\)?\(([^()]*)\)/g,
            function (all, already, escaped, inner) {
                if (already || escaped || !window.QemsMarkup.parenIsGuide(stripTags(inner))) {
                    return all;
                }
                return '<span class="pg-guide">(' + inner + ')</span>';
            });
        // \( and \) are parentheses that are not a guide's. They show as the
        // plain parentheses they print as; the span is what puts the backslash
        // back. An escaped power mark keeps its backslashes on show, or it
        // would look like (and be painted as) a real one.
        html = html.replace(/\\\([*+]\\\)|\\([()])/g, function (all, paren) {
            return paren ? '<span class="q-paren" data-paren="' + paren + '">' + paren + '</span>' : all;
        });
        html = html.replace(/@@QXUS@@/g, '\\_').replace(/@@QXTI@@/g, '\\~');
        return html;
    }

    /* ---------- The caret takes the formatting before it (as Word does) ---------- */

    var NAV_KEYS = {ArrowLeft: 1, ArrowRight: 1, ArrowUp: 1, ArrowDown: 1,
                    Home: 1, End: 1, PageUp: 1, PageDown: 1};

    // The caret may move across these: what they change is how text looks.
    // The power run's tint is display-only (repainted from the (*) mark) and
    // counts as formatting too. Anything else -- a guide's target or the guide
    // itself, a note, a superscript -- is a span of its own the caret is not
    // moved into or out of; typing beside those is handled elsewhere.
    function isFormatting(el) {
        if (/^(B|STRONG|U|I|EM)$/.test(el.nodeName)) { return true; }
        return el.nodeName === 'SPAN' && /\bq-(power|superpower|power-run|paren)\b/.test(el.className || '');
    }

    function isLineBreak(n) {
        return n.nodeType === 1 && /^(DIV|P|BR|LI)$/.test(n.nodeName);
    }

    // The ancestors that are not formatting, from the node up to the editor:
    // two positions with the same list differ only in formatting.
    function structure(node, root) {
        var out = [];
        for (var n = node.nodeType === 3 ? node.parentNode : node; n && n !== root; n = n.parentNode) {
            if (!isFormatting(n)) { out.push(n); }
        }
        return out;
    }

    function sameStructure(a, b, root) {
        var sa = structure(a, root), sb = structure(b, root);
        if (sa.length !== sb.length) { return false; }
        for (var i = 0; i < sa.length; i++) { if (sa[i] !== sb[i]) { return false; } }
        return true;
    }

    // The text node holding the character just before a caret at
    // (container, offset), on the same line; null when the caret is already
    // inside that text node (nothing to do) or there is no such character.
    function textBeforeCaret(root, container, offset) {
        if (container.nodeType === 3 && offset > 0) { return null; }
        var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
        var n;
        if (container.nodeType === 3) {
            walker.currentNode = container;
            n = walker.previousNode();
        } else if (offset < container.childNodes.length) {
            walker.currentNode = container.childNodes[offset];
            n = walker.previousNode();
        } else {
            n = container;
            while (n.lastChild) { n = n.lastChild; }
            if (n === container) { walker.currentNode = container; n = walker.previousNode(); }
        }
        for (; n && n !== root; n = walker.previousNode()) {
            if (n.nodeType === 3) {
                if (n.length) { return n; }
                continue;
            }
            // Back past the start of this line, or over a line break.
            if (isLineBreak(n)) { return null; }
        }
        return null;
    }

    function caretToCharBefore(root) {
        var sel = window.getSelection();
        if (!sel || !sel.rangeCount || !sel.isCollapsed) { return; }
        var r = sel.getRangeAt(0);
        if (!root.contains(r.startContainer)) { return; }
        var before = textBeforeCaret(root, r.startContainer, r.startOffset);
        if (!before || !sameStructure(before, r.startContainer, root)) { return; }
        var at = document.createRange();
        at.setStart(before, before.length);
        at.collapse(true);
        sel.removeAllRanges();
        sel.addRange(at);
    }

    // Text content of a display-HTML fragment — used when a decision has to be
    // made about what the reader sees, not about the tags around it.
    function stripTags(html) {
        return (html || '').replace(/<[^>]*>/g, '');
    }

    function qemsToHtml(text, multiline) {
        if (!multiline) {
            return qemsLineToHtml(text);
        }
        // One <div> per line, matching how contenteditable structures lines
        return (text || '').split('\n').map(function (line) {
            return '<div>' + (qemsLineToHtml(line) || '<br>') + '</div>';
        }).join('');
    }

    // Strip stray spaces at line edges (e.g. from inter-paragraph whitespace
    // in pasted HTML), collapse runs, cap blank lines
    function tidyMultiline(text) {
        return text.replace(/[ \t]{2,}/g, ' ')
            .replace(/[ \t]+\n/g, '\n')
            .replace(/\n[ \t]+/g, '\n')
            .replace(/\n{3,}/g, '\n\n');
    }

    // Editor HTML -> QEMS markup
    function htmlToQems(html, multiline) {
        var text = window.QemsMarkup.balanceLiteralParens(
            window.QemsMarkup.htmlToQems(html).replace(/\u00a0/g, ' '));
        if (multiline) {
            return tidyMultiline(text).replace(/^\s+/, '').replace(/\s+$/, '');
        }
        return text.replace(/\s+/g, ' ').trim();
    }

    var registry = {};
    var resyncFns = [];
    // Every enhanced field's write-through, including the ones the registry
    // cannot name: the structured answer rows are <input>s with no id, so they
    // are reachable only from here.
    var syncDownFns = [];

    /* ---------- Special characters (the toolbar's Omega button) ---------- */

    // Accented letters are pairs so the panel's Caps toggle can show the
    // upper-case form of the same grid rather than doubling its height.
    // Ordered by base letter, which is how a writer hunts for one.
    var SYMBOL_LETTERS = [
        ['á', 'Á'], ['à', 'À'], ['â', 'Â'], ['ä', 'Ä'], ['ã', 'Ã'], ['å', 'Å'],
        ['ā', 'Ā'], ['ą', 'Ą'], ['æ', 'Æ'],
        ['é', 'É'], ['è', 'È'], ['ê', 'Ê'], ['ë', 'Ë'], ['ē', 'Ē'], ['ě', 'Ě'],
        ['ę', 'Ę'],
        ['í', 'Í'], ['ì', 'Ì'], ['î', 'Î'], ['ï', 'Ï'], ['ī', 'Ī'], ['ı', 'İ'],
        ['ó', 'Ó'], ['ò', 'Ò'], ['ô', 'Ô'], ['ö', 'Ö'], ['õ', 'Õ'], ['ő', 'Ő'],
        ['ø', 'Ø'], ['œ', 'Œ'],
        ['ú', 'Ú'], ['ù', 'Ù'], ['û', 'Û'], ['ü', 'Ü'], ['ū', 'Ū'], ['ů', 'Ů'],
        ['ű', 'Ű'],
        ['ý', 'Ý'], ['ÿ', 'Ÿ'],
        ['ç', 'Ç'], ['ć', 'Ć'], ['č', 'Č'], ['ď', 'Ď'], ['đ', 'Đ'], ['ğ', 'Ğ'],
        ['ł', 'Ł'], ['ñ', 'Ñ'], ['ń', 'Ń'], ['ř', 'Ř'], ['ś', 'Ś'], ['š', 'Š'],
        ['ş', 'Ş'], ['ť', 'Ť'], ['ź', 'Ź'], ['ż', 'Ż'], ['ž', 'Ž'],
        ['ð', 'Ð'], ['þ', 'Þ'], ['ß', 'ß']
    ];

    var SYMBOL_CURRENCY = [
        ['€', 'Euro'], ['£', 'Pound'], ['¥', 'Yen / yuan'], ['¢', 'Cent'],
        ['₹', 'Indian rupee'], ['₽', 'Russian ruble'], ['₩', 'Korean won'],
        ['₪', 'Israeli shekel'], ['₺', 'Turkish lira'], ['₴', 'Ukrainian hryvnia'],
        ['₦', 'Nigerian naira'], ['₫', 'Vietnamese dong'], ['ƒ', 'Florin / guilder'],
        ['¤', 'Generic currency sign']
    ];

    // Dashes, quotes and the marks that come up while proofreading a question.
    var SYMBOL_MARKS = [
        ['—', 'Em dash'], ['–', 'En dash'], ['…', 'Ellipsis'],
        ['“', 'Left double quote'], ['”', 'Right double quote'],
        ['‘', 'Left single quote'], ['’', 'Right single quote / apostrophe'],
        ['«', 'Left guillemet'], ['»', 'Right guillemet'],
        ['′', 'Prime (feet, minutes)'], ['″', 'Double prime (inches, seconds)'],
        ['°', 'Degree'], ['·', 'Middle dot'], ['•', 'Bullet'],
        ['§', 'Section'], ['¶', 'Pilcrow'], ['†', 'Dagger'], ['‡', 'Double dagger'],
        ['©', 'Copyright'], ['®', 'Registered'], ['™', 'Trademark'],
        ['±', 'Plus-minus'], ['×', 'Multiplication'], ['÷', 'Division'],
        ['−', 'Minus sign'], ['≈', 'Approximately equal'], ['≠', 'Not equal'],
        ['≤', 'Less than or equal'], ['≥', 'Greater than or equal'],
        ['½', 'One half'], ['⅓', 'One third'], ['¼', 'One quarter'],
        ['¾', 'Three quarters'],
        ['¡', 'Inverted exclamation'], ['¿', 'Inverted question mark']
    ];

    var enhanceCount = 0;

    var NOT_PG_TITLE = 'These parentheses are part of the text, not a pronunciation guide. ' +
        'Click inside them first.';

    // What an empty field says. The edit pages have no field labels, so this
    // is how an empty one says what it is for. The tossup's two fields are
    // labelled wherever they show (the edit page uses the one combined box
    // below), so they say nothing.
    var FIELD_PLACEHOLDERS = {
        id_leadin: 'Leadin',
        id_part1_text: 'Part 1', id_part1_answer: 'Part 1 answer line',
        id_part2_text: 'Part 2', id_part2_answer: 'Part 2 answer line',
        id_part3_text: 'Part 3', id_part3_answer: 'Part 3 answer line',
        'unified-tossup-text': 'The question, then a line starting ANSWER:'
    };

    // `opts.compact` drops the toolbar and sizes the editor like an ordinary
    // one-line input: the structured answer rows are four fields wide, and a
    // toolbar apiece would bury the fields under their own chrome. Ctrl+B/U/I
    // and paste conversion still work there.
    function enhance(textarea, multiline, opts) {
        opts = opts || {};
        var $ta = $(textarea);
        // Distinguishes this editor's document-level handlers from the other
        // fields' (a page has one editor per question field).
        var editorSeq = ++enhanceCount;
        // Server-side validation still applies; a hidden required field
        // would silently block submission.
        $ta.removeAttr('required');

        var $toolbar = $(
            '<div class="rich-editor-toolbar">' +
            // Bold is bold-only (Ctrl+B); combine with Underline for the
            // required-answer (bold+underline) convention.
            '  <a href="#" class="rich-editor-btn" data-cmd="bold" title="Bold (Ctrl+B)"><b>B</b></a>' +
            '  <a href="#" class="rich-editor-btn" data-cmd="underline" title="Underline (Ctrl+U)"><u>U</u></a>' +
            '  <a href="#" class="rich-editor-btn" data-cmd="italic" title="Italic (Ctrl+I)"><i>I</i></a>' +
            '  <span class="rich-editor-sep"></span>' +
            '  <a href="#" class="rich-editor-btn" data-cmd="subscript" title="Subscript">x<sub>2</sub></a>' +
            '  <a href="#" class="rich-editor-btn" data-cmd="superscript" title="Superscript">x<sup>2</sup></a>' +
            // Characters no keyboard here has: the accents European names need,
            // currency signs, and the dashes and marks that come up in
            // proofreading. Opens a panel under the toolbar; the caret stays
            // where it was, so a click drops the character into the sentence.
            '  <a href="#" class="rich-editor-btn rich-editor-sym" data-cmd="symbols" ' +
            'title="Special characters: accents, currency, dashes and proofreading marks">Ω</a>' +
            '  <span class="rich-editor-sep"></span>' +
            // Pronunciation-guide target: select the word(s) together with the
            // following ("...") guide, and this wraps just the word(s) in \P...\P.
            // With the caret inside an existing mark it removes that mark, so PG
            // is a toggle; selecting fewer words inside a mark shrinks it.
            '  <a href="#" class="rich-editor-btn rich-editor-pg" data-cmd="pgtarget" title="Mark pronunciation-guide target: select the word(s) and their (&quot;...&quot;) guide. Click with the caret inside a mark to remove it.">PG</a>' +
            // Guess every unmarked guide\'s target from how many words its
            // respelling has, so marks don't have to be placed by hand.
            '  <a href="#" class="rich-editor-btn rich-editor-pg" data-cmd="pgauto" title="Mark the target of every pronunciation guide in this field, guessing the word(s) each one covers from its respelling">PG auto</a>' +
            // Parentheses that are part of the text, not a guide: \(...\).
            '  <a href="#" class="rich-editor-btn rich-editor-pg" data-cmd="notpg" title="' + NOT_PG_TITLE + '">Not PG</a>' +
            // A note to the moderator/players (\N...\N): read aloud, but never
            // counted toward the question length. A toggle, like PG.
            '  <a href="#" class="rich-editor-btn rich-editor-note" data-cmd="note" title="Add a note to the players or moderator, or mark the selected text as one. Notes don\'t count toward length.">Note</a>' +
            // Switch to editing the raw QEMS markup (e.g. ~foo~ for italics) in
            // the underlying textarea, to hand-fix anything the rich view got
            // wrong; the label flips to "Rich" to switch back.
            // How worn a clue is, without leaving the question. The same
            // lookup the highlight popup does, asked for deliberately and
            // answered under the field, where it stays put while you read it.
            '  <a href="#" class="rich-editor-btn rich-editor-qb" data-cmd="qbfreq" title="How often the selected phrase appears in the qbreader database. Select a phrase first.">DB</a>' +
            '  <a href="#" class="rich-editor-btn rich-editor-plain" data-cmd="plaintext" title="Edit the raw QEMS markup directly (e.g. ~foo~ for italics, _foo_ for answer underlines)">Raw</a>' +
            '</div>');
        // Type Questions is the one box where a bonus is typed from nothing --
        // everywhere else the [10] parts are separate fields the page supplies.
        // The shape (leadin line, three parts, an ANSWER line apiece) is what
        // the parser is strict about, so it's worth handing over ready-made.
        if (textarea.id === 'id_questions') {
            $toolbar.find('.rich-editor-qb').before(
                '<a href="#" class="rich-editor-btn rich-editor-skel" data-cmd="bonusskel" ' +
                'title="Start a bonus: the &quot;For 10 points each:&quot; line, three [10] parts ' +
                'and an ANSWER line for each. Added at the end of the box, with the caret where ' +
                'the leadin goes.">Bonus skeleton</a>');
            // One more for each special question type the set uses.
            var skeletons = document.getElementById('question-skeletons');
            JSON.parse(skeletons ? skeletons.textContent : '[]').forEach(function (s) {
                $('<a href="#" class="rich-editor-btn rich-editor-skel" data-cmd="skeleton"></a>')
                    .text(s.label).attr({'data-text': s.text, title: 'Start a ' + s.label.toLowerCase()})
                    .insertBefore($toolbar.find('.rich-editor-qb'));
            });
        }
        var $editor = $('<div class="rich-editor" contenteditable="true" spellcheck="true"></div>');
        // Only the big bulk "type questions" box gets the extra-tall sizing.
        // (Edit-page fields are also multiline so Enter works, but size by role.)
        if (textarea.id === 'id_questions' || textarea.id === 'unified-bonus-text') { $editor.addClass('rich-editor-multiline'); }
        if (textarea.id === 'unified-tossup-text') { $editor.addClass('rich-editor-tall'); }
        // Long stem/leadin/part-text fields start taller; answer lines stay short.
        var TALL_FIELDS = ['id_tossup_text', 'id_leadin',
                           'id_part1_text', 'id_part2_text', 'id_part3_text'];
        var SHORT_FIELDS = ['id_tossup_answer', 'id_part1_answer',
                            'id_part2_answer', 'id_part3_answer'];
        if (textarea.id && TALL_FIELDS.indexOf(textarea.id) !== -1) {
            $editor.addClass('rich-editor-tall');
        } else if (textarea.id && SHORT_FIELDS.indexOf(textarea.id) !== -1) {
            $editor.addClass('rich-editor-short');
        }
        if (opts.editorClass) { $editor.addClass(opts.editorClass); }
        $editor.html(qemsToHtml($ta.val(), multiline));

        // A contenteditable has no placeholder of its own, so carry the
        // field's across and show it while the editor is empty.
        var placeholder = opts.placeholder || $ta.attr('placeholder') ||
            FIELD_PLACEHOLDERS[textarea.id] || '';
        if (placeholder) { $editor.attr('data-placeholder', placeholder); }
        function updatePlaceholder() {
            $editor.toggleClass('rich-editor-empty', !$editor.text().trim());
        }
        updatePlaceholder();

        // The expanding-textareas plugin wraps textareas in div.expanding —
        // hide the wrapper if present, otherwise the textarea itself.
        var $anchorEl = $ta.closest('div.expanding');
        if (!$anchorEl.length) { $anchorEl = $ta; }
        var $wrapper = $('<div class="rich-editor-wrapper"></div>');
        if (opts.compact) {
            $wrapper.addClass('rich-editor-compact').append($editor);
        } else {
            $wrapper.append($toolbar, $editor);
        }
        // Carry the field's layout classes onto the wrapper, which is what now
        // occupies its place in the row.
        if (opts.wrapperClass) { $wrapper.addClass(opts.wrapperClass); }
        $anchorEl.after($wrapper).hide();
        // The edit card gathers every field's toolbar into one slot (see
        // shareToolbars below), so it needs to find them from the wrapper.
        if (!opts.compact) {
            $wrapper.data('reToolbar', $toolbar).data('reAnchor', $anchorEl)
                .data('reSetPlain', setPlainMode);
        }

        // When true, the raw textarea is showing and is the source of truth, so
        // the rich editor must not push its (frozen) content back over it.
        var plainMode = false;

        function syncDown() {
            if (plainMode) { return; }
            $ta.val(htmlToQems($editor[0].innerHTML, multiline));
            if (opts.onSync) { opts.onSync(); }
        }

        // Swap between the rich editor and the underlying textarea (the raw
        // QEMS markup) so a writer can hand-fix something the rich view parsed
        // wrong. Each side is converted into the other on switch.
        function setPlainMode(on, keepFocus) {
            if (on === plainMode) { return; }
            // The panel inserts into the rich editor, which is about to be
            // hidden; leaving it open would float it over the raw textarea.
            showSymbolPanel(false);
            showNotePanel(false);
            if (on) {
                $ta.val(htmlToQems($editor[0].innerHTML, multiline));
                plainMode = true;
                $editor.hide();
                $anchorEl.show();
                if (!keepFocus) { $ta.trigger('focus'); }
            } else {
                plainMode = false;
                $editor.html(qemsToHtml($ta.val(), multiline));
                $anchorEl.hide();
                $editor.show();
                paintPower();
            }
            $wrapper.toggleClass('rich-editor-plainmode', plainMode);
            // The toolbar may be living in the edit card's slot rather than
            // in the wrapper, so it carries the state itself as well.
            $toolbar.toggleClass('rich-editor-toolbar-plain', plainMode);
            $toolbar.find('.rich-editor-plain')
                .text(plainMode ? 'Rich' : 'Raw')
                .attr('title', plainMode
                    ? 'Back to the rich text editor'
                    : 'Edit the raw QEMS markup directly (e.g. ~foo~ for italics, _foo_ for answer underlines)');
        }

        // The HTML of the current selection inside this editor (empty if the
        // selection is collapsed or outside the editor).
        function selectionHtml() {
            var sel = window.getSelection();
            if (!sel || !sel.rangeCount || sel.isCollapsed) { return ''; }
            var range = sel.getRangeAt(0);
            if (!$editor[0].contains(range.commonAncestorContainer)) { return ''; }
            var box = document.createElement('div');
            box.appendChild(range.cloneContents());
            return box.innerHTML;
        }

        // The span of class `cls` containing `node`, if any (bounded by the editor).
        function spanAt(node, cls) {
            while (node && node !== $editor[0]) {
                if (node.nodeType === 1 && $(node).hasClass(cls)) { return node; }
                node = node.parentNode;
            }
            return null;
        }

        function pgTargetAt(node) { return spanAt(node, 'pg-target'); }

        // The span of class `cls` the caret/selection currently sits inside.
        function currentSpan(cls) {
            var sel = window.getSelection();
            if (!sel || !sel.rangeCount) { return null; }
            var range = sel.getRangeAt(0);
            if (!$editor[0].contains(range.commonAncestorContainer)) { return null; }
            return spanAt(range.commonAncestorContainer, cls);
        }

        function currentPgTarget() { return currentSpan('pg-target'); }

        // Whether the caret is inside actual bold markup, as opposed to the
        // display-only bold of a power run.
        function inRealBold() {
            var sel = window.getSelection();
            if (!sel || !sel.rangeCount) { return false; }
            var node = sel.getRangeAt(0).commonAncestorContainer;
            while (node && node !== $editor[0]) {
                if (node.nodeType === 1 && /^(B|STRONG)$/.test(node.tagName)) { return true; }
                node = node.parentNode;
            }
            return false;
        }
        function currentNote() { return currentSpan('q-note'); }

        // Wrap the selection in a note (\N...\N), or, with the caret inside one
        // and nothing selected, unwrap it — the same toggle shape as PG. A note
        // is read aloud but never counts toward the question length, so being
        // able to take one off matters as much as putting it on.
        function toggleNote() {
            var span = currentNote();
            if (span) {
                var inner = span.innerHTML;
                selectNode(span);
                document.execCommand('insertHTML', false, inner);
                syncDown();
                return;
            }
            var html = selectionHtml();
            if (!html) { return; }
            // Never nest: a note inside a note would round-trip to \N\N pairs
            // that don't mean anything.
            html = html.replace(/<span class="q-note">([\s\S]*?)<\/span>/g, '$1');
            document.execCommand('insertHTML', false,
                '<span class="q-note">' + html + '</span>');
            syncDown();
        }

        function selectNode(node) {
            var range = document.createRange();
            range.selectNode(node);
            var sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
        }

        // Mark the target of every not-yet-marked guide in this field, guessing
        // each target from the guide's word count. Mirrors the server's
        // style_checker.mark_pg_target.
        function autoMarkPgTargets() {
            var result = window.QemsMarkup.autoMarkPgTargets($ta.val() || '');
            if (!result.changed) { return; }
            $ta.val(result.text);
            resyncUp();
            if (opts.onSync) { opts.onSync(); }
        }

        // Placeholder characters (Unicode private use) that ride through the
        // HTML-to-markup conversion to say where the selection was.
        var SEL_START = String.fromCharCode(0xE000), SEL_END = String.fromCharCode(0xE001);

        // The PG button. Select the word(s) and their guide -- or just the
        // word, or just the guide -- and the word(s) are marked (\Pword\P) with
        // the guide left outside. With the caret inside a mark and nothing
        // selected, it removes the mark; selecting part of a mark moves the
        // mark onto that part. The decisions are made on the markup by
        // QemsMarkup.applyPgButton (it tidies sloppy edges, half-selected
        // words and swept-in punctuation), and the editor is then redrawn from
        // the result, so what shows is exactly what the Proof tab will show.
        function wrapPgTarget() { editMarkup(window.QemsMarkup.applyPgButton); }

        // Run change(markup, start, end) on the field's markup and the
        // selection's place in it, and redraw from what it returns.
        function editMarkup(change) {
            var sel = window.getSelection();
            if (!sel || !sel.rangeCount) { return; }
            var range = sel.getRangeAt(0);
            if (!$editor[0].contains(range.commonAncestorContainer)) { return; }
            var caret = caretOffsets();
            // Drop the placeholders in as text nodes (end first, so the start
            // position is still valid), read the markup, then find them.
            var collapsed = range.collapsed;
            var endMark = document.createTextNode(SEL_END);
            var startMark = document.createTextNode(SEL_START);
            if (!collapsed) {
                var tail = range.cloneRange();
                tail.collapse(false);
                tail.insertNode(endMark);
            }
            range.collapse(true);
            range.insertNode(startMark);
            var text = htmlToQems($editor[0].innerHTML, multiline);
            var s = text.indexOf(SEL_START);
            text = text.replace(SEL_START, '');
            var e = collapsed ? s : text.indexOf(SEL_END);
            text = text.replace(SEL_END, '');
            if (s !== -1 && e !== -1) {
                text = change(text, s, e);
            }
            $ta.val(text);
            resyncUp();
            restoreCaret(caret);
            if (opts.onSync) { opts.onSync(); }
        }

        // Typing at the end of a marked word or of a guide would otherwise go
        // inside it -- the browser extends the span the caret sits at the end
        // of -- so "Szilard" + ", who left" became one long orange mark, and
        // text typed after a guide turned grey. Put the typed text after the
        // span instead.
        $editor.on('beforeinput', function (e) {
            var ev = e.originalEvent;
            if (!ev || ev.inputType !== 'insertText' || !ev.data) { return; }
            var sel = window.getSelection();
            if (!sel || !sel.rangeCount || !sel.isCollapsed) { return; }
            var r = sel.getRangeAt(0);
            var span = spanAt(r.startContainer, 'pg-target') || spanAt(r.startContainer, 'pg-guide');
            if (!span) { return; }
            var rest = document.createRange();
            rest.selectNodeContents(span);
            rest.setStart(r.startContainer, r.startOffset);
            if (rest.toString().length) { return; }  // not at the span's end
            e.preventDefault();
            // A plain space at the end of a line collapses, and the browser then
            // puts the caret back inside the span; a non-breaking one doesn't
            // (the markup conversion turns it back into a space).
            var typed = document.createTextNode(ev.data.replace(/ /g, ' '));
            span.parentNode.insertBefore(typed, span.nextSibling);
            var after = document.createRange();
            after.setStart(typed, typed.length);
            after.collapse(true);
            sel.removeAllRanges();
            sel.addRange(after);
            syncDown();
        });

        function resyncUp() {
            $editor.html(qemsToHtml($ta.val(), multiline));
            paintPower();
        }

        /* A tossup stem shows its power run in bold while it is being
           written, as it will print: everything up to and including the last
           (*) or (+). Power comes from the mark, not from bold markup, so the
           bold is display only -- <span class="q-power">, which the markup
           conversion reads as plain text. */
        var showsPower = opts.showsPower || textarea.id === 'id_tossup_text' ||
                         textarea.id === 'unified-tossup-text';
        var POWER_MARK = /\((?:\*|\+)\)/g;

        function powerEnd(text) {
            var end = -1, m;
            POWER_MARK.lastIndex = 0;
            while ((m = POWER_MARK.exec(text))) { end = m.index + m[0].length; }
            return end;
        }

        function textNodes() {
            var walker = document.createTreeWalker($editor[0], NodeFilter.SHOW_TEXT, null, false);
            var nodes = [];
            while (walker.nextNode()) { nodes.push(walker.currentNode); }
            return nodes;
        }

        // The caret as character offsets into the editor's text, which
        // survive the text nodes being split and rewrapped.
        function caretOffsets() {
            var sel = window.getSelection();
            if (!sel || !sel.rangeCount) { return null; }
            var r = sel.getRangeAt(0);
            if (!$editor[0].contains(r.startContainer)) { return null; }
            function at(node, offset) {
                var pre = document.createRange();
                pre.selectNodeContents($editor[0]);
                pre.setEnd(node, offset);
                return pre.toString().length;
            }
            return {start: at(r.startContainer, r.startOffset), end: at(r.endContainer, r.endOffset)};
        }

        function restoreCaret(offsets) {
            if (!offsets) { return; }
            var nodes = textNodes();
            function point(target) {
                var pos = 0;
                for (var i = 0; i < nodes.length; i++) {
                    if (target <= pos + nodes[i].length) { return [nodes[i], target - pos]; }
                    pos += nodes[i].length;
                }
                return [$editor[0], $editor[0].childNodes.length];
            }
            var a = point(offsets.start), b = point(offsets.end);
            var r = document.createRange();
            r.setStart(a[0], a[1]);
            r.setEnd(b[0], b[1]);
            var sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(r);
        }

        // Whether the caret is in (or just past) a pair of literal parentheses.
        function inLiteralParens() {
            var caret = caretOffsets();
            if (!caret) { return false; }
            var text = $editor[0].textContent, at = caret.start;
            if (text.charAt(at - 1) === ')') { at--; }
            var open = at > 0 ? text.lastIndexOf('(', at - 1) : -1;
            if (open === -1 || text.slice(open, at).indexOf(')') !== -1) { return false; }
            var pos = 0, nodes = textNodes();
            for (var i = 0; i < nodes.length; i++) {
                pos += nodes[i].length;
                if (open < pos) { return !!spanAt(nodes[i], 'q-paren'); }
            }
            return false;
        }

        // Where a superpower run ends: just past the "(+)", when the stem also
        // has a later "(*)" for it to be told apart from. -1 otherwise.
        function superEnd(text) {
            var plus = text.indexOf('(+)'), star = text.lastIndexOf('(*)');
            return plus > -1 && star > plus ? plus + 3 : -1;
        }

        function paintPower() {
            if (!showsPower) { return; }
            var root = $editor[0];
            var end = powerEnd(root.textContent);
            var split = superEnd(root.textContent);
            var wanted = end > 0 ? root.textContent.slice(0, end) : '';
            var spans = root.querySelectorAll('span.q-power');
            var have = Array.prototype.map.call(spans, function (el) { return el.textContent; }).join('');
            var haveSuper = Array.prototype.map.call(root.querySelectorAll('span.q-superpower'),
                function (el) { return el.textContent; }).join('');
            var wantedSuper = split > 0 ? root.textContent.slice(0, split) : '';
            // Most keystrokes land inside or after the run and leave it
            // right; only rebuild when the run itself, or the (+) within it,
            // moved.
            if (have === wanted && haveSuper === wantedSuper &&
                    (!spans.length || root.textContent.indexOf(have) === 0)) { return; }
            var caret = document.activeElement === root ? caretOffsets() : null;
            Array.prototype.forEach.call(spans, function (el) {
                while (el.firstChild) { el.parentNode.insertBefore(el.firstChild, el); }
                el.parentNode.removeChild(el);
            });
            root.normalize();
            if (end > 0) {
                var pos = 0;
                textNodes().forEach(function (node) {
                    if (pos >= end) { return; }
                    var len = node.length, start = pos;
                    pos += len;
                    var target = node;
                    if (start + len > end) { target.splitText(end - start); }
                    // A node straddling the end of the superpower is cut
                    // there, so each piece gets one class.
                    var pieces = [target];
                    if (split > start && split < Math.min(start + len, end)) {
                        pieces.push(target.splitText(split - start));
                    }
                    pieces.forEach(function (piece, k) {
                        var at = k === 0 ? start : split;
                        var span = document.createElement('span');
                        span.className = split < 0 ? 'q-power'
                            : (at < split ? 'q-power q-superpower' : 'q-power q-power-run');
                        piece.parentNode.insertBefore(span, piece);
                        span.appendChild(piece);
                    });
                });
            }
            if (caret) { restoreCaret(caret); }
        }

        if (showsPower) {
            paintPower();
            $editor.on('input', function (e) {
                // Mid-composition (an IME) the text isn't settled yet.
                if (e.originalEvent && e.originalEvent.isComposing) { return; }
                paintPower();
            });
            $editor.on('compositionend', paintPower);
        }

        $editor.on('input blur', syncDown);
        $editor.on('input blur focus', updatePlaceholder);
        syncDownFns.push(syncDown);

        // Remember the caret/selection inside the editor so actions that move
        // focus away (toolbar buttons, the category-tag tree) can restore it.
        var savedRange = null;
        function saveSelection() {
            var sel = window.getSelection();
            if (sel && sel.rangeCount && $editor[0].contains(sel.anchorNode)) {
                savedRange = sel.getRangeAt(0).cloneRange();
            }
        }
        $editor.on('keyup mouseup blur', saveSelection);

        /* ---------- The special-characters panel ---------- */

        // Built on first use and then reused: several dozen buttons per field
        // is a lot of DOM to create for editors nobody opens it on.
        var $symPanel = null;

        function symGrid(pairs, isLetters) {
            return '<div class="sym-grid">' + pairs.map(function (p) {
                if (isLetters) {
                    return '<a href="#" class="sym-btn" data-lower="' + p[0] +
                        '" data-upper="' + p[1] + '">' + p[0] + '</a>';
                }
                return '<a href="#" class="sym-btn" title="' + p[1] + '">' + p[0] + '</a>';
            }).join('') + '</div>';
        }

        function buildSymbolPanel() {
            $symPanel = $(
                '<div class="rich-editor-symbols">' +
                '  <div class="sym-head">' +
                '    <span class="sym-heading">Special characters</span>' +
                '    <a href="#" class="sym-caps" title="Show the capital letters">Caps</a>' +
                '    <a href="#" class="sym-close" title="Close (Esc)">&times;</a>' +
                '  </div>' +
                '  <div class="sym-label">Letters</div>' + symGrid(SYMBOL_LETTERS, true) +
                '  <div class="sym-label">Currency</div>' + symGrid(SYMBOL_CURRENCY) +
                '  <div class="sym-label">Punctuation and marks</div>' + symGrid(SYMBOL_MARKS) +
                '</div>');
            // Keep the caret: focus must never leave the editor on the way in.
            $symPanel.on('mousedown', function (e) { e.preventDefault(); });
            $symPanel.on('click', '.sym-btn', function (e) {
                e.preventDefault();
                insertSymbol($(this).text());
            });
            $symPanel.on('click', '.sym-caps', function (e) {
                e.preventDefault();
                var caps = !$symPanel.hasClass('sym-uppercase');
                $symPanel.toggleClass('sym-uppercase', caps);
                $(this).toggleClass('active', caps)
                    .attr('title', caps ? 'Show the small letters' : 'Show the capital letters');
                $symPanel.find('.sym-btn[data-lower]').each(function () {
                    $(this).text($(this).attr(caps ? 'data-upper' : 'data-lower'));
                });
            });
            $symPanel.on('click', '.sym-close', function (e) {
                e.preventDefault();
                showSymbolPanel(false);
            });
            symbolHost().append($symPanel);
        }

        // The panel hangs under the toolbar: in the wrapper normally, or in
        // the edit card's shared slot when the toolbar has been moved there.
        function symbolHost() {
            var $parent = $toolbar.parent();
            return ($parent.length && $parent[0] !== $wrapper[0]) ? $parent : $wrapper;
        }

        function showSymbolPanel(on) {
            if (on && !$symPanel) { buildSymbolPanel(); }
            if (!$symPanel) { return; }
            $symPanel.toggle(!!on);
            $toolbar.find('.rich-editor-sym').toggleClass('active', !!on);
            if (on) {
                // Sits directly under the toolbar, whatever height it wrapped to.
                if ($symPanel.parent()[0] !== symbolHost()[0]) { symbolHost().append($symPanel); }
                $symPanel.css('top', ($toolbar.position().top + $toolbar.outerHeight()) + 'px');
                $(document).on('mousedown.qsym' + editorSeq, function (e) {
                    if (!$symPanel[0].contains(e.target) &&
                        !$toolbar.find('.rich-editor-sym')[0].contains(e.target)) {
                        showSymbolPanel(false);
                    }
                });
                $(document).on('keydown.qsym' + editorSeq, function (e) {
                    if (e.key === 'Escape') { showSymbolPanel(false); }
                });
            } else {
                $(document).off('mousedown.qsym' + editorSeq)
                           .off('keydown.qsym' + editorSeq);
            }
        }

        /* ---------- The note menu ---------- */

        // The set's ready-made notes (base.html prints them), so the same
        // instruction is worded the same way across the set. Wording of your
        // own still works: type it, select it, and click Note.
        var $notePanel = null;

        function buildNotePanel() {
            var el = document.getElementById('qems-note-templates');
            var notes = el ? JSON.parse(el.textContent) : [];
            if (!notes.length && !window.QEMS_NOTES_EDITABLE) { return; }
            $notePanel = $('<div class="rich-editor-symbols rich-editor-notes">' +
                '<div class="sym-head"><span class="sym-heading">Notes</span>' +
                '<a href="#" class="sym-close" title="Close (Esc)">&times;</a></div></div>');
            if (window.QEMS_NOTES_EDITABLE) {
                $('<a class="note-edit" target="_blank" rel="noopener">Edit list</a>')
                    .attr('href', '/edit_question_set/' + window.QEMS_QSET_ID + '/#note-templates')
                    .insertBefore($notePanel.find('.sym-close'));
            }
            notes.forEach(function (note) {
                $('<a href="#" class="note-choice"></a>').html(qemsLineToHtml(note))
                    .on('click', function (e) {
                        e.preventDefault();
                        showNotePanel(false);
                        insertNote(note);
                    }).appendTo($notePanel);
            });
            // Keep the caret: it says which question or part the note is for.
            $notePanel.on('mousedown', function (e) { e.preventDefault(); });
            $notePanel.on('click', '.sym-close', function (e) {
                e.preventDefault();
                showNotePanel(false);
            });
        }

        function showNotePanel(on) {
            if (on && !$notePanel) { buildNotePanel(); }
            if (!$notePanel) { return; }
            var events = '.qnote' + editorSeq;
            $(document).off(events);
            if (on) {
                symbolHost().append($notePanel);
                $notePanel.css('top', ($toolbar.position().top + $toolbar.outerHeight()) + 'px');
                $(document).on('mousedown' + events, function (e) {
                    if (!$notePanel[0].contains(e.target) &&
                        !$toolbar.find('.rich-editor-note')[0].contains(e.target)) {
                        showNotePanel(false);
                    }
                });
                $(document).on('keydown' + events, function (e) {
                    if (e.key === 'Escape') { showNotePanel(false); }
                });
            }
            $notePanel.toggle(!!on);
        }

        // Which line of the box the caret is on (0 when it has never been in it).
        function caretLine() {
            var sel = window.getSelection();
            var range = sel && sel.rangeCount && $editor[0].contains(sel.anchorNode)
                ? sel.getRangeAt(0) : savedRange;
            if (!range || !$editor[0].contains(range.startContainer)) { return 0; }
            var mark = document.createTextNode(SEL_START);
            range = range.cloneRange();
            range.collapse(true);
            range.insertNode(mark);
            var before = htmlToQems($editor[0].innerHTML, multiline).split(SEL_START)[0];
            var parent = mark.parentNode;
            parent.removeChild(mark);
            parent.normalize();
            return before.split('\n').length - 1;
        }

        // A note is read before the text it is about, so it goes to the front of
        // the question, or of the bonus part the caret is in, after any number,
        // [10] and notes already there. An answer line's note goes at its end.
        function insertNote(note) {
            var marked = '\\N' + note + '\\N';
            var whole = textarea.id === 'id_questions' || textarea.id === 'unified-bonus-text' ||
                opts.wholeBonus;
            var at = whole ? caretLine() : 0;
            syncDown();
            var lines = String($ta.val() || '').split('\n');
            at = Math.min(at, lines.length - 1);
            if (whole) {
                // Up from an answer line to its question, then to the line
                // that question or part starts on.
                while (at > 0 && ANSWER_LINE.test(lines[at].trim())) { at--; }
                while (at > 0 && lines[at].trim() && !BONUS_PART_LINE.test(lines[at].trim()) &&
                       lines[at - 1].trim() && !ANSWER_LINE.test(lines[at - 1].trim())) { at--; }
            }
            var line = lines[at];
            if (line.indexOf(marked) === -1) {
                if (/_answer$/.test(textarea.id)) {
                    lines[at] = (line.replace(/\s+$/, '') + ' ' + marked).trim();
                } else {
                    var lead = line.match(
                        /^\s*(?:\[\d+[emh]?\]\s*|\d+[emh]?\.\s+|bonus:\s*)?(?:\\N[\s\S]*?\\N\s*)*/i)[0];
                    lines[at] = (lead && !/\s$/.test(lead) ? lead + ' ' : lead) +
                        marked + ' ' + line.slice(lead.length);
                }
                $ta.val(lines.join('\n'));
                resyncUp();
            }
            // Leave the caret just after the note, ready to go on typing.
            $editor.focus();
            var span = $editor.find('.q-note').filter(function () {
                return $(this).text() === $('<div>').html(qemsLineToHtml(note)).text();
            });
            var blocks = $editor[0].childNodes;
            var inLine = span.filter(function () { return blocks[at] && blocks[at].contains(this); });
            span = (inLine.length ? inLine : span)[0];
            if (span) {
                var range = document.createRange();
                // The text after it may be inside a power run's own span.
                var next = textNodes().filter(function (node) {
                    return !span.contains(node) &&
                        (span.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING);
                })[0];
                if (next && /^\s/.test(next.data)) {
                    range.setStart(next, 1);
                } else {
                    range.setStartAfter(span);
                }
                range.collapse(true);
                var sel = window.getSelection();
                sel.removeAllRanges();
                sel.addRange(range);
            }
            saveSelection();
            updatePlaceholder();
            // The box's own copies of the text and the character count follow this.
            $editor.trigger('input');
            updateToolbarState();
        }

        /* ---------- Bonus skeleton (Type Questions) ---------- */

        var BONUS_LEADIN_LINE = 'For 10 points each:';
        // Left blank to type into; whatever is still blank at Submit is filled
        // with INCOMPLETE server-side (fill_incomplete_bonus_parts).
        var BONUS_SKELETON = [BONUS_LEADIN_LINE,
                              '[10] ', 'ANSWER: ',
                              '[10] ', 'ANSWER: ',
                              '[10] ', 'ANSWER: '];

        // Append a blank bonus at the end of the box. The end, rather than the
        // caret: the box holds a run of whole questions, and dropping seven
        // lines into the middle of one would split it in two.
        //
        // Written through the textarea and rebuilt from it (rather than
        // inserted into the editor) so the editor keeps one <div> per line,
        // which is how the category-tag button finds the line the caret is on.
        function insertSkeleton(skeleton) {
            syncDown();
            var text = String($ta.val() || '').replace(/\s+$/, '');
            // A blank line off the last question, the way questions are spaced
            // when they're typed by hand. (The parser ignores blank lines.)
            var lines = (text ? text.split('\n').concat(['']) : [])
                .concat(skeleton);
            $ta.val(lines.join('\n'));
            resyncUp();
            caretAtLineStart(lines.length - skeleton.length);
            updatePlaceholder();
            // The character-count panel listens for this.
            $editor.trigger('input');
        }

        // Put the caret at the front of the skeleton's "For 10 points each:"
        // line, which is where the leadin gets typed -- the first thing you
        // write, and the one line the skeleton can't start for you.
        function caretAtLineStart(index) {
            var lineEl = $editor[0].childNodes[index];
            if (!lineEl) { return; }
            $editor.focus();
            var range = document.createRange();
            range.selectNodeContents(lineEl);
            range.collapse(true);
            var sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
            // resyncUp rebuilt the editor, so the remembered caret points at
            // nodes that are gone; save this one the way a click would.
            $editor.trigger('keyup');
        }

        // Drop a character in at the caret. The caret was saved when focus left
        // the editor for the toolbar, so the character lands where the writer
        // was typing rather than at the end of the field. insertText (rather
        // than a DOM edit) keeps the native undo stack intact, and the
        // character picks up whatever formatting is active there.
        function insertSymbol(ch) {
            $editor.focus();
            var sel = window.getSelection();
            if (!sel) { return; }
            if (!sel.rangeCount || !$editor[0].contains(sel.anchorNode)) {
                var range;
                if (savedRange && $editor[0].contains(savedRange.startContainer)) {
                    range = savedRange;
                } else {
                    range = document.createRange();
                    range.selectNodeContents($editor[0]);
                    range.collapse(false);
                }
                sel.removeAllRanges();
                sel.addRange(range);
            }
            document.execCommand('insertText', false, ch);
            saveSelection();
            syncDown();
            updatePlaceholder();
        }

        // Reflect the formatting at the caret/selection on the toolbar buttons
        // (a button appears "pressed" when its style is active).
        function updateToolbarState() {
            var inPg = !!currentPgTarget();
            var inNote = !!currentNote();
            $toolbar.find('.rich-editor-btn').each(function () {
                var cmd = $(this).attr('data-cmd');
                // None of these is a formatting state: PG auto and the bonus
                // skeleton are one-shot actions, and the symbols button is lit
                // while its panel is open.
                if (cmd === 'pgauto' || cmd === 'symbols' || cmd === 'bonusskel' || cmd === 'skeleton') { return; }
                var active;
                if (cmd === 'pgtarget') {
                    // Pressed while the caret is inside a mark, so it reads as a
                    // toggle: clicking again removes the mark.
                    active = inPg;
                    $(this).attr('title', inPg
                        ? 'Remove this pronunciation-guide mark (or select fewer words to shrink it)'
                        : 'Mark pronunciation-guide target: select the word(s) and their ("...") guide');
                } else if (cmd === 'notpg') {
                    active = inLiteralParens();
                    $(this).attr('title', active
                        ? 'Not a pronunciation guide. Click to make these parentheses a guide again.'
                        : NOT_PG_TITLE);
                } else if (cmd === 'note') {
                    active = inNote;
                    $(this).attr('title', inNote
                        ? 'Note to the moderator or players. Click to unmark it and count it toward length again.'
                        : 'Add a note to the players or moderator, or mark the selected text as one. Notes don\'t count toward length.');
                } else {
                    try { active = document.queryCommandState(cmd); } catch (e) { active = false; }
                    if (cmd === 'bold' && active && currentSpan('q-power') && !inRealBold()) {
                        active = false;
                    }
                }
                $(this).toggleClass('active', active);
            });
        }
        // What you type takes the formatting of the character before the
        // caret, as in Word. A browser instead keeps the side the caret came
        // from: arrive at the end of "xylophone" from inside it and typing is
        // bold and underlined, arrive from the "[" after it and it isn't. So
        // whenever the caret comes to rest at a formatting boundary, it is put
        // at the end of the text before it -- the same place either way. Run
        // before the toolbar update, so the buttons show what typing will do.
        $editor.on('keyup', function (e) {
            if (NAV_KEYS[e.key]) { caretToCharBefore($editor[0]); }
        });
        $editor.on('mouseup focus', function () { caretToCharBefore($editor[0]); });
        $editor.on('keyup mouseup focus', updateToolbarState);

        // Common formatting shortcuts: Ctrl/Cmd + B / I / U. Bold is bold-only.
        $editor.on('keydown', function (e) {
            if (e.ctrlKey || e.metaKey) {
                var k = (e.key || '').toLowerCase();
                var cmd = k === 'b' ? 'bold' : k === 'u' ? 'underline' : k === 'i' ? 'italic' : null;
                if (cmd) {
                    e.preventDefault();
                    document.execCommand(cmd, false, null);
                    syncDown();
                    updateToolbarState();
                }
            }
        });

        // Single-paragraph fields: no line breaks
        if (!multiline) {
            $editor.on('keydown', function (e) {
                if (e.which === 13) { e.preventDefault(); }
            });
        }

        // Normalize pastes to QEMS-supported formatting only, so what you
        // see is exactly what will be saved
        $editor.on('paste', function (e) {
            var cd = e.originalEvent.clipboardData || window.clipboardData;
            if (!cd) { return; }
            e.preventDefault();
            var html = cd.getData('text/html');
            var qems;
            if (html && window.QemsMarkup.isRichHtml(html)) {
                qems = window.QemsMarkup.htmlToQems(html);
            } else {
                // Plain text may already contain QEMS markup — render it
                qems = cd.getData('text/plain') || '';
            }
            qems = qems.replace(/\u00a0/g, ' ');
            // Styling-not-emphasis bold from the source (a bolded power
            // section, a wrapper that bolds everything) is dropped — see
            // cleanPastedQems. Only for pastes; the editor's own content
            // never passes through here.
            qems = window.QemsMarkup.cleanPastedQems(qems);
            var insert;
            if (multiline) {
                qems = tidyMultiline(qems).replace(/\s+$/, '');
                // <br> separators rather than nested <div>s when inserting
                // mid-line
                insert = qems.split('\n').map(qemsLineToHtml).join('<br>');
            } else {
                insert = qemsLineToHtml(qems.replace(/\s+/g, ' '));
            }
            document.execCommand('insertHTML', false, insert);
            syncDown();
        });

        // Other features (Paste Full Tossup dialog, unified bonus editor)
        // write to the textarea and trigger change — reflect that here
        $ta.on('change', resyncUp);
        resyncFns.push(resyncUp);

        // Keep the user's selection when clicking toolbar buttons
        $toolbar.on('mousedown', 'a', function (e) { e.preventDefault(); });
        $toolbar.on('click', 'a', function (e) {
            e.preventDefault();
            var cmd = $(this).attr('data-cmd');
            if (cmd === 'plaintext') {
                // In the edit card, Raw is the whole question's raw markup:
                // the answer line flips with the stem, rather than the
                // switch acting only on whichever field had the toolbar.
                var on = !plainMode;
                if ($wrapper.hasClass('rich-editor-shared')) {
                    $wrapper.closest('.qedit-card').find('.rich-editor-wrapper.rich-editor-shared')
                        .not($wrapper).each(function () {
                            var set = $(this).data('reSetPlain');
                            if (set) { set(on, true); }
                        });
                }
                setPlainMode(on);
                return;
            }
            if (cmd === 'qbfreq') {
                if (window.QemsQbreader && window.QemsQbreader.lookupInto) {
                    window.QemsQbreader.lookupInto($wrapper);
                }
                return;
            }
            // The formatting buttons act on the rich editor; ignore them while
            // the raw textarea is showing.
            if (plainMode) { return; }
            if (cmd === 'symbols') {
                showSymbolPanel(!$symPanel || !$symPanel.is(':visible'));
                return;
            }
            if (cmd === 'bonusskel') {
                insertSkeleton(BONUS_SKELETON);
                return;
            }
            if (cmd === 'skeleton') {
                insertSkeleton(String($(this).attr('data-text')).split('\n'));
                return;
            }
            // With nothing selected to mark and no note to unmark, Note offers
            // the set's own.
            if (cmd === 'note' && !selectionHtml() && !currentNote()) {
                showNotePanel(!$notePanel || !$notePanel.is(':visible'));
                return;
            }
            $editor.focus();
            if (cmd === 'pgtarget') {
                wrapPgTarget();
            } else if (cmd === 'notpg') {
                editMarkup(window.QemsMarkup.applyNotPgButton);
            } else if (cmd === 'pgauto') {
                autoMarkPgTargets();
            } else if (cmd === 'note') {
                toggleNote();
            } else {
                cmd.split(',').forEach(function (c) {
                    document.execCommand(c, false, null);
                });
            }
            syncDown();
            updateToolbarState();
        });

        if (textarea.id) {
            registry[textarea.id] = {
                root: $editor[0], syncDown: syncDown, resyncUp: resyncUp,
                multiline: multiline,
                getSavedRange: function () { return savedRange; }
            };
        }
    }

    /* ---------- Category tag insertion (Type Questions page) ---------- */

    // The parser's own line shapes (packet_parser.py: ansregex,
    // bpart_regex), which are what decide where one question ends.
    var ANSWER_LINE = /^a..?wers?:/i;
    var BONUS_PART_LINE = /^\[\d+[emh]?\]/i;

    // Group a run of typed questions into blocks of line indexes. An ANSWER
    // line closes a question -- unless the next line is another [10] part, in
    // which case the same bonus is still going. That is the whole difference
    // between a tossup (one answer line) and a bonus (three), and it is why a
    // bonus's category tag belongs on the last of them.
    function questionBlocks(lines) {
        var blocks = [], current = null, closed = true, i, line;
        for (i = 0; i < lines.length; i++) {
            line = (lines[i] || '').trim();
            if (!line) { continue; }
            if (closed && !BONUS_PART_LINE.test(line)) {
                current = {start: i, lastAnswer: -1};
                blocks.push(current);
            }
            closed = false;
            if (ANSWER_LINE.test(line)) {
                current.lastAnswer = i;
                closed = true;   // reopened above if the next line is a [10] part
            }
        }
        return blocks;
    }

    // Where a category tag belongs in a run of typed questions: at the end of
    // the last answer line of the question the caret is in -- the only answer
    // line of a tossup, the third part's for a bonus. A caret between questions
    // (or past the end) belongs to the question above, which is the one just
    // typed. Returns -1 when no question around the caret has an answer line
    // yet, and the caller drops the tag at the caret instead.
    function answerLineFor(lines, cursorLine) {
        var blocks = questionBlocks(lines);
        if (!blocks.length) { return -1; }
        // The last question that starts at or above the caret is the one the
        // caret is in (or, in the gap between two, the one just finished).
        var chosen = blocks[0], i;
        for (i = 0; i < blocks.length && cursorLine >= blocks[i].start; i++) {
            chosen = blocks[i];
        }
        // A question still being typed has no answer line to hang the tag on;
        // fall back to the nearest complete question above it.
        if (chosen.lastAnswer < 0) {
            for (i = blocks.indexOf(chosen) - 1; i >= 0; i--) {
                if (blocks[i].lastAnswer >= 0) { return blocks[i].lastAnswer; }
            }
            return -1;
        }
        return chosen.lastAnswer;
    }

    // Put the tag on that line, replacing whatever category was there before:
    // clicking a second category means you changed your mind, not that the
    // question has two.
    function placeTagOnLine(line, tag) {
        var existing = /\{[^{}]*\}\s*$/;
        if (existing.test(line)) { return line.replace(existing, tag); }
        return line.replace(/\s+$/, '') + ' ' + tag;
    }

    // Which line of the editor the caret sits on. Multiline editors keep one
    // <div> per line, so the caret's line is the index of the line element it
    // is inside.
    function caretLineIndex(editor, range) {
        if (!range || !editor.contains(range.startContainer)) { return -1; }
        var node = range.startContainer;
        while (node && node.parentNode !== editor) { node = node.parentNode; }
        if (!node) { return -1; }
        var idx = Array.prototype.indexOf.call(editor.childNodes, node);
        return idx < 0 ? -1 : idx;
    }

    // Insert a category tag in the rich editor for the given textarea id.
    // Returns false if no such editor exists (the caller falls back to
    // plain-textarea handling). Uses the caret saved before focus moved to the
    // tag button, and inserts via execCommand so the native undo stack stays
    // intact (direct DOM edits broke undo and ignored the caret).
    function insertCategoryTag(textareaId, tag) {
        var reg = registry[textareaId];
        if (!reg) { return false; }
        var editor = reg.root;
        editor.focus();

        var sel = window.getSelection();
        var range = reg.getSavedRange && reg.getSavedRange();

        // A run of typed questions: the tag goes at the end of the relevant
        // answer line rather than at the caret, which is usually still in the
        // stem the writer was reading.
        var $ta = $('#' + textareaId);
        if (reg.multiline && $ta.length) {
            reg.syncDown();
            var lines = String($ta.val() || '').split('\n');
            var cursorLine = caretLineIndex(editor, range);
            if (cursorLine < 0) { cursorLine = lines.length - 1; }
            var target = answerLineFor(lines, cursorLine);
            if (target >= 0) {
                lines[target] = placeTagOnLine(lines[target], tag);
                $ta.val(lines.join('\n'));
                reg.resyncUp();
                // Leave the caret at the end of the line the tag went on, so
                // the writer can see where it landed.
                var lineEl = editor.childNodes[target];
                if (lineEl) {
                    var r = document.createRange();
                    r.selectNodeContents(lineEl);
                    r.collapse(false);
                    sel.removeAllRanges();
                    sel.addRange(r);
                    // resyncUp rebuilt the editor, so the remembered caret
                    // points at nodes that no longer exist. Save the new one
                    // the same way a click does, or the next tag would find no
                    // caret and fall back to the last question in the box.
                    $(editor).trigger('keyup');
                }
                return true;
            }
        }

        if (range && editor.contains(range.startContainer)) {
            sel.removeAllRanges();
            sel.addRange(range);
        } else {
            // No remembered caret — drop the tag at the very end.
            range = document.createRange();
            range.selectNodeContents(editor);
            range.collapse(false);
            sel.removeAllRanges();
            sel.addRange(range);
        }

        // The tag must be plain text, so turn off any inline formatting active
        // at the caret before inserting (otherwise the tag inherits e.g. the
        // underline of the answer it follows).
        ['bold', 'italic', 'underline', 'subscript', 'superscript'].forEach(function (cmd) {
            try {
                if (document.queryCommandState(cmd)) { document.execCommand(cmd, false, null); }
            } catch (e) { /* command unsupported */ }
        });
        document.execCommand('insertText', false, ' ' + tag);
        reg.syncDown();
        return true;
    }

    /* ---------- One toolbar for the edit card ---------- */

    // The edit pages put every field of a question in one card with one
    // toolbar across its top. Each field still has its own toolbar -- its
    // buttons act on that field, its Raw switch flips that field -- so the
    // card moves them all into its slot and shows the one for the field the
    // writer is in; that field carries a rule down its left edge.
    var shareToolbarFns = [];

    function shareToolbars() {
        $('.qedit-card').each(function () {
            var $card = $(this);
            var $slot = $card.find('.qedit-toolbar-slot').first();
            if (!$slot.length) { return; }
            var $wrappers = $card.find('.rich-editor-wrapper').filter(function () {
                return !!$(this).data('reToolbar');
            });
            if (!$wrappers.length) { return; }

            function activate($w) {
                $slot.children('.rich-editor-toolbar').hide();
                $w.data('reToolbar').css('display', '');
                $wrappers.removeClass('is-active');
                $w.addClass('is-active');
            }

            $wrappers.each(function () {
                var $w = $(this);
                $slot.append($w.data('reToolbar'));
                $w.addClass('rich-editor-shared');
                $w.on('focusin', function () { activate($w); });
                // In Raw mode the field being typed in is the textarea, which
                // sits beside the wrapper rather than in it.
                $w.data('reAnchor').on('focusin', function () { activate($w); });
            });

            // Keep the toolbar on a field that can be seen: the one in use if
            // it still is, otherwise the first showing (the unified bonus box
            // and the per-part fields take turns).
            function pickVisible() {
                var $cur = $wrappers.filter('.is-active');
                if (!$cur.length || !$cur.is(':visible')) {
                    $cur = $wrappers.filter(':visible').first();
                }
                if (!$cur.length) { $cur = $wrappers.first(); }
                activate($cur);
                // With one field showing (the one-box tossup, the unified
                // bonus) there is nothing to tell apart, so no edge rule.
                $card.toggleClass('qedit-several', $wrappers.filter(':visible').length > 1);
            }
            pickVisible();
            shareToolbarFns.push(pickVisible);
        });
    }

    window.QemsRichEditor = {
        get: function (textareaId) { return registry[textareaId] || null; },
        // Re-point the edit card's toolbar after something changed which
        // fields are showing (the Edit tab, the unified-bonus toggle).
        refreshSharedToolbars: function () {
            shareToolbarFns.forEach(function (fn) { fn(); });
        },
        // Write every editor through to the field behind it. What "unchanged"
        // means on an edit page is what the page would save right now, and
        // that is only knowable once every editor has had its say.
        syncAllDown: function () {
            syncDownFns.forEach(function (fn) {
                try { fn(); } catch (e) { /* one bad field must not stop the rest */ }
            });
        },
        insertCategoryTag: insertCategoryTag,
        // Shared with the plain-textarea fallback on the Type Questions page,
        // so both agree on where a category tag belongs.
        answerLineFor: answerLineFor,
        placeTagOnLine: placeTagOnLine,
        // Enhance a field the page built after load (a structured answer row
        // added by its + button).
        enhanceField: function (field, opts) {
            opts = opts || {};
            enhance(field, !!opts.multiline, opts);
        },
        // QEMS markup -> display HTML, for anything that shows a line rather
        // than edits it (the structured answer's live "Reads as").
        markupToHtml: qemsLineToHtml
    };

    /* ---------- Wire up the pages ---------- */

    // Add-tossup / add-bonus and edit-tossup / edit-bonus pages: per-field
    // editors, all of which take line breaks. Writing a question is the same
    // job as reflowing one -- you paste a draft, you break a clue apart to look
    // at it -- so Enter works the same way on both.
    var $qForm = $('#add-tossups, #add-bonuses, #edit-tossup, #edit-bonus').first();

    /* The edit-tossup page's one box: the question and its ANSWER: line
       together, as the bonus page's unified editor has them. The two real
       fields stay in the form -- they are what posts, and what the character
       count and the All Power check read -- hidden, and kept in step with the
       box on every change rather than only on submit. Anything that writes to
       a field (a style-check Fix, the paste dialog) fires change on it, and the
       box is rebuilt from the fields. */
    var $unifyTossup = $qForm.find('[data-unify-tossup]').first();
    if ($unifyTossup.length) {
        var $tuText = $('#id_tossup_text'), $tuAnswer = $('#id_tossup_answer');
        var ANSWER_LINE_RE = /^\s*answer:\s*/i;

        var joinTossup = function () {
            var text = String($tuText.val() || '').trim();
            var answer = String($tuAnswer.val() || '').trim();
            return text + '\nANSWER: ' + answer;
        };
        // The last line that starts ANSWER: is the answer; everything above it
        // is the question. With no such line the whole box is the question and
        // the answer is empty, which the save then reports.
        var splitTossup = function () {
            var lines = String($unified.val() || '').split('\n');
            var at = -1;
            for (var i = lines.length - 1; i >= 0; i--) {
                if (ANSWER_LINE_RE.test(lines[i])) { at = i; break; }
            }
            var text = at < 0 ? lines : lines.slice(0, at);
            var answer = at < 0 ? '' : [lines[at].replace(ANSWER_LINE_RE, '')]
                .concat(lines.slice(at + 1)).join(' ');
            $tuText.val(text.join('\n').trim());
            $tuAnswer.val(answer.trim());
        };

        var $unified = $('<textarea id="unified-tossup-text" rows="6" class="unified-editor-textarea"></textarea>')
            .val(joinTossup());
        $unifyTossup.before($('<div class="qedit-field"></div>').append($unified)).hide();
        // Hidden and required would stop the form submitting without a word.
        $tuText.add($tuAnswer).removeAttr('required');

        enhance($unified[0], true, {onSync: splitTossup});
        // Raw mode types straight into the box's textarea.
        $unified.on('input', splitTossup);
        $tuText.add($tuAnswer).on('change', function () {
            $unified.val(joinTossup()).trigger('change');
        });
        $qForm.on('submit', function () {
            var reg = registry['unified-tossup-text'];
            if (reg) { reg.syncDown(); }
            splitTossup();
        });
        window.qemsRefreshTossupUnified = function () {
            $unified.val(joinTossup()).trigger('change');
            return $unified;
        };
    }

    $qForm.find(FIELD_SELECTOR).each(function () {
        // Fields folded into the one-box tossup are edited through it.
        if ($unifyTossup.length && $unifyTossup[0].contains(this)) { return; }
        enhance(this, true);
    });

    // Structured answer lines: every text field is rich, so a writer sees the
    // answer as it prints rather than the underscores that produce it. The
    // primary answer earns the full toolbar (it is the same field the plain
    // editor gives one to); the rows are compact.
    $('.structured-answer').each(function () {
        var $block = $(this);
        $block.find('.sa-primary-input').each(function () {
            enhance(this, false, {editorClass: 'rich-editor-short'});
        });
        $block.find('.sa-text, .sa-instruction').each(function () {
            enhance(this, false, {compact: true});
        });
    });

    // Type Questions page: one big line-oriented box
    $('#id_questions').each(function () {
        enhance(this, true);
    });

    // A lightning round, related pair or single-part bonus is one box: its
    // title, leadin, numbers and ANSWER: lines are typed text the save reads.
    $('#id_special_text').each(function () {
        var kind = this.getAttribute('data-kind');
        enhance(this, true, {wholeBonus: true, showsPower: kind === 'related',
                             editorClass: 'rich-editor-multiline'});
        if (kind !== 'lightning') { return; }
        // The first two lines are the title and the leadin; say so while they
        // are empty. An attribute the stylesheet draws, never part of the text.
        var editor = registry.id_special_text && $(this).closest('form').find('.rich-editor')[0];
        if (!editor) { return; }
        var mark = function () {
            $.each(editor.children, function (i) {
                var hint = i < 2 && !$.trim(this.textContent) ? ['Title', 'Leadin'][i] : '';
                if (hint) { this.setAttribute('data-hint', hint); }
                else { this.removeAttribute('data-hint'); }
            });
        };
        $(editor).on('input', mark);
        mark();
    });

    // The unified bonus editor is a whole-bonus rich-text box (multiline).
    // paste_convert.js populates its value and shows it before this runs.
    $('#unified-bonus-text').each(function () {
        enhance(this, true);
    });

    // Switching back from the unified bonus editor rewrites the individual
    // textareas without firing change — resync after its handler runs
    $('#toggle-unified-editor').on('click', function () {
        setTimeout(function () {
            resyncFns.forEach(function (fn) { fn(); });
            window.QemsRichEditor.refreshSharedToolbars();
        }, 0);
    });

    shareToolbars();
    // The fields were kept hidden until now (see base.html) so the raw
    // textarea never shows before the rich editor replaces it.
    document.documentElement.classList.remove('qx-rich-pending');
});
