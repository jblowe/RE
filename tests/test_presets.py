"""Presets: a project's PROJECT.<name>.preset.toml says which languages a
run reads, and which lexicon of each where it is not the one named after
the language, as SLAVIC's BIG preset reads cz.BIG.data.xml and the rest. A
lexicon's language is the one it declares, so the tables serve every
preset. The project chooser shows the languages to tick and the lexicons
to choose, and remembers a person's choice."""
import os

import pytest

import presets
import read
import utils

LEXICON = ('<?xml version="1.0" encoding="UTF-8"?>\n<lexicon dialecte="{0}">'
           '<entry id="{0}.1"><gl>water</gl><hw>{1}</hw></entry></lexicon>\n')
TABLE = '<tableOfCorr><parameters><canon value="(C*V)+C*"/></parameters></tableOfCorr>\n'


def lexicon(folder, filename, language, form='ti'):
    (folder / filename).write_text(LEXICON.format(language, form))


def preset(folder, name, *lexicons):
    (folder / f'P.{name}.preset.toml').write_text(
        'lexicons = [' + ', '.join(f'"{fn}"' for fn in lexicons) + ']\n')


@pytest.fixture
def project(tmp_path):
    """Lexicons a and b, each with a BIG version, and a BIG preset."""
    folder = tmp_path / 'P'
    folder.mkdir()
    (folder / 'P.T.correspondences.xml').write_text(TABLE)
    for language in 'ab':
        lexicon(folder, f'{language}.data.xml', language)
        lexicon(folder, f'{language}.BIG.data.xml', language, 'tika')
    preset(folder, 'BIG', 'a.BIG.data.xml', 'b.BIG.data.xml')
    return folder


def files(settings):
    return {language: os.path.basename(fn) for language, fn in settings.attested.items()}


def test_a_lexicon_declaring_a_siblings_language_is_another_version_of_it(project):
    assert utils.list_attested_languages(str(project)) == ['a', 'b']


def test_a_lexicon_named_otherwise_is_still_read(tmp_path):
    # GERMANIC's Gothic-O.data.xml declares GotP, and is its only lexicon
    lexicon(tmp_path, 'Gothic-O.data.xml', 'GotP')
    lexicon(tmp_path, 'OE-O.data.xml', 'OEP')
    assert utils.list_attested_languages(str(tmp_path)) == ['Gothic-O', 'OE-O']


def test_without_a_preset_a_run_reads_the_lexicons_named_after_their_languages(project):
    settings = read.read_settings(str(project), 'P', 'T')
    assert files(settings) == {'a': 'a.data.xml', 'b': 'b.data.xml'}


def test_a_preset_reads_the_lexicons_it_lists_under_the_languages_they_declare(project):
    settings = read.read_settings(str(project), 'P', 'T', preset='BIG')
    assert files(settings) == {'a': 'a.BIG.data.xml', 'b': 'b.BIG.data.xml'}
    assert list(settings.upstream.values()) == [['a', 'b']]
    lexicons = read.read_attested_lexicons(settings)
    assert [f.glyphs for f in lexicons['a'].forms] == ['tika']


def test_with_an_upstream_a_language_the_preset_does_not_list_reads_its_own(project):
    preset(project, 'HALF', 'a.BIG.data.xml')
    settings = read.read_settings(str(project), 'P', 'T', preset='HALF', upstream='X: a, b')
    assert files(settings) == {'a': 'a.BIG.data.xml', 'b': 'b.data.xml'}


def test_without_an_upstream_too_a_list_of_lexicons_swaps_only_theirs(project):
    preset(project, 'HALF', 'a.BIG.data.xml')
    assert files(read.read_settings(str(project), 'P', 'T', preset='HALF')) == \
        {'a': 'a.BIG.data.xml', 'b': 'b.data.xml'}


def test_an_unknown_preset(project):
    with pytest.raises(Exception, match='P.NONE.preset.toml'):
        read.read_settings(str(project), 'P', 'T', preset='NONE')


def test_a_preset_naming_a_missing_lexicon(project):
    preset(project, 'BAD', 'a.BIG.data.xml', 'c.data.xml')
    with pytest.raises(Exception, match='names c.data.xml, which is not in'):
        read.read_settings(str(project), 'P', 'T', preset='BAD')


def test_a_preset_naming_two_lexicons_of_one_language(project):
    preset(project, 'BAD', 'a.BIG.data.xml', 'a.data.xml')
    with pytest.raises(Exception, match='two lexicons of a'):
        read.read_settings(str(project), 'P', 'T', preset='BAD')


def test_a_preset_naming_a_lexicon_that_declares_no_language(project):
    (project / 'x.data.xml').write_text('<lexicon><entry/></lexicon>\n')
    preset(project, 'BAD', 'x.data.xml')
    with pytest.raises(Exception, match='declares no language'):
        read.read_settings(str(project), 'P', 'T', preset='BAD')


def write(folder, name, text):
    (folder / f'P.{name}.preset.toml').write_text(text)


def test_a_preset_may_leave_languages_out_and_give_others_another_lexicon(project):
    lexicon(project, 'c.data.xml', 'c')
    write(project, 'AC', 'languages = ["a", "c"]\n\n[lexicons]\na = "a.BIG.data.xml"\n')
    settings = read.read_settings(str(project), 'P', 'T', preset='AC')
    assert files(settings) == {'a': 'a.BIG.data.xml', 'c': 'c.data.xml'}
    assert list(settings.upstream.values()) == [['a', 'c']]


def test_a_setup_may_be_given_without_a_preset(project):
    setup = presets.RunSetup(['b'], {'b': 'b.BIG.data.xml'})
    assert files(read.read_settings(str(project), 'P', 'T', setup=setup)) == {'b': 'b.BIG.data.xml'}
    # it is what is read, whatever preset is named beside it
    assert files(read.read_settings(str(project), 'P', 'T', preset='BIG', setup=presets.DEFAULT)) \
        == {'a': 'a.data.xml', 'b': 'b.data.xml'}


def test_with_a_tree_a_setup_leaves_its_languages_out_of_it(project):
    lexicon(project, 'c.data.xml', 'c')
    settings = read.read_settings(str(project), 'P', 'T', upstream='X: Y, c; Y: a, b',
                                  setup=presets.RunSetup(['a', 'c']))
    assert files(settings) == {'a': 'a.data.xml', 'c': 'c.data.xml'}
    assert settings.upstream == {'X': ['Y', 'c'], 'Y': ['a']}
    with pytest.raises(Exception, match='Y has no languages left'):
        read.read_settings(str(project), 'P', 'T', upstream='X: Y, c; Y: a, b',
                           setup=presets.RunSetup(['c']))


def test_a_setup_naming_a_language_the_project_lacks(project):
    with pytest.raises(Exception, match='The languages z have no lexicon'):
        read.read_settings(str(project), 'P', 'T', setup=presets.RunSetup(['a', 'z']))


def test_a_preset_giving_a_language_a_lexicon_of_another(project):
    write(project, 'BAD', '[lexicons]\na = "b.BIG.data.xml"\n')
    with pytest.raises(Exception, match='has b.BIG.data.xml for a, but it is a lexicon of b'):
        read.read_settings(str(project), 'P', 'T', preset='BAD')


def test_a_preset_saved_reads_back_the_same(project):
    setup = presets.RunSetup(['a'], {'a': 'a.BIG.data.xml'})
    filename = presets.write_preset(str(project), 'P', 'ONE', setup)
    assert os.path.basename(filename) == 'P.ONE.preset.toml'
    assert presets.read_preset(str(project), 'P', 'ONE') == setup
    assert presets.preset_names(str(project), 'P') == ['BIG', 'ONE']


def test_the_lexicons_of_each_language_its_own_first(project):
    assert presets.project_lexicons(str(project), 'P') == {
        'a': ['a.data.xml', 'a.BIG.data.xml'], 'b': ['b.data.xml', 'b.BIG.data.xml']}


def test_what_may_name_a_preset():
    assert presets.check_name('no-OCS_2') is None
    assert presets.check_name('') == 'Give it a name.'
    assert presets.check_name('a.b') and presets.check_name('a b') and presets.check_name('../x')


def test_a_setup_of_no_languages(project):
    with pytest.raises(Exception, match='leaves every language out'):
        read.read_settings(str(project), 'P', 'T', setup=presets.RunSetup([]))


def tables(folder, *names):
    """More tables of correspondences in the project."""
    for name in names:
        (folder / f'P.{name}.correspondences.xml').write_text(TABLE)


def test_a_preset_with_a_table_and_a_tree(project):
    tables(project, 'X', 'Y')
    write(project, 'BAD', 'table = "Z"\n')
    with pytest.raises(Exception, match='names the table Z'):
        presets.read_preset(str(project), 'P', 'BAD')
    write(project, 'BAD', '[tree]\nX = ["a", "z"]\n')
    with pytest.raises(Exception, match='z has no lexicon'):
        presets.read_preset(str(project), 'P', 'BAD')
    write(project, 'BAD', '[tree]\nQ = ["a", "b"]\n')
    with pytest.raises(Exception, match='Q has no table'):
        presets.read_preset(str(project), 'P', 'BAD')
    # the top need not come first, and [tables] gives a proto-language another table
    write(project, 'TREE', '[tree]\nY = ["a"]\nQ = ["Y", "b"]\n\n[tables]\nQ = "X"\n')
    setup = presets.read_preset(str(project), 'P', 'TREE')
    assert list(setup.tree) == ['Q', 'Y']
    settings = read.read_settings(str(project), 'P', None, preset='TREE')
    assert {k: os.path.basename(v) for k, v in settings.proto_languages.items()} == \
        {'Q': 'P.X.correspondences.xml', 'Y': 'P.Y.correspondences.xml'}
    # written and read back
    presets.write_preset(str(project), 'P', 'AGAIN', setup)
    assert presets.read_preset(str(project), 'P', 'AGAIN') == setup
    # a table given on the command line is used over the preset's
    write(project, 'TT', 'table = "X"\n')
    assert os.path.basename(next(iter(read.read_settings(str(project), 'P', 'Y', preset='TT')
                                      .proto_languages.values()))) == 'P.Y.correspondences.xml'


# ── the run setup editor, in the project chooser ────────────────────────────────

@pytest.fixture
def chooser(project, tmp_path, monkeypatch):
    """A function making the project chooser, its settings in tmp_path."""
    gi = pytest.importorskip('gi')
    gi.require_version('Gtk', '3.0')
    import gtk_projects
    import projects
    monkeypatch.setattr(projects, 'projects', {'P': str(project)})
    monkeypatch.setattr(gtk_projects, '_SETTINGS_FILE', str(tmp_path / 're_settings.toml'))
    made = []
    def make():
        made.append(gtk_projects.ProjectManagerDialog(None))
        return made[-1]
    yield make
    for dialog in made:
        dialog.destroy()


def rows(editor):
    """The rows: (depth, ticked, name, lexicon or table); ticked None for a
    proto-language."""
    def walk(rows_, depth):
        for row in rows_:
            yield (depth, None if row[editor.PROTO] else row[editor.RUN],
                   row[editor.NAME], row[editor.VALUE])
            yield from walk(row.iterchildren(), depth + 1)
    return list(walk(editor.store, 0))


def path(editor, name):
    """The path of the row of name, as a string."""
    def find(rows_):
        for row in rows_:
            if row[editor.NAME] == name:
                return row.path.to_string()
            found = find(row.iterchildren())
            if found:
                return found
    return find(editor.store)


def toggle(editor, name):
    editor._on_toggled(None, path(editor, name))


def select(editor, *names):
    from gi.repository import Gtk
    selection = editor.view.get_selection()
    selection.unselect_all()
    for name in names:
        selection.select_path(Gtk.TreePath.new_from_string(path(editor, name)))


def choose(editor, name, value):
    """Choose value in the lexicon or table menu of the row of name."""
    row = editor.store[path(editor, name)]
    menu = row[editor.CHOICES]
    it = next(r.iter for r in menu if r[0] == value)
    editor._on_value_chosen(None, path(editor, name), it)


def open_menu(editor, name):
    """Open the lexicon or table menu of the row of name, as a click on it
    does; returns the menu (a Gtk.ComboBox)."""
    import gc
    from gi.repository import Gtk
    editor.view.set_cursor(Gtk.TreePath.new_from_string(path(editor, name)),
                           editor.view.get_column(2), True)
    gc.collect()        # no Python object holds it now
    menus = [w for w in editor.view.get_children() if isinstance(w, Gtk.ComboBox)]
    assert menus, f'the menu of {name} did not open'
    return menus[0]


FLAT = [(0, None, 'P', 'P.T.correspondences.xml'), (1, True, 'a', 'a.data.xml'),
        (1, True, 'b', 'b.data.xml')]


def test_the_chooser_shows_the_run_as_the_preset_chosen_has_it(chooser):
    editor = chooser().setup_editor
    assert [row[0] for row in editor.preset_combo.get_model()] == ['None', 'BIG']
    assert rows(editor) == FLAT
    assert editor.preset() is None and not editor.changed() and editor.recon() == 'T'
    editor.preset_combo.set_active(1)
    assert rows(editor) == [(0, None, 'P', 'P.T.correspondences.xml'),
                            (1, True, 'a', 'a.BIG.data.xml'), (1, True, 'b', 'b.BIG.data.xml')]
    assert editor.preset() == 'BIG' and not editor.changed()
    assert [r[0] for r in editor.store[path(editor, 'a')][editor.CHOICES]] \
        == ['a.data.xml', 'a.BIG.data.xml']


def test_a_lexicon_chosen_from_its_menu_is_the_one_read(chooser, project):
    dialog = chooser()
    editor = dialog.setup_editor
    menu = open_menu(editor, 'a')
    assert [r[0] for r in menu.get_model()] == ['a.data.xml', 'a.BIG.data.xml']
    menu.set_active(1)
    assert rows(editor)[1:] == [(1, True, 'a', 'a.BIG.data.xml'), (1, True, 'b', 'b.data.xml')]
    # read as opening the project reads it: the run and the Lexicons
    settings = read.read_settings(str(project), 'P', None,
                                  setup=dialog.get_selected()['run_setup'])
    assert files(settings) == {'a': 'a.BIG.data.xml', 'b': 'b.data.xml'}
    assert [f.glyphs for f in read.read_attested_lexicons(settings)['a'].forms] == ['tika']
    assert open_menu(editor, 'P')       # and a table's menu opens too


def test_a_setup_changed_is_remembered_with_its_preset(chooser):
    import gtk_projects
    import gtk_presets
    dialog = chooser()
    editor = dialog.setup_editor
    editor.preset_combo.set_active(1)
    toggle(editor, 'b')
    assert editor.changed() and editor.changed_label.get_text() == 'changed'
    chosen = dialog.get_selected()
    big = {'a': 'a.BIG.data.xml', 'b': 'b.BIG.data.xml'}
    assert chosen['preset'] == 'BIG' and chosen['recon'] == 'T'
    assert chosen['setup'] == chosen['run_setup'] == presets.RunSetup(['a'], big, 'T')
    assert gtk_presets.run_setup_label(chosen).startswith('Preset: BIG, changed · ')
    gtk_projects.save_project_ui_settings('P', chosen['recon'], chosen['mel'], chosen['fuzzy'],
                                          preset=chosen['preset'], setup=chosen['setup'])
    again = chooser().setup_editor
    assert again.preset() == 'BIG' and again.changed()
    assert rows(again)[1:] == [(1, True, 'a', 'a.BIG.data.xml'), (1, False, 'b', 'b.BIG.data.xml')]
    # a preset as it is is remembered by its name alone
    gtk_projects.save_project_ui_settings('P', chosen['recon'], None, None, preset='BIG')
    assert 'setup' not in gtk_projects.load_project_ui_settings('P')
    assert not chooser().setup_editor.changed()


def test_a_setup_saved_as_a_preset_is_chosen(chooser, project):
    editor = chooser().setup_editor
    toggle(editor, 'a')
    assert editor.changed() and not editor.save_button.get_visible()   # none is not saved over
    editor.save_as('JUSTB')
    assert editor.preset() == 'JUSTB' and not editor.changed()
    assert presets.read_preset(str(project), 'P', 'JUSTB') == presets.RunSetup(['b'], {}, 'T')
    assert [row[0] for row in editor.preset_combo.get_model()] == ['None', 'BIG', 'JUSTB']
    # and saved over, once changed
    toggle(editor, 'a')
    assert editor.save_button.get_visible() and editor.save_button.get_label() == 'Save to JUSTB'
    editor.save()
    assert presets.read_preset(str(project), 'P', 'JUSTB') == presets.RunSetup(None, {}, 'T')
    assert not editor.changed() and not editor.save_button.get_visible()


def test_a_preset_remembered_that_is_gone_is_none_with_the_changes(chooser, project):
    import gtk_projects
    presets.write_preset(str(project), 'P', 'GONE', presets.RunSetup(['a']))
    gtk_projects.save_project_ui_settings('P', 'T', None, None, preset='GONE',
                                          setup=presets.RunSetup(['b'], {}, 'T'))
    os.remove(project / 'P.GONE.preset.toml')
    dialog = chooser()
    assert dialog.setup_editor.preset() is None
    assert rows(dialog.setup_editor)[1:] == [(1, False, 'a', 'a.data.xml'), (1, True, 'b', 'b.data.xml')]
    assert dialog.get_selected()['setup'] == presets.RunSetup(['b'], {}, 'T')


def test_the_table_is_chosen_beside_a_preset_that_names_none(chooser, project):
    tables(project, 'U')
    presets.write_preset(str(project), 'P', 'TT', presets.RunSetup(table='T'))
    editor = chooser().setup_editor
    choose(editor, 'P', 'P.U.correspondences.xml')
    assert editor.recon() == 'U' and not editor.changed()
    editor.preset_combo.set_active(1)               # BIG: the table chosen still
    assert rows(editor)[0][3] == 'P.U.correspondences.xml' and not editor.changed()
    editor.preset_combo.set_active(2)               # TT: its own
    assert rows(editor)[0][3] == 'P.T.correspondences.xml'
    choose(editor, 'P', 'P.U.correspondences.xml')
    assert editor.changed() and editor.setup() == presets.RunSetup(table='U')


def test_languages_selected_make_a_proto_language_of_their_own(chooser, project):
    tables(project, 'X', 'Y')
    lexicon(project, 'c.data.xml', 'c')
    editor = chooser().setup_editor
    select(editor, 'a', 'b')
    editor.new_proto_language('Y')
    assert editor.is_tree() and editor.problems() == []
    assert rows(editor) == [(0, None, 'P', 'P.T.correspondences.xml'),
                            (1, None, 'Y', 'P.Y.correspondences.xml'),
                            (2, True, 'a', 'a.data.xml'), (2, True, 'b', 'b.data.xml'),
                            (1, True, 'c', 'c.data.xml')]
    assert editor.setup() == presets.RunSetup(tree={'P': ['Y', 'c'], 'Y': ['a', 'b']},
                                              tables={'P': 'T'})
    # the top renamed X takes its table
    editor._on_name_edited(None, path(editor, 'P'), 'X')
    assert editor.setup().tree == {'X': ['Y', 'c'], 'Y': ['a', 'b']} and editor.setup().tables == {}
    # rows dragged: b to the top, after c
    from gi.repository import Gtk
    assert editor.drop([Gtk.TreePath.new_from_string(path(editor, 'b'))],
                       Gtk.TreePath.new_from_string(path(editor, 'c')), Gtk.TreeViewDropPosition.AFTER)
    assert editor.setup().tree == {'X': ['Y', 'c', 'b'], 'Y': ['a']}
    assert not editor.drop([Gtk.TreePath.new_from_string(path(editor, 'X'))], None, None)  # not the top
    # a proto-language left with no language cannot be run
    toggle(editor, 'a')
    assert editor.problems() == ['Proto-language Y has no daughters.']
    toggle(editor, 'a')
    # and removed: its daughters go up, where it was
    select(editor, 'Y')
    editor.remove_proto_language()
    assert not editor.is_tree()
    assert [r[2] for r in rows(editor)] == ['X', 'a', 'c', 'b']
    assert editor.setup() == presets.RunSetup(table='X')


def test_a_tree_preset_is_shown_and_read(chooser, project):
    tables(project, 'X', 'Y')
    lexicon(project, 'c.data.xml', 'c')
    write(project, 'TREE', '[tree]\nX = ["Y", "c"]\nY = ["a"]\n')
    dialog = chooser()
    editor = dialog.setup_editor
    editor.preset_combo.set_active(2)
    assert rows(editor) == [(0, None, 'X', 'P.X.correspondences.xml'),
                            (1, None, 'Y', 'P.Y.correspondences.xml'),
                            (2, True, 'a', 'a.data.xml'), (1, True, 'c', 'c.data.xml'),
                            (1, False, 'b', 'b.data.xml')]      # not in the tree
    assert not editor.changed() and editor.name_column.get_title() == 'Tree'
    chosen = dialog.get_selected()
    settings = read.read_settings(str(project), 'P', None, setup=chosen['run_setup'])
    assert settings.upstream == {'X': ['Y', 'c'], 'Y': ['a']}
    assert {k: os.path.basename(v) for k, v in settings.proto_languages.items()} == \
        {'X': 'P.X.correspondences.xml', 'Y': 'P.Y.correspondences.xml'}
    toggle(editor, 'b')                             # ticked: into the top
    assert editor.changed() and editor.setup().tree == {'X': ['Y', 'c', 'b'], 'Y': ['a']}


def test_a_tree_chosen_before_trees_were_presets_is_kept(chooser, project):
    import gtk_projects
    tables(project, 'X', 'Y')
    gtk_projects._save_ui_settings({'P': {'recon': 'T', 'mel': '', 'fuzzy': '', 'preset': '',
                                          'upstream': 'X: Y, b; Y: a'}})
    editor = chooser().setup_editor
    assert editor.preset() is None and editor.changed()
    assert editor.setup().tree == {'X': ['Y', 'b'], 'Y': ['a']}


# ── the main window: changing what the project open runs ──────────────────────

MEL = ('<?xml version="1.0"?>\n<semantics><mel id="m1"><gl>water</gl><gl>rain</gl></mel>'
       '</semantics>\n')
FUZZY = ('<?xml version="1.0"?>\n<fuzzy><item dial="a" to="ti"><from>tu</from></item>'
         '</fuzzy>\n')
NOTHING = ' · MEL: none · Fuzzy: none'


def a_choice(project, preset=None, setup=None, mel=None, fuzzy=None, recon='T'):
    """What the run setup editor gives for preset (and setup, changed
    from it) in the project P."""
    import gtk_presets
    editor = gtk_presets.RunSetupEditor()
    editor.load(str(project), 'P', preset, setup, recon)
    run_setup = editor.setup()
    return {'project': 'P', 'preset': editor.preset(),
            'setup': run_setup if editor.changed() else None, 'run_setup': run_setup,
            'recon': editor.recon(), 'mel': mel, 'fuzzy': fuzzy}


@pytest.fixture
def window(project, tmp_path, monkeypatch):
    """The main window, with the project P open (each language's own
    lexicon), which also has a MEL file M and a fuzzy file F; what the
    window would show in a message box is in window.messages."""
    gi = pytest.importorskip('gi')
    gi.require_version('Gtk', '3.0')
    import sys
    import REgtk
    import gtk_projects
    import projects
    (project / 'P.M.mel.xml').write_text(MEL)
    (project / 'P.F.fuz.xml').write_text(FUZZY)
    monkeypatch.setattr(projects, 'projects', {'P': str(project)})
    monkeypatch.setattr(gtk_projects, '_SETTINGS_FILE', str(tmp_path / 're_settings.toml'))
    monkeypatch.setattr(REgtk.REWindow, 'open_project', lambda self, widget=None: None)
    monkeypatch.setattr(sys, 'excepthook', sys.excepthook)
    messages = []
    monkeypatch.setattr(REgtk, 'show_message',
                        lambda parent, text, detail='', kind=None: messages.append(text))
    w = REgtk.REWindow()
    w.messages = messages
    w.project = 'P'
    w.selection = a_choice(project)
    w.open_from_settings(read.read_settings(str(project), 'P', None, setup=w.selection['run_setup']))
    w.show_selection()
    yield w
    w.destroy()


def shown(window):
    """{language: [forms]} as the lexicons pane shows them."""
    return {lg: [f.glyphs for f in lex.forms] for lg, lex in window.lexicons_widget.lexicons().items()}


def edit(window, language, glyphs):
    page = next(p for p in window.lexicons_widget if p.language == language)
    page.store[0][0] = glyphs
    window.status_bar.add_dirty('lexicons')


def use(window, preset=None, setup=None, mel=None, fuzzy=None, recon='T'):
    return window.change_run_setup(a_choice(window.settings.directory_path, preset, setup, mel,
                                            fuzzy, recon))


def label(window):
    return window.run_setup_button.label.get_text()


def run_in(window):
    """Batch All Upstream in the window, as a click does, till it is done
    (after any run going, as opening the project starts one): the texts
    the line beside the spinner said while it ran."""
    import time
    from gi.repository import Gtk

    def finish():
        deadline = time.monotonic() + 60
        while window.running and time.monotonic() < deadline:
            Gtk.main_iteration_do(True)
        assert not window.running
    finish()
    said = []
    show = window._show_phase
    window._show_phase = lambda text, loads: (said.append(text), show(text, loads))[1]
    window.on_batch_all_upstream()
    finish()
    del window._show_phase
    return said


def test_a_run_whose_parse_may_never_end_asks_first(window, monkeypatch):
    import RE
    import gtk_endless
    run_in(window)                      # (none: no question, and a run as usual)
    asked, ran = [], []
    answer = [False]
    monkeypatch.setattr(gtk_endless, 'endless_findings',
                        lambda tree, upstream, languages: [('P', 'a', ['a chain'])])
    monkeypatch.setattr(gtk_endless, 'ask_to_run',
                        lambda parent, findings, show_row: (asked.append(findings), answer[0])[1])
    upstream = RE.upstream_tree
    monkeypatch.setattr(RE, 'upstream_tree',
                        lambda *a, **kw: (ran.append(kw.get('endless_ok')), upstream(*a, **kw))[1])
    window.on_batch_all_upstream()      # Cancel: no run
    assert asked == [[('P', 'a', ['a chain'])]] and not window.running and ran == []
    answer[0] = True                    # Run anyway
    run_in(window)
    assert ran == [True] and window.run_status.get_text().startswith('✓ Done at ')


def test_a_run_says_what_it_is_doing_then_when_it_was_done(window):
    said = run_in(window)
    making = said.index('Making sets')
    assert making and all(text.startswith('Parsing ') for text in said[:making])
    assert said[making:] == ['Making sets', 'Finding isolates', 'Showing results']
    done = window.run_status.get_text()
    assert done.startswith('✓ Done at ') and done.endswith(' s.')     # what it made: the Log
    run_in(window)
    assert window.run_status.get_text().endswith(' s. Since the last run: 0 sets gained, 0 lost.')


def test_the_window_names_what_it_runs(window):
    button = window.run_setup_button
    assert label(window) == 'Preset: none' + NOTHING and button.get_sensitive()
    assert window.status_bar.project_label.get_text() == 'project: P    ToC: T'
    button._on_show(None)
    assert rows(button.editor) == FLAT
    assert [r[0] for r in button.mel_combo.get_model()] == ['None', 'M']
    assert [r[0] for r in button.fuzzy_combo.get_model()] == ['None', 'F']
    assert not button.use_button.get_sensitive()
    toggle(button.editor, 'b')
    assert button.use_button.get_sensitive()
    toggle(button.editor, 'b')
    button.mel_combo.set_active(1)
    assert button.use_button.get_sensitive()


def test_languages_left_out_go_and_the_tables_stay(window):
    import gtk_projects
    import RE
    table = RE.TableOfCorrespondences(['a', 'b'])
    table.add_correspondence(RE.Correspondence('1', (None, None), ['C'], 't', {'a': ['t'], 'b': ['t']}))
    window._shown_parameters().replace_rows('correspondences', table)
    window.status_bar.add_dirty('correspondences')
    window.last_proto_lexicon = last = object()
    assert use(window, setup=presets.RunSetup(['a']))
    assert shown(window) == {'a': ['ti']}
    assert files(window.settings) == {'a': 'a.data.xml'}
    assert list(window.settings.upstream.values()) == [['a']]
    (parameters,) = window.read_tables().values()
    assert [c.id for c in parameters.table.correspondences] == ['1']
    assert window.status_bar.dirtied == {'correspondences'}
    assert window.last_proto_lexicon is last        # the next run is compared with it
    assert label(window) == 'Preset: none, changed' + NOTHING
    assert gtk_projects.load_project_ui_settings('P')['setup'] == presets.RunSetup(['a'], {}, 'T')


def test_a_lexicon_that_stays_keeps_its_edits(window):
    edit(window, 'a', 'tu')
    assert use(window, setup=presets.RunSetup(['a']))   # b, unchanged, goes unasked
    assert shown(window) == {'a': ['tu']}
    assert window.status_bar.lexicons_changed()


def test_a_preset_swaps_the_lexicons(window):
    assert use(window, 'BIG')
    assert shown(window) == {'a': ['tika'], 'b': ['tika']}
    assert files(window.settings) == {'a': 'a.BIG.data.xml', 'b': 'b.BIG.data.xml'}
    assert label(window) == 'Preset: BIG' + NOTHING
    assert not window.status_bar.dirtied
    # and back: the files are read again
    assert use(window)
    assert shown(window) == {'a': ['ti'], 'b': ['ti']}


def test_edits_to_a_lexicon_that_goes_are_asked_about(window, project, monkeypatch):
    from gi.repository import Gtk
    edit(window, 'b', 'tu')
    # cancelled: nothing changes
    monkeypatch.setattr(window, 'confirm_unsaved', lambda things: Gtk.ResponseType.CANCEL)
    assert not use(window, 'BIG')
    assert shown(window) == {'a': ['ti'], 'b': ['tu']} and window.status_bar.lexicons_changed()
    # saved first: b's file has the edit
    asked = []
    monkeypatch.setattr(window, 'confirm_unsaved',
                        lambda things: asked.append(things) or Gtk.ResponseType.ACCEPT)
    assert use(window, 'BIG')
    assert asked == [['the lexicon of b']]
    assert 'tu' in (project / 'b.data.xml').read_text()
    assert shown(window) == {'a': ['tika'], 'b': ['tika']} and not window.status_bar.dirtied


def test_edits_to_a_lexicon_that_goes_may_be_left(window, project, monkeypatch):
    from gi.repository import Gtk
    edit(window, 'b', 'tu')
    monkeypatch.setattr(window, 'confirm_unsaved', lambda things: Gtk.ResponseType.REJECT)
    assert use(window, setup=presets.RunSetup(['a']))
    assert shown(window) == {'a': ['ti']} and not window.status_bar.dirtied
    assert 'tu' not in (project / 'b.data.xml').read_text()


def test_nothing_changes_during_a_run_or_to_no_languages(window):
    window.running = True
    assert not use(window, 'BIG')
    window.running = False
    assert not use(window, setup=presets.RunSetup([]))
    assert window.messages == ['A run is under way.', 'These cannot be run.']
    assert shown(window) == {'a': ['ti'], 'b': ['ti']}


def test_another_table_is_read_and_edits_to_the_one_put_away_asked_about(window, project, monkeypatch):
    from gi.repository import Gtk
    tables(project, 'U')
    window.status_bar.add_dirty('correspondences')
    asked = []
    monkeypatch.setattr(window, 'confirm_unsaved',
                        lambda things: asked.append(things) or Gtk.ResponseType.REJECT)
    window.last_proto_lexicon = last = object()
    assert use(window, recon='U')
    assert asked == [['the tables']] and not window.status_bar.dirtied
    assert window.status_bar.project_label.get_text() == 'project: P    ToC: U'
    assert window.selection['recon'] == 'U' and window.last_proto_lexicon is last
    assert shown(window) == {'a': ['ti'], 'b': ['ti']}


def test_a_tree_preset_gives_a_table_to_each_stage(window, project):
    tables(project, 'X', 'Y')
    write(project, 'TREE', '[tree]\nX = ["Y", "b"]\nY = ["a"]\n')
    assert use(window, 'TREE')
    assert [page.proto_language_name for page in window.parameters_widget] == ['X', 'Y']
    assert window.settings.upstream == {'X': ['Y', 'b'], 'Y': ['a']}
    assert window.settings.upstream_target == 'X'
    assert window.status_bar.project_label.get_text() == 'project: P    tree: X: Y, b; Y: a'
    assert label(window) == 'Preset: TREE' + NOTHING
    # and back to one table
    assert use(window)
    assert [page.proto_language_name for page in window.parameters_widget] == ['P']


def test_a_mel_file_is_taken_up_and_the_sets_stay(window):
    import gtk_projects
    pane = window.sets_widget
    window.last_proto_lexicon = last = object()
    assert use(window, mel='M')
    assert window.sets_widget is pane               # nothing made again: the last run's sets stay
    assert window.last_proto_lexicon is last
    assert [m.glosses for m in window.mels] == [['water', 'rain']]
    assert window.mel_document.filename.endswith('P.M.mel.xml')
    (parameters,) = window.read_tables().values()
    assert parameters.mels is window.mels
    assert label(window) == 'Preset: none · MEL: M · Fuzzy: none'
    assert gtk_projects.load_project_ui_settings('P')['mel'] == 'M'
    # and put away
    assert use(window)
    assert window.mels is None and window.mel_document is None


def test_a_mel_file_with_changes_not_saved_is_asked_about(window, monkeypatch):
    from gi.repository import Gtk
    assert use(window, mel='M')
    window.mel_document.changed = True
    window.status_bar.add_dirty('mel')
    asked = []
    monkeypatch.setattr(window, 'confirm_unsaved',
                        lambda things: asked.append(things) or Gtk.ResponseType.REJECT)
    assert use(window)
    assert asked == [['the MEL file']] and not window.status_bar.dirtied


def test_a_fuzzy_file_is_taken_up(window):
    assert use(window, fuzzy='F')
    (page,) = window.parameters_widget
    assert page.fuzzy == {('a', 'tu'): 'ti'}
    (parameters,) = window.read_tables().values()
    assert parameters.fuzzy == {('a', 'tu'): 'ti'}
    assert use(window, setup=presets.RunSetup(['a']), fuzzy='F')     # kept when the lexicons change
    (parameters,) = window.read_tables().values()
    assert parameters.fuzzy == {('a', 'tu'): 'ti'}
    assert use(window)
    assert window.read_tables()['P'].fuzzy is None


def test_use_these_settings_changes_them(window, monkeypatch):
    import gtk_presets
    monkeypatch.setattr(gtk_presets.GLib, 'idle_add', lambda f, *args, **kwargs: f(*args))
    button = window.run_setup_button
    button._on_show(None)
    toggle(button.editor, 'b')
    button.fuzzy_combo.set_active(1)
    button._use()
    assert shown(window) == {'a': ['ti']}
    # the button is made again, naming them
    assert label(window) == 'Preset: none, changed · MEL: none · Fuzzy: F'


def test_a_preset_saved_from_the_window_can_then_be_used(window, project, monkeypatch):
    import gtk_presets
    monkeypatch.setattr(gtk_presets.GLib, 'idle_add', lambda f, *args, **kwargs: f(*args))
    assert use(window, 'BIG')
    button = window.run_setup_button
    button._on_show(None)
    toggle(button.editor, 'b')
    button.editor.save()                        # BIG now reads a only
    assert not button.editor.changed() and button.use_button.get_sensitive()
    button._use()
    assert shown(window) == {'a': ['tika']}
    assert window.selection['preset'] == 'BIG' and window.selection['setup'] is None


def test_what_cannot_be_run_is_not_used(window):
    button = window.run_setup_button
    button._on_show(None)
    toggle(button.editor, 'a')
    toggle(button.editor, 'b')
    assert button.editor.problems() == ['No language is ticked.']
    assert not button.use_button.get_sensitive()


def test_the_run_menu(window):
    menu_bar = window.get_child().get_children()[0]
    menus = {item.get_label(): [sub.get_label() for sub in item.get_submenu().get_children()]
             for item in menu_bar.get_children()}
    assert menus['Run'] == ['Batch All Upstream', 'Run Setup…', '', 'Compare with Previous Run…']
    # View keeps it too, where it was
    assert menus['View'][:2] == ['Show quick compare…', 'Compare Tables…']
