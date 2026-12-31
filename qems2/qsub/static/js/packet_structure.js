/* The tournament type choice and a custom set's packet structure, on the create
   page and /packet_structure/. See packet_structure.py for what is saved. */
$(function () {
    'use strict';
    var data = JSON.parse(document.getElementById('ps-data').textContent);
    var $form = $('#ps-value').closest('form'), $list = $('#ps-sections');
    var types = {};
    data.rowTypes.forEach(function (t) { types[t.key] = t; });
    var parts = data.parts;
    var sections = data.sections.map(function (s) {
        return { name: s.name || '', rows: (s.rows || []).filter(function (r) { return types[r.type]; }) };
    });
    data.sections.forEach(function (s) {
        (s.rows || []).forEach(function (r) { if (r.parts) { parts = r.parts; } });
    });

    function count(r) { return Math.max(0, parseInt(r.count, 10) || 0); }
    function newRow() { return { type: 'tossup', count: 1, powers: true }; }
    function tournament() { return $form.find('input[name="tournament_type"]:checked').val(); }

    /* {slot: how many a packet holds}, for the types the sections use */
    function held() {
        var out = {};
        sections.forEach(function (s) {
            s.rows.forEach(function (r) {
                types[r.type].slots.forEach(function (slot) { out[slot] = (out[slot] || 0) + count(r); });
            });
        });
        return out;
    }

    function button(label, text, disabled) {
        return $('<button type="button" class="ps-btn">').text(text).attr('aria-label', label)
            .attr('title', label).prop('disabled', !!disabled);
    }

    function drawRow(section, r) {
        var type = types[r.type], $row = $('<div class="ps-row">');
        $('<input type="number" min="0" max="100" aria-label="How many">').val(r.count)
            .on('input', function () { r.count = this.value; sync(); }).appendTo($row);
        var $type = $('<select aria-label="Question type">');
        data.rowTypes.forEach(function (t) { $('<option>').val(t.key).text(t.label).appendTo($type); });
        $type.val(r.type).on('change', function () {
            r.type = this.value;
            r.powers = types[r.type].powered;
            draw();
        }).appendTo($row);
        if (r.type === 'lightning') {
            // One length for the whole set: every lightning row shows the same number.
            $('<label>').append($('<input type="number" min="1" max="20" class="ps-parts">').val(parts)
                .on('input', function () {
                    parts = this.value;
                    $list.find('.ps-parts').not(this).val(parts);
                    sync();
                }), document.createTextNode('parts each')).appendTo($row);
        }
        if (type.powered) {
            $('<label>').append($('<input type="checkbox">').prop('checked', !!r.powers)
                .on('change', function () { r.powers = this.checked; sync(); }),
                document.createTextNode('Powers')).appendTo($row);
        }
        if (section.rows.length > 1) {
            button('Remove these questions', '×').on('click', function () {
                section.rows.splice(section.rows.indexOf(r), 1);
                draw();
            }).appendTo($row);
        }
        return $row;
    }

    function draw() {
        $list.empty();
        sections.forEach(function (s, i) {
            var $s = $('<div class="ps-section" role="group">').appendTo($list);
            var $head = $('<div class="ps-head">').appendTo($s);
            $('<input type="text" class="ps-name" maxlength="60" aria-label="Section name">').val(s.name)
                .on('input', function () { s.name = this.value; sync(); }).appendTo($head);
            function move(by) {
                return function () {
                    sections.splice(i + by, 0, sections.splice(i, 1)[0]);
                    draw();
                };
            }
            $head.append(button('Move up', '↑', i === 0).on('click', move(-1)),
                button('Move down', '↓', i === sections.length - 1).on('click', move(1)),
                button('Remove section', '×').on('click', function () { sections.splice(i, 1); draw(); }));
            var $rows = $('<div class="ps-rows">').appendTo($s);
            s.rows.forEach(function (r) { $rows.append(drawRow(s, r)); });
            $('<button type="button" class="ps-link">').text('+ Add questions').on('click', function () {
                s.rows.push(newRow());
                draw();
            }).appendTo($rows);
        });
        sync();
    }

    /* The special types' tiebreaker and extra boxes, there only while used */
    function drawCounts(used) {
        $form.find('[data-counts]').each(function () {
            var $group = $(this), prefix = $group.data('counts') + '_';
            data.slots.forEach(function (slot) {
                var $label = $group.children('[data-slot="' + slot + '"]');
                if (!$label.length && used.indexOf(slot) >= 0) {
                    $label = $('<label>').attr('data-slot', slot).append(
                        $('<input type="number" min="0">').attr('name', prefix + slot)
                            .val((data.posted || {})[prefix + slot] || 0),
                        document.createTextNode(' ' + data.names[slot][1])).appendTo($group);
                }
                $label.toggle(used.indexOf(slot) >= 0);
            });
        });
    }

    function sync() {
        var type = tournament(), custom = type === 'custom', counts = held();
        var used = custom ? data.slots.filter(function (s) { return s in counts; })
            : type === 'tossup' ? ['tossup'] : ['tossup', 'bonus'];
        $form.find('[data-structure="custom"]').prop('hidden', !custom);
        $form.find('[data-structure="plain"]').prop('hidden', custom);
        $form.toggleClass('cqs-no-bonuses', type === 'tossup');
        // A hidden box can't show why it stops the form from being sent.
        $form.find('[data-structure="plain"] input').prop('disabled', custom);
        $list.find('input, select').prop('disabled', !custom);
        drawCounts(used);
        $('#ps-summary').text(used.map(function (s) {
            return counts[s] + ' ' + data.names[s][counts[s] === 1 ? 0 : 1];
        }).join(' · '));
        $('#ps-value').val(custom ? JSON.stringify(sections.map(function (s) {
            return { name: s.name, rows: s.rows.map(function (r) {
                var out = { type: r.type, count: r.count, powers: !!r.powers };
                if (r.type === 'lightning') { out.parts = parts; }
                return out;
            }) };
        })) : '');
    }

    /* Custom starts from what the page said until then */
    function begin() {
        var tu = $form.find('[name="packet_size_tu"]').val() || 20;
        var bs = $form.find('[name="packet_size_bs"]').val() || 0;
        var rows = String(tu) === String(bs) ? [{ type: 'both', count: tu, powers: true }]
            : [{ type: 'tossup', count: tu, powers: true }];
        if (rows[0].type === 'tossup' && +bs) { rows.push({ type: 'bonus', count: bs }); }
        sections = [{ name: 'Section 1', rows: rows }];
    }

    $form.on('change', 'input[name="tournament_type"]', function () {
        if (tournament() === 'custom' && !sections.length) { begin(); }
        draw();
    });
    $('#ps-add-section').on('click', function () {
        sections.push({ name: 'Section ' + (sections.length + 1), rows: [newRow()] });
        draw();
        $list.find('.ps-name').last().trigger('focus').trigger('select');
    });

    window.QemsStructure = {
        load: function (from, length) {
            sections = JSON.parse(JSON.stringify(from));
            parts = length || parts;
            $form.find('input[name="tournament_type"][value="custom"]').prop('checked', true);
            draw();
        }
    };
    draw();
});
