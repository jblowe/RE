"""View > Etymological Dictionary… in REgtk: the sets of a run, and the
families it makes above the word when the root's table has a morphology
(see morphology.families), laid out as an etymological dictionary lays
out its entries: the Sets pane's, to read rather than to work in (the
ids and MELs are there, a click away).

An entry is a word, a set (Words): its reconstruction and meaning, then its
reflexes; or a family (Stems, Roots): its key and meaning, then the sets
it holds, each by its analysis (*kortŭk-ŭjĭ) and the functions of its
morphs, with its reflexes. A reflex's gloss is given where it is not the
entry's meaning. A root family's entry holds its stem families, each,
and its sets, by the analysis that puts it in the root (under √ko, the
stem *ok- is *o-ko, with a prefix o-; under √ok, *ok-o). A key,
or a set, that has other reconstructions shows the first, and a … that
unfolds the others (« folds them again): which comes first is arbitrary.
How many reflexes and languages an entry has is beside its key when
Counts is ticked. A click on a set, or on a family's key, shows it in
the Sets pane; a right-click on a reflex gives the form menu.

The Sets pane shows the families too (Show: Sets | Stems | Roots); a
family double-clicked there, or a set's or a family's "Read its
dictionary entry", is shown here."""

import bisect
import itertools
import unicodedata

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk, GLib, Pango

import morphology
from gtk_common import Pane, beside, link_color, plural, unshared_option, name_unshared

NO_RUN = 'Run Batch All Upstream to make the sets of the dictionary.'
WORD = morphology.WORD
GREY = '#767676'


def fold(text):
    return unicodedata.normalize('NFC', text or '').casefold()


def level_title(level):
    return f'{level.capitalize()}s'          # Words, Stems, Roots


class WordSet:
    """A set of the run as the dictionary has it: its reconstructions
    (proto-forms with its reflexes, attested), each spelling once, the
    shortest first and shown; its MEL."""
    level = WORD

    def __init__(self, attested, proto_forms):
        spelled = {}
        for proto_form in sorted(proto_forms, key=lambda pf: (len(pf.glyphs), pf.glyphs)):
            spelled.setdefault(proto_form.glyphs, proto_form)
        self.proto_forms = list(spelled.values())
        self.display = self.proto_forms[0].glyphs
        self.alternatives = [pf.glyphs for pf in self.proto_forms[1:]]
        self.attested = attested
        self.mel = next((pf.mel for pf in self.proto_forms
                         if getattr(pf, 'mel', None) is not None and pf.mel.glosses), None)


class Entry:
    """What the window shows of a family: its meaning, which glosses are
    its meaning (and are not repeated after its reflexes), and what a search
    looks through."""
    def __init__(self, family):
        self.family = family
        self.meanings, self.differ = morphology.family_meaning(family)
        mel = family.mel
        if mel is not None and getattr(mel, 'glosses', None):
            self.same = set(mel.glosses)
        else:
            self.same = set(self.meanings[:1]) if not self.differ else set()
        self.haystack = fold(' '.join(
            [family.display] + family.alternatives + self.meanings
            + [f'{f.glyphs} {f.gloss or ""}' for f in family.attested]))


class Fold:
    """The other reconstructions of a key or a set, folded behind a … that
    unfolds them in place, the « after them folding them again: rest, their
    (text, target); tags, the line's, and rest_tags, theirs as well; mark,
    where its text starts, and length, how long that text is now. (Its text
    is written again each time, not hidden: GTK places invisible text
    unreliably, and clicks with it.)"""
    def __init__(self, rest, tags, rest_tags):
        self.rest, self.tags, self.rest_tags = rest, tags, rest_tags
        self.note = f'{plural(len(rest), "other reconstruction")}: click to show'
        self.open = False
        self.mark = None
        self.length = 0


def resplice(spans, new, start, end, delta):
    """spans (start, end, target), in order, with those from start to end
    replaced by new, and those after moved by delta."""
    i = bisect.bisect_left(spans, (start,))
    j = bisect.bisect_left(spans, (end,))
    return spans[:i] + new + [(s + delta, e + delta, t) for s, e, t in spans[j:]]


class DictionaryWindow(Gtk.Window):
    """show_set(proto_form), show_family(family): show a set, or a family,
    in the main window's Sets pane; form_actions: the main window's
    FormActions (the form menu)."""

    def __init__(self, parent, show_set=lambda proto_form: None,
                 show_family=lambda family: None, form_actions=None):
        super().__init__(title='Etymological Dictionary')
        beside(self, parent)       # a link here brings the Sets pane to the front
        self.set_default_size(1150, 780)
        self.show_set, self.show_family_in_sets = show_set, show_family
        self.form_actions = form_actions
        self.families = None       # {level name: [Family]}, or None
        self.morph = None
        self.languages = []        # the order reflexes are listed in
        self.level = None          # the level shown
        self._entries = {}         # id(family) -> Entry
        self._marks = {}           # id(family) -> the mark where its entry starts
        self._links = []           # (start offset, end offset, set or family) of each link
        self._reflexes_at = []     # (start offset, end offset, attested form) of each reflex
        self._folds = []           # (start offset, end offset, Fold) of each … and «
        self._fold_marks = []      # where each fold's text starts
        self._counts_at = []       # (start offset, end offset, (text, tags)) of each key's counts,
                                   # end = start while they are not written (see _key)
        self._writer = None        # a mark where text is written, if not at the end
        self._pressed = None       # the fold or link a click started on
        self._refill_id = None
        self._filling = False
        self._filled_for = None    # what the entries shown were chosen by

        bar = Gtk.Box(spacing=6, margin=6)
        self.level_buttons = Gtk.Box()
        self.level_buttons.get_style_context().add_class('linked')
        bar.pack_start(self.level_buttons, False, False, 0)
        self.search = Gtk.SearchEntry(placeholder_text='Reconstruction, form or gloss', width_chars=26)
        bar.pack_start(self.search, False, False, 0)
        self.hide_single = Gtk.CheckButton(label='Hide families that have only one set', active=False)
        self.hide_single.set_tooltip_text(
            'A family that holds one set, and no reflex outside it, says no more than '
            'the set does: tick to hide those')
        # reflexes in no set, in a family only as their stem (or root) matches
        self.hide_unshared, self.unshared_note = unshared_option(lambda: self._fill())
        hides = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=10)
        for widget in (self.hide_unshared, self.unshared_note, self.hide_single):
            hides.pack_start(widget, False, False, 0)
        hides.show_all()
        self.hide_button = Gtk.MenuButton(label='Hide ▾', popover=Gtk.Popover())
        self.hide_button.get_popover().add(hides)
        self.hide_button.set_tooltip_text('Leave out families, or reflexes in them')
        self.hide_button.show_all()
        self.hide_button.set_no_show_all(True)       # shown among families only
        bar.pack_start(self.hide_button, False, False, 0)
        self.show_counts = Gtk.CheckButton(label='Counts')
        self.show_counts.set_tooltip_text(
            'Beside each key, how many reflexes the family has, in how many languages, and its MEL')
        bar.pack_start(self.show_counts, False, False, 0)
        self.count = Gtk.Label(xalign=0)
        bar.pack_start(self.count, False, False, 0)

        # the headwords, left
        self.index = Gtk.ListStore(str, str, object)
        self.index_view = Gtk.TreeView(model=self.index, headers_visible=False)
        self.index_view.set_search_column(0)
        for i, (ellipsize, expand) in enumerate([(False, False), (True, True)]):
            renderer = Gtk.CellRendererText()
            if ellipsize:
                renderer.set_property('ellipsize', Pango.EllipsizeMode.END)
                renderer.set_property('foreground', GREY)
            column = Gtk.TreeViewColumn('', renderer, text=i)
            column.set_expand(expand)
            self.index_view.append_column(column)
        self.index_view.get_selection().connect('changed', self._on_index_selected)
        index_pane = Pane(vexpand=True)
        index_pane.set_size_request(260, -1)
        index_pane.add(self.index_view)

        # the entries, right
        self.text = Gtk.TextView(editable=False, cursor_visible=False,
                                 wrap_mode=Gtk.WrapMode.WORD, left_margin=16,
                                 right_margin=16, top_margin=8, bottom_margin=16)
        self.buffer = self.text.get_buffer()   # replaced at each fill (see _clear)
        self._tags()
        self._tag_table = self.buffer.get_tag_table()
        self.text.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                             | Gdk.EventMask.POINTER_MOTION_MASK)
        self.text.connect('button-press-event', self._on_press)
        self.text.connect('button-release-event', self._on_release)
        self.text.connect('motion-notify-event', self._on_motion)
        self.text.set_has_tooltip(True)
        self.text.connect('query-tooltip', self._on_query_tooltip)
        text_pane = Pane(vexpand=True, hexpand=True)
        text_pane.add(self.text)

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.pack1(index_pane, False, False)
        paned.pack2(text_pane, True, False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.pack_start(bar, False, False, 0)
        box.pack_start(paned, True, True, 0)
        self.add(box)

        self.search.connect('search-changed', lambda _: self._schedule_fill())
        self.hide_single.connect('toggled', lambda _: self._fill())
        self.show_counts.connect('toggled', lambda b: self._show_counts(b.get_active()))
        # closed, it is hidden, to be shown again as it was
        self.connect('delete-event', lambda window, _event: window.hide_on_delete())
        self.connect('destroy', lambda _: self._cancel_fill())
        self.set_result(None, None)

    def _cancel_fill(self):
        if self._refill_id:
            GLib.source_remove(self._refill_id)
            self._refill_id = None

    def _tags(self):
        link = link_color(self.text)
        b = self.buffer
        b.create_tag('head', weight=Pango.Weight.BOLD, scale=1.2, pixels_above_lines=18)
        b.create_tag('subhead', weight=Pango.Weight.BOLD, left_margin=40, pixels_above_lines=6)
        b.create_tag('meaning', style=Pango.Style.ITALIC, weight=Pango.Weight.NORMAL)
        b.create_tag('alternative', weight=Pango.Weight.NORMAL)   # another reconstruction of a key
        b.create_tag('note', foreground=GREY, weight=Pango.Weight.NORMAL, scale=0.75)
        b.create_tag('fold', foreground=link, weight=Pango.Weight.NORMAL)   # … and «
        b.create_tag('grey', foreground=GREY)
        b.create_tag('function', foreground=GREY, style=Pango.Style.ITALIC)
        b.create_tag('form')     # not italic: fonts lack the italic of ʹ and the like
        b.create_tag('link', foreground=link, underline=Pango.Underline.SINGLE)
        b.create_tag('headword', foreground=link)    # a link to the family in the Sets pane
        # a set's line, its reflexes wrapped under it (a hanging indent)
        for depth in (1, 2):
            b.create_tag(f'line{depth}', left_margin=16 + 24 * depth + 20, indent=-20,
                         pixels_above_lines=2)
        b.create_tag('message', foreground=GREY, pixels_above_lines=12)

    # -- what is shown -----------------------------------------------------

    def set_result(self, families, morph, languages=(), message=None, sets=None):
        """Show the sets of a run (sets: its proto-forms) and its families
        ({level: [Family]}, made with the morphology morph, or None), their
        reflexes in the order of languages; neither: no run (message says
        why, by default NO_RUN)."""
        self.families, self.morph = families, morph
        self.sets = None if sets is None else sorted(
            (WordSet(attested, proto_forms) for attested, proto_forms in morphology.by_set(sets)),
            key=lambda word_set: morphology.sort_key(word_set.display))
        self.languages = list(languages)
        self._entries = {}
        self._filled_for = None
        for button in self.level_buttons.get_children():
            self.level_buttons.remove(button)
        self._level_buttons = {}
        # the coarsest first, the words (the sets) last
        levels = list(reversed(list(families or ()))) + ([WORD] if self.sets is not None else [])
        self._levels = levels
        if self.level not in levels:
            self.level = levels[0] if levels else None
        group = None
        for level in levels:
            button = Gtk.RadioButton(label=level_title(level), group=group, draw_indicator=False)
            button.set_active(level == self.level)
            button.connect('toggled', lambda b, level=level: b.get_active() and self.set_level(level))
            group = group or button
            self._level_buttons[level] = button
            self.level_buttons.pack_start(button, False, False, 0)
            button.show()
        self._sync_hide()
        if not levels:
            self._message(message or NO_RUN)
        else:
            self._fill()

    def _all(self, level):
        """The entries of a level: its families, or the sets."""
        return self.sets if level == WORD else self.families[level]

    def set_level(self, level):
        if level == self.level or level not in self._levels:
            return
        self.level = level
        self._sync_hide()
        button = self._level_buttons.get(level)
        if button is not None and not button.get_active():
            button.set_active(True)
        self._fill()

    def show_entry(self, shown):
        """Show the entry of a family, or of the set of a proto-form, at its
        level, whatever hid it."""
        if isinstance(shown, morphology.Family):
            family = shown
        else:
            family = next((word_set for word_set in self.sets or ()
                           if word_set.attested == shown.attested_support), None)
        if family is None or family.level not in self._levels:
            return False
        self.set_level(family.level)
        if not self._shown(family):
            self.search.set_text('')
            if not self._shown(family):
                self.hide_unshared.set_active(False)
                self.hide_single.set_active(False)
            self._fill()
        self._scroll_to(family)
        for row in self.index:
            if row[2] is family:
                self._filling = True
                self.index_view.get_selection().select_iter(row.iter)
                self.index_view.scroll_to_cell(row.path, None, True, 0.3, 0)
                self._filling = False
                break
        return True

    def _entry(self, family):
        entry = self._entries.get(id(family))
        if entry is None:
            entry = self._entries[id(family)] = Entry(family)
        return entry

    def _sync_hide(self):
        """The hide option says what it hides at the level shown: a stem
        family that is one set, a root family that is one stem family;
        among the sets, it is not there: no set is hidden."""
        levels = list(self.families or ())
        self.hide_button.set_visible(self.level != WORD)
        self.hide_unshared.set_sensitive(self.sets is not None)
        if self.level in levels:
            i = levels.index(self.level)
            name_unshared(self.hide_unshared, self.unshared_note,
                          'word' if i == 0 else levels[i - 1], self.level)
            held = 'set' if i == 0 else f'{levels[i - 1]} family'
            self.hide_single.set_label(f'Hide {self.level} families that have only one {held}')
            self.hide_single.set_tooltip_text(
                f'A {self.level} family that holds one {held}, and no reflex outside it, '
                f'says no more than the {held} does: tick to hide those')

    def _in_sets(self):
        """The attested forms of the run's sets, if the reflexes in no set
        are hidden (see gtk_common.unshared_option), else None."""
        if not self.hide_unshared.get_active() or self.sets is None:
            return None
        found = getattr(self, '_in_sets_of', (None, None))
        if found[0] is not self.sets:
            found = self._in_sets_of = (self.sets, frozenset().union(
                *(word_set.attested for word_set in self.sets)))
        return found[1]

    def _shown(self, family):
        if isinstance(family, morphology.Family):
            in_sets = self._in_sets()
            if in_sets is not None and not morphology.kept(family, in_sets):
                return False
            if self.hide_single.get_active() and not morphology.interesting(family, in_sets):
                return False
        text = fold(self.search.get_text()).strip()
        return not text or text in self._entry(family).haystack

    def _schedule_fill(self):
        if self._refill_id:
            GLib.source_remove(self._refill_id)

        def fill():
            self._refill_id = None
            self._fill()
            return False
        self._refill_id = GLib.timeout_add(150, fill)

    def _message(self, text):
        self._clear()
        self.buffer.insert_with_tags_by_name(self.buffer.get_end_iter(), text, 'message')
        self.text.set_buffer(self.buffer)
        self.count.set_text('')

    def _show_counts(self, shown):
        """Each key's counts written beside it, or taken out (see _key): in
        place, the view kept where it is, the links, reflexes and folds
        after each moved along."""
        changes = []          # (offset in the text as it was, characters added or taken out)
        moved = 0             # characters added so far
        for start, end, (text, tags) in self._counts_at:
            if (end > start) == shown:
                continue
            here = self.buffer.get_iter_at_offset(start + moved)
            if shown:
                self.buffer.insert_with_tags_by_name(here, text, *tags)
            else:
                self.buffer.delete(here, self.buffer.get_iter_at_offset(end + moved))
            n = len(text) if shown else start - end
            changes.append((start, n))
            moved += n
        if not changes:
            return
        places = [offset for offset, _ in changes]
        totals = list(itertools.accumulate(n for _, n in changes))

        def moved_to(offset, end=False):
            # a span that starts where counts are is after them; one that ends there, before
            i = (bisect.bisect_left if end else bisect.bisect_right)(places, offset)
            return offset + (totals[i - 1] if i else 0)
        self._links, self._reflexes_at, self._folds = (
            [(moved_to(start), moved_to(end, True), target) for start, end, target in spans]
            for spans in (self._links, self._reflexes_at, self._folds))
        self._counts_at = [
            (moved_to(start, True), moved_to(start, True) + (len(text) if shown else 0), (text, tags))
            for start, _, (text, tags) in self._counts_at]

    def _clear(self):
        """Start the text again in a fresh buffer, which the view is given
        once it is written (set_buffer): written while the view does not
        show it, it is written in two thirds of the time."""
        self._filled_for = None
        self._marks, self._links, self._reflexes_at, self._folds = {}, [], [], []
        self._fold_marks, self._counts_at, self._pressed = [], [], None
        self.buffer = Gtk.TextBuffer(tag_table=self._tag_table)
        self._filling = True
        self.index.clear()
        self._filling = False

    def _fill(self):
        self._cancel_fill()
        if self.level is None:
            return
        chosen_by = (self.level, fold(self.search.get_text()).strip(), self.hide_single.get_active(),
                     self.hide_unshared.get_active())
        if chosen_by == self._filled_for:
            return
        self._clear()
        self._filled_for = chosen_by
        all_families = self._all(self.level)
        shown = [f for f in all_families if self._shown(f)]
        self._filling = True
        for family in shown:
            self.index.append([morphology.key_text(family.display),
                               morphology.meaning_text(self._entry(family).meanings, 2), family])
        self._filling = False
        for family in shown:
            self._write_entry(family)
        if not shown:
            self.buffer.insert_with_tags_by_name(
                self.buffer.get_end_iter(),
                'No word is shown: clear the search.' if self.level == WORD else
                'No family is shown: clear the search, or untick the Hide box.', 'message')
        self.text.set_buffer(self.buffer)
        self.count.set_text(f'{len(shown)} / {len(all_families)}')

    # -- an entry ----------------------------------------------------------

    def _here(self):
        """Where text is written: the end, or the writer mark (see _toggle)."""
        return (self.buffer.get_end_iter() if self._writer is None
                else self.buffer.get_iter_at_mark(self._writer))

    def _offset(self):
        return self._here().get_offset()

    def _put(self, text, *tags):
        self.buffer.insert_with_tags_by_name(self._here(), text, *tags)

    def _link(self, text, target, *tags):
        start = self._offset()
        self._put(text, *tags)
        self._links.append((start, self._offset(), target))

    def _fold(self, first, rest, tags, rest_tags=()):
        """first reconstruction, then ' ~ ' and a … that unfolds the rest («
        folds them again): each of first and rest (text, target), a link to
        target if it has one; tags: the tags of the line, rest_tags: the
        rest's too."""
        self._alternative(first, tags)
        if not rest:
            return
        self._put(' ~ ', *tags, 'grey')
        fold = Fold(rest, tags, rest_tags)
        fold.mark = self.buffer.create_mark(None, self._here(), True)
        self._fold_marks.append(fold.mark)
        fold.length = self._write_fold(fold)

    def _write_fold(self, fold):
        """A fold's text, as it is now: a …, or the rest and a «; its length."""
        start = self._offset()
        if fold.open:
            for i, item in enumerate(fold.rest):
                if i:
                    self._put(' ~ ', *fold.tags, 'grey')
                self._alternative(item, (*fold.tags, *fold.rest_tags))
            self._put(' ', *fold.tags)
            self._control('«', fold, *fold.tags)
        else:
            self._control('…', fold, *fold.tags)
        return self._offset() - start

    def _toggle(self, fold):
        """Unfold a fold, or fold it again: its text written again in place,
        the links, reflexes, folds and counts after it moved along."""
        start = self.buffer.get_iter_at_mark(fold.mark).get_offset()
        end = start + fold.length
        self.buffer.delete(self.buffer.get_iter_at_offset(start), self.buffer.get_iter_at_offset(end))
        fold.open = not fold.open
        spans = self._links, self._reflexes_at, self._folds, self._counts_at
        self._links, self._reflexes_at, self._folds = [], [], []
        self._writer = self.buffer.create_mark(None, self.buffer.get_iter_at_offset(start), False)
        try:
            length = self._write_fold(fold)
            written = self._links, self._reflexes_at, self._folds, []
        finally:
            self.buffer.delete_mark(self._writer)
            self._writer = None
        delta, fold.length = length - fold.length, length
        self._links, self._reflexes_at, self._folds, self._counts_at = (
            resplice(old, new, start, end, delta) for old, new in zip(spans, written))

    def _alternative(self, item, tags):
        text, target = item
        if target is None:
            self._put(text, *tags)
        else:
            # a key is a link as a headword is, not underlined
            heading = isinstance(target, morphology.Family) or {'head', 'subhead'} & set(tags)
            self._link(text, target, *tags, 'headword' if heading else 'link')

    def _control(self, text, fold, *tags):
        start = self._offset()
        self._put(text, *tags, 'fold')
        self._folds.append((start, self._offset(), fold))

    def _key(self, family, entry, tags, meanings, keys=None):
        """A family's key, or a set's reconstruction, the others folded (a
        set's each a link to it; a family's keys, if not all of them: keys),
        its meaning, and its counts when Counts is ticked: written then (see _show_counts), not hidden till then, as
        GTK, finding the place under the pointer in a line with hidden text,
        could take a byte past the end of the line, and abort (Stems after
        Roots in BIG SLAVIC)."""
        if isinstance(family, WordSet):
            first, *others = [(f'*{pf.glyphs}', pf) for pf in family.proto_forms]
        else:
            first, *rest = keys or [family.display] + family.alternatives
            first = (morphology.key_text(first), family)
            others = [(morphology.key_text(a), None) for a in rest]
        self._fold(first, others, tags, ('alternative',))
        if meanings:
            self._put(f'   ‘{meanings}’', *tags, 'meaning')
        if entry.differ and isinstance(family, morphology.Family):   # a family of look-alikes
            self._put('  meanings differ', *tags, 'note')
        languages = {f.language for f in family.attested}
        counts = [f'{plural(len(family.attested), "reflex", "reflexes")} in '
                  f'{plural(len(languages), "language")}']
        if family.mel is not None and getattr(family.mel, 'id', None):
            counts.append(f'MEL {family.mel.id}')
        text, tags = '   ' + ' · '.join(counts), (*tags, 'note')
        start = self._offset()
        if self.show_counts.get_active():
            self._put(text, *tags)
        self._counts_at.append((start, self._offset(), (text, tags)))

    def _write_entry(self, family):
        entry = self._entry(family)
        if self.buffer.get_char_count():
            self._put('\n')
        self._marks[id(family)] = self.buffer.create_mark(None, self.buffer.get_end_iter(), True)
        self._key(family, entry, ('head',), morphology.meaning_text(entry.meanings))
        if isinstance(family, WordSet):     # a set: its reflexes
            self._put('\n', 'line1')
            self._reflexes(sorted(family.attested, key=self._order), entry, 'line1')
            return
        in_sets = self._in_sets()
        subfamilies = [child for child in morphology.subfamilies(family)
                       if in_sets is None or morphology.kept(child, in_sets)]
        compounds = [child for child in subfamilies if child.compound]
        subfamilies = [child for child in subfamilies if not child.compound]
        if subfamilies and morphology.one_below(family) is not None:
            # a root that is its one stem: the stem's sets are the root's
            reflexes = morphology.in_no_set(family)
            self._sets(subfamilies[0], entry, 1, joined=morphology.joined_sets(
                family, self.morph, reflexes if in_sets is None else reflexes & in_sets),
                under=family)
            return
        # a stem, and its sets, by the analyses that put them in the root:
        # under √ko, the stem *ok- is *o-ko
        for child in subfamilies:
            child_entry = self._entry(child)
            self._put('\n', 'subhead')
            meanings = (morphology.meaning_text(child_entry.meanings, 2)
                        if child_entry.meanings and child_entry.meanings != entry.meanings else '')
            self._key(child, child_entry, ('subhead',), meanings,
                      keys=morphology.keys_under(child, family, self.morph))
            self._sets(child, child_entry, 2, under=family)
        self._sets(family, entry, 1, own_only=bool(subfamilies), compounds=compounds)

    def _compound(self, compound, family, entry):
        """A compound's family in that of one of its roots (family, its
        entry): a subhead, its roots each after a √ (√ᴬbalje √ᴮbjaː), and
        its sets by the analyses that put them in both."""
        compound_entry = self._entry(compound)
        self._put('\n', 'subhead')
        if id(compound) not in self._marks:     # (show_entry: in the first root's)
            self._marks[id(compound)] = self.buffer.create_mark(
                None, self.buffer.get_end_iter(), True)
        meanings = (morphology.meaning_text(compound_entry.meanings, 2)
                    if compound_entry.meanings and compound_entry.meanings != entry.meanings
                    else '')
        self._key(compound, compound_entry, ('subhead',), meanings,
                  keys=morphology.keys_under(compound, family, self.morph))
        self._sets(compound, compound_entry, 2, under=family)

    def _sets(self, family, entry, depth, own_only=False, joined=None, under=None,
              compounds=()):
        """family's sets, and the reconstructions it joins reflexes in none
        of them by (joined: those, from morphology.joined_sets), a line each
        as a set's, in the order of their analyses; own_only: no sets, and
        only the reflexes no family below it has (a root's, beside its
        stems); under: the family it is shown in, each by the analysis that
        puts it in both (morphology.set_shown); compounds: the compound
        families it holds, each among its lines by its roots."""
        line = f'line{depth}'
        lines = []
        for compound in compounds:
            key = morphology.keys_under(compound, family, self.morph)[0]
            lines.append((key.replace(morphology.RADICAL, ''), 0, 'compound', compound))
        if not own_only:
            for attested, proto_forms in morphology.word_sets(family):
                shown = morphology.set_shown(family, proto_forms, self.morph, under)
                lines.append((shown[0][0], len(proto_forms), 'set', (shown, attested)))
        if joined is None:
            in_sets = self._in_sets()
            joined = morphology.joined_sets(
                family, self.morph, family.joined if in_sets is None else family.joined & in_sets,
                under=under)
        for attested, reconstructions in joined:
            lines.append((reconstructions[0][0], len(reconstructions), 'joined',
                          (attested, reconstructions)))
        for display, n, kind, item in sorted(lines, key=lambda l: (l[0], l[1], l[2])):
            if kind == 'compound':
                self._compound(item, family, entry)
                continue
            self._put('\n', line)
            if kind == 'joined':
                # reconstructions in no set: as a set's are, but not links
                attested, reconstructions = item
                shown = [(f'*{display}', None) for display in
                         dict.fromkeys(r[0] for r in reconstructions)]
                functions = reconstructions[0][1]
            else:
                # each analysis of the set's reconstructions, a link to it
                shown, attested = item
                functions = shown[0][1]
                shown = [(f'*{display}', proto_form) for display, _, proto_form in shown]
            self._fold(shown[0], shown[1:], (line,))
            if functions:
                self._put('  ' + ', '.join(functions), line, 'function')
            self._put('   ', line)
            self._reflexes(sorted(attested, key=self._order), entry, line)

    def _reflexes(self, forms, entry, line):
        for i, form in enumerate(forms):
            if i:
                self._put(', ', line)
            start = self._offset()
            self._put(f'{form.language} ', line, 'grey')
            self._put(form.glyphs, line, 'form')
            self._reflexes_at.append((start, self._offset(), form))
            gloss = (form.gloss or '').strip()
            if gloss and gloss not in entry.same:
                self._put(f' ‘{gloss}’', line)

    def _order(self, form):
        lg = form.language
        return (self.languages.index(lg) if lg in self.languages else len(self.languages),
                lg, form.glyphs)

    # -- moving about ------------------------------------------------------

    def _scroll_to(self, family):
        mark = self._marks.get(id(family))
        if mark is not None:
            self.text.scroll_to_mark(mark, 0.0, True, 0.0, 0.0)

    def _on_index_selected(self, selection):
        if self._filling:
            return
        model, it = selection.get_selected()
        if it is not None:
            self._scroll_to(model[it][2])

    def _at(self, spans, x, y):
        """What the span of spans (start, end, target) at x, y of the view
        is about, or None: by the character under x, y (get_iter_at_location
        gives the place nearest it, after the character past its middle,
        and missed half of a one-character … or «)."""
        bx, by = self.text.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        over, it, _trailing = self.text.get_iter_at_position(bx, by)
        if not over:
            return None
        offset = it.get_offset()
        i = bisect.bisect_right(spans, (offset, float('inf'))) - 1
        if i >= 0 and spans[i][0] <= offset < spans[i][1]:
            return spans[i][2]
        return None

    def _link_at(self, x, y):
        return self._at(self._links, x, y)

    def _target_at(self, x, y):
        """The fold, or what the link is to, at x, y, or None."""
        fold = self._at(self._folds, x, y)
        return fold if fold is not None else self._link_at(x, y)

    def _on_release(self, view, event):
        """A click on a … or a « unfolds or folds; on a link, shows what it
        is to in the Sets pane: pressed and released on it."""
        if event.button != 1 or self._pressed is None:
            return False
        pressed, self._pressed = self._pressed, None
        if self._target_at(event.x, event.y) is pressed:
            if isinstance(pressed, Fold):
                self._toggle(pressed)
            elif isinstance(pressed, morphology.Family):
                self.show_family_in_sets(pressed)
            else:
                self.show_set(pressed)
        return True

    def _on_query_tooltip(self, view, x, y, _keyboard, tooltip):
        fold = self._at(self._folds, x, y)
        if fold is None:
            return False
        tooltip.set_text('Fold them away' if fold.open else fold.note)
        return True

    def _on_press(self, view, event):
        """A press on a fold or a link starts a click on it (see
        _on_release), which the view does not see, press nor release: given
        only the press, it took the button as held, and selected text, or
        made the next click a double one. A right-click on a reflex: the
        form menu."""
        if event.button == 1:
            target = self._target_at(event.x, event.y)
            if target is None:
                self._pressed = None
                return False
            if event.type == Gdk.EventType.BUTTON_PRESS:     # not a double click's second
                self._pressed = target
            return True
        if not (event.type == Gdk.EventType.BUTTON_PRESS and event.triggers_context_menu()
                and self.form_actions is not None):
            return False
        form = self._at(self._reflexes_at, event.x, event.y)
        if form is None:
            return False
        menu = self.form_actions.build_menu((form.language, form.glyphs, form.gloss or ''), None)
        menu.attach_to_widget(view, None)
        menu.popup_at_pointer(event)
        return True

    def _on_motion(self, view, event):
        window = view.get_window(Gtk.TextWindowType.TEXT)
        if window is not None:
            hand = self._target_at(event.x, event.y) is not None
            window.set_cursor(Gdk.Cursor.new(Gdk.CursorType.HAND2) if hand else None)
        return False
