import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GObject, GLib, Pango
import RE
import read
import mel
from utils import parse_spec_value, spec_display, spec_for_storage, all_glosses
import threading
import re
import unicodedata
import sys
import serialize
import os
try:
    import tomllib
except ImportError:
    import tomli as tomllib
import tomli_w
import load_hooks
import projects
import new_project
import import_project
import checkpoint
from version import get_version
from datetime import datetime
import xml.etree.ElementTree as ET
import traceback

# ── Per-project UI settings (recon/mel/fuzzy/upstream) ───────────────────────
# Saved next to projects.toml as re_settings.toml so they survive restarts.

_SETTINGS_FILE = os.path.normpath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 're_settings.toml'))

def _load_ui_settings() -> dict:
    try:
        with open(_SETTINGS_FILE, 'rb') as f:
            return tomllib.load(f)
    except Exception:
        return {}

def _save_ui_settings(data: dict) -> None:
    try:
        with open(_SETTINGS_FILE, 'wb') as f:
            tomli_w.dump(data, f)
    except Exception as e:
        print(f'Could not save UI settings: {e}')

def load_project_ui_settings(project: str) -> dict:
    return _load_ui_settings().get(project, {})

def save_project_ui_settings(project: str, recon, mel, fuzzy, upstream):
    data = _load_ui_settings()
    # TOML doesn't support null; store None as empty string, restore on load
    data[project] = {
        'recon':    recon    or '',
        'mel':      mel      or '',
        'fuzzy':    fuzzy    or '',
        'upstream': upstream or '',
    }
    _save_ui_settings(data)
import itertools
import collections
from utils import natural_sort_key, find_candidates, list_attested_languages
import reconstruction_tree

class ProjectManagerDialog(Gtk.Dialog):
    """Dialog to choose a project."""
    def __init__(self, parent):
        Gtk.Dialog.__init__(self, title="Select Project", parent=parent, flags=0)
        self.set_default_size(600, 380)

        self.add_button(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL)
        self.add_button("Open", Gtk.ResponseType.OK)

        content = self.get_content_area()
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        content.add(vbox)

        # Top explanatory label, and the way to make a new project
        top = Gtk.Box(spacing=8)
        label = Gtk.Label(label="Choose a project to open, start a new one, "
                                "or import one you already have:")
        label.set_halign(Gtk.Align.START)
        top.pack_start(label, True, True, 0)
        top.pack_end(make_clickable_button("Import Project…", self.on_import_project),
                     False, False, 0)
        top.pack_end(make_clickable_button("New Project…", self.on_new_project),
                     False, False, 0)
        vbox.pack_start(top, False, False, 0)

        # Tree/List of projects
        self.store = Gtk.ListStore(str)  # project_name
        self.tree = Gtk.TreeView(model=self.store)
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn("Project", renderer, text=0)
        self.tree.append_column(column)

        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.add(self.tree)
        vbox.pack_start(scroller, True, True, 0)

        # Controls: mel/fuzzy/recon
        controls = Gtk.Box(spacing=8)
        self.mel_combo = Gtk.ComboBoxText()
        controls.pack_start(make_labeled_entry(self.mel_combo, 'mel:'), False, False, 0)

        self.recon_combo = Gtk.ComboBoxText()
        controls.pack_start(make_labeled_entry(self.recon_combo, 'recon:'), False, False, 0)

        self.fuzzy_combo = Gtk.ComboBoxText()
        controls.pack_start(make_labeled_entry(self.fuzzy_combo, 'fuzzy:'), False, False, 0)

        vbox.pack_start(controls, False, False, 0)

        # Upstream parameter (optional free-form string)
        self.upstream_entry = Gtk.Entry()
        self.upstream_entry.set_hexpand(True)
        self.upstream_entry.set_placeholder_text(
            'blank for one proto-language; click Tree… to reconstruct in stages')
        upstream_row = make_labeled_entry(self.upstream_entry, 'upstream:')
        upstream_row.pack_end(make_clickable_button('Tree…', self.on_edit_tree),
                              False, False, 0)
        vbox.pack_start(upstream_row, False, False, 0)

        # Update mel/recon choices when a project is selected
        self.tree.get_selection().connect("changed", self.on_project_selection_changed)

        self.fill_projects()
        self.show_all()

    def fill_projects(self, select=None):
        """List the registered projects and select *select* (default: the
        first one)."""
        self.store.clear()
        for name in projects.projects or {}:
            row = self.store.append([name])
            if name == select:
                self.tree.set_cursor(self.store.get_path(row))
        if select is None and len(self.store) > 0:
            self.tree.set_cursor(self.store.get_path(self.store.get_iter_first()))

    def on_edit_tree(self, _button):
        """Edit the upstream setting as a tree."""
        selected = self.get_selected()
        if selected is None:
            return
        project = selected['project']
        dialog = ReconstructionTreeDialog(self, project, projects.projects[project],
                                          self.upstream_entry.get_text(),
                                          selected['recon'])
        if dialog.run() == Gtk.ResponseType.OK:
            self.upstream_entry.set_text(dialog.upstream())
        dialog.destroy()

    def on_new_project(self, _button):
        NewProjectAssistant(self, on_created=self.on_project_created)

    def on_project_created(self, name):
        """Select the project just made and open it."""
        self.fill_projects(select=name)
        self.response(Gtk.ResponseType.OK)

    def on_import_project(self, _button):
        """Add projects already on disk to the list, and select the first."""
        names = ImportProjectDialog(self).run_for_names()
        if names:
            self.fill_projects(select=names[0])

    def on_project_selection_changed(self, selection):
        model, iter_ = selection.get_selected()
        if iter_ is None:
            return
        project = model.get_value(iter_, 0)
        self.mel_combo.remove_all()
        self.recon_combo.remove_all()
        self.fuzzy_combo.remove_all()
        try:
            recons = find_candidates(projects.projects[project], 'correspondences.xml', project)
            mels = find_candidates(projects.projects[project], 'mel.xml', project)
            fuzzies = find_candidates(projects.projects[project], 'fuz.xml', project)
            self.mel_combo.append_text('N/A')
            for mel in mels:
                self.mel_combo.append_text(mel)
            self.recon_combo.append_text('N/A')
            for recon in recons:
                self.recon_combo.append_text(recon)
            self.fuzzy_combo.append_text('N/A')
            for fuzzy in fuzzies:
                self.fuzzy_combo.append_text(fuzzy)
            # Defaults (overridden below if saved settings exist)
            self.mel_combo.set_active(0)                      # default N/A
            self.recon_combo.set_active(1 if recons else 0)   # default first recon if present
            self.fuzzy_combo.set_active(0)                    # default N/A
            self.upstream_entry.set_text('')
            # Restore last-used settings for this project
            saved = load_project_ui_settings(project)
            if saved.get('recon') and saved['recon'] in recons:
                self.recon_combo.set_active(recons.index(saved['recon']) + 1)
            if saved.get('mel') and saved['mel'] in mels:
                self.mel_combo.set_active(mels.index(saved['mel']) + 1)
            if saved.get('fuzzy') and saved['fuzzy'] in fuzzies:
                self.fuzzy_combo.set_active(fuzzies.index(saved['fuzzy']) + 1)
            if saved.get('upstream'):
                self.upstream_entry.set_text(saved['upstream'])
        except Exception as e:
            print("Could not parse mel/recon/fuzzy options from", project, e)


    def get_selected(self):
        sel = self.tree.get_selection()
        model, iter_ = sel.get_selected()
        if iter_ is None:
            return None
        project = model.get_value(iter_, 0)
        # read controls; 'N/A' selection resolves to None
        def combo_value(combo):
            t = combo.get_active_text()
            return None if (t is None or t == 'N/A') else t
        upstream_text = self.upstream_entry.get_text().strip()
        return {
            'project':  project,
            'mel':      combo_value(self.mel_combo),
            'recon':    combo_value(self.recon_combo),
            'fuzzy':    combo_value(self.fuzzy_combo),
            'upstream': upstream_text if upstream_text else None,
        }

class WrappedTextBuffer():
    def __init__(self, buffer):
        self.buffer = buffer
    def write(self, string):
        GLib.idle_add(lambda string: self.buffer.insert(self.buffer.get_end_iter(),
                                                   string, len(string)),
                      string,
                      priority=GLib.PRIORITY_DEFAULT)
    def flush(self):
        pass

class Pane(Gtk.ScrolledWindow):
    def __init__(self, vexpand=False, hexpand=False):
        super().__init__()
        self.set_vexpand(vexpand)
        self.set_hexpand(hexpand)

def make_clickable_button(label, action):
    button = Gtk.Button(label=label)
    button.connect('clicked', action)
    return button

def make_tabs_scrollable(notebook):
    """Keep a notebook with many tabs (one per language) usable.

    The tab row scrolls (arrows at its ends) instead of widening the
    notebook past its pane, and a ▾ button at its end lists every tab, so
    any one is a click away; so does right-clicking the tab row."""
    notebook.set_scrollable(True)
    notebook.popup_enable()

    button = Gtk.Button()
    button.set_relief(Gtk.ReliefStyle.NONE)
    button.set_tooltip_text('Go to…')
    button.add(Gtk.Image.new_from_icon_name('pan-down-symbolic',
                                            Gtk.IconSize.BUTTON))

    def go_to(_item, page_num):
        notebook.set_current_page(page_num)

    def show_menu(_button):
        menu = Gtk.Menu()
        current = notebook.get_current_page()
        for i in range(notebook.get_n_pages()):
            text = notebook.get_tab_label_text(notebook.get_nth_page(i)) or str(i + 1)
            item = Gtk.MenuItem(label=text)
            if i == current:
                item.get_child().set_markup(
                    f'<b>{GLib.markup_escape_text(text)}</b>')
            item.connect('activate', go_to, i)
            menu.append(item)
        menu.show_all()
        menu.attach_to_widget(button, None)
        menu.popup_at_widget(button, Gdk.Gravity.SOUTH_EAST,
                             Gdk.Gravity.NORTH_EAST, None)

    button.connect('clicked', show_menu)
    button.show_all()
    notebook.set_action_widget(button, Gtk.PackType.END)
    return notebook

def make_labeled_entry(entry, label='Insert text here'):
    box = Gtk.Box()
    label = Gtk.Label(label=label)
    box.add(label)
    box.add(entry)
    return box

def tab_key_press_handler(view, event):
    if Gdk.keyval_name(event.keyval) == 'Tab':
        path, column = view.get_cursor()
        columns = view.get_columns()
        index = columns.index(column)
        next_column = columns[index + 1
                              if index + 1 < len(columns)
                              else 0]
        # timeout needed to save cell contents
        GLib.timeout_add(50, view.set_cursor,
                         path, next_column, True)

class Entry(Gtk.Entry):
    def __init__(self, initial, status_bar):
        super().__init__(hexpand=True)
        self.set_text(initial)
        self.connect("changed", lambda entry: status_bar.add_dirty('entry'))

class EnumerationWidget(Gtk.Box):
    def __init__(self, states, initial_state, on_toggle=lambda: None):
        super().__init__()
        self.state = initial_state
        self.on_toggle = on_toggle
        first_button = None
        for state in states:
            if first_button:
                button = Gtk.RadioButton.new_from_widget(first_button)
            else:
                button = Gtk.RadioButton.new_with_label_from_widget(None, state)
                first_button = button
            button.set_label(state)
            button.connect("toggled", self.on_button_toggled, state)
            if initial_state == state:
                button.set_active(True)
            self.pack_start(button, False, False, 0)

    def on_button_toggled(self, button, state):
        if button.get_active():
            if self.state != state:
                self.state = state
                self.on_toggle()

    def get_state(self):
        return self.state

class ContextMatchTypeEntry(EnumerationWidget):
    def __init__(self, initial_state, status_bar):
        super().__init__(['constituent', 'glyphs'], initial_state,
                         on_toggle = lambda: status_bar.add_dirty('context_match'))

class SyllableCanonWidget(Gtk.Expander):
    def __init__(self, syllable_canon, status_bar):
        super().__init__(label='Syllable Canon')
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(box)
        self.regex_entry = Entry(syllable_canon.regex.pattern, status_bar)
        self.sound_class_widget = SoundClassSheet(syllable_canon.sound_classes, status_bar)
        self.supra_segmental_entry = Entry(spec_for_storage(syllable_canon), status_bar)
        self.context_match_type_entry = ContextMatchTypeEntry(syllable_canon.context_match_type, status_bar)
        box.add(make_labeled_entry(self.regex_entry, 'Syllable regex:'))
        box.add(make_labeled_entry(self.supra_segmental_entry, 'Supra-segmentals:'))
        box.add(make_labeled_entry(self.context_match_type_entry, 'Context match type'))
        box.add(self.sound_class_widget)

    def syllable_canon(self):
        raw = self.supra_segmental_entry.get_text()
        return RE.SyllableCanon(
            self.sound_class_widget.sound_classes(),
            self.regex_entry.get_text(),
            parse_spec_value(raw),
            self.context_match_type_entry.get_state(),
            raw_spec=raw,
        )

class LexiconWidget(Pane):
    # on_change() is called when a Form or Gloss cell is edited. Right-click
    # and Ctrl-E (Cmd-E on macOS) come from form_actions (see FormActions).
    def __init__(self, lexicon, form_actions=None, on_change=lambda: None):
        super().__init__(vexpand=True)
        self.store = Gtk.ListStore(str, str, str)
        self.language = lexicon.language
        for form in lexicon.forms:
            self.store.append([form.glyphs, form.gloss, form.id])
        # The view shows the store filtered (see set_filter) and sorted
        # (by clicking a column header), leaving the store, which is what
        # gets saved, in the file's order.
        self.filter_text, self.filter_field = '', 'both'
        self.filtered = self.store.filter_new()
        self.filtered.set_visible_func(self._visible)
        self.sorted = Gtk.TreeModelSort(model=self.filtered)
        view = Gtk.TreeView.new_with_model(self.sorted)
        self.view = view

        view.set_search_equal_func(all_columns_search_func, None)
        view.set_search_column(0)

        # without an 'edited' handler GTK discards the edit when the cell
        # loses focus, so write the new text back to the store
        def store_edit_text(i):
            def f(cell, path, text):
                row = self.store_iter(path)
                if self.store[row][i] != text:
                    self.store[row][i] = text
                    on_change()
            return f

        for i, column_title in enumerate(['Form', 'Gloss']):
            cell = Gtk.CellRendererText()
            cell.set_property('editable', True)
            cell.connect('edited', store_edit_text(i))
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_resizable(True)
            column.set_sort_column_id(i)
            view.append_column(column)
        self.add(view)

        if form_actions:
            form_actions.attach(view, lexicon_row_key(self.language))

    def store_iter(self, path):
        """The store's row shown at path of the view."""
        row = self.sorted.convert_iter_to_child_iter(self.sorted.get_iter(path))
        return self.filtered.convert_iter_to_child_iter(row)

    @staticmethod
    def _fold(text):
        return unicodedata.normalize('NFC', text or '').casefold()

    def _visible(self, model, row, data=None):
        if not self.filter_text:
            return True
        fields = {'form': (0,), 'gloss': (1,), 'both': (0, 1)}[self.filter_field]
        return any(self.filter_text in self._fold(model[row][i]) for i in fields)

    def set_filter(self, text, field='both'):
        """Show only the entries whose form and/or gloss (field: 'form',
        'gloss' or 'both') contain text, ignoring case; '' shows all."""
        self.filter_text, self.filter_field = self._fold(text), field
        self.filtered.refilter()

    def counts(self):
        """(entries shown, entries)"""
        return self.filtered.iter_n_children(None), len(self.store)

    def lexicon(self):
        language = self.language
        return RE.Lexicon(language,
                          [RE.ModernForm(language, row[0], row[1], row[2])
                           for row in self.store],
                          None)

    def set_ids(self, lexicon):
        """Copy the ids of lexicon (made by lexicon()) back to the rows."""
        for row, form in zip(self.store, lexicon.forms):
            if row[2] != form.id:
                row[2] = form.id

class LexiconsWidget(Gtk.Notebook):
    def __init__(self, lexicons, form_actions=None, on_change=lambda: None):
        super().__init__()
        for lexicon in lexicons:
            self.append_page(LexiconWidget(lexicon, form_actions, on_change),
                             Gtk.Label(label=lexicon.language))
        make_tabs_scrollable(self)

    def lexicons(self):
        return {lexicon_widget.language:
                lexicon_widget.lexicon()
                for lexicon_widget in self}

    def set_ids(self, lexicon):
        for lexicon_widget in self:
            if lexicon_widget.language == lexicon.language:
                lexicon_widget.set_ids(lexicon)

    def set_filter(self, text, field='both'):
        for lexicon_widget in self:
            lexicon_widget.set_filter(text, field)

class LexiconSearchBar(Gtk.SearchBar):
    """Ctrl-F (Cmd-F): a search bar over the lexicons that stays open, and
    filters every lexicon as you type. Escape or its close button closes
    it and shows all the entries again."""
    FIELDS = [('both', 'Form or gloss'), ('form', 'Form'), ('gloss', 'Gloss')]

    def __init__(self, lexicons_widget):
        super().__init__(show_close_button=True)
        self.lexicons_widget = lexicons_widget
        self.entry = Gtk.SearchEntry(width_chars=24,
                                     placeholder_text='Filter the lexicons')
        self.field = Gtk.ComboBoxText()
        for field_id, label in self.FIELDS:
            self.field.append(field_id, label)
        self.field.set_active_id('both')
        self.count = Gtk.Label()
        self.count.get_style_context().add_class('dim-label')
        box = Gtk.Box(spacing=6)
        box.pack_start(self.entry, False, False, 0)
        box.pack_start(self.field, False, False, 0)
        box.pack_start(self.count, False, False, 0)
        self.add(box)
        self.connect_entry(self.entry)   # Escape in the entry closes the bar
        # 'changed', not 'search-changed' (which waits), to filter at once
        self.entry.connect('changed', lambda _: self.apply())
        self.field.connect('changed', lambda _: self.apply())
        self.connect('notify::search-mode-enabled', self._on_search_mode)
        lexicons_widget.connect('switch-page',
                                lambda *_: GLib.idle_add(self.update_count))

    def open(self):
        self.set_search_mode(True)
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def apply(self):
        self.lexicons_widget.set_filter(self.entry.get_text(),
                                        self.field.get_active_id())
        self.update_count()

    def update_count(self):
        page = self.lexicons_widget.get_nth_page(self.lexicons_widget.get_current_page())
        if page is None or not self.entry.get_text():
            self.count.set_text('')
        else:
            shown, total = page.counts()
            self.count.set_text(f'{shown} of {total} in {page.language}')
        return False

    def _on_search_mode(self, *_):
        if not self.get_search_mode():
            self.entry.set_text('')      # closing shows everything again
            page = self.lexicons_widget.get_nth_page(
                self.lexicons_widget.get_current_page())
            if page is not None:
                page.view.grab_focus()


# A search function that searches over all columns for matches.
def all_columns_search_func(model, column, key, iter_, data):
    key = key.lower()
    values = [model.get_value(iter_, i)
              for i in range(model.get_n_columns())]
    return not any(key in (str(v) or "").lower() for v in values)

# A sort compare function that uses natural sorting. We need to pass
# the model that actually allows sorting in case we have a sort model
# wrapping a filtered model.
def natural_compare(model, row1, row2, outer_model):
    sort_column, _ = outer_model.get_sort_column_id()
    value1 = natural_sort_key(model.get_value(row1, sort_column))
    value2 = natural_sort_key(model.get_value(row2, sort_column))
    if value1 < value2:
        return -1
    elif value1 == value2:
        return 0
    else:
        return 1

# A sheet is an editable spreadsheet which has Add and Delete buttons
# to add or remove rows. With editable=False it only shows the rows.
class Sheet(Gtk.Box):
    def __init__(self, column_names, store, name,
                 on_change: lambda: None,
                 search_func=all_columns_search_func,
                 editable=True):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        view = Gtk.TreeView.new_with_model(store)
        view.connect('key-press-event', tab_key_press_handler)
        view.set_search_equal_func(search_func, None)
        view.set_search_column(0)
        self.on_change = on_change
        def store_edit_text(i):
            def f(widget, path, text):
                if store[path][i] != text:
                    self.on_change()
                    store[path][i] = text
            return f
        for i, column_title in enumerate(column_names):
            cell = Gtk.CellRendererText()
            cell.set_property('editable', editable)
            cell.connect('edited', store_edit_text(i))
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_resizable(True)
            column.set_sort_column_id(i)
            view.append_column(column)
        pane = Pane(vexpand=True)
        pane.add(view)
        self.buttons_box = Gtk.Box(spacing=0)
        self.buttons_box.add(make_clickable_button('Add', self.add_button_clicked))
        self.buttons_box.add(make_clickable_button('Delete', self.delete_button_clicked))
        self.add(pane)
        hscroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                             vscrollbar_policy=Gtk.PolicyType.NEVER)
        hscroll.add(self.buttons_box)
        if editable:
            self.add(hscroll)
        self.store = store
        self.view = view
        self.pane = pane

    def add_button_clicked(self, widget):
        columns = self.view.get_columns()
        row = self.store.append(self.store.get_n_columns() * [''])
        path = self.store.get_path(row)
        self.view.set_cursor(path, columns[0], True)
        self.on_change()

    def delete_button_clicked(self, widget):
        path = self.view.get_cursor()[0]
        if path is None:   # no row selected
            return
        self.store.remove(self.store.get_iter(path))
        self.on_change()

    def duplicate_row(self, path, id_column=None):
        """Put a copy of the row at path right after it and select the copy.
        With id_column, the copy gets an unused id in that column, numbered
        after the original's: c12 (or c12.1) -> c12.1, c12.2, ..."""
        original = self.store[path]
        values = list(original)
        if id_column is not None and values[id_column]:
            base = re.sub(r'\.\d+$', '', values[id_column])
            ids = {row[id_column] for row in self.store}
            n = 1
            while f'{base}.{n}' in ids:
                n += 1
            values[id_column] = f'{base}.{n}'
        copy = self.store.insert_after(original.iter, values)
        copy_path = self.store.get_path(copy)
        self.view.set_cursor(copy_path)
        self.view.scroll_to_cell(copy_path, None, False, 0, 0)
        self.on_change()
        return copy

    def scroll_to_row_matching(self, predicate):
        """Scroll to the first row for which predicate(model_row) is True."""
        treeview = self.view
        model = treeview.get_model()

        for row in model:
            if predicate(row):
                path = model.get_path(row.iter)
                treeview.scroll_to_cell(path, None, True, 0.5, 0.0)
                treeview.set_cursor(path)
                return True
        return False

class ExpandableSheet(Gtk.Expander):
    def __init__(self, column_names, store, name, on_change=lambda: None):
        super().__init__(label=name)
        sheet = Sheet(column_names, store, name, on_change=on_change)
        self.add(sheet)
        self.store = sheet.store
        sheet.pane.set_vexpand(False)
        self.sheet = sheet

        # we need to manually expand and unexpand the pane to trick layout
        # into working right.
        def action(widget, spec):
            sheet.pane.set_vexpand(widget.get_expanded())

        self.connect('notify::expanded', action)

    def scroll_to_row_matching(self, predicate):
        self.set_expanded(True)
        self.sheet.scroll_to_row_matching(predicate)

class DisableableRowsMixin:
    def setup_disableable_rows(self, sheet, enabled_index):
        """Attach the context menu and styling behavior to the given TreeView."""
        self.enabled_index = enabled_index
        view = sheet.view
        store = sheet.store

        # Attach cell data functions
        for i, column in enumerate(view.get_columns()):
            renderers = column.get_cells()
            if renderers:
                renderer = renderers[0]
                column.set_cell_data_func(renderer, self._style_row, i)

        # Attach right-click menu
        def on_right_click(view, event):
            if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 3:
                pthinfo = view.get_path_at_pos(int(event.x), int(event.y))
                if pthinfo is None:
                    return False
                path, col, cellx, celly = pthinfo
                model = view.get_model()
                iter_ = model.get_iter(path)
                enabled = model.get_value(iter_, self.enabled_index)

                menu = Gtk.Menu()
                label = "Disable row" if enabled else "Enable row"
                item = Gtk.MenuItem(label=label)

                def toggle(_):
                    model.set_value(iter_, self.enabled_index, not enabled)
                    view.queue_draw()

                item.connect("activate", toggle)
                menu.append(item)
                # more actions on the row, from the sheet: (label, f(path))
                for action_label, action in getattr(self, 'row_actions', ()):
                    action_item = Gtk.MenuItem(label=action_label)
                    action_item.connect("activate",
                                        lambda _, action=action: action(path))
                    menu.append(action_item)
                menu.show_all()
                menu.popup(None, None, None, None, event.button, event.time)
                return True
            return False

        def toggle_selected_row(_widget):
            """Enable or disable the currently selected row."""
            selection = self.sheet.view.get_selection()
            model, iter_ = selection.get_selected()
            if iter_ is None:
                return
            enabled = model.get_value(iter_, self.enabled_index)
            model.set_value(iter_, self.enabled_index, not enabled)
            self.sheet.view.queue_draw()
            toggle_row_button.set_label("Disable Row" if not enabled else "Enable Row")
            update_bulk_buttons()

        def on_selection_changed(selection):
            """Update the toggle button label when the selected row changes."""
            model, iter_ = selection.get_selected()
            if iter_ is None:
                toggle_row_button.set_label("Toggle Row")
                toggle_row_button.set_sensitive(False)
                return
            enabled = model.get_value(iter_, self.enabled_index)
            toggle_row_button.set_sensitive(True)
            toggle_row_button.set_label("Disable Row" if enabled else "Enable Row")

        def enable_all_rows(_widget):
            for row in self.sheet.store:
                row[self.enabled_index] = True
            self.sheet.view.queue_draw()

        def disable_all_rows(_widget):
            for row in self.sheet.store:
                row[self.enabled_index] = False
            self.sheet.view.queue_draw()

        def update_bulk_buttons(*args):
            """Update the enable/disable all buttons to reflect table state."""
            any_disabled = any(not row[self.enabled_index] for row in self.sheet.store)
            any_enabled = any(row[self.enabled_index] for row in self.sheet.store)
            enable_all_button.set_sensitive(any_disabled)
            disable_all_button.set_sensitive(any_enabled)

        def on_row_inserted(store, path, iter_):
            store.set_value(iter_, self.enabled_index, True)
            update_bulk_buttons(store, path, iter_)

        # Track selection changes
        selection = view.get_selection()
        selection.connect("changed", on_selection_changed)

        # Track changes in the model
        store.connect("row-changed", update_bulk_buttons)
        store.connect("row-inserted", on_row_inserted)
        store.connect("row-deleted", update_bulk_buttons)

        toggle_row_button = make_clickable_button("Disable Row", toggle_selected_row)
        enable_all_button = make_clickable_button("Enable All", enable_all_rows)
        disable_all_button = make_clickable_button("Disable All", disable_all_rows)

        sheet.buttons_box.add(toggle_row_button)
        sheet.buttons_box.add(enable_all_button)
        sheet.buttons_box.add(disable_all_button)

        view.connect("button-press-event", on_right_click)

    def _style_row(self, column, cell, model, iter_, col_index):
        """Render rows grayed out when disabled."""
        value = model.get_value(iter_, col_index)
        enabled = model.get_value(iter_, self.enabled_index)

        cell.set_property("text", str(value) if value is not None else "")

        if not enabled:
            cell.set_property("foreground", "#888")
            cell.set_property("style", Pango.Style.ITALIC)
            cell.set_property("cell-background", "#f6f6f6")
        else:
            cell.set_property("foreground", None)
            cell.set_property("style", Pango.Style.NORMAL)
            cell.set_property("cell-background", None)

    def _set_all_rows(self, enabled):
        """Set all rows to the given enabled/disabled state."""
        model = self.view.get_model()
        if model is None:
            return
        iter_ = model.get_iter_first()
        while iter_:
            model.set_value(iter_, self.enabled_index, enabled)
            iter_ = model.iter_next(iter_)
        self.view.queue_draw()

def set_context_tooltip(sheet):
    """Explain the notation of contexts on the Context column's header."""
    for column in sheet.view.get_columns():
        if column.get_title() == 'Context':
            column.get_button().set_tooltip_markup(CONTEXT_TOOLTIP)

class CorrespondenceSheet(ExpandableSheet, DisableableRowsMixin):
    def __init__(self, table, status_bar):
        store = Gtk.ListStore(*([str, str, str, str] +
                                len(table.daughter_languages) * [str]
                                + [bool]))
        store.set_sort_func(0, natural_compare, store)
        for c in table.correspondences:
            store.append(c.as_row(table.daughter_languages) + [True])
        self.names = table.daughter_languages
        super().__init__(table.correspondence_header_row(),
                         store,
                         'Correspondences',
                         lambda: status_bar.add_dirty('correspondences'))

        self.setup_disableable_rows(self.sheet, store.get_n_columns() - 1)
        set_context_tooltip(self.sheet)

        # Duplicate: a button (next to Add) and an item in the right-click menu
        self.row_actions = [('Duplicate row', self.duplicate_row)]
        duplicate_button = make_clickable_button(
            'Duplicate Row', lambda _: self.duplicate_selected_row())
        self.sheet.buttons_box.add(duplicate_button)
        self.sheet.buttons_box.reorder_child(duplicate_button, 1)

    def duplicate_row(self, path):
        self.sheet.duplicate_row(path, id_column=0)

    def duplicate_selected_row(self):
        path = self.sheet.view.get_cursor()[0]
        if path is not None:
            self.duplicate_row(path)

    def fill(self, table, serialize=False):
        for row in self.store:
            if serialize or row[self.enabled_index]:
                table.add_correspondence(RE.Correspondence.from_row(row, self.names))

    def scroll_to_correspondence(self, correspondence):
        return self.scroll_to_row_matching(lambda row: (row[0] == correspondence.id))

class RuleSheet(ExpandableSheet, DisableableRowsMixin):
    def __init__(self, table, status_bar):
        store = Gtk.ListStore(*([str, str, str, str, str, str, bool]))
        store.set_sort_func(0, natural_compare, store)
        self.enabled_index = 6
        for rule in table.rules:
            store.append(rule.as_row() + [True])
        super().__init__(table.rule_header_row(),
                         store, 'Rules', lambda: status_bar.add_dirty('rules'))
        self.setup_disableable_rows(self.sheet, store.get_n_columns() - 1)
        set_context_tooltip(self.sheet)

    def fill(self, table, serialize=False):
        for row in self.store:
            if row[self.enabled_index] or serialize:
                table.add_rule(RE.Rule.from_row(row))

    def scroll_to_rule(self, rule):
        return self.scroll_to_row_matching(lambda row: (row[0] == rule.id))

# given a sound classes object, construct a widget that allows users
# to specify a dictionary.
class SoundClassSheet(ExpandableSheet):
    def __init__(self, sound_classes, status_bar):
        store = Gtk.ListStore(*([str, str]))
        for (sound_class, constituents) in sound_classes.items():
            store.append([sound_class,
                          ', '.join(constituents)])
        super().__init__(['Class', 'Constituents'],
                         store, 'Sound Classes', lambda: status_bar.add_dirty('sound_classes'))

    def sound_classes(self):
        return {row[0]: [x.strip() for x in row[1].split(',')]
                for row in self.store}

# given a quirks object, construct a widget that allows users to
# specify exceptions.
class QuirksSheet(ExpandableSheet, DisableableRowsMixin):
    def __init__(self, table, status_bar):
        store = Gtk.ListStore(*([str, str, str, str, str, bool]))
        for quirk in table.quirks.values():
            store.append(quirk.as_row() + [True])
        super().__init__(table.quirks_header_row(),
                         store, 'Exceptions', lambda: status_bar.add_dirty('exceptions'))
        self.setup_disableable_rows(self.sheet, store.get_n_columns() - 1)

    def fill(self, table, serialize=False):
        for row in self.store:
            if serialize or row[self.enabled_index]:
                table.add_quirk(RE.Quirk.from_row(row))

    ALTERNATIVE_COLUMN = 3  # 'Alternative' in quirks_header_row()

    def _focus_alternative(self, path):
        """Select the row at path and start editing its Alternative cell.

        Deferred to an idle callback: when the expander has just been opened
        or the notebook page just switched, the view isn't mapped yet and
        starting an edit immediately would silently do nothing."""
        view = self.sheet.view
        def start_edit():
            view.grab_focus()
            view.scroll_to_cell(path, None, True, 0.5, 0.0)
            view.set_cursor(path, view.get_column(self.ALTERNATIVE_COLUMN), True)
            return False
        GLib.idle_add(start_edit)

    def ensure_quirk(self, language, form, gloss, edit_alternative=False):
        sheet = self.sheet
        for row in sheet.store: # look for quirk first.
            if (row[0] == language and
                row[1] == form and
                row[2] == gloss):
                path = sheet.view.get_model().get_path(row.iter)
                sheet.view.set_cursor(path)
                self.set_expanded(True)
                if edit_alternative:
                    self._focus_alternative(path)
                return
        row = self.store.get_n_columns() * ['']
        row[0] = language
        row[1] = form
        row[2] = gloss
        row[self.enabled_index] = True
        sheet.store.append(row)
        path = sheet.view.get_model().get_path(sheet.store[-1].iter)
        sheet.view.set_cursor(path)
        self.set_expanded(True)
        sheet.on_change()
        if edit_alternative:
            self._focus_alternative(path)

class ParameterWidget(Gtk.Box):
    def __init__(self, parameters, status_bar):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.correspondence_sheet = CorrespondenceSheet(parameters.table, status_bar)
        self.rule_sheet = RuleSheet(parameters.table, status_bar)
        self.canon_widget = SyllableCanonWidget(parameters.syllable_canon, status_bar)
        self.quirks_sheet = QuirksSheet(parameters.table, status_bar)
        self.proto_language_name = parameters.proto_language_name
        self.mels = parameters.mels
        self.fuzzy = parameters.fuzzy
        self.add(self.canon_widget)
        self.add(self.correspondence_sheet)
        self.add(self.rule_sheet)
        self.add(self.quirks_sheet)

    def parameters(self, serialize=False):
        names = self.correspondence_sheet.names
        table = RE.TableOfCorrespondences(names)
        self.correspondence_sheet.fill(table, serialize=serialize)
        self.rule_sheet.fill(table, serialize=serialize)
        self.quirks_sheet.fill(table, serialize=serialize)
        return RE.Parameters(
            table,
            self.canon_widget.syllable_canon(),
            self.proto_language_name,
            self.mels,
            self.fuzzy)

    def scroll_to(self, obj):
        if isinstance(obj, RE.Correspondence):
            self.correspondence_sheet.scroll_to_correspondence(obj)
        elif isinstance(obj, RE.Rule):
            self.rule_sheet.scroll_to_rule(obj)

    def has_daughter_language(self, language):
        return language in self.correspondence_sheet.names

    def ensure_quirk_for_attested(self, language, glyphs, gloss):
        self.quirks_sheet.ensure_quirk(language, glyphs, gloss,
                                       edit_alternative=True)

class ParameterTreeWidget(Gtk.Notebook):
    def __init__(self, initial_parameter_tree, status_bar):
        super().__init__()
        for (language, parameters) in initial_parameter_tree.items():
            self.append_page(ParameterWidget(parameters, status_bar),
                             Gtk.Label(label=language))
        make_tabs_scrollable(self)

    # The serialize keyword here specifies whether the parameter tree
    # should include items that shouldn't be processed but should be
    # tracked for e.g. saving to disk. For example, disabled rows
    # should not be processed but should be saved.
    def parameter_tree(self, serialize=False):
        return {parameter_widget.proto_language_name:
                parameter_widget.parameters(serialize=serialize)
                for parameter_widget in self}

    def scroll_to(self, language, obj):
        for i in range(self.get_n_pages()):
            widget = self.get_nth_page(i)
            if widget.proto_language_name == language:
                self.set_current_page(i)
                widget.scroll_to(obj)
                break

    # Make (or find) an exception for an attested form, given the attested
    # language (not the proto-language). The exception goes on the page of
    # the proto-language that has this attested language as a daughter.
    # Returns the proto-language name, or None if no page claims the language.
    def ensure_quirk_for_attested(self, language, glyphs, gloss):
        for i in range(self.get_n_pages()):
            widget = self.get_nth_page(i)
            if widget.has_daughter_language(language):
                self.set_current_page(i)
                widget.ensure_quirk_for_attested(language, glyphs, gloss)
                return widget.proto_language_name
        return None

class SetsWidget(Gtk.Box):
    def __init__(self,
                 on_id_clicked=lambda l, id: None,
                 form_actions=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = Pane(vexpand=True)

        self.store = Gtk.TreeStore(str, str, int, str, object, object, object)

        # --- Search bar ---
        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        label = Gtk.Label(label="Filter by attested:")
        label.set_halign(Gtk.Align.START)
        self.pack_start(search_box, False, False, 6)

        self.lang_entry = Gtk.Entry(placeholder_text="Language")
        self.form_entry = Gtk.Entry(placeholder_text="Form")
        self.gloss_entry = Gtk.Entry(placeholder_text="Gloss")

        self.clear_button = Gtk.Button(label="Clear")

        search_box.pack_start(label, False, False, 0)
        search_box.pack_start(self.lang_entry, False, False, 0)
        search_box.pack_start(self.form_entry, False, False, 0)
        search_box.pack_start(self.gloss_entry, False, False, 0)
        search_box.pack_start(self.clear_button, False, False, 0)

        self.result_label = Gtk.Label(label="0 / 0 results")
        self.result_label.set_halign(Gtk.Align.START)
        search_box.pack_start(self.result_label, False, False, 6)

        def on_changed():
            self._filter_idle_id = None
            self.filter.refilter()
            self.update_result_count()

            return False

        def on_clear_search(button):
            self.lang_entry.set_text("")
            self.form_entry.set_text("")
            self.gloss_entry.set_text("")

        self.clear_button.connect("clicked", on_clear_search)

        self.filter = self.store.filter_new()
        self.filter.set_visible_func(self._filter_func)
        self.sorted = Gtk.TreeModelSort(model=self.filter)

        self._filter_idle_id = None

        def schedule_refilter(e):
            # Cancel any pending idle callback
            if self._filter_idle_id:
                GLib.source_remove(self._filter_idle_id)
                self._filter_idle_id = None
            self._filter_idle_id = GLib.idle_add(on_changed)

        for entry in (self.lang_entry, self.form_entry, self.gloss_entry):
            entry.connect("changed", schedule_refilter)

        self.view = Gtk.TreeView.new_with_model(self.sorted)
        view = self.view

        # ID cell fun.
        def id_cell_fun(column, cell, model, iter_, data=None):
            ids = model.get_value(iter_, 4)
            text = model.get_value(iter_, 1)
            # highlight children as a link
            if ids:
                true_text = text.split()
                markup = ' '.join(
                    f'<span font_family="monospace" foreground="blue" underline="single">{c_str}</span>'
                    for c_str in true_text
                )
                cell.set_property("markup", markup)
            else:
                cell.set_property("text", text)

        for (i, column_name) in enumerate(['Reconstructions', 'IDs', '# attestations', 'mel']):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(column_name, renderer, text=i)
            column.set_sort_column_id(i)
            column.set_resizable(True)
            column.renderer = renderer
            if column_name == 'IDs':
                column.set_cell_data_func(renderer, id_cell_fun)
            elif column_name == '# attestations':
                column.set_alignment(1.0)
                renderer.set_alignment(1.0, 1.0)
                def render_attestation_count(column, cell, model, iter, data):
                    value = model.get_value(iter, 2)
                    cell.set_property("text", "" if value == 0 else str(value))
                column.set_cell_data_func(renderer, render_attestation_count)
            self.view.append_column(column)
        self.window.add(self.view)
        self.add(self.window)

        def on_button_press(view, event):
            # Left click (right click is the form menu, see FormActions)
            if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 1:
                # Convert click coordinates to tree path
                x = int(event.x)
                y = int(event.y)
                pthinfo = view.get_path_at_pos(x, y)
                if pthinfo is not None:
                    path, col, cellx, celly = pthinfo
                    if col.get_title() != "IDs":
                        return False
                    model = view.get_model()
                    iter_ = model.get_iter(path)
                    text = model.get_value(iter_, 1)
                    target = model.get_value(iter_, 4)
                    if target is None:
                        return False

                    # FIXME: This code is such a giant hack.

                    true_text = text.split()
                    markup = ' '.join(
                        f'<span font_family="monospace" foreground="blue" underline="single">{c_str}</span>'
                        for c_str in true_text
                    )

                    # Create a Pango layout that understands the markup
                    layout = view.create_pango_layout("")
                    layout.set_markup(markup, -1)
                    total_width, _ = layout.get_pixel_size()
                    if len(text) == 0:
                        return False
                    char_width = total_width / len(text)

                    language = model.get_value(iter_, 5)
                    cumulative = 0
                    ids = text.split()
                    for i, id_str in enumerate(ids):
                        start = cumulative
                        end = cumulative + len(id_str) * char_width
                        if start <= cellx <= end:
                            print(language, target[i])
                            on_id_clicked(language, target[i])
                            break
                        cumulative = end + char_width  # +1 for the space

                    return True  # stop further handling
            return False

        # ---------- Cursor change on hover ----------
        def on_motion_notify(view, event):
            x = int(event.x)
            y = int(event.y)
            pthinfo = view.get_path_at_pos(x, y)
            window = view.get_window()
            if pthinfo is not None:
                path, col, cellx, celly = pthinfo
                model = view.get_model()
                iter_ = model.get_iter(path)
                target = model.get_value(iter_, 4)
                if col.get_title() == "IDs":
                    if target is not None:  # child row
                        window.set_cursor(Gdk.Cursor.new(Gdk.CursorType.HAND2))
                        return False
                window.set_cursor(None)  # reset
            return False

        view.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        view.connect("button-press-event", on_button_press)
        view.connect("motion-notify-event", on_motion_notify)
        if form_actions:
            form_actions.attach(view, object_row_key(6), sets_widget=self)

    def update_result_count(self):
        total = sum(1 for _ in self.store)
        filtered = sum(1 for row in self.filter if self._filter_func(self.filter, row.iter))
        self.result_label.set_text(f"{filtered} / {total} results")

    def _filter_func(self, model, iter_, data=None):
        lang_query = self.lang_entry.get_text().strip().lower()
        form_query = self.form_entry.get_text().strip().lower()
        gloss_query = self.gloss_entry.get_text().strip().lower()

        if (lang_query == '' and form_query == '' and gloss_query == ''):
            return True

        # Pull the original form object
        form = model.get_value(iter_, 6)
        if isinstance(form, RE.ProtoForm):
            for support in form.attested_support:
                if ((lang_query == '' or (lang_query in support.language.lower()))
                    and
                    (form_query == '' or (form_query in support.glyphs.lower()))
                    and
                    (gloss_query == '' or (gloss_query in support.gloss.lower()))):
                    return True
            return False

        return True

    def populate(self, proto_lexicon):
        """Populate this store with forms."""
        self.store.clear()

        def store_row(parent, form, parent_language):
            if isinstance(form, RE.ProtoForm):
                language = form.language
                row = self.store.append(
                    parent=parent,
                    row=['*' + form.glyphs if parent is None else str(form),
                         ' '.join(RE.correspondences_as_ids(form.correspondences).split()),
                         len(form.attested_support),
                         str(form.mel),
                         form.correspondences,
                         language,
                         form])
                for supporting_form in form.sorted_supporting_forms():
                    store_row(row, supporting_form, language)
            elif isinstance(form, RE.AlternateForm):
                if isinstance(form.actual, RE.ModernForm):
                    row = self.store.append(parent=parent, row=[str(form), '', 0, '', None,
                                                                parent_language,
                                                                form])
                else:
                    raise Exception('Unimplemented: Alternate form for stage0/Meso-form!')
            elif isinstance(form, RE.ModernForm):
                row = self.store.append(parent=parent, row=[str(form), '', 0, '', None,
                                                            parent_language,
                                                            form])
            elif isinstance(form, RE.Stage0Form):
                row = self.store.append(parent=parent, row=[str(form), '', 0, '', None,
                                                            parent_language,
                                                            form])
                last_applied = None
                ids = None
                for (stage, rules_applied) in form.history:
                    if last_applied:
                        self.store.append(parent=row,
                                          row=["> *" + stage,
                                               f"{ids}",
                                               0,
                                               "",
                                               last_applied,
                                               parent_language,
                                               form])
                    last_applied = rules_applied
                    ids = " ".join([rule.id for rule in rules_applied])
                self.store.append(parent=row,
                                  row=["> " + str(form.modern),
                                       f"{ids}",
                                       0,
                                       "",
                                       last_applied,
                                       parent_language,
                                       form])
            else:
                raise Exception('Why is there no form here?')

        for form in proto_lexicon.forms:
            store_row(None, form, None)

        self.update_result_count()

    def scroll_to_form(self, form):
        """Scroll and select the row with the given form."""
        treeview = self.view
        model = treeview.get_model()

        for row in model:
            if row[6] == form:
                path = model.get_path(row.iter)
                treeview.scroll_to_cell(path, None, True, 0.5, 0.0)
                treeview.set_cursor(path)
                return True
        return False

class LogWidget(Pane):
    def __init__(self):
        super().__init__(vexpand=True, hexpand=True)
        text_view = Gtk.TextView()
        self.add(text_view)
        self.log_buffer = WrappedTextBuffer(text_view.get_buffer())

    def get_buffer(self):
        return self.log_buffer

class IsolatesWidget(Gtk.Box):
    # Columns: language, form, gloss, and the isolate form itself (object),
    # which the rows of its reconstructions carry too.
    def __init__(self, form_actions=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = Pane(vexpand=True)
        self.store = Gtk.TreeStore(str, str, str, object)

        view = Gtk.TreeView.new_with_model(self.store)

        view.set_search_equal_func(all_columns_search_func, None)
        view.set_search_column(0)

        for i, column_title in enumerate(['Language', 'Form', 'Gloss']):
            cell = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_sort_column_id(i)
            column.set_resizable(True)
            view.append_column(column)
        self.window.add(view)
        self.add(self.window)
        if form_actions:
            form_actions.attach(view, object_row_key(3))

    def populate(self, isolates):
        self.store.clear()

        def store_row(parent, form, isolate):
            if isinstance(form, RE.ProtoForm):
                row = self.store.append(
                    parent=parent,
                    row=[str(form) + ' ' + str(form.mel), '', '', isolate])
                for supporting_form in form.supporting_forms:
                    store_row(row, supporting_form, isolate)
            elif isinstance(form, RE.Stage0Form):
                row = self.store.append(parent=parent,
                                        row=[str(form), '', '', isolate])
                ids = None
                for (stage, rules_applied) in form.history:
                    if ids:
                        self.store.append(parent=row,
                                          row=["> *" + stage,
                                               f"{ids}",
                                               "",
                                               isolate])
                    ids = ",".join([rule.id for rule in rules_applied])
                self.store.append(parent=row,
                                  row=["> " + str(form.modern),
                                       f"{ids}",
                                       "",
                                       isolate])

        for (form, recons) in isolates.items():
            assert isinstance(form, (RE.ModernForm, RE.AlternateForm))
            row = self.store.append(parent=None, row=[form.language,
                                                      '‡' + form.glyphs if isinstance(form, RE.QuirkyForm)
                                                      else form.glyphs,
                                                      form.gloss,
                                                      form])
            for i, recon in enumerate(recons):
                # truncate if there are too many reconstructions
                if i > 10:
                    self.store.append(parent=row, row=['...', '', '', form])
                    break
                store_row(row, recon, form)

class FailedParsesWidget(Pane):
    # Columns: language, form, gloss, and the form itself (object).
    def __init__(self, form_actions=None):
        super().__init__(vexpand=True, hexpand=True)
        self.store = Gtk.ListStore(str, str, str, object)

        view = Gtk.TreeView.new_with_model(self.store)

        view.set_search_equal_func(all_columns_search_func, None)
        view.set_search_column(0)

        for i, column_title in enumerate(['Language', 'Form', 'Gloss']):
            cell = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_sort_column_id(i)
            view.append_column(column)
        self.add(view)
        if form_actions:
            form_actions.attach(view, object_row_key(3))

    def populate(self, failed_parses):
        self.store.clear()
        for failed_parse in failed_parses:
            self.store.append([
                failed_parse.language,
                '‡' + failed_parse.glyphs if isinstance(failed_parse, (RE.QuirkyForm))
                else failed_parse.glyphs,
                failed_parse.gloss
                if isinstance(failed_parse, (RE.Stage0Form,
                                             RE.ModernForm,
                                             RE.AlternateForm))
                else '',
                failed_parse,
            ])

class HyperLinkMixin:
    def setup_hyperlinks(self, on_form_clicked, text_column, reference_column, target_column):
        view = self.view
        store = self.store

        """Attach hyperlink behavior to the given TreeView"""
        # Cell renderers
        def link_cell_fun(column, cell, model, iter_, data=None):
            target = model.get_value(iter_, target_column)
            text = model.get_value(iter_, text_column)
            # highlight children as a link
            if target:
                cell.set_property("markup", f'<span foreground="blue" underline="single">{text}</span>')
            else:
                cell.set_property("text", text)

        def ref_cell_fun(column, cell, model, iter_, data=None):
            target = model.get_value(iter_, target_column)   # "link target" object for children
            refs = model.get_value(iter_, reference_column)     # # of references column
            if target is None:                   # parent row
                cell.set_property("text", str(refs))
            else:                                # child row
                cell.set_property("text", "")    # blank out children

        # Attach cell data functions
        for i, column in enumerate(view.get_columns()):
            renderers = column.get_cells()
            if renderers:
                renderer = renderers[0]
                if i == text_column:
                    column.set_cell_data_func(renderer, link_cell_fun, i)
                if i == reference_column:
                    column.set_cell_data_func(renderer, ref_cell_fun, i)

        def on_button_press(view, event):
            if event.type == Gdk.EventType.BUTTON_PRESS and event.button == 1:  # left click
                # Convert click coordinates to tree path
                x = int(event.x)
                y = int(event.y)
                pthinfo = view.get_path_at_pos(x, y)
                if pthinfo is not None:
                    path, col, cellx, celly = pthinfo
                    model = view.get_model()
                    iter_ = model.get_iter(path)
                    target = model.get_value(iter_, target_column)
                    if target is not None:
                        # child row with hyperlink target
                        on_form_clicked(target)
                        return True  # stop further handling
            return False

        # ---------- Cursor change on hover ----------
        def on_motion_notify(view, event):
            x = int(event.x)
            y = int(event.y)
            pthinfo = view.get_path_at_pos(x, y)
            window = view.get_window()
            if pthinfo is not None:
                path, col, cellx, celly = pthinfo
                model = view.get_model()
                iter_ = model.get_iter(path)
                target = model.get_value(iter_, target_column)
                if target is not None:  # child row
                    window.set_cursor(Gdk.Cursor.new(Gdk.CursorType.HAND2))
                    return False
                window.set_cursor(None)  # reset
            return False

        view.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        view.connect("button-press-event", on_button_press)
        view.connect("motion-notify-event", on_motion_notify)

class IndexWidget(Gtk.Box, HyperLinkMixin):
    def __init__(self, on_form_clicked, name, languages):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        # str = correspondence text
        # int = visible_refs (updated after filter)
        # object = form target (None for parent rows)
        # object = attested form the row is about (lexicon index only)
        self.store = Gtk.TreeStore(str, int, object, object)
        self.filter = self.store.filter_new()
        self.filter.set_visible_func(self._filter_func)
        self.enum = EnumerationWidget(['any'] + languages, 'any',
                                      lambda: self.apply_filter())
        self.sorted = Gtk.TreeModelSort(model=self.filter)
        view = Gtk.TreeView.new_with_model(self.sorted)
        self.view = view

        self.sorted.set_sort_func(0, natural_compare, self.sorted)
        view.set_search_equal_func(all_columns_search_func, None)
        view.set_search_column(0)

        for i, column_title in enumerate([name, '# of references']):
            cell = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_sort_column_id(i)
            view.append_column(column)

        pane = Pane(vexpand=True, hexpand=True)
        pane.add(view)
        self.pack_start(make_labeled_entry(self.enum, 'With support from:'),
                        False, False, 0)
        self.add(pane)
        self.setup_hyperlinks(on_form_clicked, 0, 1, 2)

    # filter forms by support
    def _filter_func(self, model, iter_, data=None):
        selected_lang = self.enum.get_state()
        if selected_lang == 'any':
            return True
        # parent rows (correspondence) are always visible
        if model.get_value(iter_, 2) is None:
            return True
        # child rows (forms) are visible if they match selected language
        form = model.get_value(iter_, 2)
        return selected_lang in (support.language
                                 for support in form.attested_support)

    def update_visible_counts(self):
        parent = self.filter.get_iter_first()
        while parent:
            if self.filter[parent][2] is None:  # parent row
                # count children still visible under filter
                count = 0
                child = self.filter.iter_children(parent)
                while child:
                    count += 1
                    child = self.filter.iter_next(child)
                child_iter = self.filter.convert_iter_to_child_iter(parent)
                if child_iter:
                    self.store[child_iter][1] = count
            parent = self.filter.iter_next(parent)

    def apply_filter(self):
        self.filter.refilter()
        self.update_visible_counts()

    def populate(self, correspondence_index, rule_index):
        self.store.clear()
        for (thing, forms) in itertools.chain(correspondence_index.items(),
                                              rule_index.items()):
            row = self.store.append(parent=None,
                                    row=[thing.brief_summary(),
                                         len(forms),
                                         None, None])
            for form in forms:
                self.store.append(parent=row, row=[str(form), None, form, None])
        self.update_visible_counts()

class CorrespondenceIndexWidget(IndexWidget):
    def __init__(self, on_form_clicked, languages):
        super().__init__(on_form_clicked, 'Correspondence/Rule', languages)

class LexiconIndexWidget(IndexWidget):
    def __init__(self, on_form_clicked, language, form_actions=None):
        super().__init__(on_form_clicked, 'Word', [])
        self.language = language
        if form_actions:
            form_actions.attach(self.view, object_row_key(3))

    def populate(self, proto_lexicon):
        self.store.clear()
        lexicon_index = collections.defaultdict(set)
        for form in proto_lexicon.forms:
            for support in form.attested_support:
                if support.language == self.language:
                    lexicon_index[support].add(form)
        for (attested, forms) in lexicon_index.items():
            row = self.store.append(parent=None,
                                    row=[str(attested),
                                         len(forms),
                                         None,
                                         attested])
            for form in forms:
                self.store.append(parent=row,
                                  row=[str(form), None, form, attested])
        self.update_visible_counts()

class LexiconIndicesWidget(Gtk.Notebook):
    def __init__(self, on_form_clicked, languages, form_actions=None):
        super().__init__()
        for language in languages:
            self.append_page(LexiconIndexWidget(on_form_clicked, language,
                                                form_actions),
                             Gtk.Label(label=language))
        make_tabs_scrollable(self)

    def populate(self, proto_lexicon):
        for lexicon_widget in self:
            lexicon_widget.populate(proto_lexicon)

def accel_str(label):
    if label == None:
        return None
    """Return the right modifier string for this platform."""
    if sys.platform == "darwin":
        return label.replace("<Ctrl>", "<Meta>")  # Command key on Mac
    else:
        return label

# ---------------------------------------------------------------------------
# Actions on forms: one mechanism for every pane that shows forms.
#
# A pane registers a TreeView with FormActions.attach(view, row_key), where
# row_key(model, iter_) returns the (language, glyphs, gloss) of the lexicon
# form behind that row, or None for a row with no attested form (a
# reconstruction). The view then gets the same context menu on right-click,
# on the Menu key or Shift-F10, the Ctrl-E (Cmd-E) shortcut, and a hint in
# the status bar while the pointer is over it. The Form menu in the menu bar
# acts on the row selected in the form pane that last had the focus.
# ---------------------------------------------------------------------------

MAKE_EXCEPTION_LABEL = 'Make new/find existing exception'
SHOW_SETS_LABEL = 'Show sets containing this form'
FORM_SHORTCUT = accel_str('<Ctrl>e')
FORM_HINT = ('Right-click a form for actions, or select it and press '
             + ('⌘E' if sys.platform == 'darwin' else 'Ctrl+E')
             + ' to make or find its exception')

def attested_form(form):
    """The lexicon form behind a displayed form, or None for a reconstruction."""
    while True:
        if isinstance(form, RE.AlternateForm):    # quirky and fuzzy forms
            form = form.actual
        elif isinstance(form, RE.Stage0Form):
            form = form.modern
        elif isinstance(form, RE.ModernForm):
            return form
        else:
            return None

def form_key(form):
    """(language, glyphs, gloss) of the lexicon form behind form, or None."""
    form = attested_form(form)
    if form is None:
        return None
    return (form.language, form.glyphs, form.gloss or '')

def object_row_key(column):
    """A row_key for a view whose model holds a form object in column."""
    return lambda model, iter_: form_key(model.get_value(iter_, column))

def lexicon_row_key(language):
    """A row_key for a lexicon view (columns: form, gloss, ...)."""
    return lambda model, iter_: (language,
                                 model.get_value(iter_, 0) or '',
                                 model.get_value(iter_, 1) or '')

def _set_shown_shortcut(item, accel):
    """Show accel next to a menu item without binding it: the key itself is
    handled by FormActions, so it works in every window, not just the one
    that owns an accel group."""
    key, mods = Gtk.accelerator_parse(accel)
    child = item.get_child()
    if isinstance(child, Gtk.AccelLabel):
        child.set_accel(key, mods)

class FormActions:
    def __init__(self, window):
        self.window = window
        self.focused = None   # (view, row_key, sets_widget) last focused

    def attach(self, view, row_key, sets_widget=None):
        """Give view the shared form context menu and shortcut.

        sets_widget is the Sets pane that 'Show sets containing this form'
        filters; None means the main window's Sets pane."""
        view.add_events(Gdk.EventMask.BUTTON_PRESS_MASK
                        | Gdk.EventMask.ENTER_NOTIFY_MASK
                        | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        target = (row_key, sets_widget)
        view.connect('button-press-event', self._on_button_press, target)
        view.connect('popup-menu', self._on_popup_menu, target)
        view.connect('key-press-event', self._on_key_press, target)
        view.connect('focus-in-event', self._on_focus_in, target)
        view.connect('enter-notify-event',
                     lambda v, e: self.window.status_bar.set_hint(FORM_HINT))
        view.connect('leave-notify-event',
                     lambda v, e: self.window.status_bar.set_hint(''))

    # -- the actions ------------------------------------------------------

    def make_exception(self, key):
        """Find the exception for key, or make one, and start editing its
        Alternative cell."""
        language, glyphs, gloss = key
        self.window.present()
        if self.window.parameters_widget.ensure_quirk_for_attested(
                language, glyphs, gloss) is None:
            dialog = Gtk.MessageDialog(
                transient_for=self.window, flags=0,
                message_type=Gtk.MessageType.INFO,
                buttons=Gtk.ButtonsType.CLOSE,
                text=f'Cannot make an exception for {glyphs}.')
            dialog.format_secondary_text(
                f'No proto-language in this project lists {language} '
                f'as a daughter language.')
            dialog.run()
            dialog.destroy()

    def show_sets(self, key, sets_widget=None):
        """Filter a Sets pane down to the sets that contain key."""
        language, glyphs, gloss = key
        if sets_widget is None:
            sets_widget = self.window.sets_widget
            self.window.present()
        sets_widget.lang_entry.set_text(language)
        sets_widget.form_entry.set_text(glyphs)
        sets_widget.gloss_entry.set_text(gloss)

    # -- the Form menu in the menu bar ------------------------------------

    def focused_key(self):
        """key of the selected row in the form pane that last had the focus."""
        if self.focused is None:
            return None
        view, (row_key, _) = self.focused
        if not view.get_toplevel().is_toplevel():   # view was removed
            return None
        return self._selected_key(view, row_key)

    def make_exception_for_focused(self, _item=None):
        key = self.focused_key()
        if key:
            self.make_exception(key)

    def show_sets_for_focused(self, _item=None):
        key = self.focused_key()
        if key:
            self.show_sets(key, self.focused[1][1])

    # -- the context menu -------------------------------------------------

    def build_menu(self, key, sets_widget):
        menu = Gtk.Menu()

        if key is None:
            header = Gtk.MenuItem(label='No attested form on this row')
        else:
            language, glyphs, gloss = key
            header = Gtk.MenuItem(label=f'{language}: {glyphs} ‘{gloss}’')
        header.set_sensitive(False)
        menu.append(header)
        menu.append(Gtk.SeparatorMenuItem())

        item = Gtk.MenuItem(label=MAKE_EXCEPTION_LABEL)
        _set_shown_shortcut(item, FORM_SHORTCUT)
        if key is not None:
            item.connect('activate', lambda _: self.make_exception(key))
        else:
            item.set_sensitive(False)
        menu.append(item)

        item = Gtk.MenuItem(label=SHOW_SETS_LABEL)
        if key is not None:
            item.connect('activate', lambda _: self.show_sets(key, sets_widget))
        else:
            item.set_sensitive(False)
        menu.append(item)

        menu.show_all()
        return menu

    # -- signal handlers --------------------------------------------------

    @staticmethod
    def _selected_key(view, row_key):
        model, iter_ = view.get_selection().get_selected()
        if iter_ is None:
            return None
        return row_key(model, iter_)

    def _on_focus_in(self, view, event, target):
        self.focused = (view, target)
        return False

    def _on_button_press(self, view, event, target):
        if not (event.type == Gdk.EventType.BUTTON_PRESS
                and event.triggers_context_menu()):
            return False
        path_info = view.get_path_at_pos(int(event.x), int(event.y))
        if path_info is None:
            return False
        path, column, _, _ = path_info
        view.grab_focus()
        view.set_cursor(path, column, False)
        row_key, sets_widget = target
        model = view.get_model()
        menu = self.build_menu(row_key(model, model.get_iter(path)), sets_widget)
        menu.attach_to_widget(view, None)
        menu.popup_at_pointer(event)
        return True

    def _on_popup_menu(self, view, target):
        model, iter_ = view.get_selection().get_selected()
        if iter_ is None:
            return False
        row_key, sets_widget = target
        menu = self.build_menu(row_key(model, iter_), sets_widget)
        menu.attach_to_widget(view, None)
        rect = view.get_cell_area(model.get_path(iter_), None)
        menu.popup_at_rect(view.get_bin_window(), rect,
                           Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)
        return True

    def _on_key_press(self, view, event, target):
        wanted = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.META_MASK
        if event.keyval not in (Gdk.KEY_e, Gdk.KEY_E) or not event.state & wanted:
            return False
        key = self._selected_key(view, target[0])
        if key is not None:
            self.make_exception(key)
        return True

def _default_project_folder(window):
    """Absolute folder in which file dialogs should open for the loaded project.

    Uses the project's real directory (it may live outside RE2/projects, as
    configured in projects.toml). A relative path such as '../projects/NAME/'
    does not exist for such projects; GTK then falls back to a platform
    default, which on Windows is the drive root (C:\\), where saving fails
    with 'Permission denied'.
    """
    settings = getattr(window, 'settings', None)
    folder = getattr(settings, 'directory_path', None)
    if folder:
        folder = os.path.abspath(folder)
        if os.path.isdir(folder):
            return folder
    return os.path.expanduser('~')

class CheckpointDialog(Gtk.FileChooserDialog):
    def __init__(self, parent, action_type="save", default_dir=None):
        action = Gtk.FileChooserAction.SAVE if action_type == "save" else Gtk.FileChooserAction.OPEN
        title = "Create Checkpoint" if action_type == "save" else "Load Checkpoint"

        super().__init__(title=title, parent=parent, action=action)
        self.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_SAVE if action_type == "save" else Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )

        self.set_default_size(800, 400)
        self._add_filters()
        self.set_current_folder(_default_project_folder(parent))

        if action_type == "save":
            suggested_name = f"{parent.project}.{datetime.now():%Y-%m-%d_%H-%M-%S}.rechk"
            self.set_current_name(suggested_name)

    def _add_filters(self):
        filter_chk = Gtk.FileFilter()
        filter_chk.set_name("RE Checkpoint Files (*.rechk)")
        filter_chk.add_pattern("*.rechk")
        self.add_filter(filter_chk)

        filter_any = Gtk.FileFilter()
        filter_any.set_name("All Files")
        filter_any.add_pattern("*")
        self.add_filter(filter_any)

# TODO: Unify logic with Checkpoint dialog.
class CSVDialog(Gtk.FileChooserDialog):
    def __init__(self, parent, action_type="save", default_dir=None, kind='unknown'):
        action = Gtk.FileChooserAction.SAVE if action_type == "save" else Gtk.FileChooserAction.OPEN
        title = "Export as CSV" if action_type == "save" else "Import CSV"

        super().__init__(title=title, parent=parent, action=action)
        self.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_SAVE if action_type == "save" else Gtk.STOCK_OPEN,
            Gtk.ResponseType.OK,
        )

        self.set_default_size(800, 400)
        self._add_filters()
        self.set_current_folder(_default_project_folder(parent))

        if action_type == "save":
            suggested_name = f"{parent.project}.{kind}.{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
            self.set_current_name(suggested_name)

    def _add_filters(self):
        filter_csv = Gtk.FileFilter()
        filter_csv.set_name("CSV Files (*.csv)")
        filter_csv.add_pattern("*.csv")
        self.add_filter(filter_csv)

        filter_any = Gtk.FileFilter()
        filter_any.set_name("All Files")
        filter_any.add_pattern("*")
        self.add_filter(filter_any)

# ---------------------------------------------------------------------------
# New Project assistant: a guided way to make a project, started from the
# project chooser. It asks for a name and the lexicons, then
# new_project.create_project writes the files and the projects.toml entry.
# ---------------------------------------------------------------------------

class LexiconFileDialog(Gtk.FileChooserDialog):
    """Pick one or more lexicon files."""
    last_folder = os.path.expanduser('~')

    def __init__(self, parent):
        super().__init__(title="Add Lexicon Files", parent=parent,
                         action=Gtk.FileChooserAction.OPEN)
        self.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                         Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
        self.set_select_multiple(True)
        self.set_default_size(800, 400)
        tables = ['*.csv', '*.tsv', '*.tab', '*.txt']
        for name, patterns in [
                ("Lexicons (*.xml, *.csv, *.tsv, *.txt)", ['*.xml'] + tables),
                ("RE lexicons (*.xml)", ['*.xml']),
                ("Tables of forms and glosses (*.csv, *.tsv, *.txt)", tables),
                ("All Files", ['*'])]:
            file_filter = Gtk.FileFilter()
            file_filter.set_name(name)
            for pattern in patterns:
                file_filter.add_pattern(pattern)
            self.add_filter(file_filter)
        self.set_current_folder(LexiconFileDialog.last_folder)

    def run_for_filenames(self):
        """Run the dialog; the files picked, or [] if cancelled."""
        filenames = (self.get_filenames()
                     if self.run() == Gtk.ResponseType.OK else [])
        if filenames:
            LexiconFileDialog.last_folder = os.path.dirname(filenames[0])
        self.destroy()
        return filenames

def _wrapped_label(markup=''):
    label = Gtk.Label(xalign=0)
    label.set_line_wrap(True)
    label.set_max_width_chars(90)
    label.set_markup(markup)
    return label

def _problem_markup(problem):
    if not problem:
        return ''
    return f'<span foreground="#c01c28">{GLib.markup_escape_text(problem)}</span>'

class _NewLanguage:
    """A language in the assistant: its lexicon's entries, shown in a Sheet
    (editable unless the lexicon is an XML file to be copied as it is)."""
    def __init__(self, source, stack_name, on_change):
        self.source_file = source.source_file
        self.stack_name = stack_name
        self.store = Gtk.ListStore(str, str)
        for form, gloss in source.entries:
            self.store.append([form, gloss])
        editable = self.source_file is None
        self.widget = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6,
                              margin_start=8)
        if self.source_file:
            note = (f'Copied as it is from <tt>{GLib.markup_escape_text(self.source_file)}</tt>, '
                    f'keeping all its fields. You can edit its entries once the project is open.')
        else:
            note = ('Click <b>Add</b> for a new entry, type its form, press Tab and '
                    'type its gloss. <b>Delete</b> removes the selected entry.')
        self.widget.pack_start(_wrapped_label(note), False, False, 0)
        self.sheet = Sheet(['Form', 'Gloss'], self.store, source.code,
                           on_change=lambda: None, editable=editable)
        self.widget.pack_start(self.sheet, True, True, 0)
        for signal in ('row-changed', 'row-inserted', 'row-deleted'):
            self.store.connect(signal, lambda *_: on_change())

    def entries(self):
        return [(row[0] or '', row[1] or '') for row in self.store]

    def entry_count(self):
        return sum(1 for form, _ in self.entries() if form.strip())

class NewProjectAssistant(Gtk.Assistant):
    """Make a new project: its name and folder, then its lexicons, then a
    summary of what will be written. on_created(name) is called once the
    project exists."""
    # columns of self.languages
    CODE, ENTRIES, FROM, LANGUAGE = range(4)

    def __init__(self, parent, on_created):
        super().__init__(title="New Project", transient_for=parent, modal=True)
        self.set_default_size(900, 620)
        self.on_created = on_created
        self.created = None
        self._ids = itertools.count(1)
        self.name_page = self._build_name_page()
        self.languages_page = self._build_languages_page()
        self.confirm_page = self._build_confirm_page()
        self.connect('prepare', self._on_prepare)
        self.connect('apply', self._on_apply)
        self.connect('cancel', lambda assistant: assistant.destroy())
        self.connect('close', self._on_close)
        self.show_all()

    # -- page 1: name and folder ------------------------------------------

    def _build_name_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12)
        page.pack_start(_wrapped_label(
            '<b>Start a new project</b>\n\n'
            'A project holds the lexicons of the languages you are comparing '
            'and a table of the correspondences between their sounds. This '
            'assistant makes a folder for the project, puts the lexicons in '
            'it, starts an empty table of correspondences, and adds the '
            'project to <tt>projects.toml</tt> so it appears in the list of '
            'projects.'), False, False, 0)

        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        self.name_entry = Gtk.Entry(hexpand=True, placeholder_text='e.g. ROMANCE')
        self.location_button = Gtk.FileChooserButton(
            title='Choose the folder to put the project in',
            action=Gtk.FileChooserAction.SELECT_FOLDER)
        self.location_button.set_current_folder(
            os.path.dirname(new_project.default_directory('x')))
        grid.attach(Gtk.Label(label='Project name:', xalign=1), 0, 0, 1, 1)
        grid.attach(self.name_entry, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label='Put it in:', xalign=1), 0, 1, 1, 1)
        grid.attach(self.location_button, 1, 1, 1, 1)
        page.pack_start(grid, False, False, 0)

        self.folder_label = _wrapped_label()
        page.pack_start(self.folder_label, False, False, 0)
        self.name_problem = _wrapped_label()
        page.pack_start(self.name_problem, False, False, 0)

        self.name_entry.connect('changed', lambda _: self._check_name_page())
        self.location_button.connect('selection-changed',
                                     lambda _: self._check_name_page())
        self.append_page(page)
        self.set_page_type(page, Gtk.AssistantPageType.INTRO)
        self.set_page_title(page, 'Name')
        return page

    def project_name(self):
        return self.name_entry.get_text().strip()

    def project_directory(self):
        location = (self.location_button.get_filename()
                    or os.path.dirname(new_project.default_directory('x')))
        return os.path.join(location, self.project_name())

    def _check_name_page(self):
        name = self.project_name()
        problem = new_project.check_project(name, self.project_directory())
        self.folder_label.set_markup(
            f'Its files will go in <tt>{GLib.markup_escape_text(self.project_directory())}</tt>'
            if name else '')
        self.name_problem.set_markup(_problem_markup(problem if name else None))
        self.set_page_complete(self.name_page, problem is None)

    # -- page 2: lexicons ---------------------------------------------------

    def _build_languages_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        page.pack_start(_wrapped_label(
            'Add a lexicon for each language you are comparing.\n'
            '• <b>Add Lexicon Files…</b> picks lexicons you already have: RE '
            'lexicons (<tt>.xml</tt>), or tables (<tt>.csv</tt>, <tt>.tsv</tt>) '
            'with the form in the first column and the gloss in the second. '
            'Pick several files to add several languages at once.\n'
            '• <b>New Language</b> lets you type a language’s entries yourself.\n'
            'A language’s code (e.g. <tt>es</tt>) names its lexicon file; '
            'double-click it to change it.'), False, False, 0)

        self.languages = Gtk.ListStore(str, int, str, object)
        self.languages_view = Gtk.TreeView(model=self.languages)
        code_cell = Gtk.CellRendererText(editable=True)
        code_cell.connect('edited', self._on_code_edited)
        self.code_column = Gtk.TreeViewColumn('Language', code_cell, text=self.CODE)
        self.languages_view.append_column(self.code_column)
        count_cell = Gtk.CellRendererText(xalign=1.0)
        self.languages_view.append_column(
            Gtk.TreeViewColumn('Entries', count_cell, text=self.ENTRIES))
        from_column = Gtk.TreeViewColumn('From', Gtk.CellRendererText(
            ellipsize=Pango.EllipsizeMode.MIDDLE), text=self.FROM)
        from_column.set_expand(True)
        self.languages_view.append_column(from_column)
        self.languages_view.get_selection().connect('changed', self._on_language_selected)

        languages_scroller = Pane(vexpand=True)
        languages_scroller.add(self.languages_view)
        buttons = Gtk.Box(spacing=4)
        buttons.add(make_clickable_button('Add Lexicon Files…', self._on_add_files))
        buttons.add(make_clickable_button('New Language', self._on_new_language))
        buttons.add(make_clickable_button('Remove', self._on_remove_language))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        left.pack_start(languages_scroller, True, True, 0)
        left.pack_start(buttons, False, False, 0)

        self.entries_stack = Gtk.Stack()
        self.entries_stack.add_named(
            _wrapped_label('<i>Add a language to see its entries here.</i>'), 'none')

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.pack1(left, resize=True, shrink=False)
        paned.pack2(self.entries_stack, resize=True, shrink=False)
        paned.set_position(380)
        page.pack_start(paned, True, True, 0)

        self.languages_problem = _wrapped_label()
        page.pack_start(self.languages_problem, False, False, 0)

        self.append_page(page)
        self.set_page_type(page, Gtk.AssistantPageType.CONTENT)
        self.set_page_title(page, 'Lexicons')
        return page

    def _add_language(self, source, origin):
        language = _NewLanguage(source, f'language{next(self._ids)}',
                                self._check_languages_page)
        self.entries_stack.add_named(language.widget, language.stack_name)
        language.widget.show_all()
        row = self.languages.append([source.code, language.entry_count(),
                                     origin, language])
        self.languages_view.get_selection().select_iter(row)
        self._check_languages_page()
        return row

    def _on_add_files(self, _button):
        problems = []
        for filename in LexiconFileDialog(self).run_for_filenames():
            try:
                source = new_project.read_lexicon_file(filename)
            except (ValueError, OSError, UnicodeDecodeError) as e:
                problems.append(f'{os.path.basename(filename)}: {e}')
                continue
            self._add_language(source, os.path.basename(filename))
        if problems:
            dialog = Gtk.MessageDialog(transient_for=self, flags=0,
                                       message_type=Gtk.MessageType.WARNING,
                                       buttons=Gtk.ButtonsType.CLOSE,
                                       text='Some files could not be read.')
            dialog.format_secondary_text('\n\n'.join(problems))
            dialog.run()
            dialog.destroy()

    def _on_new_language(self, _button):
        codes = {row[self.CODE] for row in self.languages}
        n = 1
        while f'lang{n}' in codes:
            n += 1
        row = self._add_language(new_project.LanguageSource(f'lang{n}'), 'typed in')
        # let the user name it right away
        self.languages_view.grab_focus()
        self.languages_view.set_cursor(self.languages.get_path(row),
                                       self.code_column, True)

    def _on_remove_language(self, _button):
        model, row = self.languages_view.get_selection().get_selected()
        if row is None:
            return
        self.entries_stack.remove(model[row][self.LANGUAGE].widget)
        model.remove(row)
        self._check_languages_page()

    def _on_code_edited(self, _cell, path, text):
        self.languages[path][self.CODE] = text.strip()
        self._check_languages_page()

    def _on_language_selected(self, selection):
        model, row = selection.get_selected()
        self.entries_stack.set_visible_child_name(
            model[row][self.LANGUAGE].stack_name if row else 'none')

    def language_sources(self):
        return [new_project.LanguageSource(row[self.CODE],
                                           row[self.LANGUAGE].entries(),
                                           row[self.LANGUAGE].source_file)
                for row in self.languages]

    def _check_languages_page(self):
        for row in self.languages:
            count = row[self.LANGUAGE].entry_count()
            if row[self.ENTRIES] != count:
                row[self.ENTRIES] = count
        problem = new_project.check_languages(self.language_sources())
        self.languages_problem.set_markup(_problem_markup(problem))
        self.set_page_complete(self.languages_page, problem is None)

    # -- page 3: summary ----------------------------------------------------

    def _build_confirm_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=12)
        self.summary_label = _wrapped_label()
        page.pack_start(self.summary_label, False, False, 0)
        self.append_page(page)
        self.set_page_type(page, Gtk.AssistantPageType.CONFIRM)
        self.set_page_title(page, 'Create')
        self.set_page_complete(page, True)
        return page

    def summary_markup(self):
        esc = GLib.markup_escape_text
        name = self.project_name()
        lines = [f'<b>{esc(name)}</b> will be made in '
                 f'<tt>{esc(self.project_directory())}</tt>, with these files:', '']
        for source in self.language_sources():
            if source.source_file:
                how = f'copied from {esc(os.path.basename(source.source_file))}'
            else:
                n = sum(1 for form, _ in source.entries if form.strip())
                how = f'{n} entr{"y" if n == 1 else "ies"}'
            lines.append(f'  • <tt>{esc(new_project.lexicon_filename(name, source.code))}</tt>'
                         f' — {how}')
        lines.append(f'  • <tt>{esc(new_project.correspondences_filename(name))}</tt>'
                     f' — an empty table of correspondences')
        lines += ['', 'and it will be added to <tt>projects.toml</tt>.', '',
                  'Click <b>Apply</b> to make the project and open it. Then add '
                  'correspondences, set the syllable canon (it starts as the '
                  f'placeholder <tt>{esc(new_project.PLACEHOLDER_CANON)}</tt>), '
                  'and click <b>Batch All Upstream</b>.']
        return '\n'.join(lines)

    # -- signals ------------------------------------------------------------

    def _on_prepare(self, _assistant, page):
        if page is self.name_page:
            self._check_name_page()
        elif page is self.languages_page:
            self._check_languages_page()
        elif page is self.confirm_page:
            self.summary_label.set_markup(self.summary_markup())

    def _on_apply(self, _assistant):
        try:
            new_project.create_project(self.project_name(),
                                       self.project_directory(),
                                       self.language_sources())
            self.created = self.project_name()
        except Exception as e:
            dialog = Gtk.MessageDialog(transient_for=self, flags=0,
                                       message_type=Gtk.MessageType.ERROR,
                                       buttons=Gtk.ButtonsType.CLOSE,
                                       text='The project could not be made.')
            dialog.format_secondary_text(str(e))
            dialog.run()
            dialog.destroy()

    def _on_close(self, _assistant):
        # 'close' follows 'apply'; if making the project failed, stay open so
        # the user can fix the problem and apply again
        if self.created:
            self.destroy()
            self.on_created(self.created)

# ---------------------------------------------------------------------------
# Import Project: add a project folder already on disk, or every project in a
# folder of them, to projects.toml. import_project finds and adds them.
# ---------------------------------------------------------------------------

def _plural(n, one, many=None):
    return f'{n} {one if n == 1 else (many or one + "s")}'

def _found_markup(found):
    """What the Import Project dialog says it found in a project folder."""
    esc = GLib.markup_escape_text
    if found.registered_as:
        return f'<i>already in the list, as {esc(found.registered_as)}</i>'
    languages = found.languages
    shown = ', '.join(languages[:6]) + (', …' if len(languages) > 6 else '')
    parts = [f'{_plural(len(languages), "lexicon")} ({esc(shown)})']
    if found.tables:
        parts.append(f'{_plural(len(found.tables), "table")} of correspondences')
    else:
        parts.append('<i>no table of correspondences: an empty one will be added</i>')
    if found.mels:
        parts.append(_plural(len(found.mels), 'MEL'))
    return ' · '.join(parts)

class ImportProjectDialog(Gtk.Dialog):
    """Add projects already on disk to the list of projects.
    run_for_names() returns the names of those added."""
    # columns of self.store
    ADD, NAME, FOUND, FOLDER, AVAILABLE = range(5)
    last_folder = os.path.dirname(new_project.repo_root())

    def __init__(self, parent):
        super().__init__(title='Import Project', transient_for=parent, modal=True)
        self.set_default_size(860, 440)
        self.add_button(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL)
        self.add_button('Add to Projects', Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        self.get_content_area().pack_start(vbox, True, True, 0)
        vbox.pack_start(_wrapped_label(
            'Choose the folder of a project you already have, or a folder holding '
            'several projects, to add it to the list of projects. Its files stay '
            'where they are: only its name and folder are written to '
            '<tt>projects.toml</tt>.'), False, False, 0)

        row = Gtk.Box(spacing=8)
        row.pack_start(Gtk.Label(label='Folder:'), False, False, 0)
        self.folder_entry = Gtk.Entry(
            hexpand=True, placeholder_text='click Choose…, or type or paste a path')
        self.folder_entry.set_activates_default(True)
        self.folder_entry.connect('changed', lambda _: self.show_folder())
        row.pack_start(self.folder_entry, True, True, 0)
        row.pack_start(make_clickable_button('Choose…', self.on_choose), False, False, 0)
        vbox.pack_start(row, False, False, 0)

        self.store = Gtk.ListStore(bool, str, str, str, bool)
        self.view = Gtk.TreeView(model=self.store)
        toggle = Gtk.CellRendererToggle()
        toggle.connect('toggled', self.on_toggled)
        self.view.append_column(Gtk.TreeViewColumn(
            'Add', toggle, active=self.ADD, activatable=self.AVAILABLE,
            sensitive=self.AVAILABLE))
        name = Gtk.CellRendererText()
        name.connect('edited', self.on_name_edited)
        self.view.append_column(Gtk.TreeViewColumn(
            'Name', name, text=self.NAME, editable=self.AVAILABLE,
            sensitive=self.AVAILABLE))
        found = Gtk.CellRendererText(wrap_mode=Pango.WrapMode.WORD, wrap_width=380)
        self.view.append_column(Gtk.TreeViewColumn(
            'Found', found, markup=self.FOUND, sensitive=self.AVAILABLE))
        folder = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.START)
        column = Gtk.TreeViewColumn('Folder', folder, text=self.FOLDER,
                                    sensitive=self.AVAILABLE)
        column.set_expand(True)
        self.view.append_column(column)
        self.view.set_tooltip_text('Click a name to change it. Untick a project '
                                   'to leave it out.')
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.add(self.view)
        vbox.pack_start(scroller, True, True, 0)

        self.message = _wrapped_label()
        vbox.pack_start(self.message, False, False, 0)
        self.shown_folder = None
        self.show_all()
        self.refresh()

    def show_folder(self):
        """List the projects in the folder typed or chosen."""
        folder = os.path.expanduser(self.folder_entry.get_text().strip())
        if folder == self.shown_folder:
            return
        self.shown_folder = folder
        self.store.clear()
        if folder and os.path.isdir(folder):
            for found in import_project.find_projects(folder):
                available = found.registered_as is None
                self.store.append([available, found.name, _found_markup(found),
                                   found.directory, available])
        self.refresh()

    def chosen(self):
        """The (name, folder) of each project ticked."""
        return [(row[self.NAME].strip(), row[self.FOLDER])
                for row in self.store if row[self.ADD]]

    def refresh(self):
        esc = GLib.markup_escape_text
        folder, chosen, problem = self.shown_folder, self.chosen(), None
        if not folder:
            markup = ''
        elif not os.path.isdir(folder):
            markup = f'There is no folder <tt>{esc(folder)}</tt>.'
        elif len(self.store) == 0:
            markup = (f'There are no projects in <tt>{esc(folder)}</tt> or in the '
                      f'folders in it. A project’s folder holds its lexicons, files '
                      f'named <tt>NAME.&lt;language&gt;.data.xml</tt>; '
                      f'<b>New Project…</b> makes a project from lexicons in other files.')
        elif chosen:
            problem = import_project.check_import(chosen)
            markup = _problem_markup(problem) if problem else (
                f'<b>Add to Projects</b> will add '
                f'{esc(", ".join(name for name, _ in chosen))}.')
        elif not any(row[self.AVAILABLE] for row in self.store):
            markup = 'Everything here is in the list of projects already.'
        else:
            markup = 'Tick the projects to add.'
        self.message.set_markup(markup)
        self.set_response_sensitive(Gtk.ResponseType.OK,
                                    bool(chosen) and problem is None)

    def on_toggled(self, _renderer, path):
        self.store[path][self.ADD] = not self.store[path][self.ADD]
        self.refresh()

    def on_name_edited(self, _renderer, path, text):
        self.store[path][self.NAME] = text.strip()
        self.refresh()

    def on_choose(self, _button):
        dialog = Gtk.FileChooserDialog(title='Choose a Project Folder',
                                       transient_for=self,
                                       action=Gtk.FileChooserAction.SELECT_FOLDER)
        dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                           'Choose', Gtk.ResponseType.OK)
        shown = self.shown_folder
        dialog.set_current_folder(shown if shown and os.path.isdir(shown)
                                  else ImportProjectDialog.last_folder)
        if dialog.run() == Gtk.ResponseType.OK and dialog.get_filename():
            folder = dialog.get_filename()
            ImportProjectDialog.last_folder = os.path.dirname(folder)
            self.folder_entry.set_text(folder)
        dialog.destroy()

    def run_for_names(self):
        """Run the dialog and add the projects ticked; their names, or [] if
        cancelled."""
        names = []
        while self.run() == Gtk.ResponseType.OK:
            chosen = self.chosen()
            try:
                import_project.import_projects(chosen)
            except Exception as e:
                self.message.set_markup(_problem_markup(f'Could not add them: {e}'))
                continue
            names = [name for name, _ in chosen]
            break
        self.destroy()
        return names

# ---------------------------------------------------------------------------
# Reconstruction tree editor: the 'upstream' setting of the project chooser
# (e.g. PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt) as a tree one
# builds with buttons or by dragging. reconstruction_tree converts between
# the two.
# ---------------------------------------------------------------------------

_TREE_DRAG_TARGETS = [Gtk.TargetEntry.new('RE-RECONSTRUCTION-TREE', Gtk.TargetFlags.SAME_APP, 0)]

class ReconstructionTreeDialog(Gtk.Dialog):
    """Edit a project's reconstruction tree. upstream() is the result, as
    upstream text ('' for no tree)."""
    NAME, PROTO = range(2)   # columns of self.store

    def __init__(self, parent, project, directory, upstream='', recon=None):
        super().__init__(title=f'Reconstruction Tree: {project}',
                         transient_for=parent, modal=True)
        self.set_default_size(860, 580)
        self.project, self.recon = project, recon
        self.attested = list_attested_languages(directory)
        # proto-language -> its own table of correspondences, as read_settings
        # finds it (PROJECT.<proto>.correspondences.xml or <proto>.correspondences.xml)
        self.tables = {}
        for _root, _dirs, files in os.walk(directory):
            for f in sorted(files):
                if f.endswith('.correspondences.xml'):
                    self.tables.setdefault(f[:-len('.correspondences.xml')].split('.')[-1], f)

        self.add_button('Cancel', Gtk.ResponseType.CANCEL)
        self.ok_button = self.add_button('OK', Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        self.get_content_area().pack_start(box, True, True, 0)
        box.pack_start(_wrapped_label(
            'Reconstruct in stages: each proto-language is reconstructed from '
            'its daughters, and a daughter that is itself a proto-language is '
            'reconstructed first, from its own daughters.\n'
            'Drag languages from the list onto a proto-language (or select '
            'both and click <b>Add</b>), drag rows to move them, and '
            'double-click a proto-language to rename it. Each proto-language '
            f'uses its own table of correspondences, <tt>{GLib.markup_escape_text(project)}'
            '.<i>name</i>.correspondences.xml</tt>, if there is one, and the '
            'ToC chosen in the project list if not.'), False, False, 0)

        # the tree
        self.store = Gtk.TreeStore(str, bool)
        self.view = Gtk.TreeView(model=self.store)
        name_cell = Gtk.CellRendererText()
        name_cell.connect('edited', self._on_name_edited)
        self.name_column = Gtk.TreeViewColumn('Tree', name_cell)
        self.name_column.set_cell_data_func(name_cell, self._render_name)
        self.name_column.set_expand(True)
        self.view.append_column(self.name_column)
        table_cell = Gtk.CellRendererText()
        table_column = Gtk.TreeViewColumn('Table of correspondences', table_cell)
        table_column.set_cell_data_func(table_cell, self._render_table)
        self.view.append_column(table_column)
        self.view.get_selection().connect('changed', lambda _: self.refresh_buttons())
        tree_scroller = Pane(vexpand=True, hexpand=True)
        tree_scroller.add(self.view)
        tree_buttons = Gtk.Box(spacing=4)
        for label, action in [('New Proto-language', self._on_new_proto),
                              ('Remove', self._on_remove),
                              ('Move Up', lambda _: self._on_move(-1)),
                              ('Move Down', lambda _: self._on_move(+1)),
                              ('Clear', self._on_clear)]:
            tree_buttons.add(make_clickable_button(label, action))
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        left.pack_start(tree_scroller, True, True, 0)
        left.pack_start(tree_buttons, False, False, 0)

        # the languages not in the tree yet
        self.languages = Gtk.ListStore(str)
        self.languages_view = Gtk.TreeView(model=self.languages)
        self.languages_view.append_column(
            Gtk.TreeViewColumn('Languages not in the tree', Gtk.CellRendererText(), text=0))
        self.languages_view.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.languages_view.get_selection().connect('changed', lambda _: self.refresh_buttons())
        self.languages_view.connect('row-activated', lambda *_: self._on_add_languages())
        languages_scroller = Pane(vexpand=True)
        languages_scroller.add(self.languages_view)
        self.add_button_ = make_clickable_button('Add', lambda _: self._on_add_languages())
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        right.pack_start(languages_scroller, True, True, 0)
        right.pack_start(self.add_button_, False, False, 0)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.pack1(left, resize=True, shrink=False)
        paned.pack2(right, resize=False, shrink=False)
        paned.set_position(600)
        box.pack_start(paned, True, True, 0)

        self.preview = _wrapped_label()
        self.preview.set_selectable(True)
        box.pack_start(self.preview, False, False, 0)
        self.problems_label = _wrapped_label()
        box.pack_start(self.problems_label, False, False, 0)

        # drag and drop: rows within the tree, languages into the tree, and
        # languages back out of it
        self.view.enable_model_drag_source(Gdk.ModifierType.BUTTON1_MASK,
                                           _TREE_DRAG_TARGETS, Gdk.DragAction.MOVE)
        self.view.enable_model_drag_dest(_TREE_DRAG_TARGETS, Gdk.DragAction.MOVE)
        self.languages_view.enable_model_drag_source(Gdk.ModifierType.BUTTON1_MASK,
                                                     _TREE_DRAG_TARGETS, Gdk.DragAction.MOVE)
        self.languages_view.enable_model_drag_dest(_TREE_DRAG_TARGETS, Gdk.DragAction.MOVE)
        self.view.connect('drag-data-get', self._on_tree_drag_get)
        self.languages_view.connect('drag-data-get', self._on_languages_drag_get)
        self.view.connect('drag-data-received', self._on_tree_drag_received)
        self.languages_view.connect('drag-data-received', self._on_languages_drag_received)

        self.read_problem = None
        try:
            for node in reconstruction_tree.parse(upstream):
                self._insert(None, node)
        except ValueError as e:
            self.read_problem = f'{e} Starting from an empty tree.'
        self.refresh()
        self.show_all()

    # -- the tree as nodes ----------------------------------------------------

    def _insert(self, parent, node, position=-1):
        row = self.store.insert(parent, position, [node.name, node.proto])
        for daughter in node.daughters:
            self._insert(row, daughter)
        return row

    def _node(self, row):
        return reconstruction_tree.Node(
            self.store[row][self.NAME], self.store[row][self.PROTO],
            [self._node(child) for child in self._children(row)])

    def _children(self, row):
        child = self.store.iter_children(row)
        while child is not None:
            yield child
            child = self.store.iter_next(child)

    def nodes(self):
        return [self._node(row) for row in self._children(None)]

    def upstream(self):
        return reconstruction_tree.format(self.nodes())

    def problems(self):
        return reconstruction_tree.problems(self.nodes(), self.attested)

    # -- display ----------------------------------------------------------------

    def _render_name(self, column, cell, model, row, data=None):
        proto = model[row][self.PROTO]
        cell.set_property('text', model[row][self.NAME])
        cell.set_property('editable', proto)
        cell.set_property('weight', Pango.Weight.BOLD if proto else Pango.Weight.NORMAL)

    def _render_table(self, column, cell, model, row, data=None):
        name = model[row][self.NAME]
        if not model[row][self.PROTO]:
            cell.set_property('markup', '' if name in self.attested else
                              '<span foreground="#c01c28">no lexicon</span>')
        elif name in self.tables:
            cell.set_property('markup', GLib.markup_escape_text(self.tables[name]))
        elif self.recon:
            cell.set_property('markup', f'<i>none: uses the ToC ({GLib.markup_escape_text(self.recon)})</i>')
        else:
            cell.set_property('markup', '<span foreground="#c01c28">none, and no ToC chosen</span>')

    def refresh(self):
        in_tree = set(reconstruction_tree.languages(self.nodes()))
        self.languages.clear()
        for language in self.attested:
            if language not in in_tree:
                self.languages.append([language])
        self.view.expand_all()
        upstream = self.upstream()
        self.preview.set_markup(
            f'upstream: <tt>{GLib.markup_escape_text(upstream)}</tt>' if upstream else
            '<i>No tree: one proto-language, reconstructed from all the lexicons '
            'with the ToC chosen in the project list.</i>')
        problems = self.problems()
        if self.read_problem:
            problems = [self.read_problem] + problems
            self.read_problem = None   # shown once
        self.problems_label.set_markup(_problem_markup('\n'.join(problems[:4])))
        self.set_response_sensitive(Gtk.ResponseType.OK, not self.problems())
        self.refresh_buttons()

    def selected_row(self):
        return self.view.get_selection().get_selected()[1]

    def target_row(self):
        """The proto-language that Add and New Proto-language put things in:
        the selected one, the one the selected language is in, or the top."""
        row = self.selected_row()
        if row is not None:
            return row if self.store[row][self.PROTO] else self.store.iter_parent(row)
        tops = list(self._children(None))
        return tops[0] if len(tops) == 1 and self.store[tops[0]][self.PROTO] else None

    def refresh_buttons(self):
        target = self.target_row()
        chosen = self.languages_view.get_selection().count_selected_rows()
        self.add_button_.set_label(f'← Add to {self.store[target][self.NAME]}'
                                   if target is not None else '← Add')
        self.add_button_.set_sensitive(target is not None and chosen > 0)

    def _select(self, row):
        path = self.store.get_path(row)
        self.view.expand_to_path(path)
        self.view.get_selection().select_path(path)
        self.view.scroll_to_cell(path, None, False, 0, 0)

    # -- editing ----------------------------------------------------------------

    def _on_new_proto(self, _button):
        names = {node.name for node in reconstruction_tree.walk(self.nodes())}
        n = 1
        while f'Proto{n}' in names:
            n += 1
        parent = self.target_row() if len(self.store) else None
        row = self.store.append(parent, [f'Proto{n}', True])
        self.refresh()
        self._select(row)
        self.view.set_cursor(self.store.get_path(row), self.name_column, True)

    def _on_name_edited(self, _cell, path, text):
        self.store[path][self.NAME] = text.strip()
        self.refresh()

    def _on_add_languages(self):
        target = self.target_row()
        model, paths = self.languages_view.get_selection().get_selected_rows()
        if target is None or not paths:
            return
        for path in paths:
            self.store.append(target, [model[path][0], False])
        self.refresh()

    def _on_remove(self, _button):
        row = self.selected_row()
        if row is not None:
            self.store.remove(row)
            self.refresh()

    def _on_move(self, step):
        row = self.selected_row()
        if row is None:
            return
        other = (self.store.iter_previous(row) if step < 0
                 else self.store.iter_next(row))
        if other is not None:
            self.store.swap(row, other)
            self.refresh()

    def _on_clear(self, _button):
        self.store.clear()
        self.refresh()

    # -- drag and drop -----------------------------------------------------------

    def drop(self, payload, dest_path, position):
        """Drop what payload names ('node:<path>', a row of the tree, or
        'langs:<name>\\n<name>...', languages from the list) at dest_path (None:
        after the last top-level row), position a Gtk.TreeViewDropPosition.
        Into a proto-language it goes last among its daughters; next to a
        row, it goes beside it. Returns whether anything moved."""
        kind, _, value = payload.partition(':')
        if dest_path is None:
            parent, index = None, -1
        else:
            target = self.store.get_iter(dest_path)
            into = position in (Gtk.TreeViewDropPosition.INTO_OR_BEFORE,
                                Gtk.TreeViewDropPosition.INTO_OR_AFTER)
            if into and self.store[target][self.PROTO]:
                parent, index = target, -1
            else:
                parent = self.store.iter_parent(target)
                index = dest_path.get_indices()[-1] + (
                    1 if position in (Gtk.TreeViewDropPosition.AFTER,
                                      Gtk.TreeViewDropPosition.INTO_OR_AFTER) else 0)
        if kind == 'langs':
            row = None
            for offset, name in enumerate(value.split('\n')):
                row = self.store.insert(parent, index + offset if index >= 0 else -1,
                                        [name, False])
        elif kind == 'node':
            source = Gtk.TreePath.new_from_string(value)
            if parent is not None:
                parent_path = self.store.get_path(parent)
                if parent_path == source or source.is_ancestor(parent_path):
                    return False     # not into itself
            node = self._node(self.store.get_iter(source))
            reference = Gtk.TreeRowReference.new(self.store, source)
            row = self._insert(parent, node, index)
            self.store.remove(self.store.get_iter(reference.get_path()))
        else:
            return False
        self.refresh()
        if row is not None:
            self._select(row)
        return True

    def _on_tree_drag_get(self, view, context, selection, info, time):
        row = self.selected_row()
        if row is not None:
            selection.set(selection.get_target(), 8,
                          ('node:' + self.store.get_path(row).to_string()).encode())

    def _on_languages_drag_get(self, view, context, selection, info, time):
        model, paths = view.get_selection().get_selected_rows()
        selection.set(selection.get_target(), 8,
                      ('langs:' + '\n'.join(model[p][0] for p in paths)).encode())

    def _on_tree_drag_received(self, view, context, x, y, selection, info, time):
        dest = view.get_dest_row_at_pos(x, y)
        path, position = dest if dest else (None, None)
        moved = self.drop(selection.get_data().decode(), path, position)
        context.finish(moved, False, time)
        view.stop_emission_by_name('drag-data-received')

    def _on_languages_drag_received(self, view, context, x, y, selection, info, time):
        # a language dragged out of the tree goes back to the list
        kind, _, value = selection.get_data().decode().partition(':')
        removed = False
        if kind == 'node':
            row = self.store.get_iter(Gtk.TreePath.new_from_string(value))
            if not self.store[row][self.PROTO]:
                self.store.remove(row)
                self.refresh()
                removed = True
        context.finish(removed, False, time)
        view.stop_emission_by_name('drag-data-received')

# ---------------------------------------------------------------------------
# Help: Help > Reconstruction Engine Help (F1) opens a window with a topic
# per page; the less discoverable parts (above all the notation of
# contexts) are explained here.
# ---------------------------------------------------------------------------

CONTEXT_TOOLTIP = (
    '<b>left_right</b>: where this row applies (blank: anywhere)\n'
    '<tt>$_     word-initial\n'
    '_#     word-final only\n'
    '_V,#   before a vowel, or word-final\n'
    'V_     after a V (a sound class)\n'
    'V_V    between Vs\n'
    '_i,e   before i or e</tt>\n'
    'A right context without # keeps the row from ending a word.\n'
    'Help ▸ Contexts and Markers explains more.')

HELP_TOPICS = [
    ('start', 'Getting Started', """<big><b>Getting started</b></big>

A project is a folder holding one lexicon per language (<tt>PROJECT.<i>lang</i>.data.xml</tt>) and one or more tables of correspondences (<tt>PROJECT.<i>name</i>.correspondences.xml</tt>). <tt>projects.toml</tt> lists the projects.

• <b>File ▸ Open Project…</b> lists them. Choose a table of correspondences (<b>ToC</b>), and if you like a <b>MEL</b> (a list of meanings grouping glosses: with one, only forms whose glosses share a meaning go into a set) and a <b>fuzzy</b> file. <b>New Project…</b> there makes a project from your lexicon files or from entries you type. <b>Import Project…</b> adds a project folder you already have to the list (or every project in a folder of them, such as a repository of private projects); its files stay where they are.
• The window: the lexicons top left, with the syllable canon, correspondences, rules and exceptions below them; the cognate sets top right, with the log, isolates, failed parses and index below.
• <b>Batch All Upstream</b> reconstructs: every form of every lexicon is parsed into correspondences, and forms whose parses give the same proto-form make a set.
• Change the tables, run again, and compare: <b>View ▸ Show quick compare…</b> lists the sets lost and gained since the previous run.
• <b>File ▸ Save Project</b> (Ctrl-S) writes the tables and lexicons back to the project. <b>Checkpoints</b> keep the whole state in one file, to go back to later.
"""),
    ('correspondences', 'Correspondences', """<big><b>The table of correspondences</b></big>

Each row says how one proto-segment shows up in each daughter language.

• <b>ID</b> names the row. The IDs column of the Sets pane lists the rows a reconstruction used; click one to jump to its row.
• <b>Context</b> limits where the row applies (blank: anywhere). See <b>Contexts and Markers</b>.
• <b>Slot</b>: the syllable position(s) the segment fills, e.g. <tt>C</tt>, <tt>V</tt>, or several: <tt>O,G,v</tt>. The slots of a whole form must fit the syllable canon.
• <b>*</b>: the proto-segment.
• then one column per daughter: its reflex. Alternatives are comma-separated (<tt>d, ∅</tt>). <tt>∅</tt> means the language has nothing there: the segment was lost. A blank cell means the row does not apply in that language.

Several rows may share a proto-segment, in different contexts. Where two rows for the same proto-segment both fit, the one with the narrower context wins: see <b>Pāṇini’s Principle</b>.

<b>Add</b>, <b>Duplicate Row</b> (a copy with a new ID such as <tt>c12.1</tt>) and <b>Delete</b> edit the rows. <b>Disable Row</b> keeps a row in the file but leaves it out of runs (also in a row’s right-click menu).
"""),
    ('contexts', 'Contexts and Markers', """<big><b>Contexts and markers</b></big>

A context is written <tt><i>left</i>_<i>right</i></tt>: what must come before the segment, an underscore, and what must come after it. Either side may be empty, meaning anything; an empty context means anywhere.

<tt>$_        word-initial: $ marks the start of the word
_#        word-final only: # marks the end of the word
_V,#      before a vowel, or word-final
V_V       between vowels (V being a sound class)
_i,e      before i or e: a side may list several items
t,d,tʰ_   after t, d or tʰ
$_#       the whole word</tt>

• An item is a proto-segment or the name of a sound class (defined under <b>Syllable Canon ▸ Sound Classes</b>), which stands for each of its members.
• Items are matched against the neighbouring proto-segments of the parse, not the daughter’s letters. With <b>Context match type</b> <tt>constituent</tt>, an item must be the whole neighbouring proto-segment; with <tt>glyphs</tt>, the proto-form before must end with it (or the one after must begin with it).
• <b>Word-final position:</b> a row whose right context is given but does not include <tt>#</tt> cannot end a word. Write <tt>_V,#</tt>, not <tt>_V</tt>, if it can.
• Segments listed as <b>Supra-segmentals</b> (stress, tone marks…) are looked past when the context after a segment is checked.
• A <tt>/</tt> is ignored, so <tt>/ V_V</tt> works too.
• Rules use the same notation, <tt>$</tt> and <tt>#</tt> included.
"""),
    ('panini', 'Pāṇini’s Principle', """<big><b>Pāṇini’s principle</b></big>

When two rows reconstruct the same proto-segment and one has the narrower context, it wins wherever both fit: the other row is not used there. This lets you write a general row and its exceptions without spelling out every context for the general one.

A context is narrower when it says more: any context against none, or a part of another (<tt>_i</tt> is narrower than <tt>_i,e</tt>; with <tt>V</tt> = a, e, i, o, <tt>_i,e</tt> is narrower than <tt>_V</tt>). It must be narrower on one side and the same on the other, or narrower on both. Rows for <tt>_i</tt> and <tt>_e</tt> do not block each other.

<b>Example</b>: *k became tʃ before front vowels, as in Italian.

<tt>ID   Context   Slot   *   it
k1             C      k   k
k2   _i,e      C      k   tʃ</tt>

• <b>tʃena</b> reconstructs as *kena, with k2.
• <b>kana</b> reconstructs as *kana, with k1: before a only k1 fits.
• <b>kena</b> does not parse: before e both rows fit, k2 is the narrower, so k1 is blocked there, and by k2 *ke should be tʃe. (Without the principle, kena would parse as *kena with k1, although the table says *k became tʃ before e.) Give such a form an exception, or a row of its own.

It works the same with a left context (a row for <tt>V_</tt> blocks a context-free row after a vowel) and with both (<tt>V_V</tt> blocks it between vowels).

<b>At word boundaries too</b>: a row for <tt>$_</tt> blocks a context-free row word-initially, and a row for <tt>_#</tt> blocks it word-finally. So at the end of a word <tt>_#</tt> beats <tt>_V,#</tt>, and after a vowel at the end of a word <tt>V_#</tt> beats a row with no context.
"""),
    ('canon', 'Syllable Canon', """<big><b>Syllable canon</b></big>

• <b>Syllable regex</b>: a regular expression over the <b>Slot</b> letters of the correspondences. A parse is kept only if its sequence of slots matches it, e.g. <tt>(C*V)+C*</tt>, or for ROMANCE something like <tt>((S?C?C)?j?(vC?))*…</tt>. A new project starts with the placeholder <tt>(C*V)+C*</tt>.
• <b>Sound Classes</b>: names for sets of proto-segments, e.g. <tt>V</tt> = <tt>a, e, i, o, u</tt>, to use in contexts.
• <b>Supra-segmentals</b>: marks such as stress <tt>ˈ</tt> or tones, comma-separated. A combining mark can be written by its code point, <tt>U+0303</tt>.
• <b>Context match type</b>: <tt>constituent</tt> or <tt>glyphs</tt>; see <b>Contexts and Markers</b>.
"""),
    ('rules', 'Rules', """<big><b>Rules</b></big>

Rules undo sound changes that happened in some daughters only, before their forms are compared.

• <b>Outcome</b>: what the language has now; <b>Input</b>: what it had before the change. Where a form has the outcome, it is read as the input.
• <b>Languages</b>: the daughters the rule applies to (comma-separated).
• <b>Stage</b> (1 or more): rules are undone from the highest stage down, so number the most recent change highest.
• <b>Context</b>, as for correspondences (<tt>$_</tt>, <tt>_#</tt>, sound classes…).

The Sets pane shows each stage of such a form (lines starting with <tt>&gt;</tt>), with the rules applied.
"""),
    ('exceptions', 'Exceptions', """<big><b>Exceptions</b></big>

An exception has a form parsed as if it were another one: the <b>Alternative</b>, which you write the way the table expects. Use it for irregular forms, loans and the like.

• <b>Language</b>, <b>Form</b>, <b>Gloss</b>: the lexicon entry. <b>Notes</b>: why.
• To make one, right-click a form in any pane (lexicons, sets, isolates, failed parses…) and choose <b>Make new/find existing exception</b>, or select it and press Ctrl-E (⌘E on a Mac). This opens the exception, ready for its Alternative.
• A form parsed through its exception reads <tt>!! <i>form</i> (expected ‡<i>alternative</i>)</tt> in the Sets pane, and is marked <tt>‡</tt> in Isolates and Failed Parses.
"""),
    ('lexicons', 'Lexicons', """<big><b>Lexicons</b></big>

• The lexicons pane has a tab per language. Double-click a form or gloss to edit it.
• <b>Ctrl-F</b> (<b>Edit ▸ Find in Lexicons…</b>) opens a search bar above the lexicons: what you type filters every lexicon at once, by form, gloss or both, until you close it (Escape). Click a column header to sort.
• <b>Edit ▸ Edit lexical data…</b> opens the lexicons in a window of their own, with <b>Add</b> and <b>Delete</b>. New entries get the next ID of the file when you save.
• Saving after deleting entries asks first: remove them from the lexicon files, keep them in the files, or cancel.
• Right-click a form for its actions; <b>Show sets containing this form</b> filters the Sets pane down to them.
"""),
    ('tree', 'Reconstruction Trees', """<big><b>Reconstructing in stages</b></big>

By default one proto-language is reconstructed from all the lexicons with the chosen ToC. To reconstruct in stages (as for ROMANCE: Proto-Ibero-Romance from Spanish and Portuguese, then Proto-Western-Romance from it and French, …), click <b>Tree…</b> beside <b>upstream</b> in the project list.

• <b>New Proto-language</b> adds one under the selected proto-language; double-click it to rename it.
• Drag languages from the list onto a proto-language, or select both and click <b>Add</b>. Drag rows to move them.
• Each proto-language uses its own table, <tt>PROJECT.<i>name</i>.correspondences.xml</tt>, if the project has one, and the chosen ToC if not.

The tree is kept as text, e.g. <tt>PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt</tt> (each proto-language with its daughters, the top one first), and remembered for the project.
"""),
    ('results', 'Results', """<big><b>Results</b></big>

• <b>Sets</b>: each reconstruction with its supporting forms. Filter by an attested language, form or gloss. In the IDs column, click a correspondence to jump to its row.
• <b>Log</b>: what the run did.
• <b>Isolates</b>: forms that parsed but are in no set, with the reconstructions they allow.
• <b>Failed Parses</b>: forms the table cannot parse at all.
• <b>Correspondence/Rule index</b>: for each row, the sets that use it; rows used by none show what may be unneeded.
• <b>View ▸ Show quick compare…</b>: sets lost and gained since the previous run.
• <b>View ▸ Show sets indexed by lexicons…</b>: each attested form with the sets it is in.
"""),
    ('keys', 'Keyboard', """<big><b>Keyboard</b></big>

<tt>Ctrl-S          Save Project
Ctrl-E          Make or find the exception for the selected form
Ctrl-F          Filter the lexicons (Escape closes the search bar)
Ctrl-+, Ctrl--  Zoom in, zoom out
F1              This help
Tab             In a table, move to the next cell while editing</tt>
Typing in a list jumps to the first row containing what you type.

On a Mac, use ⌘ instead of Ctrl.
"""),
]

class HelpWindow(Gtk.Window):
    """The help: a page per topic, chosen in a sidebar."""
    def __init__(self, parent):
        super().__init__(title='Reconstruction Engine Help', transient_for=parent)
        self.set_default_size(820, 600)
        self.stack = Gtk.Stack()
        for name, title, markup in HELP_TOPICS:
            label = Gtk.Label(xalign=0, yalign=0, margin=16)
            label.set_line_wrap(True)
            label.set_max_width_chars(80)
            label.set_selectable(True)
            label.set_markup(markup.strip())
            scroller = Gtk.ScrolledWindow()
            scroller.add(label)
            self.stack.add_titled(scroller, name, title)
        sidebar = Gtk.StackSidebar()
        sidebar.set_stack(self.stack)
        box = Gtk.Box()
        box.pack_start(sidebar, False, False, 0)
        box.pack_start(self.stack, True, True, 0)
        self.add(box)
        # closing hides it, so it opens again where it was
        self.connect('delete-event', lambda window, event: window.hide_on_delete())

    def show_topic(self, name=None):
        self.show_all()
        if name:
            self.stack.set_visible_child_name(name)
        self.present()

class REMenuBar(Gtk.MenuBar):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self._build_menus()

    def _add_item(self, menu, label, callback_or_submenu, accel=None):
        item = Gtk.MenuItem(label=label)

        if isinstance(callback_or_submenu, list):
            submenu = Gtk.Menu()
            for sublabel, subcb in callback_or_submenu:
                self._add_item(submenu, sublabel, subcb)
            item.set_submenu(submenu)
        elif callback_or_submenu:
            item.connect("activate", callback_or_submenu)

        # Assign keyboard shortcut if provided
        if accel:
            key, mod = Gtk.accelerator_parse(accel)
            item.add_accelerator(
                "activate", self.window.accel_group, key, mod, Gtk.AccelFlags.VISIBLE
            )

        menu.append(item)
        return item

    def _build_menus(self):
        menus = {
            "File": [
                ("Open Project...", self.window.open_project, None),
                ("Save Project", self.window.save_project, "<Ctrl>S"),
                ("—", None, None),
                ("Create Checkpoint...", self.window.create_checkpoint, None),
                ("Load Checkpoint...", self.window.load_checkpoint, None),
                ("—", None, None),
                ("Quit", Gtk.main_quit, None),
            ],
            "Edit": [
                ("Edit lexical data...", self.window.open_lexicon_editor, None),
                ("Find in Lexicons…", self.window.find_in_lexicons, "<Ctrl>f"),
            ],
            "Import": [
                 ("Import correspondence table from CSV...", self.window.import_correspondence_csv, None),
                 ("Import rules from CSV...", self.window.import_rule_csv, None),
                 ("Import exceptions from CSV...", self.window.import_exception_csv, None),
            ],
            "Export": [
                ("Export correspondence table as CSV...", self.window.export_correspondence_csv, None),
                ("Export rules as CSV...", self.window.export_rule_csv, None),
                ("Export exceptions as CSV...", self.window.export_exception_csv, None),
            ],
            "View": [
                ("Show quick compare...", self.window.show_quick_compare, None),
                ("Show sets indexed by lexicons...", self.window.show_lexicon_index, None),
                ("—", None, None),
                ("Zoom In", self.window.zoom_in, "<Ctrl>plus"),
                ("Zoom Out", self.window.zoom_out, "<Ctrl>minus"),
                ("Reset Zoom", self.window.zoom_reset, None),
            ],
            "Help": [
                ("Reconstruction Engine Help", self.window.show_help, "F1"),
                ("Contexts and Markers", lambda w: self.window.show_help(w, 'contexts'), None),
            ],
        }

        for menu_name, items in menus.items():
            menu = Gtk.Menu()
            menu_item = Gtk.MenuItem(label=menu_name)
            menu_item.set_submenu(menu)
            self.append(menu_item)

            for label, callback, accel in items:
                if label == "—":
                    menu.append(Gtk.SeparatorMenuItem())
                    continue
                self._add_item(menu, label, callback, accel_str(accel))

            if menu_name == "Edit":
                self.insert(self._build_form_menu(), len(self.get_children()))

    def _build_form_menu(self):
        """The Form menu: the same actions as the right-click menu of any
        form pane, on the row selected in the form pane last focused."""
        menu = Gtk.Menu()
        menu_item = Gtk.MenuItem(label="Form")
        menu_item.set_submenu(menu)

        def actions():
            return getattr(self.window, 'form_actions', None)

        make = Gtk.MenuItem(label=MAKE_EXCEPTION_LABEL)
        _set_shown_shortcut(make, FORM_SHORTCUT)
        make.connect("activate", lambda _: actions().make_exception_for_focused())
        menu.append(make)
        show = Gtk.MenuItem(label=SHOW_SETS_LABEL)
        show.connect("activate", lambda _: actions().show_sets_for_focused())
        menu.append(show)
        menu.append(Gtk.SeparatorMenuItem())
        tip = Gtk.MenuItem(label="Tip: right-click a form in any pane for these actions")
        tip.set_sensitive(False)
        menu.append(tip)

        def update(_menu):
            key = actions().focused_key() if actions() else None
            make.set_sensitive(key is not None)
            show.set_sensitive(key is not None)
        menu.connect("show", update)
        return menu_item

def make_pane_container(orientation):
    container = Gtk.Paned()
    container.set_orientation(orientation)
    return container

class StatusBar(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, margin=5)
        css = b"""
        .dirty {
            color: red;
            font-weight: bold;
        }
        """
        style_provider = Gtk.CssProvider()
        style_provider.load_from_data(css)
        screen = Gdk.Screen.get_default()
        Gtk.StyleContext.add_provider_for_screen(screen, style_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        # Left-aligned project context label (persistent)
        self.project_label = Gtk.Label(label="No project loaded.")
        self.project_label.set_halign(Gtk.Align.START)
        self.project_label.set_hexpand(True)
        self.pack_start(self.project_label, True, True, 0)

        # Right-aligned version (tag, or tag+commits.hash in development)
        self.version_label = Gtk.Label(label=f"RE {get_version()}")
        self.version_label.set_halign(Gtk.Align.END)
        self.version_label.set_selectable(True)
        self.version_label.get_style_context().add_class("dim-label")
        self.pack_end(self.version_label, False, False, 0)

        # Right-aligned dirty flag, next to the version
        self.dirty_label = Gtk.Label(label="")
        self.dirty_label.set_halign(Gtk.Align.END)
        self.pack_end(self.dirty_label, False, False, 0)

        # Contextual hint (e.g. what right-click does over a form pane). It
        # ellipsizes, so it never widens the bar or pushes the dirty flag out.
        self.hint_label = Gtk.Label(label="")
        self.hint_label.set_halign(Gtk.Align.END)
        self.hint_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.hint_label.get_style_context().add_class("dim-label")
        self.pack_end(self.hint_label, True, True, 0)

        self.show_all()
        self.dirtied = set()

    def set_project_context(self, project, recon, mel, fuzzy, upstream=None):
        """Set the persistent project-context line in the status bar. (The
        match type and suprasegmentals are not repeated here: they are shown,
        and edited, under Syllable Canon.)"""
        def fmt(val):
            return val if val else '—'
        text = f'project: {fmt(project)}    ToC: {fmt(recon)}    MEL: {fmt(mel)}    Fuzzy: {fmt(fuzzy)}'
        if upstream:
            text += f'    upstream: {upstream}'
        self.project_label.set_text(text)

    def set_message(self, text):
        pass  # transient messages removed; callers retained for compatibility

    def set_hint(self, text):
        self.hint_label.set_text(text)

    def add_dirty(self, thing):
        self.dirtied.add(thing)
        self.dirty_label.set_text("● Unsaved changes")
        self.dirty_label.get_style_context().add_class("dirty")

    def clear_dirty(self):
        self.dirtied.clear()
        self.dirty_label.set_text("")
        self.dirty_label.get_style_context().remove_class("dirty")

    def lexicons_changed(self):
        return 'lexicons' in self.dirtied

    def parameters_changed(self):
        return 'lexicons' in self.dirtied

class DownstreamWidget(Gtk.Box):
    def __init__(self):
        Gtk.Window.__init__(self, title='The Reconstruction Engine',
                            default_height=800, default_width=1400)

class DiffWidget(Gtk.Box):
    def __init__(self, on_id_clicked=lambda l, id: None, form_actions=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        paned = Gtk.Paned.new(Gtk.Orientation.HORIZONTAL)
        self.pack_start(paned, True, True, 0)

        self.sets_lost_widget = SetsWidget(on_id_clicked=on_id_clicked,
                                           form_actions=form_actions)
        self.sets_gained_widget = SetsWidget(on_id_clicked=on_id_clicked,
                                             form_actions=form_actions)

        left_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.left_label = Gtk.Label()
        left_box.pack_start(self.left_label, False, False, 4)
        left_box.pack_start(self.sets_lost_widget, True, True, 0)

        right_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.right_label = Gtk.Label()

        right_box.pack_start(self.right_label, False, False, 4)
        right_box.pack_start(self.sets_gained_widget, True, True, 0)

        paned.pack1(left_box, resize=True, shrink=False)
        paned.pack2(right_box, resize=True, shrink=False)

        self.set_label_counts(0, 0)

    def set_label_counts(self, lost_count, gained_count):
        self.left_label.set_markup(f"<b>Sets lost since last run ({lost_count})</b>")
        self.left_label.set_justify(Gtk.Justification.CENTER)
        self.right_label.set_markup(f"<b>Sets gained in new run ({gained_count})</b>")
        self.right_label.set_justify(Gtk.Justification.CENTER)

    def populate(self, lost, gained):
        self.sets_lost_widget.populate(lost)
        self.sets_gained_widget.populate(gained)
        self.set_label_counts(len(lost.forms), len(gained.forms))

class LexiconEditorWindow(Gtk.Window):
    def __init__(self, parent, lexicons_widget, status_bar, form_actions=None):
        super().__init__(title="Lexicon Editor", transient_for=parent, destroy_with_parent=True)
        self.set_default_size(800, 600)

        # Main vertical layout
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add(vbox)

        # Reuse the existing LexiconsWidget, but display *shared stores*
        # so that editing here updates the main window’s view.
        shared_notebook = make_tabs_scrollable(Gtk.Notebook())
        vbox.pack_start(shared_notebook, True, True, 0)

        for page_num in range(lexicons_widget.get_n_pages()):
            orig_page = lexicons_widget.get_nth_page(page_num)
            assert isinstance(orig_page, LexiconWidget)
            # Create a Sheet with the *same* shared store.
            sheet = Sheet(["Form", "Gloss"], orig_page.store,
                          name=orig_page.language,
                          on_change=lambda: status_bar.add_dirty('lexicons'))
            if form_actions:
                form_actions.attach(sheet.view, lexicon_row_key(orig_page.language))
            scrolled = Gtk.ScrolledWindow()
            scrolled.add(sheet)
            shared_notebook.append_page(scrolled, Gtk.Label(label=orig_page.language))

        self.show_all()

class REWindow(Gtk.Window):

    def __init__(self):
        Gtk.Window.__init__(self, title='The Reconstruction Engine',
                            default_height=800, default_width=1400)
        sys.excepthook = self.dialog_excepthook
        # Track zoom state
        self.zoom_level = 1.0

        # Keyboard shortcuts
        self.accel_group = Gtk.AccelGroup()
        self.add_accel_group(self.accel_group)

        # Cache the last proto-lexicon generated for quick compare.
        self.last_proto_lexicon = None

        # -----------------------------
        # Menu
        # -----------------------------
        menu_bar = REMenuBar(self)

        # -----------------------------
        # Main layout
        # -----------------------------
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(menu_bar, False, False, 0)

        # status bar
        self.status_bar = StatusBar()

        # persistent windows
        self.diff_window = Gtk.Window(title="Diff Viewer", transient_for=self, destroy_with_parent=True)
        self.diff_window.set_default_size(800, 600)
        self.diff_window.hide()

        self.lexicon_index_window = Gtk.Window(title="Lexicon Index Viewer", transient_for=self, destroy_with_parent=True)
        self.lexicon_index_window.set_default_size(800, 600)
        self.lexicon_index_window.hide()

        # layout
        pane_layout = make_pane_container(Gtk.Orientation.HORIZONTAL)
        box.pack_start(pane_layout, True, True, 0)
        self.left_pane = make_pane_container(Gtk.Orientation.VERTICAL)
        pane_layout.add1(self.left_pane)
        self.right_pane = make_pane_container(Gtk.Orientation.VERTICAL)
        pane_layout.add2(self.right_pane)
        self.add(box)
        box.pack_end(self.status_bar, False, False, 0)  # add at bottom of window
        self.show_all()
        self.open_project()

    def on_batch_all_upstream(self):
        """Run the batch process in a thread."""
        thread = threading.Thread(target=self._batch_upstream)
        thread.daemon = True
        thread.start()

    def _batch_upstream(self):
        def update_model():
            self.sets_widget.populate(proto_lexicon)
            statistics = proto_lexicon.statistics
            self.isolates_widget.populate(RE.extract_isolates(proto_lexicon))
            self.failed_parses_widget.populate(statistics.failed_parses)
            self.correspondence_index_widget.populate(statistics.correspondence_index, statistics.rule_index)
            self.lexicon_index_widget.populate(proto_lexicon)
            if (self.last_proto_lexicon and
                    self.last_proto_lexicon.language == proto_lexicon.language):
                (sets_lost, sets_gained) = RE.compare_proto_lexicons_modulo_details(
                    self.last_proto_lexicon,
                    proto_lexicon)
                self.diff_widget.populate(sets_lost, sets_gained)
            self.last_proto_lexicon = proto_lexicon
        out = sys.stdout
        sys.stdout = self.log_widget.get_buffer()
        try:
            lexicons = self.lexicons_widget.lexicons()
            # Rebuilt each run (not cached) since glosses may have been
            # edited in the lexicon widgets since the last run.
            associated_mels_table = mel.compile_associated_mels(
                self.mels, all_glosses(lexicons))
            proto_lexicon = RE.upstream_tree(
                self.settings.upstream_target,
                self.settings.upstream,
                self.parameters_widget.parameter_tree(),
                lexicons,
                True,   # only_with_mel — strict mode is the default for REgtk
                associated_mels_table,
            )
            GLib.idle_add(update_model)
        finally:
            sys.stdout = out

    # --------- Zoom handling (DPI-based) ---------
    def _apply_zoom(self):
        dpi_value = int(112 * self.zoom_level) * 1024
        settings = Gtk.Settings.get_default()
        settings.set_property("gtk-xft-dpi", dpi_value)

    def zoom_in(self, widget):
        self.zoom_level *= 1.2
        self._apply_zoom()

    def zoom_out(self, widget):
        self.zoom_level /= 1.2
        self._apply_zoom()

    def zoom_reset(self, widget):
        self.zoom_level = 1.0
        self._apply_zoom()

    def clear_widgets(self):
        for child in self.left_pane.get_children():
            self.left_pane.remove(child)
        for child in self.right_pane.get_children():
            self.right_pane.remove(child)
        for child in self.diff_window.get_children():
            self.diff_window.remove(child)

    # Load lexicons and parameters into widgets.
    def load(self, attested_lexicons, initial_parameter_tree):
        # Clear old widgets.
        self.clear_widgets()
        self.status_bar.clear_dirty()

        # Right-click menu and Ctrl-E for every pane that shows forms
        self.form_actions = FormActions(self)

        # Input widgets
        self.lexicons_widget = LexiconsWidget(
            attested_lexicons.values(),
            form_actions=self.form_actions,
            on_change=lambda: self.status_bar.add_dirty('lexicons'))
        self.parameters_widget = ParameterTreeWidget(initial_parameter_tree, self.status_bar)

        # Output widgets
        self.sets_widget = SetsWidget(on_id_clicked=self.parameters_widget.scroll_to,
                                      form_actions=self.form_actions)
        self.log_widget = LogWidget()
        self.isolates_widget = IsolatesWidget(self.form_actions)
        self.failed_parses_widget = FailedParsesWidget(self.form_actions)
        languages = [lexicon.language for lexicon in attested_lexicons.values()]
        self.correspondence_index_widget = CorrespondenceIndexWidget(
            self.sets_widget.scroll_to_form,
            languages)

        # Diff widgets
        self.diff_widget = DiffWidget(on_id_clicked=self.parameters_widget.scroll_to,
                                      form_actions=self.form_actions)
        self.diff_window.add(self.diff_widget)

        # Lexicon index widget
        self.lexicon_index_widget = LexiconIndicesWidget(self.sets_widget.scroll_to_form,
                                                         languages,
                                                         self.form_actions)
        self.lexicon_index_window.add(self.lexicon_index_widget)

        # Upstream button.
        upstream_button = make_clickable_button("Batch All Upstream",
                                                lambda w: self.on_batch_all_upstream())

        # -----------------------------
        # Stack-based statistics pane
        # -----------------------------
        self.statistics_stack = Gtk.Stack()
        self.statistics_stack.set_transition_type(
            Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.statistics_stack.set_transition_duration(200)

        self.statistics_stack.add_titled(self.log_widget, "log", "Log")
        self.statistics_stack.add_titled(self.isolates_widget,
                                         "isolates", "Isolates")
        self.statistics_stack.add_titled(self.failed_parses_widget,
                                         "failed", "Failed Parses")
        self.statistics_stack.add_titled(self.correspondence_index_widget,
                                         "index", "Correspondence/Rule index")
        # StackSwitcher to switch between views
        stack_switcher = Gtk.StackSwitcher()
        stack_switcher.set_stack(self.statistics_stack)

        # Add new widgets to layout
        self.lexicon_search = LexiconSearchBar(self.lexicons_widget)
        lexicons_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        lexicons_box.pack_start(self.lexicon_search, False, False, 0)
        lexicons_box.pack_start(self.lexicons_widget, True, True, 0)
        self.left_pane.add(lexicons_box)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add(self.sets_widget)
        box.add(upstream_button)
        self.right_pane.add1(box)

        stats_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        stats_box.pack_start(stack_switcher, False, False, 0)
        stats_box.pack_start(self.statistics_stack, True, True, 0)
        self.right_pane.add2(stats_box)  # add the stack here

        self.left_pane.add2(self.parameters_widget)

        self.show_all()

    # Initially load widgets from a settings file.
    def open_from_settings(self, settings):
        self.on_disk_lexicons = read.read_attested_lexicons(settings)
        self.settings = settings
        # Read once and share across every proto-language node, rather than
        # re-reading the same MEL file per node.
        self.mels = (read.read_mel_file(settings.mel_filename)
                    if settings.mel_filename else None)
        parameter_tree = RE.parameter_tree_from_settings(settings, self.mels)
        # A table's languages are those its correspondences mention, so an
        # empty table (as in a new project) has none, and the Correspondences
        # sheet would have no column to type a reflex in. Give it the
        # daughters of its proto-language.
        for proto_language, parameters in parameter_tree.items():
            if not parameters.table.daughter_languages:
                parameters.table.daughter_languages = list(
                    settings.upstream.get(proto_language, []))
        self.load(self.on_disk_lexicons, parameter_tree)

    def open_project(self, widget=None):
        """Show the ProjectManagerDialog and load the selected project."""
        dialog = ProjectManagerDialog(self)
        response = dialog.run()
        selection = None
        if response == Gtk.ResponseType.OK:
            selection = dialog.get_selected()
        dialog.destroy()

        if selection is None:
            return

        project = selection['project']
        self.project = project
        # Persist the chosen settings so they are pre-filled next time
        save_project_ui_settings(project,
                                 recon=selection['recon'],
                                 mel=selection['mel'],
                                 fuzzy=selection['fuzzy'],
                                 upstream=selection['upstream'])
        settings = read.read_settings(projects.projects[project], project,
                                           selection['recon'],
                                           mel_token=selection['mel'],
                                           fuzzy_token=selection['fuzzy'],
                                           upstream=selection['upstream'])
        # dummy an arg object for load hooks. FIXME
        dummy.mel = selection['mel']
        dummy.fuzzy = selection['fuzzy']
        dummy.recon = selection['recon']
        load_hooks.load_hook(projects.projects[project])
        self.open_from_settings(settings)
        self.status_bar.set_project_context(project,
                                             selection['recon'],
                                             selection['mel'],
                                             selection['fuzzy'],
                                             selection['upstream'])

    def create_checkpoint(self, widget):
        dialog = CheckpointDialog(self, action_type="save")
        if dialog.run() == Gtk.ResponseType.OK:
            checkpoint_path = dialog.get_filename()
            print(f"Creating checkpoint at: {checkpoint_path}")
            checkpoint_data = checkpoint.CheckpointData(self.lexicons_widget.lexicons(),
                                                        self.parameters_widget.parameter_tree(serialize=True))
            checkpoint.save_checkpoint_to_path(checkpoint_path, checkpoint_data)
            self.status_bar.set_message(f'Created checkpoint: {checkpoint_path}')
            self.status_bar.clear_dirty()
        dialog.destroy()

    def load_checkpoint(self, widget):
        dialog = CheckpointDialog(self, action_type="load")
        if dialog.run() == Gtk.ResponseType.OK:
            checkpoint_path = dialog.get_filename()
            print(f"Loading checkpoint from: {checkpoint_path}")
            checkpoint_data = checkpoint.load_checkpoint_from_path(checkpoint_path)
            self.load(checkpoint_data.lexicons, checkpoint_data.parameter_tree)
            self.status_bar.set_message(f'Loaded from checkpoint: {checkpoint_path}')
        dialog.destroy()

    def show_quick_compare(self, widget):
        def _on_window_close(window, event):
            window.hide()
            return True # prevent destruction
        self.diff_window.show_all()
        self.diff_window.connect("delete-event", _on_window_close)

    def find_in_lexicons(self, widget=None):
        if getattr(self, 'lexicon_search', None) is not None:
            self.lexicon_search.open()

    def show_help(self, widget=None, topic=None):
        if getattr(self, 'help_window', None) is None:
            self.help_window = HelpWindow(self)
        self.help_window.show_topic(topic)

    def show_lexicon_index(self, widget):
        def _on_window_close(window, event):
            window.hide()
            return True # prevent destruction
        self.lexicon_index_window.show_all()
        self.lexicon_index_window.connect("delete-event", _on_window_close)

    # answers to the dialog of lexicon_deletions_dialog
    KEEP_DELETED = 1
    REMOVE_DELETED = 2

    def lexicon_deletions_dialog(self, deleted):
        """A dialog asking whether to remove from the lexicon files the
        entries deleted in the lexicon editor. deleted: language -> forms."""
        count = sum(len(forms) for forms in deleted.values())
        entries = 'entry' if count == 1 else 'entries'
        dialog = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE,
            text=f'Remove {count} lexicon {entries} from the data files?')
        lines = [f'{form.language}   {form.glyphs}   ‘{form.gloss or ""}’   ({form.id})'
                 for forms in deleted.values() for form in forms]
        shown = 15
        if len(lines) > shown:
            lines = lines[:shown] + [f'… and {len(lines) - shown} more']
        dialog.format_secondary_text(
            f'{"This entry was" if count == 1 else "These entries were"} deleted '
            f'in the lexicon editor. Saving removes {"it" if count == 1 else "them"} '
            f'from the lexicon files for good:\n\n' + '\n'.join(lines)
            + f'\n\nKeep Them in the Files saves everything else and leaves '
            f'these entries in the files (they come back when the project is '
            f'opened again).')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Keep Them in the Files', self.KEEP_DELETED)
        remove = dialog.add_button('Remove and Save', self.REMOVE_DELETED)
        remove.get_style_context().add_class('destructive-action')
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        return dialog

    def confirm_lexicon_deletions(self, deleted):
        """Ask about the deleted entries: KEEP_DELETED, REMOVE_DELETED, or
        anything else (cancel)."""
        dialog = self.lexicon_deletions_dialog(deleted)
        answer = dialog.run()
        dialog.destroy()
        return answer

    def save_project(self, widget):
        widget_lexicons = self.lexicons_widget.lexicons()
        # Entries deleted in the lexicon editor are removed from the files
        # only if the user says so; ask before writing anything.
        deleted = {language: serialize.deleted_forms(self.on_disk_lexicons[language],
                                                     lexicon)
                   for (language, lexicon) in widget_lexicons.items()}
        deleted = {language: forms for (language, forms) in deleted.items() if forms}
        remove_deleted = False
        if deleted:
            answer = self.confirm_lexicon_deletions(deleted)
            if answer not in (self.KEEP_DELETED, self.REMOVE_DELETED):
                return   # cancelled: nothing is saved
            remove_deleted = answer == self.REMOVE_DELETED

        for (proto_language_name, parameters) in self.parameters_widget.parameter_tree(serialize=True).items():
            serialize.serialize_correspondence_file(
                os.path.join(
                    self.settings.directory_path,
                    self.settings.proto_languages[proto_language_name]),
                parameters)

        for (language, widget_lexicon) in widget_lexicons.items():
            # update only the edited entries, add the new ones (and remove
            # the deleted ones, if confirmed), keeping the rest of the file
            # (other bands, xml:lang, modes, ...) as it is. (Not guarded by
            # widget_lexicon != on-disk: Lexicon equality compares sets of
            # forms, so it misses a new entry that repeats an existing one.)
            if serialize.update_lexicon_in_place(
                    os.path.join(self.settings.directory_path,
                                 self.settings.attested[language]),
                    self.on_disk_lexicons[language],
                    widget_lexicon,
                    remove_deleted=remove_deleted):
                # new entries now have ids in the file
                self.lexicons_widget.set_ids(widget_lexicon)
        self.on_disk_lexicons = widget_lexicons

        self.status_bar.set_message(f'Saved project {self.project} into projects directory.')
        self.status_bar.clear_dirty()

    def open_lexicon_editor(self, widget):
        editor = LexiconEditorWindow(self, self.lexicons_widget, self.status_bar,
                                     self.form_actions)
        editor.show_all()

    def import_csv(self, widget, kind, importer):
        dialog = CSVDialog(self, action_type="load", kind=kind)
        if dialog.run() == Gtk.ResponseType.OK:
            csv_path = dialog.get_filename()
            print(f"Loading correspondences from: {csv_path}")
            # HACK: Fix by allowing proto language input.
            parameter_tree = self.parameters_widget.parameter_tree()
            table = list(parameter_tree.values())[0].table
            importer(table, csv_path)
            self.load(self.lexicons_widget.lexicons(), parameter_tree)
            self.status_bar.set_message(f'Loaded {kind} from CSV: {csv_path}')
            self.status_bar.add_dirty('correspondences')
        dialog.destroy()

    def import_correspondence_csv(self, widget):
        self.import_csv(widget, "correspondences",
                        lambda table, csv_path: table.correspondences_from_csv(csv_path))

    def import_rule_csv(self, widget):
        self.import_csv(widget, "rules",
                        lambda table, csv_path: table.rules_from_csv(csv_path))

    def import_exception_csv(self, widget):
        self.import_csv(widget, "quirks",
                        lambda table, csv_path: table.quirks_from_csv(csv_path))

    def export_csv(self, widget, kind, serializer):
        dialog = CSVDialog(self, action_type="save", kind=kind)
        if dialog.run() == Gtk.ResponseType.OK:
            csv_path = dialog.get_filename()
            serializer(
                # HACK: Fix by allowing proto language input.
                list(self.parameters_widget.parameter_tree(serialize=True).values())[0].table,
                csv_path
            )
            self.status_bar.set_message(f'Exported table as CSV: {csv_path}')
        dialog.destroy()

    def export_correspondence_csv(self, widget):
        self.export_csv(widget, 'correspondences', serialize.serialize_csv_correspondences)

    def export_rule_csv(self, widget):
        self.export_csv(widget, 'rules', serialize.serialize_csv_rules)

    def export_exception_csv(self, widget):
        self.export_csv(widget, 'exceptions', serialize.serialize_csv_quirks)

    def dialog_excepthook(self, exc_type, exc_value, exc_traceback):
        """Display an error message."""
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        if issubclass(exc_type, KeyboardInterrupt):
            return
        try:
            dialog = Gtk.MessageDialog(transient_for=self,
                                       flags=0,
                                       message_type=Gtk.MessageType.ERROR,
                                       buttons=Gtk.ButtonsType.CLOSE,
                                       text="An unexpected error occurred.")
            text = ''.join(traceback.format_exception(exc_type,
                                                      exc_value,
                                                      exc_value.__traceback__))
            markup = f'<span font_family="monospace">{text}</span>'

            # TextView for traceback
            textview = Gtk.TextView(editable=False, cursor_visible=False)
            textview.set_wrap_mode(Gtk.WrapMode.NONE)
            buffer = textview.get_buffer()
            buffer.insert_markup(buffer.get_end_iter(), markup, -1)

            # Scrolled container
            scroller = Gtk.ScrolledWindow()
            scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            scroller.set_min_content_height(200)
            scroller.add(textview)

            dialog.set_default_size(800, 500)
            dialog.set_resizable(True)
            scroller.set_min_content_height(300)

            content = dialog.get_content_area()
            content.pack_start(scroller, True, True, 0)
            dialog.show_all()
            dialog.run()
            dialog.destroy()
        except Exception:
            print('Exception while displaying exception in error dialog.')

# HACK make load hooks happy
class dummy:
    pass

if __name__ == "__main__":
    settings = Gtk.Settings.get_default()
    settings.set_property("gtk-xft-dpi", 112 * 1024)

    win = REWindow()
    win.connect('delete_event', Gtk.main_quit)
    win.show_all()
    Gtk.main()
