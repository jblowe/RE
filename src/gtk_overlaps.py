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
Below it, the details of a set whose header was clicked, or what keeps the
sets of a region apart (their correspondence ids and MELs, with links to the
correspondences' rows, the MEL window and the Sets pane); a set's name in the
diagram opens a popover with those links.
"""
import collections
import itertools
import math

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gtk, Gdk, GLib, Pango, PangoCairo

import RE
import morphology
import overlaps
from gtk_common import (Pane, beside, help_button, make_clickable_button, use_light_selection,
                        wrapped_label)

IN = '●'
SHARED_GROUND = '#fdf1c7'     # a reflex in more than one of the sets shown
LANGUAGE_GROUND = '#ececec'   # a language's heading row
FOOT_GROUND = '#f6f6f6'
VENN_GROW_MAX = 1.5           # a diagram drawn at most this many times the size its words need
VENN_HOMOPHONE_GLOSS = 24     # the most of a meaning written beside reflexes that read the same
VENN_SET_GLOSS = 30           # the most of a set's meaning written under its name (as the web's)
SIDE_WIDTH = 300              # the list of the diagram's reflexes with their meanings
OUT_SWATCH = '#d4d4d4'        # in that list, a set a region is not in
HELP = ('<b>Overlapping sets</b>\n'
        'A reflex is in several sets when their reconstructions or their meanings (MELs) differ. '
        'On the left, the reflexes in more than one set, or the clusters (chains of sets sharing '
        'reflexes); on the right, the sets of the one chosen.\n\n'
        '<b>Table</b>: a column per set, a row per reflex; rows on yellow are in more than one of the '
        'sets shown. Click a set’s header for its details; right-click a reflex for its actions.\n\n'
        '<b>Euler</b>: a circle per set; each region has the reflexes in exactly those sets, and the '
        'list beside the diagram gives their meanings, region by region (the squares: the sets '
        'the region is in). Click a region, or its entry in the list, to see what keeps its sets '
        'apart; click a set’s name for its MEL and correspondences (links to them), and '
        'ctrl-click names to compare those sets. Hover a word for its meaning and the sets it is '
        'in that are not drawn.')
DIFFER_GROUND = '#fde9a9'     # a correspondence id the sets compared differ in
INVISIBLE_SWATCH = '<span alpha="1">■</span> '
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

    def proto_forms(self, index):
        """A set's reconstructions, each with its correspondence ids, as
        correspondences gives them: [(ProtoForm, ids)]."""
        seen = {}
        for proto_form in self.groups[index]:
            ids = tuple(RE.correspondences_as_ids(proto_form.correspondences).split())
            seen.setdefault((proto_form.glyphs, ids), proto_form)
        return [(seen[key], key[1]) for key in sorted(seen)]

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

    def mel(self, index):
        return getattr(self.groups[index][0], 'mel', None)

    def mel_glosses(self, index):
        return list(getattr(self.mel(index), 'glosses', None) or [])

    def meaning(self, index):
        """What a set means: its reflexes' glosses, the commonest first (see
        overlaps.glosses); its MEL is named by its id."""
        return overlaps.glosses(self.ov.sets[index].reflexes, self.ov.reflexes)

    def meaning_text(self, index):
        """'play, jouer': a set's meaning as a line shows it."""
        return morphology.meaning_text(self.meaning(index), 2)

    def mel_id(self, index):
        return getattr(self.mel(index), 'id', '') or ''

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
        super().__init__(title='Overlapping Sets')
        beside(self, parent)      # Show in the Sets pane brings it to the front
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
        self.venn_region = None   # the sets compared (a mask: a region clicked, or names ctrl-clicked)
        self._venn = None         # (layout, regions) drawn, or None
        self._venn_words = None   # (scale, lines, where they go, their widths) of the regions' words
        self._venn_labels = []    # the size of each set's name, as measured for the layout
        self._venn_hover = None   # the set whose name the pointer is on (its place in venn_sets)
        self._popover = None      # a set's popover, while it is up
        self._side_rows = {}      # the rows of the list beside the diagram, by region (mask)
        self._note = ''           # markup: what the last run changed of what is shown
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
        self.venn_glosses = Gtk.CheckButton(label='Glosses', active=True)
        self.venn_glosses.set_tooltip_text('List the reflexes drawn with their meanings beside the '
                                           'diagram, region by region (as Lowe and Mazaudon 1994 do)')
        self.venn_glosses.connect('toggled', lambda _: self.show_table())
        self.venn_glosses.set_no_show_all(True)     # shown with the diagram only
        tools = Gtk.Box(spacing=12)
        tools.pack_start(view_box, False, False, 0)
        tools.pack_start(scope_box, False, False, 0)
        tools.pack_start(self.only_shared, False, False, 0)
        tools.pack_start(self.venn_glosses, False, False, 0)
        # how to read the window: in a popover, not always taking room
        self.help_button = help_button(HELP, 'results', 'How to read this window')
        tools.pack_end(self.help_button, False, False, 0)
        self.table_pane = Pane(vexpand=True, hexpand=True)
        self.details = wrapped_label()
        self.details.set_selectable(True)
        self.details.set_valign(Gtk.Align.START)
        self.details.set_track_visited_links(False)
        self.details.connect('activate-link', self._on_link)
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
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        for widget, expand in ((self.summary, False), (self.title, False), (tools, False),
                               (split, True)):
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
        """Show the overlaps of a run's sets (None: no run yet, or another
        project). Another run keeps what was shown (see _kept), with the
        new sets: change a correspondence or a MEL, run again, and see what
        it did to the same reflex's sets."""
        kept = self._kept() if proto_lexicon is not None else None
        language = self.language.get_active_id() if kept else ''
        self.model = Model(proto_lexicon.forms, languages) if proto_lexicon is not None else None
        self.reflex = self.cluster = self.focus = None
        self.venn_region, self._venn_for, self._note = None, None, ''
        self._filling = True
        self.language.remove_all()
        self.language.append('', 'All languages')
        for name in (self.model.languages if self.model else []):
            self.language.append(name, name)
        self.language.set_active_id(language if self.model and language in self.model.languages else '')
        self._filling = False
        if kept:
            self._restore(kept)
        if self.model is None:
            self.summary.set_text('Run Batch All Upstream to see the sets that share reflexes.')
        elif not self.model.ov.clusters:
            self.summary.set_text('No two sets of the last run share a reflex.')
        else:
            self.summary.set_text(self.model.summary())
        self.fill_list()
        self.show_table()

    # -- across runs -----------------------------------------------------------

    def _signature(self, index):
        """What a set is, across runs: its reconstructions with their ids, its MEL."""
        return (tuple(self.model.correspondences(index)), self.model.mel_id(index))

    def _kept(self):
        """What is shown, to show it again after a run: the reflex chosen
        (its key does not change), the cluster (its reflexes), the sets drawn,
        compared and focused (their signatures and reflexes)."""
        if self.model is None or self.cluster is None:
            return None
        ov = self.model.ov

        def identity(index):
            return self._signature(index), frozenset(ov.sets[index].reflexes)
        compared = self.venn_region or 0
        return {'reflex': self.reflex,
                'in': len(ov.sets_of[self.reflex]) if self.reflex is not None else 0,
                'cluster': frozenset(ov.cluster_reflexes(self.model.cluster(self.cluster))),
                'sets': len(self.model.cluster(self.cluster)),
                'scope': self.scope,
                # the sets drawn, if they were chosen for what is shown
                'venn': [identity(i) for i in self.venn_sets]
                        if self._venn_for == (self.cluster, self.reflex, tuple(self.shown_sets())) else [],
                'compared': [identity(i) for b, i in enumerate(self.venn_sets) if compared >> b & 1],
                'focus': identity(self.focus) if self.focus is not None else None}

    def _restore(self, kept):
        """Show again what _kept kept, in the new run's sets: the same reflex
        if it is still in more than one set, else the cluster with most of the
        old one's reflexes; each set drawn, compared or focused found by its
        signature, else as the set sharing most of its reflexes (half of them
        at least); and a note of what changed."""
        model, ov = self.model, self.model.ov
        key, note = kept['reflex'], ''
        if key is not None and len(ov.sets_of.get(key, ())) > 1:
            self.reflex, self.scope = key, kept['scope']
            self.cluster = model.cluster_of[ov.sets_of[key][0]]
            if len(ov.sets_of[key]) != kept['in']:
                note = f'Before this run it was in {kept["in"]}.'
        else:
            scores = [(len(kept['cluster'] & set(ov.cluster_reflexes(cluster))), number)
                      for number, cluster in enumerate(ov.clusters, 1)]
            best = max(scores, default=(0, None))
            if best[0]:
                self.cluster, self.scope = best[1], 'cluster'
            if key is not None:
                reflex, now = ov.reflexes.get(key), len(ov.sets_of.get(key, ()))
                what = (f'{esc(reflex.language)} <b>{esc(reflex.glyphs)}</b> “{esc(reflex.gloss)}”'
                        if reflex is not None else 'The reflex chosen')
                note = (f'{what} is in {"one set" if now == 1 else f"{now} sets"} now; before this run '
                        f'it was in {kept["in"]}.')
            elif self.cluster is not None and len(model.cluster(self.cluster)) != kept['sets']:
                note = f'Before this run it had {kept["sets"]} sets.'
        self._note = note
        if self.cluster is None:
            return
        sets = self.shown_sets()

        def find(identity, taken):
            signature, reflexes = identity
            for index in sets:
                if index not in taken and self._signature(index) == signature:
                    return index
            score, index = max(((len(reflexes & ov.sets[i].reflexes) / len(reflexes | ov.sets[i].reflexes), i)
                                for i in sets if i not in taken), default=(0, None))
            return index if score >= 0.5 else None
        venn = []
        for identity in kept['venn']:
            index = find(identity, venn)
            if index is not None:
                venn.append(index)
        if len(venn) >= 2:          # else show_venn chooses them, as for a reflex chosen
            self.venn_sets = venn[:overlaps.EULER_MAX]
            self._venn_for = (self.cluster, self.reflex, tuple(sets))
            compared = {find(identity, []) for identity in kept['compared']}
            self.venn_region = sum(1 << b for b, index in enumerate(self.venn_sets) if index in compared) or None
        if kept['focus'] is not None:
            self.focus = find(kept['focus'], [])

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
                    meaning = morphology.meaning_text(
                        overlaps.glosses(ov.cluster_reflexes(cluster), ov.reflexes), 2)
                    self.list_store.append([f'#{number}', label, meaning,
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
        self._note = ''
        self.reflex = key
        self.cluster = self.model.cluster_of[self.model.ov.sets_of[key][0]]
        self.scope = 'cluster' if len(self.model.cluster(self.cluster)) <= BIG_CLUSTER else 'reflex'
        self.focus = None
        self.show_table()

    def choose_cluster(self, number):
        self._note = ''
        self.reflex, self.cluster, self.scope, self.focus = None, number, 'cluster', None
        self.show_table()

    # -- the table -------------------------------------------------------------

    def _on_scope(self, button, scope):
        if button.get_active() and not self._filling:
            self.scope = scope
            self.show_table()

    def _note_markup(self):
        """What the last run changed of what is shown (see _restore)."""
        return f'<span foreground="#1a7f37">{self._note}</span> ' if self._note else ''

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
            self.title.set_markup('' if model is None else
                                  self._note_markup() + ('' if not model.ov.clusters else
                                  'Choose a reflex or a cluster on the left to see the sets it belongs to.'))
            self.scope_box.hide()
            self.only_shared.hide()
            self.venn_glosses.hide()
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
        if self._note and self.reflex is not None:
            title.insert(1, self._note_markup())
        elif self._note:
            title.insert(0, self._note_markup())
        self.title.set_markup(''.join(title))
        self._filling = True
        self.scope_buttons[self.scope].set_active(True)
        self._filling = False
        self.scope_box.set_visible(self.reflex is not None
                                   and len(cluster) > len(ov.sets_of[self.reflex]))
        self.view_box.show()
        self.only_shared.set_visible(self.view_mode == 'table')
        self.venn_glosses.set_visible(self.view_mode == 'venn')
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
        reflexes' glosses the others' lack, else its MEL, else its number."""
        def name(i):
            recons, tag = self.model.reconstructions(i), self.model.tag(i)
            return ('*' + recons[0] + (f' [{tag}]' if tag else '')
                    + (f' +{len(recons) - 1}' if len(recons) > 1 else ''))
        own = name(index)
        alike = [i for i in self.shown_sets() if i != index and name(i) == own]
        if not alike:
            return own
        others = {gloss for i in alike for gloss in self.model.meaning(i)}
        gloss = next((g for g in self.model.meaning(index) if g not in others), None)
        if gloss:
            return f'{own} ({gloss})'
        mel = self.model.mel_id(index)
        if mel and all(self.model.mel_id(i) != mel for i in alike):
            return f'{own} ({mel})'
        return f'{own} (set {self.model.ov.sets[index].id})'

    def set_gloss(self, index):
        """The meaning shown under a set's name, unless the name has it."""
        gloss = self.model.meaning_text(index)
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
        self._venn_hover = None
        if layout is not None:
            scale, placed = overlaps.venn_arrange(layout, widths, lambda k: self._venn_width(self._venn_more(k)))
            self._venn, self._venn_words = (layout, regions), (scale, lines, placed, widths)
            self._venn_labels = labels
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
        body = Gtk.Box(spacing=8)
        body.pack_start(area, True, True, 0)
        self._side_rows = {}
        if self._venn is not None and self.venn_glosses.get_active():
            body.pack_start(self._venn_side(), False, False, 0)
        box.pack_start(body, True, True, 0)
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

    def _venn_side(self):
        """The reflexes drawn with their meanings, as Lowe and Mazaudon 1994
        list them beside their diagrams: a row per region, the sets it is in
        (a square per set drawn, in its colour if the region is in it), then
        its reflexes; the regions in most sets first. A row clicked compares
        the region's sets, as clicking the region does."""
        layout, regions = self._venn
        colours = [shape['colour'] for shape in layout['shapes']]
        missing = set(layout.get('missing') or [])
        masks = sorted((mask for mask, keys in regions.items() if keys),
                       key=lambda mask: (-bin(mask).count('1'), [-(mask >> b & 1) for b in range(len(colours))]))
        listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, activate_on_single_click=True)
        for mask in masks:
            strip = ''.join(f'<span foreground="{colour if mask >> b & 1 else OUT_SWATCH}">■</span>'
                            for b, colour in enumerate(colours))
            keys = regions[mask]
            lines = [f'{strip}  <small><span alpha="60%">{len(keys)}'
                     + (' · not drawn' if mask in missing else '') + '</span></small>']
            for key in keys:
                reflex = self.model.reflex(key)
                line = (f'<span alpha="60%">{esc(reflex.language)}</span> {esc(reflex.glyphs)}'
                        + (f'  <i><span alpha="70%">{esc(reflex.gloss)}</span></i>' if reflex.gloss else ''))
                lines.append(f'<b>{line}</b>' if key == self.reflex else line)
            label = Gtk.Label(xalign=0, margin=4)
            label.set_line_wrap(True)
            label.set_max_width_chars(36)
            label.set_markup('\n'.join(lines))
            row = Gtk.ListBoxRow()
            row.add(label)
            row.set_tooltip_text(self._region_text(mask) + ('\nClick to see what keeps these sets apart'
                                                             if mask & (mask - 1) else ''))
            row.mask = mask
            listbox.add(row)
            self._side_rows[mask] = row
        listbox.connect('row-activated', self._on_side_row)
        side = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        side.set_size_request(SIDE_WIDTH, -1)
        side.add(listbox)
        return side

    def _on_side_row(self, _listbox, row):
        self.venn_region = row.mask
        self.venn_area.queue_draw()
        self.show_details()

    def _sync_side(self):
        """The region compared selected in the list beside the diagram."""
        rows = self._side_rows
        if not rows:
            return
        listbox = next(iter(rows.values())).get_parent()
        row = rows.get(self.venn_region)
        if row is not None:
            listbox.select_row(row)
        else:
            listbox.unselect_all()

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
            most = VENN_HOMOPHONE_GLOSS
            text = reflex.gloss if len(reflex.gloss) <= most else reflex.gloss[:most - 1] + '…'
            markup += f' <i><span alpha="60%">‘{esc(text)}’</span></i>'
        return f'<b>{markup}</b>' if key == self.reflex else markup

    def _venn_lines(self, keys):
        """A region's lines: reflexes that read the same (homophones, which
        correspondences cannot tell apart) with their meanings; the others'
        are in the list beside the diagram."""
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

    def _venn_label(self, index, colour, hover=False):
        """A set's name as the diagram shows it, with its meaning under it
        (underlined, as a link is, under the pointer)."""
        gloss = self.set_gloss(index)
        if len(gloss) > VENN_SET_GLOSS:
            gloss = gloss[:VENN_SET_GLOSS - 1] + '…'
        name = esc(self.set_name(index))
        if hover:
            name = f'<u>{name}</u>'
        return (f'<span foreground="{colour}">■</span> <b>{name}</b>'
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
        for b, shape in enumerate(venn['shapes']):
            ellipse(shape)
            cr.set_source_rgba(*rgb(shape['colour']), 0.9)
            # the set under the pointer, and the sets compared, outlined thicker
            thick = b == self._venn_hover or (self.venn_region or 0) >> b & 1
            cr.set_line_width((4 if thick else 2) / scale)
            cr.stroke()

        _, lines, placed, _ = self._venn_words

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
        for b, (index, shape) in enumerate(zip(self.venn_sets, venn['shapes'])):
            text(self._venn_label(index, shape['colour'], b == self._venn_hover),
                 shape['label_x'], shape['label_y'], 15)
        for mask, spots in placed.items():
            for i, x, y in spots:
                if i is not None:
                    markup = lines[mask][i]
                elif len(spots) > 1:                       # "+k more" after the lines shown
                    markup = self._venn_more(len(regions[mask]) - len(spots) + 1)
                else:                                      # no room for words: how many
                    markup = f'<b>{len(regions[mask])}</b>'
                text(markup, x, y, overlaps.VENN_TEXT)

    def _venn_hit(self, x, y):
        """What is at (x, y) of the drawing: ('name', b) for the name of the
        set venn_sets[b], ('word', key) for a reflex written in a region,
        ('region', mask), or None."""
        if self._venn is None:
            return None
        layout, regions = self._venn
        x, y = self._venn_point(x, y)
        grow, _, placed, widths = self._venn_words
        # drawn grow times smaller than measured (see _draw_venn)
        for b, (shape, (w, h)) in enumerate(zip(layout['shapes'], self._venn_labels)):
            if abs(x - shape['label_x']) <= w / grow / 2 and abs(y - shape['label_y']) <= h / grow / 2:
                return ('name', b)
        for mask, spots in placed.items():
            for i, sx, sy in spots:
                if (i is not None and abs(x - sx) <= widths[mask][i] / grow / 2
                        and abs(y - sy) <= overlaps.VENN_LINE / grow / 2):
                    return ('word', regions[mask][i])
        mask = overlaps.venn_mask_at(layout, x, y)
        return ('region', mask) if mask else None

    def _on_venn_click(self, area, event):
        hit = self._venn_hit(event.x, event.y)
        if hit is None:
            if self._venn is not None:
                self.venn_region = None
                area.queue_draw()
                self.show_details()
            return self._venn is not None
        kind, what = hit
        if kind == 'name':
            if event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK):
                # the set into (or out of) the comparison
                self.venn_region = ((self.venn_region or 0) ^ (1 << what)) or None
            else:
                self._set_popover(what)
                return True
        elif kind == 'word':
            self.venn_region = self._venn_mask_of(what)
        else:
            self.venn_region = what
        area.queue_draw()
        self.show_details()
        return True

    def _venn_mask_of(self, key):
        """The region of the diagram a reflex is in (its sets drawn, a mask)."""
        owners = set(self.model.ov.sets_of[key])
        return sum(1 << b for b, index in enumerate(self.venn_sets) if index in owners)

    def _on_venn_motion(self, area, event):
        hit = self._venn_hit(event.x, event.y)
        hover = hit[1] if hit and hit[0] == 'name' else None
        if hover != self._venn_hover:
            self._venn_hover = hover
            area.queue_draw()
        if hit is None:
            area.set_tooltip_text(None)
        elif hit[0] == 'name':
            area.set_tooltip_markup(self._set_card(self.venn_sets[hit[1]]))
        elif hit[0] == 'word':
            area.set_tooltip_markup(self._word_card(hit[1]))
        else:
            mask = hit[1]
            n = len(self._venn[1][mask])
            area.set_tooltip_text(f'{self._region_text(mask)}: {n} reflex{"" if n == 1 else "es"}'
                                  + ('\nClick to see what keeps these sets apart'
                                     if bin(mask).count('1') > 1 else '\nClick for this set'))
        window = area.get_window()
        if window is not None:
            window.set_cursor(Gdk.Cursor.new_from_name(area.get_display(), 'pointer') if hit else None)
        return False

    def _set_card(self, index):
        """A set as its name's tooltip has it: its reconstructions with
        their correspondence ids, its MEL, how many reflexes."""
        model = self.model
        lines = [f'<b>{esc(self.set_name(index))}</b>  <span alpha="70%">Set {esc(model.ov.sets[index].id)}</span>']
        lines += [f'<tt>*{esc(proto_form.glyphs)}   {esc(" ".join(ids))}</tt>'
                  for proto_form, ids in model.proto_forms(index)]
        lines.append(self._mel_markup(index, links=False))
        own = model.ov.sets[index].reflexes
        others = set().union(*(model.ov.sets[i].reflexes for i in self.venn_sets if i != index))
        lines.append(f'{len(own)} reflex{"" if len(own) == 1 else "es"}, {len(own - others)} in no other set drawn')
        lines.append('<span alpha="70%">Click for links to its MEL and correspondences; '
                     'ctrl-click to compare it with others</span>')
        return '\n'.join(lines)

    def _word_card(self, key):
        """A reflex as its tooltip has it: its whole meaning, and the sets
        it is in that the diagram does not draw."""
        model = self.model
        reflex = model.reflex(key)
        lines = [f'{esc(reflex.language)} <b>{esc(model.label(key))}</b> ‘{esc(reflex.gloss)}’']
        owners = model.ov.sets_of[key]
        others = [i for i in owners if i not in self.venn_sets]
        if not others:
            lines.append(f'<span alpha="70%">In {len(owners)} sets, all drawn here</span>' if len(owners) > 1
                         else '<span alpha="70%">In this set only</span>')
        else:
            lines.append(f'Also in {len(others)} set{"" if len(others) == 1 else "s"} not drawn:')
            for index in others[:8]:
                gloss = model.meaning_text(index)
                lines.append(f'  {esc(self.set_name(index))}'
                             + (f'  <span alpha="70%">{esc(gloss)}</span>' if gloss else ''))
            if len(others) > 8:
                lines.append(f'  … and {len(others) - 8} more')
        lines.append('<span alpha="70%">Click to compare its sets</span>')
        return '\n'.join(lines)

    # -- what keeps sets apart: their correspondences and MELs, with links ------

    def _main(self, method):
        """The main window's show_mel or show_correspondence, or None."""
        return getattr(self.main_window, method, None)

    def _mel_markup(self, index, links=True, shared=()):
        """'MEL m2089: ami, bear': the MEL a link to the MEL window (if links);
        the glosses in shared bold."""
        mel_id, glosses = self.model.mel_id(index), self.model.mel_glosses(index)
        if not mel_id and not glosses:
            return '<span alpha="70%">no MEL</span>'
        name = esc(f'MEL {mel_id}' if mel_id else 'MEL')
        if links and self.model.mel(index) is not None and self._main('show_mel'):
            name = f'<a href="mel:{index}">{name}</a>'
        shown = [f'<b>{esc(g)}</b>' if g in shared else esc(g) for g in glosses]
        return name + (': ' + ', '.join(shown) if shown else '')

    def _ids_markup(self, index, p, ids, widths=None, differ=()):
        """A reconstruction's correspondence ids, each a link to its row of
        the table (those at the places in differ marked), padded to widths."""
        linked = self._main('show_correspondence') is not None
        out = []
        for j, cid in enumerate(ids):
            text = f'<a href="corr:{index}:{p}:{j}">{esc(cid)}</a>' if linked else esc(cid)
            if j in differ:
                text = f'<span background="{DIFFER_GROUND}"><b>{text}</b></span>'
            out.append(text + ' ' * ((widths[j] if widths else len(cid)) - len(cid)))
        return ' '.join(out)

    def _identity_rows(self, sets, compare=False):
        """A row per reconstruction of sets: the set (a link to the Sets
        pane), the reconstruction and its correspondence ids (links to their
        rows), the MEL under them (a link to the MEL window). Compared, the
        ids they differ in are marked, the ids of reconstructions as long
        as each other aligned, the glosses every MEL has bold."""
        model = self.model
        rows = [(index, p, proto_form, ids) for index in sets
                for p, (proto_form, ids) in enumerate(model.proto_forms(index))]
        all_ids = [ids for *_, ids in rows]
        widths, marks = None, [()] * len(rows)
        if all_ids and len({len(ids) for ids in all_ids}) == 1:      # slot by slot
            widths = [max(len(ids[j]) for ids in all_ids) for j in range(len(all_ids[0]))]
            if compare:
                differ = {j for j, w in enumerate(widths) if len({ids[j] for ids in all_ids}) > 1}
                marks = [differ] * len(rows)
        elif compare:
            marks = [{j for j, cid in enumerate(ids) if not all(cid in other for other in all_ids)}
                     for ids in all_ids]
        shared = ()
        if compare and len({model.mel_id(i) for i in sets}) > 1:
            shared = set.intersection(*(set(model.mel_glosses(i)) for i in sets))
        set_width = max(len(f'Set {model.ov.sets[i].id}') for i in sets)
        glyph_width = max((len(proto_form.glyphs) for _, _, proto_form, _ in rows), default=0)
        linked = self.show_set is not None
        lines = []
        for (index, p, proto_form, ids), differ in zip(rows, marks):
            colour = (overlaps.VENN_COLOURS[self.venn_sets.index(index)]
                      if self.view_mode == 'venn' and index in self.venn_sets else None)
            swatch = f'<span foreground="{colour}">■</span> ' if colour else ''
            label = f'Set {model.ov.sets[index].id}'
            head = (f'<a href="set:{index}">{esc(label)}</a>' if linked else esc(label)) if p == 0 else ''
            pad = ' ' * (set_width - (len(label) if p == 0 else 0))
            # a swatch's room left on the lines after the first: an unseen one
            room = INVISIBLE_SWATCH if swatch else ''
            lines.append(f'{swatch if p == 0 else room}<tt>{head}{pad}  '
                         f'*{esc(proto_form.glyphs)}{" " * (glyph_width - len(proto_form.glyphs))}  '
                         f'{self._ids_markup(index, p, ids, widths, differ)}</tt>')
            if p == len(model.proto_forms(index)) - 1:
                lines.append(f'{room}<tt>{" " * set_width}  </tt>' + self._mel_markup(index, shared=shared))
        return lines

    def _apart(self, sets):
        """Why sets are apart, in a sentence: what would make them one."""
        model = self.model
        same_corr = len({frozenset(model.correspondences(i)) for i in sets}) == 1
        mels = [model.mel_id(i) for i in sets]
        same_mel = len(set(mels)) == 1
        if same_corr and same_mel:
            return (f'<b>{overlaps.CAUSE_LABELS[overlaps.CAUSE_SAME]}</b>: '
                    'made by different derivations of their reflexes.')
        if same_corr:
            shared = [g for g in model.mel_glosses(sets[0])
                      if all(g in model.mel_glosses(i) for i in sets[1:])]
            names = self._listed([f'{m}' for m in dict.fromkeys(mels) if m] or ['their MELs'], 'and')
            return (f'<b>{overlaps.CAUSE_LABELS[overlaps.CAUSE_MEL]}</b>: they would be one set if '
                    f'MELs {esc(names)} were one'
                    + (f' (each has {esc(self._listed([f"‘{g}’" for g in shared[:3]], "and"))})'
                       if shared else ' (they have no gloss in common)') + '.')
        if same_mel:
            ids = [model.correspondences(i) for i in sets]
            singles = [r[0][1] for r in ids if len(r) == 1]
            if len(singles) == len(sets) and len({len(s) for s in singles}) == 1:
                differ = [j for j in range(len(singles[0])) if len({s[j] for s in singles}) > 1]
                if len(differ) == 1:
                    j = differ[0]
                    alike = self._listed(list(dict.fromkeys(s[j] for s in singles)), 'and')
                    return (f'<b>{overlaps.CAUSE_LABELS[overlaps.CAUSE_RECON]}</b>: they would be one set if '
                            f'correspondences {esc(alike)} were one.')
                return (f'<b>{overlaps.CAUSE_LABELS[overlaps.CAUSE_RECON]}</b>: their reconstructions '
                        f'differ in {len(differ)} places (marked).')
            return (f'<b>{overlaps.CAUSE_LABELS[overlaps.CAUSE_RECON]}</b>: their reconstructions differ '
                    '(the ids not in all of them marked).')
        names = self._listed([m for m in dict.fromkeys(mels) if m] or ['their MELs'], 'and')
        return (f'<b>{overlaps.CAUSE_LABELS[overlaps.CAUSE_BOTH]}</b>: both their correspondences '
                f'(marked) and MELs {esc(names)} would have to be made one.')

    @staticmethod
    def _listed(items, conjunction):
        items = list(items)
        return items[0] if len(items) == 1 else ', '.join(items[:-1]) + f' {conjunction} ' + items[-1]

    def _compare_markup(self, mask):
        """The details of the sets compared (a mask of venn_sets): the
        region's reflexes, why the sets are apart, their identity rows, and
        the reflexes the diagram has no room to write."""
        sets = [index for b, index in enumerate(self.venn_sets) if mask >> b & 1]
        keys = self._venn[1].get(mask, [])
        lines = [f'<b>{esc(self._region_text(mask))}</b>: {len(keys)} reflex{"" if len(keys) == 1 else "es"}']
        if len(sets) > 1:
            lines.append(self._apart(sets))
        lines.append('')
        lines += self._identity_rows(sets, compare=len(sets) > 1)
        _, _, placed, _ = self._venn_words
        written = {i for i, _, _ in placed.get(mask, []) if i is not None}
        unwritten = [key for i, key in enumerate(keys) if i not in written]
        if unwritten:
            lines.append('')
            lines.append(f'<span alpha="70%">Not written in the diagram:</span> '
                         + ', '.join(f'{esc(self.model.reflex(k).language)} <b>{esc(self.model.label(k))}</b> '
                                     f'<span alpha="70%">‘{esc(self.model.reflex(k).gloss)}’</span>'
                                     for k in unwritten))
        return '\n'.join(lines)

    def _on_link(self, _label, uri):
        """A link of the details or of a set's popover: corr:set:reconstruction:place,
        mel:set or set:set."""
        kind, _, rest = uri.partition(':')
        try:
            numbers = [int(n) for n in rest.split(':')]
        except ValueError:
            return False
        if self.model is None:
            return True
        index = numbers[0]
        if kind == 'corr' and self._main('show_correspondence'):
            proto_form, _ = self.model.proto_forms(index)[numbers[1]]
            self._main('show_correspondence')(proto_form.language, proto_form.correspondences[numbers[2]])
        elif kind == 'mel' and self._main('show_mel') and self.model.mel(index) is not None:
            self._main('show_mel')(self.model.mel(index))
        elif kind == 'set' and self.show_set is not None:
            self.show_set(self.model.groups[index][0])
        return True

    def _set_popover(self, b):
        """A popover on the name of venn_sets[b]: the set's reconstructions
        with links to their correspondences, a link to its MEL, and buttons
        to show it in the Sets pane or compare it with the others drawn."""
        index = self.venn_sets[b]
        layout = self._venn[0]
        shape = layout['shapes'][b]
        ox, oy, scale = self._venn_transform
        grow = self._venn_words[0]
        w, h = self._venn_labels[b]
        rect = Gdk.Rectangle()
        rect.x = int(ox + (shape['label_x'] - w / grow / 2) * scale)
        rect.y = int(oy + (shape['label_y'] - h / grow / 2) * scale)
        rect.width, rect.height = max(1, int(w / grow * scale)), max(1, int(h / grow * scale))
        popover = Gtk.Popover(relative_to=self.venn_area)
        popover.set_pointing_to(rect)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=10)
        title = Gtk.Label(xalign=0)
        title.set_markup(f'<span foreground="{shape["colour"]}">■</span> <b>{esc(self.set_name(index))}</b>')
        body = Gtk.Label(xalign=0, selectable=True, track_visited_links=False)
        body.set_line_wrap(True)
        body.set_max_width_chars(70)
        own = self.model.ov.sets[index].reflexes
        body.set_markup('\n'.join(self._identity_rows([index]))
                        + f'\n<span alpha="70%">{len(own)} reflex{"" if len(own) == 1 else "es"}</span>')
        body.connect('activate-link', lambda label, uri: (popover.popdown(), self._on_link(label, uri))[1])
        buttons = Gtk.Box(spacing=6)
        if self.show_set is not None:
            show = Gtk.Button(label='Show in the Sets pane')
            show.connect('clicked', lambda _: (popover.popdown(), self.show_set(self.model.groups[index][0])))
            buttons.pack_start(show, False, False, 0)
        neighbours = self._venn_neighbours(index)
        if neighbours:
            compare = Gtk.Button(label='Compare with its overlaps')
            compare.set_tooltip_text('What keeps this set apart from the sets drawn it shares reflexes with')
            compare.connect('clicked', lambda _: (popover.popdown(), self._compare(index, neighbours)))
            buttons.pack_start(compare, False, False, 0)
        for widget in (title, body, buttons):
            box.pack_start(widget, False, False, 0)
        popover.add(box)
        box.show_all()
        popover.popup()
        self._popover = popover

    def _venn_neighbours(self, index):
        """The sets drawn that share a reflex with index."""
        own = self.model.ov.sets[index].reflexes
        return [i for i in self.venn_sets if i != index and own & self.model.ov.sets[i].reflexes]

    def _compare(self, index, others):
        self.venn_region = sum(1 << self.venn_sets.index(i) for i in [index] + others)
        self.venn_area.queue_draw()
        self.show_details()

    # -- a set's details ------------------------------------------------------

    def focus_set(self, index):
        self.focus = index
        self.show_table()

    def show_details(self):
        if self.model is not None and self.view_mode == 'venn' and self.cluster is not None:
            self.show_button.hide()
            self._sync_side()
            if not self.venn_region or self._venn is None:
                self.details.set_markup('<span alpha="70%">Click a region, or a set’s name.</span>')
                return
            self.details.set_markup(self._compare_markup(self.venn_region))
            return
        if self.model is None or self.focus is None:
            self.details.set_markup('<span alpha="70%">Click a set’s header for its details.</span>'
                                    if self.cluster is not None else '')
            self.show_button.hide()
            return
        model, index = self.model, self.focus
        lines = [f'<b>{esc(self.set_name(index))}</b>'] + self._identity_rows([index])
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
