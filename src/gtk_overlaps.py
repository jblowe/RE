"""View > Overlapping Sets...: the cognate sets of the last run that share
reflexes, as the web interface's Overlaps tab shows them.

A reflex overlaps when it is in more than one set; a cluster is a chain of
sets linked by shared reflexes (overlaps.py does the analysis, for this
window, the statistics and the web interface alike). Left, the overlapping
reflexes, or the clusters; right, the chosen cluster as a table: a column per
set (its reconstruction and meaning), a row per reflex, grouped by language,
with ● where the reflex is in the set. Below it, the details of a set whose
header was clicked.
"""
import collections
import itertools

import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, GLib, Pango

import RE
import overlaps
from gtk_common import Pane, make_clickable_button, use_light_selection, wrapped_label

IN = '●'
SHARED_GROUND = '#fdf1c7'     # a reflex in more than one of the sets shown
LANGUAGE_GROUND = '#ececec'   # a language's heading row
FOOT_GROUND = '#f6f6f6'
BIG_CLUSTER = 8   # a reflex chosen in a larger cluster first shows its own sets only
MIN_SETS = (2, 3, 4, 5, 10)


def esc(text):
    return GLib.markup_escape_text(text or '')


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

    def mel_gloss(self, index):
        mel = getattr(self.groups[index][0], 'mel', None)
        glosses = getattr(mel, 'glosses', None) or []
        return glosses[0] if glosses else ''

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
        tools = Gtk.Box(spacing=12)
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
            'set’s header for its details; right-click a reflex for its actions.</small>')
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
        self.only_shared.show()
        if self.focus not in sets:
            self.focus = None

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
            recons = model.reconstructions(index)
            mark = '▸ ' if index == self.focus else ''
            header = Gtk.Label(justify=Gtk.Justification.CENTER)
            header.set_markup(f'{mark}<b>*{esc(recons[0])}</b>'
                              + (f' +{len(recons) - 1}' if len(recons) > 1 else '')
                              + f'\n<small>{esc(model.mel_gloss(index))}</small>')
            header.set_tooltip_text('\n'.join('*' + r for r in recons)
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

    # -- a set's details ------------------------------------------------------

    def focus_set(self, index):
        self.focus = index
        self.show_table()

    def show_details(self):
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
