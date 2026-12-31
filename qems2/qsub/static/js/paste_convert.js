/**
 * paste_convert.js — Word/rich-text paste conversion to QEMS markup,
 * unified bonus editor, and paste-full-tossup dialog.
 */
$(function () {

    // ========================================================================
    // 1. Word Paste Converter
    // ========================================================================

    /**
     * Convert an HTML string (from clipboard) into QEMS markup plain text.
     * Rules:
     *   bold + underline → _text_
     *   underline only   → __text__
     *   italic            → ~text~
     *   superscript       → \Stext\S
     *   subscript         → \stext\s
     *   everything else   → plain text
     */
    function htmlToQemsMarkup(html) {
        var doc = new DOMParser().parseFromString(html, 'text/html');
        mergeNestedFormatting(doc.body);
        // Inter-paragraph whitespace in the source HTML otherwise leaves
        // stray spaces at line edges
        return walkNode(doc.body)
            .replace(/[ \t]+\n/g, '\n')
            .replace(/\n[ \t]+/g, '\n');
    }

    /**
     * Clean QEMS markup that came from a PASTE (never from the editor's own
     * round-trip — \B a writer typed stays).
     *
     * Two kinds of pasted bold are styling rather than emphasis, and kept
     * bolding "a lot of text by default":
     *
     * 1. A bold run that ends at a power mark — qbreader and QEMS's own
     *    displays bold the pre-power text, but here power formatting is
     *    derived from the (*) / (+) mark itself, so the pasted bold would
     *    only duplicate it (and trip the hand-bolded-power warning).
     * 2. Bold covering essentially the whole paste — a source whose wrapper
     *    styles everything bold (sites using <strong> for styling, themes,
     *    export wrappers). Nobody bolds an entire question on purpose.
     *    Short pastes are left alone: a single bold word was likely copied
     *    for its boldness.
     */
    function cleanPastedQems(qems) {
        if (!qems) { return qems; }
        // 1. Bold ending in a power mark: unwrap, the mark carries the power.
        qems = qems.replace(/\\B([\s\S]*?\((?:\*|\+)\)\s*)\\B/g, '$1');
        // 2. Wrapper bold: measure how much of the text sits inside \B pairs.
        var boldLen = 0;
        qems.replace(/\\B([\s\S]*?)\\B/g, function (all, inner) {
            boldLen += inner.replace(/\s+/g, '').length;
            return all;
        });
        var totalLen = qems.replace(/\\B/g, '').replace(/\s+/g, '').length;
        if (totalLen >= 40 && boldLen >= 0.9 * totalLen) {
            qems = qems.replace(/\\B([\s\S]*?)\\B/g, '$1');
        }
        return qems;
    }

    /**
     * Collapse <b><u>text</u></b> / <u><b>text</b></u> pairs into a single
     * element carrying both styles, so walkNode sees bold+underline together
     * and emits _text_ rather than underline-only __text__. (Google Docs puts
     * both styles on one span, but Word and execCommand nest the tags.)
     */
    function mergeNestedFormatting(root) {
        var pairs = root.querySelectorAll('b > u, strong > u, u > b, u > strong');
        Array.prototype.forEach.call(pairs, function (inner) {
            var outer = inner.parentNode;
            // Only merge when the inner tag is the outer tag's sole content
            for (var n = outer.firstChild; n; n = n.nextSibling) {
                if (n === inner) continue;
                if (n.nodeType === Node.TEXT_NODE && !n.textContent.trim()) continue;
                return;
            }
            var span = outer.ownerDocument.createElement('span');
            span.setAttribute('style', 'font-weight:bold;text-decoration:underline');
            while (inner.firstChild) {
                span.appendChild(inner.firstChild);
            }
            outer.parentNode.replaceChild(span, outer);
        });
    }

    /**
     * Wrap text in a QEMS markup marker. Markup is line-scoped, so when the
     * content spans line breaks (Word's clipboard HTML can nest paragraph
     * breaks inside formatting tags) each line is wrapped separately —
     * otherwise the pair splits across lines and parses as stray markers.
     * Leading/trailing whitespace stays outside the markers.
     */
    function wrapInlineMarkup(text, marker) {
        return text.split('\n').map(function (segment) {
            var m = segment.match(/^(\s*)([\s\S]*?)(\s*)$/);
            if (!m[2]) { return segment; }
            // Already wrapped in this marker (a bold run nested in a bold
            // wrapper): wrapping again would nest the pair, which renders as
            // literal markers.
            if (m[2].length > 2 * marker.length &&
                m[2].slice(0, marker.length) === marker &&
                m[2].slice(-marker.length) === marker &&
                m[2].slice(marker.length, -marker.length).indexOf(marker) === -1) {
                return segment;
            }
            return m[1] + marker + m[2] + marker + m[3];
        }).join('\n');
    }

    /**
     * The value of CSS property `prop` in an inline style string, or '' if it
     * isn't set. Matches only a real declaration of that exact property — the
     * property name must start the string or follow a ';' or whitespace — so
     * `cssValue(style, 'font-weight')` does NOT match Word's
     * `mso-bidi-font-weight` (preceded by '-'). Returns the last declaration
     * when a property is repeated (later wins, as in CSS). `style` is assumed
     * lowercased already.
     */
    function cssValue(style, prop) {
        var re = new RegExp('(?:^|;|\\s)' + prop + '\\s*:\\s*([^;]*)', 'g');
        var m, val = '';
        while ((m = re.exec(style)) !== null) { val = m[1].trim(); }
        return val;
    }

    function walkNode(node) {
        if (node.nodeType === Node.TEXT_NODE) {
            // Newlines/tabs inside text nodes are source formatting (Word
            // pretty-prints its clipboard HTML with hard wraps mid-paragraph);
            // real line breaks only come from block elements and <br>
            return node.textContent.replace(/[\r\n\t]+/g, ' ');
        }
        if (node.nodeType !== Node.ELEMENT_NODE) {
            return '';
        }

        // Recurse into children first
        var inner = '';
        for (var i = 0; i < node.childNodes.length; i++) {
            inner += walkNode(node.childNodes[i]);
        }

        // Determine formatting from tag name and inline styles
        var tag = node.tagName.toLowerCase();

        // Empty formatting stubs (left behind by contenteditable edits)
        // would otherwise emit stray markup like '____'
        if (!inner && !/^(p|div|br|li|tr|h[1-6])$/.test(tag)) {
            return '';
        }

        var style = (node.getAttribute('style') || '').toLowerCase();
        // Read the real CSS property value, NOT a substring of the style string:
        // Word emits complex-script attributes like `mso-bidi-font-weight:bold`
        // on runs that are visually normal weight, and a substring test for
        // "font-weight" + "bold" would match those and bold the text falsely.
        var fontWeight = cssValue(style, 'font-weight');
        // An explicit inline font-weight wins over the tag name. Google Docs
        // wraps its whole clipboard in <b style="font-weight:normal"
        // id="docs-internal-guid-..."> -- a <b> that is not bold -- and
        // trusting the tag bolded entire pasted bonuses. Real bold from Docs
        // is a <span style="font-weight:700">, which still reads as bold.
        var isBold = fontWeight
            ? (fontWeight === 'bold' || fontWeight === 'bolder' ||
               (/^\d{3}$/.test(fontWeight) && parseInt(fontWeight, 10) >= 700))
            : (tag === 'b' || tag === 'strong');
        var textDecoration = cssValue(style, 'text-decoration') + ' ' +
                             cssValue(style, 'text-decoration-line');
        var isUnderline = (tag === 'u' || textDecoration.indexOf('underline') !== -1);
        var fontStyle = cssValue(style, 'font-style');
        var isItalic = (tag === 'i' || tag === 'em' ||
                        fontStyle.indexOf('italic') !== -1 ||
                        fontStyle.indexOf('oblique') !== -1);
        var isSup = (tag === 'sup');
        var isSub = (tag === 'sub');
        // Pronunciation-guide target span written by the rich editor
        // (<span class="pg-target">) round-trips back to \Pword\P markup.
        var isPgTarget = (tag === 'span' &&
                          /\bpg-target\b/.test(node.getAttribute('class') || ''));
        // Likewise <span class="q-note"> -> \Ntext\N. The note looks italic
        // through CSS rather than an <em> tag, precisely so that round-tripping
        // it doesn't add a pair of tildes inside the note on every save.
        var isNote = (tag === 'span' &&
                      /\bq-note\b/.test(node.getAttribute('class') || ''));

        // A literal parenthesis (one that is not a pronunciation guide's)
        // shows in the rich editor without its backslash; put it back.
        // Anything typed against it can end up inside the span, so only the
        // parenthesis the span was made for is escaped.
        if (tag === 'span' && /\bq-paren\b/.test(node.getAttribute('class') || '')) {
            var paren = inner.indexOf(node.getAttribute('data-paren') || '(');
            if (paren !== -1 && inner.charAt(paren - 1) !== '\\') {
                inner = inner.slice(0, paren) + '\\' + inner.slice(paren);
            }
        }

        // Apply QEMS markup wrappers
        if (isBold && isUnderline) {
            inner = wrapInlineMarkup(inner, '_');
        } else if (isUnderline) {
            inner = wrapInlineMarkup(inner, '__');
        } else if (isBold) {
            // Bold only -> \Btext\B (mirrors \S/\s for sup/sub)
            inner = wrapInlineMarkup(inner, '\\B');
        }
        if (isItalic) {
            inner = wrapInlineMarkup(inner, '~');
        }
        if (isSup) {
            inner = wrapInlineMarkup(inner, '\\S');
        }
        if (isSub) {
            inner = wrapInlineMarkup(inner, '\\s');
        }
        if (isPgTarget) {
            inner = wrapInlineMarkup(inner, '\\P');
        }
        if (isNote) {
            inner = wrapInlineMarkup(inner, '\\N');
        }

        // Block-level elements get a newline after them
        if (/^(p|div|br|li|tr|h[1-6])$/.test(tag)) {
            if (tag === 'br') {
                inner = '\n';
            } else {
                // Skip empty paragraphs (Word uses <p>&nbsp;</p> for blank lines)
                var trimmed = inner.replace(/[\u00a0\s]/g, '');
                if (!trimmed) {
                    inner = '\n';
                } else {
                    inner = inner + '\n';
                }
                // A block directly after inline content also breaks the line
                // before it (contenteditable leaves the first line bare:
                // "first<div>second</div>")
                var prev = node.previousSibling;
                var prevIsBreak = prev && prev.nodeType === Node.ELEMENT_NODE &&
                    /^(p|div|br|li|tr|h[1-6])$/i.test(prev.tagName);
                var prevHasContent = prev && (prev.nodeType !== Node.TEXT_NODE || prev.textContent.trim());
                if (prev && !prevIsBreak && prevHasContent) {
                    inner = '\n' + inner;
                }
            }
        }

        return inner;
    }

    /**
     * How many words a pronunciation guide covers, guessed from its whitespace:
     * one respelled chunk per spoken word, so ("zhahn-pohl SAR-truh") covers the
     * two words of "Jean-Paul Sartre".
     */
    function guideWordCount(inner) {
        var s = (inner || '').trim().replace(/^["“”'’]+|["“”'’]+$/g, '').trim();
        return s ? s.split(/\s+/).length : 0;
    }

    /**
     * True if the text in front of a guide ends with a closing \P. Closing
     * markup may sit between the marked word and its guide — a target inside
     * italics reads ~Death of the \PDauphin\P~ ("DOFF-in") — so trailing
     * italic/underline characters and \S \s \B tokens are stepped over first.
     * Mirrors style_checker.ends_with_pg_target on the server.
     */
    function endsWithPgTarget(head) {
        var s = (head || '').replace(/\s+$/, '');
        while (s) {
            if (/\\P$/.test(s)) { return true; }
            if (/[_~]$/.test(s)) { s = s.slice(0, -1).replace(/\s+$/, ''); }
            else if (/\\[SsB]$/.test(s)) { s = s.slice(0, -2).replace(/\s+$/, ''); }
            else { return false; }
        }
        return false;
    }

    /**
     * True when this set only reads a parenthetical as a pronunciation guide if
     * it carries quotation marks (QuestionSet.guides_require_quotes, published
     * by base.html). Defaults to false, QEMS's long-standing behaviour.
     */
    function guidesRequireQuotes() {
        return !!window.QEMS_GUIDES_REQUIRE_QUOTES;
    }

    /**
     * True if `inner` — the text between a pair of parens — reads as a
     * pronunciation guide. Power marks are never guides; under the set option
     * neither is an aside with no quotation marks in it. Only double quotes
     * count: an apostrophe belongs to ordinary prose.
     * Mirrors utils.parenthetical_has_quotes on the server.
     */
    function parenIsGuide(inner) {
        if (inner === '*' || inner === '+') { return false; }
        if (!guidesRequireQuotes()) { return true; }
        return /["“”]/.test(inner || '');
    }

    /**
     * Wrap the word(s) before each unmarked pronunciation guide in \P...\P,
     * guessing how many words each guide covers from its word count. Guides are
     * walked right-to-left so earlier match offsets stay valid. Power marks
     * (*) and (+) and escaped parens are not guides.
     * Mirrors style_checker.mark_pg_target on the server.
     * Returns {text, changed}.
     */
    function autoMarkPgTargets(text) {
        var re = /\(([^()]*)\)/g, m, guides = [];
        while ((m = re.exec(text)) !== null) {
            if (m.index > 0 && text.charAt(m.index - 1) === '\\') { continue; }
            if (!parenIsGuide(m[1])) { continue; }
            guides.push(m);
        }
        var out = text, changed = 0;
        for (var i = guides.length - 1; i >= 0; i--) {
            var marked = markGuideAt(out, guides[i].index);
            if (marked !== out) { out = marked; changed++; }
        }
        return {text: out, changed: changed};
    }

    /**
     * Mark the word(s) in front of the guide whose "(" is at `at`, guessing how
     * many from the guide's word count. Returns `text` unchanged when it is
     * already marked or there aren't enough words.
     * Mirrors style_checker.mark_pg_target on the server.
     */
    function markGuideAt(text, at) {
        var close = text.indexOf(')', at);
        if (close === -1) { return text; }
        var n = guideWordCount(text.slice(at + 1, close));
        if (!n) { return text; }
        var head = text.slice(0, at), tail = text.slice(at);
        var trimmed = head.replace(/\s+$/, '');
        var trailing = head.slice(trimmed.length);
        if (endsWithPgTarget(trimmed)) { return text; }  // already marked
        var words = trimmed.split(' ');
        if (words.length < n) { return text; }
        var target = words.slice(words.length - n).join(' ');
        if (!target.trim() || target.indexOf('\\P') !== -1) { return text; }
        var rest = words.slice(0, words.length - n).join(' ');
        return (rest ? rest + ' ' : '') + '\\P' + target + '\\P' + trailing + tail;
    }

    // Offsets of the unescaped \P markers, paired open/close.
    function pgPairs(text) {
        var re = /\\P/g, m, marks = [], pairs = [];
        while ((m = re.exec(text)) !== null) {
            if (m.index > 0 && text.charAt(m.index - 1) === '\\') { continue; }
            marks.push(m.index);
        }
        for (var i = 0; i + 1 < marks.length; i += 2) { pairs.push([marks[i], marks[i + 1]]); }
        return pairs;
    }

    // Every parenthetical that could be a guide, as {start, end} (end exclusive).
    // The PG button is the writer saying "this is a guide", so the set's
    // quotes rule doesn't apply here; power marks and empty parens never are.
    function guideSpans(text) {
        var re = /\(([^()]*)\)/g, m, out = [];
        while ((m = re.exec(text)) !== null) {
            if (m.index > 0 && text.charAt(m.index - 1) === '\\') { continue; }
            if (isPowerMark(m[1]) || !m[1].trim()) { continue; }
            out.push({start: m.index, end: m.index + m[0].length});
        }
        return out;
    }

    // A letter of a word (not markup: _ and ~ are QEMS formatting).
    var PG_WORD_CHAR = /[\p{L}\p{N}'’\-]/u;

    function countToken(s, tok) { return s.split(tok).length - 1; }

    // Pull [ts, te) in to the word(s) themselves: no edge whitespace, no
    // trailing ",;:!?" (or a sentence's "." -- an initial's "G." keeps its
    // dot), and no formatting marker whose partner lies outside the range,
    // so the mark nests inside ~italics~ rather than across them.
    function trimPgTerm(text, ts, te) {
        for (var guard = 0; guard < 200 && te > ts; guard++) {
            var region = text.slice(ts, te);
            var m;
            if (/^\s/.test(region)) { ts++; continue; }
            if (/\s$/.test(region)) { te--; continue; }
            if (/^[,;:]/.test(region)) { ts++; continue; }
            if (/[,;:!?]$/.test(region)) { te--; continue; }
            if ((m = /\((?:\*|\+)\)$/.exec(region))) { te -= m[0].length; continue; }
            if (/\.$/.test(region) && !/(^|[^\p{L}])\p{Lu}\.$/u.test(region)) { te--; continue; }
            if ((m = /(\\[SsBN]|[~_])$/.exec(region)) && text.charAt(te - m[1].length - 1) !== '\\' &&
                    countToken(region, m[1]) % 2) { te -= m[1].length; continue; }
            if ((m = /^(\\[SsBN]|[~_])/.exec(region)) && countToken(region, m[1]) % 2) {
                ts += m[1].length; continue;
            }
            break;
        }
        return [ts, te];
    }

    // Grow a range that starts or ends inside a word out to the whole word.
    function snapToWords(text, ts, te) {
        if (te <= ts) { return [ts, te]; }
        while (ts > 0 && PG_WORD_CHAR.test(text.charAt(ts - 1))) { ts--; }
        while (te < text.length && PG_WORD_CHAR.test(text.charAt(te))) { te++; }
        return [ts, te];
    }

    function wrapRange(text, ts, te) {
        return text.slice(0, ts) + '\\P' + text.slice(ts, te) + '\\P' + text.slice(te);
    }

    /**
     * What the PG button does, worked out on the markup. [s, e) is the
     * selection (s === e for a bare caret). Returns the new markup.
     *
     *  - Caret inside a mark: the mark comes off (PG is a toggle).
     *  - Caret inside a guide: its word(s) are marked, guessed from the guide.
     *  - Any marks the selection touches are lifted first, so re-marking or
     *    narrowing a mark never nests or leaves half a pair behind.
     *  - A selection reaching into a guide covers the whole guide.
     *  - Each guide in the selection marks the word(s) selected in front of it,
     *    or -- with only the guide selected -- the word(s) its respelling covers.
     *  - No guide: the selected word(s) are marked.
     * Punctuation, spaces and half-selected words at the edges are tidied
     * either way, so a sloppy selection marks what was meant.
     */
    function applyPgButton(text, s, e) {
        var collapsed = s === e;
        var pairs = pgPairs(text);
        var lifted = false;
        for (var i = pairs.length - 1; i >= 0; i--) {
            var a = pairs[i][0], b = pairs[i][1];
            var hit = collapsed ? (a < s && s <= b) : (a < e && b + 2 > s);
            if (!hit) { continue; }
            text = text.slice(0, b) + text.slice(b + 2);
            text = text.slice(0, a) + text.slice(a + 2);
            [b, a].forEach(function (p) {
                if (p < s) { s = Math.max(p, s - 2); }
                if (p < e) { e = Math.max(p, e - 2); }
            });
            lifted = true;
        }
        if (collapsed) {
            if (lifted) { return text; }
            var g0 = guideSpans(text).filter(function (g) { return g.start < s && s < g.end; })[0];
            if (g0) { return markGuideAt(text, g0.start); }
            // A bare caret in a word marks that word.
            var w = [s, s];
            while (w[0] > 0 && PG_WORD_CHAR.test(text.charAt(w[0] - 1))) { w[0]--; }
            while (w[1] < text.length && PG_WORD_CHAR.test(text.charAt(w[1]))) { w[1]++; }
            return w[1] > w[0] ? wrapRange(text, w[0], w[1]) : text;
        }
        var guides = guideSpans(text);
        guides.forEach(function (g) {
            if (g.start < e && g.end > s) { s = Math.min(s, g.start); e = Math.max(e, g.end); }
        });
        var inSel = guides.filter(function (g) { return g.start >= s && g.end <= e; });
        if (!inSel.length) {
            var t = trimPgTerm(text, s, e);
            t = snapToWords(text, t[0], t[1]);
            return t[1] > t[0] ? wrapRange(text, t[0], t[1]) : text;
        }
        // Right to left, so the guides still to do keep their offsets. The
        // first guide marks what was selected in front of it; a later one
        // can't know where its words start ("... and Teller"), so it guesses
        // from its respelling, as PG auto does.
        for (var k = inSel.length - 1; k >= 0; k--) {
            var g = inSel[k];
            var term = [0, 0];
            if (k === 0) {
                term = trimPgTerm(text, s, g.start);
                term = snapToWords(text, term[0], term[1]);
            }
            if (term[1] > term[0] && /[\p{L}\p{N}]/u.test(text.slice(term[0], term[1]))) {
                text = wrapRange(text, term[0], term[1]);
            } else {
                text = markGuideAt(text, g.start);
            }
        }
        return text;
    }

    /**
     * What the Not PG button does, worked out on the markup. [s, e) is the
     * selection (s === e for a bare caret). Guides there become literal
     * parentheses, \(like this\), and lose the mark on their word(s); if there
     * are no guides there, literal parentheses go back to plain ones.
     */
    function applyNotPgButton(text, s, e) {
        var re = /(\\?)\(([^()]*)\)/g, m, hits = [];
        while ((m = re.exec(text)) !== null) {
            var start = m.index, end = start + m[0].length;
            // A caret just past the ")" counts, closing markup or not.
            var hit = s === e
                ? (start <= s && (s <= end || /^[_~]+$/.test(text.slice(end, s))))
                : (start < e && end > s);
            var inner = m[2].replace(/\\$/, '');
            if (!hit || isPowerMark(inner) || !inner.trim()) { continue; }
            hits.push({start: start, end: end, literal: !!m[1], inner: inner,
                       guide: !m[1] && (parenIsGuide(inner) || endsWithPgTarget(text.slice(0, start)))});
        }
        var guides = hits.filter(function (h) { return h.guide; });
        var todo = guides.length ? guides : hits.filter(function (h) { return h.literal; });
        for (var i = todo.length - 1; i >= 0; i--) {
            var h = todo[i];
            var head = text.slice(0, h.start), tail = text.slice(h.end);
            if (!h.guide) {
                text = head + '(' + h.inner + ')' + tail;
                continue;
            }
            if (endsWithPgTarget(head)) {
                var pair = pgPairs(head).pop();
                if (pair) {
                    head = head.slice(0, pair[0]) + head.slice(pair[0] + 2, pair[1]) +
                        head.slice(pair[1] + 2);
                }
            }
            text = head + '\\(' + h.inner + '\\)' + tail;
        }
        return text;
    }

    /**
     * Make both halves of a pair literal when one is. The rich editor hides the
     * backslashes, so deleting and retyping one parenthesis would otherwise
     * leave a mismatched pair with nothing on screen to show for it.
     */
    function balanceLiteralParens(text) {
        return (text || '').split('\n').map(function (line) {
            var open = [], add = [];
            for (var i = 0; i < line.length; i++) {
                var c = line.charAt(i);
                if (c !== '(' && c !== ')') { continue; }
                var here = {at: i, literal: line.charAt(i - 1) === '\\'};
                if (c === '(') { open.push(here); continue; }
                var mate = open.pop();
                if (mate && mate.literal !== here.literal) {
                    add.push(mate.literal ? here.at : mate.at);
                }
            }
            add.sort(function (a, b) { return b - a; }).forEach(function (at) {
                line = line.slice(0, at) + '\\' + line.slice(at);
            });
            return line;
        }).join('\n');
    }

    function isPowerMark(inner) {
        var s = (inner || '').trim();
        return s === '*' || s === '+';
    }

    /**
     * Move an anchor off a guide and onto its word(s): \PFisher ("FISCHER")\P
     * becomes \PFisher\P ("FISCHER"), and \P("FISCHER")\P on its own lifts off
     * the guide and marks the word(s) in front of it. Pairs are walked right to
     * left so the ones still to do keep their offsets.
     * Mirrors utils.repair_pg_anchors on the server.
     */
    function repairPgAnchors(text) {
        if (!text || text.indexOf('\\P') === -1) { return text; }
        var re = /\\P/g, m, marks = [];
        while ((m = re.exec(text)) !== null) {
            if (m.index > 0 && text.charAt(m.index - 1) === '\\') { continue; }
            marks.push(m.index);
        }
        for (var i = (marks.length - marks.length % 2) - 2; i >= 0; i -= 2) {
            var open = marks[i], close = marks[i + 1];
            var inner = text.slice(open + 2, close);
            // Words, the guide, and any punctuation that got swept in after it.
            var g = inner.match(/^([\s\S]*?\S)?(\s*)(\([^()]*\))([,;:.!?]*\s*)$/);
            if (!g || isPowerMark(g[3].slice(1, -1)) || !g[3].slice(1, -1).trim()) { continue; }
            if (g[1] && g[1].indexOf('(') !== -1) { continue; }
            var before = text.slice(0, open), after = g[4] + text.slice(close + 2);
            if (g[1]) {
                text = before + '\\P' + g[1] + '\\P' + (g[2] || ' ') + g[3] + after;
                continue;
            }
            if (before.trim()) { before = before.replace(/\s+$/, '') + ' '; }
            text = markGuideAt(before + g[3] + after, before.length);
        }
        return text;
    }

    // Expose the converter for other scripts (e.g. rich_editor.js)
    window.QemsMarkup = {
        htmlToQems: htmlToQemsMarkup,
        isRichHtml: function (html) { return isRichHtml(html); },
        cleanPastedQems: cleanPastedQems,
        autoMarkPgTargets: autoMarkPgTargets,
        markGuideAt: markGuideAt,
        applyPgButton: applyPgButton,
        applyNotPgButton: applyNotPgButton,
        balanceLiteralParens: balanceLiteralParens,
        repairPgAnchors: repairPgAnchors,
        isPowerMark: isPowerMark,
        parenIsGuide: parenIsGuide,
        guidesRequireQuotes: guidesRequireQuotes
    };

    /**
     * Detect whether clipboard HTML looks like it came from a rich-text
     * source (Word, Google Docs, etc.) rather than plain text wrapped in HTML.
     */
    function isRichHtml(html) {
        if (!html) return false;
        // If it contains formatting tags or Word/Docs markers, it's rich
        return (/<(b|strong|i|em|u|sup|sub|span)\b/i.test(html) ||
                /class="?Mso/i.test(html) ||
                /docs-internal/i.test(html));
    }

    /**
     * Attach paste handler to a textarea element.
     * Uses a guard flag to prevent duplicate handlers.
     */
    function attachPasteHandler(textarea) {
        if (textarea._pasteHandlerAttached) return;
        textarea._pasteHandlerAttached = true;

        textarea.addEventListener('paste', function (e) {
            var clipboardData = e.clipboardData || window.clipboardData;
            if (!clipboardData) return;

            var html = clipboardData.getData('text/html');
            if (!isRichHtml(html)) return;

            // Prevent default paste and insert converted text
            e.preventDefault();
            var converted = cleanPastedQems(htmlToQemsMarkup(html))
                .replace(/\u00a0/g, ' ')        // non-breaking spaces → normal spaces
                .replace(/\n{3,}/g, '\n\n')     // 3+ newlines → max 2
                .trim();

            // Question field textareas (class "expanding") should be single
            // paragraphs — collapse all line breaks to spaces.
            if ($(textarea).hasClass('expanding')) {
                converted = converted.replace(/\n+/g, ' ').replace(/ {2,}/g, ' ');
            }

            // Insert at cursor position
            var start = textarea.selectionStart;
            var end = textarea.selectionEnd;
            var value = textarea.value;
            textarea.value = value.substring(0, start) + converted + value.substring(end);
            textarea.selectionStart = textarea.selectionEnd = start + converted.length;

            // Trigger input event so expanding-textareas updates
            $(textarea).trigger('input').trigger('change');

            // Show conversion status message
            var $ta = $(textarea);
            var $status = $ta.next('.paste-status');
            if (!$status.length) {
                $status = $('<div class="paste-status" style="color:#2a7a2a; font-size:0.85em; margin-top:2px;"></div>');
                $ta.after($status);
            }
            $status.text('Converted from rich text').show();
            setTimeout(function () { $status.fadeOut(); }, 3000);
        });
    }

    // Attach to all expanding textareas on the page
    $('textarea.expanding').each(function () {
        attachPasteHandler(this);
    });

    // Also attach to any textarea inside .expanding wrapper (the plugin wraps them)
    $('div.expanding textarea').each(function () {
        attachPasteHandler(this);
    });

    // ========================================================================
    // 2. Unified Bonus Editor
    // ========================================================================

    var $toggleBtn = $('#toggle-unified-editor');
    var $unifiedContainer = $('#unified-editor-container');
    var $unifiedTextarea = $('#unified-bonus-text');
    var $individualContainer = $('#individual-fields-container');
    var unifiedMode = false;

    if ($toggleBtn.length) {
        $toggleBtn.on('click', function (e) {
            e.preventDefault();
            if (!unifiedMode) {
                switchToUnified();
            } else {
                switchToIndividual();
            }
        });

        // Also attach paste handler to unified textarea
        if ($unifiedTextarea.length) {
            attachPasteHandler($unifiedTextarea[0]);
        }

        // On form submit, sync unified → individual fields if in unified mode
        $unifiedContainer.closest('form').on('submit', function () {
            if (unifiedMode) {
                parseUnifiedToFields();
            }
        });

        // A set with structured answer lines has no single answer field per
        // part for the whole-bonus box to read or write, so the box would show
        // blank answers and drop any typed there. Those pages stay on the
        // individual fields.
        if ($individualContainer.find('.structured-answer').length) {
            $toggleBtn.hide();
        } else if ($unifiedContainer.length && $unifiedTextarea.length) {
            // Default to the unified editor view (whole-bonus rich text).
            // Populate the textarea from the saved fields now, before
            // rich_editor.js enhances it (this script runs first), so the rich
            // editor renders the content.
            unifiedMode = true;
            $unifiedTextarea.val(fieldsToUnified());
            $individualContainer.hide();
            $unifiedContainer.show();
            $toggleBtn.text('Individual fields');
        }
    }

    // Exposed so the bonus page's difficulty-warning check can pull the
    // [10e]/[10m]/[10h] difficulties out of the unified text into the fields
    // BEFORE it validates them (it runs before this script's submit handler).
    window.qemsSyncBonusUnified = function () {
        if (unifiedMode && $unifiedTextarea && $unifiedTextarea.length) {
            parseUnifiedToFields();
        }
    };

    // The other direction: something changed a per-part field behind the
    // unified view (a style fix applied to the saved question), so rebuild the
    // unified text from the fields and push it into the rich editor. Without
    // this the fix sat in a hidden field and the next save parsed the stale
    // unified text straight back over it. Returns the editor to flash, if any.
    window.qemsRefreshBonusUnified = function () {
        if (!(unifiedMode && $unifiedTextarea && $unifiedTextarea.length)) { return null; }
        $unifiedTextarea.val(fieldsToUnified()).trigger('change').trigger('input');
        return $unifiedTextarea;
    };

    function fieldsToUnified() {
        var leadin = ($('#id_leadin').val() || '').trim();
        var parts = [];
        for (var i = 1; i <= 3; i++) {
            var text = ($('#id_part' + i + '_text').val() || '').trim();
            var answer = ($('#id_part' + i + '_answer').val() || '').trim();
            var diff = ($('#id_part' + i + '_difficulty').val() || '');
            if (text || answer) {
                parts.push('[10' + diff + '] ' + text + '\nANSWER: ' + answer);
            }
        }
        var lines = [];
        if (leadin) {
            lines.push(leadin);
        }
        lines = lines.concat(parts);
        return lines.join('\n');
    }

    function parseUnifiedToFields() {
        var text = ($unifiedTextarea.val() || '').trim();
        if (!text) return;

        var lines = text.split('\n');
        var leadin = '';
        var parts = []; // each: {text: '', answer: '', difficulty: ''}
        var currentPart = null;

        for (var i = 0; i < lines.length; i++) {
            var line = lines[i];
            var partMatch = line.match(/^\[\d+([emh]?)\]\s*(.*)/);
            var answerMatch = line.match(/^ANSWER:\s*(.*)/i);

            if (partMatch) {
                // Start a new part, capture difficulty suffix
                currentPart = { text: partMatch[2], answer: '', difficulty: partMatch[1] };
                parts.push(currentPart);
            } else if (answerMatch) {
                if (currentPart) {
                    currentPart.answer = answerMatch[1];
                    currentPart = null; // done with this part
                }
            } else if (parts.length === 0 && !partMatch) {
                // Before any [10] marker → leadin
                leadin += (leadin ? '\n' : '') + line;
            } else if (currentPart) {
                // Continuation of part text
                currentPart.text += '\n' + line;
            }
        }

        $('#id_leadin').val(leadin);
        for (var j = 0; j < 3; j++) {
            var p = parts[j] || { text: '', answer: '', difficulty: '' };
            $('#id_part' + (j + 1) + '_text').val(p.text.trim());
            $('#id_part' + (j + 1) + '_answer').val(p.answer.trim());
            $('#id_part' + (j + 1) + '_difficulty').val(p.difficulty);
        }
    }

    function switchToUnified() {
        unifiedMode = true;
        $unifiedTextarea.val(fieldsToUnified());
        $individualContainer.hide();
        $unifiedContainer.show();
        $toggleBtn.text('Individual fields');
        $unifiedTextarea.focus();
    }

    function switchToIndividual() {
        parseUnifiedToFields();
        unifiedMode = false;
        $unifiedContainer.hide();
        $individualContainer.show();
        $toggleBtn.text('Unified editor');
    }

    // ========================================================================
    // 3. Paste Full Tossup Dialog
    // ========================================================================

    var $pasteBtn = $('#paste-full-tossup');
    if ($pasteBtn.length) {
        // Create dialog markup
        var $dialog = $('<div id="paste-tossup-dialog" title="Paste Full Tossup">' +
            '<p>Paste from Word or Google Docs &mdash; formatting will be auto-converted to QEMS markup. ' +
            'Separate the question and answer with <code>ANSWER:</code> on its own line or inline.</p>' +
            '<textarea id="paste-tossup-input" rows="12" style="width:100%; font-family:monospace; font-size:0.9em;"></textarea>' +
            '</div>');
        $('body').append($dialog);

        // Attach paste handler to the dialog textarea
        attachPasteHandler($dialog.find('textarea')[0]);

        $dialog.dialog({
            autoOpen: false,
            modal: true,
            width: 700,
            height: 450,
            buttons: {
                'Apply': function () {
                    applyPastedTossup();
                    $(this).dialog('close');
                },
                'Cancel': function () {
                    $(this).dialog('close');
                }
            },
            open: function () {
                // Clear and focus on open; re-attach paste handler for safety
                var ta = $('#paste-tossup-input')[0];
                attachPasteHandler(ta);
                $(ta).val('').focus();
            }
        });

        $pasteBtn.on('click', function (e) {
            e.preventDefault();
            $dialog.dialog('open');
        });
    }

    function applyPastedTossup() {
        var raw = ($('#paste-tossup-input').val() || '').trim();
        if (!raw) return;

        // Split at ANSWER: (case-insensitive)
        var idx = raw.search(/\nANSWER:\s*/i);
        var questionText, answerText;
        if (idx !== -1) {
            questionText = raw.substring(0, idx).trim();
            answerText = raw.substring(idx).replace(/^\nANSWER:\s*/i, '').trim();
        } else {
            // Try inline ANSWER:
            idx = raw.search(/ANSWER:\s*/i);
            if (idx !== -1) {
                questionText = raw.substring(0, idx).trim();
                answerText = raw.substring(idx).replace(/^ANSWER:\s*/i, '').trim();
            } else {
                // No ANSWER: found — put everything in question text
                questionText = raw;
                answerText = '';
            }
        }

        // Tossup fields are single-paragraph — collapse line breaks to spaces
        questionText = questionText.replace(/\n+/g, ' ').replace(/ {2,}/g, ' ');
        answerText = answerText.replace(/\n+/g, ' ').replace(/ {2,}/g, ' ');

        $('#id_tossup_text').val(questionText).trigger('input').trigger('change');
        $('#id_tossup_answer').val(answerText).trigger('input').trigger('change');
    }

    // ========================================================================
    // 4. Copy for Discord Playtest Bot
    // ========================================================================

    /**
     * Convert QEMS markup to Discord markdown.
     *   _text_   (bold+underline) → __**text**__
     *   __text__ (underline only) → __text__  (unchanged)
     *   ~text~   (italic)         → _text_
     */
    function qemsToDiscordMarkup(text) {
        if (!text) return '';

        // 1. Temporarily replace double-underscore pairs so they don't get
        //    caught by the single-underscore replacement below.
        var doubleUnderscore = [];
        text = text.replace(/__([^_]+)__/g, function (m, p1) {
            doubleUnderscore.push(p1);
            return '\x00DU' + (doubleUnderscore.length - 1) + '\x00';
        });

        // 2. Single underscores (bold+underline) → __**text**__
        text = text.replace(/_([^_\x00]+)_/g, '__**$1**__');

        // 3. Restore double-underscore (underline only) — same in Discord
        text = text.replace(/\x00DU(\d+)\x00/g, function (m, idx) {
            return '__' + doubleUnderscore[parseInt(idx)] + '__';
        });

        // 4. Tildes (italic) → Discord italic
        text = text.replace(/~([^~]+)~/g, '_$1_');

        // 4b. Bold-only \Btext\B → **text**
        text = text.replace(/\\B([^\\]+)\\B/g, '**$1**');

        // 5. Superscript — no Discord equivalent, just keep text
        text = text.replace(/\\S([^\\]+)\\S/g, '$1');

        // 6. Subscript — no Discord equivalent, just keep text
        text = text.replace(/\\s([^\\]+)\\s/g, '$1');

        // 7. Pronunciation-guide target markers — annotation only, dropped
        text = text.replace(/\\P/g, '');

        // 8. Notes to the moderator/players → Discord italic. The words are read
        //    aloud, so they stay; only the marker becomes formatting.
        text = text.replace(/\\N([\s\S]+?)\\N/g, '_$1_');
        text = text.replace(/\\N/g, '');

        return text;
    }

    /**
     * Split text into sentence-level chunks for individual spoiler blocks.
     * Splits after sentence-ending punctuation followed by whitespace.
     */
    function splitIntoSentences(text) {
        if (!text) return [];
        // A sentence ends at . ! or ?, possibly followed by a closing quote,
        // bracket or Discord markup ("trefoil." / end.** / done.”), and then
        // whitespace or the end of the text. Positions are tracked, not
        // re-derived from joined match lengths: the old version could skip a
        // stretch it failed to match and then cut the "remainder" mid-word,
        // repeating the giveaway in a second spoiler.
        var re = /[.!?]+["”’'\)\]*_]*(?=\s+|$)/g;
        var result = [], last = 0, m;
        while ((m = re.exec(text)) !== null) {
            var end = m.index + m[0].length;
            var chunk = text.substring(last, end);
            // An initial ("John H. Conway") is not the end of a sentence.
            if (/(^|\s)[A-Z]\.$/.test(chunk.trim())) { continue; }
            var s = chunk.trim();
            if (s) { result.push(s); }
            last = end;
        }
        var remainder = text.substring(last).trim();
        if (remainder) { result.push(remainder); }
        return result;
    }

    // A spoiler a reader has to open is worth roughly a clue. Past this a
    // single reveal is a paragraph, which is what the sentence-only split gave
    // for the long ones. The set can say where its own line is
    // (discord_spoiler_chunk_max); this is what it is when it hasn't.
    var SPOILER_CHUNK_MAX = 160;
    // Below this a piece reads as a fragment rather than a clue, so it is kept
    // with its neighbour instead of standing alone.
    var SPOILER_CHUNK_MIN = 45;

    // The set's spoiler length, clamped the way the form clamps it -- the
    // globals are written by a template, but a page that forgot the include
    // should copy questions the ordinary way rather than cut at every clause.
    function spoilerChunkMax() {
        var n = parseInt(window.qemsDiscordSpoilerMax, 10);
        if (!n || n < 40) { return SPOILER_CHUNK_MAX; }
        return Math.min(n, 600);
    }

    // The fragment floor follows the ceiling down: with chunks cut at 60
    // characters, a 45-character minimum leaves almost nothing to decide, and
    // pieces that should have been split are handed back whole. A third of the
    // ceiling, and never more than the standing 45, so the default is exactly
    // what it was.
    function spoilerChunkMin() {
        return Math.min(SPOILER_CHUNK_MIN, Math.round(spoilerChunkMax() / 3));
    }

    /**
     * Whether Discord's inline markup is closed in this piece of text.
     *
     * A chunk cut inside **bold** would leave the opening ** in one spoiler
     * and its partner in the next, and Discord prints both literally.
     */
    function markupBalanced(text) {
        function count(hay, needle) { return hay.split(needle).length - 1; }
        // Blank the doubled forms first so the leftover single characters can
        // be counted without them.
        var singles = text.replace(/\*\*/g, '\u0000').replace(/__/g, '\u0001');
        return count(text, '**') % 2 === 0 &&
               count(text, '__') % 2 === 0 &&
               count(singles, '*') % 2 === 0 &&
               count(singles, '_') % 2 === 0;
    }

    /**
     * Cut one over-long sentence at its clause breaks.
     *
     * Greedy: keep adding clauses until the next one would take the piece past
     * SPOILER_CHUNK_MAX. A sentence with nowhere sensible to break is left
     * whole -- hard-wrapping prose mid-clause reads worse than a long reveal.
     */
    function splitLongSentence(sentence) {
        var chunkMax = spoilerChunkMax(), chunkMin = spoilerChunkMin();
        if (sentence.length <= chunkMax) { return [sentence]; }
        // After a comma, semicolon or colon; before a dash, which introduces
        // what follows it rather than ending what precedes it.
        var re = /[;:,]\s+|\s+(?=[\u2014-]{1,2}\s)/g;
        var points = [], m;
        while ((m = re.exec(sentence)) !== null) {
            points.push(m.index + m[0].length);
        }
        if (!points.length) { return [sentence]; }

        var chunks = [], start = 0;
        for (var i = 0; i < points.length; i++) {
            var here = points[i];
            var next = (i + 1 < points.length) ? points[i + 1] : sentence.length;
            var piece = sentence.substring(start, here);
            if (next - start > chunkMax &&
                    piece.trim().length >= chunkMin &&
                    markupBalanced(piece)) {
                chunks.push(piece.trim());
                start = here;
            }
        }
        var tail = sentence.substring(start).trim();
        if (tail) {
            if (chunks.length && tail.length < chunkMin) {
                chunks[chunks.length - 1] += ' ' + tail;
            } else {
                chunks.push(tail);
            }
        }
        return chunks.length ? chunks : [sentence];
    }

    /**
     * The pieces a question's text is spoilered in, as
     * [{text, sentence}] -- `sentence` being which sentence the piece came
     * from, so anything decided per sentence (the readable opening) still
     * covers all of that sentence's pieces.
     */
    function splitIntoSpoilerChunks(text) {
        var out = [];
        splitIntoSentences(text).forEach(function (sentence, si) {
            splitLongSentence(sentence).forEach(function (piece) {
                out.push({ text: piece, sentence: si });
            });
        });
        return out;
    }

    /**
     * Get author and category from the form select fields.
     */
    function getAuthorAndCategory() {
        var author = '';
        var category = '';
        var $author = $('#id_author');
        var $category = $('#id_category');
        if ($author.length) {
            author = $author.find('option:selected').text().trim();
            if (author === '---------') author = '';
        }
        if ($category.length) {
            category = $category.find('option:selected').text().trim();
            if (category === '---------') category = '';
        }
        return { author: author, category: category };
    }

    /**
     * Format a tossup for the Discord playtest bot.
     * - Each sentence is individually spoiler-tagged with ||...||
     * - Text before (*) is bold-wrapped with **...**
     * - Answer is spoiler-tagged
     */
    // A question id tag appended to the last answer line so Discord bots can
    // link a pasted question back to the server even as its text changes.
    function qidSuffix(qid) {
        return qid ? ' <qid:' + qid + '>' : '';
    }

    // Whether the set wants a question's opening left readable in a spoilered
    // copy, so a playtest channel can see what a question is about without
    // opening it. For a tossup that is its first sentence; for a bonus, the
    // leadin and the first part (never an answer).
    //
    // Tossups used to be exempt: the playtest bot built a tossup's clue list
    // out of the ||spoilered|| runs alone, so an unspoilered opening sentence
    // was not merely unhidden, it was dropped -- which shifted every buzz index
    // and skewed the buzz percentages computed from what was left. The bot
    // handles an unspoilered opening now, so the setting means what it says for
    // both question types.
    //
    // The page sets the flag from the set's settings; absent, everything is
    // spoilered.
    // The author select's label is "Real Name (username)"; the Discord footer
    // wants the name alone. A bare username (no real name set) has no
    // parenthetical and passes through.
    function authorDisplayName(author) {
        return (author || '').replace(/\s*\([^()]*\)\s*$/, '').trim();
    }

    function showFirstClue() {
        return !!window.qemsDiscordShowFirst;
    }
    function spoil(text, isFirst) {
        return (isFirst && showFirstClue()) ? text : '||' + text + '||';
    }

    // Bold a stretch of the power region.
    //
    // Discord cannot nest ** inside **, and the region can already contain
    // some: QEMS's _x_ becomes __**x**__ and \Bx\B becomes **x**. Inside a
    // bolded region both are redundant -- the text is bold either way -- so the
    // inner pair is dropped and the underline, which is not redundant, stays.
    function boldPowerText(text) {
        return '**' + stripBold(text) + '**';
    }

    // Bold markers already in the text. Inside a bolded region they are
    // redundant -- it is bold either way -- and Discord cannot nest ** in **.
    // The underline, which is not redundant, stays.
    function stripBold(text) {
        return text.replace(/\*\*/g, '');
    }

    // Whether this set bolds the power region as one run across its spoilers.
    // See the model field: off by default because a ** spanning spoilers
    // mis-paired against Discord and corrupted the answer line.
    function boldPowerAsOneRun() {
        return !!window.qemsDiscordBoldPowerRun;
    }

    // How many sentences at the front of the question are only a note to the
    // moderator or players. A note is not a clue -- it is what the reader says
    // before the question starts -- so it must not use up the one sentence the
    // set chose to leave readable, or the opening clue ends up spoilered and
    // the readable part says nothing about the answer.
    function leadingNoteSentences(raw) {
        var m = /^\s*(?:\\N[\s\S]*?\\N\s*)+/.exec(raw || '');
        if (!m) { return 0; }
        return splitIntoSentences(qemsToDiscordMarkup(m[0])).length;
    }

    // Discord blurs a spoiler's text but not its shape: a two-word block under
    // ANSWER: is already half the answer, and a reader who has not opened it
    // knows the answer is short. Every spoilered answer is padded out to the
    // same minimum width, so the block says nothing about what is under it.
    var ANSWER_MIN_WIDTH = 50;

    // What the reader sees, in characters: Discord's markup is instructions to
    // the renderer, so __**Sir Isaac Newton**__ is as wide as its name and no
    // wider, and padding by the raw length would leave a marked-up short answer
    // short on screen.
    function visibleWidth(text) {
        return text.replace(/\*\*|__|[*_]/g, '').length;
    }

    // Pad a spoilered answer out to ANSWER_MIN_WIDTH.
    //
    // The padding is ordinary spaces -- they add nothing a bot has to
    // understand, and its trim() takes them straight back off -- except for the
    // last character, a braille blank (U+2800). A run of spaces at the end of a
    // spoiler is trailing whitespace, which Discord is free to collapse; U+2800
    // is a printing character it always lays out at full width, so it holds the
    // run in front of it as interior whitespace and the block keeps its width.
    function padAnswer(answer) {
        var missing = ANSWER_MIN_WIDTH - visibleWidth(answer);
        if (missing <= 0) { return answer; }
        return answer + new Array(missing).join(' ') + '\u2800';
    }

    function formatTossupForDiscord(text, answer, author, category, qid) {
        text = (text || '').trim();
        answer = (answer || '').trim();
        var info = { author: authorDisplayName(author), category: category || '' };

        var discordAnswer = qemsToDiscordMarkup(answer);
        var noteLead = leadingNoteSentences(text);
        // Bold runs to the last power mark: a (+) superpower precedes the (*) power.
        var powerIdx = Math.max(text.indexOf('(*)'), text.indexOf('(+)'));
        var hasPower = powerIdx !== -1;
        var result = '';

        if (hasPower) {
            var beforePower = text.substring(0, powerIdx + 3); // include (*)
            var afterPower = text.substring(powerIdx + 3).trim();

            var beforeChunks = splitIntoSpoilerChunks(qemsToDiscordMarkup(beforePower));
            var afterChunks = splitIntoSpoilerChunks(qemsToDiscordMarkup(afterPower));

            // Pre-power: bold + spoiler. The readable opening is the first
            // clue -- any note in front of it comes along, since it is not a
            // clue and hiding it would tell a reader nothing. The bold run is
            // unaffected either way: power is about scoring, not hiding.
            //
            // Where the bold goes is the set's to choose. By default each
            // chunk is bolded inside its own spoiler, so no marker crosses a
            // spoiler boundary: Discord parses ||...|| as a node of its own,
            // and a ** spanning several of them mis-paired -- the bold escaped
            // past the power mark and swallowed a ** from the answer line. A
            // set that wants the power region as one visible block, easier to
            // cut into separate messages by hand, can ask for the one run
            // instead (discord_bold_power_run); the inner ** still go, so the
            // run carries a single pair.
            if (boldPowerAsOneRun()) {
                result = '**' + beforeChunks.map(function (c) {
                    return spoil(stripBold(c.text), c.sentence <= noteLead);
                }).join(' ') + '**';
            } else {
                result = beforeChunks.map(function (c) {
                    return spoil(boldPowerText(c.text), c.sentence <= noteLead);
                }).join(' ');
            }

            // Post-power: spoiler only, and never the opening.
            if (afterChunks.length > 0) {
                result += ' ' + afterChunks.map(function (c) {
                    return spoil(c.text, false);
                }).join(' ');
            }
        } else {
            var chunks = splitIntoSpoilerChunks(qemsToDiscordMarkup(text));
            result = chunks.map(function (c) {
                return spoil(c.text, c.sentence <= noteLead);
            }).join(' ');
        }

        result += '\nANSWER: ||' + padAnswer(discordAnswer) + '||' + qidSuffix(qid);
        if (info.author || info.category) {
            result += '\n<' + info.author + ', ' + info.category + '>';
        }
        result += '\n!t';
        return result;
    }

    /**
     * Format a bonus for the Discord playtest bot.
     * - Leadin is plain text
     * - Part 1 text is plain, parts 2-3 text are spoilered
     * - All answers are spoilered
     * - Difficulty placeholder appended
     */
    function formatBonusForDiscord(leadin, parts, author, category, qid) {
        var info = { author: authorDisplayName(author), category: category || '' };
        // The leadin and first part are the "first clue" of a bonus; the
        // first answer never is. Unlike a tossup, a bonus is read whole, so
        // the bot has no clue list to lose text from.
        var leadinText = qemsToDiscordMarkup((leadin || '').trim());
        var result = (leadinText ? spoil(leadinText, true) : '') + '\n';

        var difficulties = [];
        for (var i = 1; i <= 3; i++) {
            var part = parts[i - 1] || {};
            var partText = qemsToDiscordMarkup((part.text || '').trim());
            var partAnswer = qemsToDiscordMarkup((part.answer || '').trim());
            var diff = (part.diff || '');

            // Plain '[10]': the difficulty letter would tell a player how hard
            // the part is before they hear it. The set of difficulties still
            // goes out, spoilered, on the line under the author.
            var label = '[10]';
            result += label + ' ' + spoil(partText, i === 1) + '\n';
            result += 'ANSWER: ||' + padAnswer(partAnswer) + '||' + (i === 3 ? qidSuffix(qid) : '') + '\n';
            difficulties.push(diff || '?');
        }

        if (info.author || info.category) {
            result += '<' + info.author + ', ' + info.category + '>';
        }
        result += '\n||' + difficulties.join('/') + '||';
        result += '\n!t';
        return result;
    }

    /**
     * Copy text to clipboard and show brief confirmation.
     */
    function copyToClipboard(text, $button) {
        var originalText = $button.text();
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(function () {
                $button.text('Copied!');
                setTimeout(function () { $button.text(originalText); }, 2000);
            }, function () {
                fallbackCopy(text, $button, originalText);
            });
        } else {
            fallbackCopy(text, $button, originalText);
        }
    }

    function fallbackCopy(text, $button, originalText) {
        var $temp = $('<textarea>').val(text).appendTo('body').select();
        try {
            document.execCommand('copy');
            $button.text('Copied!');
        } catch (e) {
            $button.text('Copy failed');
        }
        $temp.remove();
        setTimeout(function () { $button.text(originalText); }, 2000);
    }

    // ========================================================================
    // 4a. Copy full question (rich text)
    // ========================================================================

    /**
     * QEMS markup -> display HTML for the clipboard, mirroring the server-side
     * renderer: escaped literals (\_ \~ \( \)) resolve to their plain
     * character.
     */
    function qemsToCopyHtml(text) {
        var html = (text || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
        html = html.replace(/\\_/g, '\x00US\x00').replace(/\\~/g, '\x00TI\x00')
                   .replace(/\\\(/g, '\x00OP\x00').replace(/\\\)/g, '\x00CP\x00');
        html = html.replace(/__([^_]+)__/g, '<u>$1</u>');
        html = html.replace(/_([^_]+)_/g, '<u><b>$1</b></u>');
        html = html.replace(/~([^~]+)~/g, '<i>$1</i>');
        html = html.replace(/\\B([\s\S]+?)\\B/g, '<b>$1</b>');
        html = html.replace(/\\S([\s\S]+?)\\S/g, '<sup>$1</sup>');
        html = html.replace(/\\s([\s\S]+?)\\s/g, '<sub>$1</sub>');
        // Pronunciation-guide target word(s): the same teal the app renders.
        html = html.replace(/\\P([\s\S]+?)\\P/g, '<span style="color:#0b7285">$1</span>');
        html = html.replace(/\x00US\x00/g, '_').replace(/\x00TI\x00/g, '~')
                   .replace(/\x00OP\x00/g, '(').replace(/\x00CP\x00/g, ')');
        return html.replace(/\n/g, '<br>');
    }

    /** Question text with the power (everything up to the last mark) bolded. */
    function qemsQuestionTextToHtml(text) {
        text = text || '';
        var powerIdx = Math.max(text.indexOf('(*)'), text.indexOf('(+)'));
        if (powerIdx === -1) { return qemsToCopyHtml(text); }
        return '<b>' + qemsToCopyHtml(text.substring(0, powerIdx + 3)) + '</b>'
             + qemsToCopyHtml(text.substring(powerIdx + 3));
    }

    /**
     * Copy with both a rich (text/html) and a plain flavor: rich-text targets
     * (Word, Docs, email) get real bold/underline/italics; plain targets get
     * the raw QEMS markup. Falls back to plain-only where ClipboardItem is
     * unavailable.
     */
    function copyRichToClipboard(html, plain, $button) {
        if (navigator.clipboard && navigator.clipboard.write && window.ClipboardItem) {
            var originalText = $button.text();
            var item = new ClipboardItem({
                'text/html': new Blob([html], { type: 'text/html' }),
                'text/plain': new Blob([plain], { type: 'text/plain' })
            });
            navigator.clipboard.write([item]).then(function () {
                $button.text('Copied!');
                setTimeout(function () { $button.text(originalText); }, 2000);
            }, function () {
                copyToClipboard(plain, $button);
            });
        } else {
            copyToClipboard(plain, $button);
        }
    }

    // A question's answer line as the writer has it now. With structured
    // answers on, the form has no plain answer field -- the line is built from
    // the structured fields -- and reading the missing field copied no answer.
    function answerValue(fieldId, prefix) {
        var $f = $('#' + fieldId);
        if ($f.length) { return $f.val() || ''; }
        return window.QemsStructuredAnswer ? window.QemsStructuredAnswer.line(prefix) : '';
    }

    var $copyFullTossup = $('#copy-full-tossup');
    if ($copyFullTossup.length) {
        $copyFullTossup.on('click', function (e) {
            e.preventDefault();
            var text = ($('#id_tossup_text').val() || '').trim();
            var answer = answerValue('id_tossup_answer', 'answer').trim();
            var plain = text + '\nANSWER: ' + answer;
            var html = '<p>' + qemsQuestionTextToHtml(text) + '</p>'
                     + '<p>ANSWER: ' + qemsToCopyHtml(answer) + '</p>';
            copyRichToClipboard(html, plain, $copyFullTossup);
        });
    }

    var $copyFullBonus = $('#copy-full-bonus');
    if ($copyFullBonus.length) {
        $copyFullBonus.on('click', function (e) {
            e.preventDefault();
            if (window.qemsSyncBonusUnified) { window.qemsSyncBonusUnified(); }
            var leadin = ($('#id_leadin').val() || '').trim();
            var plainLines = [leadin];
            var htmlParts = ['<p>' + qemsToCopyHtml(leadin) + '</p>'];
            for (var i = 1; i <= 3; i++) {
                var partText = ($('#id_part' + i + '_text').val() || '').trim();
                var partAnswer = answerValue('id_part' + i + '_answer', 'part' + i).trim();
                var diff = ($('#id_part' + i + '_difficulty').val() || '');
                if (!partText && !partAnswer) { continue; }
                plainLines.push('[10' + diff + '] ' + partText);
                plainLines.push('ANSWER: ' + partAnswer);
                htmlParts.push('<p>[10' + diff + '] ' + qemsToCopyHtml(partText) + '<br>'
                             + 'ANSWER: ' + qemsToCopyHtml(partAnswer) + '</p>');
            }
            copyRichToClipboard(htmlParts.join(''), plainLines.join('\n'), $copyFullBonus);
        });
    }

    // The saved question's id, read from the preview panel's anchor region
    // (present on the edit pages once a question exists; blank for a new one).
    function domQuestionId() {
        var $a = $('.anchor-region[data-question-id]').first();
        return ($a.length ? $a.attr('data-question-id') : '') || '';
    }

    function domTossupArgs() {
        var info = getAuthorAndCategory();
        return [($('#id_tossup_text').val() || ''), answerValue('id_tossup_answer', 'answer'), info.author, info.category, domQuestionId()];
    }

    function domBonusArgs() {
        // The unified editor holds the bonus until submit; on Add Bonus the
        // per-part fields are empty until then, which copied "[10]" and
        // nothing else. Pull the unified text down first.
        if (window.qemsSyncBonusUnified) { window.qemsSyncBonusUnified(); }
        var info = getAuthorAndCategory();
        var parts = [];
        for (var i = 1; i <= 3; i++) {
            parts.push({
                text: ($('#id_part' + i + '_text').val() || ''),
                answer: answerValue('id_part' + i + '_answer', 'part' + i),
                diff: ($('#id_part' + i + '_difficulty').val() || '')
            });
        }
        return [($('#id_leadin').val() || ''), parts, info.author, info.category, domQuestionId()];
    }

    /**
     * A lightning round, related tossup/bonus or single-part bonus for
     * Discord, from its one text: the answers behind spoilers, the rest as
     * written. The bot plays tossups and bonuses, so there is no "!t".
     */
    function formatSpecialForDiscord(text, kind, author, category, qid) {
        return specialForDiscord(text, author, category, qid, true);
    }

    function formatSpecialForDiscordPlain(text, kind, author, category, qid) {
        return specialForDiscord(text, author, category, qid, false);
    }

    function specialForDiscord(text, author, category, qid, spoilers) {
        var info = { author: authorDisplayName(author), category: category || '' };
        var lines = String(text || '').split('\n').filter(function (line) { return line.trim(); });
        lines = lines.map(function (line) {
            var answer = /^\s*ANSWER:\s*(.*)$/i.exec(line);
            if (!answer) { return qemsToDiscordMarkup(line.trim()); }
            var out = qemsToDiscordMarkup(answer[1].trim());
            return 'ANSWER: ' + (spoilers ? '||' + padAnswer(out) + '||' : out);
        });
        var result = lines.join('\n') + qidSuffix(qid);
        if (info.author || info.category) {
            result += '\n<' + info.author + ', ' + info.category + '>';
        }
        return result;
    }

    function domSpecialArgs() {
        var $box = $('#id_special_text');
        var reg = window.QemsRichEditor && window.QemsRichEditor.get('id_special_text');
        if (reg && reg.syncDown) { reg.syncDown(); }
        var info = getAuthorAndCategory();
        return [$box.val() || '', $box.attr('data-kind'), info.author, info.category, domQuestionId()];
    }

    if ($('#copy-for-discord-special').length) {
        wireTwoStepDiscord($('#copy-for-discord-special'), formatSpecialForDiscord,
                           formatSpecialForDiscordPlain, domSpecialArgs);
        $('#copy-full-special').on('click', function (e) {
            e.preventDefault();
            var text = domSpecialArgs()[0].trim();
            var html = text.split('\n').filter(function (line) { return line.trim(); })
                .map(function (line) { return '<p>' + qemsQuestionTextToHtml(line) + '</p>'; }).join('');
            copyRichToClipboard(html, text, $(this));
        });
    }

    // Expose the formatters for other pages (e.g. the packet document view)
    window.QemsDiscord = {
        special: formatSpecialForDiscord,
        specialPlain: formatSpecialForDiscordPlain,
        tossup: formatTossupForDiscord,
        tossupPlain: formatTossupForDiscordPlain,
        bonus: formatBonusForDiscord,
        bonusPlain: formatBonusForDiscordPlain,
        copy: copyToClipboard
    };

    // The question head has ONE Discord button: the first click copies with
    // spoilers and says so, and a second click while it is still saying so
    // copies without. Once the message clears the button starts over.
    function wireTwoStepDiscord($btn, spoilerFn, plainFn, argsFn) {
        var label = $btn.text(), armed = false, timer = null;
        function show(ok, plain) {
            clearTimeout(timer);
            armed = ok && !plain;
            $btn.text(!ok ? 'Copy failed'
                : plain ? 'Copied without spoilers'
                : 'Copied with spoilers, click again to copy without spoilers');
            timer = setTimeout(function () { armed = false; $btn.text(label); }, armed ? 6000 : 2000);
        }
        $btn.on('click', function (e) {
            e.preventDefault();
            var plain = armed;
            var text = (plain ? plainFn : spoilerFn).apply(null, argsFn());
            function fallback() {
                var $temp = $('<textarea>').val(text).appendTo('body').select();
                var ok = false;
                try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
                $temp.remove();
                show(ok, plain);
            }
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(function () { show(true, plain); }, fallback);
            } else {
                fallback();
            }
        });
    }

    // Wire up "Copy for Discord" buttons
    var $copyTossupBtn = $('#copy-for-discord-tossup');
    if ($copyTossupBtn.is('[data-discord-two-step]')) {
        wireTwoStepDiscord($copyTossupBtn, formatTossupForDiscord, formatTossupForDiscordPlain, domTossupArgs);
    } else if ($copyTossupBtn.length) {
        $copyTossupBtn.on('click', function (e) {
            e.preventDefault();
            var formatted = formatTossupForDiscord.apply(null, domTossupArgs());
            copyToClipboard(formatted, $copyTossupBtn);
        });
    }

    var $copyBonusBtn = $('#copy-for-discord-bonus');
    if ($copyBonusBtn.is('[data-discord-two-step]')) {
        wireTwoStepDiscord($copyBonusBtn, formatBonusForDiscord, formatBonusForDiscordPlain, domBonusArgs);
    } else if ($copyBonusBtn.length) {
        $copyBonusBtn.on('click', function (e) {
            e.preventDefault();
            var formatted = formatBonusForDiscord.apply(null, domBonusArgs());
            copyToClipboard(formatted, $copyBonusBtn);
        });
    }

    // ========================================================================
    // 5. Copy for Discord (No Spoilers)
    // ========================================================================

    /**
     * Format a tossup for Discord without spoiler tags.
     * Clean Discord markdown with category + author for sharing finished questions.
     */
    function formatTossupForDiscordPlain(text, answer, author, category, qid) {
        var info = { author: authorDisplayName(author), category: category || '' };

        var rendered = qemsToDiscordMarkup((text || '').trim());
        // Bold the power: everything up to and including the last power marker
        // (a (+) superpower precedes the (*) power).
        var powerIdx = Math.max(rendered.indexOf('(*)'), rendered.indexOf('(+)'));
        var result;
        if (powerIdx !== -1) {
            result = '**' + rendered.substring(0, powerIdx + 3) + '**' + rendered.substring(powerIdx + 3);
        } else {
            result = rendered;
        }
        answer = (answer || '').trim();
        result += '\nANSWER: ' + qemsToDiscordMarkup(answer) + qidSuffix(qid);
        if (info.author || info.category) {
            result += '\n<' + info.author + ', ' + info.category + '>';
        }
        return result;
    }

    /**
     * Format a bonus for Discord without spoiler tags.
     */
    function formatBonusForDiscordPlain(leadin, parts, author, category, qid) {
        var info = { author: authorDisplayName(author), category: category || '' };
        var result = qemsToDiscordMarkup((leadin || '').trim());
        // Most leadins already say it ("... For 10 points each:" or "For 10
        // points each, name these..."); only supply the phrase when it's missing.
        if (!/for\s+(\d+|ten)\s+points,?\s+each/i.test(result)) {
            result += (result ? ' ' : '') + 'For 10 points each:';
        }
        result += '\n';

        for (var i = 1; i <= 3; i++) {
            var part = parts[i - 1] || {};
            var partText = qemsToDiscordMarkup((part.text || '').trim());
            var partAnswer = qemsToDiscordMarkup((part.answer || '').trim());
            var diff = (part.diff || '');
            result += '[10' + diff + '] ' + partText + '\n';
            result += 'ANSWER: ' + partAnswer + (i === 3 ? qidSuffix(qid) : '') + '\n';
        }

        if (info.author || info.category) {
            result += '<' + info.author + ', ' + info.category + '>';
        }
        return result;
    }

    // Wire up "Copy for Discord (no spoilers)" buttons
    var $copyPlainTossupBtn = $('#copy-for-discord-plain-tossup');
    if ($copyPlainTossupBtn.length) {
        $copyPlainTossupBtn.on('click', function (e) {
            e.preventDefault();
            var formatted = formatTossupForDiscordPlain.apply(null, domTossupArgs());
            copyToClipboard(formatted, $copyPlainTossupBtn);
        });
    }

    var $copyPlainBonusBtn = $('#copy-for-discord-plain-bonus');
    if ($copyPlainBonusBtn.length) {
        $copyPlainBonusBtn.on('click', function (e) {
            e.preventDefault();
            var formatted = formatBonusForDiscordPlain.apply(null, domBonusArgs());
            copyToClipboard(formatted, $copyPlainBonusBtn);
        });
    }

    // ========================================================================
    // 6. Unsaved Changes Warning for Comments
    // ========================================================================

    // Snapshot initial values of the question edit form (the first form on page)
    var $editForm = $('form.clearfix').first();
    var initialValues = {};

    function fieldValue(el) {
        var $el = $(el);
        return $el.is(':checkbox, :radio') ? String($el.prop('checked')) : String($el.val());
    }

    // A name can belong to several fields at once -- every category-tag
    // checkbox is called category_tags, and a structured answer line repeats
    // its accept/prompt rows -- so each name keeps a LIST of values, in
    // document order. Keeping one value per name meant the last field's value
    // was compared against all of them, and a question with (say) the first of
    // its three tags ticked read as edited from the moment it loaded.
    function formSnapshot($form) {
        var values = {};
        $form.find('input, textarea, select').each(function () {
            var name = $(this).attr('name');
            if (!name) { return; }
            (values[name] = values[name] || []).push(fieldValue(this));
        });
        return values;
    }
    function snapshotEditForm() {
        initialValues = $editForm.length ? formSnapshot($editForm) : {};
    }
    snapshotEditForm();

    // What counts as "unchanged" is what this page would save if you saved it
    // without typing anything -- not the bytes the server sent. Rendering a
    // question in the rich editor and converting it back is not always
    // byte-identical to what was stored (a trailing space after an answer, the
    // order of nested markup in ~The _Title_~), and that difference appears the
    // moment you click into a field. Comparing against the served text called
    // that an edit: opening a question and touching nothing said there were
    // unsaved changes. So once the editors exist, run each one's own round trip
    // and take the snapshot from that.
    //
    // rich_editor.js enhances the fields in its own ready handler, which runs
    // after this one; a zero timeout lands after it.
    function rebaselineEditForm() {
        if (!$editForm.length) { return; }
        if (window.QemsRichEditor && window.QemsRichEditor.syncAllDown) {
            window.QemsRichEditor.syncAllDown();
        } else if (window.QemsRichEditor && window.QemsRichEditor.get) {
            $editForm.find('textarea[id]').each(function () {
                var reg = window.QemsRichEditor.get(this.id);
                if (reg && reg.syncDown) { reg.syncDown(); }
            });
        }
        snapshotEditForm();
    }

    function hasUnsavedChanges() {
        if (!$editForm.length) { return false; }
        return formDiffers($editForm, initialValues);
    }

    function formDiffers($form, initial) {
        var seen = {}, dirty = false;
        $form.find('input, textarea, select').each(function () {
            var name = $(this).attr('name');
            if (!name || !(name in initial)) { return; }
            var index = seen[name] = (seen[name] === undefined ? 0 : seen[name] + 1);
            // A field that was not there when the snapshot was taken (a row
            // added to a structured answer) is itself a change.
            if (initial[name][index] !== fieldValue(this)) { dirty = true; }
        });
        // ... and so is one that has gone (a row removed).
        Object.keys(initial).forEach(function (name) {
            var now = seen[name] === undefined ? 0 : seen[name] + 1;
            if (now < initial[name].length) { dirty = true; }
        });
        return dirty;
    }

    // ---- The save bar --------------------------------------------------
    //
    // Save sits at the top of the edit page, so by the time you have changed
    // something several screens down it is off the screen -- and the way to
    // save is to scroll back up and find it. This bar appears the moment the
    // form differs from what was loaded and rides under the top bar for the
    // rest of the page, so Save is always one click away.
    //
    // It saves by clicking the form's own button rather than submitting the
    // form itself: the page hangs checks off that button (the leading-bold
    // warning on a tossup, the rich editors' sync), and going around it would
    // skip them.
    function setupSaveBar() {
        var $form = $('#edit-tossup, #edit-bonus').first();
        if (!$form.length || !$editForm.length || !$form.is($editForm)) { return; }
        // Whichever save this person actually has: an editor gets the real
        // one, a writer on someone else's locked question gets "save as
        // suggested changes", and the bar says which it is.
        var $save = $form.find('.qmeta-save').first();
        var suggestion = false;
        if (!$save.length) {
            $save = $form.find('button[name="save_as_suggestion"]').first();
            suggestion = true;
        }
        if (!$save.length) { return; }

        var $bar = $(
            '<div class="q-savebar" hidden>' +
            '  <span class="q-savebar-label">Unsaved changes</span>' +
            '  <button type="button" class="button tiny primary q-savebar-save"></button>' +
            '</div>');
        $bar.find('.q-savebar-save')
            .text(suggestion ? 'Save as suggested changes' : 'Save')
            .on('click', function () { $save.trigger('click'); });
        // First thing in the content column, so it sticks under the top bar for
        // the whole page rather than only as far as the form reaches.
        var $host = $('.app-content').first();
        if ($host.length) { $host.prepend($bar); } else { $form.before($bar); }

        // A bonus opens in the unified editor, whose textarea carries no name
        // and so is invisible to the form-field comparison: it is only parsed
        // back into the per-part fields on submit. Watch it directly, or
        // editing a bonus the ordinary way would never raise the bar. Like the
        // named fields, its baseline is taken after its editor's round trip.
        var $unified = $('#unified-bonus-text');
        var unifiedInitial = null;

        var timer = null;
        function sync() {
            var dirty = hasUnsavedChanges() ||
                (unifiedInitial !== null && $unified.val() !== unifiedInitial);
            $bar.prop('hidden', !dirty);
        }
        function schedule() {
            clearTimeout(timer);
            // After the rich editor's own input handler has written through to
            // the textarea this reads.
            timer = setTimeout(sync, 200);
        }
        $form.on('input change', 'input, textarea, select', schedule);
        $form.on('input', '.rich-editor', schedule);
        // A submit can still be called off -- the missing-difficulty warning on
        // a bonus, the bolded-power one on a tossup -- so the bar is not taken
        // away on the way out; it is rechecked once the other handlers have had
        // their say. (On a save that goes through, the page reloads anyway.)
        $form.on('submit', schedule);
        setTimeout(function () {
            rebaselineEditForm();
            unifiedInitial = $unified.length ? $unified.val() : null;
            sync();
        }, 0);
    }
    setupSaveBar();

    // ---- Leaving with unsaved changes ------------------------------------
    //
    // Closing the tab, reloading, or following a link away from a question
    // being written or edited asks first if anything on it is unsaved.
    // Submitting the question's own form is how you save, so that never
    // asks -- unless another handler called the submit off.
    var leaveOk = false;
    function setupLeaveGuard() {
        var $form = $('#edit-tossup, #edit-bonus, #add-tossups, #add-bonuses').first();
        if (!$form.length || !$form.find('textarea').length) { return; }
        // The page came back from a save that failed: the form holds what
        // was typed, and none of it is stored.
        var failedSave = $form.is('[data-unsaved]');
        var $unified = $('#unified-bonus-text');
        var initial = null, unifiedInitial = null, submitting = false;

        function dirty() {
            if (failedSave) { return true; }
            if (initial === null) { return false; }
            return formDiffers($form, initial) ||
                (unifiedInitial !== null && $unified.val() !== unifiedInitial);
        }

        // Same baseline as the save bar: after the rich editors' round trip.
        setTimeout(function () {
            if ($form.is($editForm)) { rebaselineEditForm(); }
            else if (window.QemsRichEditor && window.QemsRichEditor.syncAllDown) {
                window.QemsRichEditor.syncAllDown();
            }
            initial = formSnapshot($form);
            unifiedInitial = $unified.length ? $unified.val() : null;
        }, 0);

        // Bound on the document so it runs after the form's own submit
        // handlers, any of which may still cancel the save.
        $(document).on('submit', function (e) {
            if (e.target === $form[0] && !e.isDefaultPrevented()) { submitting = true; }
        });

        // Deleted: there is nothing left to save the edits to.
        $(document).on('question-deleted', function () { leaveOk = true; });

        $(window).on('beforeunload', function (e) {
            if (submitting || leaveOk || !dirty()) { return; }
            e.preventDefault();
            if (e.originalEvent) { e.originalEvent.returnValue = ''; }
            return 'You have unsaved changes.';
        });
    }
    setupLeaveGuard();

    // Warn before posting a top-level comment if there are unsaved question changes
    $(document).on('submit', 'form:has(input[name="next"])', function (e) {
        if (hasUnsavedChanges()) {
            if (!confirm('You have unsaved changes to this question. Post comment anyway?')) {
                e.preventDefault();
                return false;
            }
            // Already asked; don't ask again on the way out.
            leaveOk = true;
            setTimeout(function () { leaveOk = false; }, 1000);
        }
    });

    // ========================================================================
    // 7. Comment Reply UI
    // ========================================================================

    // Re-render the current page via a GET navigation rather than location.reload():
    // on a page that was rendered by a POST (e.g. right after saving a question),
    // reload() repeats the POST and triggers the browser's "resend information?" prompt.
    function qemsGetReload() {
        window.location.assign(window.location.pathname + window.location.search);
    }

    // Refresh just the comments panel (edit tossup/bonus pages) in place so
    // adding/replying/resolving doesn't reload the whole page. Re-fetches the
    // current page and swaps in the server-rendered .comments markup (keeping
    // fidelity and the delegated action handlers). Returns true if it handled
    // the refresh; false (no .comments panel) lets callers fall back to a full
    // GET reload — doc view, packet grid, etc. don't have this sidebar.
    // The Comments button sits in the question's own action row, outside the
    // markup a refresh swaps, so its count has to be carried across by hand --
    // otherwise posting a comment leaves the button still reading the number
    // there was before it.
    function syncCommentCount($panel) {
        var $btn = $('.q-copy-tools .ec-open');
        if (!$btn.length) { return; }
        var n = $.trim($panel.find('.ec-count').first().text());
        $btn.text('Comments');
        if (n) { $btn.append(' ', $('<span class="qhead-count"></span>').text(n)); }
    }
    function qemsRefreshComments(done) {
        // The edit pages keep comments in a sidebar; the doc view has the same
        // thread markup in its packet-comments panel. Either can refresh in place.
        var SEL = '.edit-comments .comments, #packet-comments-body .comments';
        var $panel = $(SEL).first();
        if (!$panel.length) { return false; }
        $.get(window.location.pathname + window.location.search, function (html) {
            var $fresh = $(html).find(SEL).first();
            if ($fresh.length) { $panel.html($fresh.html()); syncCommentCount($panel); }
            else { qemsGetReload(); }
            if (typeof done === 'function') { done(); }
        }).fail(function () { qemsGetReload(); });
        return true;
    }
    window.qemsRefreshComments = qemsRefreshComments;

    // Post a new top-level comment (tossup/bonus/packet) via AJAX. Avoids the
    // django_comments security form, whose timestamp expires on a long-open tab
    // (which produced a "bad request" when adding a comment).
    $(document).on('click', '.comment-submit', function (e) {
        e.preventDefault();
        var $form = $(this).closest('.add-comment-form');
        var text = $.trim($form.find('.new-comment-text').val());
        if (!text) { return; }
        var $btn = $(this);
        $btn.prop('disabled', true);
        $.post('/post_comment/', {
            target_type: $form.data('target-type'),
            target_id: $form.data('target-id'),
            qset_id: $form.data('qset-id'),
            comment_text: text
        }, function (response) {
            var json = $.parseJSON(response);
            if (json.success) {
                $form.find('.new-comment-text').val('');
                if (!qemsRefreshComments()) { qemsGetReload(); }
                $btn.prop('disabled', false);
            }
            else { alert(json.message || 'Could not post comment.'); $btn.prop('disabled', false); }
        }).fail(function () { $btn.prop('disabled', false); });
    });

    // Ctrl/Cmd+Enter in any comment box submits it (finds the nearby Post button).
    $(document).on('keydown',
        'textarea[name="comment"], textarea.reply-text, textarea.new-comment-text, textarea.edit-comment-text, .doc-comment-box textarea',
        function (e) {
            if (!(e.ctrlKey || e.metaKey)) { return; }
            if (e.key !== 'Enter' && e.keyCode !== 13) { return; }
            e.preventDefault();
            var $ta = $(this), $btn = $();
            if ($ta.closest('.add-comment-form').length) { $btn = $ta.closest('.add-comment-form').find('.comment-submit'); }
            else if ($ta.closest('.comment-edit-form').length) { $btn = $ta.closest('.comment-edit-form').find('.save-comment-edit'); }
            else if ($ta.closest('.reply-form').length) { $btn = $ta.closest('.reply-form').find('.post-reply'); }
            else if ($ta.closest('.doc-comment-box').length) {
                // Doc view: new comment, reply, and edit boxes all share this class.
                $btn = $ta.closest('.doc-comment-box')
                          .find('.doc-comment-post, .doc-reply-post, .doc-edit-save');
            }
            else { $btn = $ta.closest('form').find('input[type=submit], button[type=submit]'); }
            $btn.first().trigger('click');
        });

    // Toggle a comment's resolved status
    $(document).on('click', '.resolve-toggle', function (e) {
        e.preventDefault();
        var id = $(this).data('comment-id');
        $.post('/resolve_comment/', { comment_id: id }, function () {
            if (!qemsRefreshComments()) { qemsGetReload(); }
        });
    });

    // Toggle reply form visibility
    $(document).on('click', '.reply-toggle', function (e) {
        e.preventDefault();
        var commentId = $(this).data('comment-id');
        var $form = $('#reply-form-' + commentId);
        $form.toggle();
        if ($form.is(':visible')) {
            $form.find('.reply-text').focus();
        }
    });

    // Cancel reply
    $(document).on('click', '.cancel-reply', function (e) {
        e.preventDefault();
        var $form = $(this).closest('.reply-form');
        $form.find('.reply-text').val('');
        $form.hide();
    });

    // ---- The folded category-tag panel ----
    // A tagged question shows its tags and keeps the picker folded; these open
    // it and put it away again. The checkboxes are in the form either way, so
    // folding never changes what a save writes.
    $(document).on('click', '.qtags-expand', function (e) {
        e.preventDefault();
        var $panel = $(this).closest('.qtags-panel');
        $panel.find('.qtags-compact').hide();
        $panel.find('.qtags-full').prop('hidden', false);
    });

    $(document).on('click', '.qtags-collapse', function (e) {
        e.preventDefault();
        var $panel = $(this).closest('.qtags-panel');
        $panel.find('.qtags-full').prop('hidden', true);
        $panel.find('.qtags-compact').show();
        // What it now carries, without a reload: the chips are the ticked boxes.
        // The tag's name is the label's own text; its progress note is in a
        // <small> of its own, which is why this reads the text nodes rather
        // than the whole label.
        var names = $panel.find('.qtags-full input[name=category_tags]:checked')
            .map(function () {
                return $.trim($(this).parent().contents().filter(function () {
                    return this.nodeType === 3;
                }).text());
            })
            .get();
        if (names.length) {
            var $chips = $panel.find('.qtags-chosen').empty();
            names.forEach(function (name) {
                $('<span class="qtags-chip"></span>').text(name).appendTo($chips);
            });
        } else {
            // Nothing ticked any more: the picker is the only sensible view.
            $panel.find('.qtags-compact').hide();
            $panel.find('.qtags-full').prop('hidden', false);
        }
    });

    // ---- Show or hide the comment column ----
    //
    // The column is not given width when there is nothing in it (see
    // .edit-layout-solo), and can be put away when there is. The choice is
    // remembered across questions: someone working down a set who wants the
    // width should not have to close the column on every one of them. A
    // question with no comments still opens closed whatever the preference,
    // since there is nothing to show.
    var COMMENTS_KEY = 'qx_comments_hidden';

    function rememberComments(hidden) {
        try { window.localStorage.setItem(COMMENTS_KEY, hidden ? '1' : '0'); }
        catch (e) { /* private mode: the choice just does not outlive the page */ }
    }

    function commentsHiddenPref() {
        try { return window.localStorage.getItem(COMMENTS_KEY) === '1'; }
        catch (e) { return false; }
    }

    $(document).on('click', '.ec-open', function (e) {
        e.preventDefault();
        // The button is always in the row, so it is also how the column is
        // put away again.
        if (!$('.edit-layout').hasClass('edit-layout-solo')) {
            $('.edit-layout').addClass('edit-layout-solo');
            rememberComments(true);
            return;
        }
        $('.edit-layout').removeClass('edit-layout-solo');
        rememberComments(false);
        var $box = $('.edit-comments .new-comment-text').first();
        if ($box.length) {
            $box[0].scrollIntoView({block: 'nearest'});
            $box.focus();
        }
    });

    $(document).on('click', '.ec-hide', function (e) {
        e.preventDefault();
        $('.edit-layout').addClass('edit-layout-solo');
        rememberComments(true);
    });

    // Apply the remembered choice to a page that rendered the column open.
    if (commentsHiddenPref()) { $('.edit-layout').addClass('edit-layout-solo'); }

    // ---- Edit your own comment, in place ----
    // The rendered comment carries the raw markup in data-raw, so the editor
    // starts from what was typed rather than the formatted HTML.
    function commentTextEl($item) {
        return $item.find('.comment-body, .comment-strikeable').first();
    }

    $(document).on('click', '.edit-comment-toggle', function (e) {
        e.preventDefault();
        var $item = $(this).closest('.comment-item');
        if ($item.find('> .comment-edit-form').length) { return; }
        var $text = commentTextEl($item);
        var $form = $('<div class="comment-edit-form">' +
            '<textarea rows="3" class="edit-comment-text"></textarea>' +
            '<button class="button small primary save-comment-edit">Save</button> ' +
            '<button class="button small secondary cancel-comment-edit">Cancel</button></div>');
        $form.find('textarea').val($text.attr('data-raw') || $.trim($text.text()));
        $text.hide();
        $(this).closest('.comment-actions').after($form);
        $form.find('textarea').focus();
    });

    $(document).on('click', '.cancel-comment-edit', function (e) {
        e.preventDefault();
        var $form = $(this).closest('.comment-edit-form');
        commentTextEl($form.closest('.comment-item')).show();
        $form.remove();
    });

    $(document).on('click', '.save-comment-edit', function (e) {
        e.preventDefault();
        var $form = $(this).closest('.comment-edit-form');
        var $item = $form.closest('.comment-item');
        var text = $.trim($form.find('textarea').val());
        if (!text) { return; }
        var $btn = $(this).prop('disabled', true);
        $.post('/edit_comment/', { comment_id: $item.data('comment-id'), comment_text: text },
            function (response) {
                var json;
                try { json = (typeof response === 'string') ? JSON.parse(response) : response; }
                catch (err) { json = null; }
                if (!json || !json.success) {
                    alert((json && json.message) || 'Could not save the comment.');
                    $btn.prop('disabled', false);
                    return;
                }
                commentTextEl($item).attr('data-raw', json.text).html(json.html).show();
                $form.remove();
            }).fail(function () {
                alert('Could not save the comment.');
                $btn.prop('disabled', false);
            });
    });

    // ========================================================================
    // 8. @mention autocomplete for comment boxes
    // ========================================================================

    (function () {
        var qsetId = window.QEMS_QSET_ID;
        if (!qsetId) { return; }
        // Every box a comment can be written in, the anchored-comment popover
        // (edit_tossup / edit_bonus) included -- an @mention has to work
        // wherever the comment is typed, not only in the thread at the bottom.
        var SEL = 'textarea[name="comment"], textarea.reply-text, textarea.new-comment-text, textarea.edit-comment-text, textarea.anchor-comment-text, .doc-comment-box textarea';
        var members = null, loading = false;
        var $dd = $('<div class="mention-dropdown" style="display:none;"></div>').appendTo('body');
        var activeTa = null, matchStart = -1;

        function loadMembers(cb) {
            if (members) { cb(); return; }
            if (loading) { return; }
            loading = true;
            $.getJSON('/set_members/' + qsetId + '/', function (data) {
                members = (data && data.members) || [];
                loading = false;
                cb();
            });
        }
        function hide() { $dd.hide(); activeTa = null; matchStart = -1; }

        function showFor(ta) {
            var before = ta.value.slice(0, ta.selectionStart);
            var m = before.match(/@([\w.\-]*)$/);
            if (!m) { hide(); return; }
            var token = m[1].toLowerCase();
            matchStart = ta.selectionStart - m[0].length;
            var matches = members.filter(function (mem) {
                return mem.username.toLowerCase().indexOf(token) !== -1 ||
                       mem.name.toLowerCase().indexOf(token) !== -1;
            }).slice(0, 8);
            if (!matches.length) { hide(); return; }
            $dd.empty();
            matches.forEach(function (mem, i) {
                $('<div class="mention-item">')
                    .toggleClass('active', i === 0)
                    .attr('data-username', mem.username)
                    .html('<strong></strong> <span class="mention-username"></span>')
                    .find('strong').text(mem.name).end()
                    .find('.mention-username').text('@' + mem.username).end()
                    .appendTo($dd);
            });
            var off = $(ta).offset();
            $dd.css({ left: off.left, top: off.top + $(ta).outerHeight(),
                      minWidth: Math.max(220, $(ta).outerWidth()) }).show();
            activeTa = ta;
        }

        function pick($item) {
            if (!activeTa || !$item || !$item.length) { return; }
            var username = $item.attr('data-username');
            var ta = activeTa, val = ta.value, pos = ta.selectionStart;
            var insert = '@' + username + ' ';
            ta.value = val.slice(0, matchStart) + insert + val.slice(pos);
            var newPos = matchStart + insert.length;
            ta.selectionStart = ta.selectionEnd = newPos;
            $(ta).trigger('input');
            hide();
            ta.focus();
        }

        $(document).on('input', SEL, function () {
            var ta = this;
            loadMembers(function () { showFor(ta); });
        });
        $(document).on('keydown', SEL, function (e) {
            if (!$dd.is(':visible')) { return; }
            var $items = $dd.find('.mention-item');
            var idx = $items.index($items.filter('.active'));
            if (e.key === 'ArrowDown') { e.preventDefault(); idx = Math.min(idx + 1, $items.length - 1); }
            else if (e.key === 'ArrowUp') { e.preventDefault(); idx = Math.max(idx - 1, 0); }
            else if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); pick($items.eq(idx < 0 ? 0 : idx)); return; }
            else if (e.key === 'Escape') { hide(); return; }
            else { return; }
            $items.removeClass('active');
            $items.eq(idx).addClass('active');
        });
        $(document).on('mousedown', '.mention-item', function (e) {
            e.preventDefault();
            pick($(this));
        });
        $(document).on('blur', SEL, function () { setTimeout(hide, 150); });
    })();

    // Post reply via AJAX
    $(document).on('click', '.post-reply', function (e) {
        e.preventDefault();
        var $btn = $(this);
        var parentId = $btn.data('parent-id');
        var qsetId = $btn.data('qset-id');
        var $form = $btn.closest('.reply-form');
        var commentText = $form.find('.reply-text').val().trim();

        if (!commentText) return;

        if (hasUnsavedChanges()) {
            if (!confirm('You have unsaved changes to this question. Post reply anyway?')) {
                return;
            }
        }

        $.post('/reply_to_comment/', {
            parent_id: parentId,
            comment_text: commentText,
            qset_id: qsetId
        }, function (response) {
            var json_response = $.parseJSON(response);
            var ok = (json_response['message_class'] || '').indexOf('success') >= 0;
            // On success, refresh the comments panel in place (no page reload).
            if (ok && qemsRefreshComments()) { return; }
            var dialog = $('#info-dialog').dialog({
                modal: true,
                buttons: {
                    Ok: function () {
                        $(this).dialog('close');
                        if (!(ok && qemsRefreshComments())) { qemsGetReload(); }
                    }
                }
            });
            dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
            dialog.dialog('open');
        });
    });
});
