"""Tests for new_project.py (REgtk's New Project wizard, minus the GUI)
and projects.add_project."""
import os

import lxml.etree as ET
import pytest

import new_project
import projects
import read
import RE
from new_project import LanguageSource


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """A projects.toml of its own in tmp_path, which stands in for the repo
    root. Yields the path of projects.toml (which does not exist yet)."""
    cfg = tmp_path / 'projects.toml'
    monkeypatch.setattr(projects, '_config_path', lambda: str(cfg))
    monkeypatch.setattr(projects, 'projects', {})
    return cfg


def lexicon_xml(language, entries, extra=''):
    body = ''.join(f'<entry id="{language}{i}"><gl>{gloss}</gl>{extra}<hw>{form}</hw></entry>'
                   for i, (form, gloss) in enumerate(entries, 1))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<lexicon dialecte="{language}">{body}</lexicon>\n'


class TestAddProject:
    def test_starts_from_the_example(self, registry):
        (registry.parent / 'projects.toml.example').write_text(
            '# the example\nDIS = "projects/DIS"\n')
        projects.add_project('NEW', str(registry.parent / 'projects' / 'NEW'))
        text = registry.read_text()
        assert text.startswith('# the example\nDIS = "projects/DIS"\n')
        assert text.endswith('"NEW" = "projects/NEW"\n')
        assert set(projects.projects) == {'DIS', 'NEW'}

    def test_appends_and_keeps_comments(self, registry):
        registry.write_text('# mine\nOLD = "projects/OLD"')   # no final newline
        projects.add_project('NEW', str(registry.parent / 'projects' / 'NEW'))
        assert registry.read_text() == ('# mine\nOLD = "projects/OLD"\n'
                                        '"NEW" = "projects/NEW"\n')

    def test_outside_the_repo_is_absolute(self, registry, tmp_path_factory):
        elsewhere = str(tmp_path_factory.mktemp('elsewhere') / 'P')
        projects.add_project('P', elsewhere)
        assert projects.get_dirs()['P'] == os.path.abspath(elsewhere)

    def test_refuses_a_duplicate(self, registry):
        registry.write_text('OLD = "projects/OLD"\n')
        with pytest.raises(ValueError):
            projects.add_project('OLD', str(registry.parent / 'x'))


class TestReadLexiconFile:
    def test_xml_lexicon(self, tmp_path):
        path = tmp_path / 'ROMANCE.es.data.xml'
        path.write_text(lexicon_xml('es', [('jo', 'I'), ('tu', 'you')]), encoding='utf-8')
        source = new_project.read_lexicon_file(str(path))
        assert source.code == 'es'
        assert source.entries == [('jo', 'I'), ('tu', 'you')]
        assert source.source_file == str(path)

    def test_xml_without_dialecte_takes_the_file_name(self, tmp_path):
        path = tmp_path / 'X.fr.data.xml'
        path.write_text('<lexicon><entry id="1"><gl>I</gl><hw>ʒə</hw></entry></lexicon>',
                        encoding='utf-8')
        assert new_project.read_lexicon_file(str(path)).code == 'fr'

    def test_xml_that_is_not_a_lexicon(self, tmp_path):
        path = tmp_path / 'a.xml'
        path.write_text('<tableOfCorr/>')
        with pytest.raises(ValueError, match='not an RE lexicon'):
            new_project.read_lexicon_file(str(path))

    def test_tsv_with_header_and_comments(self, tmp_path):
        path = tmp_path / 'spanish words.tsv'
        path.write_text('Form\tGloss\n# a comment\njo\tI\n\n\ttu\nbos\tyou (pl)\n',
                        encoding='utf-8')
        source = new_project.read_lexicon_file(str(path))
        assert source.code == 'spanish_words'
        assert source.entries == [('jo', 'I'), ('bos', 'you (pl)')]
        assert source.source_file is None

    def test_csv_with_quoted_gloss(self, tmp_path):
        path = tmp_path / 'it.csv'
        path.write_text('io,I\n"noi","we, us"\nlui\n', encoding='utf-8')
        assert new_project.read_lexicon_file(str(path)).entries == [
            ('io', 'I'), ('noi', 'we, us'), ('lui', '')]


class TestChecks:
    def test_names(self):
        assert new_project.check_name('ROMANCE') is None
        assert new_project.check_name('ne-Latn', 'Language code') is None
        assert 'dots' in new_project.check_name('A.B')
        assert 'dots' in new_project.check_name('A B')
        assert 'empty' in new_project.check_name('')

    def test_directory(self, tmp_path):
        assert new_project.check_directory(str(tmp_path / 'new')) is None
        assert new_project.check_directory(str(tmp_path)) is None   # empty
        (tmp_path / 'f').write_text('')
        assert 'not empty' in new_project.check_directory(str(tmp_path))
        assert 'file' in new_project.check_directory(str(tmp_path / 'f'))

    def test_languages(self):
        assert 'at least one' in new_project.check_languages([])
        assert 'twice' in new_project.check_languages(
            [LanguageSource('a', [('x', '')]), LanguageSource('a', [('y', '')])])
        assert 'no entries' in new_project.check_languages(
            [LanguageSource('a', [('', 'gloss only')])])


class TestCreateProject:
    def test_typed_entries_make_a_project_that_opens(self, registry):
        directory = registry.parent / 'projects' / 'TOY'
        written = new_project.create_project('TOY', str(directory), [
            LanguageSource('aa', [('pata', 'foot'), ('', 'skipped'), ('ma', '')]),
            LanguageSource('bb', [('bata', 'foot')]),
        ])
        assert sorted(os.path.basename(p) for p in written) == [
            'TOY.aa.data.xml', 'TOY.bb.data.xml', 'TOY.standard.correspondences.xml']
        assert registry.read_text().endswith('"TOY" = "projects/TOY"\n')

        # It opens the way REgtk opens a project.
        settings = read.read_settings(projects.find_path('projects', 'TOY'), 'TOY',
                                      new_project.RECON_TOKEN)
        lexicons = read.read_attested_lexicons(settings)
        assert [(f.glyphs, f.gloss) for f in lexicons['aa'].forms] == [
            ('pata', 'foot'), ('ma', None)]
        tree = RE.parameter_tree_from_settings(settings, None)
        (parameters,) = tree.values()
        assert parameters.table.correspondences == []
        assert parameters.syllable_canon.regex.pattern == new_project.PLACEHOLDER_CANON
        assert settings.upstream[settings.upstream_target] == ['aa', 'bb']

    def test_xml_lexicon_is_copied_as_is(self, registry, tmp_path):
        source = tmp_path / 'src.xml'
        source.write_text(lexicon_xml('es', [('jo', 'I')], extra='<spell>yo</spell>'),
                          encoding='utf-8')
        new_project.create_project('P', str(tmp_path / 'P'),
                                   [new_project.read_lexicon_file(str(source))])
        assert (tmp_path / 'P' / 'P.es.data.xml').read_bytes() == source.read_bytes()

    def test_xml_lexicon_renamed(self, registry, tmp_path):
        source = tmp_path / 'src.xml'
        source.write_text(lexicon_xml('es', [('jo', 'I')], extra='<spell>yo</spell>'),
                          encoding='utf-8')
        language = new_project.read_lexicon_file(str(source))
        language.code = 'spa'
        new_project.create_project('P', str(tmp_path / 'P'), [language])
        root = ET.parse(str(tmp_path / 'P' / 'P.spa.data.xml')).getroot()
        assert root.get('dialecte') == 'spa'
        assert root.find('entry/spell').text == 'yo'

    def test_failure_leaves_nothing_behind(self, registry, tmp_path):
        bad = LanguageSource('es', [('jo', 'I')], source_file=str(tmp_path / 'missing.xml'))
        with pytest.raises(OSError):
            new_project.create_project('P', str(tmp_path / 'P'), [bad])
        assert not (tmp_path / 'P').exists()
        assert not registry.exists()

    def test_refuses_an_existing_project(self, registry, tmp_path):
        registry.write_text('P = "somewhere"\n')
        with pytest.raises(ValueError, match='already exists'):
            new_project.create_project('P', str(tmp_path / 'P'),
                                       [LanguageSource('a', [('x', '')])])
