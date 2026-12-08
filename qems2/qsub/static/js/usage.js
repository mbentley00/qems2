/* Usage instrumentation (see qsub/usage.py).
 *
 * Reports which controls people click, change and submit, naming each one
 * only by identifiers the site's own markup gives it: data-track, id, name,
 * data-cmd / data-action, a class, or for a link the first segment of its
 * path. Never text, values, titles, hrefs beyond that segment, or anything
 * typed. The server drops any identifier containing a word that isn't in
 * the site's own templates or scripts.
 */
(function () {
    'use strict';
    var cfg = window.QEMS_USAGE;
    if (!cfg || !cfg.page || !window.JSON) return;

    var queue = [];
    var IDENT = /^[A-Za-z0-9_-]{1,64}$/;
    var CLICKABLE = 'a, button, summary, label, [role="button"], [role="tab"], [data-track],'
        + ' input[type="button"], input[type="submit"], input[type="checkbox"], input[type="radio"]';

    function ok(v) {
        if (!v || typeof v !== 'string') return null;
        v = v.replace(/\d+/g, '#');
        return IDENT.test(v.replace(/#/g, '0')) ? v : null;
    }

    function linkRoute(a) {
        var href = a.getAttribute('href');
        if (!href || href.charAt(0) === '#' || /^(javascript|mailto|tel):/i.test(href)) return null;
        try {
            var url = new URL(href, location.href);
            if (url.origin !== location.origin) return null;
            var seg = url.pathname.split('/')[1];
            return seg ? ok(seg) : 'home';
        } catch (e) { return null; }
    }

    function describe(el) {
        var v;
        if ((v = ok(el.getAttribute('data-track')))) return 'track:' + v;
        if ((v = ok(el.id))) return 'id:' + v;
        if ((v = ok(el.getAttribute('name')))) return 'name:' + v;
        if ((v = ok(el.getAttribute('data-cmd')))) return 'cmd:' + v;
        if ((v = ok(el.getAttribute('data-action')))) return 'action:' + v;
        if (el.tagName === 'A' && (v = linkRoute(el))) return 'link:' + v;
        var classes = (typeof el.className === 'string' ? el.className : '').split(/\s+/);
        for (var i = 0; i < classes.length; i++) {
            if (classes[i] && !/^(button|tiny|small|large|radius|round|secondary|primary|success|alert|disabled|active|expand|fa)$/.test(classes[i])
                && (v = ok(classes[i]))) return 'class:' + v;
        }
        return null;
    }

    function push(action, target) {
        if (!target) return;
        queue.push([action, target]);
        if (queue.length >= 30) flush();
    }

    function flush() {
        if (!queue.length) return;
        var body = JSON.stringify({ page: cfg.page, qset: cfg.qset || null, events: queue.splice(0, 40) });
        try {
            if (navigator.sendBeacon && navigator.sendBeacon('/usage/beacon/', new Blob([body], { type: 'text/plain' }))) return;
        } catch (e) { /* fall through */ }
        try {
            fetch('/usage/beacon/', { method: 'POST', body: body, credentials: 'same-origin', keepalive: true });
        } catch (e) { /* drop it */ }
    }

    document.addEventListener('click', function (e) {
        var el = e.target && e.target.closest ? e.target.closest(CLICKABLE) : null;
        if (!el) return;
        // A label's click is re-dispatched to its input; count the input's.
        if (el.tagName === 'LABEL' && el.control) return;
        push('click', describe(el));
    }, true);

    document.addEventListener('change', function (e) {
        var el = e.target;
        if (!el || el.tagName !== 'SELECT') return;
        push('change', describe(el));
    }, true);

    document.addEventListener('submit', function (e) {
        var form = e.target;
        if (!form || form.tagName !== 'FORM') return;
        var v = ok(form.getAttribute('data-track')) || ok(form.id) || ok(form.getAttribute('name'));
        var t = v ? 'form:' + v : null;
        if (!t) {
            var route = linkRoute({ getAttribute: function () { return form.getAttribute('action') || location.pathname; } });
            t = route ? 'form:' + route : null;
        }
        push('submit', t);
    }, true);

    // For features driven from script (keyboard shortcuts and the like):
    // window.qemsTrack('name') records "key track:name".
    window.qemsTrack = function (name, action) {
        var v = ok(name);
        if (v) push(action === 'click' ? 'click' : 'key', 'track:' + v);
    };

    setInterval(flush, 15000);
    document.addEventListener('visibilitychange', function () {
        if (document.visibilityState === 'hidden') flush();
    });
    window.addEventListener('pagehide', flush);
})();
