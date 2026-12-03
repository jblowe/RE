"""The Families pane of REgtk: the families a run makes above the word when
the root's table has a morphology (see morphology.families). A family of
the coarsest level (by default the root) holds the families of the level
below it whose reflexes it has, and they the word-level sets; a family
also lists the reflexes it joins, which are in nothing below it.

A click on a set shows it in the Sets pane."""

import unicodedata

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib, Pango

import morphology
from gtk_common import Pane, link_color, link_markup, plural

# the columns of the store
TEXT, LEVEL, COUNT, LANGUAGES, FORMS, OBJECT, KIND, TIP, WORTH, HAYSTACK = range(10)
FAMILY, SET, REFLEX = 'family', 'set', 'reflex'

NO_RUN = 'Run Batch All Upstream to make the families of the morphology.'
NO_MORPHOLOGY = ('The last run’s table has no morphology. Give it a morph canon '
                 '(Morphology, below the Exceptions) to make families.')


def fold(text):
    return unicodedata.normalize('NFC', text or '').casefold()


def languages_text(forms):
    return ', '.join(sorted({f.language for f in forms}))


def forms_text(forms):
    return '; '.join(f'{f.language} {f.glyphs}'
                     for f in sorted(forms, key=lambda f: (f.language, f.glyphs)))


def family_note(family):
    """What a family does: groups n sets or families, joins reflexes."""
    notes = []
    subfamilies = morphology.subfamilies(family)
    n = morphology.groups(family)
    if n > 1:
        notes.append(f'groups {n} {"families" if subfamilies else "sets"}')
    if family.joined:
        notes.append(f'joins {plural(len(family.joined), "reflex", "reflexes")} '
                     f'in nothing below')
    return '; '.join(notes)


class FamiliesWidget(Gtk.Box):
    """on_set_clicked(proto_form): a click on a set; attach(view, column):
    gives view the form actions of a pane whose store holds forms in
    column."""
    def __init__(self, on_set_clicked=lambda proto_form: None,
                 attach=lambda view, column: None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.on_set_clicked = on_set_clicked
        self.families = None

        bar = Gtk.Box(spacing=6, margin=4)
        self.only_worth = Gtk.CheckButton(label='Only those that group or join', active=True)
        self.only_worth.set_tooltip_text(
            'Only families that group more than one set or family, or join reflexes '
            'that are in nothing below them, and the families above those')
        self.search = Gtk.SearchEntry(placeholder_text='Family, form or gloss')
        self.count = Gtk.Label(xalign=0)
        bar.pack_start(self.search, False, False, 0)
        bar.pack_start(self.only_worth, False, False, 0)
        bar.pack_start(self.count, False, False, 0)
        self.pack_start(bar, False, False, 0)
        self.summary = Gtk.Label(xalign=0, wrap=True, margin_start=4, margin_end=4,
                                 selectable=True)
        self.pack_start(self.summary, False, False, 0)

        self.store = Gtk.TreeStore(str, str, int, str, str, object, str, str, bool, str)
        self.filter = self.store.filter_new()
        self.filter.set_visible_func(self._visible)
        self.view = Gtk.TreeView(model=self.filter)
        self.view.set_tooltip_column(TIP)
        self._columns()
        pane = Pane(vexpand=True)
        pane.add(self.view)
        self.pack_start(pane, True, True, 0)

        self.only_worth.connect('toggled', lambda _: self._refilter())
        self.search.connect('search-changed', lambda _: self._refilter())
        self.view.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        self.view.connect('button-press-event', self._on_button_press)
        self.view.connect('motion-notify-event', self._on_motion)
        self.view.connect('row-activated', self._on_row_activated)
        attach(self.view, OBJECT)
        self.clear(NO_RUN)

    def _columns(self):
        def text_cell(column, cell, model, iter_, data=None):
            text = model[iter_][TEXT]
            kind = model[iter_][KIND]
            if kind == SET:
                cell.set_property('markup', link_markup(text, link_color(self.view)))
            elif kind == FAMILY:
                cell.set_property('markup', f'<b>{GLib.markup_escape_text(text)}</b>')
            else:
                cell.set_property('text', text)

        def count_cell(column, cell, model, iter_, data=None):
            value = model[iter_][COUNT]
            cell.set_property('text', str(value) if value else '')

        for title, index, func in [('Family', TEXT, text_cell), ('Level', LEVEL, None),
                                   ('Reflexes', COUNT, count_cell),
                                   ('Languages', LANGUAGES, None), ('Forms', FORMS, None)]:
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(title, renderer, text=index)
            column.set_resizable(True)
            if func is not None:
                column.set_cell_data_func(renderer, func)
            if index == COUNT:
                renderer.set_alignment(1.0, 0.5)
            if index == FORMS:
                renderer.set_property('ellipsize', Pango.EllipsizeMode.END)
                column.set_expand(True)
            self.view.append_column(column)

    # -- filling ------------------------------------------------------------

    def clear(self, message):
        self.families = None
        self.store.clear()
        self.summary.set_text(message)
        self.count.set_text('')

    def populate(self, families, morph):
        """Show families ({level: [Family]}, see morphology.families) made
        with the morphology morph; None: the run had no morphology."""
        if families is None:
            self.clear(NO_MORPHOLOGY)
            return
        self.families = families
        self.store.clear()
        for family in morphology.top_families(families):
            self._add_family(None, family, morph)
        notes = morphology.summary(families)
        self.summary.set_text('; '.join(notes) if notes else
                              'The morph canon keeps every slot at every level: '
                              'there are no families above the word.')
        self._refilter()

    def _add_family(self, parent, family, morph):
        alternatives = ', '.join(f'*{a}' for a in family.alternatives)
        haystack = fold(' '.join([family.display] + family.alternatives
                                 + [f'{f.glyphs} {f.gloss or ""}' for f in family.attested]))
        tip = (f'Also {GLib.markup_escape_text(alternatives)}: other analyses with '
               f'these reflexes' if alternatives else None)
        row = self.store.append(parent, [
            f'*{family.display}', family.level, len(family.attested),
            languages_text(family.attested), family_note(family), family, FAMILY,
            tip, morphology.worth_showing(family), haystack])
        for child in morphology.subfamilies(family):
            self._add_family(row, child, morph)
        for attested, proto_forms in morphology.word_sets(family):
            self.store.append(row, [
                morphology.reconstructions_text(proto_forms), 'set', len(attested),
                languages_text(attested), forms_text(attested), proto_forms[0], SET,
                'Click to show this set in the Sets pane', True, ''])
        for form, recon in morphology.joined_reflexes(family, morph):
            self.store.append(row, [
                f'+ {form.language} {form.glyphs}', '', 0, form.language,
                f'*{recon}   (in nothing below)', form, REFLEX,
                GLib.markup_escape_text(f'{form.gloss or ""}: in this family, in no set '
                                        f'or family below it'), True, ''])

    # -- filtering ----------------------------------------------------------

    def _visible(self, model, iter_, data=None):
        if model.iter_parent(iter_) is not None:   # all that a family shown holds
            return True
        if self.only_worth.get_active() and not model[iter_][WORTH]:
            return False
        text = fold(self.search.get_text()).strip()
        return not text or text in model[iter_][HAYSTACK]

    def _refilter(self):
        self.filter.refilter()
        if self.families is None:
            return
        shown = self.filter.iter_n_children(None)
        self.count.set_text(f'{shown} / {self.store.iter_n_children(None)}')

    # -- clicks -------------------------------------------------------------

    def _row_at(self, event):
        found = self.view.get_path_at_pos(int(event.x), int(event.y))
        if found is None:
            return None, None
        path, column, _x, _y = found
        return self.filter[path], column

    def _on_button_press(self, view, event):
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 1:
            return False
        row, column = self._row_at(event)
        if row is not None and row[KIND] == SET and column.get_title() == 'Family':
            self.on_set_clicked(row[OBJECT])
            return True
        return False

    def _on_motion(self, view, event):
        row, column = self._row_at(event)
        window = view.get_window()
        if window is not None:
            hand = row is not None and row[KIND] == SET and column.get_title() == 'Family'
            window.set_cursor(Gdk.Cursor.new(Gdk.CursorType.HAND2) if hand else None)
        return False

    def _on_row_activated(self, view, path, column):
        row = self.filter[path]
        if row[KIND] == SET:
            self.on_set_clicked(row[OBJECT])
        elif view.row_expanded(path):
            view.collapse_row(path)
        else:
            view.expand_row(path, False)
