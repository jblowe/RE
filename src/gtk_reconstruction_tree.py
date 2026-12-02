"""REgtk's reconstruction tree editor: the 'upstream' setting of the project
chooser (e.g. PIWR: PWR, it, scn; PWR: PIR, fr; PIR: es, pt, oldpt) as a
tree one builds with buttons or by dragging. reconstruction_tree converts
between the two."""
import os

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib, Pango

import reconstruction_tree
from utils import list_attested_languages
from gtk_common import (Pane, commit_on_focus_out, make_clickable_button, wrapped_label,
                        problem_markup)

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
        box.pack_start(wrapped_label(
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
        commit_on_focus_out(name_cell, lambda path, text: self._on_name_edited(name_cell, path, text))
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

        self.preview = wrapped_label()
        self.preview.set_selectable(True)
        box.pack_start(self.preview, False, False, 0)
        self.problems_label = wrapped_label()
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
        """The node of row, a Gtk.TreeModelRow."""
        return reconstruction_tree.Node(
            row[self.NAME], row[self.PROTO],
            [self._node(child) for child in row.iterchildren()])

    def nodes(self):
        return [self._node(row) for row in self.store]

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
        self.problems_label.set_markup(problem_markup('\n'.join(problems[:4])))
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
        tops = list(self.store)
        return tops[0].iter if len(tops) == 1 and tops[0][self.PROTO] else None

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
            node = self._node(self.store[source])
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
