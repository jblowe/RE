"""REgtk's MEL window: the project's MELs as a tree (each MEL above its
glosses), the attested forms the selected MEL matches, and the attested
glosses that no MEL matches. Glosses are moved by dragging them or with the
right-click menu; the edits go into the MEL file with File > Save Project.
mel_edit does the editing and the matching."""
import os
import threading

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib, Pango

import mel_edit
import new_project
from gtk_common import (Pane, ask_text, commit_on_focus_out, help_button,
                        make_clickable_button, plural, problem_markup, wrapped_label)

# Normalizing glosses may load WordNet, which two threads must not do at
# once: the MEL window's matching and a batch run's both take this lock.
NORMALIZE_LOCK = threading.Lock()


HINT = ('Drag a gloss onto a MEL to move it there, onto New MEL… (or below the '
        'last MEL) to make a new MEL of it, or onto the glosses in no MEL to take '
        'it out of its MEL; drag a MEL onto another to merge them. The list '
        'scrolls when you drag to its top or bottom edge. Right-click for more.')


class MelWindow(Gtk.Window):
    """attach_forms(view) gives a list of forms (whose column 3 holds the
    form) the form menu; on_change() is called after each edit; on_save()
    saves the project."""
    MEL, GLOSS = range(2)                # columns of self.store
    FREE_GLOSS, FREE_FORMS, FREE_LANGUAGES = range(3)   # of self.free

    def __init__(self, parent, document, lexicons, attach_forms=None,
                 on_change=lambda: None, on_save=None):
        super().__init__(title=f'MELs: {os.path.basename(document.filename)}',
                         transient_for=parent, destroy_with_parent=True)
        self.set_default_size(1100, 680)
        self.document, self.on_change = document, on_change
        self.languages = [lexicon.language for lexicon in lexicons]   # in the window's order
        self.matcher = None              # set once matching is done
        self._edited = set()             # MELs edited while matching ran
        self._pending = None             # what to show once matching is done
        self._gloss_matches = {}         # MEL gloss -> attested glosses it matches
        self._rows = {}                  # Mel -> its row (iter) in self.store
        self._drag = None                # (view, x, y, payload) of a press that may drag
        self._dragging = False           # the press has become a drag
        self._pointer = None             # (view, x, y) of the drag's last motion
        self._scrolling = None           # the timeout scrolling the tree in a drag
        self._renaming = None            # the row (path string) whose gloss is being renamed

        # -- the MELs ---------------------------------------------------------
        self.store = Gtk.TreeStore(object, str)
        for m in document.mels:
            self._add_row(m)
        self.filter_entry = Gtk.SearchEntry(placeholder_text='Filter MELs and glosses',
                                            width_chars=30)
        self.filter_entry.connect('changed', lambda _: self._refilter())
        self.filtered = self.store.filter_new()
        self.filtered.set_visible_func(self._visible)
        self.view = Gtk.TreeView(model=self.filtered)
        self.label_cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        self.label_cell.connect('edited', self._on_gloss_edited)
        self.label_cell.connect('editing-canceled', lambda _: setattr(self, '_renaming', None))
        commit_on_focus_out(self.label_cell,
                            lambda path, text: self._on_gloss_edited(self.label_cell, path, text))
        label_column = Gtk.TreeViewColumn('MEL', self.label_cell)
        label_column.set_cell_data_func(self.label_cell, self._render_label)
        label_column.set_expand(True)
        self.view.append_column(label_column)
        count_cell = Gtk.CellRendererText(xalign=1.0)
        count_column = Gtk.TreeViewColumn('Forms', count_cell)
        count_column.set_cell_data_func(count_cell, self._render_count)
        self.view.append_column(count_column)
        self.view.get_selection().connect('changed', lambda _: self._show_forms())
        self.view.connect('button-press-event', self._on_tree_button_press)
        mels_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scroller = Pane(vexpand=True)
        scroller.add(self.view)
        mels_box.pack_start(scroller, True, True, 0)
        buttons = Gtk.Box(spacing=4)
        self.new_mel_button = make_clickable_button('New MEL…', lambda _: self.ask_new_mel())
        buttons.add(self.new_mel_button)   # also a drop target: a new MEL of the gloss
        buttons.add(make_clickable_button('Remove', lambda _: self.remove_selected()))
        mels_box.pack_start(buttons, False, False, 0)

        # -- the forms of the selected MEL --------------------------------------
        self.forms = Gtk.ListStore(str, str, str, object)
        self.forms_view = Gtk.TreeView(model=self.forms)
        for i, title in enumerate(['Language', 'Form', 'Gloss']):
            column = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i)
            column.set_resizable(True)
            column.set_sort_column_id(i)
            self.forms_view.append_column(column)
        if attach_forms:
            attach_forms(self.forms_view)
        self.forms_label = Gtk.Label(xalign=0)

        # -- the glosses in no MEL ------------------------------------------------
        self.free = Gtk.ListStore(str, int, str)
        self.free_filtered = self.free.filter_new()
        self.free_filtered.set_visible_func(
            lambda model, row, *_: self._matches_filter([model[row][0]]))
        self.free_view = Gtk.TreeView(model=self.free_filtered)
        for i, title in enumerate(['Gloss', 'Forms', 'Languages']):
            cell = Gtk.CellRendererText(xalign=1.0 if i == 1 else 0.0)
            column = Gtk.TreeViewColumn(title, cell, text=i)
            column.set_resizable(True)
            self.free_view.append_column(column)
        self.free_view.get_selection().connect('changed', lambda _: self._show_free_forms())
        self.free_view.connect('button-press-event', self._on_free_button_press)
        self.free_label = Gtk.Label(xalign=0)

        right = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        right.pack1(_titled(self.forms_label, self.forms_view), resize=True, shrink=False)
        right.pack2(_titled(self.free_label, self.free_view), resize=True, shrink=False)
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.pack1(mels_box, resize=True, shrink=False)
        paned.pack2(right, resize=True, shrink=False)
        paned.set_position(560)

        top = Gtk.Box(spacing=8)
        top.pack_start(self.filter_entry, False, False, 0)
        self.spinner = Gtk.Spinner()
        top.pack_start(self.spinner, False, False, 0)
        self.status = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        top.pack_start(self.status, True, True, 0)
        self.help_button = help_button(GLib.markup_escape_text(HINT), 'mels')
        top.pack_end(self.help_button, False, False, 0)
        if on_save:
            top.pack_end(make_clickable_button('Save Project', lambda _: on_save()),
                         False, False, 0)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        box.pack_start(top, False, False, 0)
        box.pack_start(paned, True, True, 0)
        self.add(box)

        # dragging: glosses and MELs within the tree, glosses in no MEL into
        # it, and glosses out of it onto those (see press_row)
        for view in (self.view, self.free_view):
            view.add_events(Gdk.EventMask.BUTTON1_MOTION_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK)
            view.connect('button-press-event', self._on_drag_press)
            view.connect('motion-notify-event', self._on_drag_motion)
            view.connect('button-release-event', self._on_drag_release)

        self.connect('delete-event', lambda window, _event: window.hide_on_delete())
        self.destroyed = False
        self.connect('destroy', lambda _: setattr(self, 'destroyed', True))
        self.connect('key-press-event', self._on_key_press)
        self._update_status()
        self._show_forms()
        self._start_matching(lexicons)

    # -- matching (in a thread: seconds for a large project) ------------------

    def _start_matching(self, lexicons):
        self.spinner.start()

        def match():
            with NORMALIZE_LOCK:
                matcher = mel_edit.MelMatcher(lexicons)
                for m in list(self.document.mels):
                    matcher.matches(m)
            GLib.idle_add(self._matched, matcher)
        threading.Thread(target=match, daemon=True).start()

    def _matched(self, matcher):
        if self.destroyed:   # another project was opened meanwhile
            return False
        self.matcher = matcher
        for m in self._edited:           # edited while it ran
            matcher.update(m, deleted=m not in self.document.mels)
        self.spinner.stop()
        self._fill_free()
        self._show_forms()
        self.view.queue_draw()
        if self._pending:
            self._pending()
        return False

    def _gloss_matches_of(self, gloss):
        if gloss not in self._gloss_matches:
            self._gloss_matches[gloss] = self.matcher.glosses_matching([gloss])
        return self._gloss_matches[gloss]

    # -- the tree ------------------------------------------------------------------

    def _add_row(self, m, position=-1):
        row = self.store.insert(None, position, [m, None])
        for gloss in m.glosses:
            self.store.append(row, [m, gloss])
        self._rows[m] = row
        return row

    def _matches_filter(self, texts):
        wanted = self.filter_entry.get_text().strip().casefold()
        return not wanted or any(wanted in (text or '').casefold() for text in texts)

    def _visible(self, model, row, _data=None):
        m = model[row][self.MEL]
        return m is not None and self._matches_filter([m.id] + m.glosses)

    def _refilter(self):
        self.filtered.refilter()
        self.free_filtered.refilter()
        if self.filter_entry.get_text().strip():
            self.view.expand_all()

    def _render_label(self, column, cell, model, row, _data=None):
        m, gloss = model[row][self.MEL], model[row][self.GLOSS]
        # a gloss is editable only while it is renamed (see rename_gloss_at):
        # a press on an editable cell starts editing it, and no drag
        cell.set_property('editable', gloss is not None and
                          model.get_path(row).to_string() == self._renaming)
        if gloss is None:
            cell.set_property('markup', f'<b>{GLib.markup_escape_text(m.id or "")}</b>   '
                              + GLib.markup_escape_text(', '.join(m.glosses)))
        else:
            cell.set_property('text', gloss)

    def _render_count(self, column, cell, model, row, _data=None):
        if self.matcher is None:
            cell.set_property('text', '')
            return
        m, gloss = model[row][self.MEL], model[row][self.GLOSS]
        glosses = self.matcher.matches(m) if gloss is None else self._gloss_matches_of(gloss)
        cell.set_property('text', str(sum(len(self.matcher.forms[g]) for g in glosses)))

    def selected(self):
        """(Mel, gloss or None) of the selected row, or (None, None)."""
        model, row = self.view.get_selection().get_selected()
        return (model[row][self.MEL], model[row][self.GLOSS]) if row else (None, None)

    def _row_at(self, view, x, y):
        info = view.get_path_at_pos(int(x), int(y))
        if info is None:
            return None
        view.get_selection().select_path(info[0])
        return view.get_model()[info[0]]

    # -- the panes on the right -----------------------------------------------------

    def _show_forms(self):
        m, gloss = self.selected()
        self.forms.clear()
        if m is None:
            self.forms_label.set_markup('<b>Forms</b> (select a MEL or a gloss)')
            return
        what = f'MEL {m.id}' if gloss is None else f'the gloss “{gloss}”'
        if self.matcher is None:
            self.forms_label.set_markup(f'<b>Forms matching {GLib.markup_escape_text(what)}</b>')
            return
        glosses = self.matcher.matches(m) if gloss is None else self._gloss_matches_of(gloss)
        self._fill_forms(self.matcher.forms_of(glosses), what)

    def _show_free_forms(self):
        model, row = self.free_view.get_selection().get_selected()
        if row is not None and self.matcher is not None:
            gloss = model[row][self.FREE_GLOSS]
            self._fill_forms(self.matcher.forms[gloss], f'“{gloss}”, in no MEL')

    def _fill_forms(self, forms, what):
        self.forms.clear()
        for form in forms:
            self.forms.append([form.language, form.glyphs, form.gloss, form])
        self.forms_label.set_markup(f'<b>Forms matching {GLib.markup_escape_text(what)}</b> '
                                    f'({len(forms)})')

    def _fill_free(self):
        self.free.clear()
        counted = [(gloss, self.matcher.forms[gloss]) for gloss in self.matcher.unmatched()]
        for gloss, forms in sorted(counted, key=lambda gf: (-len(gf[1]), gf[0].casefold())):
            found = {form.language for form in forms}
            languages = [language for language in self.languages if language in found]
            self.free.append([gloss, len(forms), ', '.join(languages)])
        self.free_label.set_markup(f'<b>Glosses in no MEL</b> ({len(counted)}): '
                                   f'their forms go into no set')
        self._update_status()

    def _update_status(self):
        text = plural(len(self.document.mels), 'MEL')
        if self.matcher is None:
            text += ' · matching the lexicons’ glosses to them…'
        else:
            text += (f' · {len(self.matcher.forms)} glosses in the lexicons, '
                     f'{len(self.free)} in no MEL')
        self.status.set_text(text)

    # -- editing ----------------------------------------------------------------------

    def _edited_mels(self, *mels, deleted=()):
        """Bring the tree, the matching and the panes up to date after an edit."""
        for m in deleted:
            self.store.remove(self._rows.pop(m))
        for m in mels:
            row = self._rows[m]
            expanded = self.view.row_expanded(self._view_path(m)) if self._view_path(m) else True
            while self.store.iter_has_child(row):
                self.store.remove(self.store.iter_children(row))
            for gloss in m.glosses:
                self.store.append(row, [m, gloss])
            if expanded:
                self._expand(m)
        for m in list(mels) + list(deleted):
            if self.matcher is None:
                self._edited.add(m)
            else:
                self.matcher.update(m, deleted=m in deleted)
        if self.matcher is not None:
            self._fill_free()
        self._update_status()
        self._show_forms()
        self.view.queue_draw()
        self.on_change()

    def _view_path(self, m):
        path = self.filtered.convert_child_path_to_path(self.store.get_path(self._rows[m]))
        return path

    def _expand(self, m):
        path = self._view_path(m)
        if path is not None:
            self.view.expand_row(path, False)

    def show_mel(self, m, gloss=None):
        """Present the window with m (and its gloss, if given) selected."""
        self.present()
        if m not in self._rows:
            return
        if not self._visible(self.store, self._rows[m]):
            self.filter_entry.set_text('')
        path = self._view_path(m)
        self.view.expand_row(path, False)
        if gloss in m.glosses:
            path = self.filtered.convert_child_path_to_path(self.store.get_path(
                self.store.iter_nth_child(self._rows[m], m.glosses.index(gloss))))
        self.view.get_selection().select_path(path)
        self.view.scroll_to_cell(path, None, True, 0.3, 0.0)

    def show_gloss(self, gloss):
        """Present the window at the MEL an attested gloss matches, or at
        the gloss among those in no MEL."""
        def show():
            self._pending = None
            mels = self.matcher.mels_matching(gloss, self.document.mels)
            if mels:
                self.show_mel(mels[0], gloss)
                return
            self.filter_entry.set_text('')
            for row in self.free_filtered:
                if row[self.FREE_GLOSS] == gloss:
                    self.free_view.get_selection().select_iter(row.iter)
                    self.free_view.scroll_to_cell(row.path, None, True, 0.3, 0.0)
        self.present()
        if self.matcher is None:
            self._pending = show
        else:
            show()

    def new_mel(self, glosses, after=None):
        m = self.document.new_mel(glosses, after=after)
        self._add_row(m, self.document.mels.index(m))
        self._edited_mels(m)
        self.show_mel(m)
        return m

    def ask_new_mel(self, after=None):
        gloss = ask_text(self, 'New MEL', 'The new MEL’s first gloss:')
        if gloss:
            self.new_mel([gloss], after=after or self.selected()[0])

    def ask_add_gloss(self, m):
        gloss = ask_text(self, 'Add a Gloss', f'A gloss to add to MEL {m.id}:')
        if gloss and self.document.add_gloss(m, gloss):
            self._edited_mels(m)
            self.show_mel(m, gloss)

    def remove_gloss(self, m, gloss):
        self.document.remove_gloss(m, gloss)
        self._edited_mels(m)

    def delete_mel(self, m):
        self.document.delete_mel(m)
        self._edited_mels(deleted=[m])

    def remove_selected(self):
        m, gloss = self.selected()
        if m is not None and gloss is not None:
            self.remove_gloss(m, gloss)
        elif m is not None:
            self.delete_mel(m)

    def rename_gloss_at(self, path):
        """Start editing the gloss of the tree's row at path."""
        self._renaming = path.to_string()
        self.view.set_cursor(path, self.view.get_column(0), True)

    def _on_gloss_edited(self, _cell, path, text):
        self._renaming = None
        row = self.filtered[path]
        m, gloss = row[self.MEL], row[self.GLOSS]
        if gloss is not None and self.document.rename_gloss(m, gloss, text):
            self._edited_mels(m)

    def drop(self, payload, target):
        """Drop what payload names -- ('gloss', Mel, gloss), ('free', gloss)
        or ('mel', Mel) -- on the MEL target; None: below the MELs, which
        makes a new MEL of a gloss. Returns whether anything changed."""
        kind = payload[0]
        if kind == 'gloss':
            _, m, gloss = payload
            if target is None:
                self.document.remove_gloss(m, gloss)
                self._edited_mels(m)
                self.new_mel([gloss], after=m)
                return True
            if target is m:
                return False
            self.document.move_gloss(m, gloss, target)
            self._edited_mels(m, target)
            self.show_mel(target, gloss)
        elif kind == 'free':
            if target is None:
                self.new_mel([payload[1]])
                return True
            self.document.add_gloss(target, payload[1])
            self._edited_mels(target)
            self.show_mel(target, payload[1])
        elif kind == 'mel':
            m = payload[1]
            if target is None or target is m:
                return False
            self.document.merge(target, m)
            self._edited_mels(target, deleted=[m])
            self.show_mel(target)
        return True

    # -- dragging -------------------------------------------------------------------------

    # The window drags rows itself, from the press, motion and release of
    # the mouse button, rather than with GTK's drag and drop: on macOS that
    # does not drop into these (filtered) views, nor onto the glosses in no
    # MEL, and can leave a drag hanging, so that later presses are lost. A
    # press on a row notes what it would carry; moving past the drag
    # threshold with the button down makes it a drag (the view pressed gets
    # every motion until the release, wherever the pointer is); the release
    # drops it where the pointer is.

    def payload_at(self, view, x, y):
        """What a drag from view's row at x, y (bin window coordinates)
        would carry, for drop(), or None."""
        info = view.get_path_at_pos(int(x), int(y))
        if info is None:
            return None
        row = view.get_model()[info[0]]
        if view is self.free_view:
            return ('free', row[self.FREE_GLOSS])
        if row[self.GLOSS] is None:
            return ('mel', row[self.MEL])
        return ('gloss', row[self.MEL], row[self.GLOSS])

    def target_at(self, view, x, y):
        """Where a drag in view would drop at x, y (view's bin window
        coordinates, which may be outside it): ('tree', path or None, below
        the MELs), ('new',) on the New MEL… button, ('free',) or None."""
        wx, wy = view.convert_bin_window_to_widget_coords(int(x), int(y))
        for target in (self.new_mel_button, self.view, self.free_view):
            coordinates = view.translate_coordinates(target, wx, wy)   # None if unrelated
            if coordinates is None:
                continue
            tx, ty = coordinates
            allocation = target.get_allocation()
            if 0 <= tx < allocation.width and 0 <= ty < allocation.height:
                if target is self.free_view:
                    return ('free',)
                if target is self.new_mel_button:
                    return ('new',)
                dest = self.view.get_dest_row_at_pos(tx, ty)
                return ('tree', dest[0] if dest else None)
        return None

    def drop_on(self, target, payload):
        """Drop payload on target (see target_at): onto the MEL of the
        tree's row there (below the MELs: a new MEL), or onto the glosses in
        no MEL (a gloss: out of its MEL). Returns whether anything changed."""
        if target[0] == 'free':
            if payload[0] != 'gloss':
                return False
            self.remove_gloss(payload[1], payload[2])
            return True
        if target[0] == 'new':
            return self.drop(payload, None)
        path = target[1]
        return self.drop(payload, self.filtered[path][self.MEL] if path is not None else None)

    def _show_drop_target(self, target):
        path = target[1] if target and target[0] == 'tree' else None
        self.view.set_drag_dest_row(path, Gtk.TreeViewDropPosition.INTO_OR_AFTER)
        for kind, widget in (('free', self.free_view), ('new', self.new_mel_button)):
            if target and target[0] == kind:
                widget.drag_highlight()
            else:
                widget.drag_unhighlight()

    def _scroll_step(self):
        """How far to scroll the tree for the drag's pointer: up or down when
        it is near (or past) the tree's top or bottom edge, else 0."""
        view, x, y = self._pointer
        wx, wy = view.convert_bin_window_to_widget_coords(int(x), int(y))
        coordinates = view.translate_coordinates(self.view, wx, wy)
        if coordinates is None:
            return 0
        tx, ty = coordinates
        if not 0 <= tx < self.view.get_allocated_width():
            return 0
        top = self.view.convert_bin_window_to_widget_coords(0, 0)[1] + 24   # below the header
        bottom = self.view.get_allocated_height() - 24
        if ty < top:
            return -min(40, top - ty)
        if ty > bottom:
            return min(40, ty - bottom)
        return 0

    def _autoscroll(self):
        if not self._dragging or self._pointer is None or not self._scroll_step():
            self._scrolling = None
            return False
        adjustment = self.view.get_vadjustment()
        adjustment.set_value(max(adjustment.get_lower(),
                                 min(adjustment.get_value() + self._scroll_step(),
                                     adjustment.get_upper() - adjustment.get_page_size())))
        self._show_drop_target(self.target_at(*self._pointer))
        return True

    def _on_drag_press(self, view, event):
        if (event.type != Gdk.EventType.BUTTON_PRESS or event.button != 1
                or event.state & (Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK)):
            return False
        payload = self.payload_at(view, event.x, event.y)
        self._drag = (view, event.x, event.y, payload) if payload else None
        self._dragging = False
        return False    # the view selects the row as usual

    def _on_drag_motion(self, view, event):
        if self._drag is None or self._drag[0] is not view:
            return False
        if not event.state & Gdk.ModifierType.BUTTON1_MASK:   # the release was missed
            self._end_drag(view)
            return False
        _, x, y, payload = self._drag
        if not self._dragging:
            if not view.drag_check_threshold(int(x), int(y), int(event.x), int(event.y)):
                return False
            self._dragging = True
            view.get_bin_window().set_cursor(
                Gdk.Cursor.new_for_display(view.get_display(), Gdk.CursorType.FLEUR))
            self._status_before_drag = self.status.get_text()
            what = payload[2] if payload[0] == 'gloss' else (
                payload[1] if payload[0] == 'free' else f'MEL {payload[1].id}')
            self.status.set_text(f'Moving “{what}”: drop it on a MEL, below the MELs '
                                 f'for a new one, or on the glosses in no MEL')
        self._pointer = (view, event.x, event.y)
        self._show_drop_target(self.target_at(view, event.x, event.y))
        if self._scrolling is None and self._scroll_step():
            self._scrolling = GLib.timeout_add(50, self._autoscroll)
        return True

    def _end_drag(self, view):
        if self._dragging:
            view.get_bin_window().set_cursor(None)
            self._show_drop_target(None)
            self.status.set_text(self._status_before_drag)
        self._drag, self._dragging, self._pointer = None, False, None

    def _on_drag_release(self, view, event):
        if event.button != 1 or self._drag is None or self._drag[0] is not view:
            return False
        payload, dragging = self._drag[3], self._dragging
        target = self.target_at(view, event.x, event.y) if dragging else None
        self._end_drag(view)
        if target is not None:   # once the view has had the release: rows move
            GLib.idle_add(lambda: self.drop_on(target, payload) and False)
        return False    # the view sees the release too, or it would miss it

    # -- menus and keys --------------------------------------------------------------------

    def _on_tree_button_press(self, view, event):
        if not (event.type == Gdk.EventType.BUTTON_PRESS and event.triggers_context_menu()):
            return False
        row = self._row_at(view, event.x, event.y)
        items = [('New MEL…', lambda: self.ask_new_mel())]
        if row is not None and row[self.GLOSS] is None:
            m = row[self.MEL]
            items = [('Add a Gloss…', lambda: self.ask_add_gloss(m)),
                     ('New MEL…', lambda: self.ask_new_mel(after=m)),
                     None,
                     (f'Delete MEL {m.id}', lambda: self.delete_mel(m))]
        elif row is not None:
            m, gloss = row[self.MEL], row[self.GLOSS]
            path = row.path
            items = [('Rename Gloss', lambda: self.rename_gloss_at(path)),
                     ('Move to a New MEL', lambda: self.drop(('gloss', m, gloss), None)),
                     None,
                     (f'Remove from MEL {m.id}', lambda: self.remove_gloss(m, gloss))]
        _popup(items, view, event)
        return True

    def _on_free_button_press(self, view, event):
        if not (event.type == Gdk.EventType.BUTTON_PRESS and event.triggers_context_menu()):
            return False
        row = self._row_at(view, event.x, event.y)
        if row is None:
            return True
        gloss = row[self.FREE_GLOSS]
        items = [('New MEL of This Gloss', lambda: self.new_mel([gloss]))]
        m = self.selected()[0]
        if m is not None:
            items.append((f'Add to MEL {m.id}', lambda: self.drop(('free', gloss), m)))
        _popup(items, view, event)
        return True

    def _on_key_press(self, _window, event):
        if self.view.has_focus() and event.keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace):
            self.remove_selected()
            return True
        if self.view.has_focus() and event.keyval == Gdk.KEY_F2:   # rename the gloss
            model, row = self.view.get_selection().get_selected()
            if row is not None and model[row][self.GLOSS] is not None:
                self.rename_gloss_at(model.get_path(row))
                return True
        return False


def ask_new_mel_file(parent, project, directory, glosses):
    """Offer to start a MEL file for a project opened without one: with a
    MEL for each of glosses (the lexicons'), or none. Returns (filename,
    groups), groups being the glosses of each MEL, or None."""
    dialog = Gtk.Dialog(title='Start a MEL File', transient_for=parent, modal=True)
    dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
    dialog.add_button('Start the MEL File', Gtk.ResponseType.OK)
    dialog.set_default_response(Gtk.ResponseType.OK)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
    dialog.get_content_area().add(box)
    box.pack_start(wrapped_label(
        'This project was opened without a MEL. Start a MEL file for it?\n'
        '(To use a MEL file the project has already, choose it under <b>MEL:</b> '
        'in <b>File ▸ Open Project</b>.)'), False, False, 0)
    row = Gtk.Box(spacing=8)
    row.pack_start(Gtk.Label(label='Name:'), False, False, 0)
    entry = Gtk.Entry(activates_default=True)
    row.pack_start(entry, True, True, 0)
    box.pack_start(row, False, False, 0)
    file_label, problem = wrapped_label(), wrapped_label()
    box.pack_start(file_label, False, False, 0)
    box.pack_start(problem, False, False, 0)
    one_each = Gtk.RadioButton.new_with_label(
        None, f'A MEL for each gloss in the lexicons ({plural(len(glosses), "MEL")}): '
              f'then drag the glosses that mean the same into one MEL')
    none_yet = Gtk.RadioButton.new_with_label_from_widget(
        one_each, 'No MELs yet: until you add some, no forms go into sets')
    box.pack_start(one_each, False, False, 0)
    box.pack_start(none_yet, False, False, 0)

    def filename():
        return os.path.join(directory, f'{project}.{entry.get_text().strip()}.mel.xml')

    def check(_entry=None):
        reason = new_project.check_name(entry.get_text().strip(), 'Name')
        if not reason and os.path.exists(filename()):
            reason = (f'{os.path.basename(filename())} exists already: choose it under '
                      f'MEL: in File ▸ Open Project, or give another name.')
        file_label.set_markup('' if reason else
                              f'It will be <tt>{GLib.markup_escape_text(filename())}</tt>')
        problem.set_markup(problem_markup(reason))
        dialog.set_response_sensitive(Gtk.ResponseType.OK, reason is None)
    entry.connect('changed', check)
    name, n = 'hand', 2
    while os.path.exists(os.path.join(directory, f'{project}.{name}.mel.xml')):
        name, n = f'hand{n}', n + 1
    entry.set_text(name)
    dialog.show_all()
    answer = None
    if dialog.run() == Gtk.ResponseType.OK:
        groups = ([[gloss] for gloss in sorted(glosses, key=str.casefold)]
                  if one_each.get_active() else [])
        answer = (filename(), groups)
    dialog.destroy()
    return answer


def _titled(label, view):
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    box.pack_start(label, False, False, 0)
    scroller = Pane(vexpand=True)
    scroller.add(view)
    box.pack_start(scroller, True, True, 0)
    return box


def _popup(items, view, event):
    """A menu of (label, action) items; None is a separator."""
    menu = Gtk.Menu()
    for item in items:
        if item is None:
            menu.append(Gtk.SeparatorMenuItem())
            continue
        label, action = item
        menu_item = Gtk.MenuItem(label=label)
        menu_item.connect('activate', lambda _, action=action: action())
        menu.append(menu_item)
    menu.show_all()
    menu.attach_to_widget(view, None)
    menu.popup_at_pointer(event)
