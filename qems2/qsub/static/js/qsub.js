// Resolved comments stay out of sight until someone asks to see them, page by
// page: nothing remembers the choice, so the next question opens with them
// hidden again. A class on <html> rather than on the comment list, because the
// list is swapped for a fresh copy whenever a comment is posted or resolved.
$(document).on('click', '.resolved-toggle', function (e) {
    e.preventDefault();
    document.documentElement.classList.toggle('qx-show-resolved');
});

$(function () {

    var csrftoken = $.cookie('csrftoken');

    function csrfSafeMethod(method) {
        // these HTTP methods do not require CSRF protection
        return (/^(GET|HEAD|OPTIONS|TRACE)$/.test(method));
    }

    $.ajaxSetup({
        beforeSend: function(xhr, settings) {
            if (!csrfSafeMethod(settings.type) && !this.crossDomain) {
                xhr.setRequestHeader("X-CSRFToken", csrftoken);
            }
        }
    });

    /* to be deprecated
    // Set up adding rows on /edit_distribution/
    $('#add-rows').click(function() {
        var current = parseInt($('#id_distentry-INITIAL_FORMS')[0].value),
            next = current + 1;
        $('#distribution-table tbody > tr:last').clone(true).insertAfter('#distribution-table tbody > tr:last');
        $('#distribution-table tbody > tr:last input').each(function() {
            var current_id = $(this).attr('id');
            $(this).attr('id', current_id.replace(current, next));
        });
        //var num_rows = $('#num-rows').val();
        //add_rows();
    });*/

    // Set up sorting for all tables w/ tablesorter class.
    // NOTE: widthFixed is intentionally off. It freezes column widths measured
    // at init, but tables inside an inactive tab (display:none, e.g. Recent
    // Comments) measure as content-sized and then never expand to fill the
    // page when the tab is shown. Without it, tables follow their CSS width.
    //
    // Our timestamps read "06-11-26 20:54 PM". No browser parses a 24-hour time
    // with a PM on it, so the sorter took every afternoon for the same moment.
    // Hand it the digits in year-first order instead.
    function sortText(cell) {
        var text = $.trim(cell.textContent);
        var stamp = /^(\d\d)-(\d\d)-(\d\d) (\d\d):(\d\d)( [AP]M)?$/i.exec(text);
        return stamp ? stamp[3] + stamp[1] + stamp[2] + stamp[4] + stamp[5] : text;
    }
    // The sorter guesses a column's type from its first filled cell, so an
    // answer that happens to look like a number or a date made the whole column
    // sort as one. The question tables' worded columns say what they are.
    var WORDED = ['author', 'preview', 'answer', 'category', 'tags', 'packet', 'comments']
        .map(function(key) { return '.qtable-col-' + key; }).join(',');
    $('table.tablesorter').each(function() {
        var headers = {};
        $(this).find('thead th').each(function(i) {
            if ($(this).is(WORDED)) { headers[i] = {sorter: 'text'}; }
        });
        $(this).tablesorter({widthFixed: false, textExtraction: sortText, headers: headers});

        // Length starts with the longest. The sorter has one starting order for
        // a whole table; an odd `count` is what makes a header's next click
        // descending. Sorting by another column starts it over.
        var table = this;
        var $length = $(this).find('thead th').filter(function() {
            return $.trim($(this).text()) === 'Length';
        });
        function longestFirst() {
            $length.each(function() {
                var column = this.column;
                var sorted = _.some(table.config.sortList, function(s) { return s[0] === column; });
                if (!sorted) { this.count = 1; }
            });
        }
        if ($length.length) {
            longestFirst();
            $(this).on('sortEnd', longestFirst);
        }
    });

    // Make columns of some tables the same width
    function match_table(source,dest) {
        var cols = [];
        $(source).find('th').each(function() {
            cols.push($(this).width());
        });
        cols.reverse();
        $(dest).find('th').each(function() {
            $(this).width(cols.pop());
        });
    }

    match_table('#tossup-table','#bonus-table');
    match_table('#category-tossup-table','#category-bonus-table');
    match_table('#packet-tossup-table','#packet-bonus-table');
    match_table('#bulk-change-tossup-table','#bulk-change-bonus-table');

    // $("#tossup-table").trigger("destroy", [false, function(){
    //     $('#tossup-table').tablesorter({
    //         dateFormat : "mmddyyyy",
    //         headers: { 
    //             6: { sorter: 'shortDate'},
    //             7: { sorter: 'shortDate'}
    //         }
    //     });
    // }]);
    // 
    // 
    // $("#comments-table").trigger("destroy", [false, function(){
    //     $('#comments-table').tablesorter({
    //         dateFormat : "mmddyyyy",
    //         headers: { 
    //             3: { sorter: 'shortDate'}
    //         }
    //     });
    // }]);


    //$('#comments-table').tablesorter({
    //    headers: { 3: { sorter: 'shortDate'} }
    //});

    
    // $('#tossup-pager').css({cursor: "pointer", position: "relative", top: "0px"});

    // $('#bonus-table').tablesorter().tablesorterPager({container: $("#bonus-pager")});
    // $('#bonus-pager').css({cursor: "pointer", position: "relative", top: "0px"});

    // Set up autofocus on /type_questions/ & /add_tossups/
    $('form#type-questions #id_questions').focus();
    $('form#add-tossups #id_tossup_text').focus();

    // Open all
    $('.button.open-all').click(function() {
        var selector = _.rest($(this).attr('class').split(/\s+/), 3);
        console.log(selector);
        var links = [];

        _.each(selector, function(element, index, list) {
            $("table[id*='" + element + "'] a").each(function() {
                links.push($(this).attr('href'));
            });
        });
        _.each(_.uniq(links), function(element, index, list) {
            window.open(element);
        });
    });

    /*$('#id_player_to_add').autocomplete({
    source: "/find_player/?tour_id=" + $('#tour_id').val() + $(this).val(),
    select: function(event, ui) {
        $('#id_player_to_add').val(ui.item.label);
        $('#id_hd_player_to_add').val(ui.item.value);

        return false;
    }
    }),

    $('#id_teammate_to_add').autocomplete({
    source: "/find_teammate/?team_id=" + $('#team_id').val() + $(this).val(),
    select: function(event, ui) {
        $('#id_teammate_to_add').val(ui.item.label);
        $('#id_hd_teammate_to_add').val(ui.item.value);

        return false;
    }
    })*/

    $('.delete_tossup').click(function(e) {
        e.preventDefault();
        var result = confirm("Delete this tossup? This can't be undone.");
        if (result == true) {
            var qset_id = $(this).attr('qset-id');
            $.post('/delete_tossup/', {tossup_id: $(this).attr('value')}, function (response) {
                var json_response = $.parseJSON(response);
                // Gone: straight back to the set, which says so. Only a
                // refusal stays here to be read.
                if (/success/.test(json_response['message_class'] || '')) {
                    $(document).trigger('question-deleted');
                    window.location.replace('/edit_question_set/' + qset_id + '/?deleted=tossup');
                    return;
                }
                var dialog = $('#info-dialog').empty().dialog({
                    modal: true,
                    buttons: {
                        Ok: function() { $(this).dialog('close'); }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    $('.delete_bonus').click(function(e) {
        e.preventDefault();
        var result = confirm("Delete this bonus? This can't be undone.");
        if (result == true) {
            var qset_id = $(this).attr('qset-id');
            $.post('/delete_bonus/', {bonus_id: $(this).attr('value')}, function (response) {
                var json_response = $.parseJSON(response);
                // Gone: straight back to the set, which says so. Only a
                // refusal stays here to be read.
                if (/success/.test(json_response['message_class'] || '')) {
                    $(document).trigger('question-deleted');
                    window.location.replace('/edit_question_set/' + qset_id + '/?deleted=bonus');
                    return;
                }
                var dialog = $('#info-dialog').empty().dialog({
                    modal: true,
                    buttons: {
                        Ok: function() { $(this).dialog('close'); }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    $('.delete_packet').click(function(e) {
        e.preventDefault();
        var result = confirm("Delete this packet? Its questions are kept and go back to unpacketized.");
        if (result == true) {
            var $row = $(this).closest('tr');
            $.post('/delete_packet/', {packet_id: $(this).attr('value')}, function (response) {
                var json_response = $.parseJSON(response);
                // Stay on the Packets tab and take the row out, rather than
                // going back to the set's front page (which is where this
                // used to land you). No reload: the page may be the result of
                // a POST, and reloading it would submit that again.
                if (/success/.test(json_response['message_class'] || '')) { $row.remove(); }
                var dialog = $('#info-dialog').empty().dialog({
                    modal: true,
                    buttons: {
                        Ok: function() {
                            $(this).dialog('close');
                        }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    $('.delete_writer').click(function(e) {
        e.preventDefault();
        var result = confirm("You are about to remove this writer from the set! Are you sure that you want to do that?");
        if (result == true) {
            var qset_id = $(this).attr('qset-id');
            $.post('/delete_writer/', {writer_id: $(this).attr('value'), qset_id: $(this).attr('qset-id')}, function (response) {
                var json_response = $.parseJSON(response);
                var dialog = $('#info-dialog').dialog({
                    modal: true,
                    buttons: {
                        Ok: function() {
                            $(this).dialog('close');
                            window.location.replace('/edit_question_set/' + qset_id);
                        }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    $('.delete_editor').click(function(e) {
        e.preventDefault();
        var result = confirm("You are about to remove this editor from the set! Are you sure you want to do that?");
        if (result == true) {
            var qset_id = $(this).attr('qset-id');
            $.post('/delete_editor/', {editor_id: $(this).attr('value'), qset_id: $(this).attr('qset-id')}, function (response) {
                var json_response = $.parseJSON(response);
                var dialog = $('#info-dialog').dialog({
                    modal: true,
                    buttons: {
                        Ok: function() {
                            $(this).dialog('close');
                            window.location.replace('/edit_question_set/' + qset_id);
                        }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    $('.delete_co_owner').click(function(e) {
        e.preventDefault();
        var result = confirm("You are about to remove this co-owner from the set! Are you sure you want to do that?");
        if (result == true) {
            var qset_id = $(this).attr('qset-id');
            $.post('/delete_co_owner/', {co_owner_id: $(this).attr('value'), qset_id: $(this).attr('qset-id')}, function (response) {
                var json_response = $.parseJSON(response);
                var dialog = $('#info-dialog').dialog({
                    modal: true,
                    buttons: {
                        Ok: function() {
                            $(this).dialog('close');
                            window.location.replace('/edit_question_set/' + qset_id);
                        }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    // Writers and Editors tab: change a member's role in place (owners only).
    // On success the page is fetched again with a GET, since the row's
    // Remove link and tag cell depend on the role; on failure the select goes
    // back to what it was.
    $('.member-role-select').each(function() {
        $(this).data('was', $(this).val());
    }).change(function() {
        var $sel = $(this);
        var qset_id = $sel.data('qset-id');
        $sel.prop('disabled', true);
        $.post('/change_set_role/', {qset_id: qset_id, writer_id: $sel.data('writer-id'), role: $sel.val()})
            .done(function(data) {
                if (data.ok) {
                    window.location.replace('/edit_question_set/' + qset_id + '/');
                    return;
                }
                $sel.val(data.role || $sel.data('was')).prop('disabled', false);
                var dialog = $('#info-dialog').dialog({
                    modal: true,
                    buttons: {Ok: function() { $(this).dialog('close'); }}
                });
                dialog.empty().append($('<div class="alert-box warning">').text(data.message));
                dialog.dialog('open');
            })
            .fail(function() {
                $sel.val($sel.data('was')).prop('disabled', false);
            });
    });

    // Delegated so the handler still fires on comments inserted by an in-place
    // comments refresh (edit tossup/bonus). Deletes immediately — no confirm:
    // the comment is only hidden, and the question's History page keeps it, so
    // this is recoverable rather than destructive. On the edit pages we remove
    // the comment node directly; elsewhere the page is reloaded.
    $(document).on('click', '.delete_comment', function(e) {
        e.preventDefault();
        var $link = $(this);
        $.post('/delete_comment/', {comment_id: $link.attr('value'), qset_id: $link.attr('qset')}, function (response) {
            var $item = $link.closest('.comment-item');
            if ($item.length) {
                $item.fadeOut(150, function () { $(this).remove(); });
                return;
            }
            // A GET, not reload(): pages that render their own POST response
            // would re-submit the stale form and undo the delete.
            window.location.replace(window.location.pathname + window.location.search);
        });
    });

    $(document).on('click', '.delete_all_comments', function (e) {
        e.preventDefault();
        var $link = $(this);
        var result = confirm("Are you sure you want to delete all comments?  It can only be restored by a QEMS2 admin.");
        if (result == true) {
            $.post('/delete_all_comments/', { question_id: $link.attr('value'), qset_id: $link.attr('qset'), question_type: $link.attr('question-type'), }, function (response) {
                var json_response = $.parseJSON(response);
                var $list = $('.edit-comments .comments');
                if ($list.length) {
                    $list.find('.comment-item').fadeOut(150, function () { $(this).remove(); });
                    $link.remove();
                    return;
                }
                var dialog = $('#info-dialog').dialog({
                    modal: true,
                    buttons: {
                        Ok: function () {
                            $(this).dialog('close');
                            window.location.reload();
                        }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });


    $('.restore_tossup').click(function(e) {
        e.preventDefault();
        var result = confirm("Are you sure that you want to restore this question to this version?");
        if (result == true) {
            $.post('/restore_tossup/', {th_id: $(this).attr('value'), qset_id: $(this).attr('qset')}, function (response) {
                var json_response = $.parseJSON(response);
                var dialog = $('#info-dialog').dialog({
                    modal: true,
                    buttons: {
                        Ok: function() {
                            $(this).dialog('close');
                            window.location.reload();
                        }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    $('.restore_bonus').click(function(e) {
        e.preventDefault();
        var result = confirm("Are you sure that you want to restore this question to this version?");
        if (result == true) {
            $.post('/restore_bonus/', {bh_id: $(this).attr('value'), qset_id: $(this).attr('qset')}, function (response) {
                var json_response = $.parseJSON(response);
                var dialog = $('#info-dialog').dialog({
                    modal: true,
                    buttons: {
                        Ok: function() {
                            $(this).dialog('close');
                            window.location.reload();
                        }
                    }
                })
                dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                dialog.dialog('open');
            });
        }
    });

    $('.convert_tossup').click(function(e) {
        e.preventDefault();
        var result = confirm("Are you sure that you want to change this tossup's type?");
        if (result == true) {
            var qset_id = $(this).attr('qset-id');
            $.post('/convert_tossup/', { tossup_id: $(this).attr('value'), qset_id: $(this).attr('qset-id'), target_type: $(this).attr('target-type')}, function (response) {
                var json_response = $.parseJSON(response);
                var redirect_url = json_response['redirect_url'] || ('/edit_question_set/' + qset_id);
                window.location.replace(redirect_url);
            });
        }
    });

    $('.convert_bonus').click(function(e) {
        e.preventDefault();
        var result = confirm("Are you sure that you want to change this bonus' type?");
        if (result == true) {
            var qset_id = $(this).attr('qset-id');
            $.post('/convert_bonus/', {bonus_id: $(this).attr('value'), qset_id: $(this).attr('qset-id'), target_type: $(this).attr('target-type')}, function (response) {
                var json_response = $.parseJSON(response);
                var redirect_url = json_response['redirect_url'] || ('/edit_question_set/' + qset_id);
                window.location.replace(redirect_url);
            });
        }
    });
    
    $('.delete_set').click(function(e) {
        e.preventDefault();
        var result = confirm("Are you sure you want to delete this question set?");
        if (result == true) {
            var result2 = confirm("Seriously, you really want to delete this question set?");
            if (result2 == true) {
                $.post('/delete_set/', {qset_id: $(this).attr('value')}, function (response) {
                    var json_response = $.parseJSON(response);
                    var dialog = $('#info-dialog').dialog({
                        modal: true,
                        buttons: {
                            Ok: function() {
                                $(this).dialog('close');
                                window.location.replace('/main/');
                            }
                        }
                    })
                    dialog.append('<div class="' + json_response['message_class'] + '">' + json_response['message'] + '</div>');
                    dialog.dialog('open');
                });
            }
        }
    });    

    $('#upload-dialog').dialog({
        autoOpen: false,
        width: 600,
        height: 400,
        buttons: {
            Cancel: function() {
                $(this).dialog('close');
            },
            Ok: function() {
                $(this).find('form').submit();
            }
        }
    })

    $('#upload-questions').click(function () {
        $('#upload-dialog').dialog('open');
    })

});
