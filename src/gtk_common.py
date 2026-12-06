"""Small GTK widgets and helpers shared by REgtk's windows and dialogs."""
import collections
import re
import unicodedata

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib, GObject, Pango

import RE
from utils import natural_sort_key


class Pane(Gtk.ScrolledWindow):
    def __init__(self, vexpand=False, hexpand=False):
        super().__init__()
        self.set_vexpand(vexpand)
        self.set_hexpand(hexpand)

def make_clickable_button(label, action):
    button = Gtk.Button(label=label)
    button.connect('clicked', action)
    return button

def beside(window, main):
    """window a window of its own beside main (the main window), and
    destroyed with it, as destroy_with_parent would. Not transient for it:
    on macOS a transient window is kept above its parent, and a link in
    window that shows something in main must bring main to the front."""
    window.main_window = main
    if main is not None:
        handler = main.connect('destroy', lambda _: window.destroy())
        window.connect('destroy', lambda _: main.disconnect(handler)
                       if main.handler_is_connected(handler) else None)

def make_labeled_entry(entry, label='Insert text here'):
    box = Gtk.Box()
    label = Gtk.Label(label=label)
    box.add(label)
    box.add(entry)
    return box

def show_message(parent, text, detail='', kind=Gtk.MessageType.INFO):
    """A message box with a Close button."""
    dialog = Gtk.MessageDialog(transient_for=parent, flags=0, message_type=kind,
                               buttons=Gtk.ButtonsType.CLOSE, text=text)
    if detail:
        dialog.format_secondary_text(detail)
    dialog.run()
    dialog.destroy()

ALL_FILES = ('All Files', ['*'])

def choose_file(parent, title, action, folder, filters=(), name=None, multiple=False):
    """Run a file chooser opening in folder. filters: (name, [pattern, ...])
    pairs; name: the file name to suggest when saving. Returns the file
    chosen (a list of them with multiple), or None if cancelled."""
    dialog = Gtk.FileChooserDialog(title=title, transient_for=parent, action=action)
    dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                       Gtk.STOCK_SAVE if action == Gtk.FileChooserAction.SAVE
                       else Gtk.STOCK_OPEN, Gtk.ResponseType.OK)
    dialog.set_default_size(800, 400)
    for filter_name, patterns in filters:
        file_filter = Gtk.FileFilter()
        file_filter.set_name(filter_name)
        for pattern in patterns:
            file_filter.add_pattern(pattern)
        dialog.add_filter(file_filter)
    dialog.set_current_folder(folder)
    dialog.set_select_multiple(multiple)
    if name:
        dialog.set_current_name(name)
    try:
        if dialog.run() != Gtk.ResponseType.OK:
            return None
        return dialog.get_filenames() if multiple else dialog.get_filename()
    finally:
        dialog.destroy()

def plural(n, one, many=None):
    return f'{n} {one if n == 1 else (many or one + "s")}'

def primary_modifier(event):
    """Whether Ctrl (or Cmd, on macOS) was held for a key press."""
    return bool(event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.META_MASK))

def tab_key_press_handler(view, event):
    """Tab moves to the next cell of the row being edited, and starts
    editing it."""
    if Gdk.keyval_name(event.keyval) == 'Tab':
        path, column = view.get_cursor()
        if path is None or column is None:
            return False
        columns = view.get_columns()
        index = columns.index(column)
        next_column = columns[index + 1
                              if index + 1 < len(columns)
                              else 0]
        # Go on to the row edited even if the edit moved it.
        row = Gtk.TreeRowReference.new(view.get_model(), path)
        def edit_next():
            if row.valid():
                view.set_cursor(row.get_path(), next_column, True)
            return False
        # timeout needed to save cell contents
        GLib.timeout_add(50, edit_next)
    return False

def commit_on_focus_out(cell, commit):
    """GTK 3 throws away what was typed in a cell when the cell loses focus
    (a click on another widget, another window, a button). Keep it instead:
    commit(path, text) as for 'edited'. Escape still cancels the edit."""
    def started(cell, editable, path):
        if not isinstance(editable, Gtk.Entry):
            return
        original, cancelled = editable.get_text(), [False]
        def key_press(entry, event):
            if event.keyval == Gdk.KEY_Escape:
                cancelled[0] = True
            return False
        def focus_out(entry, event):
            if not cancelled[0] and entry.get_text() != original:
                commit(path, entry.get_text())
            return False
        editable.connect('key-press-event', key_press)
        editable.connect('focus-out-event', focus_out)
    cell.connect('editing-started', started)

def editable_text_cell(commit, editable=True, value=None):
    """A text cell that, when edited, calls commit(path, text) -- when
    Enter is pressed, or the cell loses focus (see commit_on_focus_out).

    value(path): the text to edit, which editing starts from instead of the
    text shown -- a cell drawn with more than its value (e.g. counts after
    it) would otherwise have that saved into it."""
    cell = Gtk.CellRendererText()
    cell.set_property('editable', editable)
    cell.connect('edited', lambda _cell, path, text: commit(path, text))
    if value is not None:   # before commit_on_focus_out notes what editing started from
        def start_from_value(_cell, editable, path):
            if isinstance(editable, Gtk.Entry):
                editable.set_text(value(path) or '')
        cell.connect('editing-started', start_from_value)
    commit_on_focus_out(cell, commit)
    return cell

def sort_indicators(view, column, descending):
    """Show on its header that the view is sorted by column."""
    for c in view.get_columns():
        c.set_sort_indicator(c is column)
    column.set_sort_order(Gtk.SortType.DESCENDING if descending
                          else Gtk.SortType.ASCENDING)

# The selection, in every list and table of every window: a pale blue band
# with dark text, as the comparison window had it first, rather than the
# theme's dark blue with light text, on which coloured text (links, the
# usage colours, a comparison's red and green) could not be read.
SELECTION_CSS = b"""
treeview.view:selected, treeview.view:selected:focus, treeview.view:selected:backdrop,
list row:selected, list row:selected:focus, list row:selected:backdrop,
flowboxchild:selected, iconview:selected,
selection, selection:focus, selection:backdrop {
    background-color: #dde7f5;
    color: #1f1f1f;
}
"""
_light_selection = False

def use_light_selection():
    """Draw the selection as SELECTION_CSS says, from now on, everywhere."""
    global _light_selection
    if not _light_selection:
        provider = Gtk.CssProvider()
        provider.load_from_data(SELECTION_CSS)
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        _light_selection = True

_link_color = None

def link_color(view):
    """The colour of a link in view: the theme's link colour (which reads on
    the light selection too, see SELECTION_CSS)."""
    global _link_color
    if _link_color is None:
        found, rgba = view.get_style_context().lookup_color('link_color')
        _link_color = ('#%02x%02x%02x' % tuple(round(255 * c) for c in (rgba.red, rgba.green, rgba.blue))
                       if found else '#1a5fb4')
    return _link_color

def dim_markup(text):
    """Markup for text in grey: a note beside what a row says."""
    return f'<span foreground="#767676">{GLib.markup_escape_text(text)}</span>'

def link_markup(text, color=None, monospace=False):
    """Markup for text shown as a link: underlined, in color (None: the
    colour of the text around it)."""
    attributes = ' underline="single"'
    if monospace:
        attributes += ' font_family="monospace"'
    if color:
        attributes += f' foreground="{color}"'
    return f'<span{attributes}>{GLib.markup_escape_text(text)}</span>'

class WrappingRow(Gtk.FlowBox):
    """Widgets in a row that wraps onto more lines when there is not room
    for it. It asks for room for one line (its natural width: the widgets
    side by side), but needs only the widest of them (its minimum), so it
    does not keep a pane from being made narrow. A plain Gtk.FlowBox asks
    for one widget's width, so where it is given only what it asks for (as
    a Gtk.SearchBar does), it is a column even when there is room."""

    def __init__(self, widgets=(), spacing=6):
        super().__init__(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False,
                         min_children_per_line=1, max_children_per_line=len(widgets) or 1,
                         column_spacing=spacing, row_spacing=4)
        for widget in widgets:
            self.add(widget)
            widget.get_parent().set_can_focus(False)   # Tab goes to the widgets

    def _one_line(self):
        shown = [child for child in self.get_children() if child.get_visible()]
        return (sum(child.get_preferred_width()[1] for child in shown)
                + self.get_column_spacing() * max(len(shown) - 1, 0))

    def do_get_preferred_width(self):
        minimum, natural = Gtk.FlowBox.do_get_preferred_width(self)
        return minimum, max(natural, self._one_line())

    def do_get_preferred_width_for_height(self, height):
        # what a horizontal Gtk.Box (like a Gtk.SearchBar's) asks
        minimum, natural = Gtk.FlowBox.do_get_preferred_width_for_height(self, height)
        return minimum, max(natural, self._one_line())

# A search function that searches over all columns for matches.
def all_columns_search_func(model, column, key, iter_, data):
    key = key.lower()
    values = [model.get_value(iter_, i)
              for i in range(model.get_n_columns())]
    return not any(key in (str(v) or "").lower() for v in values)


class StoreRows:
    """Rows added to a Gtk.TreeStore one by one, made with append as with
    TreeRows (a few, to a store already filled)."""

    def __init__(self, store):
        self.store = store

    def append(self, parent=None, row=None):
        row = list(row or ())
        return self.store.append(parent, row + [None] * (self.store.get_n_columns() - len(row)))

class TreeRows:
    """Rows for an empty Gtk.TreeStore, made with append as with the
    store's, put in it at once (put_in). The store's append takes a step
    for each row already under the new one's parent, to link it in and to
    find its path, so a long list costs the square of its length: most of
    the time a big run took to fill its panes (BIG SLAVIC: 22 s). put_in
    puts each row in first, the last first, a step each, and leaves out
    PyGObject's conversion of each value, as costly again."""

    def __init__(self, store):
        self.store = store
        self.rows = []              # [(values, [rows under it])]
        self._objects = {c for c in range(store.get_n_columns())
                         if store.get_column_type(c) == GObject.TYPE_PYOBJECT}

    def append(self, parent=None, row=None):
        """Add row (its values: None for a column left unset) under parent
        (None, or what append returned), as the store's append would;
        returns it, to add rows under."""
        added = (row or (), [])
        (self.rows if parent is None else parent[1]).append(added)
        return added

    def put_in(self):
        insert, objects = self.store.insert_with_values, self._objects

        def put(parent, rows):
            for values, below in reversed(rows):
                columns, cells = [], []
                for column, value in enumerate(values):
                    if value is None:
                        continue
                    # a string, number or bool would go in as that, not as a
                    # Python object, and GTK would leave the column unset
                    if column in objects and isinstance(value, (str, int, float, bytes)):
                        value = GObject.Value(GObject.TYPE_PYOBJECT, value)
                    columns.append(column)
                    cells.append(value)
                put(insert(parent, 0, columns, cells), below)
        put(None, self.rows)
        self.rows = []

# A sheet is an editable spreadsheet which has Add and Delete buttons
# to add or remove rows. With editable=False it only shows the rows.
#
# Clicking a column header sorts the rows by it once (again: the other
# way), reordering the store; the rows then stay where they are while they
# are edited, instead of jumping to wherever the edit sorts them.
#
# Ctrl-N (Cmd-N) adds a row and Ctrl-D (Cmd-D) duplicates the selected one
# (see duplicate).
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
            def f(path, text):
                if store[path][i] != text:
                    self.on_change()
                    store[path][i] = text
            return f
        for i, column_title in enumerate(column_names):
            cell = editable_text_cell(store_edit_text(i), editable,
                                      value=lambda path, i=i: store[path][i])
            column = Gtk.TreeViewColumn(column_title, cell, text=i)
            column.set_resizable(True)
            column.set_clickable(True)
            column.connect('clicked', self.sort_by, i)
            view.append_column(column)
        self.sorted_by = None    # (column, descending) of the last sort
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
            view.connect('key-press-event', self._on_key_press)
        self.store = store
        self.view = view
        self.pane = pane
        # duplicate(path) copies the row at path (Ctrl-D); a sheet whose
        # rows have ids sets it to number the copy (see duplicate_row)
        self.duplicate = self.duplicate_row

    def _on_key_press(self, view, event):
        if not primary_modifier(event):
            return False
        if event.keyval in (Gdk.KEY_n, Gdk.KEY_N):
            self.add_button_clicked(None)
            return True
        if event.keyval in (Gdk.KEY_d, Gdk.KEY_D):
            self.duplicate_selected_row()
            return True
        return False

    def sort_by(self, column, i):
        """Sort the rows by column i (natural order: c2 before c10), the
        other way if they are sorted by it already."""
        descending = self.sorted_by == (i, False)
        self.sorted_by = (i, descending)
        keys = [natural_sort_key(str(row[i] or '')) for row in self.store]
        order = sorted(range(len(keys)), key=keys.__getitem__, reverse=descending)
        if order != list(range(len(order))):
            self.store.reorder(order)
        sort_indicators(self.view, column, descending)
        path = self.view.get_cursor()[0]
        if path is not None:
            self.view.scroll_to_cell(path, None, False, 0, 0)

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

    def duplicate_selected_row(self):
        path = self.view.get_cursor()[0]
        if path is not None:
            self.duplicate(path)

    def duplicate_row(self, path, id_column=None, cleared=()):
        """Put a copy of the row at path right after it and select the copy.
        With id_column, the copy gets an unused id in that column, numbered
        after the original's: c12 (or c12.1) -> c12.1, c12.2, ...; the
        columns in cleared are left empty in the copy."""
        original = self.store[path]
        values = list(original)
        if id_column is not None and values[id_column]:
            base = re.sub(r'\.\d+$', '', values[id_column])
            ids = {row[id_column] for row in self.store}
            n = 1
            while f'{base}.{n}' in ids:
                n += 1
            values[id_column] = f'{base}.{n}'
        for i in cleared:
            values[i] = ''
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

def wrapped_label(markup=''):
    label = Gtk.Label(xalign=0)
    label.set_line_wrap(True)
    label.set_max_width_chars(90)
    label.set_markup(markup)
    return label

def help_button(markup, topic=None, tooltip='How to use this window'):
    """A '?' button that pops up markup beside it: help that takes no room
    until it is asked for. topic: a topic of the Help window (see
    gtk_help.HELP_TOPICS) that the text links to, to read more."""
    button = Gtk.MenuButton(label='?')
    button.set_tooltip_text(tooltip)
    button.set_valign(Gtk.Align.CENTER)
    button.get_style_context().add_class('circular')    # small and round, not a whole button
    if topic:
        markup += '\n\n<a href="help">More in the Help…</a>'
    text = wrapped_label(markup)
    text.set_max_width_chars(60)
    text.set_margin_start(12)
    text.set_margin_end(12)
    text.set_margin_top(10)
    text.set_margin_bottom(10)
    text.show()
    popover = Gtk.Popover()
    popover.add(text)
    button.set_popover(popover)
    def open_topic(_label, _uri):
        popover.popdown()
        show_help_topic(button, topic)
        return True
    if topic:
        text.connect('activate-link', open_topic)
    button.text = text      # (for tests)
    return button

def show_help_topic(widget, topic):
    """Open topic in the Help window of the main window widget is in, or
    beside (a window of the main window's has it as main_window, or is
    transient for it); False if there is none."""
    window = widget.get_toplevel()
    while isinstance(window, Gtk.Window) and not hasattr(window, 'show_help'):
        window = getattr(window, 'main_window', None) or window.get_transient_for()
    if not isinstance(window, Gtk.Window):     # (a widget in no window is its own top)
        return False
    window.show_help(None, topic)
    return True

def problem_markup(problem):
    if not problem:
        return ''
    return f'<span foreground="#c01c28">{GLib.markup_escape_text(problem)}</span>'

def ask_text(parent, title, prompt, text=''):
    """Ask for a line of text; what was typed (stripped), or None."""
    dialog = Gtk.Dialog(title=title, transient_for=parent, modal=True)
    dialog.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
                       Gtk.STOCK_OK, Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)
    entry = Gtk.Entry(text=text, activates_default=True, width_chars=40)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
    box.pack_start(wrapped_label(prompt), False, False, 0)
    box.pack_start(entry, False, False, 0)
    dialog.get_content_area().add(box)
    dialog.show_all()
    answer = entry.get_text().strip() if dialog.run() == Gtk.ResponseType.OK else None
    dialog.destroy()
    return answer or None


# Characters a linguist types often and keyboards lack, in groups.
# (A combining mark is shown on a dotted circle: ◌̃.)
PHONETIC_CHARACTERS = [
    ('Zero and boundaries', '∅ # $ _ - = · ˈ ˌ ː ˑ'),
    ('Vowels', 'ə ɛ ɔ æ ɑ ɒ ɐ ɨ ʉ ɯ ɪ ʏ ʊ ø œ ɶ ɤ ʌ ɵ ɘ ɜ ɞ'),
    ('Consonants', 'ŋ ɲ ɳ ɴ ɱ ʃ ʒ ʂ ʐ ɕ ʑ θ ð ç ʝ ɣ χ ʁ ħ ʕ ʔ ɦ ɸ β ʋ ɹ ɻ ɾ ɽ ʀ '
                   'ʎ ɭ ɬ ɮ ʟ ɰ ʈ ɖ ɟ ɡ ɢ ʡ ɓ ɗ ʄ ɠ ʛ ʘ ǀ ǃ ǂ ǁ'),
    ('Affricates', 't͡s d͡z t͡ʃ d͡ʒ t͡ɕ d͡ʑ ʈ͡ʂ ɖ͡ʐ p͡f k͡x'),
    ('Modifiers', 'ʰ ʱ ʲ ʷ ˠ ˤ ⁿ ˡ ʼ ˀ ̃ ̥ ̊ ̩ ̯ ̚ ̤ ̰ '
                  '̆ ̈ ̽ ͡'),
    ('Tones', '¹ ² ³ ⁴ ⁵ ⁰ ˥ ˦ ˧ ˨ ˩ ́ ̀ ̂ ̌ ̄ ̋ ̏'),
]

def _shown_character(text):
    """How a character is labelled on a button: a combining mark on ◌."""
    return '◌' + text if unicodedata.combining(text[0]) else text

def project_characters(texts, limit=60):
    """The characters of texts that a keyboard lacks (not ASCII), the
    commonest first, at most limit of them."""
    counts = collections.Counter(ch for text in texts
                                 for ch in unicodedata.normalize('NFC', text or '')
                                 if ord(ch) > 127 and not ch.isspace())
    return [ch for ch, _ in counts.most_common(limit)]

class CharacterPicker(Gtk.MenuButton):
    """A small button (ə) that pops up characters to type: clicking one
    types it where the cursor is in the window -- a table cell being edited,
    a filter, any text field -- or, if no text field has the focus, copies
    it. The popup stays open while you type; the button closes it.

    project_characters(): more characters to offer, under "In this
    project" (e.g. those of the project's tables and lexicons)."""

    # in em, so the keys follow the window's font, which View > Zoom scales
    # (it changes the DPI, which sizes in px ignore): half as big again, for
    # superscripts and diacritics to be legible
    CSS = b'''button.phonetic-key { padding: 0 2px; min-width: 1.25em; min-height: 1.15em;
                                 font-size: 1.5em; }'''
    _styled = False

    def __init__(self, project_characters=None):
        super().__init__(label='ə', focus_on_click=False, relief=Gtk.ReliefStyle.NONE)
        if not CharacterPicker._styled:   # compact keys, once for the screen
            provider = Gtk.CssProvider()
            provider.load_from_data(self.CSS)
            Gtk.StyleContext.add_provider_for_screen(
                Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            CharacterPicker._styled = True
        self.set_tooltip_text('Phonetic characters: click one to type it')
        self.project_characters = project_characters
        self.popover = Gtk.Popover(relative_to=self, modal=False)
        self.set_popover(self.popover)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=8)
        self.scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                           propagate_natural_height=True)
        self.scrolled.add(self.box)
        self.popover.add(self.scrolled)
        self.scrolled.show_all()     # a popover does not show what it holds
        self.status = Gtk.Label(xalign=0)
        self.status.get_style_context().add_class('dim-label')
        self.popover.connect('show', lambda _: self._fill())

    def _fill(self):
        for child in self.box.get_children():
            self.box.remove(child)
        groups = list(PHONETIC_CHARACTERS)
        extra = self.project_characters() if self.project_characters else []
        if extra:
            groups.insert(0, ('In this project', ' '.join(extra)))
        flows = []
        for title, characters in groups:
            label = Gtk.Label(xalign=0)
            label.set_markup(f'<small><b>{GLib.markup_escape_text(title)}</b></small>')
            self.box.pack_start(label, False, False, 0)
            flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE,
                               max_children_per_line=16, min_children_per_line=16,
                               homogeneous=True, column_spacing=0, row_spacing=0)
            for text in characters.split(' '):
                button = Gtk.Button(label=_shown_character(text), can_focus=False,
                                    relief=Gtk.ReliefStyle.NONE)
                button.get_style_context().add_class('phonetic-key')
                button.set_tooltip_text(' '.join(f'U+{ord(c):04X} {unicodedata.name(c, "")}'
                                                 for c in text))
                button.connect('clicked', lambda _, text=text: self.type(text))
                flow.add(button)
            self.box.pack_start(flow, False, False, 0)
            flows.append(flow)
        self.status.set_text('Click a character to type it where the cursor is.')
        self.box.pack_start(self.status, False, False, 0)
        self.box.show_all()
        # as many keys a row as fit in the window (the keys grow with the zoom),
        # and the popup no taller than three quarters of the window
        window = self.get_toplevel()
        width = window.get_allocated_width() if window.get_realized() else 900
        height = window.get_allocated_height() if window.get_realized() else 700
        key = max((child.get_preferred_width()[1] for flow in flows for child in flow.get_children()),
                  default=1)
        columns = max(6, min(16, int((width * 0.9 - 40) / max(key, 1))))
        for flow in flows:
            flow.set_min_children_per_line(columns)
            flow.set_max_children_per_line(columns)
        self.scrolled.set_max_content_height(max(240, int(height * 0.75)))

    def type(self, text):
        """Type text where the cursor is in this window (else copy it)."""
        focus = self.get_toplevel().get_focus()
        if isinstance(focus, Gtk.Editable) and focus.get_editable():
            start, end = focus.get_selection_bounds() or (focus.get_position(),) * 2
            focus.delete_text(start, end)
            focus.insert_text(text, start)
            focus.set_position(start + len(text))
            self.status.set_text(f'Typed {_shown_character(text)}.')
        else:
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
            self.status.set_text(f'Copied {_shown_character(text)} (no text field has the cursor).')


def unshared_option(on_toggled):
    """(check button, its explanation below it): Hide the reflexes of a
    family that are in no set, as words (or stems) found in only one
    language (see name_unshared), for the Sets pane and the Etymological
    Dictionary."""
    button = Gtk.CheckButton(label='Hide words found in only one language', active=False)
    button.connect('toggled', lambda _: on_toggled())
    note = Gtk.Label(xalign=0, wrap=True, max_width_chars=44, margin_start=26)
    note.get_style_context().add_class('dim-label')
    attributes = Pango.AttrList()
    attributes.insert(Pango.attr_scale_new(0.9))
    note.set_attributes(attributes)
    name_unshared(button, note, 'word', 'stem')
    return button, note


def name_unshared(button, note, below, level):
    """The option of unshared_option at a level: below, what its families
    hold ('word' among the stems, 'stem' among the roots)."""
    button.set_label(f'Hide {below}s found in only one language')
    note.set_text(f'Their exact {below} reconstruction is only supported by 1 language, '
                  f'but matches more when parsing the {level}.')


# shown forms and sets, as REgtk's views and the Sets pane (gtk_sets) hold them

def show_filled(view, store, visible, sorted_before=None, sort_funcs=None):
    """Show store, once it is filled, in view: filtered by visible
    (model, iter_, data) and sorted, as sorted_before (the sort model it
    replaces) was sorted, with sort_funcs ({column: compare(model, a, b,
    sort model)}). Returns (filter, sort model).

    Fill a store before it is shown: GTK passes each row added to a store
    through the filter and the sort model over it, which costs more the
    more rows they hold, and BIG SLAVIC's Table index (100,000 rows) took
    minutes to fill that way, a fresh store seconds."""
    filtered = store.filter_new()
    filtered.set_visible_func(visible)
    sorted_ = Gtk.TreeModelSort(model=filtered)
    for column, compare in (sort_funcs or {}).items():
        sorted_.set_sort_func(column, compare, sorted_)
    column, order = (sorted_before.get_sort_column_id() if sorted_before is not None
                     else (None, None))
    if column is not None:
        sorted_.set_sort_column_id(column, order)
    view.set_model(sorted_)
    return filtered, sorted_

def mel_text(m):
    """A MEL as the panes show it: its id and its glosses."""
    if m is None or not m.glosses:
        return 'No mel'
    return f'{m.id}  {", ".join(m.glosses)}'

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
