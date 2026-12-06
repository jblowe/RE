"""REgtk's Sets pane: the sets of a run, or with a run's families
(morphology.families) the families of a level above the word, each holding
its sets (SetsWidget)."""
import collections

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib

import RE
import mel
import morphology
from gtk_common import (Pane, TreeRows, dim_markup, link_color, link_markup, name_unshared,
                        plural, unshared_option, show_filled, mel_text, object_row_key)


def _has_mel(form):
    """Whether form is a set or a family with a MEL that has glosses."""
    return (isinstance(form, (RE.ProtoForm, morphology.Family)) and form.mel is not None
            and bool(form.mel.glosses))

WORD = 'word'     # SetsWidget.mode: the sets themselves, not families

class SetsWidget(Gtk.Box):
    """The sets of a run, or with a run's families (morphology.families),
    the families of a level above the word, each holding its sets.

    on_mel_clicked(mel): a click on a set's MEL; on_entry_activated(family
    or set): a family's row double-clicked, or a set's or a family's "Read
    its dictionary entry"."""
    # The store's columns: the text of the first column; the correspondence
    # ids; the number of attestations; the MEL or meaning; the
    # correspondences (or rules) the ids are of; the language; the form,
    # set or family; a note after the text, in grey
    COLUMNS = (str, str, int, str, object, object, object, str)

    def __init__(self,
                 on_id_clicked=lambda l, id: None,
                 form_actions=None,
                 on_mel_clicked=None,
                 on_entry_activated=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = Pane(vexpand=True)

        self.store = Gtk.TreeStore(*self.COLUMNS)
        self.mode = WORD           # or the name of a level of the families shown
        self.proto_lexicon = None
        self.families = None       # {level name: [Family]} of the last run, or None
        self.morphology = None
        self._differ = {}          # id(family) -> whether its reflexes' meanings differ
        self._places = {}          # mode -> where the view was in it (see _place)

        # --- Search bar ---
        search_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        label = Gtk.Label(label="Filter by attested:")
        label.set_halign(Gtk.Align.START)
        self.pack_start(search_box, False, False, 6)

        # What is shown: the sets, or (when the run made families) the
        # families of a level, chosen in a popover at the end of the bar
        self.level_buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.hide_single = Gtk.CheckButton(label='Hide families that have only one set', active=False)
        self.hide_single.set_tooltip_text(
            'A family that holds one set, and no reflex outside it, says no more than '
            'the set does: tick to hide those')
        self.hide_single.connect('toggled', lambda _: (self.filter.refilter(),
                                                      self.update_result_count()))
        # reflexes in no set, in a family only as their stem (or root) matches
        self.hide_unshared, self.unshared_note = unshared_option(
            lambda: (self._refill_in_place(), self.update_result_count()))
        self.nest = Gtk.CheckButton(label='Show stem families inside root families', active=True)
        self.nest.connect('toggled', lambda _: self._refill_in_place())
        choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=10)
        choices.pack_start(Gtk.Label(label='Show', xalign=0), False, False, 0)
        choices.pack_start(self.level_buttons, False, False, 0)
        choices.pack_start(Gtk.Separator(), False, False, 0)
        choices.pack_start(self.hide_unshared, False, False, 0)
        choices.pack_start(self.unshared_note, False, False, 0)
        choices.pack_start(self.hide_single, False, False, 0)
        choices.pack_start(self.nest, False, False, 0)
        choices.show_all()
        self.level_label = Gtk.Label(label='Sets ▾')
        self.level_button = Gtk.MenuButton(popover=Gtk.Popover())
        self.level_button.get_popover().add(choices)
        self.level_button.add(self.level_label)
        self.level_button.set_tooltip_text(
            'Show the sets, or the families of a level above the word: the sets '
            'whose reconstructions share a stem or a root')
        self.level_button.show_all()
        self.level_button.set_no_show_all(True)
        self.level_button.set_visible(False)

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
        search_box.pack_start(self.level_button, False, False, 0)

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
                color = link_color(view)
                cell.set_property("markup", ' '.join(
                    link_markup(c_str, color, monospace=True) for c_str in text.split()))
            else:
                cell.set_property("text", text)

        # a set's MEL: its id, a link to it in the MEL window, then its glosses
        def mel_cell_fun(column, cell, model, iter_, data=None):
            form = model.get_value(iter_, 6)
            if on_mel_clicked and _has_mel(form):
                cell.set_property("markup",
                    link_markup(form.mel.id, link_color(view)) + '  '
                    + GLib.markup_escape_text(', '.join(form.mel.glosses)))
            elif isinstance(form, morphology.Family) and self._differ.get(id(form)):
                cell.set_property("markup", GLib.markup_escape_text(model.get_value(iter_, 3))
                                  + '  ' + dim_markup('meanings differ'))
            else:
                cell.set_property("text", model.get_value(iter_, 3))

        # a family in bold; a note after the text in grey
        def text_cell_fun(column, cell, model, iter_, data=None):
            markup = GLib.markup_escape_text(model.get_value(iter_, 0))
            if isinstance(model.get_value(iter_, 6), morphology.Family):
                markup = f'<b>{markup}</b>'
            note = model.get_value(iter_, 7)
            cell.set_property("markup", markup + '  ' + dim_markup(note) if note else markup)

        for (i, column_name) in enumerate(['Reconstructions', 'IDs', '# attestations', 'mel']):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(column_name, renderer, text=i)
            column.set_sort_column_id(i)
            column.set_resizable(True)
            column.renderer = renderer
            if column_name == 'Reconstructions':
                column.set_cell_data_func(renderer, text_cell_fun)
                self.text_column = column
            elif column_name == 'IDs':
                column.set_cell_data_func(renderer, id_cell_fun)
                self.ids_column = column
            elif column_name == 'mel':
                column.set_cell_data_func(renderer, mel_cell_fun)
                self.mel_column = column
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
                    if col is self.mel_column and on_mel_clicked:
                        form = view.get_model()[path][6]
                        if _has_mel(form):
                            on_mel_clicked(form.mel)
                            return True
                    if col is not self.ids_column:
                        return False
                    model = view.get_model()
                    iter_ = model.get_iter(path)
                    text = model.get_value(iter_, 1)
                    target = model.get_value(iter_, 4)
                    if target is None:
                        return False

                    # FIXME: This code is such a giant hack.

                    markup = ' '.join(link_markup(c_str, monospace=True)   # as drawn
                                      for c_str in text.split())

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
                if (col is self.ids_column and target is not None) or (
                        col is self.mel_column and on_mel_clicked
                        and _has_mel(model.get_value(iter_, 6))):
                    window.set_cursor(Gdk.Cursor.new(Gdk.CursorType.HAND2))
                    return False
                window.set_cursor(None)  # reset
            return False

        def on_row_activated(view, path, column):
            family = view.get_model()[path][6]
            if isinstance(family, morphology.Family) and on_entry_activated:
                on_entry_activated(family)

        view.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        view.connect("button-press-event", on_button_press)
        view.connect("motion-notify-event", on_motion_notify)
        view.connect("row-activated", on_row_activated)
        if form_actions:
            form_actions.attach(view, object_row_key(6), sets_widget=self,
                                row_items=self._row_items)
        self.on_entry_activated = on_entry_activated

    def _find(self, wanted):
        """The view's path of the first row whose object wanted(object) is
        true: a set; or a family, a family or set in it, or a reconstruction
        of that set (not deeper); or None."""
        deepest = 0 if self.mode == WORD else 2 + self._depth(self.mode)

        def search(parent, depth):
            child = self.store.iter_children(parent)
            while child is not None:
                if wanted(self.store.get_value(child, 6)):
                    return child
                if depth < deepest:
                    found = search(child, depth + 1)
                    if found is not None:
                        return found
                child = self.store.iter_next(child)
            return None
        found = search(None, 0)
        if found is None:
            return None
        filtered = self.filter.convert_child_path_to_path(self.store.get_path(found))
        return self.sorted.convert_child_path_to_path(filtered) if filtered is not None else None

    def _find_anywhere(self, wanted):
        """_find, in the Sets if the families shown do not have it."""
        path = self._find(wanted)
        if path is None and self.mode != WORD:
            self.set_mode(WORD)
            path = self._find(wanted)
        return path

    def show_set(self, proto_form):
        """Clear the filter and select the set of proto_form, scrolled to: in
        the families shown, if one has it, or else in the Sets."""
        for entry in (self.lang_entry, self.form_entry, self.gloss_entry):
            entry.set_text('')
        self.filter.refilter()
        self.update_result_count()
        path = self._find_anywhere(lambda obj: obj is proto_form)
        if path is None:
            return False
        self.view.expand_to_path(path)
        self.view.get_selection().select_path(path)
        self.view.scroll_to_cell(path, None, True, 0.2, 0)
        toplevel = self.get_toplevel()
        if isinstance(toplevel, Gtk.Window):
            toplevel.present()
        return True

    def update_result_count(self):
        total = sum(1 for _ in self.store)
        filtered = sum(1 for row in self.filter if self._filter_func(self.filter, row.iter))
        self.result_label.set_text(f"{filtered} / {total} results")

    def _filter_func(self, model, iter_, data=None):
        form = model.get_value(iter_, 6)
        if (isinstance(form, morphology.Family) and model.iter_parent(iter_) is None
                and not self._shown_family(form)):
            return False

        lang_query = self.lang_entry.get_text().strip().lower()
        form_query = self.form_entry.get_text().strip().lower()
        gloss_query = self.gloss_entry.get_text().strip().lower()

        if (lang_query == '' and form_query == '' and gloss_query == ''):
            return True

        if isinstance(form, (RE.ProtoForm, morphology.Family)):
            attested = (form.attested_support if isinstance(form, RE.ProtoForm)
                        else form.attested)
            for support in attested:
                if ((lang_query == '' or (lang_query in support.language.lower()))
                    and
                    (form_query == '' or (form_query in support.glyphs.lower()))
                    and
                    (gloss_query == '' or (gloss_query in support.gloss.lower()))):
                    return True
            return False

        return True

    def _row_names(self, iter_):
        """A row of the store as it can be found again after another run:
        the (text, ids, MEL) of it and of each row above it."""
        names = []
        while iter_ is not None:
            names.append(tuple(self.store.get(iter_, 0, 1, 3)))
            iter_ = self.store.iter_parent(iter_)
        return tuple(reversed(names))

    def _store_iter(self, path):
        """The store's iter of a path of the view (sorted and filtered), or None."""
        filtered = self.sorted.convert_path_to_child_path(path)
        child = self.filter.convert_path_to_child_path(filtered) if filtered is not None else None
        return self.store.get_iter(child) if child is not None else None

    def _view_path(self, names):
        """The view's path of the row named names (see _row_names), or None."""
        if not names:
            return None
        iter_ = None
        for name in names:
            child = self.store.iter_children(iter_)
            while child is not None and tuple(self.store.get(child, 0, 1, 3)) != name:
                child = self.store.iter_next(child)
            if child is None:
                return None
            iter_ = child
        filtered = self.filter.convert_child_path_to_path(self.store.get_path(iter_))
        return self.sorted.convert_child_path_to_path(filtered) if filtered is not None else None

    def _place(self):
        """Where the view is: the sets expanded, the row selected, the first
        row in view (by their names) and how far it is from the top, and how
        far the view is scrolled."""
        expanded = []
        self.view.map_expanded_rows(lambda _view, path: expanded.append(self._row_names(self._store_iter(path))))
        model, selected = self.view.get_selection().get_selected()
        visible = self.view.get_visible_range()
        return {'expanded': expanded,
                'selected': self._row_names(self._store_iter(model.get_path(selected)))
                            if selected is not None else None,
                'first': self._row_names(self._store_iter(visible[0])) if visible else None,
                'offset': self.view.get_background_area(visible[0], None).y if visible else 0,
                'scrolled': self.window.get_vadjustment().get_value()}

    def _restore_place(self, place):
        """Put the view back where _place found it, as far as the rows are still there."""
        for names in place['expanded']:
            path = self._view_path(names)
            if path is not None:
                self.view.expand_row(path, False)
        if place['selected']:
            path = self._view_path(place['selected'])
            if path is not None:
                self.view.get_selection().select_path(path)

        def scroll():
            path = self._view_path(place['first']) if place['first'] else None
            adjustment = self.window.get_vadjustment()
            if path is not None:   # that row as far from the top as it was
                adjustment.set_value(adjustment.get_value() + self.view.get_background_area(path, None).y
                                     - place['offset'])
            else:
                adjustment.set_value(place['scrolled'])
            return False
        GLib.idle_add(scroll)   # once the rows are laid out

    def populate(self, proto_lexicon, families=None, morph=None):
        """Show the sets of a run, and its families ({level name: [Family]},
        made with the morphology morph) if it made any. After another run of
        the same proto-language, the sets or families shown still are, those
        that were expanded or selected still are, and the view is scrolled
        as it was."""
        language = getattr(proto_lexicon, 'language', None)
        same = len(self.store) and language == getattr(self, '_language', None)
        place = self._place() if same else None
        if not same:
            self._places = {}
        self._language = language
        self.proto_lexicon, self.families, self.morphology = proto_lexicon, families, morph
        self._index_families()
        if not families or self.mode not in families:
            self.mode = WORD
        self._build_levels()
        self._fill()
        if place is not None:
            self._restore_place(place)

    def _index_families(self):
        """For the menus: the families of each set, and the families above
        each family."""
        self._families_of = collections.defaultdict(list)   # id(set) -> [Family]
        self._above = collections.defaultdict(list)         # id(family) -> [Family]
        for families in (self.families or {}).values():
            for family in families:
                for _, proto_forms in morphology.family_sets(family):
                    for proto_form in proto_forms:
                        self._families_of[id(proto_form)].append(family)
                for child in morphology.subfamilies(family):
                    self._above[id(child)].append(family)

    def _row_items(self, model, iter_):
        """What a set's or a family's row adds to its menu: the families it
        is in or holds, and its entry in the Etymological Dictionary."""
        obj = model.get_value(iter_, 6)
        if isinstance(obj, morphology.Family):
            items = []
            if self.on_entry_activated:
                items.append(('Read its dictionary entry',
                              lambda: self.on_entry_activated(obj)))
            for other in self._above[id(obj)]:
                items.append((f'Show its {other.level} family {morphology.key_text(other.display)}',
                              lambda other=other: self.show_family(other, obj)))
            for child in morphology.subfamilies(obj)[:12]:
                if child.compound:      # (shown inside obj, as in each of its roots)
                    items.append((f'Show its compound {morphology.key_text(child.display)}',
                                  lambda child=child: self.show_family(obj, child)))
                else:
                    items.append((f'Show its {child.level} family '
                                  f'{morphology.key_text(child.display)}',
                                  lambda child=child: self.show_family(child)))
            title = ('Compound' if obj.compound else f'{obj.level.capitalize()} family')
            return (f'{title} {morphology.key_text(obj.display)}', items)
        if isinstance(obj, RE.ProtoForm):
            items = []
            if self.on_entry_activated:
                items.append(('Read its dictionary entry', lambda: self.on_entry_activated(obj)))
            if self.families and self.mode != WORD:
                items.append(('Show it among the Sets', lambda: (self.set_mode(WORD),
                                                                 self.show_set(obj))))
            for family in self._families_of[id(obj)]:
                items.append((f'Show its {family.level} family {morphology.key_text(family.display)}',
                              lambda family=family: self.show_family(family, obj)))
            return (f'Set *{obj.glyphs}', items) if items else None
        return None

    def show_family(self, family, member=None):
        """Show the families of family's level, family expanded and
        selected, or member in it (a set or a family below it) if given."""
        if not self.families or family.level not in self.families:
            return False
        holders = getattr(self, '_above', {}).get(id(family))
        if family.compound and member is None and holders:
            return self.show_family(holders[0], family)     # (in each of its roots' families)
        for entry in (self.lang_entry, self.form_entry, self.gloss_entry):
            entry.set_text('')
        self.set_mode(family.level)
        if self.hide_unshared.get_active() and not morphology.kept(family, self._in_sets()):
            self.hide_unshared.set_active(False)
        if self.hide_single.get_active() and not self._worth(family):
            self.hide_single.set_active(False)
        self.filter.refilter()
        self.update_result_count()
        path = self._find(lambda obj: obj is family)
        if path is None:
            return False
        self.view.collapse_all()
        self.view.expand_row(path, False)
        target = path
        if member is not None:
            found = self._find_in(self.sorted.get_iter(path), member)
            if found is not None:
                target = self.sorted.get_path(found)
                self.view.expand_to_path(target)
        self.view.get_selection().select_path(target)
        self.view.scroll_to_cell(target, None, True, 0.2, 0)
        toplevel = self.get_toplevel()
        if isinstance(toplevel, Gtk.Window):
            toplevel.present()
        return True

    def _find_in(self, parent, member):
        """The view's iter of member (a family, or a set, or one alike: with
        the same reflexes) among the rows under parent, or None."""
        child = self.sorted.iter_children(parent)
        while child is not None:
            obj = self.sorted.get_value(child, 6)
            if obj is member or (isinstance(obj, RE.ProtoForm) and isinstance(member, RE.ProtoForm)
                                 and obj.attested_support == member.attested_support):
                return child
            if isinstance(obj, morphology.Family):
                found = self._find_in(child, member)
                if found is not None:
                    return found
            child = self.sorted.iter_next(child)
        return None

    def set_mode(self, mode):
        """Show the sets (WORD) or the families of a level."""
        if mode == self.mode or (mode != WORD and mode not in (self.families or {})):
            return
        self._places[self.mode] = self._place()
        self.mode = mode
        self._sync_levels()
        self._fill()
        if self._places.get(mode):
            self._restore_place(self._places[mode])

    def _build_levels(self):
        """The choices of what to show: the sets, and the families of each
        level the run made, each with what it sets aside."""
        for child in self.level_buttons.get_children():
            self.level_buttons.remove(child)
        self._level_buttons = {}
        group = None
        for mode in [WORD] + list(self.families or ()):
            button = Gtk.RadioButton(label=self._mode_title(mode), group=group)
            about = self._about(mode)
            button.set_tooltip_text(about)
            button.set_active(mode == self.mode)
            button.connect('toggled', lambda b, mode=mode: b.get_active() and self.set_mode(mode))
            group = group or button
            self._level_buttons[mode] = button
            self.level_buttons.pack_start(button, False, False, 0)
            label = Gtk.Label(xalign=0, margin_start=26, wrap=True, max_width_chars=40)
            label.set_markup(dim_markup(about))
            self.level_buttons.pack_start(label, False, False, 0)
            button.show()
            label.show()
        self.level_button.set_visible(bool(self.families))
        self._sync_levels()

    @staticmethod
    def _mode_title(mode):
        return 'Sets' if mode == WORD else f'{mode.capitalize()} families'

    def _depth(self, mode):
        """How many levels of families are below mode's (0 for the lowest)."""
        return list(self.families or ()).index(mode) if mode != WORD else 0

    def _held(self, mode):
        """What a family of mode holds: 'set', or the level below's 'stem family'."""
        depth = self._depth(mode)
        return 'set' if depth == 0 else f'{list(self.families)[depth - 1]} family'

    def _about(self, mode):
        """What a level's families are: the sets, or the families of the level
        below, alike but for the slots the level sets aside."""
        if mode == WORD:
            return 'The sets of the run'
        levels = {level.name: i for i, level in enumerate(self.morphology.levels)}
        i = levels[mode]
        aside = self.morphology.levels[i - 1].slots - self.morphology.levels[i].slots
        order = morphology.canon_slots(self.morphology.canon)
        aside = sorted(aside, key=lambda slot: (order.index(slot) if slot in order else len(order), slot))
        held = self._held(mode)
        return f'{held[:-1] + "ies" if held.endswith("y") else held + "s"} alike but for {", ".join(aside)}'

    def _sync_levels(self):
        """The level's button pressed, the hide option saying what it hides,
        and the columns titled for the level."""
        button = getattr(self, '_level_buttons', {}).get(self.mode)
        if button is not None and not button.get_active():
            button.set_active(True)
        self.hide_single.set_sensitive(self.mode != WORD)
        self.hide_unshared.set_sensitive(self.mode != WORD)
        self.unshared_note.set_sensitive(self.mode != WORD)
        if self.mode != WORD:
            depth = self._depth(self.mode)
            name_unshared(self.hide_unshared, self.unshared_note,
                          'word' if depth == 0 else list(self.families)[depth - 1], self.mode)
            held = self._held(self.mode)
            self.hide_single.set_label(f'Hide {self.mode} families that have only one {held}')
            self.hide_single.set_tooltip_text(
                f'A {self.mode} family that holds one {held}, and no reflex outside it, '
                f'says no more than the {held} does: tick to hide those')
        # families inside families: at a level above the lowest
        depth = self._depth(self.mode)
        self.nest.set_sensitive(depth > 0)
        below = list(self.families or ())[depth - 1] if depth > 0 else 'stem'
        above = self.mode if depth > 0 else 'root'
        self.nest.set_label(f'Show {below} families inside {above} families')
        self.nest.set_tooltip_text(
            f'Unticked, a {above} family holds its sets, as a {below} family does, '
            f'and not the {below} families they are in')
        self.level_label.set_text(f'{self._mode_title(self.mode)} ▾')
        self.text_column.set_title('Reconstructions' if self.mode == WORD
                                   else self._mode_title(self.mode))
        self.mel_column.set_title('mel' if self.mode == WORD else 'Meaning')

    def _fill(self):
        # a fresh store, shown once it is filled (see show_filled)
        self.store = Gtk.TreeStore(*self.COLUMNS)
        self._rows = TreeRows(self.store)
        self._differ = {}
        if self.proto_lexicon is not None:
            if self.mode == WORD:
                for form in self.proto_lexicon.forms:
                    self._form_row(None, form, None)
            else:
                for family in self.families[self.mode]:
                    self._family_row(family)
        self._rows.put_in()
        self.filter, self.sorted = show_filled(self.view, self.store, self._filter_func,
                                               self.sorted)
        if self.proto_lexicon is not None:
            self.update_result_count()

    def _refill_in_place(self):
        """The rows made again, the view kept where it was."""
        place = self._place() if self.proto_lexicon is not None else None
        self._fill()
        if place:
            self._restore_place(place)

    def _worth(self, family):
        """Whether family holds more than one thing of the level below (a
        set, or a family), or reflexes none of them has (but for those in
        no set, if they are hidden)."""
        return morphology.interesting(family, self._unshared_hidden())

    def _in_sets(self):
        """The attested forms of the run's sets (morphology.in_sets)."""
        found = getattr(self, '_in_sets_of', (None, None))
        if found[0] is not self.proto_lexicon:
            found = self._in_sets_of = (self.proto_lexicon, morphology.in_sets(
                getattr(self.proto_lexicon, 'forms', ())))
        return found[1]

    def _unshared_hidden(self):
        """The attested forms of the run's sets if the reflexes in no set
        are hidden (see unshared_option), else None."""
        return self._in_sets() if self.hide_unshared.get_active() else None

    def _shown_family(self, family):
        """Whether a family of the level shown is shown, as the Hide options
        have it."""
        in_sets = self._unshared_hidden()
        if in_sets is not None and not morphology.kept(family, in_sets):
            return False
        return not self.hide_single.get_active() or self._worth(family)

    def _family_row(self, family, parent=None, above=None):
        """A family, then what it holds: the families of the level below,
        or its sets, each as its analysis (*kortŭk-ŭjĭ), and the reflexes
        none of those has, each under the reconstruction it joins by as a
        set's are. A family that is its one family below (a root that is
        its one stem) holds what that holds; with Show … inside unticked, a
        family holds the sets of the families below it. Inside above (a
        stem in a root), it and its sets are shown by the analyses that put
        them in both: under √ko, the stem *ok- is *o-ko."""
        meanings, differ = morphology.family_meaning(family)
        self._differ[id(family)] = differ
        below = morphology.subfamilies(family)
        lower = [child for child in below if not child.compound]
        flat = bool(lower) and not self.nest.get_active()
        in_sets = self._unshared_hidden()
        held = (len(morphology.family_sets(family)) if flat
                else morphology.groups(family, in_sets))
        what = ((f'{lower[0].level} family', f'{lower[0].level} families') if lower and not flat
                else ('set', 'sets'))
        compounds = 0 if flat else sum(1 for child in morphology.compounds_in(family)
                                       if in_sets is None or morphology.kept(child, in_sets))
        count = ', '.join(([plural(held - compounds, *what)] if held > compounds else []) +
                          ([plural(compounds, 'compound')] if compounds else []))
        # its keys, as a set's reconstructions are shown: its other
        # reconstructions after the first (√ᴬalje ~ √ᴬaʰlje), as the
        # dictionary has them
        keys = ([family.display] + list(family.alternatives) if above is None else
                morphology.keys_under(family, above, self.morphology))
        key = ' ~ '.join(map(morphology.key_text, keys[:2])) + (' ~ …' if len(keys) > 2 else '')
        row = self._rows.append(parent, [key, '', len(family.attested),
                                         morphology.meaning_text(meanings), None, None,
                                         family, count if held > 1 else ''])
        meaning = morphology.meaning_text(meanings)
        if flat:
            self._family_contents(family, row, meaning, flat=True)
        elif morphology.one_below(family) is not None:
            self._family_contents(below[0], row, meaning, above=family)
            self._family_contents(family, row, meaning, own_only=True)
        else:
            self._family_contents(family, row, meaning, above=above)

    def _family_contents(self, family, row, family_meaning, own_only=False, flat=False,
                         above=None):
        """Under row, what family holds (see _family_row), but only the
        reflexes it joins if own_only; flat: the sets of the families
        below it, not them, and its reflexes in none of those; above: the
        family it is in, as in _family_row."""
        in_sets = self._unshared_hidden()
        below = [] if own_only or flat else [
            child for child in morphology.subfamilies(family)
            if in_sets is None or morphology.kept(child, in_sets)]
        sets = ([] if own_only else
                morphology.family_sets(family) if flat else morphology.word_sets(family))
        for child in below:
            if not child.compound:
                self._family_row(child, row, above=family)
        rows = []
        for child in below:     # a compound among the sets, by its roots: √ᴬbalje √ᴮbjaː
            if child.compound:
                key = morphology.keys_under(child, family, self.morphology)[0]
                rows.append((key.replace(morphology.RADICAL, ''), 0, 'compound', child))
        for attested, proto_forms in sets:
            shown = morphology.set_shown(family, proto_forms, self.morphology, above)
            rows.append((shown[0][0], len(proto_forms), 'set',
                         (shown, sorted(proto_forms, key=lambda pf: (len(pf.glyphs), pf.glyphs)))))
        reflexes = morphology.in_no_set(family) if flat else family.joined
        if in_sets is not None:
            reflexes = reflexes & in_sets
        for attested, joined in morphology.joined_sets(family, self.morphology, reflexes, above):
            rows.append((joined[0][0], len(joined), 'joined', (attested, joined)))
        for _, _, kind, item in sorted(rows, key=lambda r: (r[0], r[1], r[2])):
            if kind == 'compound':
                self._family_row(item, row, above=family)
                continue
            if kind == 'joined':
                self._joined_set_row(row, *item, family_meaning=family_meaning)
                continue
            shown, proto_forms = item
            first = shown[0][2]
            # a set's meaning, where it is not the family's: its reflexes'
            # glosses, as the family's are (not its MEL's: family_meaning)
            mel = morphology.meaning_text(morphology.glosses(first.attested_support))
            if mel == family_meaning:
                mel = ''
            text = ' ~ '.join(f'*{display}' for display, _, _ in shown[:2]) + (
                ' ~ …' if len(shown) > 2 else '')
            note = ', '.join(shown[0][1])
            if len(proto_forms) == 1:
                self._form_row(row, first, None, text=text, mel=mel, note=note)
                continue
            # a set of several reconstructions: each below it
            note = (note + ' · ' if note else '') + f'{len(proto_forms)} reconstructions'
            set_row = self._rows.append(row, [text, '', len(first.attested_support), mel,
                                              None, first.language, first, note])
            for proto_form in proto_forms:   # each by its own analysis, if it is in the family
                how = (morphology.set_analysis(family, proto_form, exact=True) if above is None
                       else morphology.split_in_both(family, above, proto_form.correspondences))
                self._form_row(set_row, proto_form, None,
                               text=f'*{self.morphology.display(*how) if how else proto_form.glyphs}',
                               mel='', note=', '.join(morphology.functions(how[1])) if how else '')

    def _joined_set_row(self, parent, attested, joined, family_meaning=''):
        """The reconstructions a family joins reflexes by, in no set: shown
        as a set of them is, several reconstructions each below one row."""
        mel = morphology.meaning_text(morphology.glosses(attested))
        mel = '' if mel == family_meaning else mel
        if len(joined) == 1:
            self._joined_row(parent, *joined[0], mel=mel)
            return
        displays = list(dict.fromkeys(f'*{display}' for display, _, _, _ in joined))
        note = ', '.join(joined[0][1])
        row = self._rows.append(parent, [
            ' ~ '.join(displays[:2]) + (' ~ …' if len(displays) > 2 else ''), '',
            len(attested), mel, None, getattr(self.proto_lexicon, 'language', None), None,
            (note + ' · ' if note else '') + f'{len(joined)} reconstructions'])
        for one in joined:
            self._joined_row(row, *one, mel='')

    def _joined_row(self, parent, display, functions, cs, forms, mel=''):
        """A reconstruction a family joins reflexes by: shown as a set's is,
        its reflexes below it."""
        language = getattr(self.proto_lexicon, 'language', None)
        attested = frozenset().union(*(form.attested_support for form in forms))
        row = self._rows.append(parent, [
            f'*{display}', ' '.join(RE.correspondences_as_ids(cs).split()) if cs else '',
            len(attested), mel, cs, language, None, ', '.join(functions)])
        for form in forms:
            self._form_row(row, form, language)

    def _form_row(self, parent, form, parent_language, text=None, mel=None, note=''):
        if isinstance(form, RE.ProtoForm):
            language = form.language
            row = self._rows.append(
                parent=parent,
                row=[text or ('*' + form.glyphs if parent is None else str(form)),
                     ' '.join(RE.correspondences_as_ids(form.correspondences).split()),
                     len(form.attested_support),
                     mel_text(form.mel) if mel is None else mel,
                     form.correspondences,
                     language,
                     form,
                     note])
            for supporting_form in form.sorted_supporting_forms():
                self._form_row(row, supporting_form, language)
        elif isinstance(form, RE.AlternateForm):
            if isinstance(form.actual, RE.ModernForm):
                row = self._rows.append(parent=parent, row=[text or str(form), '', 0, '', None,
                                                            parent_language,
                                                            form, note])
            else:
                raise Exception('Unimplemented: Alternate form for stage0/Meso-form!')
        elif isinstance(form, RE.ModernForm):
            row = self._rows.append(parent=parent, row=[text or str(form), '', 0, '', None,
                                                        parent_language,
                                                        form, note])
        elif isinstance(form, RE.Stage0Form):
            row = self._rows.append(parent=parent, row=[text or str(form), '', 0, '', None,
                                                        parent_language,
                                                        form, note])
            last_applied = None
            ids = None
            for (stage, rules_applied) in form.history:
                if last_applied:
                    self._rows.append(parent=row,
                                      row=["> *" + stage,
                                           f"{ids}",
                                           0,
                                           "",
                                           last_applied,
                                           parent_language,
                                           form, ''])
                last_applied = rules_applied
                ids = " ".join([rule.id for rule in rules_applied])
            self._rows.append(parent=row,
                              row=["> " + str(form.modern),
                                   f"{ids}",
                                   0,
                                   "",
                                   last_applied,
                                   parent_language,
                                   form, ''])
        else:
            raise Exception('Why is there no form here?')

    def scroll_to_form(self, form):
        """Scroll and select the row with the given form: in the families
        shown, if one has it, or else in the Sets."""
        path = self._find_anywhere(lambda obj: obj == form)
        if path is None:
            return False
        if path.get_depth() > 1:   # a set in a family
            parent = path.copy()
            parent.up()
            self.view.expand_to_path(parent)
        self.view.scroll_to_cell(path, None, True, 0.5, 0.0)
        self.view.set_cursor(path)
        return True
