"""The run setup editor: what a run reconstructs (presets.RunSetup), as a
tree. A run with one table is a proto-language, its table chosen beside
it, over the project's languages; a run in stages has a proto-language for
each stage, each with its table, holding its daughters (ROMANCE: PIWR over
PWR, it and scn; PWR over PIR and fr; PIR over es, pt and oldpt). Each
language has a box to tick (or not, to leave it out) and a menu of its
lexicons. Select languages and click New Proto-language to reconstruct
them in a stage of their own; drag rows to move them.

A menu of the project's presets is above the tree; a setup changed from
its preset can be saved as a preset, or used as it is. The project chooser
shows the editor, and remembers what a person chose in re_settings.toml;
in the main window, RunSetupButton pops it up, with the MEL and fuzzy
files, to change what the project open runs."""
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gdk, GLib, Gtk, Pango

import presets
import reconstruction_tree
from gtk_common import Pane, make_clickable_button, problem_markup, show_message

NONE = 'None'      # the menus' name for none: no preset, no MEL file, no fuzzy file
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
        self._recon = None          # the table of a setup that names none
        self.presets = {}           # name -> RunSetup (None if it cannot be read)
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
        column = Gtk.TreeViewColumn('Lexicon or table', value, text=self.VALUE, model=self.CHOICES)
        column.set_cell_data_func(value, self._render_value)
        column.set_expand(True)
        self.view.append_column(column)
        self.view.set_tooltip_text(
            'Untick a language to leave it out of the run; click a lexicon or table to '
            'choose another. Select languages and click New Proto-language to reconstruct '
            'them in a stage of their own; drag rows to move them; double-click a '
            'proto-language of a tree to rename it')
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
        self.new_proto_button = make_clickable_button('New Proto-language',
                                                      lambda _: self.new_proto_language())
        self.new_proto_button.set_tooltip_text(
            'A proto-language reconstructed from the languages selected (or from none yet: '
            'drag languages into it), in a stage before the one above it')
        self.remove_proto_button = make_clickable_button('Remove Proto-language',
                                                         lambda _: self.remove_proto_language())
        self.remove_proto_button.set_tooltip_text(
            'Its daughters go to the proto-language above it')
        buttons.pack_start(self.new_proto_button, False, False, 0)
        buttons.pack_start(self.remove_proto_button, False, False, 0)
        self.problems_label = Gtk.Label(xalign=0, wrap=True)
        buttons.pack_start(self.problems_label, True, True, 0)
        self.pack_start(buttons, False, False, 0)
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
            self.tables = presets.project_tables(project_path, project_code)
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
        menu = Gtk.ListStore(str)
        for f in self.tables.values():
            menu.append([f])
        return [False, name, self.tables.get(table, ''), menu, True]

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

    def _setup_of(self, store):
        rows = list(self._walk(store))
        if not rows:
            return presets.DEFAULT
        languages = [row for row in rows if not row[self.PROTO]]
        lexicons = {row[self.NAME]: row[self.VALUE] for row in languages
                    if row[self.VALUE] and row[self.VALUE] != self.own.get(row[self.NAME])}
        if not self.is_tree(store):
            run = [row[self.NAME] for row in languages if row[self.RUN]]
            return presets.RunSetup(None if len(run) == len(languages) else run, lexicons,
                                    self._table_name(rows[0][self.VALUE]))
        tree, tables = {}, {}
        for row in rows:
            if row[self.PROTO]:
                tree[row[self.NAME]] = [child[self.NAME] for child in row.iterchildren()
                                        if child[self.PROTO] or child[self.RUN]]
                table = self._table_name(row[self.VALUE])
                if table and table != row[self.NAME]:
                    tables[row[self.NAME]] = table
        return presets.RunSetup(None, lexicons, None, tree, tables)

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
        return self._setup_of(store)

    def problems(self):
        """Why the rows cannot be run; [] if they can."""
        if self.project_path is None:
            return []
        setup = self.setup()
        if not setup.tree:
            found = [] if setup.table else ['The project has no table of correspondences.']
            if setup.languages == []:
                found.append('No language is ticked.')
            return found
        found = presets.tree_problems(setup.tree, list(self.lexicons))
        found += [f'{row[self.NAME]} has no table of correspondences.'
                  for row in self._walk(self.store) if row[self.PROTO] and not row[self.VALUE]]
        return found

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
        cell.set_property('style', Pango.Style.ITALIC if model[it][self.PROTO]
                          else Pango.Style.NORMAL)

    # --- editing ---------------------------------------------------------

    def _on_preset_chosen(self, _combo):
        if not self._loading:
            self.apply(self._preset_setup(self.preset()))

    def _on_toggled(self, _cell, path):
        row = self.store[path]
        if not row[self.PROTO]:
            row[self.RUN] = not row[self.RUN]
            self._refresh()

    def _on_value_chosen(self, _cell, path, chosen):
        row = self.store[path]
        row[self.VALUE] = row[self.CHOICES].get_value(chosen, 0)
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
        # a proto-language that used its own table, or the one chosen, takes the new name's
        if self._table_name(row[self.VALUE]) in (row[self.NAME], self._recon) and text in self.tables:
            row[self.VALUE] = self.tables[text]
        row[self.NAME] = text
        self._refresh()

    def _selected(self):
        _model, paths = self.view.get_selection().get_selected_rows()
        return paths

    def new_proto_language(self, name=None):
        """A proto-language over the languages selected, where the first
        of them was (or, with none selected, an empty one under the
        proto-language selected, or the top); returns its row (an iter)."""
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
            names = {row[self.NAME] for row in self._walk(store)}
            n = 1
            while f'Proto{n}' in names:
                n += 1
            name = f'Proto{n}'
        moved = [Gtk.TreeRowReference.new(store, p) for p in languages]
        table = name if name in self.tables else self._recon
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
        if self.view.get_realized():
            self.view.set_cursor(store.get_path(new), self.name_column, True)
        return new

    def remove_proto_language(self):
        """Remove the proto-languages selected (not the top), their
        daughters going to the proto-language above each, where it was."""
        store = self.store
        refs = [Gtk.TreeRowReference.new(store, p) for p in self._selected()
                if store[p][self.PROTO] and p.get_depth() > 1]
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
        self.remove_proto_button.set_sensitive(
            any(store[p][self.PROTO] and p.get_depth() > 1 for p in paths))

    def _refresh(self):
        changed = bool(self.project_path) and self.changed()
        preset = self.preset()
        self.changed_label.set_markup('<i>changed</i>' if changed else '')
        self.save_button.set_visible(bool(changed and preset))
        self.save_button.set_label(f'Save to {preset}' if preset else 'Save')
        self.save_as_button.set_sensitive(bool(self.project_path))
        self.name_column.set_title('Tree' if self.is_tree() else 'Language')
        problems = self.problems()
        self.problems_label.set_markup(problem_markup(problems[0] if problems else ''))
        self._refresh_buttons()
        if not self._loading:
            self.on_change()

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
        if self.preset():
            entry.set_text(self.preset())
        box.add(entry)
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
