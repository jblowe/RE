"""REgtk's Morphology sheet (in the table editor) and Families pane
(gtk_families), and what a run in REgtk does with a morphology."""

import pickle

import lxml.etree as ET
import pytest

gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')

import morphology
import RE
import REgtk
from gtk_families import FamiliesWidget, NO_MORPHOLOGY, NO_RUN, KIND, OBJECT, TEXT, SET, REFLEX
from utils import nfc
from .test_morphology import XML, LANGUAGES, a_morphology, describe, parameters


class StatusBar:
    def __init__(self):
        self.dirty = set()

    def add_dirty(self, what):
        self.dirty.add(what)


def widget(morph=None, languages=LANGUAGES):
    return REgtk.MorphologyWidget(morph, languages, StatusBar())


def read_xml():
    return morphology.read_morphology(ET.fromstring(XML))


# ── the Morphology sheet ────────────────────────────────────────────────────────

def test_the_sheet_gives_back_the_morphology_it_shows():
    m = read_xml()
    w = widget(m, ['rus', 'cz'])
    assert describe(w.morphology()) == describe(m)
    # a column for each language, rus with its listed reflexes
    titles = [c.get_title() for c in w.morph_sheet.sheet.view.get_columns()]
    assert titles == ['ID', 'Slot', 'Function', '*', 'rus', 'cz']
    assert [row[4] for row in w.morph_sheet.store] == ['', 'ij, yj', '']


def test_a_language_only_a_morph_lists_gets_a_column():
    w = widget(read_xml(), ['cz'])
    assert w.morph_sheet.names == ['cz', 'rus']


def test_no_morph_canon_no_morphology():
    assert widget().morphology() is None


def test_morphs_need_a_morph_canon():
    w = widget()
    w.morph_sheet.store.append(['INF', 'END', '', 'ti', '', '', True])
    with pytest.raises(ValueError, match='morph canon'):
        w.morphology()


def test_a_blank_row_is_left_out():
    w = widget(a_morphology())
    w.morph_sheet.store.append(['', '', '', '', '', '', True])
    assert describe(w.morphology()) == describe(a_morphology())


def test_a_morph_needs_a_slot():
    w = widget(a_morphology())
    w.morph_sheet.store.append(['X', '', '', 'xa', '', '', True])
    with pytest.raises(ValueError, match='no slot'):
        w.morphology()


def test_a_disabled_morph_is_saved_but_not_used():
    w = widget(a_morphology())
    w.morph_sheet.store[0][w.morph_sheet.enabled_index] = False
    assert [m.id for m in w.morphology().morphs] == ['INF', 'NOM']
    assert [m.id for m in w.morphology(serialize=True).morphs] == ['DIM', 'INF', 'NOM']


def test_what_cannot_be_read_says_why():
    w = widget(a_morphology())
    w.slot_sheet.store.append(['THM', 'inflection', ''])
    with pytest.raises(ValueError, match='THM'):
        w.morphology()
    w = widget(a_morphology())
    w.slot_sheet.store[0][2] = 'two'
    with pytest.raises(ValueError, match='not a number'):
        w.morphology()
    w = widget(a_morphology())
    w.level_sheet.store.append(['base', 'PFX ROOT'])
    with pytest.raises(ValueError, match='PFX'):
        w.morphology()
    w = widget(a_morphology())
    w.canon_entry.set_text('ROOT (SFX END?')
    with pytest.raises(ValueError, match='cannot be read'):
        w.morphology()


def test_the_slots_of_a_canon_typed_in_are_listed():
    w = widget(a_morphology())
    w.canon_entry.set_text('PFX? ROOT SFX? END?')
    w.canon_entry.activate()
    assert [row[0] for row in w.slot_sheet.store] == ['ROOT', 'SFX', 'END', 'PFX']


def test_levels_typed_in_are_used():
    w = widget(a_morphology())
    w.level_sheet.store.append(['root', 'ROOT'])
    assert [l.name for l in w.morphology().levels] == ['word', 'root']


def test_what_is_typed_is_normalized_as_the_file_is_read():
    w = widget(a_morphology())
    w.morph_sheet.store.append(['LONG', 'END', '', 'ĭjĭ', 'ij', '', True])
    long = w.morphology(norm=nfc).morphs[-1]
    assert long.proto == '\u012dj\u012d'          # ĭjĭ, composed


def test_the_table_editor_carries_the_morphology():
    status_bar = StatusBar()
    page = REgtk.ParameterWidget(parameters(), status_bar)
    assert describe(page.parameters().morphology) == describe(a_morphology())
    page.morphology_widget.canon_entry.set_text('')
    page.morphology_widget.morph_sheet.store.clear()
    assert page.parameters().morphology is None
    assert status_bar.dirty


def test_a_checkpoint_keeps_the_morphology():
    params = pickle.loads(pickle.dumps(parameters()))
    assert describe(params.morphology) == describe(a_morphology())
    by_id = {c.id: c for c in params.table.correspondences}
    cs = tuple(by_id[ch] for ch in 'tapati')
    assert len(params.morphology.analyses(cs)) == 2     # *tapa-ti, *tapati


# ── a run ───────────────────────────────────────────────────────────────────────

def run(entries, morph=None):
    """A run as REgtk makes it: upstream_tree, then add_families."""
    params = parameters(morph=morph)
    lexicons = {lg: RE.Lexicon(lg, [RE.ModernForm(lg, f, g, f'{lg}.{i}')
                                    for i, (f, g) in enumerate(forms)])
                for lg, forms in entries.items()}
    result = RE.upstream_tree('P', {'P': list(entries)}, {'P': params}, lexicons,
                              False, None)
    return RE.add_families(result, params, None, False)


ENTRIES = {'x': [('tapati', 'to tap'), ('tapakati', 'to tap a little'), ('kuku', 'cuckoo')],
           'y': [('tapapa', 'a tap'), ('tapakapa', 'a little tap'), ('kuku', 'cuckoo')]}


def test_a_run_makes_the_families_of_its_morphology():
    result = run(ENTRIES)
    assert list(result.statistics.families) == ['stem', 'root']
    assert result.statistics.morphology is not None
    assert any(n.startswith('root level:') for n in result.statistics.notes)


def test_a_run_without_a_morphology_makes_none():
    params = parameters(morph=morphology.Morphology('ROOT'))
    params.morphology = None
    lexicons = {'x': RE.Lexicon('x', [RE.ModernForm('x', 'tapa', 'g', 'x.1')]),
                'y': RE.Lexicon('y', [RE.ModernForm('y', 'tapa', 'g', 'y.1')])}
    result = RE.upstream_tree('P', {'P': ['x', 'y']}, {'P': params}, lexicons, False, None)
    assert RE.add_families(result, params, None, False).statistics.families is None


# ── the Families pane ───────────────────────────────────────────────────────────

def rows(model, parent=None, depth=0):
    """(depth, text, kind) of each row of model, depth first."""
    found = []
    it = model.iter_children(parent)
    while it is not None:
        found.append((depth, model[it][TEXT], model[it][KIND]))
        found += rows(model, it, depth + 1)
        it = model.iter_next(it)
    return found


def test_the_pane_shows_root_families_holding_stem_families_and_sets():
    result = run(ENTRIES)
    pane = FamiliesWidget()
    pane.populate(result.statistics.families, result.statistics.morphology)
    shown = rows(pane.filter)
    root = shown.index((0, '*tapa-', 'family'))
    below = shown[root + 1:root + 1 + 4]
    assert (1, '*tapa-', 'family') in below and (1, '*tapa-ka-', 'family') in below
    # the stem families' members are not in a word set: they are joined
    assert any(kind == REFLEX and text == '+ x tapati' for _, text, kind in shown)
    # kuku is a word set and no more: not listed at first
    assert not any(text == '*kuku' for _, text, _ in shown)
    pane.only_worth.set_active(False)
    shown = rows(pane.filter)
    assert (0, '*kuku', 'family') in shown
    assert any(kind == SET and text == '*kuku' for _, text, kind in shown)


def test_the_search_finds_a_family_by_a_form_or_gloss():
    result = run(ENTRIES)
    pane = FamiliesWidget()
    pane.populate(result.statistics.families, result.statistics.morphology)
    pane.only_worth.set_active(False)
    pane.search.set_text('cuckoo')
    pane._refilter()
    assert {text for depth, text, _ in rows(pane.filter) if depth == 0} == {'*kuku'}


def test_a_click_on_a_set_shows_it():
    result = run(ENTRIES)
    clicked = []
    pane = FamiliesWidget(on_set_clicked=clicked.append)
    pane.populate(result.statistics.families, result.statistics.morphology)
    pane.only_worth.set_active(False)
    model = pane.filter
    found = []

    def visit(model, path, it):
        if model[it][KIND] == SET:
            found.append(path.copy())
        return False

    model.foreach(visit)
    pane._on_row_activated(pane.view, found[0], pane.view.get_column(0))
    assert len(clicked) == 1 and clicked[0] in result.forms


def test_without_a_run_or_a_morphology_the_pane_says_so():
    pane = FamiliesWidget()
    assert pane.summary.get_text() == NO_RUN
    pane.populate(None, None)
    assert pane.summary.get_text() == NO_MORPHOLOGY
    assert len(pane.store) == 0
