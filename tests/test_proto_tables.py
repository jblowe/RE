"""Trying a new subgrouping before there is a table for it: a new
proto-language's table can be made in the run setup editor, empty or a
copy of another table (which notes what it was copied from), and a table
gets a column for each daughter of its proto-language. Removing the
proto-language offers to delete a table made for it."""
import datetime
import os

import pytest

import presets
import proto_tables
import serialize
from tests.test_presets import (chooser, choose, path, project, rows, select, tables, toggle,  # noqa: F401
                                use, window, write)

RICH = ('<tableOfCorr><parameters><class name="V" value="a,i"/><canon value="(C*V)+C*"/>'
        '</parameters>'
        '<corr num="1"><proto syll="C">p</proto><modern dialecte="a"><seg>p</seg></modern>'
        '<modern dialecte="b"><seg>f</seg></modern></corr>'
        '<corr num="2"><proto syll="V">a</proto><modern dialecte="a"><seg>a</seg></modern>'
        '<modern dialecte="b"><seg>e</seg></modern></corr>'
        '<rule num="r1" stage="1"><input>p</input><outcome languages="b">f</outcome></rule>'
        '<rule num="r2" stage="1"><input>a</input><outcome languages="a,b">a</outcome></rule>'
        '<quirk id="x1"><source_id>a.1</source_id><lg>a</lg><lx>ti</lx><gl>water</gl>'
        '<alternative>ta</alternative><analysis_slot/><analysis_value/></quirk>'
        '<quirk id="x2"><source_id>b.1</source_id><lg>b</lg><lx>ti</lx><gl>water</gl>'
        '<alternative>te</alternative><analysis_slot/><analysis_value/></quirk>'
        '</tableOfCorr>\n')
DAY = datetime.date(2026, 12, 4)


@pytest.fixture
def rich(project):
    """The project P, with a table S of two correspondences for a and b."""
    (project / 'P.S.correspondences.xml').write_text(RICH)
    return project


def read_made(project, name):
    return proto_tables.read_table(str(project), 'P', name)


def forms(parameters):
    return {c.id: dict(c.daughter_forms) for c in parameters.table.correspondences}


# ── making a table ──────────────────────────────────────────────────────────────

def test_an_empty_table_takes_the_canon_of_the_table_above(rich):
    name = proto_tables.make_table(str(rich), 'P', 'Proto1', ['a', 'b'], beside='S')
    assert name == 'Proto1' and (rich / 'P.Proto1.correspondences.xml').exists()
    made = read_made(rich, 'Proto1')
    assert made.table.correspondences == [] and made.table.rules == []
    assert made.syllable_canon.sound_classes == {'V': ['a', 'i']}
    assert proto_tables.copied_from(str(rich / 'P.Proto1.correspondences.xml')) is None
    # with no table to take it from, a placeholder
    proto_tables.make_table(str(rich), 'P', 'Proto2', ['a'])
    assert read_made(rich, 'Proto2').syllable_canon.regex.pattern == proto_tables.PLACEHOLDER_CANON


def test_a_copy_has_the_columns_of_its_daughters_and_says_what_it_copies(rich):
    name = proto_tables.make_table(str(rich), 'P', 'Proto1', ['a', 'Q'], source='S', today=DAY)
    made = read_made(rich, name)
    # b's column is gone, the proto-language Q has an empty one
    assert forms(made) == {'1': {'a': ['p'], 'Q': []}, '2': {'a': ['a'], 'Q': []}}
    assert [(r.id, r.languages) for r in made.table.rules] == [('r2', ['a'])]
    assert [q.language for q in made.table.quirks.values()] == ['a']
    assert made.syllable_canon.sound_classes == {'V': ['a', 'i']}
    filename = str(rich / 'P.Proto1.correspondences.xml')
    assert serialize.table_provenance(filename) == {'copied-from': 'S', 'copied-on': '2026-12-04'}
    # and stays one when it is saved
    serialize.serialize_correspondence_file(filename, made)
    assert proto_tables.copied_from(filename) == 'S'
    # a proto-language daughter it has no column for starts as the proto-forms
    name = proto_tables.make_table(str(rich), 'P', 'Top', ['Q', 'b'], source='S', protos=['Q'])
    assert forms(read_made(rich, name)) == {'1': {'Q': ['p'], 'b': ['f']},
                                            '2': {'Q': ['a'], 'b': ['e']}}


def test_a_table_is_named_after_its_proto_language(rich):
    assert proto_tables.make_table(str(rich), 'P', 'Proto1', ['a']) == 'Proto1'
    assert proto_tables.make_table(str(rich), 'P', 'Proto1', ['a']) == 'Proto1-2'
    assert proto_tables.make_table(str(rich), 'P', 'S', ['a']) == 'S-2'     # not over S
    assert proto_tables.make_table(str(rich), 'P', 'Proto Ibero*', ['a']) == 'Proto_Ibero_'


def test_a_daughter_gets_a_column_in_a_tree(rich):
    def tree(**tables):
        return {proto: read_made(rich, name) for proto, name in tables.items()}
    proto_tables.make_table(str(rich), 'P', 'Y', ['a'], source='S')
    parameters = tree(X='S', Y='Y')
    files = {'X': 'P.S.correspondences.xml', 'Y': 'P.Y.correspondences.xml'}
    # X's table has no column for its daughters Y and c; Y's, a copy of S, none for b
    assert proto_tables.add_missing_columns(parameters, {'X': ['Y', 'c'], 'Y': ['a', 'b']},
                                            str(rich), 'P', files)
    assert parameters['X'].table.daughter_languages == ['a', 'b', 'Y', 'c']
    # the language c has none; the proto-language Y starts as the proto-forms
    assert forms(parameters['X'])['1']['c'] == ''
    assert [forms(parameters['X'])[i]['Y'] for i in '12'] == [['p'], ['a']]
    # b's reflexes are taken from S, where Y was copied from
    assert parameters['Y'].table.daughter_languages == ['a', 'b']
    assert forms(parameters['Y'])['1'] == {'a': ['p'], 'b': ['f']}
    # a run with one table: only an empty table gets columns
    one = tree(P='S')
    assert not proto_tables.add_missing_columns(one, {'P': ['a', 'b', 'c']}, str(rich), 'P',
                                                {'P': 'P.S.correspondences.xml'})
    assert one['P'].table.daughter_languages == ['a', 'b']
    empty = tree(P='T')
    proto_tables.add_missing_columns(empty, {'P': ['a', 'b']}, str(rich), 'P',
                                     {'P': 'P.T.correspondences.xml'})
    assert empty['P'].table.daughter_languages == ['a', 'b']


# ── in the run setup editor ─────────────────────────────────────────────────────

def a_tree(editor):
    """a and b made a proto-language of their own, Proto1, with no table."""
    select(editor, 'a', 'b')
    editor.new_proto_language()
    return editor


def test_a_new_proto_language_has_no_table_until_one_is_made(chooser, rich):
    editor = a_tree(chooser().setup_editor)
    assert rows(editor)[1] == (1, None, 'Proto1', '')
    assert editor.problems_label.get_text() == 'Proto1 has no table of correspondences:'
    assert editor.empty_table_button.get_visible() and editor.copy_button.get_visible()
    editor.empty_table_button.clicked()
    assert rows(editor)[1] == (1, None, 'Proto1', 'P.Proto1.correspondences.xml')
    assert editor.problems() == [] and not editor.empty_table_button.get_visible()
    assert editor.setup() == presets.RunSetup(tree={'P': ['Proto1'], 'Proto1': ['a', 'b']},
                                              tables={'P': 'S'})
    # the table above's canon (S, the project's first)
    assert read_made(rich, 'Proto1').syllable_canon.sound_classes == {'V': ['a', 'i']}


def test_a_copy_made_from_the_menu_says_what_it_copies(chooser, rich):
    editor = a_tree(chooser().setup_editor)
    menu = [r[0] for r in editor.store[path(editor, 'Proto1')][editor.CHOICES]]
    assert menu == ['P.S.correspondences.xml', 'P.T.correspondences.xml', '',
                    'New empty table', 'Copy of S', 'Copy of T']
    choose(editor, 'Proto1', 'Copy of S')
    made = 'P.Proto1.correspondences.xml'
    assert rows(editor)[1][3] == made and editor.copies == {made: 'S'}
    # every proto-language may now choose it
    assert made in [r[0] for r in editor.store[path(editor, 'P')][editor.CHOICES]]
    # the Copy of… button's menu copies for the next proto-language with none
    select(editor, 'a')
    editor.new_proto_language()
    assert editor._tableless() is not None
    next(item for item in editor.copy_menu.get_children() if item.get_label() == 'T').activate()
    assert rows(editor)[2][2:] == ('Proto2', 'P.Proto2.correspondences.xml')
    assert editor.copies['P.Proto2.correspondences.xml'] == 'T'


def test_a_proto_language_renamed_keeps_the_table_made_for_it(chooser, rich):
    tables(rich, 'X')
    editor = a_tree(chooser().setup_editor)
    editor.empty_table_button.clicked()
    editor._on_name_edited(None, path(editor, 'Proto1'), 'X')
    assert rows(editor)[1] == (1, None, 'X', 'P.Proto1.correspondences.xml')
    assert editor.setup().tables == {'P': 'S', 'X': 'Proto1'}
    # one with no table takes the new name's
    select(editor, 'a')
    editor.new_proto_language()
    editor._on_name_edited(None, path(editor, 'Proto2'), 'T')
    assert rows(editor)[2][2:] == ('T', 'P.T.correspondences.xml')


def test_removing_a_proto_language_offers_to_delete_its_table(chooser, rich, monkeypatch):
    editor = a_tree(chooser().setup_editor)
    editor.empty_table_button.clicked()
    asked = []
    answer = [False]
    monkeypatch.setattr(editor, 'confirm_delete',
                        lambda filenames, proto, changed=False, restore=None:
                        asked.append((filenames, proto)) or answer[0])
    made = rich / 'P.Proto1.correspondences.xml'
    select(editor, 'Proto1')
    editor.remove_proto_language()
    assert asked == [(['P.Proto1.correspondences.xml'], 'Proto1')] and made.exists()     # kept
    # the table kept is still the project's: made again, and removed with yes
    select(editor, 'a', 'b')
    editor.new_proto_language('Proto1')
    assert rows(editor)[1][3] == 'P.Proto1.correspondences.xml'     # its own, found again
    answer[0] = True
    select(editor, 'Proto1')
    editor.remove_proto_language()
    assert not made.exists() and 'Proto1' not in editor.tables
    assert 'Copy of Proto1' not in [r[0] for r in editor.store[0][editor.CHOICES]]


def test_a_table_something_uses_is_not_offered_for_deleting(chooser, rich, monkeypatch):
    editor = a_tree(chooser().setup_editor)
    editor.empty_table_button.clicked()
    asked = []
    monkeypatch.setattr(editor, 'confirm_delete', lambda *a, **k: asked.append(a) or True)
    # the project open runs it
    editor.in_use = lambda: {'P.Proto1.correspondences.xml'}
    select(editor, 'Proto1')
    editor.remove_proto_language()
    editor.in_use = lambda: set()
    # a preset names it
    select(editor, 'a', 'b')
    editor.new_proto_language('Proto1')
    editor.save_as('TRY')
    select(editor, 'Proto1')
    editor.remove_proto_language()
    # another proto-language has it
    write(rich, 'TRY', 'table = "T"\n')
    editor._read_presets()
    select(editor, 'a')
    editor.new_proto_language('Proto1')
    select(editor, 'b')
    editor.new_proto_language('Q')
    choose(editor, 'Q', 'P.Proto1.correspondences.xml')
    select(editor, 'Proto1')
    editor.remove_proto_language()
    assert asked == [] and (rich / 'P.Proto1.correspondences.xml').exists()
    # and a table not made in this session never is
    from gtk_presets import MADE
    MADE.pop(str(rich / 'P.Proto1.correspondences.xml'))
    select(editor, 'Q')
    editor.remove_proto_language()
    assert asked == [] and not editor.is_tree()


# ── splitting off a subgroup ────────────────────────────────────────────────────

def test_languages_split_off_get_copies_of_the_table_above(chooser, rich, monkeypatch):
    from gtk_presets import COPIES
    editor = chooser().setup_editor
    select(editor, 'a', 'b')
    assert editor.new_proto_button.get_label() == 'Split Off…'
    editor.split_off('Sub', COPIES)
    assert rows(editor) == [(0, None, 'P', 'P.P.correspondences.xml'),
                            (1, None, 'Sub', 'P.Sub.correspondences.xml'),
                            (2, True, 'a', 'a.data.xml'), (2, True, 'b', 'b.data.xml')]
    assert editor.setup() == presets.RunSetup(tree={'P': ['Sub'], 'Sub': ['a', 'b']})
    assert editor.copies == {'P.P.correspondences.xml': 'S', 'P.Sub.correspondences.xml': 'S'}
    # the subgroup's column above starts as the proto-forms; S stays as it was
    assert forms(read_made(rich, 'P')) == {'1': {'Sub': ['p']}, '2': {'Sub': ['a']}}
    assert forms(read_made(rich, 'Sub'))['1'] == {'a': ['p'], 'b': ['f']}
    assert (rich / 'P.S.correspondences.xml').read_text() == RICH
    # split again inside the subgroup: its table, a copy already, is not copied again
    select(editor, 'a')
    editor.split_off('Inner', COPIES)
    assert rows(editor)[1:3] == [(1, None, 'Sub', 'P.Sub.correspondences.xml'),
                                 (2, None, 'Inner', 'P.Inner.correspondences.xml')]
    assert editor.copies['P.Inner.correspondences.xml'] == 'Sub'
    # undone: Inner's table goes; then Sub's split, both copies, and P gets S back
    asked = []
    monkeypatch.setattr(editor, 'confirm_delete', lambda filenames, proto, changed=False,
                        restore=None: asked.append((filenames, restore)) or True)
    select(editor, 'Inner')
    editor.remove_proto_language()
    select(editor, 'Sub')
    editor.remove_proto_language()
    assert asked == [(['P.Inner.correspondences.xml'], None),
                     (['P.Sub.correspondences.xml', 'P.P.correspondences.xml'],
                      ('P', 'P.S.correspondences.xml'))]
    assert rows(editor) == [(0, None, 'P', 'P.S.correspondences.xml'),
                            (1, True, 'a', 'a.data.xml'), (1, True, 'b', 'b.data.xml')]
    assert sorted(editor.tables) == ['S', 'T']


def test_a_split_may_keep_the_table_above_or_make_none(chooser, rich):
    from gtk_presets import NO_TABLES, SUBGROUP_ONLY
    editor = chooser().setup_editor
    select(editor, 'a')
    editor.split_off('Sub', SUBGROUP_ONLY)
    assert [r[3] for r in rows(editor)[:2]] == ['P.S.correspondences.xml', 'P.Sub.correspondences.xml']
    select(editor, 'b')
    editor.split_off('Other', NO_TABLES)
    assert rows(editor)[-2] == (1, None, 'Other', '')
    # the stage above keeps S: its run gives S a column for each subgroup, to save
    assert sorted(editor.tables) == ['S', 'Sub', 'T']


def test_the_split_popover_asks_for_a_name(chooser, rich):
    from gtk_presets import COPIES, NO_TABLES, SUBGROUP_ONLY
    dialog = chooser()
    dialog.show_all()
    editor = dialog.setup_editor
    select(editor, 'a', 'b')
    editor.show_split()
    assert editor.split_entry.get_text() == 'Proto1'
    assert list(editor.split_radios) == [COPIES, SUBGROUP_ONLY, NO_TABLES]
    assert editor.split_radios[COPIES].get_active()
    editor.split_entry.set_text('a')
    editor.split_done()
    assert not editor.is_tree()     # a name in the tree already: said so, nothing done
    editor.split_entry.set_text('Ibero')
    editor.split_done()
    assert [r[2:] for r in rows(editor)[:2]] == [('P', 'P.P.correspondences.xml'),
                                                ('Ibero', 'P.Ibero.correspondences.xml')]
    # with nothing selected, an empty proto-language, as before
    editor.view.get_selection().unselect_all()
    assert editor.new_proto_button.get_label() == 'New Proto-language'
    assert 'Split Off' in editor.help_button.text.get_text()


def test_after_a_split_save_as_preset_comes_first(chooser, rich, monkeypatch):
    from gi.repository import Gtk
    from gtk_presets import COPIES
    dialog = chooser()
    dialog.show_all()
    editor = dialog.setup_editor

    def suggested():
        return editor.save_as_button.get_style_context().has_class('suggested-action')
    editor.preset_combo.set_active(1)       # BIG
    toggle(editor, 'b')     # an ordinary change: Save to BIG, as before
    assert editor.save_button.get_visible() and editor.save_button.get_label() == 'Save to BIG'
    assert not suggested() and editor._suggested_name() == 'BIG'
    toggle(editor, 'b')
    select(editor, 'a', 'b')
    editor.split_off('Sub', COPIES)
    # saved to BIG, the split would take its place: Save as Preset… instead, as Sub
    assert editor.changed() and not editor.save_button.get_visible() and suggested()
    assert 'BIG stays as it is' in editor.save_as_button.get_tooltip_text()
    asked = []

    def run(dialog_):
        asked.append([w.get_text() for w in dialog_.get_content_area().get_children()
                      if hasattr(w, 'get_text')])
        return Gtk.ResponseType.CANCEL
    monkeypatch.setattr(Gtk.Dialog, 'run', run)
    editor._ask_name()
    assert asked[0][1] == 'Sub' and 'BIG stays as it is' in asked[0][2]
    editor.save_as('Sub')       # saved, nothing is new to it
    assert editor.preset() == 'Sub' and not editor.changed() and not suggested()
    # BIG again, split the same way: a preset Sub there is, so Sub-2
    editor.preset_combo.set_active(1)
    select(editor, 'a', 'b')
    editor.split_off('Sub', COPIES)
    assert editor._suggested_name() == 'Sub-2'


def test_a_new_table_for_a_preset_that_names_one_is_saved_as_a_preset_of_its_own(chooser, rich):
    presets.write_preset(str(rich), 'P', 'TT', presets.RunSetup(table='T'))
    editor = chooser().setup_editor
    editor.preset_combo.set_active(2)       # TT
    choose(editor, 'P', 'Copy of S')
    assert editor.changed() and not editor.save_button.get_visible()
    assert editor._suggested_name() == 'P'      # the copy's name: named after P
    choose(editor, 'P', 'P.S.correspondences.xml')      # the project's own: Save to TT
    assert editor.save_button.get_visible() and editor._suggested_name() == 'TT'


# ── in the main window ──────────────────────────────────────────────────────────

def test_a_language_moved_into_a_copy_takes_its_column_from_the_source(window, rich):
    proto_tables.make_table(str(rich), 'P', 'Y', ['a'], source='S')
    assert use(window, setup=presets.RunSetup(tree={'X': ['Y'], 'Y': ['a', 'b']},
                                              tables={'X': 'S'}))
    pages = {page.proto_language_name: page for page in window.parameters_widget}
    assert pages['Y'].correspondence_sheet.names == ['a', 'b']
    assert forms(pages['Y'].parameters())['1'] == {'a': ['p'], 'b': ['f']}
    assert pages['X'].correspondence_sheet.names == ['a', 'b', 'Y']
    assert forms(pages['X'].parameters())['1']['Y'] == ['p']     # Y kept *p, at first
    assert 'correspondences' in window.status_bar.dirtied       # b's reflexes: to save
    assert window.tables_in_use('P') == {'P.S.correspondences.xml', 'P.Y.correspondences.xml'}
    assert window.tables_in_use('Q') == set()


def test_compare_tables_offers_what_a_copy_was_copied_from(window, rich, monkeypatch):
    proto_tables.make_table(str(rich), 'P', 'Y', ['a', 'b'], source='S')
    assert use(window, setup=presets.RunSetup(tree={'X': ['Y'], 'Y': ['a', 'b']},
                                              tables={'X': 'T'}))
    window.show_compare_tables()
    compare = window.compare_window
    texts = {row[1]: row[0] for row in compare.left.get_model()}
    assert texts['open:Y'] == 'This project: Y (as edited, copy of S)'
    assert texts[f'file:{rich / "P.Y.correspondences.xml"}'] == 'P ▸ Y (copy of S)'
    compare.left.set_active_id('open:Y')
    assert compare.right.get_active_id() == f'file:{rich / "P.S.correspondences.xml"}'
    compare.destroy()
