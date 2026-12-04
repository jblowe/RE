"""Help that takes no room until it is asked for: a window's '?' button pops
up how to use it, and links to its topic in the Help window, in place of a
line of small print at the bottom of the window."""
import pytest

gi = pytest.importorskip('gi')
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk  # noqa: E402

import gtk_common  # noqa: E402
from tests.test_presets import project, window  # noqa: E402,F401  (fixtures)


def labels(widget):
    """The text of every label in widget, as its containers hold them (a
    popover is not among them)."""
    if isinstance(widget, Gtk.Label):
        yield widget.get_text()
    if isinstance(widget, Gtk.Container):
        for child in widget.get_children():
            yield from labels(child)


class Main(Gtk.Window):
    """A main window: it has the Help."""
    def __init__(self):
        super().__init__()
        self.topics = []

    def show_help(self, widget=None, topic=None):
        self.topics.append(topic)


def follow_link(button):
    return button.text.emit('activate-link', 'help')


def test_the_button_pops_up_its_text_and_links_to_its_topic():
    main = Main()
    other = Gtk.Window(transient_for=main)
    button = gtk_common.help_button('<b>Drag</b> a gloss.', 'mels')
    other.add(button)
    assert button.get_label() == '?' and button.get_popover().get_child() is button.text
    assert button.text.get_text() == 'Drag a gloss.\n\nMore in the Help…'
    assert follow_link(button) and main.topics == ['mels']
    beside = Gtk.Window()               # a window beside the main window, not transient for it
    beside.main_window = main
    button = gtk_common.help_button('Click a region.', 'results')
    beside.add(button)
    follow_link(button)
    assert main.topics == ['mels', 'results']
    assert not gtk_common.show_help_topic(Gtk.Button(), 'mels')   # in no window
    assert gtk_common.help_button('Just this.').text.get_text() == 'Just this.'
    for w in (other, beside, main):
        w.destroy()


@pytest.fixture
def topics(window, monkeypatch):
    """The topics the windows of window open in its Help."""
    shown = []
    monkeypatch.setattr(window, 'show_help', lambda widget=None, topic=None: shown.append(topic))
    return shown


def test_the_main_window_says_what_right_clicking_a_form_does(window, topics):
    button = window.help_button
    assert 'Right-click a form' in button.text.get_text()
    assert button.get_parent() is window.run_setup_button.get_parent()     # the run row
    follow_link(button)
    assert topics == ['start']


def test_the_lexicon_editor_has_its_shortcuts_under_its_question_mark(window, topics):
    import REgtk
    editor = REgtk.LexiconEditorWindow(window, window.lexicons_widget, window.status_bar,
                                       window.form_actions)
    assert 'duplicates the selected one' in editor.help_button.text.get_text()
    assert not any('duplicates' in text for text in labels(editor))
    follow_link(editor.help_button)
    assert topics == ['lexicons']
    editor.destroy()


def test_the_mel_window_has_its_dragging_under_its_question_mark(window, project, topics):
    import mel_edit
    from gtk_mel import HINT, MelWindow
    mels = MelWindow(window, mel_edit.MelDocument(str(project / 'P.M.mel.xml')),
                     list(window.lexicons_widget.lexicons().values()), on_save=lambda: None)
    assert mels.help_button.text.get_text().startswith(HINT)
    assert HINT not in list(labels(mels))
    follow_link(mels.help_button)
    assert topics == ['mels']
    mels.destroy()


def test_the_compare_window_has_its_legend_under_its_question_mark(window, topics):
    window.show_compare_tables()
    compare = window.compare_window
    assert 'only in the left table' in compare.help_button.text.get_text()
    assert not any('only in the left table' in text for text in labels(compare))
    assert 'More in the Help' not in compare.help_button.text.get_text()    # no topic, no link
    compare.destroy()


def test_the_overlaps_window_links_to_the_results(window, topics):
    window.show_overlaps()
    follow_link(window.overlaps_window.help_button)
    assert topics == ['results']
    window.overlaps_window.destroy()
