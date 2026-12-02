"""View > Overlapping Sets...: the cognate sets of the last run that share
reflexes, as the web interface's Overlaps tab shows them.

A reflex overlaps when it is in more than one set; a cluster is a chain of
sets linked by shared reflexes (overlaps.py does the analysis, for this
window, the statistics and the web interface alike). Left, the overlapping
reflexes, or the clusters; right, the chosen cluster as a table: a column per
set (its reconstruction and meaning), a row per reflex, grouped by language,
with ● where the reflex is in the set; or as an Euler diagram of two to ten
of its sets, each region with its reflexes written in it (overlaps.euler_layout:
the web interface draws the same one). Sets with the same reconstruction are
told apart by the correspondence ids they differ in (overlaps.set_tags).
Below it, the details of a set whose header was clicked, or of a region.
"""
import collections
import itertools
import math

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gtk, Gdk, GLib, Pango, PangoCairo

import RE
import overlaps
from gtk_common import Pane, make_clickable_button, use_light_selection, wrapped_label

IN = '●'
SHARED_GROUND = '#fdf1c7'     # a reflex in more than one of the sets shown
LANGUAGE_GROUND = '#ececec'   # a language's heading row
FOOT_GROUND = '#f6f6f6'
VENN_GROW_MAX = 1.5           # a diagram drawn at most this many times the size its words need
BIG_CLUSTER = 8   # a reflex chosen in a larger cluster first shows its own sets only
MIN_SETS = (2, 3, 4, 5, 10)


def esc(text):
    return GLib.markup_escape_text(text or '')


def rgb(colour):
    """'#rrggbb' as cairo's (r, g, b), each 0 to 1."""
    return tuple(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _walk(form):
    """The forms supporting form, down to the attested ones (through the
    reconstructions of a tree's intermediate proto-languages)."""
    if isinstance(form, RE.ProtoForm):
        for supporting_form in form.supporting_forms:
            yield from _walk(supporting_form)
    else:
        yield form


def _fuzzied(form):
    """The FuzzyForm form is (with rules applied to it, or not), else None."""
    while isinstance(form, RE.Stage0Form):
        form = form.modern
    return form if isinstance(form, RE.FuzzyForm) else None


def order_cluster(ov, cluster):
    """The sets of a cluster in an order that keeps chains together, as
    Overlaps.order_cluster has it (start at an end of the chain, then always
    the set sharing most reflexes with the last one placed, then with those
    placed), but counting only the cluster's own pairs."""
    members = set(cluster)
    weight = collections.Counter()
    for key in ov.cluster_reflexes(cluster):
        owners = [i for i in ov.sets_of[key] if i in members]
        for a, b in itertools.combinations(owners, 2):
            weight[(a, b)] += 1
            weight[(b, a)] += 1
    neighbours = collections.defaultdict(set)
    for a, b in weight:
        neighbours[a].add(b)
    start = min(members, key=lambda i: (len(neighbours[i]), -len(ov.sets[i].reflexes), i))
    order, remaining = [start], members - {start}
    with_placed = collections.Counter()      # set -> reflexes shared with those placed
    while remaining:
        last = order[-1]
        for j in neighbours[last]:
            with_placed[j] += weight[(last, j)]
        following = max(remaining, key=lambda j: (weight.get((last, j), 0), with_placed[j], -j))
        order.append(following)
        remaining.discard(following)
    return order


class Model:
    """The overlaps of a run's sets: the analysis (overlaps.Overlaps), and
    what the window shows besides: each set's reconstructions (ProtoForms),
    the fuzzied form a reflex was parsed as, the cluster of each set."""

    def __init__(self, proto_forms, languages):
        sets, reflexes = overlaps.sets_from_forms(proto_forms)
        self.ov = overlaps.analyze(sets, reflexes)
        grouped = collections.OrderedDict()          # as sets_from_forms groups them
        for proto_form in proto_forms:
            grouped.setdefault(proto_form.supporting_forms, []).append(proto_form)
        self.groups = list(grouped.values())
        self.fuzzied = {}                             # reflex key -> fuzzied glyphs
        for proto_form in proto_forms:
            for form in _walk(proto_form):
                fuzzy = _fuzzied(form)
                if fuzzy is not None:
                    actual = fuzzy.actual
                    self.fuzzied.setdefault(
                        overlaps.reflex_key(actual.language, actual.glyphs, actual.gloss),
                        fuzzy.glyphs)
        self.languages = list(languages)
        for reflex in reflexes.values():
            if reflex.language not in self.languages:
                self.languages.append(reflex.language)
        self.cluster_of = {}                          # set index -> cluster number
        for number, cluster in enumerate(self.ov.clusters, 1):
            for index in cluster:
                self.cluster_of[index] = number
        self._order = {}
        self._tags = {}                               # cluster number -> {set index: tag}

    def cluster(self, number):
        return self.ov.clusters[number - 1]

    def ordered(self, number):
        if number not in self._order:
            self._order[number] = order_cluster(self.ov, self.cluster(number))
        return self._order[number]

    def reflex(self, key):
        return self.ov.reflexes[key]

    def label(self, key):
        """A reflex as shown: its form, and the fuzzied form parsed (» ...)."""
        glyphs = self.reflex(key).glyphs
        return f'{glyphs} » {self.fuzzied[key]}' if key in self.fuzzied else glyphs

    def reconstructions(self, index):
        return sorted({proto_form.glyphs for proto_form in self.groups[index]})

    def correspondences(self, index):
        """Each of a set's reconstructions with its correspondence ids: [(glyphs, ids)]."""
        return sorted({(proto_form.glyphs, tuple(RE.correspondences_as_ids(proto_form.correspondences).split()))
                       for proto_form in self.groups[index]})

    def tag(self, index):
        """The correspondence ids that tell a set from the others of its
        cluster with the same (first) reconstruction ('' if none has it)."""
        number = self.cluster_of.get(index)
        if number is None:
            return ''
        if number not in self._tags:
            cluster = self.cluster(number)
            tags = overlaps.set_tags([self.reconstructions(i)[0] for i in cluster],
                                     [self.correspondences(i) for i in cluster])
            self._tags[number] = dict(zip(cluster, tags))
        return self._tags[number][index]

    def mel_glosses(self, index):
        mel = getattr(self.groups[index][0], 'mel', None)
        return list(getattr(mel, 'glosses', None) or [])

    def mel_gloss(self, index):
        glosses = self.mel_glosses(index)
        return glosses[0] if glosses else ''

    def mel_id(self, index):
        return getattr(getattr(self.groups[index][0], 'mel', None), 'id', '') or ''

    def summary(self):
        ov = self.ov
        overlapping = ov.overlapping_sets()
        largest = len(ov.clusters[0]) if ov.clusters else 0
        return (f'{len(ov.multi)} of {len(ov.sets_of)} reflexes are in more than one set; '
                f'{len(overlapping)} of {len(ov.sets)} sets overlap another, in '
                f'{len(ov.clusters)} cluster{"" if len(ov.clusters) == 1 else "s"} '
                f'(largest: {largest} sets).')


class OverlapsWindow(Gtk.Window):
    """show_set(proto_form): show a set in the main window's Sets pane;
    form_actions: the main window's FormActions (the form menu)."""

    def __init__(self, parent, show_set=None, form_actions=None):
        super().__init__(title='Overlapping Sets', transient_for=parent, destroy_with_parent=True)
        use_light_selection()
        self.set_default_size(1300, 760)
        self.show_set, self.form_actions = show_set, form_actions
        self.model = None
        self.reflex = None        # the chosen reflex (its key), or None
        self.cluster = None       # the chosen cluster (its number), or None
        self.scope = 'cluster'    # with a reflex chosen: 'reflex', 'neighbours', 'cluster'
        self.focus = None         # the set whose details are shown (its index)
        self.view_mode = 'table'  # or 'venn'
        self.venn_sets = []       # the sets in the Euler diagram (indexes), at most EULER_MAX
        self.venn_region = None   # the region whose reflexes are shown (its mask)
        self._venn = None         # (layout, regions) drawn, or None
        self._venn_words = None   # (scale, lines, where they go) of the regions' words
        self._venn_for = None     # what venn_sets were chosen for (cluster, reflex, sets shown)
        self._venn_transform = (0, 0, 1)
        self._filling = False

        # the list, left
        self.mode = 'reflexes'
        self.reflexes_button = Gtk.RadioButton(label='Reflexes', draw_indicator=False)
        self.clusters_button = Gtk.RadioButton(label='Clusters', group=self.reflexes_button,
                                               draw_indicator=False)
        modes = Gtk.Box()
        modes.get_style_context().add_class('linked')
        for button in (self.reflexes_button, self.clusters_button):
            modes.pack_start(button, True, True, 0)
            button.connect('toggled', self._on_mode)
        self.search = Gtk.SearchEntry(placeholder_text='Form, gloss or ID')
        self.search.connect('search-changed', lambda _: self.fill_list())
        self.language = Gtk.ComboBoxText()
        self.language.connect('changed', lambda _: None if self._filling else self.fill_list())
        self.min_sets = Gtk.ComboBoxText()
        for n in MIN_SETS:
            self.min_sets.append(str(n), f'in {n}+ sets')
        self.min_sets.set_active_id('2')
        self.min_sets.connect('changed', lambda _: self.fill_list())
        filters = Gtk.Box(spacing=6)
        filters.pack_start(self.language, True, True, 0)
        filters.pack_start(self.min_sets, False, False, 0)
        self.count = Gtk.Label(xalign=0)
        self.count.get_style_context().add_class('dim-label')
        self.list_store = Gtk.ListStore(str, str, str, str, object)
        self.list = Gtk.TreeView(model=self.list_store, enable_search=False)
        self.list_titles = []
        for i, expand in enumerate((False, True, True, False)):
            cell = Gtk.CellRendererText()
            if i in (1, 2):
                cell.set_property('ellipsize', Pango.EllipsizeMode.END)
            if i == 3:
                cell.set_property('xalign', 1)
            column = Gtk.TreeViewColumn('', cell, text=i)
            column.set_expand(expand)
            column.set_resizable(True)
            self.list.append_column(column)
            self.list_titles.append(column)
        self.list.get_selection().connect('changed', self._on_list_selection)
        self.list.connect('row-activated', lambda view, path, _c: self._choose_row(view.get_model(), path))
        if form_actions:
            form_actions.attach(self.list, self._list_key)
        list_pane = Pane(vexpand=True)
        list_pane.add(self.list)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        for widget, expand in ((modes, False), (self.search, False), (filters, False),
                               (self.count, False), (list_pane, True)):
            side.pack_start(widget, expand, expand, 0)

        # the table of the cluster, right
        self.summary = wrapped_label()
        self.summary.get_style_context().add_class('dim-label')
        self.title = wrapped_label()
        self.scope_buttons = {}
        scope_box = Gtk.Box()
        scope_box.get_style_context().add_class('linked')
        first = None
        for scope, text in (('reflex', 'This reflex’s sets'), ('neighbours', '+ neighbours'),
                            ('cluster', 'Whole cluster')):
            button = Gtk.RadioButton(label=text, group=first, draw_indicator=False)
            first = first or button
            button.connect('toggled', self._on_scope, scope)
            scope_box.pack_start(button, False, False, 0)
            self.scope_buttons[scope] = button
        self.scope_box = scope_box
        self.only_shared = Gtk.CheckButton(label='Only shared reflexes')
        self.only_shared.set_tooltip_text('Leave out the reflexes in only one of the sets shown')
        self.only_shared.connect('toggled', lambda _: self.show_table())
        view_box = Gtk.Box()
        view_box.get_style_context().add_class('linked')
        self.view_buttons = {}
        first = None
        for mode, text in (('table', 'Table'), ('venn', 'Euler')):
            button = Gtk.RadioButton(label=text, group=first, draw_indicator=False)
            first = first or button
            button.connect('toggled', self._on_view, mode)
            view_box.pack_start(button, False, False, 0)
            self.view_buttons[mode] = button
        self.view_buttons['venn'].set_tooltip_text(
            f'An Euler diagram of two to {overlaps.EULER_MAX} of the sets shown: only the '
            'combinations of sets that have reflexes, with the reflexes written in them')
        self.view_box = view_box
        tools = Gtk.Box(spacing=12)
        tools.pack_start(view_box, False, False, 0)
        tools.pack_start(scope_box, False, False, 0)
        tools.pack_start(self.only_shared, False, False, 0)
        self.table_pane = Pane(vexpand=True, hexpand=True)
        self.details = wrapped_label()
        self.details.set_selectable(True)
        self.details.set_valign(Gtk.Align.START)
        self.show_button = make_clickable_button('Show in the Sets pane', self._on_show_set)
        self.show_button.set_no_show_all(True)
        self.show_button.set_halign(Gtk.Align.START)
        details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6)
        details_box.pack_start(self.details, False, False, 0)
        details_box.pack_start(self.show_button, False, False, 0)
        details_pane = Pane()
        details_pane.add(details_box)
        split = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        split.pack1(self.table_pane, True, False)
        split.pack2(details_pane, False, True)
        split.set_position(500)
        hint = wrapped_label(
            '<small>A reflex is in several sets when their reconstructions or their meanings '
            '(MELs) differ. Rows on yellow are in more than one of the sets shown. Click a '
            'set’s header for its details; right-click a reflex for its actions. Euler: each region lists the reflexes in exactly '
            'those sets; click it for their meanings.</small>')
        hint.get_style_context().add_class('dim-label')
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        for widget, expand in ((self.summary, False), (self.title, False), (tools, False),
                               (split, True), (hint, False)):
            main.pack_start(widget, expand, expand, 0)

        paned = Gtk.Paned()
        paned.pack1(side, False, True)
        paned.pack2(main, True, False)
        paned.set_position(380)
        self.add(paned)
        self.connect('delete-event', lambda window, _event: window.hide_on_delete())
        self.set_result(None)

    # -- the run ---------------------------------------------------------------

    def set_result(self, proto_lexicon, languages=()):
        """Show the overlaps of a run's sets (None: no run yet)."""
        self.model = Model(proto_lexicon.forms, languages) if proto_lexicon is not None else None
        self.reflex = self.cluster = self.focus = None
        self._filling = True
        self.language.remove_all()
        self.language.append('', 'All languages')
        for language in (self.model.languages if self.model else []):
            self.language.append(language, language)
        self.language.set_active_id('')
        self._filling = False
        if self.model is None:
            self.summary.set_text('Run Batch All Upstream to see the sets that share reflexes.')
        elif not self.model.ov.clusters:
            self.summary.set_text('No two sets of the last run share a reflex.')
        else:
            self.summary.set_text(self.model.summary())
        self.fill_list()
        self.show_table()

    # -- the list --------------------------------------------------------------

    def _on_mode(self, button):
        if not button.get_active():
            return
        self.mode = 'reflexes' if button is self.reflexes_button else 'clusters'
        self.fill_list()

    def _matches(self, key):
        reflex = self.model.reflex(key)
        language = self.language.get_active_id()
        if language and reflex.language != language:
            return False
        query = self.search.get_text().strip().lower()
        return not query or any(query in (text or '').lower() for text in
                                (reflex.glyphs, self.model.fuzzied.get(key), reflex.gloss, reflex.id))

    def fill_list(self):
        """The overlapping reflexes (or clusters) that pass the filters."""
        self._filling = True
        self.list_store.clear()
        least = int(self.min_sets.get_active_id() or 2)
        if self.model is not None:
            ov, rank = self.model.ov, {l: n for n, l in enumerate(self.model.languages)}
            if self.mode == 'reflexes':
                titles = ('Language', 'Reflex', 'Gloss', 'Sets')
                keys = [k for k in ov.multi if len(ov.sets_of[k]) >= least and self._matches(k)]
                keys.sort(key=lambda k: (-len(ov.sets_of[k]), rank.get(ov.reflexes[k].language, len(rank)),
                                         ov.reflexes[k].glyphs))
                for key in keys:
                    reflex = ov.reflexes[key]
                    self.list_store.append([reflex.language, self.model.label(key), reflex.gloss,
                                            str(len(ov.sets_of[key])), key])
                self.count.set_text(f'{len(keys)} reflex{"" if len(keys) == 1 else "es"}')
            else:
                titles = ('Cluster', 'Reconstructions', 'Meaning', 'Sets · reflexes')
                shown = 0
                for number, cluster in enumerate(ov.clusters, 1):
                    if len(cluster) < least or not any(self._matches(k) for k in ov.cluster_reflexes(cluster)):
                        continue
                    recons = []
                    for index in cluster:
                        for recon in self.model.reconstructions(index):
                            if recon not in recons:
                                recons.append(recon)
                    label = ' / '.join('*' + r for r in recons[:3]) + (' …' if len(recons) > 3 else '')
                    self.list_store.append([f'#{number}', label, self.model.mel_gloss(cluster[0]),
                                            f'{len(cluster)} · {len(ov.cluster_reflexes(cluster))}', number])
                    shown += 1
                self.count.set_text(f'{shown} cluster{"" if shown == 1 else "s"}')
        else:
            titles = ('', '', '', '')
            self.count.set_text('')
        for column, title in zip(self.list_titles, titles):
            column.set_title(title)
        self._filling = False
        self._select_in_list()

    def _select_in_list(self):
        chosen = self.reflex if self.mode == 'reflexes' else self.cluster
        for row in self.list_store:
            if chosen is not None and row[4] == chosen:
                self._filling = True
                self.list.get_selection().select_iter(row.iter)
                self.list.scroll_to_cell(row.path, None, False, 0, 0)
                self._filling = False
                return

    def _list_key(self, model, iter_):
        """The form menu's key of a row of the list: (language, form, gloss)."""
        key = model.get_value(iter_, 4)
        if self.mode != 'reflexes' or self.model is None or key not in self.model.ov.reflexes:
            return None
        reflex = self.model.reflex(key)
        return (reflex.language, reflex.glyphs, reflex.gloss)

    def _on_list_selection(self, selection):
        if self._filling:
            return
        model, iter_ = selection.get_selected()
        if iter_ is not None:
            self._choose_row(model, model.get_path(iter_))

    def _choose_row(self, model, path):
        """Show what a row of the list is (also when it is chosen again,
        e.g. the cluster of the reflex shown, to see all of it)."""
        if self.mode == 'reflexes':
            self.choose_reflex(model[path][4])
        else:
            self.choose_cluster(model[path][4])

    def choose_reflex(self, key):
        self.reflex = key
        self.cluster = self.model.cluster_of[self.model.ov.sets_of[key][0]]
        self.scope = 'cluster' if len(self.model.cluster(self.cluster)) <= BIG_CLUSTER else 'reflex'
        self.focus = None
        self.show_table()

    def choose_cluster(self, number):
        self.reflex, self.cluster, self.scope, self.focus = None, number, 'cluster', None
        self.show_table()

    # -- the table -------------------------------------------------------------

    def _on_scope(self, button, scope):
        if button.get_active() and not self._filling:
            self.scope = scope
            self.show_table()

    def shown_sets(self):
        ordered = self.model.ordered(self.cluster)
        if self.reflex is None or self.scope == 'cluster':
            return ordered
        keep = set(self.model.ov.sets_of[self.reflex])
        if self.scope == 'neighbours':
            ov = self.model.ov
            for index in list(keep):
                for key in ov.sets[index].reflexes:
                    keep.update(ov.sets_of[key])
        return [index for index in ordered if index in keep]

    def show_table(self):
        for child in self.table_pane.get_children():
            self.table_pane.remove(child)
        model = self.model
        if model is None or self.cluster is None:
            self.title.set_text('' if model is None or not model.ov.clusters else
                                'Choose a reflex or a cluster on the left to see the sets it belongs to.')
            self.scope_box.hide()
            self.only_shared.hide()
            self.view_box.hide()
            self.show_details()
            return
        ov, cluster = model.ov, model.cluster(self.cluster)
        sets = self.shown_sets()
        title = []
        if self.reflex is not None:
            reflex = model.reflex(self.reflex)
            title.append(f'{esc(reflex.language)} <b>{esc(model.label(self.reflex))}</b> '
                         f'“{esc(reflex.gloss)}” is in {len(ov.sets_of[self.reflex])} sets. ')
        n_reflexes = len(ov.cluster_reflexes(cluster))
        title.append(f'<span alpha="70%">Cluster {self.cluster}: {len(cluster)} sets, '
                     f'{n_reflexes} reflex{"" if n_reflexes == 1 else "es"}'
                     + (f'; showing {len(sets)}' if len(sets) < len(cluster) else '') + '.</span>')
        self.title.set_markup(''.join(title))
        self._filling = True
        self.scope_buttons[self.scope].set_active(True)
        self._filling = False
        self.scope_box.set_visible(self.reflex is not None
                                   and len(cluster) > len(ov.sets_of[self.reflex]))
        self.view_box.show()
        self.only_shared.set_visible(self.view_mode == 'table')
        if self.focus not in sets:
            self.focus = None
        if self.view_mode == 'venn':
            self.show_venn(sets)
            self.show_details()
            return

        members = [ov.sets[index].reflexes for index in sets]
        keys = ov.order_rows(sets, model.languages)
        shared = {key for key in keys if sum(key in m for m in members) > 1}
        if self.only_shared.get_active():
            keys = [key for key in keys if key in shared]
        rows, last = [], None
        for key in keys:
            language = ov.reflexes[key].language
            if language != last:
                rows.append(('language', language))
                last = language
            rows.append(('reflex', key))
        everything_else = [set().union(*(m for j, m in enumerate(members) if j != i))
                           for i in range(len(sets))]
        rows.append(('foot', 'reflexes', [str(len(m)) for m in members]))
        rows.append(('foot', 'only in this set',
                     [str(len(m - others)) for m, others in zip(members, everything_else)]))

        store = Gtk.ListStore(object)
        for row in rows:
            store.append([row])
        view = Gtk.TreeView(model=store, enable_search=False,
                            enable_grid_lines=Gtk.TreeViewGridLines.VERTICAL)
        view.get_selection().set_mode(Gtk.SelectionMode.SINGLE)

        def ground(cell, row):
            kind = row[0]
            colour = (LANGUAGE_GROUND if kind == 'language' else FOOT_GROUND if kind == 'foot'
                      else SHARED_GROUND if row[1] in shared else None)
            cell.set_property('cell-background', colour)

        def render_label(column, cell, store, iter_, _data):
            row = store[iter_][0]
            ground(cell, row)
            if row[0] == 'language':
                cell.set_property('markup', f'<b>{esc(row[1])}</b>')
            elif row[0] == 'foot':
                cell.set_property('markup', f'<i>{esc(row[1])}</i>')
            else:
                reflex = ov.reflexes[row[1]]
                cell.set_property('markup', f'{esc(model.label(row[1]))}  '
                                            f'<small><span alpha="65%">{esc(reflex.gloss)}</span></small>')

        cell = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn('Reflex', cell)
        column.set_cell_data_func(cell, render_label)
        column.set_resizable(True)
        view.append_column(column)

        def render_member(column, cell, store, iter_, i):
            row = store[iter_][0]
            ground(cell, row)
            if row[0] == 'reflex':
                cell.set_property('text', IN if row[1] in members[i] else '')
            elif row[0] == 'foot':
                cell.set_property('text', row[2][i])
            else:
                cell.set_property('text', '')

        for i, index in enumerate(sets):
            cell = Gtk.CellRendererText(xalign=0.5)
            column = Gtk.TreeViewColumn()
            column.pack_start(cell, True)
            column.set_cell_data_func(cell, render_member, i)
            mark = '▸ ' if index == self.focus else ''
            header = Gtk.Label(justify=Gtk.Justification.CENTER)
            header.set_markup(f'{mark}<b>{esc(self.set_name(index))}</b>'
                              f'\n<small>{esc(self.set_gloss(index))}</small>')
            header.set_tooltip_text('\n'.join(f'*{glyphs}   {" ".join(ids)}'
                                              for glyphs, ids in model.correspondences(index))
                                    + '\nClick for the details of this set')
            header.show()
            column.set_widget(header)
            column.set_alignment(0.5)
            column.set_clickable(True)
            column.connect('clicked', lambda _c, index=index: self.focus_set(index))
            view.append_column(column)
        filler = Gtk.TreeViewColumn()          # takes the width left, not the last set
        filler.set_expand(True)
        view.append_column(filler)

        def row_key(store, iter_):
            row = store.get_value(iter_, 0)
            if row[0] != 'reflex':
                return None
            reflex = ov.reflexes[row[1]]
            return (reflex.language, reflex.glyphs, reflex.gloss)

        if self.form_actions:
            self.form_actions.attach(view, row_key)
        view.connect('row-activated', self._on_row_activated)
        self.table_pane.add(view)
        view.show()
        if self.reflex is not None:
            for row in store:
                if row[0] == ('reflex', self.reflex):
                    view.get_selection().select_iter(row.iter)
                    GLib.idle_add(lambda path=row.path: view.scroll_to_cell(path, None, True, 0.3, 0)
                                  and False)
                    break
        self.show_details()

    def _on_row_activated(self, view, path, _column):
        row = view.get_model()[path][0]
        if row[0] == 'reflex' and row[1] in self.model.ov.reflexes:
            self.reflex = row[1]
            self.show_table()

    # -- the Euler diagram ------------------------------------------------------

    def _on_view(self, button, mode):
        if button.get_active() and not self._filling:
            self.view_mode = mode
            self.show_table()

    def set_name(self, index):
        """A set as the diagram names it: its (first) reconstruction, with
        the correspondence ids that tell it from other sets of the cluster
        with the same reconstruction; if another set shown still has the
        same name (the same correspondences, another MEL), the first of its
        MEL's glosses the other's lacks, else its MEL, else its number."""
        def name(i):
            recons, tag = self.model.reconstructions(i), self.model.tag(i)
            return ('*' + recons[0] + (f' [{tag}]' if tag else '')
                    + (f' +{len(recons) - 1}' if len(recons) > 1 else ''))
        own = name(index)
        alike = [i for i in self.shown_sets() if i != index and name(i) == own]
        if not alike:
            return own
        others = {gloss for i in alike for gloss in self.model.mel_glosses(i)}
        gloss = next((g for g in self.model.mel_glosses(index) if g not in others), None)
        if gloss:
            return f'{own} ({gloss})'
        mel = self.model.mel_id(index)
        if mel and all(self.model.mel_id(i) != mel for i in alike):
            return f'{own} ({mel})'
        return f'{own} (set {self.model.ov.sets[index].id})'

    def set_gloss(self, index):
        """The meaning shown under a set's name, unless the name has it."""
        gloss = self.model.mel_gloss(index)
        return '' if self.set_name(index).endswith(f'({gloss})') else gloss

    def show_venn(self, sets):
        """The Euler diagram of venn_sets, with a check box per set shown to
        choose them (at first: the chosen reflex's sets, if two to EULER_MAX,
        else the first EULER_MAX)."""
        ov = self.model.ov
        context = (self.cluster, self.reflex, tuple(sets))
        if self._venn_for != context:
            self._venn_for = context
            own = [i for i in sets if self.reflex is not None and self.reflex in ov.sets[i].reflexes]
            self.venn_sets = (own if 2 <= len(own) <= overlaps.EULER_MAX else sets)[:overlaps.EULER_MAX]
            self.venn_region = None
        chosen = self.venn_sets
        layout = None
        if 2 <= len(chosen) <= overlaps.EULER_MAX:
            regions = {mask: self.in_language_order(keys) for mask, keys
                       in overlaps.venn_regions([ov.sets[i].reflexes for i in chosen]).items()}
            # each region's reflexes written in it, a line each, as in the 1994 paper
            lines = {mask: self._venn_lines(keys) for mask, keys in regions.items()}
            widths = {mask: [self._venn_width(line) for line in ls] for mask, ls in lines.items() if ls}
            labels = [self._venn_size(self._venn_label(index, '#000000'), 15) for index in chosen]
            layout = overlaps.euler_layout(len(chosen), widths, labels)
        if layout is not None:
            scale, placed = overlaps.venn_arrange(layout, widths, lambda k: self._venn_width(self._venn_more(k)))
            self._venn, self._venn_words = (layout, regions), (scale, lines, placed)
        else:
            self._venn, self._venn_words, self.venn_region = None, None, None

        picker = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False,
                             max_children_per_line=8, column_spacing=14, row_spacing=2)
        for index in sets:
            check = Gtk.CheckButton()
            label = Gtk.Label()
            swatch = (f'<span foreground="{overlaps.VENN_COLOURS[chosen.index(index)]}">■</span> '
                      if index in chosen else '')
            label.set_markup(f'{swatch}<b>{esc(self.set_name(index))}</b> '
                             f'<small>{esc(self.set_gloss(index))}</small>')
            check.set_tooltip_text('\n'.join(f'*{glyphs}   {" ".join(ids)}'
                                             for glyphs, ids in self.model.correspondences(index)))
            check.add(label)
            check.set_active(index in chosen)
            check.connect('toggled', self._on_venn_set, index)
            picker.add(check)
        area = Gtk.DrawingArea(hexpand=True, vexpand=True)
        # big enough for the words to be VENN_TEXT_MIN pixels or more (the pane scrolls)
        grow = (self._venn_words[0] if self._venn_words else 1) * overlaps.VENN_TEXT_MIN / overlaps.VENN_TEXT
        size = (self._venn[0]['width'], self._venn[0]['height']) if self._venn else overlaps.VENN_SIZE
        area.set_size_request(int(size[0] * grow), int(size[1] * grow))
        area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK)
        area.connect('draw', self._draw_venn)
        area.connect('button-press-event', self._on_venn_click)
        area.connect('motion-notify-event', self._on_venn_motion)
        self.venn_area = area
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.pack_start(picker, False, False, 0)
        box.pack_start(area, True, True, 0)
        if self._venn is not None and self._venn[0].get('missing'):
            # combinations no room was found for: their reflexes, under the diagram
            regions = self._venn[1]
            missing = wrapped_label('<span alpha="70%">Not drawn: no room was found for these.</span>\n'
                                    + '\n'.join(f'<b>{esc(self._region_text(mask))}</b>: '
                                                + ', '.join(self._venn_lines(regions[mask]))
                                                for mask in self._venn[0]['missing']))
            missing.set_margin_start(6)
            box.pack_start(missing, False, False, 0)
        self.table_pane.add(box)
        box.show_all()

    def in_language_order(self, keys):
        rank = {language: n for n, language in enumerate(self.model.languages)}
        return sorted(keys, key=lambda k: (rank.get(self.model.reflex(k).language, len(rank)),
                                           self.model.reflex(k).glyphs))

    def _venn_font(self, size):
        """The window's font, size units high (in the diagram's units)."""
        font = self.get_pango_context().get_font_description().copy()
        font.set_absolute_size(size * Pango.SCALE)
        return font

    def _venn_line(self, key, gloss=False):
        """A reflex as a region shows it: 'language form' (and its meaning,
        if gloss), bold if it is the chosen one."""
        reflex = self.model.reflex(key)
        markup = f'<span alpha="60%">{esc(reflex.language)}</span> {esc(reflex.glyphs)}'
        if gloss and reflex.gloss:
            text = reflex.gloss if len(reflex.gloss) <= 24 else reflex.gloss[:23] + '…'
            markup += f' <i><span alpha="60%">‘{esc(text)}’</span></i>'
        return f'<b>{markup}</b>' if key == self.reflex else markup

    def _venn_lines(self, keys):
        """A region's lines: reflexes that read the same (homophones, which
        correspondences cannot tell apart) with their meanings."""
        reads = collections.Counter((self.model.reflex(k).language, self.model.reflex(k).glyphs) for k in keys)
        return [self._venn_line(k, reads[self.model.reflex(k).language, self.model.reflex(k).glyphs] > 1)
                for k in keys]

    @staticmethod
    def _venn_more(k):
        return f'<i><span alpha="60%">+{k} more</span></i>'

    def _venn_size(self, markup, size):
        """How wide and high markup is in the window's font, size units high."""
        layout = self.create_pango_layout('')
        layout.set_font_description(self._venn_font(size))
        layout.set_alignment(Pango.Alignment.CENTER)
        layout.set_markup(markup, -1)
        return tuple(v / Pango.SCALE for v in layout.get_size())

    def _venn_width(self, markup):
        """How wide markup is in the regions' font, at overlaps.VENN_TEXT."""
        return self._venn_size(markup, overlaps.VENN_TEXT)[0]

    def _venn_label(self, index, colour):
        """A set's name as the diagram shows it, with its meaning under it."""
        gloss = self.set_gloss(index)
        return (f'<span foreground="{colour}">■</span> <b>{esc(self.set_name(index))}</b>'
                + (f'\n<small><span alpha="70%">{esc(gloss)}</span></small>' if gloss else ''))

    def _on_venn_set(self, check, index):
        if check.get_active() and index not in self.venn_sets:
            self.venn_sets.append(index)
            if len(self.venn_sets) > overlaps.EULER_MAX:
                self.venn_sets.pop(0)
        elif not check.get_active() and index in self.venn_sets:
            self.venn_sets.remove(index)
        self.venn_region = None
        GLib.idle_add(lambda: self.show_table() and False)   # not while the box is toggling

    def _region_text(self, mask):
        """'In *A and *B, not in *C' for a region ('not in the other 5' past two)."""
        names = [self.set_name(i) for i in self.venn_sets]
        inside = [n for b, n in enumerate(names) if mask >> b & 1]
        outside = [n for b, n in enumerate(names) if not mask >> b & 1]

        def listed(items, conjunction):
            return items[0] if len(items) == 1 else ', '.join(items[:-1]) + f' {conjunction} ' + items[-1]
        if not outside:
            return f'In all {len(inside)} sets' if len(inside) > 2 else f'In both {listed(inside, "and")}'
        if len(inside) == 1:
            return f'Only in {inside[0]}'
        rest = listed(outside, 'or') if len(outside) <= 2 else f'the other {len(outside)}'
        return f'In {listed(inside, "and")}, not in {rest}'

    def _venn_point(self, x, y):
        ox, oy, scale = self._venn_transform
        return (x - ox) / scale, (y - oy) / scale

    def _draw_venn(self, area, cr):
        width, height = area.get_allocated_width(), area.get_allocated_height()
        if self._venn is None:
            layout = area.create_pango_layout('')
            layout.set_markup(f'<span alpha="70%">Tick two to {overlaps.EULER_MAX} sets above.</span>', -1)
            w, h = layout.get_pixel_size()
            cr.move_to((width - w) / 2, (height - h) / 2)
            PangoCairo.show_layout(cr, layout)
            return
        venn, regions = self._venn
        grow = self._venn_words[0]
        # as big as the room allows, but a small diagram not blown up
        scale = min(width / venn['width'], height / venn['height'], VENN_GROW_MAX * grow)
        ox, oy = (width - venn['width'] * scale) / 2, (height - venn['height'] * scale) / 2
        self._venn_transform = (ox, oy, scale)
        cr.translate(ox, oy)
        cr.scale(scale, scale)

        def ellipse(shape):
            cr.save()
            cr.translate(shape['cx'], shape['cy'])
            cr.rotate(math.radians(shape['angle']))
            cr.scale(shape['rx'], shape['ry'])
            cr.new_path()
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()

        for shape in venn['shapes']:
            ellipse(shape)
            cr.set_source_rgba(*rgb(shape['colour']), 0.13)
            cr.fill()
        if self.venn_region:   # the region chosen, as the selection is drawn
            cr.save()
            for b, shape in enumerate(venn['shapes']):
                if self.venn_region >> b & 1:
                    ellipse(shape)
                else:                              # outside it
                    cr.new_path()
                    cr.rectangle(-venn['width'], -venn['height'], 3 * venn['width'], 3 * venn['height'])
                    cr.save()
                    cr.translate(shape['cx'], shape['cy'])
                    cr.rotate(math.radians(shape['angle']))
                    cr.scale(shape['rx'], shape['ry'])
                    cr.arc_negative(0, 0, 1, 2 * math.pi, 0)
                    cr.restore()
                    cr.set_fill_rule(1)            # cairo.FILL_RULE_EVEN_ODD
                cr.clip()
            cr.set_source_rgb(*rgb('#dde7f5'))
            cr.paint()
            cr.restore()
        for shape in venn['shapes']:
            ellipse(shape)
            cr.set_source_rgba(*rgb(shape['colour']), 0.9)
            cr.set_line_width(2 / scale)
            cr.stroke()

        _, lines, placed = self._venn_words

        def text(markup, x, y, size):
            # the diagram is drawn grow times its layout's size or more, so
            # size / grow units are size pixels or more
            layout = area.create_pango_layout('')     # in the window's font
            layout.set_font_description(self._venn_font(size / grow))
            layout.set_alignment(Pango.Alignment.CENTER)
            layout.set_markup(markup, -1)
            w, h = (v / Pango.SCALE for v in layout.get_size())
            cr.move_to(x - w / 2, y - h / 2)
            PangoCairo.show_layout(cr, layout)

        cr.set_source_rgb(0.12, 0.12, 0.12)
        for index, shape in zip(self.venn_sets, venn['shapes']):
            text(self._venn_label(index, shape['colour']), shape['label_x'], shape['label_y'], 15)
        for mask, spots in placed.items():
            for i, x, y in spots:
                if i is not None:
                    markup = lines[mask][i]
                elif len(spots) > 1:                       # "+k more" after the lines shown
                    markup = self._venn_more(len(regions[mask]) - len(spots) + 1)
                else:                                      # no room for words: how many
                    markup = f'<b>{len(regions[mask])}</b>'
                text(markup, x, y, overlaps.VENN_TEXT)

    def _on_venn_click(self, area, event):
        if self._venn is None:
            return False
        mask = overlaps.venn_mask_at(self._venn[0], *self._venn_point(event.x, event.y))
        self.venn_region = mask or None
        area.queue_draw()
        self.show_details()
        return True

    def _on_venn_motion(self, area, event):
        mask = (overlaps.venn_mask_at(self._venn[0], *self._venn_point(event.x, event.y))
                if self._venn else 0)
        if mask:
            n = len(self._venn[1][mask])
            area.set_tooltip_text(f'{self._region_text(mask)}: {n} reflex{"" if n == 1 else "es"}'
                                  + ('\nClick to list them' if n else ''))
        else:
            area.set_tooltip_text(None)
        window = area.get_window()
        if window is not None:
            window.set_cursor(Gdk.Cursor.new_from_name(area.get_display(), 'pointer') if mask else None)
        return False

    # -- a set's details ------------------------------------------------------

    def focus_set(self, index):
        self.focus = index
        self.show_table()

    def show_details(self):
        if self.model is not None and self.view_mode == 'venn' and self.cluster is not None:
            self.show_button.hide()
            if not self.venn_region or self._venn is None:
                self.details.set_markup('<span alpha="70%">Click a region for its reflexes.</span>')
                return
            keys = self._venn[1][self.venn_region]       # in language order
            lines = [f'<b>{esc(self._region_text(self.venn_region))}</b>: '
                     f'{len(keys)} reflex{"" if len(keys) == 1 else "es"}']
            for key in keys:
                reflex = self.model.reflex(key)
                lines.append(f'{esc(reflex.language)}  <b>{esc(self.model.label(key))}</b>  '
                             f'<span alpha="70%">‘{esc(reflex.gloss)}’</span>')
            self.details.set_markup('\n'.join(lines))
            return
        if self.model is None or self.focus is None:
            self.details.set_markup('<span alpha="70%">Click a set’s header for its details.</span>'
                                    if self.cluster is not None else '')
            self.show_button.hide()
            return
        model, index = self.model, self.focus
        group = model.groups[index]
        mel = getattr(group[0], 'mel', None)
        mel_id = getattr(mel, 'id', '') or ''
        glosses = ', '.join(getattr(mel, 'glosses', None) or [])
        lines = [f'<b>Set {esc(model.ov.sets[index].id)}</b>'
                 + (f'  ·  MEL {esc(mel_id)}' if mel_id else '')
                 + (f'  ·  {esc(glosses)}' if glosses else '')]
        for proto_form in group:
            ids = ' '.join(RE.correspondences_as_ids(proto_form.correspondences).split())
            lines.append(f'*{esc(proto_form.glyphs)}   <tt>{esc(ids)}</tt>')
        sets = self.shown_sets()
        own = model.ov.sets[index].reflexes
        others = set().union(*(model.ov.sets[i].reflexes for i in sets if i != index))
        lines.append(f'{len(own)} reflexes; {len(own & others)} also in the other sets shown, '
                     f'{len(own - others)} only in this one.')
        self.details.set_markup('\n'.join(lines))
        self.show_button.set_visible(self.show_set is not None)

    def _on_show_set(self, _button):
        if self.show_set is not None and self.focus is not None:
            self.show_set(self.model.groups[self.focus][0])
