"""Closely related dialects can share a column of the table of
correspondences. A run may read a dialect with a sister's column (a run
setup's or preset's [columns], c = "a"), to try it before it has a column
of its own: the run gives it a copy of that column, rules and listed morph
reflexes too, and the table stays as it is. Or a column may be copied into
the table for good, to edit as the dialect's own (proto_tables.copy_columns)."""
import contextlib
import io
import types

import pytest

import RE
import morphology
import presets
import proto_tables
import read
from tests.test_presets import lexicon, write

TABLE = ('<tableOfCorr><parameters><class name="V" value="a,e,i"/><canon value="(C*V)+C*"/>'
         '</parameters>'
         '<corr num="1"><proto syll="C">t</proto><modern dialecte="a"><seg>t</seg></modern>'
         '<modern dialecte="b"><seg>d</seg></modern></corr>'
         '<corr num="2"><proto syll="V">i</proto><modern dialecte="a"><seg>i</seg></modern>'
         '<modern dialecte="b"><seg>e</seg></modern></corr>'
         '<rule num="r1" stage="1"><input>o</input><outcome languages="b">u</outcome></rule>'
         '<rule num="r2" stage="1"><input>u</input><outcome languages="a,b">o</outcome></rule>'
         '<quirk id="x1"><source_id>b.1</source_id><lg>b</lg><lx>xu</lx><gl>fire</gl>'
         '<alternative>tu</alternative><analysis_slot/><analysis_value/></quirk>'
         '</tableOfCorr>\n')


@pytest.fixture
def dialects(tmp_path):
    """The project P: a table T with columns for a and b, and lexicons of
    a (ti), b (de) and c (ti), a dialect the table has no column for."""
    folder = tmp_path / 'P'
    folder.mkdir()
    (folder / 'P.T.correspondences.xml').write_text(TABLE)
    for language, form in (('a', 'ti'), ('b', 'de'), ('c', 'ti')):
        lexicon(folder, f'{language}.data.xml', language, form)
    return folder


def quietly(f, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return f(*args, **kwargs)


def table(folder):
    return read.read_correspondence_file(str(folder / 'P.T.correspondences.xml'), 'P', None, None)


def forms(parameters):
    return {c.id: dict(c.daughter_forms) for c in parameters.table.correspondences}


def run(folder, **kwargs):
    settings = quietly(read.read_settings, str(folder), 'P', 'T', **kwargs)
    return settings, quietly(RE.upstream, settings, only_with_mel=False)


def sets(result):
    return sorted((f.glyphs, sorted(f'{s.language} {s.glyphs}' for s in f.supporting_forms))
                  for f in result.forms)


# ── in a setup and a preset ─────────────────────────────────────────────────────

def test_a_setup_says_which_column_a_language_reads():
    setup = presets.RunSetup(columns={'c': 'a'})
    assert setup.as_dict() == {'columns': {'c': 'a'}}
    assert presets.RunSetup.from_dict(setup.as_dict()) == setup
    assert setup != presets.RunSetup()
    assert 'columns' in repr(setup)


def test_a_preset_saved_with_columns_reads_back_the_same(dialects):
    setup = presets.RunSetup(['a', 'c'], table='T', columns={'c': 'a'})
    filename = presets.write_preset(str(dialects), 'P', 'TRY', setup)
    assert '[columns]\nc = "a"' in open(filename).read()
    assert presets.read_preset(str(dialects), 'P', 'TRY') == setup


def test_a_preset_of_columns_alone(dialects):
    write(dialects, 'TRY', '[columns]\nc = "a"\n')
    assert presets.read_preset(str(dialects), 'P', 'TRY') == presets.RunSetup(columns={'c': 'a'})


@pytest.mark.parametrize('text, problem', [
    ('[columns]\nd = "a"\n', 'd is to read the column of a, but has no lexicon'),
    ('[columns]\nc = "c"\n', 'c is to read the column of c, its own'),
    ('[columns]\nc = 1\n', 'c must name the language whose column it reads'),
    ('columns = ["a"]\n', 'columns must be a table'),
])
def test_a_preset_whose_columns_cannot_be_read(dialects, text, problem):
    write(dialects, 'BAD', text)
    with pytest.raises(Exception, match=problem):
        presets.read_preset(str(dialects), 'P', 'BAD')


def test_the_settings_of_a_run_have_the_columns_of_the_languages_it_reads(dialects):
    write(dialects, 'TRY', '[columns]\nc = "a"\n')
    settings = quietly(read.read_settings, str(dialects), 'P', 'T', preset='TRY')
    assert settings.columns == {'c': 'a'}
    # a language left out reads nothing
    setup = presets.RunSetup(['a', 'b'], columns={'c': 'a'})
    assert quietly(read.read_settings, str(dialects), 'P', 'T', setup=setup).columns == {}


# ── a run ───────────────────────────────────────────────────────────────────────

def test_a_language_with_no_column_is_not_run_until_it_reads_a_sisters(dialects):
    _, result = run(dialects)
    assert sets(result) == [('ti', ['a ti', 'b de'])]
    settings, result = run(dialects, setup=presets.RunSetup(columns={'c': 'a'}))
    assert sets(result) == [('ti', ['a ti', 'b de', 'c ti'])]
    # the table is as it was
    assert table(dialects).table.daughter_languages == ['a', 'b']


def test_a_language_reads_a_sisters_column_over_its_own(dialects):
    # c read with b's column cannot parse ti: b has d and e
    _, result = run(dialects, setup=presets.RunSetup(columns={'c': 'b'}))
    assert sets(result) == [('ti', ['a ti', 'b de'])]
    # b read with a's column cannot parse its own de
    settings, result = run(dialects, setup=presets.RunSetup(columns={'b': 'a', 'c': 'a'}))
    assert sets(result) == [('ti', ['a ti', 'c ti'])]
    assert [f.glyphs for f in result.statistics.failed_parses if f.language == 'b'] == ['de']


def test_a_column_the_table_lacks_cannot_be_read(dialects):
    lexicon(dialects, 'd.data.xml', 'd')
    with pytest.raises(ValueError, match='c is to read the column of d, but the table of '
                                         'P has no column for d'):
        run(dialects, setup=presets.RunSetup(columns={'c': 'd'}))


# ── copying columns ─────────────────────────────────────────────────────────────

def test_a_column_copied_comes_after_its_source_with_its_rules(dialects):
    parameters = proto_tables.copy_columns(table(dialects), {'c': 'a'})
    assert parameters.table.daughter_languages == ['a', 'c', 'b']
    assert forms(parameters) == {'1': {'a': ['t'], 'b': ['d'], 'c': ['t']},
                                 '2': {'a': ['i'], 'b': ['e'], 'c': ['i']}}
    assert [(r.id, r.languages) for r in parameters.table.rules] == [('r1', ['b']),
                                                                     ('r2', ['a', 'c', 'b'])]
    # a copy, not the same list: editing one leaves the other
    parameters.table.correspondences[0].daughter_forms['c'].append('d')
    assert parameters.table.correspondences[0].daughter_forms['a'] == ['t']
    # exceptions stay their language's
    assert [q.language for q in parameters.table.quirks.values()] == ['b']


def test_a_column_copied_over_another_takes_its_place_and_rules(dialects):
    parameters = proto_tables.copy_columns(table(dialects), {'b': 'a'})
    assert parameters.table.daughter_languages == ['a', 'b']
    assert forms(parameters)['1'] == {'a': ['t'], 'b': ['t']}
    # b's own rule goes; it has a's
    assert [(r.id, r.languages) for r in parameters.table.rules] == [('r2', ['a', 'b'])]


def test_columns_are_copied_as_the_table_has_them(dialects):
    parameters = proto_tables.copy_columns(table(dialects), {'c': 'b', 'b': 'a'})
    assert forms(parameters)['1'] == {'a': ['t'], 'b': ['t'], 'c': ['d']}
    assert [(r.id, r.languages) for r in parameters.table.rules] == [('r1', ['c']),
                                                                     ('r2', ['a', 'b', 'c'])]


def test_a_column_the_table_lacks_cannot_be_copied(dialects):
    with pytest.raises(ValueError, match='no column for d'):
        proto_tables.copy_columns(table(dialects), {'c': 'd'})


def test_listed_morph_reflexes_are_copied_too():
    morphs = [morphology.Morph('m1', 'Sfx', '', 'ka', {'a': ['-ka'], 'c': ['-ko']}),
              morphology.Morph('m2', 'Sfx', '', 'ta', {'b': ['-da']})]
    parameters = types.SimpleNamespace(table=RE.TableOfCorrespondences(['a', 'b']),
                                       morphology=types.SimpleNamespace(morphs=morphs,
                                                                        _listed='cached'))
    proto_tables.copy_columns(parameters, {'c': 'a', 'b': 'a'})
    assert [m.reflexes for m in morphs] == [{'a': ['-ka'], 'c': ['-ka'], 'b': ['-ka']},
                                            {}]
    assert parameters.morphology._listed is None


def test_in_a_tree_a_language_borrows_from_its_own_stages_table(dialects):
    one, two = table(dialects), table(dialects)
    two.table.daughter_languages = ['b']
    tree = {'X': one, 'Y': two}
    proto_tables.borrow_columns(tree, {'X': ['Y', 'a', 'c'], 'Y': ['b']}, {'c': 'a'})
    assert one.table.daughter_languages == ['a', 'c', 'b']
    with pytest.raises(ValueError, match='the table of Y has no column for d'):
        proto_tables.borrow_columns({'X': table(dialects), 'Y': two},
                                    {'X': ['Y', 'a'], 'Y': ['b', 'c']}, {'c': 'd'})
    # a language not in the run borrows nothing
    assert proto_tables.borrow_columns({'X': one, 'Y': two}, {'X': ['Y'], 'Y': ['b']},
                                       {'e': 'a'})['X'] is one


def test_a_language_reading_anothers_column_gets_no_empty_one(dialects):
    tree = {'X': table(dialects), 'Y': table(dialects)}
    proto_tables.add_missing_columns(tree, {'X': ['Y', 'c'], 'Y': ['a', 'b']}, str(dialects),
                                     'P', {}, borrowed={'c': 'a'})
    assert tree['X'].table.daughter_languages == ['a', 'b', 'Y']


# ── in the run setup editor ─────────────────────────────────────────────────────

from tests.test_presets import chooser, path, run_in, use, window  # noqa: E402,F401


@pytest.fixture
def project(dialects):
    """The project the chooser and window fixtures open: dialects."""
    return dialects


def note(editor, name):
    it = editor.store.get_iter(path(editor, name))
    return editor.column_note(editor.store, it)


def menu_items(menu):
    """{label: item} of a menu and its submenus."""
    found = {}
    for item in menu.get_children():
        label = item.get_label() if hasattr(item, 'get_label') else None
        if label:
            found[label] = item
        if hasattr(item, 'get_submenu') and item.get_submenu() is not None:
            found.update(menu_items(item.get_submenu()))
    return found


def test_a_language_with_no_column_says_so_and_may_read_a_sisters(chooser):
    editor = chooser().setup_editor
    assert note(editor, 'a') is None
    assert note(editor, 'c') == ('· no column', True)
    # not a problem: it is just not run
    assert editor.problems() == []
    assert editor.problems_label.get_text() == 'c has no column in the table of P, so it is not run:'
    assert editor.borrow_button.get_visible()
    items = editor.borrow_menu.get_children()
    assert [item.get_label() for item in items] == ['a', 'b']
    items[0].activate()
    assert editor.columns == {'c': 'a'} and note(editor, 'c') == ('· a’s column', False)
    assert editor.setup() == presets.RunSetup(table='T', columns={'c': 'a'})
    assert editor.changed() and not editor.borrow_button.get_visible()
    assert editor.problems_label.get_text() == ''
    # unticked, it is not run, and says nothing of it
    editor.set_column('c', None)
    editor._on_toggled(None, path(editor, 'c'))
    assert note(editor, 'c') is None and not editor.borrow_button.get_visible()


def test_a_languages_right_click_menu_chooses_its_column(chooser):
    from gi.repository import Gtk
    editor = chooser().setup_editor
    assert editor.column_menu(Gtk.TreePath.new_from_string(path(editor, 'P'))) is None
    items = menu_items(editor.column_menu(Gtk.TreePath.new_from_string(path(editor, 'b'))))
    assert list(items) == ['Read with the Column of', 'Its Own', 'a']
    assert items['Its Own'].get_active() and not items['a'].get_active()
    items['a'].activate()
    assert editor.columns == {'b': 'a'}
    items = menu_items(editor.column_menu(Gtk.TreePath.new_from_string(path(editor, 'b'))))
    assert items['a'].get_active() and not items['Its Own'].get_active()
    items['Its Own'].activate()
    assert editor.columns == {} and not editor.changed()


def test_a_preset_with_columns_is_shown_and_saved(chooser, project):
    write(project, 'TRY', 'table = "T"\n\n[columns]\nc = "b"\n')
    editor = chooser().setup_editor
    editor.preset_combo.set_active([r[0] for r in editor.preset_combo.get_model()].index('TRY'))
    assert editor.columns == {'c': 'b'} and not editor.changed()
    assert note(editor, 'c') == ('· b’s column', False)
    editor.set_column('c', 'a')
    assert editor.changed()
    editor.save_as('TRY2')
    assert presets.read_preset(str(project), 'P', 'TRY2').columns == {'c': 'a'}
    # a column the table lacks cannot be run
    editor.set_column('c', 'x')
    assert editor.problems() == ['c is to read the column of x, which the table of P has none of.']
    assert note(editor, 'c') == ('· x’s column, which its table has none of', True)


# ── in the main window ──────────────────────────────────────────────────────────

def reflexes(window):
    """The reflexes of each set of the last run."""
    return sorted(sorted(f'{s.language} {s.glyphs}' for s in form.supporting_forms)
                  for form in window.last_proto_lexicon.forms)


def page(window):
    return window.parameters_widget.get_nth_page(0)


def settle():
    """Do what windows have left to do when idle (the sets pane scrolls to
    its place once filled), while they are there: done once a window is
    gone, that fails, in a test after."""
    from gi.repository import Gtk
    while Gtk.events_pending():
        Gtk.main_iteration()


def test_a_run_in_the_window_reads_a_language_with_a_sisters_column(window):
    run_in(window)
    assert reflexes(window) == [['a ti', 'b de']]
    assert use(window, setup=presets.RunSetup(columns={'c': 'a'}))
    assert window.settings.columns == {'c': 'a'}
    assert window.run_setup_button.label.get_text().startswith('Preset: none, changed')
    run_in(window)
    assert reflexes(window) == [['a ti', 'b de', 'c ti']]
    # the table shown is as it was, and a's column counts c's reflexes too
    sheet = page(window).correspondence_sheet
    assert sheet.names == ['a', 'b']
    assert sheet.uses[('1', 'a', 't')] == 2 and sheet.uses[('1', 'b', 'd')] == 1
    # a column its table lacks cannot be run
    window.settings.columns = {'c': 'x'}
    window.on_batch_all_upstream()
    assert not window.running and window.messages[-1] == 'This cannot be run.'
    settle()


def test_a_column_duplicated_is_the_languages_own_to_edit_and_save(window, project):
    use(window, setup=presets.RunSetup(columns={'c': 'a'}))
    p = page(window)
    p.correspondence_sheet.store[1][-1] = False         # row 2 disabled
    window.copy_column(p, 'a', 'c')
    p = page(window)
    sheet = p.correspondence_sheet
    assert sheet.names == ['a', 'c', 'b']
    assert [list(row) for row in sheet.store] == [['1', '', 'C', 't', 't', 't', 'd', True],
                                                  ['2', '', 'V', 'i', 'i', 'i', 'e', False]]
    assert [row[4] for row in p.rule_sheet.store] == ['b', 'a, c, b']
    assert 'correspondences' in window.status_bar.dirtied
    # c reads its own column now, not a's, and the run setup says so
    assert window.settings.columns == {} and window.selection['run_setup'].columns == {}
    assert window.selection['setup'] is None
    window.save_project(None)
    saved = table(project)
    assert saved.table.daughter_languages == ['a', 'c', 'b']
    assert forms(saved)['2'] == {'a': ['i'], 'b': ['e'], 'c': ['i']}


def test_duplicating_over_a_column_asks_first(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window, 'ask_column_copy', lambda p, source=None: ('a', 'b'))
    monkeypatch.setattr(window, 'confirm_replace_column',
                        lambda source, target: asked.append((source, target)) or False)
    window.duplicate_column()
    assert asked == [('a', 'b')] and page(window).correspondence_sheet.names == ['a', 'b']
    assert [list(r)[4:6] for r in page(window).correspondence_sheet.store] == [['t', 'd'],
                                                                             ['i', 'e']]
    monkeypatch.setattr(window, 'confirm_replace_column', lambda source, target: True)
    window.duplicate_column()
    p = page(window)
    assert [list(r)[4:6] for r in p.correspondence_sheet.store] == [['t', 't'], ['i', 'i']]
    # b's own rule r1 goes; it has a's
    assert [(row[0], row[4]) for row in p.rule_sheet.store] == [('r2', 'a, b')]


def test_a_column_headers_menu_duplicates_it(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window, 'ask_column_copy',
                        lambda p, source=None: asked.append((p, source)))
    sheet = page(window).correspondence_sheet
    items = menu_items(sheet.header_menu('b'))
    assert list(items) == ['Duplicate Column…']
    items['Duplicate Column…'].activate()
    assert asked == [(page(window), 'b')]


def test_the_dialog_offers_the_languages_with_no_column(window, monkeypatch):
    import sys
    import traceback
    from gi.repository import GLib, Gtk
    errors = []         # (not shown in a dialog, which would wait for a click)
    monkeypatch.setattr(sys, 'excepthook',
                        lambda *e: errors.append(''.join(traceback.format_exception(*e))))
    settle()        # what a window of a test before may have left to do
    errors.clear()
    use(window, setup=presets.RunSetup(columns={'c': 'b'}))
    assert window.column_candidates(page(window)) == ['c']
    seen = []

    def answer():
        dialog, sources, entry, error = window.column_dialog
        seen.append((sources.get_active_text(), entry.get_text()))
        if len(seen) == 1:          # the language read with b's column is offered
            sources.set_active(0)
            seen.append((sources.get_active_text(), entry.get_text()))
            entry.set_text('a')
            dialog.response(Gtk.ResponseType.OK)        # a's own: not taken
            GLib.idle_add(answer)
        elif len(seen) == 3:
            seen.append(error.get_text())
            entry.set_text('d')
            dialog.response(Gtk.ResponseType.OK)
        return False
    GLib.idle_add(answer)
    assert window.ask_column_copy(page(window), 'b') == ('a', 'd')
    assert seen == [('b', 'c'), ('a', 'c'), ('a', 'a'), 'That is a’s own column.']
    assert errors == []
