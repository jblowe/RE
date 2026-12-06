"""REgtk's Morphology sheet (in the table editor), the families in its Sets
pane and Etymological Dictionary window (gtk_dictionary), and what a run in REgtk does
with a morphology."""

import pickle
import types

import lxml.etree as ET
import pytest

gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

import morphology
import RE
import REgtk
import gtk_sets
from gtk_dictionary import DictionaryWindow, NO_RUN, WORD
from gtk_overlaps import OverlapsWindow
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
    assert titles == ['ID', 'Slot', 'Function', '*', 'Opaque', 'rus', 'cz']
    assert [row[5] for row in w.morph_sheet.store] == ['', 'ij, yj', '']


def test_the_opaque_box_is_kept_and_ticking_it_marks_the_morphology_changed():
    m = a_morphology(morphs=[morphology.Morph('INF', 'END', 'infinitive', 'ti', {}, opaque=True),
                             morphology.Morph('DIM', 'SFX', '', 'ka', {})])
    status_bar = StatusBar()
    w = REgtk.MorphologyWidget(m, LANGUAGES, status_bar)
    assert [x.opaque for x in w.morphology().morphs] == [True, False]
    w.morph_sheet._toggle_opaque(None, '1')
    assert [x.opaque for x in w.morphology().morphs] == [True, True]
    assert 'morphology' in status_bar.dirty


def test_a_language_only_a_morph_lists_gets_a_column():
    w = widget(read_xml(), ['cz'])
    assert w.morph_sheet.names == ['cz', 'rus']


def test_a_listed_ending_in_the_ids_shows_its_morph():
    params = parameters(morph=a_morphology(morphs=[
        morphology.Morph('NOM', 'END', '', 'pa', {}),
        morphology.Morph('INF', 'END', '', 'ti', {'y': ['su']})]))
    (listed,) = RE.parsing_correspondences(params)[len(params.table.correspondences):]
    page = REgtk.ParameterWidget(params, StatusBar())
    page.scroll_to(listed)
    sheet = page.morphology_widget.morph_sheet
    assert page.morphology_widget.get_expanded() and sheet.get_expanded()
    path, _ = sheet.sheet.view.get_cursor()
    assert sheet.store[path][0] == 'INF'


def test_a_new_morphology_has_root_and_root_alone_is_no_morphology():
    w = widget()
    assert grid_rows(w.slot_grid) == [('ROOT', '', ['root', 'stem'])]
    assert w.morphology() is None


def test_morphs_need_slots():
    w = widget()
    w.morph_sheet.store.append(['INF', 'END', '', 'ti', '', '', '', True])
    with pytest.raises(ValueError, match='slots the morph canon "ROOT" does not have: END'):
        w.morphology()


def test_a_blank_row_is_left_out():
    w = widget(a_morphology())
    w.morph_sheet.store.append(['', '', '', '', '', '', '', True])
    assert describe(w.morphology()) == describe(a_morphology())


def test_a_morph_needs_a_slot():
    w = widget(a_morphology())
    w.morph_sheet.store.append(['X', '', '', 'xa', '', '', '', True])
    with pytest.raises(ValueError, match='no slot'):
        w.morphology()


def test_a_disabled_morph_is_saved_but_not_used():
    w = widget(a_morphology())
    w.morph_sheet.store[0][w.morph_sheet.enabled_index] = False
    assert [m.id for m in w.morphology().morphs] == ['INF', 'NOM']
    assert [m.id for m in w.morphology(serialize=True).morphs] == ['DIM', 'INF', 'NOM']


def test_what_cannot_be_read_says_why():
    w = widget(a_morphology())
    w.morph_sheet.store.append(['X', 'THM', '', 'xa', '', '', '', True])
    with pytest.raises(ValueError, match='THM'):
        w.morphology()
    w = widget(a_morphology())
    w.slot_grid.set_shape('ROOT', 'C+(')
    with pytest.raises(ValueError, match='shape of the slot ROOT'):
        w.morphology()


# ── the slot grid ──

def grid_rows(grid):
    return [(row[0], row[1], sorted(level.name for level in row[2])) for row in grid.store]


def test_the_grid_has_a_row_a_slot_and_a_column_a_level():
    w = widget(a_morphology())
    grid = w.slot_grid
    assert [c.get_title() for c in grid.view.get_columns()] == [
        'Slot', 'Occurs', 'Word', 'Stem', 'Root', 'Form']
    assert grid_rows(grid) == [('ROOT', '', ['root', 'stem']), ('SFX', '?', ['stem']),
                               ('END', '?', [])]
    assert grid.canon() == 'ROOT SFX? END?'
    assert grid.canon_label.get_text() == 'Canon   ROOT SFX? END?'     # shown, not typed in
    # the slots have an expander of their own in the Morphology sheet
    assert w.slot_canon.get_label() == 'Slot Canon' and w.slot_canon.get_child() is grid
    # the morphs' slots are chosen from the grid's
    assert [row[0] for row in w.morph_sheet.slot_model] == ['ROOT', 'SFX', 'END']


def test_the_canon_is_made_from_the_rows():
    w = widget(a_morphology())
    grid = w.slot_grid
    grid._set_occurs(None, '1', 'any number')
    assert grid.canon() == 'ROOT SFX* END?'
    grid.store.move_before(grid.store.get_iter('2'), grid.store.get_iter('1'))
    assert grid.canon() == 'ROOT END? SFX*'
    assert w.morphology().canon == 'ROOT END? SFX*'


def test_a_level_keeps_no_slot_the_level_below_drops():
    grid = widget(a_morphology()).slot_grid
    stem, root = grid.levels
    grid._toggle(None, '2', root)              # END at the root: at the stem too
    assert grid_rows(grid)[2][2] == ['root', 'stem']
    grid._toggle(None, '2', stem)              # and not at the stem: nor at the root
    assert grid_rows(grid)[2][2] == []


def test_stem_and_root_are_saved_as_kinds_other_levels_as_levels():
    w = widget(a_morphology())
    stem, root = w.slot_grid.levels
    w.slot_grid._toggle(None, '2', stem)       # the stem keeps END: no inflection
    m = w.morphology()
    assert (m.kinds, m.declared_levels) == ({}, [])
    assert [l.name for l in m.levels] == ['word', 'root']
    w.slot_grid._toggle(None, '1', root)       # the root keeps SFX
    m = w.morphology()
    assert [(l.name, sorted(l.slots)) for l in m.declared_levels] == [
        ('stem', ['END', 'ROOT', 'SFX']), ('root', ['ROOT', 'SFX'])]


def test_a_level_is_added_renamed_and_removed():
    w = widget(a_morphology())
    grid = w.slot_grid
    level = grid.add_level()
    assert [c.get_title() for c in grid.view.get_columns()][3:6] == ['Stem', 'Root', 'Level3']
    assert grid.rename_level(level, 'base')
    assert not grid.rename_level(level, 'word') and 'name' in grid.message.get_text()
    assert [l.name for l in w.morphology().declared_levels] == ['stem', 'root', 'base']
    grid.remove_level(level)
    assert describe(w.morphology()) == describe(a_morphology())


def test_a_slot_renamed_renames_its_morphs():
    w = widget(a_morphology())
    w.slot_grid._rename_slot('1', 'DIM')
    m = w.morphology()
    assert m.canon == 'ROOT DIM? END?' and m.morphs[0].slot == 'DIM'
    assert [row[0] for row in w.morph_sheet.slot_model] == ['ROOT', 'DIM', 'END']
    w.slot_grid._rename_slot('1', 'END')       # taken
    assert 'already' in w.slot_grid.message.get_text()


def test_a_slot_renamed_keeps_its_shape_and_how_bound_it_is():
    w = widget(a_morphology(shapes={'ROOT': 'C+V'}, bounds={'SFX': 'affix word'}))
    w.slot_grid._rename_slot('1', 'DIM')
    m = w.morphology()
    assert m.shapes == {'ROOT': 'C+V'}
    assert m.bounds == {'DIM': frozenset({'affix', 'word'})}


def test_a_slot_added_and_removed():
    w = widget(a_morphology())
    grid = w.slot_grid
    grid.view.get_selection().select_path('0')
    grid.add_slot('PFX')                       # after ROOT, kept by the stem
    assert grid_rows(grid)[1] == ('PFX', '?', ['stem'])
    assert grid.canon() == 'ROOT PFX? SFX? END?'
    grid.set_bound('PFX', {'word'})
    grid.view.get_selection().select_path('1')
    grid.remove_slot()
    assert describe(w.morphology()) == describe(a_morphology())
    grid.add_slot('PFX')                       # anew: an affix
    assert 'PFX' not in w.morphology().bounds


def test_root_is_always_there_once_in_every_level():
    w = widget(a_morphology())
    grid = w.slot_grid
    grid._rename_slot('0', 'BASE')
    grid._set_occurs(None, '0', 'optional')
    grid.view.get_selection().select_path('0')
    assert not grid.remove_button.get_sensitive()
    grid.remove_slot()
    assert grid_rows(grid)[0] == ('ROOT', '', ['root', 'stem'])
    assert describe(w.morphology()) == describe(a_morphology())
    grid.view.get_selection().select_path('1')
    assert grid.remove_button.get_sensitive()


def test_the_form_shows_root_s_shape_and_how_bound_the_other_slots_are():
    grid = widget(a_morphology(shapes={'ROOT': 'C+V<C>'}, bounds={'SFX': 'word affix'})).slot_grid
    assert grid.form_markup('ROOT') == '<tt>C+V&lt;C&gt;</tt>'
    assert grid.form_markup('SFX') == 'affix · word'
    assert grid.form_markup('END') == '<span foreground="#767676">affix</span>'   # as most are
    grid = widget().slot_grid
    assert grid.form_markup('ROOT') == '<span foreground="#767676">any</span>'


def popover_widgets(popover, kind):
    found, todo = [], [popover.get_child()]
    while todo:
        widget_ = todo.pop(0)
        if isinstance(widget_, kind):
            found.append(widget_)
        if isinstance(widget_, Gtk.Container):
            todo.extend(widget_.get_children())
    return found


def test_root_s_shape_is_edited_in_its_popover():
    bar = StatusBar()
    w = REgtk.MorphologyWidget(a_morphology(), LANGUAGES, bar)
    popover = w.slot_grid.edit_form('0')
    (shape,) = popover_widgets(popover, Gtk.Entry)
    assert shape.get_text() == '..+'
    shape.set_text('C+VC*')
    assert bar.dirty == {'morphology'}
    assert w.morphology().shapes == {'ROOT': 'C+VC*'}
    shape.set_text('C+(')
    assert [label for label in popover_widgets(popover, Gtk.Label)
            if label.get_visible() and 'cannot be read' in label.get_text()]
    with pytest.raises(ValueError, match='cannot be'):
        w.morphology()
    shape.set_text('')
    assert w.morphology().shapes == {}


def test_how_bound_a_slot_is_is_edited_in_its_popover():
    w = widget(a_morphology())
    affix, clitic, word = popover_widgets(w.slot_grid.edit_form('2'), Gtk.CheckButton)
    assert (affix.get_active(), clitic.get_active(), word.get_active()) == (True, False, False)
    assert not affix.get_sensitive()           # a slot's morphs stand somewhere
    word.set_active(True)
    assert w.morphology().bounds == {'END': frozenset({'affix', 'word'})}
    assert w.slot_grid.form_markup('END') == 'affix · word'
    affix.set_active(False)
    assert w.morphology().bounds == {'END': frozenset({'word'})}
    assert not word.get_sensitive()
    affix.set_active(True)
    word.set_active(False)
    assert w.morphology().bounds == {}


def test_a_canon_pattern_from_the_table_is_kept_as_it_is():
    pattern = '(SFX ROOT | ROOT) END?'
    w = widget(a_morphology(canon=pattern))
    grid = w.slot_grid
    assert [row[0] for row in grid.store] == ['SFX', 'ROOT', 'END']
    assert describe(w.morphology()) == describe(a_morphology(canon=pattern))
    assert pattern in grid.canon_label.get_text()
    grid._rename_slot('0', 'DIM')
    assert w.morphology().canon == '(DIM ROOT | ROOT) END?'


def test_what_is_typed_is_normalized_as_the_file_is_read():
    w = widget(a_morphology())
    w.morph_sheet.store.append(['LONG', 'END', '', 'ĭjĭ', '', 'ij', '', True])
    long = w.morphology(norm=nfc).morphs[-1]
    assert long.proto == '\u012dj\u012d'          # ĭjĭ, composed


def test_the_table_editor_carries_the_morphology():
    status_bar = StatusBar()
    page = REgtk.ParameterWidget(parameters(), status_bar)
    assert describe(page.parameters().morphology) == describe(a_morphology())
    page.morphology_widget.slot_grid.store.clear()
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


# ── families in the Sets pane ───────────────────────────────────────────────────

def rows(model, parent=None, depth=0, deepest=1):
    """(depth, text, note) of each row of model, sets and families and
    what they hold, but (unless deepest is more) not the forms of a set in
    a family."""
    found = []
    it = model.iter_children(parent)
    while it is not None:
        found.append((depth, model[it][0], model[it][7]))
        if depth < deepest:
            found += rows(model, it, depth + 1, deepest)
        it = model.iter_next(it)
    return found


def sets_pane(result):
    pane = REgtk.SetsWidget()
    pane.populate(result, result.statistics.families, result.statistics.morphology)
    return pane


def test_the_sets_pane_offers_the_levels_of_a_run_that_made_families():
    result = run(ENTRIES)
    pane = REgtk.SetsWidget()
    pane.populate(result)
    assert not pane.level_button.get_visible()
    pane = sets_pane(result)
    assert pane.level_button.get_visible()
    assert [b.get_label() for b in pane.level_buttons.get_children()
            if isinstance(b, Gtk.RadioButton)] == ['Sets', 'Stem families', 'Root families']
    # each level says what it sets aside
    assert [b.get_text() for b in pane.level_buttons.get_children()
            if isinstance(b, Gtk.Label)] == [
        'The sets of the run', 'sets alike but for END', 'stem families alike but for SFX']
    assert pane.level_label.get_text() == 'Sets ▾' and not pane.hide_single.get_sensitive()
    assert pane.mode == gtk_sets.WORD and {text for _, text, _ in rows(pane.sorted)} >= {'*kuku'}


def test_at_a_level_the_pane_shows_families_holding_their_sets():
    pane = sets_pane(run(ENTRIES))
    pane.set_mode('stem')
    assert pane.text_column.get_title() == 'Stem families'
    assert pane.mel_column.get_title() == 'Meaning'
    shown = rows(pane.sorted)
    family = shown.index((0, '*tapa-', ''))
    # tapati and tapapa are in no set: the family joins them, each under the
    # reconstruction it joins by, as a set's reflexes are
    assert shown[family + 1:family + 3] == [(1, '*tapa-pa', 'nominative'),
                                            (1, '*tapa-ti', 'infinitive')]
    every = rows(pane.sorted, deepest=2)
    joined = every.index((1, '*tapa-ti', 'infinitive'))
    assert every[joined + 1] == (2, 'x tapati\tto tap\tx.0', '')
    assert pane.hide_single.get_label() == 'Hide stem families that have only one set'
    # kuku is one set and no more: shown at first, and hidden when the box is ticked
    assert not pane.hide_single.get_active()
    assert (1, '*kuku', '') in shown[shown.index((0, '*kuku', '')):]
    pane.hide_single.set_active(True)
    assert not any(text == '*kuku' for _, text, _ in rows(pane.sorted))
    pane.hide_single.set_active(False)
    # the family's meaning: its reflexes' glosses, the commonest first
    meaning = {row[0]: row[3] for row in pane.store}
    assert meaning['*kuku'] == 'cuckoo'


def test_a_root_family_holds_its_stem_families():
    result = run(ENTRIES)
    pane = sets_pane(result)
    pane.set_mode('root')
    assert pane.hide_single.get_label() == 'Hide root families that have only one stem family'
    shown = rows(pane.sorted)
    root = shown.index((0, '√tapa', '2 stem families'))
    assert shown[root + 1:root + 3] == [(1, '*tapa-', ''), (1, '*tapa-ka-', '')]
    # √kuku is one stem family: it holds the stem's set, and the box ticked hides it
    kuku = shown.index((0, '√kuku', ''))
    assert shown[kuku + 1] == (1, '*kuku', '')
    kuku_set = next(pf for pf in result.forms if pf.glyphs == 'kuku')
    it = pane.sorted.get_iter(pane._find(lambda obj: obj is kuku_set))
    assert pane.sorted[pane.sorted.iter_parent(it)][6].level == 'root'
    pane.hide_single.set_active(True)
    assert not any(text == '√kuku' for _, text, _ in rows(pane.sorted))


def test_a_stem_in_a_root_is_shown_by_the_analysis_that_puts_it_there():
    # tapapa is tapa-pa or ta-papa: in √papa, with x papa "father", its stem
    # *tapa- is *ta-papa, its set *ta-papa with a prefix ta- (as SLAVIC's
    # *ok-, oko, is *o-ko in √ko), in the Sets pane and the dictionary
    morph = a_morphology(canon='PFX? ROOT END?',
                         morphs=[morphology.Morph('TA', 'PFX', 'prefix ta-', 'ta', {}),
                                 morphology.Morph('NOM', 'END', 'nominative', 'pa', {})],
                         shapes={morphology.ROOT: '...+'})
    result = run({'x': [('tapapa', 'eye'), ('papa', 'father')], 'y': [('tapapa', 'eye')]},
                 morph=morph)
    pane = sets_pane(result)
    pane.set_mode('root')
    shown = rows(pane.sorted, deepest=2)
    papa = shown.index((0, '√papa', ''))
    assert shown[papa + 1:papa + 3] == [(1, '*ta-papa', ''), (2, '*ta-papa', 'prefix ta-')]
    tapa = shown.index((0, '√tapa', ''))
    assert shown[tapa + 1] == (1, '*tapa-pa', 'nominative')
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology, ['x', 'y'])
    text = text_of(window)
    assert ('√papa   ‘eye, father’\n*ta-papa   ‘eye’\n'
            '*ta-papa  prefix ta-   x tapapa, y tapapa\n') in text
    assert '√tapa   ‘eye’\n*tapa-pa  nominative   x tapapa, y tapapa' in text


def test_a_compound_is_shown_in_the_family_of_each_of_its_roots():
    # kapa tiku "stamp" (HALE73 ³pali ⁴pjoba): in √kapa and in √tiku, headed
    # by its roots, a √ before each, among their sets by its key, in the
    # Sets pane and the dictionary; its menu leads to each root's family
    morph = a_morphology(canon='ROOT SFX?', kinds={},
                         morphs=[morphology.Morph('DIM', 'SFX', 'diminutive', 'ka', {})])
    result = run({'x': [('kapa', 'foot'), ('kapa tiku', 'stamp'), ('tiku', 'fall')],
                  'y': [('kapa', 'foot'), ('kapa tiku', 'stamp'), ('kapa puti', 'knee')]},
                 morph=morph)
    pane = sets_pane(result)
    pane.set_mode('root')
    shown = [row for row in rows(pane.sorted, deepest=2) if '\t' not in row[1]]
    assert shown == [(0, '√kapa', '1 set, 1 compound'), (1, '*kapa', ''), (1, '*kapa puti', ''),
                     (1, '√kapa √tiku', ''), (2, '*kapa tiku', ''),
                     (0, '√tiku', ''), (1, '√kapa √tiku', ''), (2, '*kapa tiku', ''),
                     (1, '*tiku', '')]
    (compound,) = morphology.compounds_in(result.statistics.families['root'][0])
    it = pane.sorted.get_iter(pane._find(lambda obj: obj is compound))
    title, items = pane._row_items(pane.sorted, it)
    assert title == 'Compound √kapa √tiku'
    assert [text for text, _ in items] == ['Show its root family √kapa', 'Show its root family √tiku']
    assert pane.show_family(compound)
    # a compound's meaning is its own: its roots' families are no look-alikes for it
    assert morphology.family_meaning(result.statistics.families['root'][0]) == (
        ['foot', 'stamp', 'knee'], False)
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology, ['x', 'y'])
    text = text_of(window)
    assert ("√kapa   ‘foot, stamp, knee’\n*kapa   x kapa, y kapa\n"
            "*kapa puti   y kapa puti ‘knee’\n√kapa √tiku   ‘stamp’\n"
            "*kapa tiku   x kapa tiku, y kapa tiku\n") in text
    assert ("√tiku   ‘stamp, fall’\n√kapa √tiku   ‘stamp’\n*kapa tiku   x kapa tiku, y kapa tiku\n"
            "*tiku   x tiku ‘fall’") in text
    assert window.show_entry(compound)


def test_a_root_family_may_hold_its_sets_and_not_its_stem_families():
    result = run(ENTRIES)
    pane = sets_pane(result)
    assert not pane.nest.get_sensitive()          # the sets: no families inside families
    pane.set_mode('root')
    assert pane.nest.get_sensitive() and pane.nest.get_active()
    assert pane.nest.get_label() == 'Show stem families inside root families'
    pane.nest.set_active(False)
    shown = rows(pane.sorted)
    root = shown.index((0, '√tapa', ''))
    # the reflexes its stem families join, under the reconstructions they join by
    assert shown[root + 1:] == [(1, '*tapa-ka-pa', 'diminutive, nominative'),
                                (1, '*tapa-ka-ti', 'diminutive, infinitive'),
                                (1, '*tapa-pa', 'nominative'), (1, '*tapa-ti', 'infinitive')]
    pane.hide_single.set_active(False)
    shown = rows(pane.sorted)
    assert shown[shown.index((0, '√kuku', '')) + 1] == (1, '*kuku', '')
    pane.nest.set_active(True)
    assert (1, '*tapa-ka-', '') in rows(pane.sorted)


def test_the_reflexes_in_no_set_may_be_hidden():
    # x tapati and y tapapa are in no set, each the only language with its
    # word, but share the stem *tapa- (and *tapa-ka- has x tapakati, y
    # tapakapa): hidden, those families hold nothing, and √tapa, all of
    # them, nothing either; √kuku, a set, stays
    result = run(ENTRIES)
    in_sets = morphology.in_sets(result.forms)
    families = result.statistics.families
    tapa = next(f for f in families['root'] if f.display == '√tapa')
    assert morphology.interesting(tapa) and morphology.groups(tapa) == 2
    assert not morphology.kept(tapa, in_sets) and morphology.groups(tapa, in_sets) == 0
    pane = sets_pane(result)
    pane.set_mode('stem')
    assert pane.hide_unshared.get_label() == 'Hide words found in only one language'
    assert pane.unshared_note.get_text() == (
        'Their exact word reconstruction is only supported by 1 language, '
        'but matches more when parsing the stem.')
    pane.hide_unshared.set_active(True)
    assert [text for depth, text, _ in rows(pane.sorted) if depth == 0] == ['*kuku']
    pane.set_mode('root')
    assert pane.hide_unshared.get_label() == 'Hide stems found in only one language'
    assert pane.unshared_note.get_text().endswith('exact stem reconstruction is only supported '
                                                  'by 1 language, but matches more when parsing the root.')
    assert [text for depth, text, _ in rows(pane.sorted) if depth == 0] == ['√kuku']
    pane.hide_unshared.set_active(False)
    assert {text for depth, text, _ in rows(pane.sorted) if depth == 0} == {'√kuku', '√tapa'}
    # the dictionary has the same option, in its Hide popover
    window = DictionaryWindow(None)
    window.set_result(families, result.statistics.morphology, ['x', 'y'], sets=result.forms)
    assert window.hide_unshared.get_label() == 'Hide stems found in only one language'
    assert '√tapa' in text_of(window)
    window.hide_unshared.set_active(True)
    assert '√tapa' not in text_of(window) and '√kuku' in text_of(window)
    window.set_level('stem')
    assert '*tapa-' not in text_of(window) and window.count.get_text() == '1 / 3'
    # a family asked for is shown, the option unticked
    assert window.show_entry(tapa) and not window.hide_unshared.get_active()


def test_show_set_finds_a_set_in_its_family_or_else_in_the_sets():
    result = run(ENTRIES)
    pane = sets_pane(result)
    pane.set_mode('stem')
    pane.hide_single.set_active(False)
    kuku = next(pf for pf in result.forms if pf.glyphs == 'kuku')
    assert pane.show_set(kuku) and pane.mode == 'stem'
    model, selected = pane.view.get_selection().get_selected()
    assert model[selected][6] is kuku and model.iter_parent(selected) is not None
    pane.hide_single.set_active(True)     # its family is not shown now
    assert pane.show_set(kuku) and pane.mode == gtk_sets.WORD


def test_another_run_keeps_the_level_shown():
    pane = sets_pane(run(ENTRIES))
    pane.set_mode('root')
    result = run(ENTRIES)
    pane.populate(result, result.statistics.families, result.statistics.morphology)
    assert pane.mode == 'root'
    pane.populate(result)                 # a run without families: the sets
    assert pane.mode == gtk_sets.WORD and not pane.level_button.get_visible()


def test_a_family_double_clicked_is_shown_in_the_dictionary():
    activated = []
    result = run(ENTRIES)
    pane = REgtk.SetsWidget(on_entry_activated=activated.append)
    pane.populate(result, result.statistics.families, result.statistics.morphology)
    pane.set_mode('stem')
    pane.view.row_activated(Gtk.TreePath.new_first(), pane.text_column)
    assert len(activated) == 1 and isinstance(activated[0], morphology.Family)


def labels(menu):
    return [item.get_label() for item in menu.get_children()
            if isinstance(item, Gtk.MenuItem) and not isinstance(item, Gtk.SeparatorMenuItem)]


def test_a_family_s_menu_goes_to_its_entry_and_the_families_above_and_below():
    result = run(ENTRIES)
    activated = []
    pane = REgtk.SetsWidget(on_entry_activated=activated.append)
    pane.populate(result, result.statistics.families, result.statistics.morphology)
    pane.set_mode('stem')
    stem = next(f for f in pane.families['stem'] if f.display == 'tapa-')
    path = pane._find(lambda obj: obj is stem)
    title, items = pane._row_items(pane.sorted, pane.sorted.get_iter(path))
    assert title == 'Stem family *tapa-'
    actions = dict(items)
    assert list(actions) == ['Read its dictionary entry', 'Show its root family √tapa']
    actions['Show its root family √tapa']()
    assert pane.mode == 'root'
    model, selected = pane.view.get_selection().get_selected()
    assert model[selected][6] is stem          # in its root family
    assert model[model.iter_parent(selected)][6].level == 'root'
    actions['Read its dictionary entry']()
    assert activated == [stem]


def test_a_set_s_menu_shows_it_among_the_sets_or_in_its_families():
    result = run(ENTRIES)
    pane = sets_pane(result)
    kuku = next(pf for pf in result.forms if pf.glyphs == 'kuku')
    path = pane._find(lambda obj: obj is kuku)
    title, items = pane._row_items(pane.sorted, pane.sorted.get_iter(path))
    actions = dict(items)
    assert title == 'Set *kuku'
    assert list(actions) == ['Show its stem family *kuku', 'Show its root family √kuku']
    actions['Show its stem family *kuku']()
    model, selected = pane.view.get_selection().get_selected()
    assert pane.mode == 'stem' and model[selected][6] is kuku
    assert not pane.hide_single.get_active()      # the family is one set: shown anyway
    title, items = pane._row_items(model, selected)
    dict(items)['Show it among the Sets']()
    model, selected = pane.view.get_selection().get_selected()
    assert pane.mode == gtk_sets.WORD and model[selected][6] is kuku


def test_the_form_menu_has_a_row_s_items_above_the_form_s():
    actions = REgtk.FormActions.__new__(REgtk.FormActions)
    menu = REgtk.FormActions.build_menu(actions, None, None, ('Set *kuku', [('Go', lambda: None)]))
    assert labels(menu) == ['Set *kuku', 'Go']


# ── the Etymological Dictionary window ──────────────────────────────────────────

def text_of(window):
    b = window.buffer
    return b.get_text(b.get_start_iter(), b.get_end_iter(), False)


def test_word_families_has_an_entry_for_each_family_that_groups_or_joins():
    result = run(ENTRIES)
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology, ['x', 'y'])
    assert window.level == 'root'
    # a root that is one stem family is shown at first, as in the Sets pane
    assert window.hide_single.get_label() == 'Hide root families that have only one stem family'
    assert not window.hide_single.get_active()
    text = text_of(window)
    # a reflex in no set has a line as a set does, under its reconstruction
    assert '√tapa' in text and '*tapa-ti  infinitive   x tapati' in text
    assert '√kuku' in text and 'x kuku, y kuku' in text
    # the gloss of a reflex is not repeated where it is the entry's meaning
    assert 'kuku ‘cuckoo’' not in text
    # a set's analysis is a link to the set, a family's key to the family
    targets = [target for _, _, target in window._links]
    assert any(t in result.forms for t in targets)
    assert any(isinstance(t, morphology.Family) and t.display == '√kuku' for t in targets)
    assert all(t in result.forms or isinstance(t, morphology.Family) for t in targets)
    # a right-click on a reflex gives the form menu
    assert {f'{f.language} {f.glyphs}' for _, _, f in window._reflexes_at} >= {'x kuku', 'y kuku'}
    # the box ticked hides it
    window.hide_single.set_active(True)
    assert '√kuku' not in text_of(window) and '√tapa' in text_of(window)


def test_word_families_folds_a_key_s_other_reconstructions_behind_an_ellipsis():
    result = run(ENTRIES)
    kuku = next(f for f in result.statistics.families['root'] if f.display == '√kuku')
    kuku.alternatives = ['√kukku', '√kokku']
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology, ['x', 'y'])
    window.hide_single.set_active(False)
    # the first is shown, and a … for the others: which is first is arbitrary
    assert '√kuku ~ …   ‘cuckoo’' in text_of(window) and '√kukku' not in text_of(window)
    fold = window._folds[0][2]
    assert fold.note == '2 other reconstructions: click to show'
    before = text_of(window)
    window._toggle(fold)
    assert '√kuku ~ √kukku ~ √kokku «   ‘cuckoo’' in text_of(window)
    spans_are_their_text(window)
    # each a link to the family, as each of a set's reconstructions is to the set
    assert [text_of_span(window, start, end) for start, end, target in window._links
            if target is kuku] == ['√kuku', '√kukku', '√kokku']
    window._toggle(fold)
    assert text_of(window) == before
    spans_are_their_text(window)
    # the Sets pane shows them as it shows a set's reconstructions
    pane = sets_pane(result)
    pane.set_mode('root')
    assert (0, '√kuku ~ √kukku ~ …', '') in rows(pane.sorted)


def spans_are_their_text(window):
    """Each link, reflex, … and « of the window over its own text: none
    moved off it by a fold opened or closed before it."""
    assert [text_of_span(window, s, e) for s, e, _ in window._folds] == [
        '«' if fold.open else '…' for _, _, fold in window._folds]
    for start, end, form in window._reflexes_at:
        assert text_of_span(window, start, end) == f'{form.language} {form.glyphs}'
    for start, end, target in window._links:
        text = text_of_span(window, start, end)
        if isinstance(target, morphology.Family):     # any of its keys
            assert text in {morphology.key_text(key)
                            for key in [target.display] + list(target.alternatives)}
        else:
            assert text.startswith('*') and len(text) > 1


def test_a_fold_opened_and_closed_moves_what_follows_it(monkeypatch):
    result = run(ENTRIES)
    families = result.statistics.families
    for family in families['stem'] + families['root']:      # every key with others
        family.alternatives = [family.display + 'x', family.display + 'yy']
    # a stem in a root with them all (keys_under would give those of its analyses)
    monkeypatch.setattr(morphology, 'keys_under',
                        lambda family, above, morph: [family.display] + family.alternatives)
    window = DictionaryWindow(None)
    window.set_result(families, result.statistics.morphology, ['x', 'y'])
    window.hide_single.set_active(False)
    folds = list(dict.fromkeys(fold for _, _, fold in window._folds))
    assert len(folds) == 4       # √kuku's, √tapa's, and its stems' *tapa- and *tapa-ka-
    before = text_of(window)
    for fold in reversed(folds):       # the last first, then the first: others after it move
        window._toggle(fold)
        spans_are_their_text(window)
    window._toggle(folds[0])
    window._toggle(folds[0])
    for fold in folds:
        window._toggle(fold)
        spans_are_their_text(window)
    assert text_of(window) == before


def test_word_families_counts_a_family_s_reflexes_when_asked():
    result = run(ENTRIES)
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology, ['x', 'y'])
    window.hide_single.set_active(False)
    # not on a line of its own, nor the family's level: beside its key, when Counts is ticked
    assert 'reflexes' not in text_of(window) and 'root' not in text_of(window)
    window.show_counts.set_active(True)
    assert '√kuku   ‘cuckoo’   2 reflexes in 2 languages\n' in text_of(window)


def test_word_families_finds_a_family_by_a_gloss():
    result = run(ENTRIES)
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology)
    window.hide_single.set_active(False)
    window.search.set_text('cuckoo')
    window._fill()
    assert [row[0] for row in window.index] == ['√kuku']


def test_word_families_shows_a_family_whatever_hid_it():
    result = run(ENTRIES)
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology)
    window.hide_single.set_active(True)
    kuku = next(f for f in result.statistics.families['stem'] if f.display == 'kuku')
    assert window.show_entry(kuku)
    assert window.level == 'stem' and not window.hide_single.get_active()
    assert id(kuku) in window._marks


def test_the_dictionary_has_an_entry_for_each_set():
    result = run(ENTRIES)
    window = DictionaryWindow(None)
    window.set_result(result.statistics.families, result.statistics.morphology, ['x', 'y'],
                      sets=result.forms)
    # the sets after the families, the coarsest first
    assert [b.get_label() for b in window.level_buttons.get_children()] == ['Roots', 'Stems', 'Words']
    window.set_level(WORD)
    assert not window.hide_button.get_visible()         # no set is hidden
    assert window.count.get_text() == f'{len(result.forms)} / {len(result.forms)}'
    # a set's reconstruction, its meaning, and its reflexes below them
    assert '*kuku   ‘cuckoo’\nx kuku, y kuku' in text_of(window)
    kuku = next(pf for pf in result.forms if pf.glyphs == 'kuku')
    assert (kuku, '*kuku') in [(target, text_of_span(window, start, end))
                               for start, end, target in window._links]
    # the Sets pane's set menu reads its entry here
    activated = []
    pane = REgtk.SetsWidget(on_entry_activated=activated.append)
    pane.populate(result)
    title, items = pane._row_items(pane.sorted, pane.sorted.get_iter(pane._find(lambda o: o is kuku)))
    assert title == 'Set *kuku' and [label for label, _ in items] == ['Read its dictionary entry']
    dict(items)['Read its dictionary entry']()
    window.set_level('root')
    assert window.hide_button.get_visible()             # among families, it is back
    assert activated == [kuku] and window.show_entry(kuku) and window.level == WORD


def text_of_span(window, start, end):
    b = window.buffer
    return b.get_text(b.get_iter_at_offset(start), b.get_iter_at_offset(end), False)


def test_a_run_fills_the_dictionary_only_when_it_is_open():
    given = []

    class Dictionary:
        visible = False

        def get_visible(self):
            return self.visible

        def set_result(self, families, morph, languages, sets=None):
            given.append(sets)
    main = types.SimpleNamespace(dictionary_window=Dictionary(), _dictionary_given=False,
                                 dictionary_result=(None, None, ['a set']),
                                 lexicon_languages=lambda: [])
    REgtk.REWindow._give_dictionary(main)
    assert given == []                  # closed (hidden): a run does not fill it
    main.dictionary_window.visible = True
    REgtk.REWindow._give_dictionary(main)        # shown: filled, and only once
    REgtk.REWindow._give_dictionary(main)
    assert given == [['a set']]


def test_a_run_fills_the_overlapping_sets_only_when_they_are_open():
    given = []

    class Overlaps:
        visible = False

        def get_visible(self):
            return self.visible

        def set_result(self, proto_lexicon, languages=()):
            given.append(proto_lexicon)
    run_sets = object()
    main = types.SimpleNamespace(overlaps_window=Overlaps(), _overlaps_given=None,
                                 overlaps_result=run_sets, lexicon_languages=lambda: [])
    REgtk.REWindow._give_overlaps(main)
    assert given == []                  # closed (hidden): a run does not fill it
    main.overlaps_window.visible = True
    REgtk.REWindow._give_overlaps(main)          # shown: filled, and only once
    REgtk.REWindow._give_overlaps(main)
    assert given == [run_sets]
    main.overlaps_result = None                  # another project, while it is open
    REgtk.REWindow._give_overlaps(main)
    assert given == [run_sets, None]


@pytest.mark.parametrize('make', [DictionaryWindow, OverlapsWindow])
def test_a_window_whose_links_show_sets_is_beside_the_main_window_not_above_it(make):
    main = Gtk.Window()
    window = make(main)
    # transient for main, macOS would keep it above main, and a set clicked
    # in it could not bring the Sets pane to the front
    assert window.get_transient_for() is None and window.main_window is main
    destroyed = []
    window.connect('destroy', lambda _: destroyed.append(window))
    main.destroy()
    assert destroyed == [window]            # destroyed with the main window
    main = Gtk.Window()
    make(main).destroy()                    # closed for good first: main is let go
    main.destroy()


def test_overlapping_sets_mean_what_their_reflexes_mean_not_what_their_mel_does():
    # HALE73's *ᴬklaŋ and *ᴮklaŋ, by a MEL of "abattre, beat, …", both read "abattre"
    mel = types.SimpleNamespace(id='m0125', glosses=['abattre', 'beat', 'jouer', 'play'])
    klan = [RE.ModernForm(lg, 'klaŋ', gloss, f'{lg}.1')
            for lg, gloss in (('ris', 'play'), ('sahu', 'play'), ('mar', 'jouer'))]
    kjan = RE.ModernForm('tuk', 'kjaŋ', 'play', 'tuk.1')

    def proto(glyphs, support):
        return types.SimpleNamespace(glyphs=glyphs, supporting_forms=tuple(support),
                                     attested_support=support, mel=mel, correspondences=[])
    window = OverlapsWindow(None)
    window.set_result(types.SimpleNamespace(forms=[proto('ᴬklaŋ', klan), proto('ᴮklaŋ', klan[2:] + [kjan])]),
                      ['ris', 'sahu', 'mar', 'tuk'])
    window.mode = 'clusters'
    window.fill_list()
    assert [row[2] for row in window.list_store] == ['play, jouer']
    window.cluster = 1
    assert [(window.set_name(i), window.set_gloss(i)) for i in window.shown_sets()] == [
        ('*ᴬklaŋ', 'play, jouer'), ('*ᴮklaŋ', 'jouer, play')]
    # in the Euler diagram, a long meaning is cut short (as the web's is)
    klan[0].gloss = klan[1].gloss = 'boiled grain: ideally rice, but more frequently maize'
    window.set_result(types.SimpleNamespace(forms=[proto('ᴬklaŋ', klan), proto('ᴮklaŋ', klan[2:] + [kjan])]),
                      ['ris', 'sahu', 'mar', 'tuk'])
    window.cluster = 1
    assert window._venn_label(0, '#000000').endswith(
        '<small><span alpha="70%">boiled grain: ideally rice, b…</span></small>')


def test_without_a_morphology_the_dictionary_has_the_sets():
    window = DictionaryWindow(None)
    assert text_of(window) == NO_RUN and len(window.index) == 0
    result = run(ENTRIES)
    window.set_result(None, None, ['x', 'y'], sets=result.forms)
    assert [b.get_label() for b in window.level_buttons.get_children()] == ['Words']
    assert window.level == WORD and [row[0] for row in window.index] == sorted(
        f'*{pf.glyphs}' for pf in result.forms)


def test_the_table_index_lists_the_morphs_and_their_sets():
    m = a_morphology()
    inf = next(x for x in m.morphs if x.id == 'INF')
    index = REgtk.TableIndexWidget(lambda form: None, LANGUAGES)
    index.populate({}, {}, {inf: {'*tapati'}, m.morphs[0]: set()})
    rows = [(row[0], row[1]) for row in index.store]
    assert rows == [('Morph: INF: END *ti (infinitive)', 1), ('Morph: DIM: SFX *ka (diminutive)', 0)]


def test_the_table_index_lists_the_exceptions_and_their_sets():
    tapu = RE.Quirk('', '', 'y', 'tapu', 'to tap', 'tapa', '', '', [])
    index = REgtk.TableIndexWidget(lambda form: None, LANGUAGES)
    index.populate({}, {}, None, {tapu: {'*tapa'}})
    assert [(row[0], row[1]) for row in index.store] == [('Exception: y tapu (to tap) → ‡tapa', 1)]


def test_the_panes_keep_their_sort_when_filled_again():
    # each fill shows a fresh store (gtk_common.show_filled), sorted as before
    a = RE.Quirk('', '', 'y', 'tapu', 'to tap', 'tapa', '', '', [])
    b = RE.Quirk('', '', 'x', 'kapi', 'to cap', 'kapa', '', '', [])
    index = REgtk.TableIndexWidget(lambda form: None, LANGUAGES)
    index.populate({}, {}, None, {a: set(), b: {'*kapa', '*kapi'}})
    index.sorted.set_sort_column_id(1, Gtk.SortType.DESCENDING)
    index.populate({}, {}, None, {a: {'*tapa'}, b: {'*kapa', '*kapi'}})
    assert index.sorted.get_sort_column_id() == (1, Gtk.SortType.DESCENDING)
    assert [(row[0], row[1]) for row in index.sorted] == [
        ('Exception: x kapi (to cap) → ‡kapa', 2), ('Exception: y tapu (to tap) → ‡tapa', 1)]
    assert index.view.get_model() is index.sorted


def test_the_morphs_are_closed_till_opened_and_close_with_the_morphology():
    w = widget(read_xml())
    assert not w.morph_sheet.get_expanded() and not w.slot_canon.get_expanded()
    w.set_expanded(True)
    w.morph_sheet.set_expanded(True)
    w.slot_canon.set_expanded(True)
    w.set_expanded(False)               # an open sheet inside would keep its room
    assert not w.morph_sheet.get_expanded() and not w.slot_canon.get_expanded()
