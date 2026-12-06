"""The question before Batch All Upstream: rows that are ∅ and may follow
one another forever (gtk_endless)."""

import pytest

# GTK is not installed on the CI runner: skip the module there
gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk  # noqa: E402

import gtk_endless  # noqa: E402
from .test_morphology import parameters

# a ∅ *h and a ∅ *e with no contexts take turns: *he, *hehe, …
ROWS = [('h0', '', 'C', 'h', 'h', '∅'), ('e0', '', 'V', 'e', 'e', '∅')]


def labels(dialog):
    """The labels of its message area that say something."""
    def walk(widget):
        if isinstance(widget, Gtk.Label) and widget.get_text():
            yield widget
        elif isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from walk(child)
    return list(walk(dialog.get_message_area()))


def test_the_dialog_names_the_rows_and_a_row_clicked_is_shown_and_cancels_the_run():
    params = parameters(ROWS)
    findings = gtk_endless.endless_findings({'P': params}, {'P': ['x', 'y']}, {'x', 'y'})
    assert [(proto, language, [([c.id for c in chain], round_) for chain, round_ in chains])
            for proto, language, chains in findings] == [('P', 'y', [(['h0', 'e0'], 'CV')])]
    shown, answers = [], []
    dialog = gtk_endless.endless_dialog(None, findings, lambda proto, c: shown.append((proto, c.id)))
    dialog.connect('response', lambda _dialog, answer: answers.append(answer))
    texts = [label.get_text() for label in labels(dialog)]
    assert texts[0] == 'This run may never end'
    assert texts[1] == ('Parsing y may never end. These rows are ∅ in y, so they take no text, '
                        'and can take turns at one place forever: *he, *hehe, *hehehe, … No '
                        'context or blocking row stops them, and the syllable canon allows CV CV …')
    assert texts[2] == 'y   h0 *h, e0 *e'
    labels(dialog)[2].emit('activate-link', '1')        # e0
    assert shown == [('P', 'e0')] and answers == [Gtk.ResponseType.CANCEL]
    dialog.destroy()


def test_a_table_with_no_such_rows_asks_nothing():
    assert gtk_endless.endless_findings({'P': parameters(ROWS[:1])}, {'P': ['x', 'y']},
                                        {'x', 'y'}) == []
