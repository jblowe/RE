"""Presets: a project's PROJECT.<name>.preset.toml lists the lexicons a run
reads in place of the ones named after their languages, as SLAVIC's BIG
preset lists cz.BIG.data.xml and the rest. A lexicon's language is the one
it declares, so the tables serve every preset."""
import os

import pytest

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


def test_the_project_chooser_offers_the_presets_and_remembers_the_choice(
        project, tmp_path, monkeypatch):
    gi = pytest.importorskip('gi')
    gi.require_version('Gtk', '3.0')
    import gtk_projects
    import projects
    monkeypatch.setattr(projects, 'projects', {'P': str(project)})
    monkeypatch.setattr(gtk_projects, '_SETTINGS_FILE', str(tmp_path / 're_settings.toml'))

    dialog = gtk_projects.ProjectManagerDialog(None)
    assert [row[0] for row in dialog.preset_combo.get_model()] == ['N/A', 'BIG']
    assert dialog.get_selected()['preset'] is None
    dialog.preset_combo.set_active(1)
    chosen = dialog.get_selected()
    assert chosen['preset'] == 'BIG'
    dialog.destroy()

    gtk_projects.save_project_ui_settings('P', chosen['recon'], chosen['mel'],
                                          chosen['fuzzy'], chosen['upstream'],
                                          preset=chosen['preset'])
    dialog = gtk_projects.ProjectManagerDialog(None)
    assert dialog.get_selected()['preset'] == 'BIG'
    dialog.destroy()
