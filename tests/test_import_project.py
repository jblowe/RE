"""Tests for import_project.py (REgtk's Import Project dialog, minus the
GUI): finding project folders and adding them to projects.toml."""
import os

import pytest

import import_project
import projects
import read


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """A projects.toml of its own, in a folder standing in for the repo
    root."""
    root = tmp_path / 'repo'
    root.mkdir()
    cfg = root / 'projects.toml'
    monkeypatch.setattr(projects, '_config_path', lambda: str(cfg))
    monkeypatch.setattr(projects, 'projects', {})
    return cfg


LEXICON = ('<?xml version="1.0" encoding="UTF-8"?>\n<lexicon dialecte="{0}">'
           '<entry id="{0}1"><gl>water</gl><hw>ti</hw></entry></lexicon>\n')
TABLE = '<tableOfCorr><parameters><canon value="(C*V)+C*"/></parameters></tableOfCorr>\n'


def make_project(folder, prefix, languages, tables=('C794',), mels=()):
    folder.mkdir(parents=True)
    for language in languages:
        (folder / f'{prefix}{language}.data.xml').write_text(LEXICON.format(language))
    for table in tables:
        (folder / f'{prefix}{table}.correspondences.xml').write_text(TABLE)
    for mel in mels:
        (folder / f'{prefix}{mel}.mel.xml').write_text('<mels/>\n')
    return str(folder)


@pytest.fixture
def private(tmp_path):
    """A folder of private projects, like RE-Tamangish-files."""
    top = tmp_path / 'private'
    make_project(top / 'TGTM', 'TGTM.', ['gha', 'mar', 'tuk'],
                 tables=['C794', 'C2023'], mels=['hand'])
    # files named for another project, as in TGTM94SETS
    make_project(top / 'TGTM94SETS', 'TGTM.', ['gha', 'syang'])
    (top / 'notes').mkdir()                     # not a project
    (top / 'notes' / 'readme.txt').write_text('')
    (top / '.git').mkdir()
    return top


def test_a_project_folder_is_found_with_what_it_holds(registry, private):
    [found] = import_project.find_projects(str(private / 'TGTM'))
    assert found.name == 'TGTM'
    assert found.directory == str(private / 'TGTM')
    assert found.languages == ['gha', 'mar', 'tuk']
    assert sorted(found.tables) == ['C2023', 'C794']
    assert found.mels == ['hand']
    assert found.registered_as is None


def test_a_folder_of_projects_lists_each(registry, private):
    found = import_project.find_projects(str(private))
    assert [(f.name, os.path.basename(f.directory)) for f in found] == [
        ('TGTM', 'TGTM'), ('TGTM94SETS', 'TGTM94SETS')]


def test_no_projects(registry, private, tmp_path):
    assert import_project.find_projects(str(private / 'notes')) == []
    assert import_project.find_projects(str(tmp_path / 'nowhere')) == []


def test_importing_adds_the_folder_to_projects_toml(registry, private):
    folder = str(private / 'TGTM')
    assert import_project.import_projects([('TGTM', folder)]) == []   # no files written
    assert projects.get_dirs()['TGTM'] == folder
    assert projects.projects['TGTM'] == folder                      # the dialog's list too
    assert registry.read_text().endswith(f'"TGTM" = "{folder}"\n')
    # and the project can be read as it is
    settings = read.read_settings(folder, 'TGTM', 'C794')
    assert sorted(settings.attested) == ['gha', 'mar', 'tuk']


def test_several_at_once(registry, private):
    chosen = [(f.name, f.directory) for f in import_project.find_projects(str(private))]
    import_project.import_projects(chosen)
    assert set(projects.get_dirs()) == {'TGTM', 'TGTM94SETS'}


def test_a_folder_already_listed_is_shown_as_such(registry, private):
    import_project.import_projects([('TGTM', str(private / 'TGTM'))])
    found = {f.name: f for f in import_project.find_projects(str(private))}
    assert found['TGTM'].registered_as == 'TGTM'
    assert found['TGTM94SETS'].registered_as is None
    with pytest.raises(ValueError, match='already in the list, as TGTM'):
        import_project.import_projects([('OTHER', str(private / 'TGTM'))])


def test_the_same_folder_by_a_symbolic_link_is_already_listed(registry, private, tmp_path):
    import_project.import_projects([('TGTM', str(private / 'TGTM'))])
    link = tmp_path / 'link'
    os.symlink(private / 'TGTM', link)
    [found] = import_project.find_projects(str(link))
    assert found.registered_as == 'TGTM'


def test_a_name_in_use_is_numbered(registry, private, tmp_path):
    registry.write_text(f'TGTM = "{tmp_path / "elsewhere"}"\n')
    [found] = import_project.find_projects(str(private / 'TGTM'))
    assert found.name == 'TGTM_2'


def test_a_folder_name_that_is_no_project_name(registry, tmp_path):
    folder = make_project(tmp_path / 'my project.v2', '', ['es'])
    [found] = import_project.find_projects(folder)
    assert found.name == 'my_project_v2'


def test_problems(registry, private):
    tgtm, sets = str(private / 'TGTM'), str(private / 'TGTM94SETS')
    registry.write_text('OLD = "x"\n')
    check = import_project.check_import
    assert check([('TGTM', tgtm)]) is None
    assert 'Choose a project' in check([])
    assert 'no dots or spaces' in check([('TG TM', tgtm)])
    assert 'already exists' in check([('OLD', tgtm)])
    assert 'Two projects are called "X"' in check([('X', tgtm), ('X', sets)])
    assert 'holds no lexicons' in check([('N', str(private / 'notes'))])
    with pytest.raises(ValueError):
        import_project.import_projects([('OLD', tgtm)])
    assert registry.read_text() == 'OLD = "x"\n'          # nothing added


def test_a_project_with_no_table_gets_an_empty_one(registry, tmp_path):
    # like projects/KIRANTI: lexicons, no table of correspondences yet
    folder = make_project(tmp_path / 'KIRANTI', '', ['bantawa', 'limbu'], tables=())
    [found] = import_project.find_projects(folder)
    assert found.tables == []
    written = import_project.import_projects([('KIRANTI', folder)])
    assert written == [os.path.join(folder, 'KIRANTI.standard.correspondences.xml')]
    settings = read.read_settings(folder, 'KIRANTI', 'standard')
    assert sorted(settings.attested) == ['bantawa', 'limbu']


def test_inside_the_repository_the_path_is_relative(registry):
    folder = make_project(registry.parent / 'projects' / 'GERMANIC', 'GERMANIC.', ['ON'])
    import_project.import_projects([('GERMANIC', folder)])
    assert registry.read_text().endswith('"GERMANIC" = "projects/GERMANIC"\n')
