"""Why a form has no parse, in the Failed Parses pane: the facts a failed
parse keeps (parse_failures.Why), the segment marked red, and the popover
that says why (gtk_failures)."""

import html
import re

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

import RE
import REgtk
import gtk_failures
from gtk_failures import explain, plain
from .test_boundaries import parameters, LANGUAGE
from . import test_morphology

RED = f'<span foreground="{gtk_failures.RED}" underline="error" underline_color="{gtk_failures.RED}">'


def failed(form, rows=()):
    """The form, failed, of a run of the table of test_boundaries."""
    lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, form, 'gloss', 'x.1')])
    _, statistics = RE.project_back([lexicon], parameters(rows), RE.Statistics())
    (form,) = statistics.failed_parses
    return form


def text(markup):
    return html.unescape(re.sub('<[^>]+>', '', markup))


def said(failure):
    """What the popover says of failure, as text."""
    e = explain(LANGUAGE, failure)
    return (text(e.head), e.strip, [(plain(what), plain(why)) for what, why in e.items], e.read)


def test_a_row_refused_by_its_context_marks_what_it_would_read():
    form = failed('paqa', [('q', 'i_', 'C', 'q', 'q')])           # q after i only
    failure = form.failure_whys
    assert (failure.text, failure.before, gtk_failures.marked(failure)) == ('paqa', '', (2, 3))
    assert gtk_failures.form_markup('paqa', failure) == f'pa{RED}q</span><span alpha="50%">a</span>'
    assert said(failure) == ('The parse stopped at q: no row may read it here.', (),
                             [('q *q', 'needs i just before it, but here it follows a (a)')],
                             [('p', 'p'), ('a', 'a')])


def test_a_letter_no_row_reads_is_marked():
    failure = failed('paz').failure_whys
    assert gtk_failures.marked(failure) == (2, 3)
    assert said(failure) == ('After a, no row of x reads z, or anything longer from there.', (),
                             [], [('p', 'p'), ('a', 'a')])


def test_a_word_that_cannot_end_marks_its_last_segment_and_shows_its_syllables():
    failure = failed('patak').failure_whys
    assert gtk_failures.marked(failure) == (4, 5)
    assert said(failure) == (
        'The word can’t end after k.',
        (('p', 'C'), ('a', 'V'), ('t', 'C'), ('a', 'V'), ('k', 'C')),
        [('k *k', 'as C: CVCVC doesn’t fit the syllable canon')], [])


def test_in_a_phrase_the_word_that_cannot_end_is_named_and_the_words_after_it_dimmed():
    failure = failed('pata tik pa').failure_whys
    assert (failure.text, failure.before, gtk_failures.marked(failure)) == (
        'pata tik pa', 'pata ', (7, 8))
    assert gtk_failures.form_markup('pata tik pa', failure) == (
        f'pata ti{RED}k</span><span alpha="50%"> pa</span>')
    assert said(failure)[0] == 'The second word, tik, can’t end before the space.'


def test_a_parse_the_canon_stops_marks_where():
    failure = failed('apa').failure_whys
    assert gtk_failures.marked(failure) == (0, 1)
    assert said(failure)[:2] == ('The syllable canon stops the parse at a. No word may begin V.',
                                 (('a', 'V'),))


def test_a_listed_morph_the_morph_canon_cannot_place_is_marked_and_nothing_dimmed():
    params = test_morphology.parameters(morph=test_morphology.affixes(DIM=['si']))
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms['y'], next_map, blocked)
    statistics = RE.Statistics()
    assert tokenize('sitapa', statistics) == set()
    failure = statistics._pending_failure_whys
    assert gtk_failures.form_markup('sitapa', failure) == f'{RED}si</span>tapa'
    assert said(failure) == (
        'Every reading has si as DIM, which the morph canon has no place for.', (),
        [('*katapa', 'has DIM *ka where the morph canon has no place for it')], [])


def test_the_popover_shows_a_row_clicked_and_makes_an_exception():
    failure = failed('paqa', [('q', 'i_', 'C', 'q', 'q')]).failure_whys
    shown, made = [], []
    view = Gtk.Label()
    popover = gtk_failures.failure_popover(view, LANGUAGE, failure, shown.append,
                                           lambda: made.append(True))

    def widgets(widget, kind):
        if isinstance(widget, kind):
            yield widget
        if isinstance(widget, Gtk.Container):
            for child in widget.get_children():
                yield from widgets(child, kind)
    (link,) = [label for label in widgets(popover, Gtk.Label) if '<a href' in label.get_label()]
    link.emit('activate-link', '0')
    (button,) = widgets(popover, Gtk.Button)
    button.clicked()
    assert shown == ['q'] and made == [True]


def test_the_pane_marks_a_failed_form_and_pops_up_why():
    form = failed('paz')
    pane = REgtk.FailedParsesWidget()
    pane.populate([form])
    cell = Gtk.CellRendererText()
    pane._form_cell(None, cell, pane.store, pane.store.get_iter_first())
    assert cell.get_property('text') == 'paz'           # (markup sets text too)
    pane.explain(Gtk.TreePath(0))
    assert text(pane.popover.explanation.head).startswith('After a, no row of x reads z')
