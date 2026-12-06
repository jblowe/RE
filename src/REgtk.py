import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib, Pango
import RE
import presets
import proto_tables
import read
import mel
import morphology
import wordwise
from utils import parse_spec_value, spec_for_storage, all_glosses, nfc, nfd
import threading
import types
import time
import unicodedata
import sys
import serialize
import os
import load_hooks
import projects
import checkpoint
from version import get_version
from datetime import datetime
import traceback
import collections
import contextlib
import io
import itertools
import re
import regex
from utils import natural_sort_key
from gtk_common import (Pane, Sheet, all_columns_search_func, choose_file,
                        make_clickable_button, make_labeled_entry, plural,
                        show_message, ALL_FILES, editable_text_cell, primary_modifier,
                        sort_indicators, CharacterPicker, WrappingRow, link_color, help_button,
                        link_markup, use_light_selection, TreeRows,
                        wrapped_label, project_characters as characters_in,
                        show_filled, mel_text, object_row_key, form_key, StoreRows,
                        dim_markup)
from gtk_sets import SetsWidget
from gtk_slots import SlotGrid
from gtk_help import CONTEXT_TOOLTIP, HelpWindow
from gtk_projects import ProjectManagerDialog, save_project_ui_settings
from gtk_presets import RunSetupButton
from gtk_mel import MelWindow, NORMALIZE_LOCK, ask_new_mel_file
from gtk_compare import CompareTablesWindow
from gtk_overlaps import OverlapsWindow
from gtk_dictionary import DictionaryWindow
import gtk_endless
import gtk_failures
import explain_failures
import app_nap
import mel_edit

class WrappedTextBuffer():
    def __init__(self, buffer):
        self.buffer = buffer
    def write(self, string):
        # no length: GTK takes one in bytes, and len(string) counts characters,
        # which cut text with a letter beyond ASCII short, or in the middle of a
        # letter, which GTK refused (not UTF-8), the whole line lost
        GLib.idle_add(lambda string: self.buffer.insert(self.buffer.get_end_iter(), string),
                      string,
                      priority=GLib.PRIORITY_DEFAULT)
    def flush(self):
        pass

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

def normalizer(context_match_type):
    """How text is normalized for a table that matches contexts so, as
    read.py reads files: decomposed (NFD) to match glyphs, else composed
    (NFC). What is typed is normalized the same way, or a typed ẽ (one
    character) would never match a decomposed e + ◌̃ in the forms."""
    return nfd if context_match_type == 'glyphs' else nfc

def normalized_row(row, norm=None):
    """The values of a table's row, its text normalized with norm (if any)."""
    return [norm(value) if norm and isinstance(value, str) else value for value in row]

class SyllableCanonWidget(Gtk.Expander):
    def __init__(self, syllable_canon, status_bar):
        super().__init__(label='Syllable Canon')
        closes_inside(self)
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
        """The canon, normalized as read.read_syllable_canon reads it."""
        raw = self.supra_segmental_entry.get_text()
        match_type = self.context_match_type_entry.get_state()
        norm = normalizer(match_type)
        return RE.SyllableCanon(
            {name: [norm(x) for x in members]
             for name, members in self.sound_class_widget.sound_classes().items()},
            norm(self.regex_entry.get_text()),
            [norm(x) for x in parse_spec_value(raw)],
            match_type,
            raw_spec=raw,
        )

def text_matcher(text, match='word'):
    """A test of whether a (folded: see fold) form or gloss matches text:
    match 'word' -- as a whole word or words ('go' matches "to go" but not
    "good"); 'exact' -- the whole of it; 'part' -- anywhere in it."""
    text = fold(text).strip()
    if match == 'exact':
        return lambda value: value.strip() == text
    if match == 'part':
        return lambda value: text in value
    pattern = re.compile(r'(?<!\w)' + re.escape(text) + r'(?!\w)')
    return lambda value: pattern.search(value) is not None

def fold(text):
    """text as filters compare it: NFC, ignoring case."""
    return unicodedata.normalize('NFC', text or '').casefold()

class LexiconWidget(Pane):
    # on_change() is called when a Form or Gloss cell is edited. Right-click
    # and Ctrl-E (Cmd-E on macOS) come from form_actions (see FormActions).
    #
    # Rows stay where they are while they are edited: clicking a column
    # header sorts the rows by it as they are then (see sort_by), and the
    # filter shows the entries that matched it when it was set (see
    # set_filter), so an edit neither moves a row nor hides it. An entry
    # added since is shown, at the end (a copy: after the original).
    #
    # Rows are told apart by their store iters' user_data, which a
    # Gtk.ListStore keeps for as long as the row exists (ids repeat).
    #
    # Ctrl-N (Cmd-N) adds an entry and Ctrl-D (Cmd-D) duplicates the
    # selected one; Ctrl-F (Cmd-F) opens the window's search bar (see
    # LexiconSearchBar), if it has one.
    def __init__(self, lexicon, form_actions=None, on_change=lambda: None):
        super().__init__(vexpand=True)
        self.store = Gtk.ListStore(str, str, str)
        self.language = lexicon.language
        self.on_change = on_change
        for form in lexicon.forms:
            self.store.append([form.glyphs, form.gloss, form.id])
        # The view shows the store filtered (see set_filter) and sorted
        # (by clicking a column header), leaving the store, which is what
        # gets saved, in the file's order.
        self.shown = None        # rows the filter shows (see _row); None: all
        self.rank = {}           # row -> place, from the last sort
        self.sorted_by = None    # (column, descending) of the last sort
        self.filtered = self.store.filter_new()
        self.filtered.set_visible_func(self._visible)
        self.sorted = Gtk.TreeModelSort(model=self.filtered)
        self.sorted.set_sort_func(0, self._by_rank)
        self.store.connect('row-inserted', self._on_row_inserted)
        view = Gtk.TreeView.new_with_model(self.sorted)
        self.view = view

        view.set_search_equal_func(all_columns_search_func, None)
        view.set_search_column(0)

        def store_edit_text(i):
            def f(path, text):
                row = self.store_iter(path)
                if self.store[row][i] != text:
                    self.store[row][i] = text
                    on_change()
            return f

        for i, column_title in enumerate(['Form', 'Gloss']):
            cell = editable_text_cell(store_edit_text(i))
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_resizable(True)
            column.set_clickable(True)
            column.connect('clicked', self.sort_by, i)
            view.append_column(column)
        view.connect('key-press-event', self._on_key_press)
        self.add(view)

        if form_actions:
            form_actions.attach(view, lexicon_row_key(self.language))

    def store_iter(self, path):
        """The store's row shown at path of the view."""
        row = self.sorted.convert_iter_to_child_iter(self.sorted.get_iter(path))
        return self.filtered.convert_iter_to_child_iter(row)

    def view_path(self, store_iter):
        """Where the view shows the store's row (None if filtered out)."""
        ok, row = self.filtered.convert_child_iter_to_iter(store_iter)
        if not ok:
            return None
        ok, row = self.sorted.convert_child_iter_to_iter(row)
        return self.sorted.get_path(row) if ok else None

    @staticmethod
    def _row(store_iter):
        return store_iter.user_data

    def _visible(self, model, row, data=None):
        return self.shown is None or self._row(row) in self.shown

    def _on_row_inserted(self, store, path, row):
        """A new entry is shown (with a filter set) and goes last (if sorted)."""
        key = self._row(row)
        self.rank.pop(key, None)    # a deleted row's, if GTK reused it
        if self.shown is not None and key not in self.shown:
            self.shown.add(key)
            store.row_changed(path, row)   # the filter shows it now

    def set_filter(self, text, field='both', match='word'):
        """Show only the entries whose form and/or gloss (field: 'form',
        'gloss' or 'both') match text (see text_matcher), ignoring case;
        '' shows all."""
        if not text.strip():
            self.shown = None
        else:
            matches = text_matcher(text, match)
            columns = {'form': (0,), 'gloss': (1,), 'both': (0, 1)}[field]
            self.shown = {self._row(row.iter) for row in self.store
                          if any(matches(fold(row[i])) for i in columns)}
        self.filtered.refilter()

    def matching_entries(self):
        """The (store row, form, gloss) of the entries shown, as sorted."""
        return [(self.store_iter(row.path), row[0], row[1]) for row in self.sorted]

    def _by_rank(self, model, a, b, data=None):
        last = len(self.rank)
        x, y = (self.rank.get(self._row(model.convert_iter_to_child_iter(row)), last)
                for row in (a, b))
        return (x > y) - (x < y)

    def sort_by(self, column, i):
        """Sort the entries by column i (the other way if they are sorted by
        it already) as they are now; edits leave them where they are."""
        descending = self.sorted_by == (i, False)
        self.sorted_by = (i, descending)
        keys = sorted(((natural_sort_key(row[i] or ''), self._row(row.iter)) for row in self.store),
                      key=lambda key_row: key_row[0], reverse=descending)
        self.rank = {row: place for place, (_, row) in enumerate(keys)}
        self.sorted.set_sort_func(0, self._by_rank)   # sorts again if sorted by it
        self.sorted.set_sort_column_id(0, Gtk.SortType.ASCENDING)
        sort_indicators(self.view, column, descending)
        path = self.view.get_cursor()[0]
        if path is not None:
            self.view.scroll_to_cell(path, None, False, 0, 0)

    def _on_key_press(self, view, event):
        if not primary_modifier(event):
            return False
        if event.keyval in (Gdk.KEY_n, Gdk.KEY_N):
            self.add_entry()
        elif event.keyval in (Gdk.KEY_d, Gdk.KEY_D):
            path = view.get_cursor()[0]
            if path is not None:
                row = self.store_iter(path)
                self.add_entry(list(self.store[row])[:2], after=row)
        elif event.keyval in (Gdk.KEY_f, Gdk.KEY_F):   # the window's search bar
            find = getattr(self.get_toplevel(), 'find_in_lexicons', None)
            if find is None:
                return False
            find()
        else:
            return False
        return True

    def add_entry(self, values=('', ''), after=None):
        """Add an entry (after the store row after, else at the end) and
        start editing its form; it gets an id when the project is saved."""
        values = list(values) + ['']
        row = (self.store.insert_after(after, values) if after is not None
               else self.store.append(values))
        if after is not None and self._row(after) in self.rank:   # sorted: after it
            self.rank[self._row(row)] = self.rank[self._row(after)] + 0.5
            self.store.row_changed(self.store.get_path(row), row)
        self.on_change()
        path = self.view_path(row)
        if path is not None:
            self.view.set_cursor(path, self.view.get_column(0), True)
        return row

    def counts(self):
        """(entries shown, entries)"""
        return self.filtered.iter_n_children(None), len(self.store)

    def lexicon(self, norm=None):
        """The entries as a lexicon; with norm, its forms normalized (see
        normalizer)."""
        language = self.language
        return RE.Lexicon(language,
                          [RE.ModernForm(language, norm(row[0]) if norm else row[0],
                                         row[1], row[2])
                           for row in self.store],
                          None)

    def set_ids(self, lexicon):
        """Copy the ids of lexicon (made by lexicon()) back to the rows."""
        for row, form in zip(self.store, lexicon.forms):
            if row[2] != form.id:
                row[2] = form.id

def table_order(languages, parameter_tree):
    """languages in the order of the tables' columns (those of the first
    table first), then those in no table, as they were."""
    order = []
    for parameters in parameter_tree.values():
        for language in parameters.table.daughter_languages:
            if language in languages and language not in order:
                order.append(language)
    return order + [language for language in languages if language not in order]

class LexiconsWidget(Gtk.Notebook):
    def __init__(self, lexicons, form_actions=None, on_change=lambda: None, norm=None):
        super().__init__()
        self.norm = norm
        for lexicon in lexicons:
            self.append_page(LexiconWidget(lexicon, form_actions, on_change),
                             Gtk.Label(label=lexicon.language))
        make_tabs_scrollable(self)

    def lexicons(self):
        """The lexicons, their forms normalized as the project reads them
        (norm: see normalizer; set by the window), so a typed form matches."""
        return {lexicon_widget.language:
                lexicon_widget.lexicon(self.norm)
                for lexicon_widget in self}

    def set_ids(self, lexicon):
        for lexicon_widget in self:
            if lexicon_widget.language == lexicon.language:
                lexicon_widget.set_ids(lexicon)

    def set_filter(self, text, field='both', match='word'):
        for lexicon_widget in self:
            lexicon_widget.set_filter(text, field, match)

class LexiconSearchBar(Gtk.SearchBar):
    """Ctrl-F (Cmd-F) in the lexicons: a search bar over the lexicons that
    stays open, and filters every lexicon as you type. Escape or its close
    button closes it and shows all the entries again.

    Match: whole words (the default: 'go' finds "to go" but not "good"),
    the whole form or gloss, or any part of it. All Languages lists the
    entries found in every lexicon at once -- e.g. every form glossed
    "water" -- and clicking one shows it in its lexicon. The list has the
    form menu (right-click) and Ctrl-E (Cmd-E) of form_actions, like every
    pane that shows forms."""
    FIELDS = [('both', 'Form or gloss'), ('form', 'Form'), ('gloss', 'Gloss')]
    MATCHES = [('word', 'Whole words'), ('exact', 'Whole form or gloss'),
               ('part', 'Part of a word')]

    def __init__(self, lexicons_widget, form_actions=None):
        super().__init__(show_close_button=True)
        self.lexicons_widget = lexicons_widget
        self.entry = Gtk.SearchEntry(width_chars=12, placeholder_text='Filter the lexicons')
        self.field = Gtk.ComboBoxText()
        for field_id, label in self.FIELDS:
            self.field.append(field_id, label)
        self.field.set_active_id('both')
        self.match = Gtk.ComboBoxText()
        for match_id, label in self.MATCHES:
            self.match.append(match_id, label)
        self.match.set_active_id('word')
        self.all_languages = Gtk.ToggleButton(label='All Languages')
        self.all_languages.set_tooltip_text('List what is found in every lexicon at once')
        self.count = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, xalign=0)
        self.count.get_style_context().add_class('dim-label')
        # The controls wrap onto more lines rather than keep the lexicons
        # pane from being made narrow (hidden, the bar is as wide as ever).
        controls = WrappingRow([self.entry, self.field, self.match,
                                self.all_languages, self.count])

        # what is found in every lexicon: language, form, gloss
        self.found = Gtk.ListStore(str, str, str)
        self.found_rows = []     # the (lexicon widget, store row reference) of each
        found_view = Gtk.TreeView(model=self.found)
        for i, title in enumerate(['Language', 'Form', 'Gloss']):
            column = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i)
            column.set_resizable(True)
            found_view.append_column(column)
        found_view.connect('row-activated', self._show_found)
        found_view.get_selection().connect('changed', self._on_found_selected)
        if form_actions:   # its rows are (language, form, gloss): a form's key
            form_actions.attach(found_view, lambda model, row: tuple(model[row][:3]))
        self.found_view = found_view
        self.found_pane = Gtk.ScrolledWindow(min_content_height=150, max_content_height=250,
                                             propagate_natural_height=True)
        self.found_pane.add(found_view)
        found_view.show()                    # show_all skips the pane: it is
        self.found_pane.set_no_show_all(True)   # shown with All Languages

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.pack_start(controls, False, False, 0)
        box.pack_start(self.found_pane, True, True, 0)
        self.add(box)
        self.connect_entry(self.entry)   # Escape in the entry closes the bar
        # 'changed', not 'search-changed' (which waits), to filter at once
        self.entry.connect('changed', lambda _: self.apply())
        self.field.connect('changed', lambda _: self.apply())
        self.match.connect('changed', lambda _: self.apply())
        self.all_languages.connect('toggled', lambda _: self.apply())
        self.connect('notify::search-mode-enabled', self._on_search_mode)
        lexicons_widget.connect('switch-page',
                                lambda *_: GLib.idle_add(self.update_count))

    def open(self, text=None, field=None, all_languages=None):
        """Open the bar (with text to find in field, if given)."""
        self.set_search_mode(True)
        if field is not None:
            self.field.set_active_id(field)
        if all_languages is not None:
            self.all_languages.set_active(all_languages)
        if text is not None:
            self.entry.set_text(text)
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def apply(self):
        self.lexicons_widget.set_filter(self.entry.get_text(),
                                        self.field.get_active_id(),
                                        self.match.get_active_id())
        self._list_found()
        self.update_count()

    def _list_found(self):
        self.found.clear()
        self.found_rows = []
        shown = self.all_languages.get_active() and bool(self.entry.get_text().strip())
        if shown:
            for page in self.lexicons_widget:
                for row, form, gloss in page.matching_entries():
                    self.found.append([page.language, form, gloss])
                    self.found_rows.append(
                        (page, Gtk.TreeRowReference.new(page.store, page.store.get_path(row))))
        self.found_pane.set_visible(shown)

    def _on_found_selected(self, selection):
        model, row = selection.get_selected()
        if row is not None:
            self._show_found(None, model.get_path(row), None, grab=False)

    def _show_found(self, _view, path, _column, grab=True):
        """Show an entry found in its lexicon: its tab, selected."""
        page, reference = self.found_rows[path.get_indices()[0]]
        if not reference.valid():
            return
        self.lexicons_widget.set_current_page(self.lexicons_widget.page_num(page))
        view_path = page.view_path(page.store.get_iter(reference.get_path()))
        if view_path is not None:
            page.view.set_cursor(view_path)
            page.view.scroll_to_cell(view_path, None, True, 0.5, 0)
            if grab:
                page.view.grab_focus()

    def update_count(self):
        page = self.lexicons_widget.get_nth_page(self.lexicons_widget.get_current_page())
        if page is None or not self.entry.get_text().strip():
            self.count.set_text('')
        elif self.all_languages.get_active():
            languages = len({language for language, _, _ in self.found})
            self.count.set_text(f'{plural(len(self.found), "entry", "entries")} '
                                f'in {plural(languages, "language")}')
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


# A sort compare function that uses natural sorting. We need to pass
# the model that actually allows sorting in case we have a sort model
# wrapping a filtered model.
def natural_compare(model, row1, row2, outer_model):
    sort_column, _ = outer_model.get_sort_column_id()
    value1 = natural_sort_key(model.get_value(row1, sort_column))
    value2 = natural_sort_key(model.get_value(row2, sort_column))
    return (value1 > value2) - (value1 < value2)

def closes_inside(expander):
    """Closing expander closes the expanders inside it, so they are closed
    when it opens again; an open sheet inside a closed expander would keep
    asking for room, a gap under the expander (see ExpandableSheet)."""
    def inside(widget):
        for child in widget.get_children() if isinstance(widget, Gtk.Container) else ():
            if isinstance(child, Gtk.Expander):
                yield child
            yield from inside(child)

    def on_expanded(widget, _spec):
        if not widget.get_expanded():
            for inner in inside(widget):
                inner.set_expanded(False)
    expander.connect('notify::expanded', on_expanded)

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
        return self.sheet.scroll_to_row_matching(predicate)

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

    def setup_duplicate_rows(self):
        """Duplicate Row: a button (next to Add), an item in the right-click
        menu, and Ctrl-D (Cmd-D). The copy's id (the first column) is
        numbered after the original's (see Sheet.duplicate_row)."""
        self.sheet.duplicate = lambda path: self.sheet.duplicate_row(path, id_column=0)
        self.row_actions = [('Duplicate row', self.sheet.duplicate)]
        duplicate_button = make_clickable_button(
            'Duplicate Row', lambda _: self.sheet.duplicate_selected_row())
        self.sheet.buttons_box.add(duplicate_button)
        self.sheet.buttons_box.reorder_child(duplicate_button, 1)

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

# How often the last run's cognate sets used a part of a table, shown as
# the web interface shows it: on a red ground if no reflex in the sets used
# it, a light red one if a single reflex did. Each comma-separated
# constituent of a cell counts apart. The counts themselves are shown after
# each constituent (small and grey) only if asked for (Show counts): they
# are noise when you read or edit the table.
USED_NEVER = '#f2b8b5'
USED_ONCE = '#fbe3e1'


def used_markup(text, count, counts=False):
    """Markup for text used by count reflexes in the sets (None: not known),
    with the count of text used more than once after it if counts."""
    text = GLib.markup_escape_text(text)
    if count is None:
        return text
    if count == 0:
        return f'<span background="{USED_NEVER}" foreground="#1f1f1f">{text}</span>'
    if count == 1:
        return f'<span background="{USED_ONCE}" foreground="#1f1f1f">{text}</span>'
    if not counts:
        return text
    return f'{text}<span size="smaller" foreground="#767676" rise="-1500"> {count}</span>'

def constituents_markup(text, count_of, counts=False):
    """used_markup for each comma-separated constituent of text."""
    return ', '.join(used_markup(part, count_of(part), counts)
                     for part in (p.strip() for p in text.split(',')))


def set_context_tooltip(sheet):
    """Explain the notation of contexts on the Context column's header."""
    for column in sheet.view.get_columns():
        if column.get_title() == 'Context':
            column.get_button().set_tooltip_markup(CONTEXT_TOOLTIP)

def with_column_copied(names, rows, lead, source, target):
    """(names, rows) of a sheet whose columns are lead others then a
    language's each (names), once target's column is a copy of source's:
    a new one after source's, if target has none. rows: lists of a row's
    values, the language columns' and those after them."""
    if target in names:
        i, j = lead + names.index(source), lead + names.index(target)
        return list(names), [row[:j] + [row[i]] + row[j + 1:] for row in rows]
    at = lead + names.index(source) + 1
    return (names[:at - lead] + [target] + names[at - lead:],
            [row[:at] + [row[at - 1]] + row[at:] for row in rows])


class CorrespondenceSheet(ExpandableSheet, DisableableRowsMixin):
    def __init__(self, table, status_bar, rows=None):
        """The correspondences of table, or rows (lists of a row's values,
        whether it is enabled last) under table's columns."""
        store = Gtk.ListStore(*([str, str, str, str] +
                                len(table.daughter_languages) * [str]
                                + [bool]))
        for row in (rows if rows is not None else
                    (c.as_row(table.daughter_languages) + [True] for c in table.correspondences)):
            store.append(row)
        self.names = table.daughter_languages
        super().__init__(table.correspondence_header_row(),
                         store,
                         'Correspondences',
                         lambda: status_bar.add_dirty('correspondences'))

        self.setup_disableable_rows(self.sheet, store.get_n_columns() - 1)
        set_context_tooltip(self.sheet)
        self.setup_duplicate_rows()
        # a language's column header: right-click to duplicate the column
        self._header_menu = None
        for language, column in zip(self.names, self.sheet.view.get_columns()[4:]):
            column.get_button().connect('button-press-event', self._on_header_press, language)
            column.get_button().set_tooltip_text('Right-click to duplicate the column')

        # how often the last run's sets used each row and variant (set_usage)
        self.uses, self.usage_norm = None, None
        # whether to colour, and show counts: as last chosen in the View menu
        self.show_colours, self.show_counts = CorrespondenceSheet.colours, CorrespondenceSheet.counts
        self.on_display = lambda colours, counts: None   # e.g. the sound classes follow

    # After a run the table shows, as the web interface does, what the sets
    # used (see used_markup): each variant in a cell, and on its ID each row.
    # Rows and variants are looked up by their ID and text, so what was
    # edited or added since the run is simply not coloured.
    USED_NEVER, USED_ONCE = USED_NEVER, USED_ONCE

    def set_usage(self, uses, norm):
        """uses: (id,) -> how many reflexes in the sets used the row, and
        (id, language, variant) -> how many used that variant; norm: how the
        table's text is normalized (see normalizer). None: no colours."""
        self.uses, self.usage_norm = uses, norm
        self.sheet.view.queue_draw()

    colours, counts = False, False   # the View menu's choice (off at first), for the sheets made later

    def set_display(self, colours, counts):
        """Colour the table by the last run's use of it, or not, and show the
        counts, or not (View > Colour Tables by Last Run, Show Usage Counts)."""
        self.show_colours, self.show_counts = colours, counts
        self.sheet.view.queue_draw()
        self.on_display(colours, counts)

    _used_markup = staticmethod(used_markup)

    def _language_at(self, col_index):
        offset = col_index - 4   # ID, Context, Slot, * come first
        return self.names[offset] if 0 <= offset < len(self.names) else None

    def _style_row(self, column, cell, model, iter_, col_index):
        DisableableRowsMixin._style_row(self, column, cell, model, iter_, col_index)
        if self.uses is None or not self.show_colours or not model.get_value(iter_, self.enabled_index):
            return
        row_id = self.usage_norm(model.get_value(iter_, 0) or '')
        language = self._language_at(col_index)
        if col_index == 0:
            cell.set_property('markup', self._used_markup(model.get_value(iter_, 0) or '',
                                                          self.uses.get((row_id,)), self.show_counts))
        elif language is not None:
            text = model.get_value(iter_, col_index) or ''
            if text.strip():
                cell.set_property('markup', constituents_markup(
                    text, lambda variant: self.uses.get((row_id, language, self.usage_norm(variant))),
                    self.show_counts))

    def fill(self, table, serialize=False, norm=None):
        for row in self.store:
            if serialize or row[self.enabled_index]:
                table.add_correspondence(
                    RE.Correspondence.from_row(normalized_row(row, norm), self.names))

    def scroll_to_correspondence(self, correspondence):
        return self.scroll_to_row_matching(lambda row: (row[0] == correspondence.id))

    def header_menu(self, language):
        """The menu language's column header pops up on a right-click."""
        menu = Gtk.Menu()
        item = Gtk.MenuItem(label='Duplicate Column…')
        item.connect('activate', lambda _item: self.duplicate_column(language))
        menu.append(item)
        menu.show_all()
        self._header_menu = menu    # kept, as a menu dropped is gone before it is used
        return menu

    def _on_header_press(self, _button, event, language):
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 3:
            return False
        self.header_menu(language).popup_at_pointer(event)
        return True

    def duplicate_column(self, language):
        """Ask the window to duplicate language's column (see REWindow.duplicate_column)."""
        window = self.get_toplevel()
        if hasattr(window, 'duplicate_column'):
            window.duplicate_column(source=language, sheet=self)

class RuleSheet(ExpandableSheet, DisableableRowsMixin):
    def __init__(self, table, status_bar):
        store = Gtk.ListStore(*([str, str, str, str, str, str, bool]))
        for rule in table.rules:
            store.append(rule.as_row() + [True])
        super().__init__(table.rule_header_row(),
                         store, 'Rules', lambda: status_bar.add_dirty('rules'))
        self.setup_disableable_rows(self.sheet, store.get_n_columns() - 1)
        set_context_tooltip(self.sheet)
        self.setup_duplicate_rows()

    def fill(self, table, serialize=False, norm=None):
        for row in self.store:
            if row[self.enabled_index] or serialize:
                table.add_rule(RE.Rule.from_row(normalized_row(row, norm)))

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
        # after a run, each member coloured by how often its rows were used
        self.uses, self.usage_norm = None, None
        self.show_colours, self.show_counts = True, False
        column = self.sheet.view.get_columns()[1]
        column.set_cell_data_func(column.get_cells()[0], self._render_members)

    def set_usage(self, uses, norm):
        """uses: proto-segment -> how many reflexes in the sets used the rows
        for it (as the web interface counts a class's members); None: no
        colours."""
        self.uses, self.usage_norm = uses, norm
        self.sheet.view.queue_draw()

    def set_display(self, colours, counts):
        """As the table of correspondences: colour the members, show counts."""
        self.show_colours, self.show_counts = colours, counts
        self.sheet.view.queue_draw()

    def _render_members(self, column, cell, model, row, data=None):
        text = model[row][1] or ''
        if self.uses is None or not self.show_colours or not text.strip():
            cell.set_property('text', text)
            return
        cell.set_property('markup', constituents_markup(
            text, lambda member: self.uses.get(self.usage_norm(member), 0), self.show_counts))

    def sound_classes(self):
        return {row[0]: [x.strip() for x in row[1].split(',')]
                for row in self.store}

# given a quirks object, construct a widget that allows users to
# specify exceptions.
class QuirksSheet(ExpandableSheet, DisableableRowsMixin):
    def __init__(self, table, status_bar):
        store = Gtk.ListStore(*([str] * len(table.quirks_header_row()) + [bool]))
        for quirk in table.quirks.values():
            store.append(quirk.as_row() + [True])
        super().__init__(table.quirks_header_row(),
                         store, 'Exceptions', lambda: status_bar.add_dirty('exceptions'))
        self.setup_disableable_rows(self.sheet, store.get_n_columns() - 1)

    def fill(self, table, serialize=False, norm=None):
        for row in self.store:
            if serialize or row[self.enabled_index]:
                table.add_quirk(RE.Quirk.from_row(normalized_row(row, norm)))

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

# The table's morphology (see morphology.py and doc/morphology.org): its
# slots (SlotGrid), in the order they come, with how often each occurs,
# the levels above the word that keep it, at which families are made, and
# its form (ROOT's shape); the morph canon made from them; and the morphs.
# It is saved with the table, as its <morphology> section. With no slots
# the table has none.
class MorphSheet(ExpandableSheet, DisableableRowsMixin):
    HEADER = ['ID', 'Slot', 'Function', '*', 'Opaque']
    OPAQUE = 4          # the Opaque column: 'yes' where ticked, shown as a box

    def __init__(self, morph, languages, status_bar, rows=None):
        """The morphs of morph, or rows (lists of a row's values, whether
        it is enabled last) under languages."""
        morphs = morph.morphs if morph is not None else []
        # a language a morph lists reflexes for, but no correspondence does
        others = [language for m in morphs for language in m.reflexes if language not in languages]
        self.names = list(languages) + list(dict.fromkeys(others))
        store = Gtk.ListStore(*([str] * (len(self.HEADER) + len(self.names)) + [bool]))
        for m in morphs:
            store.append([m.id, m.slot, m.function, m.proto, 'yes' if m.opaque else '']
                         + [', '.join(m.reflexes.get(language, [])) for language in self.names]
                         + [True])
        for row in rows or ():
            store.append(row)
        super().__init__(self.HEADER + self.names, store, 'Morphs',
                         lambda: status_bar.add_dirty('morphology'))
        self._dirty = lambda: status_bar.add_dirty('morphology')
        # the slot: one of the slot grid's (see set_slots), chosen from a list
        self.slot_model = Gtk.ListStore(str)
        column = self.sheet.view.get_columns()[1]
        column.clear()
        slot = Gtk.CellRendererCombo(model=self.slot_model, text_column=0, has_entry=False,
                                     editable=True)
        slot.connect('edited', self._set_slot)
        column.pack_start(slot, True)
        column.add_attribute(slot, 'text', 1)
        self.setup_disableable_rows(self.sheet, store.get_n_columns() - 1)
        self.setup_duplicate_rows()
        # Opaque: a box, ticked where the cell says yes
        column = self.sheet.view.get_columns()[self.OPAQUE]
        column.clear()
        box = Gtk.CellRendererToggle(activatable=True)
        box.connect('toggled', self._toggle_opaque)
        column.pack_start(box, False)
        column.set_cell_data_func(box, self._opaque_cell)
        tips = {'Slot': 'The slot of the morph canon the morph goes in',
                '*': 'The proto-form of the morph; none for an innovation',
                'Opaque': 'Ticked: the contexts of the sounds next to the morph see only its '
                          'whole proto-form, as when analogy levelled the stem before it. '
                          'Unticked: they see the segment at its edge, as sound change sees '
                          'through a morph boundary'}
        for column in self.sheet.view.get_columns():
            if column.get_title() in tips:
                column.get_button().set_tooltip_text(tips[column.get_title()])
            elif column.get_title() in self.names:
                column.get_button().set_tooltip_text(
                    'Listed reflexes, where they are not regular (comma-separated): '
                    'matched whole wherever the slot canon can place the morph')

    def _opaque_cell(self, column, cell, model, iter_, data=None):
        cell.set_property('active', model.get_value(iter_, self.OPAQUE) == 'yes')
        enabled = model.get_value(iter_, self.enabled_index)
        cell.set_property('cell-background', None if enabled else '#f6f6f6')

    def _toggle_opaque(self, cell, path):
        self.store[path][self.OPAQUE] = '' if self.store[path][self.OPAQUE] == 'yes' else 'yes'
        self._dirty()

    def _set_slot(self, cell, path, slot):
        if self.store[path][1] != slot:
            self.store[path][1] = slot
            self._dirty()

    def set_slots(self, names):
        """The slots a morph may be put in."""
        if [row[0] for row in self.slot_model] != list(names):
            self.slot_model.clear()
            for name in names:
                self.slot_model.append([name])

    def rename_slot(self, old, new):
        """The morphs in the slot old are in new."""
        for row in self.store:
            if row[1] == old:
                row[1] = new

    def morphs(self, serialize=False, norm=None):
        norm = norm or (lambda text: text)
        found = []
        for row in self.store:
            if not (serialize or row[self.enabled_index]):
                continue
            values = [(row[i] or '').strip() for i in range(self.enabled_index)]
            if not any(values):     # a row added and left blank
                continue
            mid, slot, function, proto, opaque = values[:len(self.HEADER)]
            if not slot:
                raise ValueError(f'The morph {mid or "*" + proto} has no slot.')
            reflexes = {language: [norm(x.strip()) for x in cell.split(',') if x.strip()]
                        for language, cell in zip(self.names, values[len(self.HEADER):]) if cell}
            found.append(morphology.Morph(mid, slot, function, norm(proto), reflexes,
                                          opaque=opaque == 'yes'))
        return found


class MorphologyWidget(Gtk.Expander):
    """The table's morphology: its slots (SlotGrid), then its morphs."""
    def __init__(self, morph, languages, status_bar):
        super().__init__(label='Morphology')
        closes_inside(self)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add(box)
        self.slot_grid = SlotGrid(morph, lambda: status_bar.add_dirty('morphology'))
        self.morph_sheet = MorphSheet(morph, languages, status_bar)
        self.morph_sheet.set_slots(self.slot_grid.slot_names())
        self.slot_grid.on_slots_changed = self.morph_sheet.set_slots
        self.slot_grid.on_rename = self.morph_sheet.rename_slot
        # the slots, in their own expander as the table's other parts are
        self.slot_canon = Gtk.Expander(label='Slot Canon')
        self.slot_canon.add(self.slot_grid)
        box.add(self.slot_canon)
        box.add(self.morph_sheet)

    def morphology(self, serialize=False, norm=None):
        """The morphology of the sheets, or None if it has no slots; a
        ValueError says what cannot be read."""
        return self.slot_grid.morphology(self.morph_sheet.morphs(serialize, norm))

    def copy_column(self, source, target, status_bar):
        """Make target's listed reflexes of each morph a copy of source's
        (see with_column_copied); rows disabled stay so."""
        old = self.morph_sheet
        if source not in old.names:
            return
        names, rows = with_column_copied(old.names, [list(row) for row in old.store],
                                         len(MorphSheet.HEADER), source, target)
        new = MorphSheet(None, names, status_bar, rows)
        new.set_expanded(old.get_expanded())
        new.set_slots(self.slot_grid.slot_names())
        self.slot_grid.on_slots_changed = new.set_slots
        self.slot_grid.on_rename = new.rename_slot
        box = old.get_parent()
        box.remove(old)
        box.add(new)
        new.show_all()
        self.morph_sheet = new


class ParameterWidget(Gtk.Box):
    def __init__(self, parameters, status_bar):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.correspondence_sheet = CorrespondenceSheet(parameters.table, status_bar)
        self.rule_sheet = RuleSheet(parameters.table, status_bar)
        self.canon_widget = SyllableCanonWidget(parameters.syllable_canon, status_bar)
        # the sound classes show counts when the correspondences do
        classes = self.canon_widget.sound_class_widget
        self.correspondence_sheet.on_display = classes.set_display
        classes.set_display(self.correspondence_sheet.show_colours, self.correspondence_sheet.show_counts)
        self.quirks_sheet = QuirksSheet(parameters.table, status_bar)
        self.proto_language_name = parameters.proto_language_name
        self.mels = parameters.mels
        self.fuzzy = parameters.fuzzy
        self.morphology_widget = MorphologyWidget(getattr(parameters, 'morphology', None),
                                                  self.correspondence_sheet.names, status_bar)
        self.add(self.canon_widget)
        self.add(self.correspondence_sheet)
        self.add(self.rule_sheet)
        self.add(self.quirks_sheet)
        self.add(self.morphology_widget)

    def parameters(self, serialize=False):
        """The parameters of the tables, with what was typed in them
        normalized as the file is read (see normalizer)."""
        canon = self.canon_widget.syllable_canon()
        norm = normalizer(canon.context_match_type)
        names = self.correspondence_sheet.names
        table = RE.TableOfCorrespondences(names)
        self.correspondence_sheet.fill(table, serialize=serialize, norm=norm)
        self.rule_sheet.fill(table, serialize=serialize, norm=norm)
        self.quirks_sheet.fill(table, serialize=serialize, norm=norm)
        return RE.Parameters(
            table,
            canon,
            self.proto_language_name,
            self.mels,
            self.fuzzy,
            self.morphology_widget.morphology(serialize=serialize, norm=norm))

    def show_usage(self, parameters, toc_usage, columns=None):
        """Colour the correspondences by how often the cognate sets of a run
        with parameters (this table as the run had it) used them; toc_usage
        is the run's statistics.toc_usage (see RE.tally_set_usage). The
        reflexes of a language read with another's column (columns:
        {language: the language whose column it read}) count for that
        column."""
        columns = columns or {}
        usage = (toc_usage or {}).get(self.proto_language_name)
        classes = self.canon_widget.sound_class_widget
        if parameters is None or usage is None:
            self.correspondence_sheet.set_usage(None, None)
            classes.set_usage(None, None)
            return
        uses = {}
        by_proto = collections.Counter()   # a class member's count: its rows'
        for c in parameters.table.correspondences:
            uses[(c.id,)] = usage['rows'][c.id]
            by_proto[c.proto_form] += usage['rows'][c.id]
            for language, variants in c.daughter_forms.items():
                shown = columns.get(language, language)
                for index, variant in enumerate(variants or ()):
                    if variant:
                        key = (c.id, shown, variant)
                        uses[key] = uses.get(key, 0) + usage['segs'][(c.id, language, index)]
        norm = normalizer(self.canon_widget.syllable_canon().context_match_type)
        self.correspondence_sheet.set_usage(uses, norm)
        classes.set_usage(dict(by_proto), norm)

    def replace_rows(self, kind, table):
        """Replace the rows of the correspondences, rules or exceptions
        (kind) with those of table (all enabled); returns how many."""
        sheet, rows = {
            'correspondences': (self.correspondence_sheet,
                                [c.as_row(table.daughter_languages) for c in table.correspondences]),
            'rules': (self.rule_sheet, [rule.as_row() for rule in table.rules]),
            'exceptions': (self.quirks_sheet, [quirk.as_row() for quirk in table.quirks.values()]),
        }[kind]
        sheet.store.clear()
        for row in rows:
            sheet.store.append(row + [True])
        return len(rows)

    def scroll_to(self, obj):
        if isinstance(obj, morphology.Listed):         # an ending's listed reflexes: its morph
            self.morphology_widget.set_expanded(True)
            self.morphology_widget.morph_sheet.scroll_to_row_matching(     # (an allomorph's row)
                lambda row: row[0] == obj.morph.id and row[3] == obj.morph.proto)
        elif isinstance(obj, RE.Correspondence):
            self.correspondence_sheet.scroll_to_correspondence(obj)
        elif isinstance(obj, RE.Rule):
            self.rule_sheet.scroll_to_rule(obj)

    def scroll_to_row_id(self, row_id):
        """Show the correspondence row_id, or else the morph."""
        if not self.correspondence_sheet.scroll_to_row_matching(lambda row: row[0] == row_id):
            self.morphology_widget.set_expanded(True)
            self.morphology_widget.morph_sheet.scroll_to_row_matching(
                lambda row: row[0] == row_id)

    def has_daughter_language(self, language):
        return language in self.correspondence_sheet.names

    def copy_column(self, source, target, status_bar):
        """Make target's column of the correspondences a copy of source's,
        a new one after it if target has none, and give target source's
        rules and listed morph reflexes, as proto_tables.copy_columns
        does; rows disabled stay so."""
        old = self.correspondence_sheet
        names, rows = with_column_copied(old.names, [list(row) for row in old.store], 4,
                                         source, target)
        new = CorrespondenceSheet(RE.TableOfCorrespondences(names), status_bar, rows)
        new.set_expanded(old.get_expanded())
        new.on_display = old.on_display
        position = self.get_children().index(old)
        self.remove(old)
        self.add(new)
        self.reorder_child(new, position)
        new.show_all()
        self.correspondence_sheet = new
        rules = self.rule_sheet.store
        for row in list(rules):
            languages = [x.strip() for x in (row[4] or '').split(',') if x.strip()]
            copied = proto_tables.copied_languages(languages, {target: source})
            if copied == languages:
                continue
            if copied:
                row[4] = ', '.join(copied)
            else:                   # it was target's alone
                rules.remove(row.iter)
        self.morphology_widget.copy_column(source, target, status_bar)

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

    def show_usage(self, parameter_tree, toc_usage, columns=None):
        """Colour each table by what a run with parameter_tree used (see
        ParameterWidget.show_usage)."""
        for parameter_widget in self:
            parameter_widget.show_usage(parameter_tree.get(parameter_widget.proto_language_name),
                                        toc_usage, columns)

    def scroll_to(self, language, obj):
        for i in range(self.get_n_pages()):
            widget = self.get_nth_page(i)
            if widget.proto_language_name == language:
                self.set_current_page(i)
                widget.scroll_to(obj)
                break

    def scroll_to_row_id(self, language, row_id):
        """Show the row row_id of the table that has the daughter language."""
        for i in range(self.get_n_pages()):
            widget = self.get_nth_page(i)
            if widget.has_daughter_language(language):
                self.set_current_page(i)
                widget.scroll_to_row_id(row_id)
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

class LogWidget(Pane):
    def __init__(self):
        super().__init__(vexpand=True, hexpand=True)
        text_view = Gtk.TextView()
        self.add(text_view)
        self.log_buffer = WrappedTextBuffer(text_view.get_buffer())

    def get_buffer(self):
        return self.log_buffer

class More:
    """What a row of the Isolates pane that shows more of an isolate's
    reconstructions (or a word's readings) does: first(n) makes the first
    n of total (None if not counted), shown of them shown, under mels."""
    def __init__(self, first, total, shown, mels=None):
        self.first, self.total, self.shown, self.mels = first, total, shown, mels

    def left(self):
        return None if self.total is None else self.total - self.shown


class IsolatesWidget(Gtk.Box):
    # Columns: language, form, gloss, the isolate form itself (object),
    # which the rows of its reconstructions carry too, and, of the row
    # that shows more of them when clicked, what it shows (More).
    SHOWN = 11      # the reconstructions shown of an isolate at first
    MORE = 10       # shown more by a click on its Show more row
    def __init__(self, form_actions=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = Pane(vexpand=True)
        self.store = Gtk.TreeStore(str, str, str, object, object)

        view = Gtk.TreeView.new_with_model(self.store)
        self.view = view

        view.set_search_equal_func(all_columns_search_func, None)
        view.set_search_column(0)

        for i, column_title in enumerate(['Language', 'Form', 'Gloss']):
            cell = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_sort_column_id(i)
            column.set_resizable(True)
            view.append_column(column)
        column = view.get_column(0)
        column.clear_attributes(column.get_cells()[0])
        column.set_cell_data_func(column.get_cells()[0], self._first_cell)
        view.connect('button-press-event', self._on_press)
        view.connect('row-activated', lambda _view, path, _column: self.show_more(path))
        self.window.add(view)
        self.add(self.window)
        if form_actions:
            form_actions.attach(view, object_row_key(3))

    def _first_cell(self, _column, cell, model, iter_, _data=None):
        text, more = model.get_value(iter_, 0), model.get_value(iter_, 4)
        if more is None:
            cell.set_property('text', text)
            return
        if isinstance(more, str):       # a heading's markup (FormReconstructions)
            cell.set_property('markup', more)
            return
        link, _, rest = text.partition('  ')
        cell.set_property('markup', link_markup(link, link_color(self.view))
                          + ('  ' + dim_markup(rest) if rest else ''))

    def _on_press(self, view, event):
        """A click on a Show more row shows more."""
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        found = view.get_path_at_pos(int(event.x), int(event.y))
        return found is not None and self.show_more(found[0])

    def populate(self, isolates):
        # filled while the view does not show it, as a view costs every row
        # added to its model (see show_filled)
        self.view.set_model(None)
        self.store.clear()
        rows = TreeRows(self.store)
        for (form, recons) in isolates.items():
            assert isinstance(form, (RE.ModernForm, RE.AlternateForm))
            row = rows.append(parent=None, row=[form.language,
                                                      '‡' + form.glyphs if isinstance(form, RE.QuirkyForm)
                                                      else form.glyphs,
                                                      form.gloss,
                                                      form])
            self._fill(rows, row, recons, form)
        rows.put_in()
        self.view.set_model(self.store)

    def _fill(self, rows, parent, recons, isolate):
        """The rows of isolate's reconstructions (extract_isolates') under
        parent."""
        if isinstance(recons, wordwise.PhraseReadings):
            # a phrase's readings word by word, every combination of a
            # reading of each word one of it: too many to list (tang
            # Xkoleː lase nio has 85 million)
            mels = '; '.join(map(mel_text, recons.mels))
            for text, readings, count in recons.words:
                word_row = rows.append(
                    parent=parent,
                    row=[f'{text}   {count:,} reading{"s" if count != 1 else ""}', '', '',
                         isolate])
                self._show(rows, word_row, readings, isolate, mels)
        else:
            self._show(rows, parent, recons, isolate)

    def _show(self, rows, parent, reconstructions, isolate, mels=None):
        """The first SHOWN of reconstructions (extract_isolates': the rest
        made when asked, see RE.Reconstructions) under parent, then a row
        that shows more."""
        shown = reconstructions[:self.SHOWN]
        for recon in shown:
            self._store_row(rows, parent, recon, isolate, mels)
        more = More(getattr(reconstructions, 'first', lambda n: reconstructions[:n]),
                    getattr(reconstructions, 'total', len(reconstructions)), len(shown), mels)
        self._more_row(rows, parent, isolate, more, len(reconstructions) > len(shown))

    def _more_row(self, rows, parent, isolate, more, any_more):
        """The row under parent that shows MORE more when clicked, if there
        are any more: 'Show 10 more  (74 not shown)'."""
        if not any_more:
            return
        left = more.left()
        n = self.MORE if left is None else min(self.MORE, left)
        label = f'Show {n} more' + (f'  ({left:,} not shown)' if left is not None and left > n
                                    else '')
        rows.append(parent=parent, row=[label, '', '', isolate, more])

    def show_more(self, path):
        """Show MORE more under the Show more row at path, if it is one."""
        iter_ = self.store.get_iter(path)
        more = self.store.get_value(iter_, 4)
        if not isinstance(more, More):
            return False
        parent, isolate = self.store.iter_parent(iter_), self.store.get_value(iter_, 3)
        made = more.first(more.shown + self.MORE + 1)    # (one more: whether any are left)
        added = made[more.shown:more.shown + self.MORE]
        self.store.remove(iter_)
        rows = StoreRows(self.store)
        for recon in added:
            self._store_row(rows, parent, recon, isolate, more.mels)
        shown = More(more.first, more.total, more.shown + len(added), more.mels)
        self._more_row(rows, parent, isolate, shown, len(made) > shown.shown)
        return True

    def let_go(self):
        """Let go of what the Show more rows would make (the singletons of
        the isolates, which the run that made them no longer keeps), as
        another run starts: they say how many more there are, and show
        none."""
        def plain(model, _path, iter_):
            more = model.get_value(iter_, 4)
            if more is not None:
                left = more.left()
                model.set(iter_, {0: f'… {left:,} more' if left is not None else '…', 4: None})
            return False
        self.store.foreach(plain)

    @staticmethod
    def _store_row(rows, parent, form, isolate, mels=None):
        if isinstance(form, RE.ProtoForm):
            row = rows.append(
                parent=parent,
                row=[f'{form}   {mels if mels is not None else mel_text(form.mel)}', '', '',
                     isolate])
            for supporting_form in form.supporting_forms:
                IsolatesWidget._store_row(rows, row, supporting_form, isolate)
        elif isinstance(form, RE.Stage0Form):
            row = rows.append(parent=parent,
                                    row=[str(form), '', '', isolate])
            ids = None
            for (stage, rules_applied) in form.history:
                if ids:
                    rows.append(parent=row,
                                      row=["> *" + stage,
                                           f"{ids}",
                                           "",
                                           isolate])
                ids = ",".join([rule.id for rule in rules_applied])
            rows.append(parent=row,
                              row=["> " + str(form.modern),
                                   f"{ids}",
                                   "",
                                   isolate])

def reconstruction_count(recons):
    """How many reconstructions extract_isolates' recons are, or None if
    not counted: a phrase's word by word are not (its words' counts
    multiplied are more, if a fuzzied form's are what is left of them
    without the form's: see wordwise.WordReadings.without)."""
    if isinstance(recons, wordwise.PhraseReadings):
        return None
    return getattr(recons, 'total', len(recons))

class FormReconstructions(IsolatesWidget):
    """Every reconstruction of a form, parsed alone (found:
    RE.reconstructions_alone's), as the Isolates pane shows an isolate's,
    with Show more rows: Show all reconstructions of this form. A form
    fuzzying changes (or with an exception) has those it gives as written,
    then those the fuzzied form adds, under a heading each."""
    def __init__(self, found):
        super().__init__()
        self.view.set_headers_visible(False)
        self.window.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.window.set_propagate_natural_height(True)
        self.window.set_max_content_height(340)
        headed = len(found) > 1 or not isinstance(found[0][0], RE.ModernForm)
        rows = TreeRows(self.store)
        for key, recons in found:
            parent = None
            if headed:
                text, markup = self.heading(key, reconstruction_count(recons))
                parent = rows.append(row=[text, '', '', key, markup])
            self._fill(rows, parent, recons, key)
        rows.put_in()
        if headed:      # the headings open once shown: rows expanded before, or as the
            # view is mapped, it is measured without, and its popover stays that small
            self.view.connect('map', lambda _view: GLib.idle_add(self._open_headings))

    def _open_headings(self):
        for row in self.store:
            self.view.expand_row(row.path, False)

    @staticmethod
    def heading(key, count):
        """(text, markup) of the heading of key's reconstructions: 'As
        written, tu  1', 'Fuzzied to ti  2 more'."""
        if isinstance(key, RE.FuzzyForm):
            words, glyphs, more = 'Fuzzied to', key.glyphs, ' more'
        elif isinstance(key, RE.QuirkyForm):
            words, glyphs, more = 'By its exception,', '‡' + key.glyphs, ''
        else:
            words, glyphs, more = 'As written,', key.glyphs, ''
        n = '' if count is None else f'{count:,}{more}'
        return (f'{words} {glyphs}  {n}',
                f'{words} <b>{GLib.markup_escape_text(glyphs)}</b>  {dim_markup(n)}')

def form_reconstructions_popover(relative_to, form, found):
    """A popover of every reconstruction of form, parsed alone (found:
    RE.reconstructions_alone's), under a head: 'tag ⁴keː ‘rib’: 9
    reconstructions'. Destroyed when closed, letting go of them."""
    popover = Gtk.Popover.new(relative_to)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
    box.set_border_width(12)
    counts = [reconstruction_count(recons) for _, recons in found]
    name = (f'<b>{GLib.markup_escape_text(f"{form.language} {form.glyphs}")}</b>'
            + (f' ‘{GLib.markup_escape_text(form.gloss)}’' if form.gloss else ''))
    if not found:
        head = f'{name}: the tables give it no reconstruction'
    else:
        head = name if None in counts else f'{name}: {plural(sum(counts), "reconstruction")}'
    box.pack_start(wrapped_label(head), False, False, 0)
    if found:
        box.pack_start(FormReconstructions(found), True, True, 0)
    popover.add(box)
    box.show_all()
    popover.connect('closed', lambda popover: GLib.idle_add(popover.destroy))
    return popover

class FailedParsesWidget(Pane):
    """The forms with no parse. A form's segment where the parse stopped is
    red, and a row clicked (or activated) pops up why (gtk_failures)."""
    # Columns: language, form, gloss, and the form itself (object).
    def __init__(self, form_actions=None):
        super().__init__(vexpand=True, hexpand=True)
        self.store = Gtk.ListStore(str, str, str, object)
        self.form_actions = form_actions
        self.popover = None

        view = Gtk.TreeView.new_with_model(self.store)
        self.view = view

        view.set_search_equal_func(all_columns_search_func, None)
        view.set_search_column(0)

        for i, column_title in enumerate(['Language', 'Form', 'Gloss']):
            cell = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_sort_column_id(i)
            view.append_column(column)
            if i == 1:
                self.form_column, self.form_cell = column, cell
                column.set_cell_data_func(cell, self._form_cell)
        self.add(view)
        if form_actions:
            form_actions.attach(view, object_row_key(3))
        view.add_events(Gdk.EventMask.BUTTON_RELEASE_MASK)
        view.connect('button-release-event', self._on_click)
        view.connect('row-activated', lambda _view, path, _column: self.explain(path))

    @staticmethod
    def _form_cell(_column, cell, model, iter_, _data=None):
        form = model.get_value(iter_, 3)
        prefix = '‡' if isinstance(form, RE.QuirkyForm) else ''
        failure = getattr(form, 'failure_whys', None)
        cell.set_property('markup', gtk_failures.form_markup(
            RE.boundary_text(form.glyphs), failure, prefix) if failure
            else GLib.markup_escape_text(model.get_value(iter_, 1)))

    def _on_click(self, view, event):
        if (event.button != 1 or event.state & Gtk.accelerator_get_default_mod_mask()
                or event.window != view.get_bin_window()):     # (a header)
            return False
        found = view.get_path_at_pos(int(event.x), int(event.y))
        if found is not None:
            self.explain(found[0])
        return False

    def explain(self, path):
        """Pop up why the form at path has no parse, pointing at where its
        parse stopped."""
        form = self.store[path][3]
        failure = getattr(form, 'failure_whys', None)
        if failure is None or not failure.whys:
            return
        if self.popover is not None:
            self.popover.destroy()
        window = self.form_actions.window if self.form_actions else None

        def show_row(row_id):
            if window is not None:
                window.parameters_widget.scroll_to_row_id(form.language, row_id)
                window.present()

        def make_exception():
            if self.form_actions:
                self.form_actions.make_exception(form_key(form))
        text = RE.boundary_text(form.glyphs)
        parsed_as = ('' if failure.text == text
                     else gtk_failures.form_markup(failure.text, failure))
        self.popover = gtk_failures.failure_popover(self.view, form.language, failure, show_row,
                                                    make_exception, parsed_as)
        self.popover.set_pointing_to(self._segment_area(path, form, failure))
        self.popover.set_position(Gtk.PositionType.BOTTOM)
        self.popover.popup()

    def _segment_area(self, path, form, failure):
        """Where the marked segment of the form at path is drawn, in the
        view's coordinates (the form's cell if it is not marked)."""
        area = self.view.get_cell_area(path, self.form_column)
        x, y = self.view.convert_bin_window_to_widget_coords(area.x, area.y)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = x, y, area.width, area.height
        span = explain_failures.marked(failure)
        if span is None or failure.text != RE.boundary_text(form.glyphs):
            return rect
        prefix = '‡' if isinstance(form, RE.QuirkyForm) else ''
        layout = self.view.create_pango_layout(prefix + failure.text)
        start, end = (len((prefix + failure.text[:n]).encode()) for n in span)
        left = layout.index_to_pos(start).x // Pango.SCALE
        right = layout.index_to_pos(end).x // Pango.SCALE if end > start else left
        pad = self.form_cell.get_property('xpad')
        rect.x, rect.width = x + pad + left, max(right - left, 1)
        return rect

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
                cell.set_property("markup", link_markup(text, link_color(view)))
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
        self.enum = EnumerationWidget(['any'] + languages, 'any',
                                      lambda: self.apply_filter())
        view = Gtk.TreeView()
        self.view = view
        self.sorted = None
        self._show(self._new_store())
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

    def _new_store(self):
        return Gtk.TreeStore(str, int, object, object)

    def _show(self, store):
        """Show store, once it is filled (see show_filled); returns it."""
        self.store = store
        self.filter, self.sorted = show_filled(self.view, store, self._filter_func, self.sorted,
                                               {0: natural_compare})
        return store

    def populate(self, correspondence_index, rule_index, morph_index=None,
                 exception_index=None):
        store = self._new_store()
        rows = TreeRows(store)
        for (thing, forms) in itertools.chain(correspondence_index.items(),
                                              rule_index.items(),
                                              (morph_index or {}).items(),
                                              (exception_index or {}).items()):
            row = rows.append(parent=None,
                               row=[thing.brief_summary(),
                                    len(forms),
                                    None, None])
            for form in forms:
                rows.append(parent=row, row=[str(form), None, form, None])
        rows.put_in()
        self._show(store)
        self.update_visible_counts()

class TableIndexWidget(IndexWidget):
    """Each row of the table (correspondence, rule, morph, exception) with
    the sets that use it."""
    def __init__(self, on_form_clicked, languages):
        super().__init__(on_form_clicked, 'Table row', languages)

class LexiconIndexWidget(IndexWidget):
    def __init__(self, on_form_clicked, language, form_actions=None):
        super().__init__(on_form_clicked, 'Word', [])
        self.language = language
        if form_actions:
            form_actions.attach(self.view, object_row_key(3))

    def populate(self, proto_lexicon):
        store = self._new_store()
        rows = TreeRows(store)
        lexicon_index = collections.defaultdict(set)
        for form in proto_lexicon.forms:
            for support in form.attested_support:
                if support.language == self.language:
                    lexicon_index[support].add(form)
        for (attested, forms) in lexicon_index.items():
            row = rows.append(parent=None,
                               row=[str(attested),
                                    len(forms),
                                    None,
                                    attested])
            for form in forms:
                rows.append(parent=row,
                             row=[str(form), None, form, attested])
        rows.put_in()
        self._show(store)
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
    """label with the platform's modifier: Ctrl, or Command on a Mac."""
    if label and sys.platform == "darwin":
        return label.replace("<Ctrl>", "<Meta>")
    return label

# ---------------------------------------------------------------------------
# Actions on forms: one mechanism for every pane that shows forms.
#
# A pane registers a TreeView with FormActions.attach(view, row_key), where
# row_key(model, iter_) returns the (language, glyphs, gloss) of the lexicon
# form behind that row, or None for a row with no attested form (a
# reconstruction). The view then gets the same context menu on right-click,
# on the Menu key or Shift-F10, and the Ctrl-E (Cmd-E) shortcut (the main
# window's ? says so). The Form menu in the menu bar acts on the row selected
# in the form pane that last had the focus.
# ---------------------------------------------------------------------------

MAKE_EXCEPTION_LABEL = 'Make new/find existing exception'
SHOW_SETS_LABEL = 'Show sets containing this form'
SHOW_RECONSTRUCTIONS_LABEL = 'Show all reconstructions of this form'
SHOW_MEL_LABEL = 'Show the MEL of this gloss'
NEW_MEL_LABEL = 'New MEL of this gloss'
FIND_GLOSS_LABEL = 'Find this gloss in every lexicon'
FORM_ITEMS = [(MAKE_EXCEPTION_LABEL, 'shortcut'), (SHOW_SETS_LABEL, None),
              (SHOW_RECONSTRUCTIONS_LABEL, None), (FIND_GLOSS_LABEL, None),
              (SHOW_MEL_LABEL, None), (NEW_MEL_LABEL, None)]   # the form menu
FORM_SHORTCUT = accel_str('<Ctrl>e')

def shortcut(key):
    """How a person presses Ctrl-key here (⌘E on a Mac, Ctrl+E elsewhere)."""
    return ('⌘' if sys.platform == 'darwin' else 'Ctrl+') + key

FORM_HINT = (f'Right-click a form in any pane for its actions, or select it and press '
             f'{shortcut("E")} to make or find its exception.')
MAIN_HELP = (f'<b>Forms</b>: {FORM_HINT}\n\n'
             f'<b>Running</b>: Batch All Upstream ({shortcut("R")}) reconstructs the sets. '
             'The button beside it says what a run reads (its preset, MEL and fuzzy file); '
             'click it to change that, or the languages, table or tree.\n\n'
             '<b>Contexts</b>: Hover the header of a Context column for how contexts '
             'are written.\n\n'
             'F1 opens the Help.')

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

def cursor_area(view):
    """Where the cursor's row of view is drawn, in its coordinates: the
    cell of the cursor's column, if it is in one, else the whole row."""
    path, column = view.get_cursor()
    if path is None:
        model, iter_ = view.get_selection().get_selected()
        path = model.get_path(iter_)
    area = view.get_cell_area(path, column)
    rect = Gdk.Rectangle()
    rect.x, rect.y = view.convert_bin_window_to_widget_coords(area.x, area.y)
    rect.width, rect.height = (area.width if column else view.get_allocated_width()), area.height
    return rect

class FormActions:
    def __init__(self, window):
        self.window = window
        self.focused = None   # (view, row_key, sets_widget) last focused

    def attach(self, view, row_key, sets_widget=None, row_items=None):
        """Give view the shared form context menu and shortcut.

        sets_widget is the Sets pane that 'Show sets containing this form'
        filters; None means the main window's Sets pane. row_items(model,
        iter): what a row adds to the menu (see build_menu), or None."""
        view.row_items = row_items
        view.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        target = (row_key, sets_widget)
        view.connect('button-press-event', self._on_button_press, target)
        view.connect('popup-menu', self._on_popup_menu, target)
        view.connect('key-press-event', self._on_key_press, target)
        view.connect('focus-in-event', self._on_focus_in, target)

    # -- the actions ------------------------------------------------------

    def make_exception(self, key):
        """Find the exception for key, or make one, and start editing its
        Alternative cell."""
        language, glyphs, gloss = key
        self.window.present()
        if self.window.parameters_widget.ensure_quirk_for_attested(
                language, glyphs, gloss) is None:
            show_message(self.window, f'Cannot make an exception for {glyphs}.',
                         f'No proto-language in this project lists {language} '
                         f'as a daughter language.')

    def show_sets(self, key, sets_widget=None):
        """Filter a Sets pane down to the sets that contain key."""
        language, glyphs, gloss = key
        if sets_widget is None:
            sets_widget = self.window.sets_widget
            self.window.present()
        sets_widget.lang_entry.set_text(language)
        sets_widget.form_entry.set_text(glyphs)
        sets_widget.gloss_entry.set_text(gloss)

    def show_reconstructions(self, key):
        """Every reconstruction the tables as they are give the form key,
        parsed alone (RE.reconstructions_alone), in a popover at its row in
        the form pane last focused, whose menu asked for them."""
        window, (language, glyphs, gloss) = self.window, key
        tree = window.read_tables()
        if tree is None:
            return
        settings, norm = window.settings, window.lexicons_widget.norm
        form = RE.ModernForm(language, norm(glyphs) if norm else glyphs, gloss, None)
        try:
            proto_tables.borrow_columns(tree, settings.upstream,
                                        getattr(settings, 'columns', None))
            with NORMALIZE_LOCK:   # the MEL window may be matching glosses
                table = mel.compile_associated_mels(window.mels, [gloss] if gloss else [])
            with contextlib.redirect_stdout(io.StringIO()):     # (what a run says)
                found = RE.reconstructions_alone(
                    form, settings.upstream_target, settings.upstream, tree,
                    window.lexicon_languages(), table, IsolatesWidget.SHOWN + 1,
                    only_with_mel=True)     # as REgtk runs
        except ValueError as e:     # (RE.EndlessParse too)
            show_message(window, f'The reconstructions of {glyphs} cannot be made.', str(e),
                         Gtk.MessageType.ERROR)
            return
        view = self.focused[0]
        popover = form_reconstructions_popover(view, form, found)
        popover.set_pointing_to(cursor_area(view))
        popover.set_position(Gtk.PositionType.BOTTOM)
        popover.popup()

    # -- the Form menu in the menu bar ------------------------------------

    def focused_key(self):
        """key of the selected row in the form pane that last had the focus."""
        if self.focused is None:
            return None
        view, (row_key, _) = self.focused
        if not view.get_toplevel().is_toplevel():   # view was removed
            return None
        return self._selected_key(view, row_key)

    def actions(self, key, sets_widget=None):
        """What each item of the form menu (FORM_ITEMS) does for the form
        key: label -> action, or None where the item does not apply."""
        if key is None:
            return {}
        gloss = key[2]
        mel = bool(gloss) and getattr(self.window, 'mel_document', None) is not None
        # (not while a run goes: it and the run would each take sys.stdout)
        parsed = (key[0] in self.window.lexicon_languages()
                  and not getattr(self.window, 'running', False))
        return {MAKE_EXCEPTION_LABEL: lambda: self.make_exception(key),
                SHOW_SETS_LABEL: lambda: self.show_sets(key, sets_widget),
                SHOW_RECONSTRUCTIONS_LABEL: parsed and (lambda: self.show_reconstructions(key)),
                FIND_GLOSS_LABEL: bool(gloss) and (lambda: self.window.find_gloss(gloss)),
                SHOW_MEL_LABEL: mel and (lambda: self.window.show_mel_of_gloss(gloss)),
                NEW_MEL_LABEL: mel and (lambda: self.window.new_mel_of_gloss(gloss))}

    def focused_actions(self):
        """actions() for the form selected in the form pane last focused."""
        key = self.focused_key()
        return self.actions(key, self.focused[1][1] if key else None)

    # -- the context menu -------------------------------------------------

    def build_menu(self, key, sets_widget, row_items=None):
        """The form menu of key; row_items: (title, [(label, action)]) a
        row of a view adds (see attach), above the form's items, which a
        row with no attested form leaves out."""
        menu = Gtk.Menu()

        def add_header(label):
            header = Gtk.MenuItem(label=label)
            header.set_sensitive(False)
            menu.append(header)
            menu.append(Gtk.SeparatorMenuItem())

        if row_items:
            title, items = row_items
            add_header(title)
            for label, action in items:
                item = Gtk.MenuItem(label=label)
                item.connect('activate', lambda _, action=action: action())
                menu.append(item)
            if key is None:
                menu.show_all()
                return menu
            menu.append(Gtk.SeparatorMenuItem())
        if key is None:
            add_header('No attested form on this row')
        else:
            language, glyphs, gloss = key
            add_header(f'{language}: {glyphs} ‘{gloss}’')

        actions = self.actions(key, sets_widget)
        for label, shortcut in FORM_ITEMS:
            item = Gtk.MenuItem(label=label)
            if shortcut:
                _set_shown_shortcut(item, FORM_SHORTCUT)
            action = actions.get(label)
            if action:
                item.connect('activate', lambda _, action=action: action())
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
        iter_ = model.get_iter(path)
        menu = self.build_menu(row_key(model, iter_), sets_widget, self._row_items(view, model, iter_))
        menu.attach_to_widget(view, None)
        menu.popup_at_pointer(event)
        return True

    @staticmethod
    def _row_items(view, model, iter_):
        row_items = getattr(view, 'row_items', None)
        return row_items(model, iter_) if row_items else None

    def _on_popup_menu(self, view, target):
        model, iter_ = view.get_selection().get_selected()
        if iter_ is None:
            return False
        row_key, sets_widget = target
        menu = self.build_menu(row_key(model, iter_), sets_widget, self._row_items(view, model, iter_))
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

CHECKPOINT_FILES = [('RE Checkpoint Files (*.rechk)', ['*.rechk']), ALL_FILES]
CSV_FILES = [('CSV Files (*.csv)', ['*.csv']), ALL_FILES]
def _timestamp():
    return f'{datetime.now():%Y-%m-%d_%H-%M-%S}'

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
        table = RE.TableOfCorrespondences
        csv_kinds = [   # what File > Import and Export read and write
            ('correspondence table', 'correspondences', table.correspondences_from_csv,
             serialize.serialize_csv_correspondences),
            ('rules', 'rules', table.rules_from_csv, serialize.serialize_csv_rules),
            ('exceptions', 'exceptions', table.quirks_from_csv, serialize.serialize_csv_quirks)]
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
                ("MELs…", self.window.show_mels, None),
                # ~: shown, not bound -- Ctrl-F works in the lexicons only
                ("Find in Lexicons…", self.window.find_in_lexicons, "~<Ctrl>f"),
                ("Duplicate a Column…", self.window.duplicate_column, None),
            ],
            "Import": [
                (f"Import {label} from CSV...",
                 lambda _, kind=kind, read=read: self.window.import_csv(kind, read), None)
                for label, kind, read, _ in csv_kinds],
            "Export": [
                (f"Export {label} as CSV...",
                 lambda _, kind=kind, write=write: self.window.export_csv(kind, write), None)
                for label, kind, _, write in csv_kinds],
            "View": [
                # the same as Run ▸ Compare with Previous Run…, where users
                # have long found it
                ("Show quick compare…", self.window.show_quick_compare, None),
                ("Compare Tables…", self.window.show_compare_tables, None),
                ("Overlapping Sets…", self.window.show_overlaps, None),
                ("Etymological Dictionary…", self.window.show_dictionary, None),
                ("Show sets indexed by lexicons...", self.window.show_lexicon_index, None),
                ("—", None, None),
                ("Zoom In", self.window.zoom_in, "<Ctrl>plus"),
                ("Zoom Out", self.window.zoom_out, "<Ctrl>minus"),
                ("Reset Zoom", self.window.zoom_reset, None),
            ],
            "Run": [
                ("Batch All Upstream", lambda w: self.window.on_batch_all_upstream(), "<Ctrl>R"),
                ("Run Setup…", self.window.show_run_setup, None),
                ("—", None, None),
                ("Compare with Previous Run…", self.window.show_quick_compare, None),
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
                if accel and accel.startswith('~'):
                    item = self._add_item(menu, label, callback)
                    _set_shown_shortcut(item, accel_str(accel[1:]))
                else:
                    self._add_item(menu, label, callback, accel_str(accel))

            if menu_name == "Edit":
                self.insert(self._build_form_menu(), len(self.get_children()))
            if menu_name == "View":
                self._add_usage_items(menu)

    def _add_usage_items(self, menu):
        """View > Colour Tables by Last Run and Show Usage Counts (see
        REWindow.set_usage_display)."""
        menu.append(Gtk.SeparatorMenuItem())
        colours = Gtk.CheckMenuItem(label='Colour Tables by Last Run',
                                    active=CorrespondenceSheet.colours)
        colours.set_tooltip_text('After a run: a value of the table of correspondences that no '
                                 'reflex in the sets used on a red ground, one used by a single '
                                 'reflex on a light red one (and so for the sound classes)')
        counts = Gtk.CheckMenuItem(label='Show Usage Counts', active=CorrespondenceSheet.counts,
                                   sensitive=CorrespondenceSheet.colours)
        counts.set_tooltip_text('Each value’s count after it, when used more than once')
        def toggled(_item):
            counts.set_sensitive(colours.get_active())
            self.window.set_usage_display(colours.get_active(), counts.get_active())
        for item in (colours, counts):
            item.connect('toggled', toggled)
            menu.append(item)
        self.window.usage_items = (colours, counts)

    def _build_form_menu(self):
        """The Form menu: the same actions as the right-click menu of any
        form pane, on the row selected in the form pane last focused."""
        menu = Gtk.Menu()
        menu_item = Gtk.MenuItem(label="Form")
        menu_item.set_submenu(menu)

        def focused_actions():
            form_actions = getattr(self.window, 'form_actions', None)
            return form_actions.focused_actions() if form_actions else {}

        def run(_item, label):
            action = focused_actions().get(label)
            if action:
                action()

        items = []
        for label, shortcut in FORM_ITEMS:
            item = Gtk.MenuItem(label=label)
            if shortcut:
                _set_shown_shortcut(item, FORM_SHORTCUT)
            item.connect("activate", run, label)
            menu.append(item)
            items.append((label, item))
        menu.append(Gtk.SeparatorMenuItem())
        tip = Gtk.MenuItem(label="Tip: right-click a form in any pane for these actions")
        tip.set_sensitive(False)
        menu.append(tip)

        def update(_menu):
            actions = focused_actions()
            for label, item in items:
                item.set_sensitive(bool(actions.get(label)))
        menu.connect("show", update)
        return menu_item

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

        # Phonetic characters to type, rightmost (the window sets its
        # project_characters)
        self.character_picker = CharacterPicker()
        self.pack_end(self.character_picker, False, False, 0)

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

        # A message (what was imported, what the project open runs). It
        # ellipsizes, so it never widens the bar or pushes the dirty flag out.
        self.hint_label = Gtk.Label(label="")
        self.hint_label.set_halign(Gtk.Align.END)
        self.hint_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.hint_label.get_style_context().add_class("dim-label")
        self.pack_end(self.hint_label, True, True, 0)

        self.show_all()
        self.dirtied = set()   # what has changed since the last save

    def set_project_context(self, project, recon=None, tree=None):
        """Set the persistent project-context line in the status bar: the
        project and its table, or tree (as upstream text). (The preset,
        MEL and fuzzy file are on the run setup button; the match type and
        suprasegmentals are shown, and edited, under Syllable Canon.)"""
        def fmt(val):
            return val if val else '—'
        text = f'project: {fmt(project)}    ' + (f'tree: {tree}' if tree else f'ToC: {fmt(recon)}')
        self.project_label.set_text(text)

    def set_hint(self, text):
        self.hint_label.set_text(text)

    def add_dirty(self, thing):
        """Mark thing ('lexicons', 'correspondences', 'rules', ...) as
        changed since the project was last saved."""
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
        """Whether anything but the lexicons (the tables, the canon) changed."""
        return bool(self.dirtied - {'lexicons'})

class DiffWidget(Gtk.Box):
    def __init__(self, on_id_clicked=lambda l, id: None, form_actions=None,
                 on_mel_clicked=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        paned = Gtk.Paned.new(Gtk.Orientation.HORIZONTAL)
        self.pack_start(paned, True, True, 0)

        self.sets_lost_widget = SetsWidget(on_id_clicked=on_id_clicked,
                                           form_actions=form_actions,
                                           on_mel_clicked=on_mel_clicked)
        self.sets_gained_widget = SetsWidget(on_id_clicked=on_id_clicked,
                                             form_actions=form_actions,
                                             on_mel_clicked=on_mel_clicked)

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
            # a copy is a new entry: it gets an id when the project is saved
            sheet.duplicate = lambda path, sheet=sheet: sheet.duplicate_row(path, cleared=(2,))
            if form_actions:
                form_actions.attach(sheet.view, lexicon_row_key(orig_page.language))
            scrolled = Gtk.ScrolledWindow()
            scrolled.add(sheet)
            shared_notebook.append_page(scrolled, Gtk.Label(label=orig_page.language))

        self.help_button = help_button(
            f'Double-click a form or gloss to edit it. {shortcut("N")} adds an entry, '
            f'{shortcut("D")} duplicates the selected one. Edits show in the main window '
            'at once; File ▸ Save Project writes them.\n\n' + FORM_HINT, 'lexicons')
        self.help_button.set_margin_start(4)
        self.help_button.set_margin_end(4)
        self.help_button.show_all()
        shared_notebook.set_action_widget(self.help_button, Gtk.PackType.END)
        picker_row = Gtk.Box(margin=4)
        picker_row.pack_end(CharacterPicker(parent.project_characters), False, False, 0)
        vbox.pack_start(picker_row, False, False, 0)

        self.show_all()

def read_mels(filename):
    """(the MEL file filename to edit, or None if it cannot be edited, and
    its MELs); (None, None) for no filename."""
    if not filename:
        return None, None
    try:
        document = mel_edit.MelDocument(filename)
        return document, document.mels
    except Exception as e:   # read as before, and not editable
        print(f'The MEL file cannot be edited: {e}')
        return None, read.read_mel_file(filename)


class REWindow(Gtk.Window):

    def __init__(self):
        Gtk.Window.__init__(self, title='The Reconstruction Engine',
                            default_height=800, default_width=1400)
        use_light_selection()   # in every window
        sys.excepthook = self.dialog_excepthook
        # Track zoom state
        self.zoom_level = 1.0

        # Keyboard shortcuts
        self.accel_group = Gtk.AccelGroup()
        self.add_accel_group(self.accel_group)

        # Cache the last proto-lexicon generated for quick compare.
        self.last_proto_lexicon = None
        self.overlaps_result = None   # the open project's last run, for Overlapping Sets
        self.overlaps_window = None
        self._overlaps_given = None   # the run the Overlapping Sets show (see _give_overlaps)
        self.dictionary_result = None   # (families, morphology, sets) of the last run, for the Etymological Dictionary
        self.dictionary_window = None
        self._dictionary_given = None   # the result the dictionary shows (see _give_dictionary)
        self.running = False   # a batch run is under way
        self.mel_document = None   # the project's MEL file, being edited
        self.mel_window = None
        self.loads = 0         # projects (and checkpoints) loaded so far
        self.connect('focus-in-event', lambda *_: self.set_urgency_hint(False))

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
        self.status_bar.character_picker.project_characters = self.project_characters

        # windows that closing hides, to show again
        self.diff_window = self._tool_window("Diff Viewer")
        self.lexicon_index_window = self._tool_window("Lexicon Index Viewer")

        # layout
        pane_layout = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        box.pack_start(pane_layout, True, True, 0)
        self.left_pane = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        pane_layout.add1(self.left_pane)
        self.right_pane = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        pane_layout.add2(self.right_pane)
        self.add(box)
        box.pack_end(self.status_bar, False, False, 0)  # add at bottom of window
        self.show_all()
        self.open_project()

    def _tool_window(self, title):
        window = Gtk.Window(title=title, transient_for=self, destroy_with_parent=True)
        window.set_default_size(800, 600)
        window.connect('delete-event', lambda window, _event: window.hide_on_delete())
        return window

    def on_batch_all_upstream(self):
        """Run the batch process in a thread. Beside the button, a spinner
        shows it running, with what it is doing (Parsing cz…, Making sets…,
        Stem families…), and a line says when it was done, in how long, and
        how many sets it gained and lost since the last run."""
        if self.running or getattr(self, 'upstream_button', None) is None:
            return      # running, or no project open
        # read the widgets here: GTK may only be used from its own thread
        lexicons = self.lexicons_widget.lexicons()
        parameter_tree = self.read_tables()
        if parameter_tree is None:
            return
        # a language read with another's column (the run setup's columns) gets a copy of it
        try:
            proto_tables.borrow_columns(parameter_tree, self.settings.upstream,
                                        getattr(self.settings, 'columns', None))
        except ValueError as e:
            show_message(self, 'This cannot be run.', str(e), Gtk.MessageType.ERROR)
            return
        # rows that are ∅ and may follow one another forever: named, and asked about
        findings = gtk_endless.endless_findings(parameter_tree, self.settings.upstream,
                                                set(lexicons))
        if findings and not gtk_endless.ask_to_run(self, findings, self.show_correspondence):
            return
        self.running = True
        self._show_running()
        self.isolates_widget.let_go()   # not to hold this run's isolates beside the next's
        # not slowed by App Nap behind another window, till it is shown (see _let_nap)
        self._run_activity = app_nap.hold('Batch All Upstream')
        thread = threading.Thread(target=self._batch_upstream, daemon=True,
                                  args=(lexicons, parameter_tree,
                                        time.monotonic(), self.loads, bool(findings)))
        thread.start()

    def _batch_upstream(self, lexicons, parameter_tree, started, loads, endless_ok=False):
        out = sys.stdout
        sys.stdout = self.log_widget.get_buffer()

        def progress(text):     # what the run is doing, beside the spinner
            GLib.idle_add(self._show_phase, text, loads)
        try:
            # Rebuilt each run (not cached) since glosses may have been
            # edited in the lexicon widgets since the last run.
            if self.mels:
                progress('Matching MELs')
            with NORMALIZE_LOCK:   # the MEL window may be matching glosses
                associated_mels_table = mel.compile_associated_mels(
                    self.mels, all_glosses(lexicons))
            proto_lexicon = RE.upstream_tree(
                self.settings.upstream_target,
                self.settings.upstream,
                parameter_tree,
                lexicons,
                True,   # only_with_mel — strict mode is the default for REgtk
                associated_mels_table,
                progress=progress,
                endless_ok=endless_ok,     # asked first (see on_batch_all_upstream)
            )
            # the families of the root's morphology, if it has one
            RE.add_families(proto_lexicon, parameter_tree.get(self.settings.upstream_target),
                            associated_mels_table, True, progress)
            # The isolates as their pane shows them; then every reconstruction
            # of every form (keys) and of every isolate (singleton_support) can
            # go, read by nothing here once the families and the isolates are
            # made, while the run is kept (to compare the next with): they are
            # most of a big run (BIG SLAVIC: 450 MB of its 480). The isolates'
            # stay with the pane, for its Show more rows, till the next run
            # starts (IsolatesWidget.let_go).
            progress('Finding isolates')
            isolates = RE.extract_isolates(proto_lexicon, IsolatesWidget.SHOWN + 1, words=True)
            proto_lexicon.statistics.keys = None
            proto_lexicon.statistics.singleton_support = None
        except Exception:
            GLib.idle_add(self._run_failed, sys.exc_info(), loads)
            return
        finally:
            sys.stdout = out
        # the panes are filled on GTK's thread, which shows nothing till they
        # are: the label is drawn first (a frame is a sixtieth of a second),
        # and what the run said before is shown before it (at an idle's
        # priority, a timeout comes after the idles before it)
        progress('Showing results')
        GLib.timeout_add(50, self._run_done, proto_lexicon, time.monotonic() - started, loads,
                         parameter_tree, isolates, priority=GLib.PRIORITY_DEFAULT_IDLE)

    def _let_nap(self, at_once=False):
        """Let macOS nap the app again (see app_nap): once what a run made
        is shown, the panes filled and laid out, unless at_once."""
        activity, self._run_activity = getattr(self, '_run_activity', None), None
        if at_once:
            app_nap.release(activity)
        else:
            GLib.idle_add(lambda: app_nap.release(activity), priority=GLib.PRIORITY_LOW)

    def _run_done(self, proto_lexicon, seconds, loads, parameter_tree=None, isolates=None):
        self.running = False
        self._let_nap()
        if loads != self.loads:   # another project was opened during the run
            self._show_run_status('')
            return False
        statistics = proto_lexicon.statistics
        families = getattr(statistics, 'families', None)
        morph = getattr(statistics, 'morphology', None)
        self.sets_widget.populate(proto_lexicon, families, morph)
        if isolates is None:
            isolates = RE.extract_isolates(proto_lexicon, IsolatesWidget.SHOWN + 1, words=True)
        place = self.language_place()
        self.isolates_widget.populate(dict(sorted(isolates.items(),
                                                  key=lambda item: place(item[0]))))
        self.failed_parses_widget.populate(sorted(statistics.failed_parses, key=place))
        self.table_index_widget.populate(statistics.correspondence_index, statistics.rule_index,
                                         getattr(statistics, 'morph_index', None),
                                         getattr(statistics, 'exception_index', None))
        self.lexicon_index_widget.populate(proto_lexicon)
        if parameter_tree is not None:   # colour the tables by what the sets used
            self.parameters_widget.show_usage(parameter_tree, getattr(statistics, 'toc_usage', None),
                                              getattr(self.settings, 'columns', None))
        compared = ''
        if (self.last_proto_lexicon and
                self.last_proto_lexicon.language == proto_lexicon.language):
            (sets_lost, sets_gained) = RE.compare_proto_lexicons_modulo_details(
                self.last_proto_lexicon,
                proto_lexicon)
            self.diff_widget.populate(sets_lost, sets_gained)
            compared = (f' Since the last run: <a href="compare">'
                        f'{plural(len(sets_gained.forms), "set")} gained, '
                        f'{len(sets_lost.forms)} lost</a>.')
        self.last_proto_lexicon = proto_lexicon
        self.overlaps_result = proto_lexicon
        self._give_overlaps()
        self.dictionary_result = (families, morph, proto_lexicon.forms)
        self._give_dictionary()
        # what it made is counted in the Log
        self._show_run_status(
            f'<span foreground="#26a269">✓</span> Done at {datetime.now():%H:%M:%S} '
            f'in {seconds:.1f} s.{compared}')
        if not self.is_active():   # in the background: flash it in the taskbar
            self.set_urgency_hint(True)
        return False

    def _run_failed(self, exc_info, loads):
        self.running = False
        self._let_nap(at_once=True)
        if loads != self.loads:
            self._show_run_status('')
            return False
        self._show_run_status(f'<span foreground="#c01c28">✗ The run failed at '
                              f'{datetime.now():%H:%M:%S}:</span> '
                              f'{GLib.markup_escape_text(str(exc_info[1]))}')
        self.dialog_excepthook(*exc_info)
        return False

    def _show_running(self):
        self.upstream_button.set_sensitive(False)
        self.run_spinner.start()
        self.run_status.set_markup('Running…')
        self.run_status.set_tooltip_markup(None)

    def _show_phase(self, text, loads):
        """What the run is doing (text, from its progress), beside the
        spinner while it runs."""
        if self.running and loads == self.loads:
            self.run_status.set_markup(f'{GLib.markup_escape_text(text)}…')
        return False

    def _show_run_status(self, markup):
        self.upstream_button.set_sensitive(True)
        self.run_spinner.stop()
        self.run_status.set_markup(markup)
        self.run_status.set_tooltip_markup(markup or None)

    def _on_run_status_link(self, _label, uri):
        if uri == 'compare':
            self.show_quick_compare(None)
        return True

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
        for container in (self.left_pane, self.right_pane,
                          self.diff_window, self.lexicon_index_window):
            for child in container.get_children():
                container.remove(child)

    # Load lexicons and parameters into widgets.
    def load(self, attested_lexicons, initial_parameter_tree):
        # Clear old widgets.
        self.loads += 1
        self.clear_widgets()
        if self.mel_window is not None:   # it shows the lexicons replaced here
            self.mel_window.destroy()
            self.mel_window = None
        self.overlaps_result = None       # the sets of another project's run
        self._give_overlaps()
        self.dictionary_result = None
        self._give_dictionary()
        self.status_bar.clear_dirty()

        # Right-click menu and Ctrl-E for every pane that shows forms
        self.form_actions = FormActions(self)

        # Input widgets
        # forms are normalized as read_attested_lexicons read them
        settings = getattr(self, 'settings', None)
        match_type = (settings.context_match_type if settings is not None
                      else next(iter(initial_parameter_tree.values())).syllable_canon.context_match_type)
        # every list of the languages goes in the order of the tables' columns
        languages = table_order(attested_lexicons, initial_parameter_tree)
        self.lexicons_widget = LexiconsWidget(
            [attested_lexicons[language] for language in languages],
            form_actions=self.form_actions,
            on_change=lambda: self.status_bar.add_dirty('lexicons'),
            norm=normalizer(match_type))
        self.parameters_widget = ParameterTreeWidget(initial_parameter_tree, self.status_bar)

        # Output widgets
        self.sets_widget = SetsWidget(on_id_clicked=self.parameters_widget.scroll_to,
                                      form_actions=self.form_actions,
                                      on_mel_clicked=self.show_mel,
                                      on_entry_activated=lambda entry:
                                          self.show_dictionary(entry=entry))
        self.log_widget = LogWidget()
        self.isolates_widget = IsolatesWidget(self.form_actions)
        self.failed_parses_widget = FailedParsesWidget(self.form_actions)
        self.table_index_widget = TableIndexWidget(
            self.sets_widget.scroll_to_form,
            languages)

        # Diff widgets
        self.diff_widget = DiffWidget(on_id_clicked=self.parameters_widget.scroll_to,
                                      form_actions=self.form_actions,
                                      on_mel_clicked=self.show_mel)
        self.diff_window.add(self.diff_widget)

        # Lexicon index widget
        self.lexicon_index_widget = LexiconIndicesWidget(self.sets_widget.scroll_to_form,
                                                         languages,
                                                         self.form_actions)
        self.lexicon_index_window.add(self.lexicon_index_widget)

        # Upstream button, with a spinner and what the last run made beside it
        self.upstream_button = make_clickable_button("Batch All Upstream",
                                                     lambda w: self.on_batch_all_upstream())
        self.run_spinner = Gtk.Spinner()
        self.run_status = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.run_status.connect('activate-link', self._on_run_status_link)
        # what it runs: click to change it (see change_run_setup)
        self.run_setup_button = RunSetupButton(self.change_run_setup)
        self.run_setup_button.editor.in_use = lambda: self.tables_in_use(self.project)
        selection = getattr(self, 'selection', None)
        if settings is not None and selection is not None:
            self.run_setup_button.set_current(projects.projects[selection['project']], selection)
        run_row = Gtk.Box(spacing=8, margin=4)
        run_row.pack_start(self.upstream_button, False, False, 0)
        run_row.pack_start(self.run_setup_button, False, False, 0)
        run_row.pack_start(self.run_spinner, False, False, 0)
        run_row.pack_start(self.run_status, True, True, 0)
        self.help_button = help_button(MAIN_HELP, 'start')
        run_row.pack_end(self.help_button, False, False, 0)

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
        self.statistics_stack.add_titled(self.table_index_widget,
                                         "index", "Table index")
        # StackSwitcher to switch between views
        stack_switcher = Gtk.StackSwitcher()
        stack_switcher.set_stack(self.statistics_stack)

        # Add new widgets to layout
        self.lexicon_search = LexiconSearchBar(self.lexicons_widget, self.form_actions)
        lexicons_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        lexicons_box.pack_start(self.lexicon_search, False, False, 0)
        lexicons_box.pack_start(self.lexicons_widget, True, True, 0)
        self.left_pane.add(lexicons_box)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add(self.sets_widget)
        box.add(run_row)
        self.right_pane.add1(box)

        stats_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        stats_box.pack_start(stack_switcher, False, False, 0)
        stats_box.pack_start(self.statistics_stack, True, True, 0)
        self.right_pane.add2(stats_box)  # add the stack here

        self.left_pane.add2(self.parameters_widget)

        self.show_all()
        if self.running:   # a run of the project opened before is still going
            self._show_running()

    # Initially load widgets from a settings file.
    def open_from_settings(self, settings):
        self.on_disk_lexicons = read.read_attested_lexicons(settings)
        self.settings = settings
        # Read once and share across every proto-language node, rather than
        # re-reading the same MEL file per node. The MEL window edits these
        # Mel objects, so a run uses the MELs as edited.
        self.mel_document, self.mels = read_mels(settings.mel_filename)
        parameter_tree = RE.parameter_tree_from_settings(settings, self.mels)
        # A table's languages are those its correspondences mention, so an
        # empty table (as in a new project) has none, and a language moved
        # into a stage of a tree may have none in its table: the
        # Correspondences sheet would have no column to type its reflexes in
        taken = self.add_missing_columns(parameter_tree, settings)
        self.load(self.on_disk_lexicons, parameter_tree)
        if taken:       # reflexes a copy took from its source: not in its file yet
            self.status_bar.add_dirty('correspondences')

    def tables_in_use(self, project):
        """The filenames of the tables the window runs, if project (a code)
        is the one open."""
        settings = getattr(self, 'settings', None)
        if settings is None or project != getattr(self, 'project', None):
            return set()
        return {os.path.basename(f) for f in settings.proto_languages.values()}

    def add_missing_columns(self, parameter_tree, settings):
        """See proto_tables.add_missing_columns."""
        return proto_tables.add_missing_columns(
            parameter_tree, settings.upstream, settings.directory_path, self.project,
            settings.proto_languages, borrowed=getattr(settings, 'columns', None) or {})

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
        # Persist the chosen settings so they are pre-filled next time
        self.remember_selection(selection)
        # the run setup editor's table or tree, languages and lexicons
        settings = read.read_settings(projects.projects[project], project, None,
                                      mel_token=selection['mel'],
                                      fuzzy_token=selection['fuzzy'],
                                      setup=selection['run_setup'])
        # the project open is this one only once it can be read
        self.project = project
        self.selection = selection
        # dummy an arg object for load hooks. FIXME
        dummy.mel = selection['mel']
        dummy.fuzzy = selection['fuzzy']
        dummy.recon = selection['recon']
        load_hooks.load_hook(projects.projects[project])
        self.open_from_settings(settings)
        self.show_selection()

    def remember_selection(self, selection=None):
        """Keep the project's choices (selection, or those of the project
        open) for the project list to offer next time."""
        selection = selection or self.selection
        save_project_ui_settings(selection['project'], recon=selection['recon'],
                                 mel=selection['mel'], fuzzy=selection['fuzzy'],
                                 preset=selection.get('preset'),
                                 setup=selection.get('setup'))

    def show_selection(self):
        """Name the project open, and its table or tree, in the status bar."""
        settings = self.settings
        if len(settings.proto_languages) > 1:
            self.status_bar.set_project_context(
                self.project, tree=presets.RunSetup(tree=settings.upstream).upstream_text())
        else:
            (filename,) = settings.proto_languages.values()
            self.status_bar.set_project_context(
                self.project, recon=presets.table_name(self.project, filename))

    def change_run_setup(self, choice):
        """Run what choice says (as the run setup button gives it: preset,
        setup, run_setup, recon, mel, fuzzy) in the project open. A table
        stays as it is, edited or not, where a proto-language keeps it, and
        so does the lexicon of a language that stays, edits and all; a
        table, lexicon or MEL file put away is asked about first if it has
        changes not saved. The last run is kept, to compare the next with;
        its sets stay shown unless the tables or lexicons change. Returns
        whether it changed them."""
        if self.running:
            show_message(self, 'A run is under way.', 'Change what it runs when it is done.',
                         Gtk.MessageType.INFO)
            return False
        parameter_tree = self.read_tables(serialize=True)
        if parameter_tree is None:
            return False
        selection, mel, fuzzy = self.selection, choice['mel'], choice['fuzzy']
        before = self.settings
        try:
            settings = read.read_settings(projects.projects[self.project], self.project, None,
                                          mel_token=mel, fuzzy_token=fuzzy,
                                          setup=choice['run_setup'])
            new_tables = settings.proto_languages != before.proto_languages
            if not new_tables:      # the canon as edited, not as saved
                settings.context_match_type = before.context_match_type
            new_mel = settings.mel_filename != before.mel_filename
            new_fuzzy = settings.fuzzy_filename != before.fuzzy_filename
            mel_document, mels = (read_mels(settings.mel_filename) if new_mel
                                  else (self.mel_document, self.mels))
        except Exception as e:   # e.g. a stage of the tree left with no language
            show_message(self, 'These cannot be run.', str(e), Gtk.MessageType.ERROR)
            return False
        kept_tables = [name for name, filename in settings.proto_languages.items()
                       if before.proto_languages.get(name) == filename and name in parameter_tree]
        renormalized = settings.context_match_type != before.context_match_type
        lexicons = self.lexicons_widget.lexicons()
        new_lexicons = (renormalized or settings.attested != before.attested
                        or settings.upstream != before.upstream)
        stay = [] if renormalized else [
            language for language, filename in settings.attested.items()
            if language in lexicons and before.attested.get(language) == filename]
        table_edits = self.status_bar.dirtied - {'lexicons', 'mel'}
        unsaved = []
        if table_edits and any(name not in kept_tables for name in before.proto_languages):
            unsaved.append('the tables')
        unsaved += [f'the lexicon of {language}' for language in lexicons
                    if language not in stay and self.lexicon_unsaved(language, lexicons[language])]
        if new_mel and self.mel_document is not None and self.mel_document.changed:
            unsaved.append('the MEL file')
        if unsaved:
            answer = self.confirm_unsaved(unsaved)
            if answer == Gtk.ResponseType.ACCEPT:
                self.save_project(None)
                if self.status_bar.dirtied:     # not saved (cancelled, or a row is wrong)
                    return False
                lexicons = self.lexicons_widget.lexicons()     # new entries have ids now
            elif answer != Gtk.ResponseType.REJECT:
                return False

        dirtied = set(self.status_bar.dirtied)
        if new_mel:
            if self.mel_window is not None:     # it shows the MEL file put away
                self.mel_window.destroy()
                self.mel_window = None
            self.mel_document, self.mels = mel_document, mels
            dirtied.discard('mel')
        if new_tables:
            fresh = RE.parameter_tree_from_settings(types.SimpleNamespace(
                directory_path=settings.directory_path, fuzzy_filename=settings.fuzzy_filename,
                context_match_type=settings.context_match_type,
                proto_languages={name: filename for name, filename in settings.proto_languages.items()
                                 if name not in kept_tables}), self.mels)
            parameter_tree = {name: parameter_tree[name] if name in kept_tables else fresh[name]
                              for name in settings.proto_languages}
            if not kept_tables:
                dirtied -= table_edits
        if new_tables or new_lexicons:      # (a stage's daughters may have changed)
            if self.add_missing_columns(parameter_tree, settings):     # as open_from_settings
                dirtied.add('correspondences')
        for name, parameters in parameter_tree.items():
            if new_mel:
                parameters.mels = mels
            if new_fuzzy:
                parameters.fuzzy = (read.read_fuzzy_file(settings.fuzzy_filename, normalizer(
                    parameters.syllable_canon.context_match_type)) if settings.fuzzy_filename else None)
        for page in self.parameters_widget:
            if page.proto_language_name in parameter_tree:
                page.mels = parameter_tree[page.proto_language_name].mels
                page.fuzzy = parameter_tree[page.proto_language_name].fuzzy
        selection.update({key: choice[key] for key in
                          ('preset', 'setup', 'run_setup', 'recon', 'mel', 'fuzzy')})
        for field in ('mel_filename', 'fuzzy_filename', 'attested', 'upstream', 'upstream_target',
                      'proto_languages', 'context_match_type', 'columns'):
            setattr(before, field, getattr(settings, field))
        if new_lexicons or new_tables:
            stay = [language for language in stay if language in self.on_disk_lexicons]
            read_now = read.read_attested_lexicons(
                settings, [language for language in settings.attested if language not in stay])
            self.on_disk_lexicons = {language: self.on_disk_lexicons[language]
                                     if language in stay else read_now[language]
                                     for language in settings.attested}
            lexicons = {language: lexicons[language] if language in stay else read_now[language]
                        for language in settings.attested}
            dirtied.discard('lexicons')
            if any(self.lexicon_unsaved(language, lexicons[language]) for language in stay):
                dirtied.add('lexicons')
            self.load(lexicons, parameter_tree)
        else:
            self.run_setup_button.set_current(projects.projects[self.project], selection)
        if dirtied != self.status_bar.dirtied:
            self.status_bar.clear_dirty()
            for thing in dirtied:
                self.status_bar.add_dirty(thing)
        self.remember_selection()
        self.show_selection()
        self.status_bar.set_hint(f'{len(settings.attested)} languages, '
                                 f'{"MEL " + mel if mel else "no MEL"}, '
                                 f'{"fuzzy " + fuzzy if fuzzy else "no fuzzy"}: '
                                 f'run them with Batch All Upstream (Ctrl-R).')
        return True

    def show_run_setup(self, widget=None):
        """Pop up what the next run uses, to change it (see change_run_setup)."""
        button = getattr(self, 'run_setup_button', None)
        if button is not None and button.get_sensitive():
            button.set_active(True)

    def lexicon_unsaved(self, language, lexicon):
        """Whether lexicon (as the lexicons pane has it) differs from its
        file as last read or saved."""
        on_disk = self.on_disk_lexicons.get(language)
        rows = lambda lex: [(f.glyphs, f.gloss, f.id) for f in lex.forms]
        return on_disk is None or rows(on_disk) != rows(lexicon)

    def duplicate_column(self, _widget=None, source=None, sheet=None):
        """Edit ▸ Duplicate a Column…, or a column header's right-click
        menu (for source, in sheet): ask which column of the table shown
        to copy, and as what language's (see ask_column_copy), then copy
        it (see copy_column)."""
        if getattr(self, 'parameters_widget', None) is None:
            return
        page = next((p for p in self.parameters_widget if p.correspondence_sheet is sheet),
                    None) or self._shown_parameters()
        if not page.correspondence_sheet.names:
            show_message(self, 'The table has no column to copy yet.', '', Gtk.MessageType.INFO)
            return
        answer = self.ask_column_copy(page, source)
        if answer is None:
            return
        source, target = answer
        if target in page.correspondence_sheet.names and \
                not self.confirm_replace_column(source, target):
            return
        self.copy_column(page, source, target)

    def copy_column(self, page, source, target):
        """Give target a copy of source's column of page's table (see
        ParameterWidget.copy_column), to edit as its own: it reads its
        own column from now on (see _read_own_column)."""
        page.copy_column(source, target, self.status_bar)
        self.status_bar.add_dirty('correspondences')
        borrowed = self._read_own_column(target)
        self.status_bar.set_hint(
            f'{target} has a copy of {source}’s column' + (
                f', and reads it, not {borrowed}’s' if borrowed else '') +
            ': edit it, and save the project to keep it.')

    def _read_own_column(self, language):
        """A run reads language's own column, if the run setup gave it
        another's; returns that other, or None."""
        settings = getattr(self, 'settings', None)
        source = (getattr(settings, 'columns', None) or {}).pop(language, None)
        selection = getattr(self, 'selection', None)
        if source is None or not selection or selection.get('run_setup') is None:
            return source
        run_setup = presets.RunSetup.from_dict(selection['run_setup'].as_dict())
        run_setup.columns.pop(language, None)
        editor = self.run_setup_button.editor       # changed from its preset, as it judges
        try:
            editor.load(projects.projects[self.project], self.project, selection.get('preset'),
                        run_setup, selection.get('recon'))
            changed = editor.changed()
        except Exception:
            changed = True
        selection['run_setup'] = run_setup
        selection['setup'] = run_setup if changed else None
        self.remember_selection()
        self.run_setup_button.set_current(projects.projects[self.project], selection)
        return source

    def column_candidates(self, page):
        """The languages page's table has no column for that may get one:
        those of the run (a language read with another's column first),
        then the other daughters of its proto-language."""
        settings = self.settings
        have = set(page.correspondence_sheet.names)
        borrowing = list((getattr(settings, 'columns', None) or {}))
        run = list(settings.attested) + list(settings.upstream.get(page.proto_language_name, []))
        return [language for language in dict.fromkeys(borrowing + run) if language not in have]

    def ask_column_copy(self, page, source=None):
        """Ask which column of page's table to copy (source, chosen first),
        and as what language's (one of column_candidates, or typed):
        (source, target), or None if cancelled."""
        names = page.correspondence_sheet.names
        columns = getattr(self.settings, 'columns', None) or {}
        dialog = Gtk.Dialog(title='Duplicate a Column', transient_for=self, modal=True)
        dialog.add_buttons('Cancel', Gtk.ResponseType.CANCEL, 'Duplicate', Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        grid = Gtk.Grid(column_spacing=8, row_spacing=6, margin=12)
        sources = Gtk.ComboBoxText()
        for name in names:
            sources.append_text(name)
        sources.set_active(names.index(source) if source in names else 0)
        targets = Gtk.ComboBoxText.new_with_entry()
        candidates = self.column_candidates(page)
        for name in candidates:
            targets.append_text(name)
        entry = targets.get_child()
        entry.set_activates_default(True)
        entry.set_placeholder_text('a language')
        grid.attach(Gtk.Label(label='Copy the column of', xalign=0), 0, 0, 1, 1)
        grid.attach(sources, 1, 0, 1, 1)
        grid.attach(Gtk.Label(label='as', xalign=0), 0, 1, 1, 1)
        grid.attach(targets, 1, 1, 1, 1)
        note, error = wrapped_label(), Gtk.Label(xalign=0)
        note.set_max_width_chars(52)
        grid.attach(note, 0, 2, 2, 1)
        grid.attach(error, 0, 3, 2, 1)

        def chosen():
            return sources.get_active_text(), entry.get_text().strip()

        def describe(*_):
            copied, as_ = chosen()
            esc = GLib.markup_escape_text
            what = esc(as_) if as_ else 'the new column'
            where = f'over {what}’s' if as_ in names else f'after {esc(copied)}’s'
            note.set_markup(f'<small>Its reflexes, the rules {esc(copied)} is in, and its listed '
                            f'morph reflexes are copied ({where}); edit them as {what}’s own. '
                            f'Save the project to keep them.</small>')
            error.set_text('')

        def pick(*_):         # a language read with this column is the one to give it to
            copied = sources.get_active_text()
            wanted = next((lg for lg, src in columns.items() if src == copied and lg in candidates),
                          None)
            if wanted is not None or not entry.get_text():
                entry.set_text(wanted or (candidates[0] if candidates else ''))
        sources.connect('changed', pick)
        sources.connect('changed', describe)
        entry.connect('changed', describe)
        pick()
        describe()
        dialog.get_content_area().add(grid)
        dialog.show_all()
        self.column_dialog = (dialog, sources, entry, error)     # (for tests)
        answer = None
        while dialog.run() == Gtk.ResponseType.OK:
            copied, as_ = chosen()
            problem = ('Name the language to give the copy to.' if not as_ else
                       f'That is {copied}’s own column.' if as_ == copied else None)
            if problem is None:
                answer = (copied, as_)
                break
            error.set_markup(f'<span foreground="#c01c28">{GLib.markup_escape_text(problem)}</span>')
        dialog.destroy()
        return answer

    def confirm_replace_column(self, source, target):
        """Whether to replace target's column with a copy of source's."""
        dialog = Gtk.MessageDialog(transient_for=self, modal=True,
                                   message_type=Gtk.MessageType.QUESTION,
                                   text=f'Replace {target}’s column with {source}’s?')
        dialog.format_secondary_text(f'{target}’s reflexes, the rules it is in, and its listed '
                                     f'morph reflexes become {source}’s.')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Replace', Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        answer = dialog.run()
        dialog.destroy()
        return answer == Gtk.ResponseType.ACCEPT

    def confirm_unsaved(self, things):
        """Ask what to do with the changes not saved of things ('the
        lexicon of cz', 'the MEL file'), about to be put away: ACCEPT (save
        the project first), REJECT (lose them), or anything else (cancel)."""
        named = things[0] if len(things) == 1 else ', '.join(things[:-1]) + ' and ' + things[-1]
        dialog = Gtk.MessageDialog(transient_for=self, modal=True,
                                   message_type=Gtk.MessageType.WARNING,
                                   text=f'{named[0].upper()}{named[1:]} '
                                        f'{"have" if len(things) > 1 else "has"} changes not saved.')
        dialog.format_secondary_text('The run will use others in their place. '
                                     'Save the project first to keep the changes.')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Don’t Save', Gtk.ResponseType.REJECT)
        dialog.add_button('Save Project', Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        answer = dialog.run()
        dialog.destroy()
        return answer

    def create_checkpoint(self, widget):
        checkpoint_path = choose_file(self, 'Create Checkpoint', Gtk.FileChooserAction.SAVE,
                                      _default_project_folder(self), CHECKPOINT_FILES,
                                      name=f'{self.project}.{_timestamp()}.rechk')
        if checkpoint_path:
            parameter_tree = self.read_tables(serialize=True)
            if parameter_tree is None:
                return
            print(f"Creating checkpoint at: {checkpoint_path}")
            checkpoint_data = checkpoint.CheckpointData(self.lexicons_widget.lexicons(),
                                                        parameter_tree)
            checkpoint.save_checkpoint_to_path(checkpoint_path, checkpoint_data)
            self.status_bar.clear_dirty()

    def load_checkpoint(self, widget):
        checkpoint_path = choose_file(self, 'Load Checkpoint', Gtk.FileChooserAction.OPEN,
                                      _default_project_folder(self), CHECKPOINT_FILES)
        if checkpoint_path:
            print(f"Loading checkpoint from: {checkpoint_path}")
            try:
                checkpoint_data = checkpoint.load_checkpoint_from_path(checkpoint_path)
            except (checkpoint.InvalidCheckpoint, OSError) as e:
                show_message(self, f'{os.path.basename(checkpoint_path)} is not a '
                                   f'valid checkpoint.', str(e), Gtk.MessageType.ERROR)
                return
            self.load(checkpoint_data.lexicons, checkpoint_data.parameter_tree)

    def show_quick_compare(self, widget):
        self.diff_window.show_all()

    def set_usage_display(self, colours, counts):
        """Colour the tables by the last run's use of them, or not, and show
        the counts, or not: the open project's, and those opened later."""
        CorrespondenceSheet.colours, CorrespondenceSheet.counts = colours, counts
        for page in getattr(self, 'parameters_widget', None) or []:
            page.correspondence_sheet.set_display(colours, counts)

    def lexicon_languages(self):
        """The languages, in the order of the lexicons' tabs."""
        widget = getattr(self, 'lexicons_widget', None)
        return [page.language for page in widget] if widget is not None else []

    def language_place(self):
        """A form's place by its language, in the order of the lexicons'
        tabs (the tables' columns: see table_order), to sort forms by: a
        stable sort keeps the forms of a language as they came."""
        rank = {language: n for n, language in enumerate(self.lexicon_languages())}
        return lambda form: rank.get(form.language, len(rank))

    def show_overlaps(self, widget=None):
        """View > Overlapping Sets...: see gtk_overlaps."""
        if self.overlaps_window is None:
            self.overlaps_window = OverlapsWindow(
                self, show_set=lambda proto_form: self.sets_widget.show_set(proto_form),
                form_actions=self.form_actions)
            self._overlaps_given = None         # it shows no run yet
        self.overlaps_window.show_all()
        self._give_overlaps()
        self.overlaps_window.present()

    def _give_overlaps(self):
        """The Overlapping Sets given the last run's sets, if the window is
        open and does not have them. Closed, it is only hidden, and a run
        does not fill it again: it is given them when it is shown, and keeps
        what it showed then (see OverlapsWindow._kept)."""
        window = self.overlaps_window
        if (window is None or not window.get_visible()
                or self._overlaps_given is self.overlaps_result):
            return
        self._overlaps_given = self.overlaps_result
        window.set_result(self.overlaps_result, self.lexicon_languages())

    def show_dictionary(self, widget=None, entry=None):
        """View > Etymological Dictionary...: see gtk_dictionary. entry: a
        family, or a set's proto-form: show its entry."""
        if self.dictionary_window is None:
            self.dictionary_window = DictionaryWindow(
                self, show_set=lambda proto_form: self.sets_widget.show_set(proto_form),
                show_family=lambda family: self.sets_widget.show_family(family),
                form_actions=self.form_actions)
            self.dictionary_window.connect('destroy', lambda w: setattr(self, 'dictionary_window', None)
                                           if self.dictionary_window is w else None)
            self._dictionary_given = False      # it shows nothing yet
        self.dictionary_window.show_all()
        self._give_dictionary()
        self.dictionary_window.present()
        if entry is not None:
            self.dictionary_window.show_entry(entry)

    def _give_dictionary(self):
        """The dictionary given the last run's sets and families, if it is
        open and does not have them. Closed, it is only hidden, and a run
        does not fill it again: it is given them when it is shown."""
        window = self.dictionary_window
        if (window is None or not window.get_visible()
                or self._dictionary_given is self.dictionary_result):
            return
        self._dictionary_given = self.dictionary_result
        families, morph, sets = self.dictionary_result or (None, None, None)
        window.set_result(families, morph, self.lexicon_languages(), sets=sets)

    def show_compare_tables(self, widget=None):
        """View > Compare Tables...: see gtk_compare."""
        if getattr(self, 'compare_window', None) is None:
            self.compare_window = CompareTablesWindow(
                self, self.open_parameters, self.show_correspondence,
                open_tables=lambda: {proto: os.path.join(self.settings.directory_path, filename)
                                     for proto, filename in self.settings.proto_languages.items()}
                if getattr(self, 'settings', None) else {})
        else:   # another project may be open now, or its tables edited
            self.compare_window.fill_sources()
            self.compare_window.refresh()
        self.compare_window.show_all()
        self.compare_window.present()

    def open_parameters(self):
        """The open project's tables of correspondences and syllable canons
        (RE.Parameters), as edited (all their rows, disabled ones too), by
        proto-language."""
        parameters = {}
        for page in getattr(self, 'parameters_widget', None) or []:
            try:
                parameters[page.proto_language_name] = page.parameters(serialize=True)
            except ValueError:   # a row cannot be read (see read_tables)
                pass
        return parameters

    def show_correspondence(self, proto_language, correspondence):
        """Show a row of the open project's table of proto_language."""
        self.parameters_widget.scroll_to(proto_language, correspondence)
        self.present()

    def find_in_lexicons(self, widget=None):
        if getattr(self, 'lexicon_search', None) is not None:
            self.lexicon_search.open()

    def project_characters(self):
        """The characters of the lexicons and tables a keyboard lacks, the
        commonest first (for the character picker)."""
        texts = []
        lexicons = getattr(self, 'lexicons_widget', None)
        for page in (lexicons or []):
            texts.extend(row[0] for row in page.store)
        parameters = getattr(self, 'parameters_widget', None)
        for i in range(parameters.get_n_pages() if parameters else 0):
            sheet = parameters.get_nth_page(i).correspondence_sheet
            texts.extend(str(value) for row in sheet.store for value in list(row)[:-1])
        return characters_in(texts)

    def find_gloss(self, gloss):
        """List the entries of every lexicon with gloss (as a whole word)."""
        if getattr(self, 'lexicon_search', None) is not None:
            self.lexicon_search.match.set_active_id('word')
            self.lexicon_search.open(gloss, field='gloss', all_languages=True)

    # -- the MEL window --------------------------------------------------------

    def mel_window_shown(self):
        """The MEL window, made if need be; None if the project has no MEL
        to edit (and none was started)."""
        if self.mel_document is None and not self.start_mel_file():
            return None
        if self.mel_window is None:
            self.mel_window = MelWindow(
                self, self.mel_document, list(self.lexicons_widget.lexicons().values()),
                attach_forms=lambda view: self.form_actions.attach(view, object_row_key(3)),
                on_change=lambda: self.status_bar.add_dirty('mel'),
                on_save=lambda: self.save_project(None))
            self.mel_window.show_all()
        self.mel_window.present()
        return self.mel_window

    def start_mel_file(self):
        """Offer to start a MEL file for a project opened without one, and
        use it from now on; whether one was started."""
        if self.settings.mel_filename:   # it has one, which could not be read for editing
            show_message(self, 'The MEL file cannot be edited.',
                         f'{os.path.basename(self.settings.mel_filename)} could not be '
                         f'read as a MEL file (see the terminal).')
            return False
        answer = ask_new_mel_file(self, self.project, self.settings.directory_path,
                                  all_glosses(self.lexicons_widget.lexicons()))
        if answer is None:
            return False
        filename, groups = answer
        self.mel_document = mel_edit.create_mel_file(filename, groups)
        self.mels = self.mel_document.mels
        self.settings.mel_filename = filename
        # the project list offers it next time (and the status bar shows it)
        selection = getattr(self, 'selection', None)
        if selection and selection.get('project') == self.project:
            selection['mel'] = os.path.basename(filename)[len(self.project) + 1:-len('.mel.xml')]
            self.remember_selection()
            self.show_selection()
        return True

    def show_mels(self, widget=None):
        self.mel_window_shown()

    def show_mel(self, m):
        window = self.mel_window_shown()
        if window:
            window.show_mel(m)

    def show_mel_of_gloss(self, gloss):
        window = self.mel_window_shown()
        if window:
            window.show_gloss(gloss)

    def new_mel_of_gloss(self, gloss):
        window = self.mel_window_shown()
        if window:
            window.new_mel([gloss])

    def show_help(self, widget=None, topic=None):
        if getattr(self, 'help_window', None) is None:
            self.help_window = HelpWindow(self)
        self.help_window.show_topic(topic)

    def show_lexicon_index(self, widget):
        self.lexicon_index_window.show_all()

    # answers to the dialog of deletions_dialog
    KEEP_DELETED = 1
    REMOVE_DELETED = 2

    def deletions_dialog(self, deleted, deleted_mels=()):
        """A dialog asking whether to remove from the files what was deleted:
        lexicon entries in the lexicon editor (deleted: language -> forms),
        and MELs in the MEL window."""
        entries = sum(len(forms) for forms in deleted.values())
        count = entries + len(deleted_mels)
        what = ' and '.join(x for x in [
            entries and plural(entries, 'lexicon entry', 'lexicon entries'),
            deleted_mels and plural(len(deleted_mels), 'MEL')] if x)
        where = ' and '.join(x for x in [entries and 'the lexicon editor',
                                         deleted_mels and 'the MEL window'] if x)
        dialog = Gtk.MessageDialog(
            transient_for=self, flags=0, message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.NONE, text=f'Remove {what} from the data files?')
        lines = [f'{form.language}   {form.glyphs}   ‘{form.gloss or ""}’   ({form.id})'
                 for forms in deleted.values() for form in forms]
        lines += [f'MEL {m.id}   {", ".join(m.glosses)}' for m in deleted_mels]
        shown = 15
        if len(lines) > shown:
            lines = lines[:shown] + [f'… and {len(lines) - shown} more']
        it = 'it' if count == 1 else 'them'
        dialog.format_secondary_text(
            f'{"This was" if count == 1 else "These were"} deleted in {where}. '
            f'Saving removes {it} from the files for good:\n\n' + '\n'.join(lines)
            + f'\n\nKeep Them in the Files saves everything else and leaves {it} '
            f'in the files ({"it comes" if count == 1 else "they come"} back when '
            f'the project is opened again).')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Keep Them in the Files', self.KEEP_DELETED)
        remove = dialog.add_button('Remove and Save', self.REMOVE_DELETED)
        remove.get_style_context().add_class('destructive-action')
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        return dialog

    def confirm_deletions(self, deleted, deleted_mels=()):
        """Ask about what was deleted: KEEP_DELETED, REMOVE_DELETED, or
        anything else (cancel)."""
        dialog = self.deletions_dialog(deleted, deleted_mels)
        answer = dialog.run()
        dialog.destroy()
        return answer

    def save_project(self, widget):
        parameter_tree = self.read_tables(serialize=True)
        if parameter_tree is None:
            return   # a row of a table cannot be read: nothing is saved
        widget_lexicons = self.lexicons_widget.lexicons()
        # Entries deleted in the lexicon editor, and MELs deleted in the MEL
        # window, are removed from the files only if the user says so; ask
        # before writing anything.
        deleted = {language: serialize.deleted_forms(self.on_disk_lexicons[language],
                                                     lexicon)
                   for (language, lexicon) in widget_lexicons.items()}
        deleted = {language: forms for (language, forms) in deleted.items() if forms}
        deleted_mels = ([m for m, _ in self.mel_document.deleted]
                        if self.mel_document is not None else [])
        remove_deleted = False
        if deleted or deleted_mels:
            answer = self.confirm_deletions(deleted, deleted_mels)
            if answer not in (self.KEEP_DELETED, self.REMOVE_DELETED):
                return   # cancelled: nothing is saved
            remove_deleted = answer == self.REMOVE_DELETED

        for (proto_language_name, parameters) in parameter_tree.items():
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
        if self.mel_document is not None and self.mel_document.changed:
            self.mel_document.save(remove_deleted=remove_deleted)
        self.status_bar.clear_dirty()

    def open_lexicon_editor(self, widget):
        editor = LexiconEditorWindow(self, self.lexicons_widget, self.status_bar,
                                     self.form_actions)
        editor.show_all()

    # File > Import and Export: the tables of the proto-language whose tab
    # is shown in the parameters pane.

    def read_tables(self, serialize=False):
        """The parameter tree, read from the tables; None (after saying why)
        if a row cannot be read, e.g. a rule whose stage is not a number.
        With serialize, the rows disabled are included too."""
        try:
            return self.parameters_widget.parameter_tree(serialize=serialize)
        except ValueError as e:
            show_message(self, 'A row of the tables cannot be read.', str(e),
                         Gtk.MessageType.ERROR)
            return None

    def _shown_parameters(self):
        widget = self.parameters_widget
        return widget.get_nth_page(max(widget.get_current_page(), 0))

    def import_csv(self, kind, importer):
        """Read kind ('correspondences', 'rules' or 'exceptions') from a CSV
        file with importer(table, path), replacing the rows of that table
        (only) of the proto-language shown."""
        csv_path = choose_file(self, 'Import CSV', Gtk.FileChooserAction.OPEN,
                               _default_project_folder(self), CSV_FILES)
        if not csv_path:
            return
        page = self._shown_parameters()
        table = RE.TableOfCorrespondences(list(page.correspondence_sheet.names))
        try:
            importer(table, csv_path)
        except Exception as e:   # say what is wrong with the file
            show_message(self, f'{os.path.basename(csv_path)} could not be imported.',
                         f'{type(e).__name__}: {e}' if not isinstance(e, ValueError) else str(e),
                         Gtk.MessageType.ERROR)
            return
        print(f"Loaded {kind} from: {csv_path}")
        if kind == 'correspondences' and table.daughter_languages != page.correspondence_sheet.names:
            # other languages: the page is made again, with their columns
            parameter_tree = self.read_tables(serialize=True)
            if parameter_tree is None:
                return
            parameters = parameter_tree[page.proto_language_name]
            parameters.table.daughter_languages = table.daughter_languages
            parameters.table.correspondences = table.correspondences
            dirtied = set(self.status_bar.dirtied)
            self.load(self.lexicons_widget.lexicons(), parameter_tree)
            for thing in dirtied:
                self.status_bar.add_dirty(thing)
            count = len(table.correspondences)
        else:
            count = page.replace_rows(kind, table)
        self.status_bar.add_dirty(kind)
        self.status_bar.set_hint(f'Imported {plural(count, kind.rstrip("s"))} '
                                 f'from {os.path.basename(csv_path)}')

    def export_csv(self, kind, serializer):
        """Write kind from the table of the proto-language shown to a CSV
        file, with serializer(table, path)."""
        page = self._shown_parameters()
        parameters = self.read_tables(serialize=True)
        if parameters is None:
            return
        proto = (f'.{page.proto_language_name}'
                 if self.parameters_widget.get_n_pages() > 1 else '')
        csv_path = choose_file(self, 'Export as CSV', Gtk.FileChooserAction.SAVE,
                               _default_project_folder(self), CSV_FILES,
                               name=f'{self.project}{proto}.{kind}.{_timestamp()}.csv')
        if csv_path:
            serializer(parameters[page.proto_language_name].table, csv_path)
            self.status_bar.set_hint(f'Exported {kind} to {os.path.basename(csv_path)}')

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
            markup = f'<span font_family="monospace">{GLib.markup_escape_text(text)}</span>'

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
