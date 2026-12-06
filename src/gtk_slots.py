"""The slot grid of REgtk's morphology editor: a table's morphology's slots,
how often each occurs, which levels keep it, and its form, with the morph
canon made from them (SlotGrid, in REgtk's MorphologyWidget)."""
import re

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib, Pango
import regex

import morphology
from gtk_common import dim_markup, editable_text_cell, make_clickable_button


class _GridLevel:
    """A level above the word, as the slot grid has it: renamed in place."""
    def __init__(self, name):
        self.name = name


class SlotGrid(Gtk.Box):
    """The slots of a morphology, a row each in the order they come: how
    often each occurs, which levels keep it (a column of boxes a level),
    and its Form: for ROOT its shape, for another slot
    how bound its morphs are (edited in a popover). ROOT is always there:
    it occurs once, every level keeps it, and it is not renamed or removed.
    The morph canon is made from the rows and shown below them; a table's
    canon that is a pattern (groups, alternatives) is kept as it is, the
    rows then only listing its slots."""
    NAME, OCCURS, KEPT = range(3)
    HOW_OFTEN = [('', 'once'), ('?', 'optional'), ('*', 'any number'), ('+', 'one or more')]

    def __init__(self, morph, on_change=lambda: None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.on_change = on_change
        self.on_slots_changed = lambda names: None   # the slots' names, in order
        self.on_rename = lambda old, new: None
        self._kinds = dict(morph.kinds) if morph is not None else {}
        # a slot's shape (<slot shape="…">) and how bound its morphs are (<slot
        # bound="…">: only what is not an affix alone), shown in the Form column
        self._shapes = dict(getattr(morph, 'shapes', {})) if morph is not None else {}
        self._bounds = dict(getattr(morph, 'bounds', {})) if morph is not None else {}
        self._pattern = None       # the canon typed in, when the rows cannot say it
        self._loading = True
        self.store = Gtk.ListStore(str, str, object)
        if morph is None:
            self.levels = [_GridLevel(level.name) for level in morphology.default_levels([], {})]
            self.store.append([morphology.ROOT, '', set(self.levels)])
        else:
            declared = [l for l in morph.declared_levels if l.name != morphology.WORD]
            levels = declared or morphology.default_levels(morph.slots, morph.kinds)
            self.levels = [_GridLevel(level.name) for level in levels]
            kept_by = {slot: {grid for grid, level in zip(self.levels, levels)
                              if slot in level.slots or slot == morphology.ROOT}
                       for slot in morph.slots}
            sequence = morphology.canon_sequence(morph.canon)
            if sequence is None:
                self._pattern = morph.canon
                sequence = [(slot, '') for slot in morph.slots]
            for slot, occurs in sequence:
                self.store.append([slot, occurs, set(kept_by.get(slot, ()))])

        self.view = Gtk.TreeView(model=self.store, reorderable=True)
        self.view.set_tooltip_text('Drag a slot up or down to change the order the slots come in')
        self._build_columns()
        self.view.connect('button-release-event', self._clicked)
        self.view.connect('row-activated', lambda view, path, column:
                          column is self._form_column and self.edit_form(path))
        frame = Gtk.Frame()      # a few rows: all shown, not scrolled
        frame.add(self.view)
        self.pack_start(frame, False, False, 0)

        buttons = Gtk.Box(spacing=4)
        buttons.add(make_clickable_button('Add slot', lambda _: self.add_slot()))
        self.remove_button = make_clickable_button('Remove slot', lambda _: self.remove_slot())
        buttons.add(self.remove_button)
        self.view.get_selection().connect('changed', self._selected)
        buttons.add(make_clickable_button('Add level', lambda _: self.add_level()))
        self.pack_start(buttons, False, False, 0)

        self.canon_label = Gtk.Label(xalign=0, selectable=True, margin_start=4)
        self.pack_start(self.canon_label, False, False, 0)
        self.message = Gtk.Label(xalign=0)
        self.pack_start(self.message, False, False, 0)
        for signal in ('row-inserted', 'row-changed', 'row-deleted', 'rows-reordered'):
            self.store.connect(signal, lambda *_: self._changed())
        self._loading = False
        self._show_canon()

    # ── what it shows ────────────────────────────────────────────────────────

    def _build_columns(self):
        for column in self.view.get_columns():
            self.view.remove_column(column)
        name = editable_text_cell(self._rename_slot, value=lambda path: self.store[path][self.NAME])
        column = Gtk.TreeViewColumn('Slot', name)
        column.set_cell_data_func(name, self._name_cell)
        self.view.append_column(column)

        choices = Gtk.ListStore(str, str)
        for key, label in self.HOW_OFTEN:
            choices.append([key, label])
        occurs = Gtk.CellRendererCombo(model=choices, text_column=1, has_entry=False)
        occurs.connect('edited', self._set_occurs)
        column = Gtk.TreeViewColumn('Occurs', occurs)
        column.set_cell_data_func(occurs, self._occurs_cell)
        column.set_min_width(110)
        self.view.append_column(column)

        word = Gtk.CellRendererToggle(active=True, activatable=False, sensitive=False)
        column = Gtk.TreeViewColumn('Word', word)
        column.set_alignment(0.5)
        self.view.append_column(column)
        column.get_button().set_tooltip_text('A word keeps every slot')
        for level in self.levels:
            kept = Gtk.CellRendererToggle()
            kept.connect('toggled', self._toggle, level)
            column = Gtk.TreeViewColumn(level.name.capitalize(), kept)
            column.set_cell_data_func(kept, self._kept_cell, level)
            column.set_alignment(0.5)
            column.set_clickable(True)
            column.connect('clicked', lambda column, level=level: self._edit_level(column, level))
            self.view.append_column(column)
            column.get_button().set_tooltip_text(
                f'Whether {level.name} families keep the slot. Click to rename or remove '
                f'the level')

        form = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, max_width_chars=40)
        column = Gtk.TreeViewColumn('Form', form)
        column.set_cell_data_func(form, self._form_cell)
        column.set_expand(True)
        self.view.append_column(column)
        column.get_button().set_tooltip_text(
            'How a slot\'s morphs stand: inside their word (affix), beyond a = (clitic), '
            'beyond a space (word). ROOT\'s: the shape of its syllable types. Click a slot\'s '
            'Form to change it')
        self._form_column = column

    def _name_cell(self, column, cell, model, iter_, data=None):
        slot = model[iter_][self.NAME]
        root = slot == morphology.ROOT
        cell.set_property('markup', f'<b>√ {slot}</b>' if root else GLib.markup_escape_text(slot))
        cell.set_property('editable', not root)

    def _occurs_cell(self, column, cell, model, iter_, data=None):
        labels = dict(self.HOW_OFTEN)
        root = model[iter_][self.NAME] == morphology.ROOT
        cell.set_property('text', '' if self._pattern else labels.get(model[iter_][self.OCCURS], ''))
        cell.set_property('editable', self._pattern is None and not root)
        cell.set_property('sensitive', not root)

    def _kept_cell(self, column, cell, model, iter_, level):
        root = model[iter_][self.NAME] == morphology.ROOT
        cell.set_property('active', root or level in model[iter_][self.KEPT])
        cell.set_property('activatable', not root)
        cell.set_property('sensitive', not root)

    def _form_cell(self, column, cell, model, iter_, data=None):
        cell.set_property('markup', self.form_markup(model[iter_][self.NAME].strip()))

    def form_markup(self, slot):
        """What a slot's Form cell shows: ROOT's shape, another slot's
        degrees of how bound its morphs are, greyed as an affix alone,
        which every slot is unless it says otherwise."""
        if not slot:
            return ''
        if slot == morphology.ROOT:
            shape = self._shapes.get(slot, '')
            return f'<tt>{GLib.markup_escape_text(shape)}</tt>' if shape else dim_markup('any')
        bound = self._bounds.get(slot, morphology.AFFIX)
        text = ' · '.join(degree for degree in morphology.BOUNDS if degree in bound)
        return dim_markup(text) if bound == morphology.AFFIX else GLib.markup_escape_text(text)

    def _show_canon(self):
        self.canon_label.set_markup(dim_markup('Canon') + '   '
                                    + GLib.markup_escape_text(self.canon()))
        self.canon_label.set_tooltip_text(
            'Made from the slots above' if self._pattern is None else
            'The table\'s canon, a pattern with groups or alternatives, kept as it is: '
            'the slots above are its slots')

    def _changed(self):
        if self._loading:
            return
        if self._pattern is None:
            self._show_canon()
        self.on_slots_changed(self.slot_names())
        self.on_change()

    # ── edits ────────────────────────────────────────────────────────────────

    def slot_names(self):
        return [name for name in (row[self.NAME].strip() for row in self.store) if name]

    def _rename_slot(self, path, text):
        new, old = text.strip(), self.store[path][self.NAME]
        if new == old or old == morphology.ROOT:
            return
        if new and not re.fullmatch(morphology.SLOT_NAME, new):
            self.message.set_text(f'A slot\'s name is letters, digits, _ and . : not "{new}"')
            return
        if new in self.slot_names():
            self.message.set_text(f'There is a slot {new} already')
            return
        self.message.set_text('')
        if self._pattern is not None and old:
            self._pattern = re.sub(rf'(?<![\w.]){re.escape(old)}(?![\w.])', new, self._pattern)
            self._show_canon()
        self.store[path][self.NAME] = new
        for kept in (self._shapes, self._bounds):
            if old in kept:
                value = kept.pop(old)
                if new:
                    kept[new] = value
        if old and new:
            self.on_rename(old, new)

    def _set_occurs(self, cell, path, label):
        keys = {label: key for key, label in self.HOW_OFTEN}
        if self.store[path][self.NAME] == morphology.ROOT:
            return                              # once, in every word
        if label in keys and self.store[path][self.OCCURS] != keys[label]:
            self.store[path][self.OCCURS] = keys[label]

    def set_shape(self, slot, text):
        text = text.strip()
        if text != self._shapes.get(slot, ''):
            if text:
                self._shapes[slot] = text
            else:
                self._shapes.pop(slot, None)
            self._changed()
            self.view.queue_draw()

    def set_bound(self, slot, degrees):
        """How bound a slot's morphs are: of morphology.BOUNDS, one or more."""
        degrees = frozenset(degrees)
        if degrees != self._bounds.get(slot, morphology.AFFIX):
            if degrees == morphology.AFFIX:
                self._bounds.pop(slot, None)
            else:
                self._bounds[slot] = degrees
            self._changed()
            self.view.queue_draw()

    def _toggle(self, cell, path, level):
        """Keep or drop a slot at a level: a level keeps no slot the one
        below it drops, so the levels below keep it too, or those above
        drop it."""
        kept = set(self.store[path][self.KEPT])
        i = self.levels.index(level)
        if level in kept:
            kept -= set(self.levels[i:])
        else:
            kept |= set(self.levels[:i + 1])
        self.store[path][self.KEPT] = kept

    def add_slot(self, name=''):
        """A slot after the one selected (or last), kept by every level but
        the coarsest, its name being typed."""
        _, selected = self.view.get_selection().get_selected()
        row = [name, '?', set(self.levels[:-1])]
        iter_ = (self.store.insert_after(selected, row) if selected is not None
                 else self.store.append(row))
        if not name and self.get_realized():
            self.view.set_cursor(self.store.get_path(iter_), self.view.get_column(0), True)
        return iter_

    def remove_slot(self):
        _, selected = self.view.get_selection().get_selected()
        if selected is None:
            return
        slot = self.store[selected][self.NAME].strip()
        if slot == morphology.ROOT:
            return                              # always there
        self.store.remove(selected)
        if slot not in self.slot_names():
            self._shapes.pop(slot, None)
            self._bounds.pop(slot, None)

    def _selected(self, selection):
        _, selected = selection.get_selected()
        root = selected is not None and self.store[selected][self.NAME] == morphology.ROOT
        self.remove_button.set_sensitive(not root)
        self.remove_button.set_tooltip_text('ROOT is in every morphology' if root else None)

    def add_level(self, name=None):
        """A level above the others, keeping ROOT alone; its name is asked."""
        names = {level.name for level in self.levels}
        n = len(self.levels) + 1
        while name is None or name in names:
            name, n = f'level{n}', n + 1
        level = _GridLevel(name)
        self.levels.append(level)
        self._build_columns()
        self._changed()
        if self.get_realized():
            self._edit_level(self.view.get_columns()[2 + len(self.levels)], level)
        return level

    def rename_level(self, level, name):
        name = name.strip()
        if not name or name == morphology.WORD or any(
                other.name == name for other in self.levels if other is not level):
            self.message.set_text(f'A level needs a name of its own: not "{name}"')
            return False
        self.message.set_text('')
        if name != level.name:
            level.name = name
            self._build_columns()
            self._changed()
        return True

    def remove_level(self, level):
        self.levels.remove(level)
        for row in self.store:
            row[self.KEPT] = set(row[self.KEPT]) - {level}
        self._build_columns()
        self._changed()

    def _clicked(self, view, event):
        if event.button == 1 and event.window == view.get_bin_window():
            hit = view.get_path_at_pos(int(event.x), int(event.y))
            if hit is not None and hit[1] is self._form_column:
                self.edit_form(hit[0])
        return False

    def edit_form(self, path):
        """A popover at a slot's Form: ROOT's shape,
        another slot's degrees of how bound its morphs are. None for a
        slot with no name yet."""
        iter_ = self.store.get_iter(path)
        slot = self.store[iter_][self.NAME].strip()
        if not slot:
            return None
        popover = Gtk.Popover(relative_to=self.view)
        if self.view.get_realized():
            area = self.view.get_cell_area(self.store.get_path(iter_), self._form_column)
            at = Gdk.Rectangle()
            at.x, at.y = self.view.convert_bin_window_to_widget_coords(area.x, area.y)
            at.width, at.height = area.width, area.height
            popover.set_pointing_to(at)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=10)
        title = Gtk.Label(xalign=0)
        box.pack_start(title, False, False, 0)
        if slot == morphology.ROOT:
            title.set_markup(dim_markup(f'√ {slot}’s shape'))
            shape = self._root_form(box)
        else:
            title.set_markup(dim_markup(f'{slot}’s morphs may stand'))
            shape = self._bound_form(box, slot)
        popover.add(box)
        box.show_all()
        if self.view.get_realized():
            popover.popup()
            if shape is not None:   # the cursor at its end: a key typed adds to it
                shape.grab_focus_without_selecting()
                shape.set_position(-1)
        return popover

    def _root_form(self, box):
        shape = Gtk.Entry(text=self._shapes.get(morphology.ROOT, ''), width_chars=36,
                          placeholder_text='C+VC*|VC+')
        shape.set_tooltip_text('The pattern the syllable types of a root\'s correspondences '
                               'must make, written as the syllable canon is, in the letters of '
                               'the Syllable column: ..+ is two segments or more, C+VC*|VC+ a '
                               'vowel and a consonant')
        monospace = Gtk.CssProvider()
        monospace.load_from_data(b'entry { font-family: monospace; }')
        shape.get_style_context().add_provider(monospace,
                                               Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        box.pack_start(shape, False, False, 0)
        message = Gtk.Label(xalign=0, wrap=True, max_width_chars=48, no_show_all=True)
        box.pack_start(message, False, False, 0)

        def changed(_=None):
            """A shape that cannot be read says so, and is kept as typed
            (the table is not saved with it)."""
            self.set_shape(morphology.ROOT, shape.get_text())
            try:
                regex.compile(shape.get_text().strip())
                message.set_text('')
            except regex.error as e:
                message.set_text(f'The shape cannot be read: {e}')
            message.set_visible(bool(message.get_text()))
        shape.connect('changed', changed)
        changed()
        return shape

    def _bound_form(self, box, slot):
        bound = self._bounds.get(slot, morphology.AFFIX)
        boxes = {}
        for degree, where in zip(morphology.BOUNDS,
                                 ('inside their word', 'beyond a =', 'beyond a space')):
            label = Gtk.Label()
            label.set_markup(f'{GLib.markup_escape_text(where)}   {dim_markup(degree)}')
            boxes[degree] = Gtk.CheckButton(active=degree in bound)
            boxes[degree].add(label)
            box.pack_start(boxes[degree], False, False, 0)

        def toggled(_=None):
            chosen = frozenset(d for d, b in boxes.items() if b.get_active())
            for degree, b in boxes.items():     # one at least
                b.set_sensitive(chosen != {degree})
            self.set_bound(slot, chosen)
        for b in boxes.values():
            b.connect('toggled', toggled)
        toggled()

    def _edit_level(self, column, level):
        """A popover under a level's header, to rename or remove it."""
        popover = Gtk.Popover(relative_to=column.get_button())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        entry = Gtk.Entry(text=level.name)
        entry.connect('activate', lambda _: self.rename_level(level, entry.get_text())
                      and popover.popdown())
        remove = Gtk.Button(label=f'Remove the level')
        remove.connect('clicked', lambda _: (popover.popdown(), self.remove_level(level)))
        box.pack_start(Gtk.Label(label='Level name', xalign=0), False, False, 0)
        box.pack_start(entry, False, False, 0)
        box.pack_start(remove, False, False, 0)
        popover.add(box)
        box.show_all()
        popover.popup()
        entry.grab_focus()

    # ── what it says ─────────────────────────────────────────────────────────

    def canon(self):
        if self._pattern is not None:
            return self._pattern
        return morphology.sequence_canon(
            [(row[self.NAME].strip(), row[self.OCCURS]) for row in self.store
             if row[self.NAME].strip()])

    def morphology(self, morphs):
        """The Morphology of the grid and morphs, or None if it has no slot
        but ROOT and there are no morphs; a ValueError says what cannot be
        read."""
        names = self.slot_names()
        if self._pattern is None and names == [morphology.ROOT] and not morphs:
            return None                         # what a new one starts with
        if not names and self._pattern is None:
            if morphs:
                raise ValueError('The morphs need slots, to say in what order they come: '
                                 'add the slots, ROOT among them')
            return None
        canon = self.canon()
        missing = [name for name in names if name not in morphology.canon_slots(canon)]
        if missing:
            raise ValueError(f'The canon "{canon}" has no slot {", ".join(missing)}, which '
                             f'the slots list.')
        levels = [morphology.Level(level.name,
                                   {row[self.NAME].strip() for row in self.store
                                    if row[self.NAME].strip() and (
                                        level in row[self.KEPT]
                                        or row[self.NAME].strip() == morphology.ROOT)})
                  for level in self.levels]
        slots = morphology.canon_slots(canon)
        inflection = morphology.kinds_for_levels(slots, levels)
        kinds = {slot: kind for slot, kind in self._kinds.items()
                 if slot in slots and (inflection is None or kind != 'inflection')}
        if inflection is not None:
            kinds.update(inflection)
            levels = None
        shapes = {slot: shape for slot, shape in self._shapes.items() if slot in slots}
        bounds = {slot: bound for slot, bound in self._bounds.items() if slot in slots}
        return morphology.Morphology(canon, morphs, kinds, levels, shapes, bounds)
