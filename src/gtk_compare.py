"""View > Compare Tables...: two tables of correspondences side by side, as
table_compare compares them -- the open project's tables as edited, any
table of a project in the project list (so DEMO93's with TGTM's), or a file
(.correspondences.xml, or a CSV as File > Export writes them).

A page per part of the tables. Correspondences: a line per row, a mark
(changed, or only in one table), its ID, *, context, slot and a column per
language (those of one table only at the end, marked with its side). Rules,
Exceptions, Sound Classes and Syllable Canon: their rows as REgtk's sheets
have them, compared as the web interface's diff compares them (diff_toc, see
table_compare.compare_parts); a CSV has none. A tab says what differs on it.
A changed cell shows the left value, an arrow and the right one, with the
letters only the left has in red and those only the right has in green;
comma-separated items count apart, and a changed item is marked character by
character.
"""
import collections
import os
import re

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib

import projects
import proto_tables
import table_compare as tc
from gtk_common import (ALL_FILES, Pane, choose_file, help_button, make_clickable_button,
                        show_message, use_light_selection, wrapped_label)

# What only the left table has in red letters, what only the right has in
# dark green letters on a light green ground (green letters alone did not
# stand out), as diff tools colour them. They read on a selected row too, as
# the selection is light, with dark text (gtk_common.SELECTION_CSS).
RED = '#c01c28'
GREEN, GREEN_GROUND = '#0f5323', '#c6efce'
ARROW = '<span foreground="#767676">  →  </span>'
NOTHING = '<span foreground="#9a9a9a">–</span>'
ONLY = {tc.LEFT: (RED, '◀'), tc.RIGHT: ('#1a7f37', '▶')}   # colour and mark of a side


def coloured(text, side):
    """text marked as what only that side ('left' or 'right') has."""
    if side == 'left':
        return f'<span foreground="{RED}">{text}</span>'
    return f'<span foreground="{GREEN}" background="{GREEN_GROUND}">{text}</span>'
MARK = {tc.SAME: '', tc.CHANGED: '<b>≠</b>'}
TABLE_FILES = [('Tables of correspondences (*.correspondences.xml, *.csv)',
                ['*.correspondences.xml', '*.xml', '*.csv']), ALL_FILES]


def esc(text):
    return GLib.markup_escape_text(text)


def side_markup(diff, side):
    """One side ('left' or 'right') of a ValueDiff: its items, with what
    only that side has (removed: left; added: right) coloured."""
    if not any(getattr(diff, side)):
        return ''
    own = 'removed' if side == 'left' else 'added'
    def mark(text):
        return coloured(text, side)
    groups, items = [], []
    for op in diff.ops:
        kind = op[0]
        if kind == 'sep':
            groups.append(items)
            items = []
        elif kind == 'same':
            items.append(esc(op[1]))
        elif kind == own:
            items.append(mark(esc(op[1])))
        elif kind == 'changed':
            items.append(''.join(esc(text) if how == 'same' else mark(esc(text))
                                 for how, text in op[3] if how in ('same', own)))
    groups.append(items)
    return '_'.join(', '.join(group) for group in groups)


def value_markup(diff):
    """A field or cell: as it is if unchanged, else 'left → right'."""
    if not diff.changed:
        return side_markup(diff, 'left') or side_markup(diff, 'right')
    return (side_markup(diff, 'left') or NOTHING) + ARROW + (side_markup(diff, 'right') or NOTHING)


REPEATED = '<span foreground="#b35c00"> ⚠</span>'   # an ID used more than once


def part_row_markup(row):
    """The markup of each column of a PartRow: mark, then its values."""
    if row.status in ONLY:
        colour, mark = ONLY[row.status]
        side = 'left' if row.status == tc.LEFT else 'right'
        return ([f'<span foreground="{colour}">{mark}</span>']
                + [f'<span foreground="{colour}">{side_markup(cell, side)}</span>' for cell in row.cells])
    return [MARK[row.status]] + [value_markup(cell) for cell in row.cells]


def tab_markup(title, statuses):
    """A tab's title and what differs on its page (statuses: a Counter of
    its rows' statuses, None if the page compares nothing)."""
    if statuses is None:
        return f'<span alpha="55%">{esc(title)}</span>'
    marks = [f'≠{statuses[tc.CHANGED]}' if statuses[tc.CHANGED] else '']
    marks += [f'<span foreground="{ONLY[side][0]}">{ONLY[side][1]}{statuses[side]}</span>' if statuses[side] else ''
              for side in (tc.LEFT, tc.RIGHT)]
    marks = ' '.join(m for m in marks if m)
    return f'{esc(title)}  <small>{marks}</small>' if marks else f'<span alpha="55%">{esc(title)}</span>'


def row_markup(row, languages):
    """The markup of each column of a RowPair: mark, the fields, the languages."""
    status = row.status
    if status in ONLY:
        colour, mark = ONLY[status]
        side = row.left if status == tc.LEFT else row.right
        texts = [tc.fields(side)[name] for name in tc.FIELDS]
        texts += [', '.join(tc.variants(side, language)) for language in languages]
        columns = ([f'<span foreground="{colour}">{mark}</span>']
                   + [f'<span foreground="{colour}">{esc(text)}</span>' for text in texts])
    else:
        columns = ([MARK[status]] + [value_markup(row.fields[name]) for name in tc.FIELDS]
                   + [value_markup(row.cells[language]) for language in languages])
    if row.repeated:
        columns[1] += REPEATED
    return columns


class CompareTablesWindow(Gtk.Window):
    """open_parameters(): {proto-language: RE.Parameters} of the project
    open, as edited; show_row(proto-language, correspondence): show a row in
    the open project's table; open_tables(): {proto-language: the path of
    its table} of the project open. A table made as a copy of another says
    so, and has that table offered on the right."""

    def __init__(self, parent, open_parameters, show_row, open_tables=lambda: {}):
        super().__init__(title='Compare Tables', transient_for=parent, destroy_with_parent=True)
        use_light_selection()   # (REgtk's window has, if this window is used alone)
        self.set_default_size(1250, 720)
        self.open_parameters, self.show_row = open_parameters, show_row
        self.open_tables = open_tables
        self.chosen_files = []          # files picked with Other file...
        self.cache = {}                 # file -> (modification time, (table, parameters))
        self.comparison = None
        self.parts = None               # table_compare.compare_parts, if both tables have them
        self.previous = {}              # combo -> its source before Other file...

        self.left, self.right = Gtk.ComboBoxText(), Gtk.ComboBoxText()
        self.match = Gtk.ComboBoxText()
        for match, text in tc.MATCHES.items():
            self.match.append(match, text)
        self.match.set_active_id('id')
        self.match.set_tooltip_text('How the correspondences of the two tables are paired. By '
                                    'proto-form, context and slot, then ID: as the web interface '
                                    'pairs two versions of a table, so a row renumbered is the same row.')
        self.only_differences = Gtk.CheckButton(label='Only differences', active=True)
        self.language = Gtk.ComboBoxText()
        self.summary = wrapped_label()
        self.summary.set_max_width_chars(160)

        sources = Gtk.Grid(column_spacing=8, row_spacing=6)
        sources.attach(Gtk.Label(label='Left:', xalign=1), 0, 0, 1, 1)
        sources.attach(self.left, 1, 0, 1, 1)
        swap = make_clickable_button('⇄', lambda _: self.swap())
        swap.set_tooltip_text('Swap the tables')
        sources.attach(swap, 2, 0, 1, 1)
        sources.attach(Gtk.Label(label='Right:', xalign=1), 3, 0, 1, 1)
        sources.attach(self.right, 4, 0, 1, 1)
        sources.attach(self.match, 5, 0, 1, 1)
        options = Gtk.Box(spacing=12)
        options.pack_start(self.only_differences, False, False, 0)
        options.pack_start(self.language, False, False, 0)
        self.export_button = make_clickable_button('Export as CSV…', lambda _: self.export())
        self.export_button.set_tooltip_text('Write the correspondences compared to a CSV file')
        options.pack_end(self.export_button, False, False, 0)

        # a page per part of the tables: the correspondences, then the rest
        self.pages = Gtk.Notebook(vexpand=True, hexpand=True)
        self.tabs = {}                  # part -> its tab's label
        self.part_views = {}            # part -> its TreeView
        self.view = Gtk.TreeView(enable_grid_lines=Gtk.TreeViewGridLines.VERTICAL)
        self.view.connect('row-activated', self._on_row_activated)
        for part, title, columns in [('correspondences', 'Correspondences', None)] + tc.PARTS:
            view = self.view if columns is None else Gtk.TreeView(
                enable_grid_lines=Gtk.TreeViewGridLines.VERTICAL)
            if columns is not None:
                self.part_views[part] = view
            pane = Pane(vexpand=True, hexpand=True)
            pane.add(view)
            self.tabs[part] = Gtk.Label()
            self.tabs[part].set_markup(tab_markup(title, None))
            self.pages.append_page(pane, self.tabs[part])
        self.pages.connect('switch-page', lambda _pages, _page, number: self._on_page(number))
        # how to read the comparison: in a popover, not always taking room
        self.help_button = help_button(
            '≠ changed: what the left table has and the right does not in '
            f'{coloured("red", "left")}, what the right has and the left does not in '
            f'{coloured("green", "right")}. <span foreground="{ONLY[tc.LEFT][0]}">◀</span> only in '
            f'the left table, <span foreground="{ONLY[tc.RIGHT][0]}">▶</span> only in the right. '
            f'{REPEATED} an ID its table uses more than once: its rows are paired by what they hold.\n\n'
            'Double-click a correspondence of the open project’s table to show it there.',
            tooltip='How to read the comparison')
        top = Gtk.Box(spacing=8)
        top.pack_start(sources, False, False, 0)
        top.pack_end(self.help_button, False, False, 0)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        for widget, expand in ((top, False), (options, False), (self.summary, False),
                               (self.pages, True)):
            box.pack_start(widget, expand, expand, 0)
        self.add(box)

        self.fill_sources()
        for combo in (self.left, self.right):
            combo.connect('changed', self._on_source_changed)
        self.match.connect('changed', lambda _: self.refresh())
        self.language.connect('changed', lambda _: None if self._filling else self.show_rows())
        self.only_differences.connect('toggled', lambda _: self.show_rows())
        self.connect('delete-event', lambda window, _event: window.hide_on_delete())
        self.refresh()

    # -- the tables -------------------------------------------------------------

    def fill_sources(self):
        """The tables offered: the open project's, each project's, the files
        chosen; keeps what is chosen if it is still there."""
        self._filling = True
        open_tables = self.open_tables()
        def copy(filename):
            source = proto_tables.copied_from(filename) if filename else None
            return f', copy of {source}' if source else ''
        tables = tc.project_tables(projects.projects)
        copies = {filename: copy(filename) for _name, _token, filename in tables}
        for combo in (self.left, self.right):
            chosen = combo.get_active_id()
            combo.remove_all()
            for proto in self.open_parameters():
                combo.append(f'open:{proto}',
                             f'This project: {proto} (as edited{copy(open_tables.get(proto))})')
            for name, token, filename in tables:
                combo.append(f'file:{filename}', f'{name} ▸ {token}'
                             + (f' ({copies[filename][2:]})' if copies[filename] else ''))
            for filename in self.chosen_files:
                combo.append(f'file:{filename}', os.path.basename(filename))
            combo.append('choose', 'Other file…')
            if not (chosen and combo.set_active_id(chosen)) and combo is self.left:
                combo.set_active(0)
        self._offer_source()
        self._filling = False

    def _offer_source(self):
        """With nothing on the right, the table the left one was copied
        from, if it is a copy."""
        if self.right.get_active() >= 0:
            return
        left = self.left.get_active_id() or ''
        filename = (self.open_tables().get(left[len('open:'):]) if left.startswith('open:')
                    else left[len('file:'):] if left.startswith('file:') else None)
        source = proto_tables.copied_from(filename) if filename else None
        if not source:
            return
        code = os.path.basename(filename).split('.')[0]
        wanted = os.path.realpath(os.path.join(os.path.dirname(filename),
                                               proto_tables.table_filename(code, source)))
        for row in self.right.get_model():
            if row[1] and row[1].startswith('file:') and \
                    os.path.realpath(row[1][len('file:'):]) == wanted:
                self.right.set_active_id(row[1])
                return

    def _on_source_changed(self, combo):
        if self._filling:
            return
        if combo.get_active_id() == 'choose':
            filename = choose_file(self, 'Compare a Table', Gtk.FileChooserAction.OPEN,
                                   os.path.expanduser('~'), TABLE_FILES)
            if filename:
                if filename not in self.chosen_files:
                    self.chosen_files.append(filename)
                self.fill_sources()
                combo.set_active_id(f'file:{filename}')
            elif not combo.set_active_id(self.previous.get(combo) or ''):
                combo.set_active(-1)
            return
        self.previous[combo] = combo.get_active_id()
        if combo is self.left:
            self._filling = True
            self._offer_source()
            self._filling = False
            self.previous[self.right] = self.right.get_active_id()
        self.refresh()

    def _table(self, combo):
        """(the table of correspondences, its RE.Parameters or None for a CSV)
        chosen in combo, or None (after saying why, if it cannot be read)."""
        source = combo.get_active_id()
        if not source or source == 'choose':
            return None
        if source.startswith('open:'):
            parameters = self.open_parameters().get(source[len('open:'):])
            return (parameters.table, parameters) if parameters is not None else None
        filename = source[len('file:'):]
        try:
            mtime = os.path.getmtime(filename)
            if self.cache.get(filename, (None,))[0] != mtime:
                parameters = tc.read_parameters(filename)
                table = parameters.table if parameters is not None else tc.read_table(filename)
                self.cache[filename] = (mtime, (table, parameters))
            return self.cache[filename][1]
        except Exception as e:
            show_message(self, f'{os.path.basename(filename)} could not be read.', str(e),
                         Gtk.MessageType.ERROR)
            return None

    def _name(self, combo):
        text = combo.get_active_text() or ''
        return text.replace('This project: ', '').replace(' (as edited)', ' (open)')

    def swap(self):
        left, right = self.left.get_active_id(), self.right.get_active_id()
        self._filling = True
        self.left.set_active_id(right or '') or self.left.set_active(-1)
        self.right.set_active_id(left or '') or self.right.set_active(-1)
        self._filling = False
        self.refresh()

    # -- the comparison ---------------------------------------------------------------

    def refresh(self):
        """Compare the tables chosen and show it."""
        left, right = self._table(self.left), self._table(self.right)
        if left is None or right is None:
            self.comparison = self.parts = None
            self.summary.set_markup('Choose the tables to compare, on the left and the right.')
            self.show_rows()
            return
        names = self._name(self.left), self._name(self.right)
        self.comparison = tc.compare(left[0], right[0], *names, self.match.get_active_id())
        if left[1] is not None and right[1] is not None:
            self.parts = tc.compare_parts(left[1], right[1])
            rest = tc.parts_summary(self.parts, *names)
        else:
            self.parts = None
            rest = ('A CSV holds correspondences only: rules, exceptions, sound classes and the '
                    'syllable canon are not compared.')
        self.summary.set_text(f'{self.comparison.summary()} {rest}')
        chosen = self.language.get_active_id()
        self._filling = True    # no show_rows for each change of the list
        self.language.remove_all()
        self.language.append('', 'All languages')
        for language in self.comparison.languages:
            self.language.append(language, language)
        if not (chosen and self.language.set_active_id(chosen)):
            self.language.set_active_id('')
        self._filling = False
        self.show_rows()

    def show_rows(self):
        self.show_parts()
        for column in self.view.get_columns():
            self.view.remove_column(column)
        c = self.comparison
        self.tabs['correspondences'].set_markup(tab_markup(
            'Correspondences', c and collections.Counter(row.status for row in c.rows)))
        if c is None:
            self.view.set_model(None)
            return
        only = self.language.get_active_id() or None
        languages = [only] if only else c.languages
        store = Gtk.ListStore(object)      # the RowPairs; markup when drawn
        for row in c.rows:
            if self.only_differences.get_active() and (
                    row.status == tc.SAME or (only and not row.differs_in(only))):
                continue
            store.append([row])
        markups = {}                       # row -> its columns' markup
        def render(column, cell, model, row_iter, i):
            row = model[row_iter][0]
            if id(row) not in markups:
                markups[id(row)] = row_markup(row, languages)
            cell.set_property('markup', markups[id(row)][i])
        titles = [''] + tc.FIELDS + [
            language + (' ◀' if language in c.left_only else ' ▶' if language in c.right_only else '')
            for language in languages]
        for i, title in enumerate(titles):
            cell = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(title, cell)
            column.set_cell_data_func(cell, render, i)
            column.set_resizable(True)
            self.view.append_column(column)
            if i > len(tc.FIELDS) and title.endswith(('◀', '▶')):
                column.get_button().set_tooltip_text(
                    f'Only in {c.left_name if title.endswith("◀") else c.right_name}')
        self.view.set_model(store)

    def show_parts(self):
        """The rules, exceptions, sound classes and syllable canon compared."""
        for part, title, columns in tc.PARTS:
            view = self.part_views[part]
            for column in view.get_columns():
                view.remove_column(column)
            rows = self.parts[part] if self.parts is not None else None
            self.tabs[part].set_markup(tab_markup(
                title, None if rows is None else collections.Counter(row.status for row in rows)))
            if rows is None:
                view.set_model(None)
                continue
            store = Gtk.ListStore(object)
            for row in rows:
                if not (self.only_differences.get_active() and row.status == tc.SAME):
                    store.append([row])
            markups = {}
            def render(column, cell, model, row_iter, i):
                row = model[row_iter][0]
                if id(row) not in markups:
                    markups[id(row)] = part_row_markup(row)
                cell.set_property('markup', markups[id(row)][i])
            for i, title in enumerate([''] + columns):
                cell = Gtk.CellRendererText()
                column = Gtk.TreeViewColumn(title, cell)
                column.set_cell_data_func(cell, render, i)
                column.set_resizable(True)
                view.append_column(column)
            view.set_model(store)

    def _on_page(self, number):
        """The language and CSV export are the correspondences' only."""
        self.language.set_sensitive(number == 0)
        self.export_button.set_sensitive(number == 0)

    def _on_row_activated(self, view, path, column):
        row = view.get_model()[path][-1]
        for combo, side in ((self.left, row.left), (self.right, row.right)):
            source = combo.get_active_id() or ''
            if source.startswith('open:') and side is not None:
                self.show_row(source[len('open:'):], side)
                return

    def export(self):
        if self.comparison is None:
            return
        name = re.sub(r'[^\w.-]+', '_', f'{self.comparison.left_name} vs {self.comparison.right_name}')
        filename = choose_file(self, 'Export the Comparison as CSV', Gtk.FileChooserAction.SAVE,
                               os.path.expanduser('~'), [('CSV Files (*.csv)', ['*.csv']), ALL_FILES],
                               name=f'{name}.csv')
        if filename:
            self.comparison.write_csv(filename)
