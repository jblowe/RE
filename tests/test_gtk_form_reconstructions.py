"""REgtk's Show all reconstructions of this form: in a form's menu (but
while a run goes), a popover at its row of every reconstruction the tables
as they are allow the form parsed alone, as the Isolates pane shows an
isolate's; a form fuzzying changes has those it gives as written, then
those fuzzying adds, under a heading each."""

import types

import pytest

gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

import RE
import REgtk
from tests.test_reconstructions_alone import project  # noqa: F401  (a fixture)


def found(project, language, glyphs):
    settings, tree, lexicons = project
    (form,) = [f for f in lexicons[language].forms if f.glyphs == glyphs]
    return RE.reconstructions_alone(form, settings.upstream_target, settings.upstream, tree,
                                    list(lexicons), limit=REgtk.IsolatesWidget.SHOWN + 1)


def shown(widget):
    """The rows, two deep: (text, [the texts under it])."""
    def text(row):
        return row[0].split(' =')[0]        # (P *tu = 4,2 …: its correspondences)
    return [(text(row), [text(below) for below in row.iterchildren()]) for row in widget.store]


def test_a_form_fuzzying_changes_has_a_heading_for_each(project):
    widget = REgtk.FormReconstructions(found(project, 'a', 'tu'))
    assert [text for text, _ in shown(widget)] == ['As written, tu  1', 'Fuzzied to ti  2 more']
    assert [below for _, below in shown(widget)] == [['P *tu'], ['P *ti', 'P *te']]
    window = Gtk.Window()
    window.add(widget)
    window.show_all()
    while Gtk.events_pending():
        Gtk.main_iteration()
    assert widget.view.row_expanded(Gtk.TreePath(1))      # (once shown)
    window.destroy()
    assert not widget.show_more(Gtk.TreePath(0))        # (a heading)


def test_a_form_it_does_not_change_has_its_reconstructions_alone(project):
    widget = REgtk.FormReconstructions(found(project, 'a', 'ti'))
    assert [text for text, _ in shown(widget)] == ['P *ti', 'P *te']


def window(project, running=False):
    settings, tree, lexicons = project
    return types.SimpleNamespace(
        settings=settings, read_tables=lambda: tree, mels=None, running=running,
        lexicons_widget=types.SimpleNamespace(norm=None),
        lexicon_languages=lambda: list(lexicons))


def test_the_menu_has_it_but_while_a_run_goes(project):
    key = ('a', 'tu', 'g1')
    assert REgtk.FormActions(window(project)).actions(key)[REgtk.SHOW_RECONSTRUCTIONS_LABEL]
    assert not REgtk.FormActions(window(project, running=True)).actions(key)[
        REgtk.SHOW_RECONSTRUCTIONS_LABEL]
    assert not REgtk.FormActions(window(project)).actions(('z', 'tu', 'g1'))[
        REgtk.SHOW_RECONSTRUCTIONS_LABEL]                # (no lexicon of z)


def test_it_pops_up_at_the_row_with_the_tables_as_they_are(project, monkeypatch):
    store = Gtk.ListStore(str)
    store.append(['tu'])
    view = Gtk.TreeView(model=store)
    view.append_column(Gtk.TreeViewColumn('Form', Gtk.CellRendererText(), text=0))
    view.set_cursor(Gtk.TreePath(0), None, False)
    popped = []

    class Popover:
        def __init__(self, relative_to, form, found):
            popped.append((relative_to, form.glyphs, [(type(key).__name__, len(recons))
                                                      for key, recons in found]))
        set_pointing_to = set_position = lambda self, _: None
        popup = lambda self: popped.append('up')
    monkeypatch.setattr(REgtk, 'form_reconstructions_popover', Popover)
    actions = REgtk.FormActions(window(project))
    actions.focused = (view, None)
    actions.actions(('a', 'tu', 'g1'))[REgtk.SHOW_RECONSTRUCTIONS_LABEL]()
    assert popped == [(view, 'tu', [('ModernForm', 1), ('FuzzyForm', 2)]), 'up']


def test_the_popover_says_when_there_are_none(project):
    form = RE.ModernForm('a', 'pa', 'g2', None)
    popover = REgtk.form_reconstructions_popover(Gtk.Label(), form, [])
    (box,) = popover.get_children()
    (head,) = box.get_children()
    assert head.get_text() == 'a pa ‘g2’: the tables give it no reconstruction'
