"""REgtk lists the languages in the order of the tables' columns
everywhere, not their lexicons' (alphabetical) order: the lexicons' tabs,
the Table index, the Lexicon Index, and the rows of Isolates and Failed
Parses, each language's in the order the run gave them."""

import pytest

import read

gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

import REgtk
import projects
import gtk_projects
from .test_presets import run_in

TABLE = """<?xml version="1.0"?>
<tableOfCorr>
  <parameters><canon value="(C*V)+C*"/></parameters>
  <corr num="1"><proto syll="C">t</proto>
    <modern dialecte="b"><seg>t</seg></modern><modern dialecte="a"><seg>t</seg></modern></corr>
  <corr num="2"><proto syll="V">i</proto>
    <modern dialecte="b"><seg>i</seg></modern><modern dialecte="a"><seg>i</seg></modern></corr>
</tableOfCorr>
"""


def lexicon(language, *forms):
    entries = ''.join(f'<entry id="{language}.{n}"><gl>g{n}</gl><hw>{form}</hw></entry>'
                      for n, form in enumerate(forms))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<lexicon dialecte="{language}">{entries}</lexicon>\n'


@pytest.fixture
def window(tmp_path, monkeypatch):
    """The main window with the project P open, whose table has b's column
    before a's; each language has a form in a set (ti), an isolate and a
    form with no parse (z)."""
    folder = tmp_path / 'P'
    folder.mkdir()
    (folder / 'P.T.correspondences.xml').write_text(TABLE)
    (folder / 'a.data.xml').write_text(lexicon('a', 'ti', 'tit', 'za'))
    (folder / 'b.data.xml').write_text(lexicon('b', 'ti', 'it', 'zb'))
    monkeypatch.setattr(projects, 'projects', {'P': str(folder)})
    monkeypatch.setattr(gtk_projects, '_SETTINGS_FILE', str(tmp_path / 're_settings.toml'))
    monkeypatch.setattr(REgtk.REWindow, 'open_project', lambda self, widget=None: None)
    w = REgtk.REWindow()
    w.project = 'P'
    w.open_from_settings(read.read_settings(str(folder), 'P', 'T'))
    yield w
    w.destroy()


def test_every_list_of_the_languages_goes_as_the_table_does(window):
    assert [page.language for page in window.lexicons_widget] == ['b', 'a']
    assert [button.get_label() for button in window.table_index_widget.enum.get_children()] == [
        'any', 'b', 'a']
    notebook = window.lexicon_index_widget
    assert [notebook.get_tab_label_text(page) for page in notebook] == ['b', 'a']
    run_in(window)
    isolates = window.isolates_widget.store
    assert [(row[0], row[1]) for row in isolates] == [('b', 'it'), ('a', 'tit')]
    assert [(row[0], row[1]) for row in window.failed_parses_widget.store] == [('b', 'zb'), ('a', 'za')]
