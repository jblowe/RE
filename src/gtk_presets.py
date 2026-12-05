"""The run setup editor: what a run reconstructs (presets.RunSetup), as a
tree. A run with one table is a proto-language, its table chosen beside
it, over the project's languages; a run in stages has a proto-language for
each stage, each with its table, holding its daughters (ROMANCE: PIWR over
PWR, it and scn; PWR over PIR and fr; PIR over es, pt and oldpt). Each
language has a box to tick (or not, to leave it out) and a menu of its
lexicons. Select languages and click Split Off… to reconstruct them as a
subgroup, a stage of their own, by default with copies of the table above
for it and for that stage (see split_off); drag rows to move them. A
proto-language with no table yet can have a new one made for it, empty or
a copy of another (see proto_tables), from its menu of tables or the
buttons beside the problem it is; removing it then offers to delete that
table, or to undo the split.

A menu of the project's presets is above the tree; a setup changed from
its preset can be saved as a preset, or used as it is. The project chooser
shows the editor, and remembers what a person chose in re_settings.toml;
in the main window, RunSetupButton pops it up, with the MEL and fuzzy
files, to change what the project open runs.

A language may read another's column of its table, as a dialect may be
tried with a sister dialect's correspondences before it has a column of
its own: right-click it (see column_menu). Its lexicon then says so (·
tuk's column), and one that a run with one table would leave out, its
table having no column for it, says no column."""
import os
import re
import xml.etree.ElementTree as ET

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, GLib, Gtk, Pango

import presets
import proto_tables
import read
import reconstruction_tree
from gtk_common import (Pane, help_button, make_clickable_button, problem_markup, show_message,
                        wrapped_label)

NONE = 'None'      # the menus' name for none: no preset, no MEL file, no fuzzy file
NEW_TABLE = 'New empty table'       # in a proto-language's menu of tables, below them
COPY_OF = 'Copy of '                # + a table's name
MADE = {}           # the tables made in this session: their paths -> modification time then
SPLITS = {}         # a copy made for the stage above a subgroup split off, its path ->
                    # (the subgroup, the filename of the table the stage had before)
COPIES, SUBGROUP_ONLY, NO_TABLES = 'copies', 'subgroup', 'none'     # see split_off
HELP = ('<b>What a run reconstructs</b>: the proto-language at the top, with its table of '
        'correspondences, over the languages it is reconstructed from. Untick a language to '
        'leave it out; click a lexicon to read another one of that language.\n\n'
        '<b>Presets</b> keep a setup in the project (<tt>PROJECT.name.preset.toml</tt>), for '
        'anyone who has it: choose one above. Changed, it says <i>changed</i>: Save to it, Save '
        'as Preset… a new one, or just use it as it is. After a split or a new table, Save to '
        'it steps aside: Save as Preset… keeps the experiment as a preset of its own, and the '
        'one you started from stays as it is. With None, choose it all yourself. '
        'The project list remembers what you chose.\n\n'
        '<b>Subgroups</b>: select languages and click <b>Split Off…</b> to reconstruct them as a '
        'proto-language of their own, in a stage before the one above. By default the subgroup '
        'gets a copy of the table above, and the stage above a copy too, with a column for the '
        'subgroup that starts as its proto-forms, as if nothing changed: edit them where they '
        'differ. The tables you had stay as they are. Drag rows to move them, double-click a '
        'proto-language to rename it, and Remove Proto-language to undo a split (it offers to '
        'delete the tables made for it).\n\n'
        '<b>Tables</b>: click a proto-language’s table to choose another, or to make one, empty '
        'or a copy of another; a copy says what it was copied from.\n\n'
        '<b>Columns</b>: right-click a language to read it with another’s column of its table '
        '(a sister dialect’s, say), to try it before it has a column of its own; its lexicon '
        'then says <i>· tuk’s column</i>. One whose table has no column for it says <i>no '
        'column</i>, and is not run until it reads one. To give it its own, duplicate a column '
        'in the Correspondences sheet.')
_DRAG = [Gtk.TargetEntry.new('RE-RUN-SETUP-ROWS', Gtk.TargetFlags.SAME_WIDGET, 0)]


def run_setup_label(choice):
    """How the run setup button names what a run uses ('Preset: BIG,
    changed · MEL: hand · Fuzzy: none'); choice as RunSetupButton gives
    it."""
    changed = ', changed' if choice.get('setup') is not None else ''
    return (f'Preset: {choice.get("preset") or "none"}{changed} · '
            f'MEL: {choice.get("mel") or "none"} · Fuzzy: {choice.get("fuzzy") or "none"}')


class RunSetupEditor(Gtk.Box):
    RUN, NAME, VALUE, CHOICES, PROTO = range(5)    # columns of self.store
    # RUN: whether a language is run; NAME: a language or proto-language;
    # VALUE: a language's lexicon, or a proto-language's table (filenames);
    # CHOICES: a Gtk.ListStore of the lexicons, or tables, to choose from;
    # PROTO: whether it is a proto-language

    def __init__(self, on_change=lambda: None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.on_change = on_change
        self.project_path = self.project_code = None
        self.lexicons = {}          # language -> its lexicons, its own first
        self.own = {}               # language -> its own lexicon
        self.tables = {}            # table name -> filename
        self.copies = {}            # filename -> the name of the table it is a copy of
        self.in_use = lambda: set()     # the filenames of the tables of the project open
        self._recon = None          # the table of a setup that names none
        self.presets = {}           # name -> RunSetup (None if it cannot be read)
        self.columns = {}           # language -> the language whose column it reads
        self._columns_of = {}       # a table's path -> (its modification time, its columns)
        self._column_menu = None    # the right-click menu open (see _on_button_press)
        self._loading = False
        self.after_dialog = lambda: None    # called when the Save as Preset dialog closes

        bar = Gtk.Box(spacing=6)
        bar.pack_start(Gtk.Label(label='Preset:'), False, False, 0)
        self.preset_combo = Gtk.ComboBoxText()
        self.preset_combo.set_tooltip_text(
            'A preset (PROJECT.name.preset.toml) says what a run reconstructs: its table or '
            'tree, its languages and their lexicons. With none, choose them below')
        self.preset_combo.connect('changed', self._on_preset_chosen)
        bar.pack_start(self.preset_combo, False, False, 0)
        self.changed_label = Gtk.Label(xalign=0)
        bar.pack_start(self.changed_label, False, False, 0)
        self.save_as_button = make_clickable_button('Save as Preset…', lambda _: self._ask_name())
        self.save_button = make_clickable_button('Save', lambda _: self.save())
        self.save_button.set_no_show_all(True)     # shown only for a preset changed
        self.help_button = help_button(HELP, 'tree')
        bar.pack_end(self.help_button, False, False, 0)
        bar.pack_end(self.save_as_button, False, False, 0)
        bar.pack_end(self.save_button, False, False, 0)
        self.pack_start(bar, False, False, 0)

        self.store = Gtk.TreeStore(bool, str, str, Gtk.ListStore, bool)
        self.view = Gtk.TreeView(model=self.store)
        self.view.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.view.get_selection().connect('changed', lambda _: self._refresh_buttons())
        run = Gtk.CellRendererToggle()
        run.connect('toggled', self._on_toggled)
        column = Gtk.TreeViewColumn('Run', run)
        column.set_cell_data_func(run, self._render_run)
        self.view.append_column(column)
        name = Gtk.CellRendererText()
        name.connect('edited', self._on_name_edited)
        self.name_column = Gtk.TreeViewColumn('Language', name)
        self.name_column.set_cell_data_func(name, self._render_name)
        self.view.append_column(self.name_column)
        self.view.set_expander_column(self.name_column)    # the tree shows in the names
        value = Gtk.CellRendererCombo(has_entry=False, text_column=0)
        value.connect('changed', self._on_value_chosen)
        value.connect('editing-started', self._on_menu_opened)
        self._menu = None           # the menu of a lexicon or table open
        column = Gtk.TreeViewColumn('Lexicon or table', value, text=self.VALUE, model=self.CHOICES)
        column.set_cell_data_func(value, self._render_value)
        column.set_expand(True)
        self.view.append_column(column)
        self.view.set_tooltip_text(
            'Untick a language to leave it out of the run; click a lexicon or table to '
            'choose another; right-click a language to read it with another’s column. Select '
            'languages and click Split Off… to reconstruct them as a subgroup; drag rows to '
            'move them; double-click a proto-language of a tree to rename it')
        self.view.connect('button-press-event', self._on_button_press)
        self.view.enable_model_drag_source(Gdk.ModifierType.BUTTON1_MASK, _DRAG,
                                           Gdk.DragAction.MOVE)
        self.view.enable_model_drag_dest(_DRAG, Gdk.DragAction.MOVE)
        self.view.connect('drag-data-get', self._on_drag_get)
        self.view.connect('drag-data-received', self._on_drag_received)
        pane = Pane(vexpand=True, hexpand=True)
        pane.set_min_content_height(160)
        pane.add(self.view)
        self.pack_start(pane, True, True, 0)

        buttons = Gtk.Box(spacing=6)
        # with languages selected, Split Off…; with none, an empty proto-language
        self.new_proto_button = make_clickable_button('New Proto-language',
                                                      lambda _: self._on_new_proto())
        self.split_popover = None
        self.remove_proto_button = make_clickable_button('Remove Proto-language',
                                                         lambda _: self.remove_proto_language())
        self.remove_proto_button.set_tooltip_text(
            'Its daughters go to the proto-language above it')
        buttons.pack_start(self.new_proto_button, False, False, 0)
        buttons.pack_start(self.remove_proto_button, False, False, 0)
        self.pack_start(buttons, False, False, 0)
        # why the rows cannot be run; for a proto-language with no table, ways to make one
        problem_row = Gtk.Box(spacing=6)
        self.problems_label = Gtk.Label(xalign=0, wrap=True)
        problem_row.pack_start(self.problems_label, True, True, 0)
        self.empty_table_button = make_clickable_button('Empty Table', lambda _: self.make_table(
            self._tableless()))
        self.empty_table_button.set_tooltip_text(
            'A new table for it, with no correspondences yet, and the syllable canon of the '
            'table above it')
        self.copy_menu = Gtk.Menu()
        self.copy_button = Gtk.MenuButton(label='Copy of…', popup=self.copy_menu)
        self.copy_button.set_tooltip_text(
            'A new table for it, a copy of another: what it was copied from is noted in it')
        # for a language with no column, one to read it with
        self.borrow_menu = Gtk.Menu()
        self.borrow_button = Gtk.MenuButton(label='Read With…', popup=self.borrow_menu)
        self.borrow_button.set_tooltip_text(
            'Read it with another language’s column of the table (a sister dialect’s, say), '
            'for now; the table stays as it is')
        for button in (self.empty_table_button, self.copy_button, self.borrow_button):
            button.set_no_show_all(True)
            problem_row.pack_start(button, False, False, 0)
        self.pack_start(problem_row, False, False, 0)
        self._refresh()

    # --- loading ---------------------------------------------------------

    def load(self, project_path, project_code, preset=None, setup=None, recon=None):
        """Show the project's run as preset (a name, or None for none) has
        it, or as setup (a RunSetup changed from it) has it if one is
        given; recon: the table for a setup that names none (by default
        the project's first). A preset that is gone is none."""
        self.project_path, self.project_code = project_path, project_code
        self._loading = True
        try:
            self.lexicons = presets.project_lexicons(project_path, project_code)
            self.own = {lg: files[0] for lg, files in self.lexicons.items() if files}
            self._read_tables()
            self._recon = recon if recon in self.tables else next(iter(self.tables), None)
            self._read_presets()
            if preset not in self.presets:
                preset = None
            self._fill_combo(preset)
            self.apply(setup if setup is not None else self._preset_setup(preset))
        except Exception:
            # show nothing rather than the last project's languages
            self.project_path = self.project_code = None
            self.store.clear()
            self.presets = {}
            self._fill_combo(None)
            raise
        finally:
            self._loading = False
        self._refresh()

    def _read_tables(self):
        """The project's tables, which of them are copies, and the menu of
        them to copy."""
        self.tables = presets.project_tables(self.project_path, self.project_code)
        self.copies = {}
        for filename in self.tables.values():
            source = proto_tables.copied_from(os.path.join(self.project_path, filename))
            if source:
                self.copies[filename] = source
        for item in self.copy_menu.get_children():
            self.copy_menu.remove(item)
        for name in self.tables:
            item = Gtk.MenuItem(label=name)
            item.connect('activate', lambda _item, name=name: self.make_table(
                self._tableless(), source=name))
            self.copy_menu.append(item)
        self.copy_menu.show_all()

    def _read_presets(self):
        self.presets = {}
        for name in presets.preset_names(self.project_path, self.project_code):
            try:
                self.presets[name] = presets.read_preset(self.project_path, self.project_code, name)
            except Exception as e:      # listed, and opening the project will say why
                print(f'The preset {name} cannot be read: {e}')
                self.presets[name] = None

    def _fill_combo(self, select):
        self._loading, was = True, self._loading
        self.preset_combo.remove_all()
        self.preset_combo.append_text(NONE)
        names = sorted(self.presets)
        for name in names:
            self.preset_combo.append_text(name)
        self.preset_combo.set_active(names.index(select) + 1 if select in names else 0)
        self._loading = was

    def _preset_setup(self, name):
        return (self.presets.get(name) if name else None) or presets.DEFAULT

    def apply(self, setup):
        """Show setup (a language it gives a lexicon the project does not
        have keeps its own; one not in its tree is not run)."""
        self.columns = dict(setup.columns)
        self._fill(self.store, setup)
        self.view.expand_all()
        self._refresh()

    def _fill(self, store, setup):
        store.clear()
        tree = presets.ordered_tree(setup.tree) if setup.tree else None
        placed = set()

        def language_row(language, in_tree=True):
            files = self.lexicons[language]
            menu = Gtk.ListStore(str)
            for f in files:
                menu.append([f])
            wanted = setup.lexicons.get(language)
            run = in_tree and (setup.languages is None or language in setup.languages)
            return [run, language, wanted if wanted in files else self.own.get(language, ''),
                    menu, False]

        def insert(parent, node):
            if node.proto:
                table = (setup.tables.get(node.name)
                         or (node.name if node.name in self.tables else None)
                         or setup.table or self._recon)
                row = store.append(parent, self._proto_row(node.name, table))
                for daughter in node.daughters:
                    insert(row, daughter)
            elif node.name in self.lexicons and node.name not in placed:
                placed.add(node.name)
                store.append(parent, language_row(node.name))

        if tree:
            for node in reconstruction_tree.parse(presets.RunSetup(tree=tree).upstream_text()):
                insert(None, node)
        root = store.get_iter_first()
        if root is None:
            table = setup.table or self._recon
            root = store.append(None, self._proto_row(self._flat_name(table), table))
        for language in self.lexicons:
            if language not in placed:
                store.append(root, language_row(language, in_tree=not tree))

    def _proto_row(self, name, table):
        return [False, name, self.tables.get(table, ''), self._table_menu(), True]

    def _table_menu(self):
        """A proto-language's menu: the tables, then (below a separator)
        a new one, empty or a copy of each."""
        menu = Gtk.ListStore(str)
        for f in self.tables.values():
            menu.append([f])
        menu.append([''])
        menu.append([NEW_TABLE])
        for name in self.tables:
            menu.append([COPY_OF + name])
        return menu

    def _flat_name(self, table):
        return presets.table_proto_language(self.project_path, self.project_code, table)

    def _table_name(self, filename):
        return next((name for name, f in self.tables.items() if f == filename), None)

    # --- what it says ----------------------------------------------------

    def preset(self):
        """The preset chosen, or None for none."""
        text = self.preset_combo.get_active_text()
        return None if text in (None, NONE) else text

    def is_tree(self, store=None):
        """Whether the run is in stages: a proto-language under the top."""
        store = store or self.store
        root = store.get_iter_first()
        return root is not None and any(child[self.PROTO] for child in store[root].iterchildren())

    def _walk(self, rows):
        for row in rows:
            yield row
            yield from self._walk(row.iterchildren())

    def setup(self):
        """The setup the rows show."""
        return self._setup_of(self.store)

    def _setup_of(self, store, columns=None):
        """The setup store's rows show, with columns (by default those
        chosen) for the languages in them."""
        rows = list(self._walk(store))
        if not rows:
            return presets.DEFAULT
        languages = [row for row in rows if not row[self.PROTO]]
        lexicons = {row[self.NAME]: row[self.VALUE] for row in languages
                    if row[self.VALUE] and row[self.VALUE] != self.own.get(row[self.NAME])}
        names = {row[self.NAME] for row in languages}
        columns = {language: source for language, source
                   in (self.columns if columns is None else columns).items() if language in names}
        if not self.is_tree(store):
            run = [row[self.NAME] for row in languages if row[self.RUN]]
            return presets.RunSetup(None if len(run) == len(languages) else run, lexicons,
                                    self._table_name(rows[0][self.VALUE]), columns=columns)
        tree, tables = {}, {}
        for row in rows:
            if row[self.PROTO]:
                tree[row[self.NAME]] = [child[self.NAME] for child in row.iterchildren()
                                        if child[self.PROTO] or child[self.RUN]]
                table = self._table_name(row[self.VALUE])
                if table and table != row[self.NAME]:
                    tables[row[self.NAME]] = table
        return presets.RunSetup(None, lexicons, None, tree, tables, columns)

    def recon(self):
        """The table of a run with one; for a tree, the table chosen for a
        setup that names none (to choose again when it is no tree)."""
        if self.store.get_iter_first() is not None and not self.is_tree():
            return self._table_name(self.store[0][self.VALUE])
        return self._recon

    def changed(self):
        """Whether the rows differ from the preset chosen."""
        return self.setup() != self._as_shown(self._preset_setup(self.preset()))

    def _as_shown(self, setup):
        """setup as the rows would show it."""
        store = Gtk.TreeStore(bool, str, str, Gtk.ListStore, bool)
        self._fill(store, setup)
        return self._setup_of(store, setup.columns)

    def problems(self):
        """Why the rows cannot be run; [] if they can."""
        if self.project_path is None:
            return []
        setup = self.setup()
        if not setup.tree:
            found = [] if setup.table else ['The project has no table of correspondences.']
            if setup.languages == []:
                found.append('No language is ticked.')
            return found + self._column_problems()
        found = presets.tree_problems(setup.tree, list(self.lexicons))
        found += [f'{row[self.NAME]} has no table of correspondences.'
                  for row in self._walk(self.store) if row[self.PROTO] and not row[self.VALUE]]
        return found + self._column_problems()

    # --- display ---------------------------------------------------------

    def _render_run(self, _column, cell, model, it, _data=None):
        cell.set_property('visible', not model[it][self.PROTO])
        cell.set_property('active', model[it][self.RUN])

    def _render_name(self, _column, cell, model, it, _data=None):
        proto = model[it][self.PROTO]
        cell.set_property('text', model[it][self.NAME])
        cell.set_property('weight', Pango.Weight.BOLD if proto else Pango.Weight.NORMAL)
        cell.set_property('editable', proto and self.is_tree())

    def _render_value(self, _column, cell, model, it, _data=None):
        cell.set_property('editable', len(model[it][self.CHOICES]) > 1)
        proto, value = model[it][self.PROTO], model[it][self.VALUE]
        cell.set_property('style', Pango.Style.ITALIC if proto else Pango.Style.NORMAL)
        if proto:   # a copy says so; none says so
            source = self.copies.get(value)
            cell.set_property('markup', GLib.markup_escape_text(value) + (
                f'  <span alpha="60%">· copy of {GLib.markup_escape_text(source)}</span>'
                if source else '') if value else problem_markup('no table'))
            return
        note = self.column_note(model, it)     # a language: the column it reads
        if note is not None:
            text, problem = note
            cell.set_property('markup', GLib.markup_escape_text(value) + '  ' + (
                problem_markup(text) if problem
                else f'<span alpha="60%">{GLib.markup_escape_text(text)}</span>'))

    # --- editing ---------------------------------------------------------

    def _on_preset_chosen(self, _combo):
        if not self._loading:
            self.apply(self._preset_setup(self.preset()))

    def _on_toggled(self, _cell, path):
        row = self.store[path]
        if not row[self.PROTO]:
            row[self.RUN] = not row[self.RUN]
            self._refresh()

    def _on_menu_opened(self, _cell, menu, _path):
        """Draw the empty row of a menu as a separator. PyGObject takes the
        menu's floating reference, passed here, and drops it with the Python
        object: kept, the menu lives till it closes; not, it is gone before
        it opens, and no lexicon or table can be chosen."""
        self._menu = menu
        if isinstance(menu, Gtk.ComboBox):
            menu.set_row_separator_func(lambda model, it: model[it][0] == '')

    # --- columns: a language read with another's column of its table -----

    def table_columns(self, filename):
        """The languages the table filename (in the project) has columns
        for, as its correspondences name them; None if it cannot be read."""
        if not filename or self.project_path is None:
            return None
        path = os.path.join(self.project_path, filename)
        try:
            when = os.path.getmtime(path)
        except OSError:
            return None
        known = self._columns_of.get(path)
        if known is None or known[0] != when:
            try:
                columns = read.all_daughter_languages(ET.parse(path))
            except Exception:
                columns = None
            known = self._columns_of[path] = (when, columns)
        return known[1]

    def _language_table(self, store, it):
        """(the proto-language, the columns of its table) of the language
        at it."""
        parent = store.iter_parent(it)
        if parent is None:
            return None, None
        return store[parent][self.NAME], self.table_columns(store[parent][self.VALUE])

    def column_note(self, store, it):
        """What the lexicon of the language at it says of the column it
        reads, (text, whether it is a problem); None if nothing."""
        language = store[it][self.NAME]
        source = self.columns.get(language)
        if source:
            _proto, columns = self._language_table(store, it)
            if columns is not None and source not in columns:
                return f'· {source}’s column, which its table has none of', True
            return f'· {source}’s column', False
        if self._unrun(store, it):
            return '· no column', True
        return None

    def _unrun(self, store, it):
        """Whether the language at it is ticked but a run would leave it
        out: a run with one table (not empty) that has no column for it,
        and it reads none of another's. (In a tree it gets an empty one:
        see proto_tables.add_missing_columns.)"""
        row = store[it]
        if row[self.PROTO] or not row[self.RUN] or row[self.NAME] in self.columns \
                or self.is_tree(store):
            return False
        _proto, columns = self._language_table(store, it)
        return bool(columns) and row[self.NAME] not in columns

    def _column_problems(self):
        found = []
        for row in self._walk(self.store):
            source = None if row[self.PROTO] else self.columns.get(row[self.NAME])
            if source and (row[self.RUN] or self.is_tree()):
                proto, columns = self._language_table(self.store, row.iter)
                if columns is not None and source not in columns:
                    found.append(f'{row[self.NAME]} is to read the column of {source}, which the '
                                 f'table of {proto} has none of.')
        return found

    def set_column(self, language, source):
        """Read language with the column of source (None: its own)."""
        if source and source != language:
            self.columns[language] = source
        else:
            self.columns.pop(language, None)
        self.view.queue_draw()
        self._refresh()

    def column_menu(self, path):
        """The menu the row at path pops up on a right-click, for a
        language: Read with the Column of ▸ Its Own, or another of its
        table's columns. None for a proto-language."""
        store = self.store
        it = store.get_iter(path)
        if store[it][self.PROTO]:
            return None
        language = store[it][self.NAME]
        _proto, columns = self._language_table(store, it)
        current = self.columns.get(language)
        choices = Gtk.Menu()

        def choice(label, source):
            item = Gtk.CheckMenuItem(label=label, draw_as_radio=True, active=current == source)
            item.connect('activate', lambda _item: self.set_column(language, source))
            choices.append(item)
        choice('Its Own', None)
        others = [c for c in columns or () if c != language]
        if others:
            choices.append(Gtk.SeparatorMenuItem())
        for column in others:
            choice(column, column)
        top = Gtk.MenuItem(label='Read with the Column of')
        top.set_submenu(choices)
        menu = Gtk.Menu()
        menu.append(top)
        menu.show_all()
        self._column_menu = menu    # kept, as a menu dropped is gone (see _on_menu_opened)
        return menu

    def _on_button_press(self, view, event):
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 3:
            return False
        found = view.get_path_at_pos(int(event.x), int(event.y))
        menu = self.column_menu(found[0]) if found else None
        if menu is None:
            return False
        menu.popup_at_pointer(event)
        return True

    def _first_unrun(self):
        """The first language a run would leave out for want of a column
        (an iter; see _unrun), or None."""
        return next((row.iter for row in self._walk(self.store)
                     if self._unrun(self.store, row.iter)), None)

    def _fill_borrow_menu(self, it):
        """The Read With… button's menu: the columns of the table of the
        language at it."""
        for item in self.borrow_menu.get_children():
            self.borrow_menu.remove(item)
        language = self.store[it][self.NAME]
        _proto, columns = self._language_table(self.store, it)
        for column in columns or ():
            item = Gtk.MenuItem(label=column)
            item.connect('activate', lambda _item, column=column: self.set_column(language, column))
            self.borrow_menu.append(item)
        self.borrow_menu.show_all()

    def _on_value_chosen(self, _cell, path, chosen):
        row = self.store[path]
        value = row[self.CHOICES].get_value(chosen, 0)
        if not value:       # (the separator)
            return
        if row[self.PROTO] and value == NEW_TABLE:
            self.make_table(row.iter)
        elif row[self.PROTO] and value.startswith(COPY_OF):
            self.make_table(row.iter, source=value[len(COPY_OF):])
        else:
            self._choose(row, value)

    def _choose(self, row, value):
        """Give row (a language's or proto-language's) the lexicon or table value."""
        row[self.VALUE] = value
        if row[self.PROTO] and not self.is_tree():     # the table of a run with one
            table = self._table_name(row[self.VALUE])
            row[self.NAME] = self._flat_name(table)
            preset = self._preset_setup(self.preset())
            if not preset.table and not preset.tree:   # the preset leaves it to be chosen
                self._recon = table
        self._refresh()

    def _on_name_edited(self, _cell, path, text):
        row, text = self.store[path], text.strip()
        if not row[self.PROTO] or not text or text == row[self.NAME]:
            return
        # a proto-language with no table, or that used its own or the one chosen, takes the
        # new name's; one made for it, or a copy, it keeps
        current, value = self._table_name(row[self.VALUE]), row[self.VALUE]
        made = value and (value in self.copies or self._made(value))
        if text in self.tables and not made and (current is None
                                                 or current in (row[self.NAME], self._recon)):
            row[self.VALUE] = self.tables[text]
        row[self.NAME] = text
        self._refresh()

    def _selected(self):
        _model, paths = self.view.get_selection().get_selected_rows()
        return paths

    def _next_proto_name(self):
        """Proto1, Proto2, ...: the first not in the tree, nor a table's
        name (a table made for a proto-language renamed since, say)."""
        names = {row[self.NAME] for row in self._walk(self.store)} | set(self.tables)
        n = 1
        while f'Proto{n}' in names:
            n += 1
        return f'Proto{n}'

    def new_proto_language(self, name=None, edit=True):
        """A proto-language over the languages selected, where the first
        of them was (or, with none selected, an empty one under the
        proto-language selected, or the top); returns its row (an iter).
        edit: start editing its name."""
        store, root = self.store, self.store.get_iter_first()
        if root is None:
            return None
        paths = self._selected()
        languages = [p for p in paths if not store[p][self.PROTO]]
        if languages:
            parent = store.iter_parent(store.get_iter(languages[0]))
            index = languages[0].get_indices()[-1]
        else:
            protos = [p for p in paths if store[p][self.PROTO]]
            parent, index = (store.get_iter(protos[0]) if protos else root), -1
        if name is None:
            name = self._next_proto_name()
        moved = [Gtk.TreeRowReference.new(store, p) for p in languages]
        table = name if name in self.tables else None     # (one to choose or make)
        new = store.insert(parent, index, self._proto_row(name, table))
        new_ref = Gtk.TreeRowReference.new(store, store.get_path(new))
        for ref in moved:
            source = store.get_iter(ref.get_path())
            self._copy(source, store.get_iter(new_ref.get_path()), -1)
            store.remove(source)
        new = store.get_iter(new_ref.get_path())
        self.view.expand_all()
        self.view.get_selection().unselect_all()
        self.view.get_selection().select_iter(new)
        self._refresh()
        if edit and self.view.get_realized():
            self.view.set_cursor(store.get_path(new), self.name_column, True)
        return new

    # --- splitting off a subgroup -------------------------------------------

    def _selected_languages(self):
        return [p for p in self._selected() if not self.store[p][self.PROTO]]

    def _shared(self, filename):
        """Whether filename is a table of the project's own, not a copy or
        one made in this session: a split leaves it as it is."""
        return bool(filename) and filename not in self.copies and not self._made(filename)

    def split_off(self, name, tables=COPIES):
        """Make the languages selected a subgroup, the proto-language name,
        under the proto-language the first of them is under, where it was;
        returns its row (an iter). tables: COPIES, a copy of that
        proto-language's table for the subgroup and, unless that table is
        a copy or made in this session, a copy for that proto-language too,
        with a column for the subgroup that starts as its proto-forms (see
        proto_tables), in its place; SUBGROUP_ONLY, the copy for the
        subgroup only; NO_TABLES, none (it has its own, if there is one
        named after it)."""
        store = self.store
        languages = self._selected_languages()
        if not languages:
            return None
        parent_ref = Gtk.TreeRowReference.new(
            store, store.get_path(store.iter_parent(store.get_iter(languages[0]))))
        before = store[parent_ref.get_path()][self.VALUE]
        source = self._table_name(before)
        new_ref = Gtk.TreeRowReference.new(
            store, store.get_path(self.new_proto_language(name, edit=False)))
        if tables == NO_TABLES or not source:
            return store.get_iter(new_ref.get_path())
        if self.make_table(store.get_iter(new_ref.get_path()), source=source) and \
                tables == COPIES and self._shared(before):
            made = self.make_table(store.get_iter(parent_ref.get_path()), source=source)
            if made:
                SPLITS[os.path.join(self.project_path, made)] = (name, before)
        return store.get_iter(new_ref.get_path())

    def _on_new_proto(self):
        if self._selected_languages():
            self.show_split()
        else:
            self.new_proto_language()

    def show_split(self):
        """Pop up what splitting off the languages selected makes, and
        their name, to split them off (see split_off)."""
        store = self.store
        paths = self._selected_languages()
        languages = [store[p][self.NAME] for p in paths]
        parent = store.iter_parent(store.get_iter(paths[0]))
        above, before = store[parent][self.NAME], store[parent][self.VALUE]
        source = self._table_name(before)
        esc = GLib.markup_escape_text
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        box.pack_start(wrapped_label(f'<b>{esc(", ".join(languages))}</b> become a subgroup of '
                                     f'<b>{esc(above)}</b>, reconstructed in a stage of its own.'),
                       False, False, 0)
        row = Gtk.Box(spacing=6)
        row.pack_start(Gtk.Label(label='Name:'), False, False, 0)
        entry = Gtk.Entry(text=self._next_proto_name(), activates_default=True)
        row.pack_start(entry, True, True, 0)
        box.pack_start(row, False, False, 0)
        if not source:
            choices = []
        elif self._shared(before):
            choices = [(COPIES, f'Copies of {source}: one for the subgroup, and one for {above} '
                                f'with a column for the subgroup (its proto-forms, to begin '
                                f'with). {source} stays as it is.'),
                       (SUBGROUP_ONLY, f'A copy of {source} for the subgroup; {above} keeps '
                                       f'{source}, which saving gives a column for it.')]
        else:
            choices = [(COPIES, f'A copy of {source} for the subgroup; {above}’s table, a copy '
                                f'already, gets a column for it.')]
        choices.append((NO_TABLES, 'No new tables: choose them later.'))
        radios, group = {}, None
        for key, text in choices:
            radio = Gtk.RadioButton.new_from_widget(group)
            label = Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=52)
            radio.add(label)
            radios[key] = group = radio
            box.pack_start(radio, False, False, 0)
        error = Gtk.Label(xalign=0)
        box.pack_start(error, False, False, 0)
        buttons = Gtk.Box(spacing=6)
        split = make_clickable_button('Split Off', lambda _: done())
        split.get_style_context().add_class('suggested-action')
        split.set_can_default(True)
        buttons.pack_end(split, False, False, 0)
        popover = Gtk.Popover(relative_to=self.new_proto_button)
        buttons.pack_end(make_clickable_button('Cancel', lambda _: popover.popdown()),
                         False, False, 0)
        box.pack_start(buttons, False, False, 0)
        box.show_all()
        popover.add(box)

        def done():
            name = entry.get_text().strip()
            problem = ('Give it a name.' if not name else
                       f'There is a {name} in the tree already.'
                       if any(r[self.NAME] == name for r in self._walk(self.store)) else None)
            if problem:
                error.set_markup(problem_markup(problem))
                return
            chosen = next(key for key, radio in radios.items() if radio.get_active())
            popover.popdown()
            self.split_off(name, chosen)

        popover.connect('closed', lambda _p: setattr(self, 'split_popover', None))
        self.split_popover = popover
        self.split_entry, self.split_radios, self.split_done = entry, radios, done   # (for tests)
        popover.popup()
        split.grab_default()
        entry.grab_focus()

    def remove_proto_language(self):
        """Remove the proto-languages selected (not the top), their
        daughters going to the proto-language above each, where it was."""
        store = self.store
        refs = [Gtk.TreeRowReference.new(store, p) for p in self._selected()
                if store[p][self.PROTO] and p.get_depth() > 1]
        removed = [(store[ref.get_path()][self.NAME], store[ref.get_path()][self.VALUE],
                    Gtk.TreeRowReference.new(store, store.get_path(
                        store.iter_parent(store.get_iter(ref.get_path())))))
                   for ref in refs]
        for ref in refs:
            if not ref.valid():
                continue
            it = store.get_iter(ref.get_path())
            parent = store.iter_parent(it)
            index = ref.get_path().get_indices()[-1]
            daughters = [Gtk.TreeRowReference.new(store, child.path)
                         for child in store[it].iterchildren()]
            for offset, daughter in enumerate(daughters):
                self._copy(store.get_iter(daughter.get_path()), parent, index + 1 + offset)
            store.remove(store.get_iter(ref.get_path()))
        self.view.expand_all()
        self._refresh()
        for proto, filename, parent in removed:
            self._offer_to_delete(filename, proto, parent)

    def _copy(self, source, parent, index):
        """Insert a copy of the row source, and its daughters, under parent
        at index (-1: last); returns it."""
        store = self.store
        row = store.insert(parent, index, [store[source][c] for c in range(5)])
        for child in store[source].iterchildren():
            self._copy(child.iter, row, -1)
        return row

    def drop(self, paths, dest_path, position):
        """Move the rows at paths (Gtk.TreePaths) to dest_path (None: last
        under the top), position a Gtk.TreeViewDropPosition: into a
        proto-language, last among its daughters; next to a row, beside
        it. The top stays where it is, and a row does not go into itself.
        Returns whether anything moved."""
        store, root = self.store, self.store.get_iter_first()
        if dest_path is None:
            parent, index = root, -1
        else:
            target = store.get_iter(dest_path)
            parent = store.iter_parent(target)
            into = position in (Gtk.TreeViewDropPosition.INTO_OR_BEFORE,
                                Gtk.TreeViewDropPosition.INTO_OR_AFTER)
            if parent is None or (store[target][self.PROTO] and into):
                parent, index = target, -1
            else:
                index = dest_path.get_indices()[-1] + (
                    1 if position in (Gtk.TreeViewDropPosition.AFTER,
                                      Gtk.TreeViewDropPosition.INTO_OR_AFTER) else 0)
        parent_path = store.get_path(parent)
        paths = [p for p in paths if p.get_depth() > 1
                 and not (p == parent_path or p.is_ancestor(parent_path))]
        paths = [p for p in paths if not any(o != p and o.is_ancestor(p) for o in paths)]
        if not paths:
            return False
        refs = [Gtk.TreeRowReference.new(store, p) for p in paths]
        parent_ref = Gtk.TreeRowReference.new(store, parent_path)
        for offset, ref in enumerate(refs):
            self._copy(store.get_iter(ref.get_path()), store.get_iter(parent_ref.get_path()),
                       index + offset if index >= 0 else -1)
        for ref in refs:
            store.remove(store.get_iter(ref.get_path()))
        self.view.expand_all()
        self._refresh()
        return True

    def _on_drag_get(self, _view, _context, selection, _info, _time):
        selection.set(selection.get_target(), 8,
                      '\n'.join(p.to_string() for p in self._selected()).encode())

    def _on_drag_received(self, view, context, x, y, selection, _info, time):
        dest = view.get_dest_row_at_pos(x, y)
        path, position = dest if dest else (None, None)
        paths = [Gtk.TreePath.new_from_string(p)
                 for p in selection.get_data().decode().split('\n') if p]
        context.finish(self.drop(paths, path, position), False, time)
        view.stop_emission_by_name('drag-data-received')

    def _refresh_buttons(self):
        store = self.store
        paths = self._selected()
        self.new_proto_button.set_sensitive(self.project_path is not None
                                            and store.get_iter_first() is not None)
        if self._selected_languages():
            self.new_proto_button.set_label('Split Off…')
            self.new_proto_button.set_tooltip_text(
                'Reconstruct the languages selected as a subgroup, a proto-language of their own '
                'in a stage before the one above, with copies of its table')
        else:
            self.new_proto_button.set_label('New Proto-language')
            self.new_proto_button.set_tooltip_text(
                'An empty proto-language under the one selected (or the top): drag languages '
                'into it. Select languages to split them off instead')
        self.remove_proto_button.set_sensitive(
            any(store[p][self.PROTO] and p.get_depth() > 1 for p in paths))

    def _refresh(self):
        changed = bool(self.project_path) and self.changed()
        preset = self.preset()
        experiment = changed and self._experiment()
        self.changed_label.set_markup('<i>changed</i>' if changed else '')
        # Saved to the preset, an experiment would take its place: Save as Preset… instead
        self.save_button.set_visible(bool(changed and preset and not experiment))
        self.save_button.set_label(f'Save to {preset}' if preset else 'Save')
        self.save_as_button.set_sensitive(bool(self.project_path))
        style = self.save_as_button.get_style_context()
        if experiment:
            style.add_class('suggested-action')
            self.save_as_button.set_tooltip_text(
                f'Keep this as a preset of its own: {preset} stays as it is' if preset
                else 'Keep this as a preset')
        else:
            style.remove_class('suggested-action')
            self.save_as_button.set_tooltip_text(None)
        self.name_column.set_title('Tree' if self.is_tree() else 'Language')
        problems = self.problems()
        tableless = self._tableless()
        if tableless is not None:
            problems = [f'{self.store[tableless][self.NAME]} has no table of correspondences:']
        unrun = None if problems or self.project_path is None else self._first_unrun()
        if unrun is not None:       # not a problem: it is just not run
            proto, _columns = self._language_table(self.store, unrun)
            problems = [f'{self.store[unrun][self.NAME]} has no column in the table of {proto}, '
                        f'so it is not run:']
            self._fill_borrow_menu(unrun)
        self.borrow_button.set_visible(unrun is not None)
        self.problems_label.set_markup(problem_markup(problems[0] if problems else ''))
        for button in (self.empty_table_button, self.copy_button):
            button.set_visible(tableless is not None)
        self.copy_button.set_sensitive(bool(self.tables))
        self._refresh_buttons()
        if not self._loading:
            self.on_change()

    def _experiment(self):
        """Whether the rows try something the preset chosen (or none) does
        not have: a proto-language its tree has none of (a subgroup split
        off, say), or a table made in this session that it does not run."""
        if self.project_path is None:
            return False
        before = self._preset_setup(self.preset())
        known = set(before.tree or ())
        return any(row[self.PROTO] and (
            (self.is_tree() and row[self.NAME] not in known)
            or (self._made(row[self.VALUE])
                and not _uses(before, self._table_name(row[self.VALUE]))))
            for row in self._walk(self.store))

    def _suggested_name(self):
        """The name Save as Preset… starts with: for an experiment (see
        _experiment), the new subgroup whose table was made last, or with none,
        the new table made last (-2, -3, ... if a preset has that name); else
        the preset chosen."""
        preset = self.preset() or ''
        if not self._experiment():
            return preset
        before = self._preset_setup(self.preset())
        known = set(before.tree or ())
        protos = [row for row in self._walk(self.store) if row[self.PROTO]]
        subgroups = [row for row in protos
                     if row.path.get_depth() > 1 and row[self.NAME] not in known]
        tables = [row for row in protos if self._made(row[self.VALUE])
                  and not _uses(before, self._table_name(row[self.VALUE]))]
        made = list(MADE)

        def when(row):
            filename = os.path.join(self.project_path, row[self.VALUE]) if row[self.VALUE] else None
            return made.index(filename) if filename in MADE else -1
        if subgroups:
            name = max(subgroups, key=when)[self.NAME]
        elif tables:
            name = self._table_name(max(tables, key=when)[self.VALUE])
        else:
            return preset
        base = re.sub(r'[^\w-]', '_', name) or 'subgroup'
        name, n = base, 1
        while name in self.presets:
            n += 1
            name = f'{base}-{n}'
        return name

    # --- tables made for a proto-language ---------------------------------

    def _tableless(self):
        """The first proto-language with no table (an iter), or None."""
        if self.project_path is None:
            return None
        return next((row.iter for row in self._walk(self.store)
                     if row[self.PROTO] and not row[self.VALUE]), None)

    def _made(self, filename):
        return os.path.join(self.project_path, filename) in MADE

    def make_table(self, it, source=None):
        """Make a new table for the proto-language at it (see
        proto_tables.make_table): a copy of the table source (a name), or
        empty, with the canon of the table above it; and give it that.
        Returns its filename, or None if it could not be made."""
        if it is None:
            return None
        row = self.store[it]
        parent = self.store.iter_parent(it)
        beside = (self._table_name(self.store[parent][self.VALUE]) if parent is not None
                  else None) or self._table_name(row[self.VALUE]) or self._recon
        try:
            name = proto_tables.make_table(
                self.project_path, self.project_code, row[self.NAME],
                [child[self.NAME] for child in row.iterchildren()], source=source,
                beside=None if source else beside,
                protos=[child[self.NAME] for child in row.iterchildren() if child[self.PROTO]])
        except Exception as e:
            parent_window = self.get_toplevel()
            show_message(parent_window if parent_window.is_toplevel() else None,
                         'The table could not be made.', str(e), Gtk.MessageType.ERROR)
            self.after_dialog()
            return None
        path = os.path.join(self.project_path, proto_tables.table_filename(self.project_code, name))
        MADE[path] = os.path.getmtime(path)
        self._read_tables()
        for each in self._walk(self.store):
            if each[self.PROTO]:
                each[self.CHOICES] = self._table_menu()
        self._choose(row, self.tables[name])
        return self.tables[name]

    def _deletable(self, filename, but=None):
        """Whether filename is a table made in this session that nothing
        uses: no row (but the row but), no preset, not the project open."""
        if not filename or not self._made(filename):
            return False
        name = self._table_name(filename)
        return not (any(row[self.PROTO] and row[self.VALUE] == filename
                        and (but is None or row.path.to_string() != but.path.to_string()) for row in self._walk(self.store))
                    or filename in self.in_use()
                    or any(setup is not None and _uses(setup, name)
                           for setup in self.presets.values()))

    def _offer_to_delete(self, filename, proto, parent=None):
        """Once proto (a proto-language) is removed: delete the table
        filename made for it in this session, and, if it was split off
        with a copy made for the proto-language above it (parent, a row
        reference) that has no subgroup left, that copy too, giving that
        proto-language back its table, if the person says so and nothing
        else uses them."""
        files, restore = [], None
        if self._deletable(filename):
            files.append(filename)
        above = self.store[parent.get_path()] if parent is not None and parent.valid() else None
        if above is not None:
            copy = above[self.VALUE]
            split = SPLITS.get(os.path.join(self.project_path, copy)) if copy else None
            if (split and split[0] == proto and self._deletable(copy, but=above)
                    and not any(child[self.PROTO] for child in above.iterchildren())
                    and split[1] in self.tables.values()):
                files.append(copy)
                restore = (above[self.NAME], split[1])
        if not files:
            return
        paths = [os.path.join(self.project_path, f) for f in files]
        changed = any(os.path.getmtime(p) != MADE[p] for p in paths)
        if not self.confirm_delete(files, proto, changed=changed, restore=restore):
            return
        if restore:
            self._choose(above, restore[1])
        for path in paths:
            os.remove(path)
            del MADE[path]
            SPLITS.pop(path, None)
        self._read_tables()
        for row in self._walk(self.store):
            if row[self.PROTO]:
                row[self.CHOICES] = self._table_menu()
        self._refresh()

    def confirm_delete(self, filenames, proto, changed=False, restore=None):
        """Whether to delete filenames, made for proto; restore: (the
        proto-language above it, the table it gets back), if it was split
        off."""
        parent = self.get_toplevel()
        files = ' and '.join(filenames)
        dialog = Gtk.MessageDialog(
            transient_for=parent if parent.is_toplevel() else None, modal=True,
            message_type=Gtk.MessageType.QUESTION,
            text=f'Undo splitting off {proto}?' if restore else f'Delete {files} too?')
        dialog.format_secondary_text(
            (f'This deletes {files}, made for it in this session, and gives {restore[0]} back '
             f'{restore[1]}.' if restore else
             f'It was made for {proto} in this session, and nothing else uses it.')
            + (' One has been changed since it was made.' if changed and restore else
               ' It has been changed since it was made.' if changed else ''))
        dialog.add_button('Keep', Gtk.ResponseType.CANCEL)
        dialog.add_button('Undo Split' if restore else 'Delete',
                          Gtk.ResponseType.ACCEPT).get_style_context().add_class(
            'destructive-action')
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        answer = dialog.run()
        dialog.destroy()
        self.after_dialog()
        return answer == Gtk.ResponseType.ACCEPT

    # --- saving ----------------------------------------------------------

    def save(self):
        """Write the rows to the preset chosen (one that leaves the table
        to be chosen still does)."""
        preset = self.preset()
        if preset:
            setup, before = self.setup(), self._preset_setup(preset)
            if not before.table and not before.tree and not setup.tree:
                setup.table = None
            self.save_as(preset, setup)

    def save_as(self, name, setup=None):
        """Write the rows (or setup) as the preset name, and choose it."""
        setup = setup or self.setup()
        if not setup.as_dict():     # all languages, their own lexicons: say which
            setup = presets.RunSetup([row[self.NAME] for row in self._walk(self.store)
                                      if not row[self.PROTO]])
        presets.write_preset(self.project_path, self.project_code, name, setup)
        self._read_presets()
        self._fill_combo(name)
        self._refresh()

    def _ask_name(self):
        parent = self.get_toplevel()
        dialog = Gtk.Dialog(title='Save as Preset', transient_for=parent if parent.is_toplevel() else None,
                            modal=True)
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Save', Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        box = dialog.get_content_area()
        box.set_spacing(6)
        box.set_border_width(10)
        box.add(Gtk.Label(label=f'Saved as {self.project_code}.name.preset.toml in the project, '
                                f'for anyone who has it.', xalign=0))
        entry = Gtk.Entry(activates_default=True, placeholder_text='noOCS')
        entry.set_text(self._suggested_name())
        box.add(entry)
        if self.preset() and entry.get_text() != self.preset():
            box.add(wrapped_label(f'<small>{GLib.markup_escape_text(self.preset())} stays as it '
                                  f'is; give its name to save over it.</small>'))
        error = Gtk.Label(xalign=0)
        box.add(error)
        dialog.show_all()
        while dialog.run() == Gtk.ResponseType.OK:
            name = entry.get_text().strip()
            problem = presets.check_name(name)
            if problem is None and name in self.presets and name != self.preset():
                problem = f'There is a preset {name} already: choose it and click Save to change it.'
            if problem:
                error.set_markup(problem_markup(problem))
                continue
            try:
                self.save_as(name)
            except OSError as e:
                show_message(dialog, 'The preset could not be saved.', str(e), Gtk.MessageType.ERROR)
                continue
            break
        dialog.destroy()
        self.after_dialog()


def _uses(setup, name):
    """Whether setup (a RunSetup) runs the table name."""
    return (setup.table == name or name in setup.tables.values()
            or bool(setup.tree and name in setup.tree and name not in setup.tables))


class RunSetupButton(Gtk.MenuButton):
    """What the project open runs (run_setup_label). Clicked, it pops up
    menus of the project's MEL and fuzzy files above a RunSetupEditor, to
    change them there; Use These Settings calls apply(choice), which
    changes them in the project and returns whether it did. A choice, as
    the project chooser gives it too: {preset, setup (the RunSetup if
    changed from the preset, else None), run_setup (the RunSetup to read),
    recon, mel, fuzzy}."""

    def __init__(self, apply):
        super().__init__()
        self.apply = apply
        self.current = None         # (project_path, choice) run now
        self._shown = None          # what the popover showed when popped up
        self.set_tooltip_text('What the next run uses: its table or tree, which languages, '
                              'from which lexicons, and the MEL and fuzzy file. Click to '
                              'change them')
        content = Gtk.Box(spacing=4)
        self.label = Gtk.Label()
        content.pack_start(self.label, False, False, 0)
        content.pack_start(Gtk.Image.new_from_icon_name('pan-down-symbolic', Gtk.IconSize.BUTTON),
                           False, False, 0)
        content.show_all()
        self.add(content)

        # Not modal: a modal popover closes when a menu of its own (a
        # lexicon's, the presets') or the Save as Preset dialog opens. So
        # it closes with its buttons, or this one.
        self.popover = Gtk.Popover(modal=False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=8)
        files = Gtk.Box(spacing=6)
        self.mel_combo, self.fuzzy_combo = Gtk.ComboBoxText(), Gtk.ComboBoxText()
        self.mel_combo.set_tooltip_text('With a MEL (a list of meanings grouping glosses), only '
                                        'forms whose glosses share a meaning go into a set')
        self.fuzzy_combo.set_tooltip_text('With a fuzzy file, each form is tried as it is and '
                                          'as fuzzied')
        for name, combo in (('MEL:', self.mel_combo), ('Fuzzy:', self.fuzzy_combo)):
            files.pack_start(Gtk.Label(label=name), False, False, 0)
            files.pack_start(combo, False, False, 0)
            combo.connect('changed', lambda _combo: self._update())
        box.pack_start(files, False, False, 0)
        self.editor = RunSetupEditor(on_change=self._update)
        self.editor.after_dialog = self.popover.popup
        box.pack_start(self.editor, True, True, 0)
        buttons = Gtk.Box(spacing=6)
        self.use_button = make_clickable_button('Use These Settings', lambda _: self._use())
        self.use_button.set_tooltip_text('Run with these in place of what is open. The last '
                                         'run is kept, to compare the next with')
        buttons.pack_end(self.use_button, False, False, 0)
        buttons.pack_end(make_clickable_button('Cancel', lambda _: self.popover.popdown()),
                         False, False, 0)
        box.pack_start(buttons, False, False, 0)
        box.show_all()
        self.popover.add(box)
        self.popover.set_size_request(600, 480)
        self.popover.connect('show', self._on_show)
        self.set_popover(self.popover)
        self.set_current(None)

    def set_current(self, project_path, choice=None):
        """The project open (None: none) and what it runs, a choice (see
        the class) with its project's code under 'project'."""
        self.current = (project_path, dict(choice)) if project_path and choice else None
        self.label.set_text(run_setup_label(choice) if self.current else 'No project open')
        self.set_sensitive(self.current is not None)

    def _on_show(self, _popover):
        """Show what is run now, whatever was changed and not used before."""
        self._shown = None
        path, choice = self.current
        try:
            self.editor.load(path, choice['project'], choice.get('preset'), choice.get('setup'),
                             choice.get('recon'))
        except Exception as e:
            print(f'The run setup cannot be shown: {e}')
        for combo, suffix, chosen in ((self.mel_combo, 'mel.xml', choice.get('mel')),
                                      (self.fuzzy_combo, 'fuz.xml', choice.get('fuzzy'))):
            combo.remove_all()
            combo.append_text(NONE)
            names = presets.find_candidates(path, suffix, choice['project'])
            for name in names:
                combo.append_text(name)
            combo.set_active(names.index(chosen) + 1 if chosen in names else 0)
        self._shown = self._key(self.choice())
        self._update()

    def choice(self):
        """What the popover shows, as a choice (see the class)."""
        def name(combo):
            text = combo.get_active_text()
            return None if text in (None, NONE) else text
        run_setup = self.editor.setup()
        return {'preset': self.editor.preset(),
                'setup': run_setup if self.editor.changed() else None,
                'run_setup': run_setup, 'recon': self.editor.recon(),
                'mel': name(self.mel_combo), 'fuzzy': name(self.fuzzy_combo)}

    @staticmethod
    def _key(choice):
        return tuple(choice[k] for k in ('preset', 'run_setup', 'recon', 'mel', 'fuzzy'))

    def _update(self):
        if self._shown is not None:
            self.use_button.set_sensitive(not self.editor.problems()
                                          and self._key(self.choice()) != self._shown)

    def _use(self):
        choice = self.choice()
        self.popover.popdown()
        # later: applying them makes the window's widgets again, this one too
        GLib.idle_add(lambda: self.apply(choice) and False)
