"""Why a form has no parse, in REgtk's Failed Parses pane (gtk_failures):
the segment marked red, and the popover that says why."""

import html
import re

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

import REgtk
import gtk_failures
from .test_boundaries import LANGUAGE
from .test_explain_failures import failed, unplaced_failure

RED = f'<span foreground="{gtk_failures.RED}" underline="error" underline_color="{gtk_failures.RED}">'


def text(markup):
    return html.unescape(re.sub('<[^>]+>', '', markup))


def test_the_segment_is_red_and_what_the_parse_did_not_reach_dimmed():
    failure = failed('paqa', [('q', 'i_', 'C', 'q', 'q')]).failure_whys
    assert gtk_failures.form_markup('paqa', failure) == f'pa{RED}q</span><span alpha="50%">a</span>'
    assert gtk_failures.form_markup('pata tik pa', failed('pata tik pa').failure_whys) == (
        f'pata ti{RED}k</span><span alpha="50%"> pa</span>')


def test_a_reading_the_morph_canon_cannot_place_dims_nothing():
    assert gtk_failures.form_markup('sitapa', unplaced_failure()) == f'{RED}si</span>tapa'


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
    assert text(gtk_failures.markup(pane.popover.explanation.head)).startswith(
        'After a, no row of x reads z')
