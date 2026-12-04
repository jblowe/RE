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


# ── the project chooser ─────────────────────────────────────────────────────────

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
    return [(row[editor.RUN], row[editor.LANGUAGE], row[editor.LEXICON]) for row in editor.store]


def test_the_chooser_shows_the_languages_as_the_preset_chosen_has_them(chooser):
    editor = chooser().setup_editor
    assert [row[0] for row in editor.preset_combo.get_model()] == ['Default', 'BIG']
    assert rows(editor) == [(True, 'a', 'a.data.xml'), (True, 'b', 'b.data.xml')]
    assert editor.preset() is None and not editor.changed()
    editor.preset_combo.set_active(1)
    assert rows(editor) == [(True, 'a', 'a.BIG.data.xml'), (True, 'b', 'b.BIG.data.xml')]
    assert editor.preset() == 'BIG' and not editor.changed()
    assert [r[0] for r in editor.store[0][editor.LEXICONS]] == ['a.data.xml', 'a.BIG.data.xml']


def test_a_setup_changed_is_remembered_with_its_preset(chooser):
    import gtk_projects
    import gtk_presets
    dialog = chooser()
    editor = dialog.setup_editor
    editor.preset_combo.set_active(1)
    editor._on_toggled(None, '1')                   # untick b
    assert editor.changed() and editor.changed_label.get_text() == 'changed'
    chosen = dialog.get_selected()
    assert chosen['preset'] == 'BIG'
    assert chosen['setup'] == presets.RunSetup(['a'], {'a': 'a.BIG.data.xml', 'b': 'b.BIG.data.xml'})
    assert gtk_presets.setup_label(chosen['preset'], True) == 'BIG, changed'
    gtk_projects.save_project_ui_settings('P', chosen['recon'], chosen['mel'], chosen['fuzzy'],
                                          chosen['upstream'], preset=chosen['preset'],
                                          setup=chosen['setup'])
    again = chooser().setup_editor
    assert again.preset() == 'BIG' and again.changed()
    assert rows(again) == [(True, 'a', 'a.BIG.data.xml'), (False, 'b', 'b.BIG.data.xml')]
    # a preset as it is is remembered by its name alone
    gtk_projects.save_project_ui_settings('P', chosen['recon'], None, None, None, preset='BIG')
    assert 'setup' not in gtk_projects.load_project_ui_settings('P')
    assert not chooser().setup_editor.changed()


def test_a_setup_saved_as_a_preset_is_chosen(chooser, project):
    editor = chooser().setup_editor
    editor._on_toggled(None, '0')                   # untick a
    assert editor.changed() and not editor.save_button.get_visible()   # Default is not saved over
    editor.save_as('JUSTB')
    assert editor.preset() == 'JUSTB' and not editor.changed()
    assert presets.read_preset(str(project), 'P', 'JUSTB') == presets.RunSetup(['b'])
    assert [row[0] for row in editor.preset_combo.get_model()] == ['Default', 'BIG', 'JUSTB']
    # and saved over, once changed: all of them now, so it lists them
    editor._on_toggled(None, '0')
    assert editor.save_button.get_visible() and editor.save_button.get_label() == 'Save to JUSTB'
    editor.save()
    assert presets.read_preset(str(project), 'P', 'JUSTB') == presets.RunSetup(['a', 'b'])
    assert not editor.changed() and not editor.save_button.get_visible()


def test_a_preset_remembered_that_is_gone_is_the_default_with_the_changes(chooser, project):
    import gtk_projects
    presets.write_preset(str(project), 'P', 'GONE', presets.RunSetup(['a']))
    gtk_projects.save_project_ui_settings('P', None, None, None, None, preset='GONE',
                                          setup=presets.RunSetup(['b']))
    os.remove(project / 'P.GONE.preset.toml')
    dialog = chooser()
    assert dialog.setup_editor.preset() is None
    assert rows(dialog.setup_editor) == [(False, 'a', 'a.data.xml'), (True, 'b', 'b.data.xml')]
    assert dialog.get_selected()['setup'] == presets.RunSetup(['b'])


# ── the main window: changing what the project open runs ──────────────────────

MEL = ('<?xml version="1.0"?>\n<semantics><mel id="m1"><gl>water</gl><gl>rain</gl></mel>'
       '</semantics>\n')
FUZZY = ('<?xml version="1.0"?>\n<fuzzy><item dial="a" to="ti"><from>tu</from></item>'
         '</fuzzy>\n')
NOTHING = ' · MEL: none · Fuzzy: none'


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
    w.selection = dict(project='P', recon='T', mel=None, fuzzy=None, upstream=None,
                       preset=None, setup=None)
    w.open_from_settings(read.read_settings(str(project), 'P', 'T'))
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


def use(window, preset=None, setup=None, mel=None, fuzzy=None):
    return window.change_run_setup(preset, setup, mel, fuzzy)


def label(window):
    return window.run_setup_button.label.get_text()


def test_the_window_names_what_it_runs(window):
    button = window.run_setup_button
    assert label(window) == 'Languages: all' + NOTHING and button.get_sensitive()
    assert window.status_bar.project_label.get_text() == 'project: P    ToC: T'
    button._on_show(None)
    assert rows(button.editor) == [(True, 'a', 'a.data.xml'), (True, 'b', 'b.data.xml')]
    assert [r[0] for r in button.mel_combo.get_model()] == ['None', 'M']
    assert [r[0] for r in button.fuzzy_combo.get_model()] == ['None', 'F']
    assert not button.use_button.get_sensitive()
    button.editor._on_toggled(None, '1')
    assert button.use_button.get_sensitive()
    button.editor._on_toggled(None, '1')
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
    assert label(window) == 'Languages: Default, changed' + NOTHING
    assert gtk_projects.load_project_ui_settings('P')['setup'] == presets.RunSetup(['a'])


def test_a_lexicon_that_stays_keeps_its_edits(window):
    edit(window, 'a', 'tu')
    assert use(window, setup=presets.RunSetup(['a']))   # b, unchanged, goes unasked
    assert shown(window) == {'a': ['tu']}
    assert window.status_bar.lexicons_changed()


def test_a_preset_swaps_the_lexicons(window):
    assert use(window, 'BIG')
    assert shown(window) == {'a': ['tika'], 'b': ['tika']}
    assert files(window.settings) == {'a': 'a.BIG.data.xml', 'b': 'b.BIG.data.xml'}
    assert label(window) == 'Languages: BIG' + NOTHING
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
    assert label(window) == 'Languages: all · MEL: M · Fuzzy: none'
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
    button.editor._on_toggled(None, '1')
    button.fuzzy_combo.set_active(1)
    button._use()
    assert shown(window) == {'a': ['ti']}
    # the button is made again, naming them
    assert label(window) == 'Languages: Default, changed · MEL: none · Fuzzy: F'


def test_a_preset_saved_from_the_window_can_then_be_used(window, project, monkeypatch):
    import gtk_presets
    monkeypatch.setattr(gtk_presets.GLib, 'idle_add', lambda f, *args, **kwargs: f(*args))
    assert use(window, 'BIG')
    button = window.run_setup_button
    button._on_show(None)
    button.editor._on_toggled(None, '1')
    button.editor.save()                        # BIG now reads a only
    assert not button.editor.changed() and button.use_button.get_sensitive()
    button._use()
    assert shown(window) == {'a': ['tika']}
    assert window.selection['preset'] == 'BIG' and window.selection['setup'] is None


def test_the_run_menu(window):
    menu_bar = window.get_child().get_children()[0]
    menus = {item.get_label(): [sub.get_label() for sub in item.get_submenu().get_children()]
             for item in menu_bar.get_children()}
    assert menus['Run'] == ['Batch All Upstream', 'Run Setup…', '', 'Compare with Previous Run…']
    assert not any('compare' in item.lower() for item in menus['View'] if item and 'Tables' not in item)
