"""Overlapping cognate sets: reflexes that belong to more than one set.

The reconstruction engine can put one reflex in several cognate sets. Two
sets *overlap* when they share at least one reflex. Typical causes are that
the reconstructions differ (so the reflexes cannot all land in the same set)
or that the semantics (MELs) differ (so reflexes with compatible glosses are
split apart). Sets whose reflexes are a proper subset of another set's are
already discarded by the engine (``RE.filter_subsets``), and sets with the
same reflexes are already one set with several reconstructions, so what is
analysed here is the non-nested residue: sets that cross each other.

This module is deliberately free of engine and web-app dependencies. It works
on a neutral description of the sets (``CogSet`` plus ``Reflex`` records) that
two adapters produce:

* ``sets_from_forms``  -- from the engine's root ProtoForms (used at run time)
* ``sets_from_xml``    -- from a run's ``*.sets.xml`` (used by REwww, tests)

so the numbers in the statistics, the Stats pane and any future overlap view
are computed by one piece of code.
"""

import bisect
import collections
import functools
import itertools
import math

# A reflex is identified the way the engine identifies one (ModernForm
# equality): by its language, form and gloss. Two lexicon entries identical in
# all three are the same reflex. ``id`` is the lexicon id of the first entry
# seen, kept for display and for linking back to the lexicon.
Reflex = collections.namedtuple('Reflex', 'key id language glyphs gloss')

# mel: the MEL id ('' when none); recons: the distinct reconstructed strings;
# reflexes: frozenset of Reflex.key.
CogSet = collections.namedtuple('CogSet', 'id mel recons reflexes')

# Why two overlapping sets differ.
CAUSE_RECON = 'recon'   # same MEL, different reconstruction
CAUSE_MEL = 'mel'       # same reconstruction, different MEL
CAUSE_BOTH = 'both'     # different reconstruction and different MEL
CAUSE_SAME = 'same'     # same reconstruction and MEL (formed by different derivations)
CAUSES = (CAUSE_RECON, CAUSE_MEL, CAUSE_BOTH, CAUSE_SAME)
CAUSE_LABELS = {
    CAUSE_RECON: 'Different reconstruction, same MEL',
    CAUSE_MEL: 'Same reconstruction, different MEL',
    CAUSE_BOTH: 'Different reconstruction and MEL',
    CAUSE_SAME: 'Same reconstruction and MEL',
}

# A pair "mostly shares" its reflexes when at least this fraction of the
# smaller set is common to both.
MOSTLY_SHARED = 0.5
HUBS_REPORTED = 10

# Above this many steps (pairs of sets counted per shared reflex), the pair
# figures are computed with numpy rather than pair by pair in Python: about a
# second of Python, against the cost of importing numpy.
ARRAY_COUNTING_ABOVE = 1_000_000


def reflex_key(language, glyphs, gloss):
    """The identity of a reflex: its language, form and gloss."""
    return f'{language}:{glyphs}:{gloss or ""}'


def glosses(keys, reflexes):
    """What reflexes (keys into reflexes) mean, as a set's or a cluster's
    meaning: their glosses, the commonest first. Not a MEL's, which a broad
    MEL fills with glosses no reflex has (HALE73's *ᴬklaŋ, ris ¹klaŋ "play",
    by a MEL of "abattre, beat, …")."""
    counts = collections.Counter(gloss for gloss in ((reflexes[k].gloss or '').strip() for k in keys)
                                 if gloss)
    return [g for g, _ in sorted(counts.items(), key=lambda gc: (-gc[1], gc[0]))]


def set_tags(names, recons):
    """What tells sets with the same name apart, by their correspondences.

    names: per set, its name (its first reconstruction); recons: per set,
    its reconstructions, [(glyphs, ids)] (ids: the correspondence ids, a
    list). Returns per set '' if no other set has its name. Else, if each
    of those sets has one reconstruction, the correspondence ids in which
    it differs from the others (all of them if their numbers of ids differ);
    if not, its reconstructions that not all of them have ('*glyphs' before
    the ids of one with other glyphs than the name; '; ' between them).
    '' when it does not differ from them.
    """
    by_name = collections.defaultdict(list)
    for i, name in enumerate(names):
        by_name[name].append(i)
    tags = [''] * len(names)
    for name, members in by_name.items():
        if len(members) < 2:
            continue
        mine = [list(dict.fromkeys((glyphs, tuple(ids)) for glyphs, ids in recons[i])) for i in members]
        if all(len(r) == 1 for r in mine):
            seqs = [r[0][1] for r in mine]
            if len({len(seq) for seq in seqs}) == 1:
                differ = [p for p in range(len(seqs[0])) if len({seq[p] for seq in seqs}) > 1]
                seqs = [[seq[p] for p in differ] for seq in seqs]
            for i, seq in zip(members, seqs):
                tags[i] = ' '.join(seq)
            continue
        common = set.intersection(*(set(r) for r in mine))
        for i, r in zip(members, mine):
            tags[i] = '; '.join((' ' if glyphs == name else f'*{glyphs} ').lstrip() + ' '.join(ids)
                                for glyphs, ids in r if (glyphs, ids) not in common)
    return tags


# ── adapters ─────────────────────────────────────────────────────────────────

def sets_from_forms(proto_forms):
    """CogSets from the engine's root ProtoForms.

    ProtoForms with the same supporting forms are one set with several
    reconstructions, exactly as serialize.create_xml_sets groups them.
    Returns (sets, reflexes) where reflexes maps Reflex.key -> Reflex.
    """
    grouped = collections.OrderedDict()
    for proto_form in proto_forms:
        grouped.setdefault(proto_form.supporting_forms, []).append(proto_form)
    sets, reflexes = [], {}
    for number, group in enumerate(grouped.values(), 1):
        first = group[0]
        keys = set()
        for form in first.attested_support:
            key = reflex_key(form.language, form.glyphs, form.gloss)
            keys.add(key)
            reflexes.setdefault(key, Reflex(key, form.id or '', form.language,
                                            form.glyphs, form.gloss or ''))
        mel = getattr(first.mel, 'id', '') or ''
        recons = tuple(sorted({proto_form.glyphs for proto_form in group}))
        sets.append(CogSet(str(number), mel, recons, frozenset(keys)))
    return sets, reflexes


def read_sets_xml(source):
    """Everything the overlap view needs from a run's sets.xml.

    source is a file path, or a parsed lxml tree/element. Returns
    (sets, reflexes, details): sets and reflexes as in sets_from_forms, and
    details, a dict with
      'languages'  the attested languages, in the file's order
      'sets'       per set (same order as sets): {'melgloss', 'merged', 'recons': [{'plg', 'pfm', 'rcn', 'sup'}]}
                   merged is None, or {'id', 'mels': [{'melid', 'gloss'}]} for a set made by merging
                   overlapping sets; sup lists the Reflex.keys a reconstruction derives (empty when
                   it derives all of the set's)
      'lxf'        Reflex.key -> the fuzzied form the engine parsed, where there is one
    """
    import lxml.etree as ET
    root = ET.parse(source).getroot() if isinstance(source, str) else source
    if hasattr(root, 'getroot'):
        root = root.getroot()
    sets, reflexes = [], {}
    details = {'languages': [], 'sets': [], 'lxf': {}}
    details['languages'] = [lg.text for lg in root.findall('languages/lg') if lg.text]
    sets_el = root if root.tag == 'sets' else root.find('sets')
    if sets_el is None:
        return sets, reflexes, details
    for set_el in sets_el.findall('set'):
        def recon(el):
            return {'plg': el.findtext('plg') or '', 'pfm': el.findtext('pfm') or '',
                    'rcn': el.findtext('rcn') or '',
                    'sup': [reflex_key(r.get('lg', ''), r.get('lx', ''), r.get('gl', ''))
                            for r in el.findall('sup/ref')]}

        multi = set_el.findall('multi')
        recons = [recon(m) for m in multi] if multi else [recon(set_el)]
        merged_el = set_el.find('merged')
        merged = None if merged_el is None else {
            'id': merged_el.get('id', ''),
            'mels': [{'melid': f.get('melid', ''), 'gloss': f.text or ''}
                     for f in merged_el.findall('from')]}
        keys = set()
        for rfx in set_el.findall('.//sf//rfx'):
            language = rfx.findtext('lg') or ''
            glyphs = rfx.findtext('lx') or ''
            gloss = rfx.findtext('gl') or ''
            rid = rfx.findtext('id') or ''
            key = reflex_key(language, glyphs, gloss)
            keys.add(key)
            reflexes.setdefault(key, Reflex(key, rid, language, glyphs, gloss))
            lxf = rfx.findtext('lxf')
            if lxf and key not in details['lxf']:
                details['lxf'][key] = lxf
        sets.append(CogSet(set_el.findtext('id') or str(len(sets) + 1),
                           set_el.findtext('melid') or '',
                           tuple(sorted({r['pfm'] for r in recons})),
                           frozenset(keys)))
        details['sets'].append({'melgloss': set_el.findtext('mel') or '', 'merged': merged,
                                'recons': recons})
    return sets, reflexes, details


def sets_from_xml(source):
    """CogSets from a run's sets.xml: a file path, or a parsed lxml tree/element.

    Returns (sets, reflexes) like sets_from_forms.
    """
    sets, reflexes, _ = read_sets_xml(source)
    return sets, reflexes


# ── analysis ─────────────────────────────────────────────────────────────────

class Pair:
    """Two overlapping sets: indexes into Overlaps.sets, their shared reflex
    keys, how much of the smaller set is shared, and why they differ."""

    __slots__ = ('a', 'b', 'shared', 'fraction', 'cause')

    def __init__(self, a, b, shared, fraction, cause):
        self.a, self.b, self.shared = a, b, shared
        self.fraction, self.cause = fraction, cause


class Overlaps:
    """The overlap structure of a collection of cognate sets.

    sets            the CogSets, in the order given
    reflexes        Reflex.key -> Reflex
    sets_of         Reflex.key -> indexes of the sets it belongs to
    multi           the keys of reflexes in more than one set
    pairs           every Pair of sets sharing at least one reflex (made when
                    first asked for: there can be very many of them)
    clusters        the connected components of two or more sets (chains of
                    overlapping sets), largest first; each a sorted index list
    """

    def __init__(self, sets, reflexes):
        self.sets = list(sets)
        self.reflexes = reflexes
        self.sets_of = collections.defaultdict(list)
        for index, cogset in enumerate(self.sets):
            for key in cogset.reflexes:
                self.sets_of[key].append(index)
        self.multi = sorted(key for key, owners in self.sets_of.items()
                            if len(owners) > 1)
        self._pairs = None
        self._recons = [frozenset(cogset.recons) for cogset in self.sets]
        self.clusters = self._clusters()

    @property
    def pairs(self):
        if self._pairs is None:
            shared = collections.defaultdict(set)
            for key in self.multi:
                for a, b in itertools.combinations(self.sets_of[key], 2):
                    shared[(a, b)].add(key)
            self._pairs = [Pair(a, b, frozenset(keys), self._fraction(a, b, len(keys)),
                                self._cause(a, b))
                           for (a, b), keys in sorted(shared.items())]
        return self._pairs

    def _cause(self, a, b):
        sa, sb = self.sets[a], self.sets[b]
        same_mel = sa.mel == sb.mel
        same_recon = not self._recons[a].isdisjoint(self._recons[b])
        if same_mel and same_recon:
            return CAUSE_SAME
        elif same_mel:
            return CAUSE_RECON
        elif same_recon:
            return CAUSE_MEL
        else:
            return CAUSE_BOTH

    def _fraction(self, a, b, shared):
        smaller = min(len(self.sets[a].reflexes), len(self.sets[b].reflexes)) or 1
        return shared / smaller

    def _pair_counts(self):
        """(a, b, number of shared reflexes) for every pair of sets sharing a
        reflex, as pairs does, but one set a at a time, keeping nothing: the
        pairs grow as the square of the number of sets a reflex is in (a run
        with no MELs can have tens of millions of them)."""
        for a, cogset in enumerate(self.sets):
            shared = collections.Counter()
            for key in cogset.reflexes:
                owners = self.sets_of[key]
                if len(owners) > 1:
                    for b in owners[bisect.bisect_right(owners, a):]:
                        shared[b] += 1
            for b in sorted(shared):
                yield a, b, shared[b]

    def _pair_figures(self):
        """(number of pairs, number mostly sharing their reflexes, Counter of
        causes), over every pair of sets sharing a reflex."""
        if self._pairs is not None:
            pair_counts = ((p.a, p.b, len(p.shared)) for p in self._pairs)
        else:
            # one step per pair of sets sharing a reflex, counted per reflex
            work = sum(len(owners) * (len(owners) - 1) // 2
                       for owners in self.sets_of.values())
            if work > ARRAY_COUNTING_ABOVE:
                try:
                    return self._pair_figures_arrays()
                except ImportError:
                    pass
            pair_counts = self._pair_counts()
        causes = collections.Counter()
        n_pairs = mostly_shared = 0
        for a, b, shared in pair_counts:
            n_pairs += 1
            if self._fraction(a, b, shared) >= MOSTLY_SHARED:
                mostly_shared += 1
            causes[self._cause(a, b)] += 1
        return n_pairs, mostly_shared, causes

    def _pair_figures_arrays(self, block=1_000_000):
        """_pair_figures computed with numpy, a block of sets at a time (about
        `block` shared reflexes per block), for when there are too many pairs
        to visit one by one in Python."""
        import numpy as np

        n = len(self.sets)
        # the sets of each reflex in more than one set, one after another
        # (each run ascending), and where each reflex's run ends
        owners = [self.sets_of[key] for key in self.multi]
        lengths = np.fromiter((len(o) for o in owners), dtype=np.int64, count=len(owners))
        ends = np.cumsum(lengths)
        flat = np.fromiter(itertools.chain.from_iterable(owners), dtype=np.int64,
                           count=int(ends[-1]) if len(ends) else 0)
        # (reflex, set) as one ascending number, to find where the sets after
        # a given set begin in a reflex's run
        flat_codes = np.repeat(np.arange(len(owners), dtype=np.int64), lengths) * n + flat
        # every (set, reflex in more than one set), in set order
        multi_index = {key: j for j, key in enumerate(self.multi)}
        inc_set, inc_reflex = [], []
        for a, cogset in enumerate(self.sets):
            for key in cogset.reflexes:
                j = multi_index.get(key)
                if j is not None:
                    inc_set.append(a)
                    inc_reflex.append(j)
        inc_set = np.array(inc_set, dtype=np.int64)
        inc_reflex = np.array(inc_reflex, dtype=np.int64)
        starts = np.searchsorted(flat_codes, inc_reflex * n + inc_set, side='right')
        later = ends[inc_reflex] - starts             # sets after a sharing this reflex

        sizes = np.array([len(cogset.reflexes) for cogset in self.sets], dtype=np.int64)
        mel_ids = {}
        mel = np.array([mel_ids.setdefault(cogset.mel, len(mel_ids)) for cogset in self.sets],
                       dtype=np.int64)
        # each set's reconstructions, as (set, reconstruction) numbers
        recon_ids = {}
        set_recons = [[recon_ids.setdefault(r, len(recon_ids)) for r in sorted(recons)]
                      for recons in self._recons]
        n_recons = max(len(recon_ids), 1)
        recon_counts = np.fromiter((len(r) for r in set_recons), dtype=np.int64, count=n)
        recon_ends = np.cumsum(recon_counts)
        recon_flat = np.fromiter(itertools.chain.from_iterable(set_recons), dtype=np.int64,
                                 count=int(recon_ends[-1]) if n else 0)
        set_recon_codes = np.sort(np.repeat(np.arange(n, dtype=np.int64), recon_counts)
                                  * n_recons + recon_flat)
        # a set's reconstruction when it has just one, else -1
        only_recon = np.full(n, -1, dtype=np.int64)
        single = recon_counts == 1
        only_recon[single] = recon_flat[(recon_ends - 1)[single]]

        def ragged(starts, counts):
            """The positions starts[i], starts[i] + 1, ... (counts[i] of them), for every i."""
            total = int(counts.sum())
            offsets = np.cumsum(counts) - counts
            return np.repeat(starts - offsets, counts) + np.arange(total, dtype=np.int64)

        n_pairs = mostly_shared = 0
        causes = collections.Counter()
        # Blocks of whole sets (all of a set's pairs are in its block), each
        # taking sets until they would pass `block` steps.
        set_ends = np.searchsorted(inc_set, np.arange(n, dtype=np.int64), side='right')
        work_through = np.concatenate(([0], np.cumsum(later)))[set_ends]  # sets 0..a
        first = 0
        while first < n:
            done = int(work_through[first - 1]) if first else 0
            last = max(int(np.searchsorted(work_through, done + block, side='right')), first + 1)
            lo = int(set_ends[first - 1]) if first else 0
            hi = int(set_ends[last - 1])
            first = last
            if hi == lo:
                continue
            counts = later[lo:hi]
            a = np.repeat(inc_set[lo:hi], counts)
            b = flat[ragged(starts[lo:hi], counts)]
            a0 = int(inc_set[lo])
            codes, shared = np.unique((a - a0) * n + b, return_counts=True)
            a, b = codes // n + a0, codes % n
            n_pairs += len(codes)
            smaller = np.minimum(sizes[a], sizes[b])
            smaller[smaller == 0] = 1
            mostly_shared += int(np.count_nonzero(shared / smaller >= MOSTLY_SHARED))
            same_mel = mel[a] == mel[b]
            # same reconstruction: one of a's reconstructions is b's too. When
            # both have just one (most sets), compare them; otherwise look
            # a's up among b's.
            same_recon = (only_recon[a] == only_recon[b]) & (only_recon[a] >= 0)
            other = np.flatnonzero((recon_counts[a] != 1) | (recon_counts[b] != 1))
            if len(other):
                oa, ob = a[other], b[other]
                a_starts = recon_ends[oa] - recon_counts[oa]
                pair_of = np.repeat(np.arange(len(other), dtype=np.int64), recon_counts[oa])
                wanted = ob[pair_of] * n_recons + recon_flat[ragged(a_starts, recon_counts[oa])]
                found = np.searchsorted(set_recon_codes, wanted)
                found[found == len(set_recon_codes)] = 0
                hit = set_recon_codes[found] == wanted
                same_recon[other] = np.bincount(pair_of[hit], minlength=len(other)) > 0
            causes[CAUSE_SAME] += int(np.count_nonzero(same_mel & same_recon))
            causes[CAUSE_RECON] += int(np.count_nonzero(same_mel & ~same_recon))
            causes[CAUSE_MEL] += int(np.count_nonzero(~same_mel & same_recon))
            causes[CAUSE_BOTH] += int(np.count_nonzero(~same_mel & ~same_recon))
        return n_pairs, mostly_shared, causes

    def _clusters(self):
        # Two sets are in a pair exactly when they share a reflex, so the
        # components are those of "shares a reflex with".
        parent = list(range(len(self.sets)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for key in self.multi:
            owners = self.sets_of[key]
            root = find(owners[0])
            for index in owners[1:]:
                parent[find(index)] = root
        members = collections.defaultdict(set)
        for key in self.multi:
            for index in self.sets_of[key]:
                members[find(index)].add(index)
        clusters = [sorted(indexes) for indexes in members.values()]
        return sorted(clusters, key=lambda c: (-len(c), c))

    def cluster_reflexes(self, cluster):
        """All reflex keys in the sets of a cluster."""
        keys = set()
        for index in cluster:
            keys |= self.sets[index].reflexes
        return keys

    def overlapping_sets(self):
        """Indexes of sets that share a reflex with another set."""
        return sorted({index for cluster in self.clusters for index in cluster})

    def order_cluster(self, cluster):
        """The sets of a cluster in an order that keeps chains together: start
        at an end of the chain (the set with the fewest neighbours) and always
        continue with the set sharing most reflexes with the one just placed,
        then with those already placed."""
        members = set(cluster)
        weight = {}
        for pair in self.pairs:
            if pair.a in members and pair.b in members:
                weight[(pair.a, pair.b)] = weight[(pair.b, pair.a)] = len(pair.shared)
        degree = {i: sum(1 for j in members if (i, j) in weight) for i in members}
        start = min(members, key=lambda i: (degree[i], -len(self.sets[i].reflexes), i))
        order, remaining = [start], members - {start}
        while remaining:
            last = order[-1]
            following = max(remaining, key=lambda j: (weight.get((last, j), 0),
                                                      sum(weight.get((v, j), 0) for v in order),
                                                      -j))
            order.append(following)
            remaining.discard(following)
        return order

    def order_rows(self, ordered_sets, languages=()):
        """The reflexes of the given (ordered) sets, grouped by language in the
        order of ``languages`` and, within a language, by which sets they are
        in, so that shared reflexes line up under the sets they share."""
        position = {index: n for n, index in enumerate(ordered_sets)}
        rank = {language: n for n, language in enumerate(languages)}
        keys = set()
        for index in ordered_sets:
            keys |= self.sets[index].reflexes

        def sort_key(key):
            reflex = self.reflexes[key]
            owners = tuple(sorted(position[i] for i in self.sets_of[key] if i in position))
            return (rank.get(reflex.language, len(rank)), reflex.language, owners,
                    reflex.glyphs, reflex.gloss)

        return sorted(keys, key=sort_key)

    def metrics(self):
        """The overlap figures reported in the statistics, as plain data."""
        n_reflexes = len(self.sets_of)
        overlapping = self.overlapping_sets()
        per_set_count = collections.Counter(len(self.sets_of[k]) for k in self.multi)
        cluster_sizes = collections.Counter(len(c) for c in self.clusters)
        n_pairs, mostly_shared, causes = self._pair_figures()

        languages = {}
        for key, owners in self.sets_of.items():
            language = self.reflexes[key].language if key in self.reflexes else ''
            entry = languages.setdefault(language, {'reflexes': 0, 'multiple': 0})
            entry['reflexes'] += 1
            if len(owners) > 1:
                entry['multiple'] += 1

        hubs = []
        for key in sorted(self.multi, key=lambda k: (-len(self.sets_of[k]), k))[:HUBS_REPORTED]:
            reflex = self.reflexes.get(key)
            hubs.append({'key': key,
                         'id': reflex.id if reflex else '',
                         'language': reflex.language if reflex else '',
                         'glyphs': reflex.glyphs if reflex else '',
                         'gloss': reflex.gloss if reflex else '',
                         'sets': len(self.sets_of[key])})

        largest = self.clusters[0] if self.clusters else []
        return {
            'sets': len(self.sets),
            'reflexes': n_reflexes,
            'reflexes_in_multiple_sets': len(self.multi),
            'sets_overlapping': len(overlapping),
            'clusters': len(self.clusters),
            'largest_cluster_sets': len(largest),
            'largest_cluster_reflexes': len(self.cluster_reflexes(largest)) if largest else 0,
            'max_sets_per_reflex': max((len(self.sets_of[k]) for k in self.multi), default=0),
            'redundancy': sum(len(self.sets_of[k]) - 1 for k in self.multi),
            'pairs': n_pairs,
            'pairs_mostly_shared': mostly_shared,
            'sets_per_reflex': dict(sorted(per_set_count.items())),
            'cluster_sizes': dict(sorted(cluster_sizes.items())),
            'causes': {cause: causes.get(cause, 0) for cause in CAUSES},
            'languages': dict(sorted(languages.items())),
            'hubs': hubs,
        }


def analyze(sets, reflexes):
    """Overlaps for the given CogSets and their Reflex records."""
    return Overlaps(sets, reflexes)


def metrics_from_xml(source):
    """Overlap metrics for a run's sets.xml (a path or a parsed tree)."""
    return analyze(*sets_from_xml(source)).metrics()


# ── Venn diagrams ────────────────────────────────────────────────────────────
#
# A Venn diagram of two to four sets: one shape per set, and in each region
# (the reflexes in exactly some of the sets) its reflexes, a line each
# ("language form"), as in Lowe and Mazaudon 1994, figures 19-21. The shapes
# do not grow with the sets: circles for two and three sets, the usual four
# ellipses for four; a region with more reflexes than it has room for ends
# with "+N more". The geometry is computed here, once, so REgtk (cairo) and
# the web interface (SVG) draw the same diagram: venn_layout gives the shapes
# and, per region, the point its words are centred on and the room it has at
# each height; venn_regions says which reflexes are in each region, and
# venn_place_lines where their lines go, given how wide each one is in the
# drawing's font (which only the drawing can measure).

VENN_MAX = 4
VENN_SIZE = (520, 400)                                   # width, height
# a colour per set (Venn diagrams use the first four, Euler diagrams up to EULER_MAX)
VENN_COLOURS = ('#1c71d8', '#e5a50a', '#26a269', '#c061cb', '#e01b24',
                '#2190a4', '#986a44', '#ff7800', '#613583', '#6d8a00')
VENN_TEXT = 12          # the size of the words in the regions, in layout units
VENN_TEXT_MIN = 10      # the smallest a drawing shrinks them to (pixels), so it fits
VENN_LINE = 14          # the height of one of their lines
_VENN_STEP = 2          # spans are given every _VENN_STEP units of height
VENN_SCALES = (1, 1.25, 1.5, 1.75, 2)   # how much a diagram may grow to fit its words
# per set: centre, radii, rotation (degrees, clockwise), where its name goes
_VENN_SHAPES = {
    2: [(205, 200, 125, 125, 0, 150, 58), (315, 200, 125, 125, 0, 370, 58)],
    3: [(205, 165, 112, 112, 0, 150, 40), (315, 165, 112, 112, 0, 370, 40),
        (260, 260, 112, 112, 0, 260, 392)],
    4: [(182, 227, 175, 98, 45, 62, 92), (260, 175, 175, 98, 45, 128, 40),
        (260, 175, 175, 98, -45, 392, 40), (338, 227, 175, 98, -45, 458, 92)],
}


def _venn_local(shape, x, y):
    """(x, y) in shape's own axes, in units of its radii (inside: length <= 1)."""
    angle = math.radians(shape['angle'])
    dx, dy = x - shape['cx'], y - shape['cy']
    u = dx * math.cos(angle) + dy * math.sin(angle)
    v = -dx * math.sin(angle) + dy * math.cos(angle)
    return u / shape['rx'], v / shape['ry']


def _venn_chord(shape, y):
    """Where the horizontal line at height y crosses shape: (x0, x1) or None."""
    angle = math.radians(shape['angle'])
    c, s = math.cos(angle), math.sin(angle)
    rx2, ry2 = shape['rx'] ** 2, shape['ry'] ** 2
    dy = y - shape['cy']
    # (dx c + dy s)^2 / rx^2 + (dy c - dx s)^2 / ry^2 = 1, a quadratic in dx
    a = c * c / rx2 + s * s / ry2
    b = 2 * dy * c * s * (1 / rx2 - 1 / ry2)
    k = dy * dy * (s * s / rx2 + c * c / ry2) - 1
    disc = b * b - 4 * a * k
    if disc <= 0:
        return None
    root = math.sqrt(disc)
    return shape['cx'] + (-b - root) / (2 * a), shape['cx'] + (-b + root) / (2 * a)


def _venn_runs(layout, y):
    """The stretches of the line at height y in each region: [(mask, x0, x1)]."""
    edges = sorted(x for shape in layout['shapes'] for x in (_venn_chord(shape, y) or ()))
    return [(mask, x0, x1) for x0, x1 in zip(edges, edges[1:])
            for mask in [venn_mask_at(layout, (x0 + x1) / 2, y)] if mask and x1 > x0]


def _venn_spans(layout, rows, mask, x, y):
    """The room for words in a region: from the stretch of it through (x, y),
    the stretches above and below it that touch it, as [[y, x0, x1]] every
    _VENN_STEP units of height (x0 rounded up and x1 down, to stay inside;
    the pointed ends, with no room left, left out)."""
    def pick(row, lo, hi, near=None):
        best, room = None, 0
        for m, x0, x1 in rows.get(row, ()):
            if m == mask:
                shared = min(x1, hi) - max(x0, lo)
                if near is not None and x0 <= near <= x1:
                    return x0, x1
                if shared > room:
                    best, room = (x0, x1), shared
        return best
    start = round(y / _VENN_STEP) * _VENN_STEP
    first = pick(start, x, x, near=x)
    if first is None:
        return []
    spans = {start: first}
    for direction in (-_VENN_STEP, _VENN_STEP):
        row, (lo, hi) = start, first
        while True:
            row += direction
            found = pick(row, lo, hi)
            if found is None:
                break
            spans[row] = lo, hi = found
    rows = [[row, math.ceil(x0), math.floor(x1)] for row, (x0, x1) in sorted(spans.items())]
    while rows and rows[0][2] - rows[0][1] < 1:       # a pointed end, no room once rounded
        rows.pop(0)
    while rows and rows[-1][2] - rows[-1][1] < 1:
        rows.pop()
    return rows


def venn_mask_at(layout, x, y):
    """The region of a venn_layout at the point (x, y): bit i set when it is
    inside set i's shape (0: outside them all)."""
    return sum(1 << i for i, shape in enumerate(layout['shapes'])
               if math.hypot(*_venn_local(shape, x, y)) <= 1)


@functools.lru_cache(maxsize=None)
def _venn_layout(n):
    if n not in _VENN_SHAPES:
        raise ValueError(f'a Venn diagram has 2 to {VENN_MAX} sets, not {n}')
    width, height = VENN_SIZE
    shapes = [{'cx': cx, 'cy': cy, 'rx': rx, 'ry': ry, 'angle': angle, 'colour': VENN_COLOURS[i],
               'label_x': lx, 'label_y': ly}
              for i, (cx, cy, rx, ry, angle, lx, ly) in enumerate(_VENN_SHAPES[n])]
    layout = {'n': n, 'kind': 'venn', 'width': width, 'height': height, 'shapes': shapes}
    # each region's count goes at the point of it farthest from its edges
    best = {}
    for x in range(0, width, 3):
        for y in range(0, height, 3):
            mask = venn_mask_at(layout, x, y)
            if mask:
                room = min(abs(math.hypot(*_venn_local(shape, x, y)) - 1) * min(shape['rx'], shape['ry'])
                           for shape in shapes)
                if room > best.get(mask, (-1,))[0]:
                    best[mask] = (room, x, y)
    rows = {row: _venn_runs(layout, row) for row in range(0, height + 1, _VENN_STEP)}
    layout['regions'] = [{'mask': mask, 'sets': [i for i in range(n) if mask >> i & 1],
                          'x': best[mask][1], 'y': best[mask][2],
                          'spans': _venn_spans(layout, rows, mask, best[mask][1], best[mask][2])}
                         for mask in range(1, 1 << n)]
    layout['text_size'], layout['line_height'] = VENN_TEXT, VENN_LINE
    layout['text_min'] = VENN_TEXT_MIN
    layout['step'], layout['scales'] = _VENN_STEP, list(VENN_SCALES)
    return layout


def venn_layout(n):
    """The Venn diagram of n sets (2 to VENN_MAX), as plain, JSON-ready data:
    width, height; text_size and line_height of the words in the regions,
    text_min, the smallest they are drawn (so a diagram is drawn at least
    venn_arrange's scale * text_min / text_size times width and height),
    step (of the spans) and scales (venn_arrange's, for overlaps.js);
    shapes (per set: ellipse cx, cy, rx, ry, angle in degrees, its colour,
    label_x/label_y where its name goes); regions (per region: mask -- bit i
    for set i --, sets, x, y the point its words are centred on, and spans,
    the room it has: [y, x0, x1] rows, from top to bottom)."""
    import copy
    return copy.deepcopy(_venn_layout(n))


def _venn_try(region, sizes, line_height):
    """Lines of these widths, one under another, as near the region's centre
    as they fit: [(x, y)] (y the middle of each line), or None."""
    room = {row: (x0, x1) for row, x0, x1 in region['spans']}
    if not room or not sizes:
        return None if sizes else []
    first, last = min(room), max(room)
    height = len(sizes) * line_height
    if last - first < height:
        return None

    def free(top):          # (x0, x1) free all the way from top to top + line_height
        lo = math.floor(top / _VENN_STEP) * _VENN_STEP
        hi = math.ceil((top + line_height) / _VENN_STEP) * _VENN_STEP
        cells = [room.get(row) for row in range(lo, hi + 1, _VENN_STEP)]
        if None in cells:
            return None
        return max(c[0] for c in cells), min(c[1] for c in cells)

    tops = sorted(range(first, math.floor(last - height) + 1, _VENN_STEP),
                  key=lambda top: (abs(top + height / 2 - region['y']), top))
    for top in tops:
        placed = []
        for k, width in enumerate(sizes):
            gap = free(top + k * line_height)
            if gap is None or gap[1] - gap[0] < width:
                break
            x = min(max(region['x'], gap[0] + width / 2), gap[1] - width / 2)
            placed.append((x, top + k * line_height + line_height / 2))
        else:
            return placed
    return None


def venn_place_lines(region, widths, more_width, scale=1, pad=3):
    """Where a region's lines of words go, as near its centre as they fit, in
    a diagram drawn scale times its layout's size, its words not scaled.

    widths: how wide each line is, in the drawing's font at VENN_TEXT;
    more_width(k): how wide "+k more" is. As many lines as the region has room
    for are placed, in order; when not all fit, the last line placed is
    "+k more" for the k left out. Returns [(i, x, y)] in layout units: line i
    (None for "+k more") centred on x, its middle at height y; when not even
    one line and "+k more" fit, [(None, x, y)] at the region's centre, for
    the count alone. overlaps.js does the same (vennPlaceLines).
    """
    if not widths:
        return []
    line_height = VENN_LINE / scale
    count = len(widths)
    for n in range(count, 1 if count > 1 else 0, -1):
        lines = list(range(n)) if n == count else list(range(n - 1)) + [None]
        sizes = [((widths[i] if i is not None else more_width(count - n + 1)) + 2 * pad) / scale
                 for i in lines]
        placed = _venn_try(region, sizes, line_height)
        if placed is not None:
            return [(i, x, y) for i, (x, y) in zip(lines, placed)]
    return [(None, region['x'], region['y'])]


def venn_arrange(layout, widths, more_width, scales=VENN_SCALES):
    """The words of a whole diagram: the smallest of scales at which every
    region's lines fit (else the largest), and where they go there.

    widths: {mask: [line widths]} (see venn_place_lines); regions the
    layout does not draw, and empty ones, are left out. Returns
    (scale, {mask: venn_place_lines(...)}). overlaps.js: vennArrange.
    """
    regions = {region['mask']: region for region in layout['regions']}
    widths = {mask: ws for mask, ws in widths.items() if ws and mask in regions}
    chosen = scales[-1]
    for scale in scales:
        if all(_venn_try(regions[mask], [(w + 6) / scale for w in ws], VENN_LINE / scale) is not None
               for mask, ws in widths.items() if ws):
            chosen = scale
            break
    return chosen, {mask: venn_place_lines(regions[mask], ws, more_width, chosen)
                    for mask, ws in widths.items()}


def venn_regions(member_sets):
    """For sets given as collections of reflex keys, the keys in each region:
    {mask: sorted keys in exactly the sets of mask (bit i: the ith set)}, for
    every mask from 1 to 2**n - 1 (empty regions too)."""
    member_sets = [frozenset(m) for m in member_sets]
    regions = {mask: [] for mask in range(1, 1 << len(member_sets))}
    for key in sorted(frozenset().union(*member_sets)):
        regions[sum(1 << i for i, m in enumerate(member_sets) if key in m)].append(key)
    return regions


# ── Euler diagrams ────────────────────────────────────────────────────────────
# Only the combinations of sets that have reflexes are drawn, so many more sets
# fit than in a Venn diagram (EULER_MAX). A circle per set; for each such
# combination ("zone") an anchor point that must be inside its sets' circles
# and outside all the others, with room around it for its block of words.
# Circles and anchors are found together by gradient descent on how far those
# requirements are from being met, plus a pull to keep the diagram small; sets
# that share nothing are kept apart and a set all of whose reflexes are in
# another is kept inside it, so as not to draw combinations no reflex has
# (when they cannot be avoided they are drawn, and stay blank). Sets with the
# same reflexes are one circle, drawn with an outline per set a little apart.
# A zone whose
# anchor does not end up in it cannot be drawn: with up to VENN_MAX sets the
# Venn diagram is drawn instead; past that, the layout lists it as missing.

EULER_MAX = 10
_EULER_PAD = 3          # room left and right of a line of words
_EULER_GAP = 4          # between a zone's words and the circles round them
_EULER_SEP = 10         # between circles that should not touch, or cross
_EULER_MARGIN = 8       # round the drawing
_EULER_TWIN = 3         # between the outlines of sets with the same reflexes
# how much the descent minds: a zone's words not being in exactly its sets'
# circles; sets that share nothing crossing, or a set not inside the set
# that has all its reflexes; big circles; circles far from the others; a
# zone's words far from the middle of its circles
_EULER_WEIGHTS = (10.0, 3.0, 0.004, 0.002, 0.01)
_EULER_STEPS = 300
_EULER_B2 = 0.9
_EULER_TRIES = 6        # first guesses tried


def _euler_room(widths):
    """Half the width and half the height of a block of lines of these widths."""
    return (max(widths) / 2 + _EULER_PAD, len(widths) * VENN_LINE / 2)


def _euler_far(dx, dy, room):
    """How far the farthest corner of a block of words (half sizes room) is
    from a circle's centre, the block's centre being (dx, dy) from it; and
    which way that distance grows as the block moves."""
    hw, hh = room
    fx, fy = abs(dx) + hw, abs(dy) + hh
    far = math.hypot(fx, fy)
    return far, (math.copysign(fx, dx) / far, math.copysign(fy, dy) / far)


def _euler_clear(dx, dy, room):
    """How far a circle's centre is from a block of words (negative if in
    it), the centre being (dx, dy) from the block's centre; and which way
    that distance grows as the centre moves."""
    hw, hh = room
    qx, qy = abs(dx) - hw, abs(dy) - hh
    if qx > 0 or qy > 0:
        ox, oy = max(qx, 0.0), max(qy, 0.0)
        d = math.hypot(ox, oy)
        return d, (math.copysign(ox, dx) / d, math.copysign(oy, dy) / d)
    if qx > qy:
        return qx, (math.copysign(1.0, dx), 0.0)
    return qy, (0.0, math.copysign(1.0, dy))


def _euler_disk(room):
    """The radius of a disk with a block of words' area."""
    return math.sqrt(4 * room[0] * room[1] / math.pi)


def _euler_relations(n, masks):
    """('apart', i, j) for sets no zone has both of; ('inside', i, j) for a
    set i all of whose zones have j too (of two sets with the same zones, the
    later one inside the earlier)."""
    zones_of = [frozenset(m for m in masks if m >> i & 1) for i in range(n)]
    relations = []
    for i in range(n):
        for j in range(i + 1, n):
            if not zones_of[i] & zones_of[j]:
                relations.append(('apart', i, j))
            elif zones_of[j] <= zones_of[i]:
                relations.append(('inside', j, i))
            elif zones_of[i] <= zones_of[j]:
                relations.append(('inside', i, j))
    return relations


def _euler_descend(n, masks, room, relations, extra, state, steps):
    """Gradient descent (Adam) from state = [cx.., cy.., r.., ax.., ay..]
    (extra[i]: how far circle i's outermost outline is beyond its radius);
    returns (state, how far the requirements are from being met).

    The radii are not free: each is just big enough for its zones' words
    and the circles drawn inside it, so making circles small pulls their
    centres and their zones' anchors together."""
    z = len(masks)
    cx, cy, rr, ax, ay = 0, n, 2 * n, 3 * n, 3 * n + z
    size = len(state)
    m1, m2 = [0.0] * size, [0.0] * size
    strong, soft, shrink, gather, cohere = _EULER_WEIGHTS
    inner = collections.defaultdict(list)            # j: the circles drawn inside j
    apart = []
    for kind, i, j in relations:
        if kind == 'inside':
            inner[j].append(i)
        else:
            apart.append((i, j))
    # inner circles first (a set inside another has fewer zones)
    order = sorted(range(n), key=lambda i: sum(1 for m in masks if m >> i & 1))
    zones_of = [[k for k, m in enumerate(masks) if m >> i & 1] for i in range(n)]
    unmet = 0.0
    for step in range(1, steps + 1):
        s = state
        # the radii, and what each one is set by: ('zone', k) or ('circle', i)
        by = [None] * n
        for j in order:
            best, why = 1.0, None
            for k in zones_of[j]:
                far, u = _euler_far(s[ax + k] - s[cx + j], s[ay + k] - s[cy + j], room[k])
                if far + _EULER_GAP > best:
                    best, why = far + _EULER_GAP, ('zone', k, u)
            for i in inner[j]:
                dx, dy = s[cx + i] - s[cx + j], s[cy + i] - s[cy + j]
                d = math.hypot(dx, dy) or 1e-9
                if d + s[rr + i] + extra[i] + _EULER_SEP > best:
                    best, why = d + s[rr + i] + extra[i] + _EULER_SEP, ('circle', i, (dx / d, dy / d))
            s[rr + j], by[j] = best, why
        g = [0.0] * size
        gr = [2 * shrink * s[rr + i] for i in range(n)]   # d loss / d radius
        unmet = 0.0
        for k, mask in enumerate(masks):                  # a zone's words outside other circles
            for i in range(n):
                if mask >> i & 1:
                    continue
                d, (ux, uy) = _euler_clear(s[cx + i] - s[ax + k], s[cy + i] - s[ay + k], room[k])
                v = s[rr + i] + extra[i] + _EULER_GAP - d
                if v > 0:
                    unmet += v * v
                    f = 2 * strong * v
                    g[ax + k] += f * ux; g[ay + k] += f * uy
                    g[cx + i] -= f * ux; g[cy + i] -= f * uy
                    gr[i] += f
        for i, j in apart:                                # sets with nothing in common apart
            dx, dy = s[cx + i] - s[cx + j], s[cy + i] - s[cy + j]
            d = math.hypot(dx, dy) or 1e-9
            v = s[rr + i] + s[rr + j] + extra[i] + extra[j] + _EULER_SEP - d
            if v > 0:
                f = 2 * soft * v
                g[cx + i] -= f * dx / d; g[cy + i] -= f * dy / d
                g[cx + j] += f * dx / d; g[cy + j] += f * dy / d
                gr[i] += f; gr[j] += f
        for j in reversed(order):                         # through the radii
            why, f = by[j], gr[j]
            if why is None or f == 0:
                continue
            kind, k, (ux, uy) = why
            if kind == 'zone':
                g[ax + k] += f * ux; g[ay + k] += f * uy
            else:
                g[cx + k] += f * ux; g[cy + k] += f * uy
                gr[k] += f
            g[cx + j] -= f * ux; g[cy + j] -= f * uy
        for k, mask in enumerate(masks):
            members = [i for i in range(n) if mask >> i & 1]
            mx = sum(s[cx + i] for i in members) / len(members)
            my = sum(s[cy + i] for i in members) / len(members)
            g[ax + k] += 2 * cohere * (s[ax + k] - mx)
            g[ay + k] += 2 * cohere * (s[ay + k] - my)
        mx = sum(s[cx:cx + n]) / n
        my = sum(s[cy:cy + n]) / n
        for i in range(n):
            g[cx + i] += 2 * gather * (s[cx + i] - mx)
            g[cy + i] += 2 * gather * (s[cy + i] - my)
        rate = 4.0 * (0.04 + 0.96 * (1 - step / steps))
        b1, b2 = 0.9, _EULER_B2
        c1, c2 = 1 - b1 ** step, 1 - b2 ** step
        for k in range(size):
            if rr <= k < ax:
                continue                                  # radii follow from the rest
            m1[k] = b1 * m1[k] + (1 - b1) * g[k]
            m2[k] = b2 * m2[k] + (1 - b2) * g[k] * g[k]
            s[k] -= rate * (m1[k] / c1) / (math.sqrt(m2[k] / c2) + 1e-8)
    # the radii for the final positions
    for j in order:
        best = 1.0
        for k in zones_of[j]:
            best = max(best, _euler_far(state[ax + k] - state[cx + j], state[ay + k] - state[cy + j],
                                        room[k])[0] + _EULER_GAP)
        for i in inner[j]:
            best = max(best, math.hypot(state[cx + i] - state[cx + j], state[cy + i] - state[cy + j])
                       + state[rr + i] + extra[i] + _EULER_SEP)
        state[rr + j] = best
    return state, unmet


def _euler_start(n, masks, room, relations, order, seed):
    """A first guess: radii from the room the zones need, centres from a few
    rounds of springs pulling sets that share zones together."""
    import random
    rng = random.Random(seed)
    disk = [_euler_disk(r) for r in room]
    radius = [math.sqrt(1.8 * sum((disk[k] + _EULER_GAP) ** 2 for k, m in enumerate(masks) if m >> i & 1))
              for i in range(n)]
    for i in range(n):
        radius[i] = max([radius[i]] + [math.hypot(*room[k]) + 2 * _EULER_GAP
                                       for k, m in enumerate(masks) if m >> i & 1])
    kinds = {(i, j): kind for kind, i, j in relations}
    target = {}
    for i in range(n):
        for j in range(i + 1, n):
            kind = kinds.get((i, j)) or kinds.get((j, i))
            if kind == 'apart':
                target[i, j] = radius[i] + radius[j] + _EULER_SEP
            elif kind == 'inside':
                target[i, j] = abs(radius[i] - radius[j]) * 0.4
            else:
                shared = max(disk[k] for k, m in enumerate(masks) if m >> i & 1 and m >> j & 1)
                target[i, j] = max(abs(radius[i] - radius[j]) + 1,
                                   radius[i] + radius[j] - 2 * (shared + _EULER_GAP) - 6)
    ring = sum(radius) / math.pi + 1
    pos = [None] * n
    for place, i in enumerate(order):
        a = 2 * math.pi * place / n
        pos[i] = [ring * math.cos(a) + rng.uniform(-5, 5), ring * math.sin(a) + rng.uniform(-5, 5)]
    for step in range(150):
        rate = 0.25 * (1 - step / 150) + 0.02
        for (i, j), want in target.items():
            dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
            d = math.hypot(dx, dy) or 1e-6
            push = rate * (d - want) / d / 2
            pos[i][0] -= push * dx; pos[i][1] -= push * dy
            pos[j][0] += push * dx; pos[j][1] += push * dy
    anchors = [[sum(pos[i][a] for i in range(n) if m >> i & 1) / bin(m).count('1') for a in (0, 1)]
               for m in masks]
    return ([p[0] for p in pos] + [p[1] for p in pos] + radius
            + [a[0] for a in anchors] + [a[1] for a in anchors])


def _euler_start_zones(n, masks, room, seed):
    """Another first guess, from the zones: zones with more sets in common
    near each other, and each circle round its zones."""
    import random
    rng = random.Random(seed)
    z = len(masks)
    pos = [[rng.uniform(-100, 100), rng.uniform(-100, 100)] for _ in range(z)]
    disk = [_euler_disk(r) for r in room]
    target = {}
    for a in range(z):
        for b in range(a + 1, z):
            common, either = bin(masks[a] & masks[b]).count('1'), bin(masks[a] | masks[b]).count('1')
            target[a, b] = (disk[a] + disk[b] + 2 * _EULER_GAP) * (1 + 1.5 * (1 - common / either))
    for step in range(200):
        rate = 0.25 * (1 - step / 200) + 0.02
        for (a, b), want in target.items():
            dx, dy = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
            d = math.hypot(dx, dy) or 1e-6
            push = rate * (d - want) / d / 2
            pos[a][0] -= push * dx; pos[a][1] -= push * dy
            pos[b][0] += push * dx; pos[b][1] += push * dy
    cx, cy, radius = [], [], []
    for i in range(n):
        mine = [a for a in range(z) if masks[a] >> i & 1]
        x = sum(pos[a][0] for a in mine) / len(mine)
        y = sum(pos[a][1] for a in mine) / len(mine)
        cx.append(x); cy.append(y)
        radius.append(max(_euler_far(pos[a][0] - x, pos[a][1] - y, room[a])[0] + 2 * _EULER_GAP for a in mine))
    return cx + cy + radius + [p[0] for p in pos] + [p[1] for p in pos]


def _euler_blank(n, masks, state, step=4):
    """How much of what the circles cover is in combinations no zone has (0 to 1)."""
    shapes = [{'cx': state[i], 'cy': state[n + i], 'rx': state[2 * n + i], 'ry': state[2 * n + i], 'angle': 0}
              for i in range(n)]
    wanted = set(masks)
    used = blank = 0
    top = min(s['cy'] - s['ry'] for s in shapes)
    bottom = max(s['cy'] + s['ry'] for s in shapes)
    layout = {'shapes': shapes}
    for row in range(math.floor(top), math.ceil(bottom), step):
        for m, a, b in _venn_runs(layout, row):
            used += b - a
            if m not in wanted:
                blank += b - a
    return blank / used if used else 0


def _euler_missing(n, masks, state):
    """The zones whose anchors are not in them."""
    shapes = [{'cx': state[i], 'cy': state[n + i], 'rx': state[2 * n + i], 'ry': state[2 * n + i], 'angle': 0}
              for i in range(n)]
    z = len(masks)
    return [m for k, m in enumerate(masks)
            if venn_mask_at({'shapes': shapes}, state[3 * n + k], state[3 * n + z + k]) != m]


def _euler_labels(shapes, labels, avoid):
    """Where each set's name goes: outside every circle if it can, near its
    own, not on another name or on a zone's words, preferably above."""
    placed, spots = [], []

    def clash(box):
        x0, y0, x1, y1 = box
        cost = 0
        for j, shape in enumerate(shapes):
            nx = min(max(shape['cx'], x0), x1)
            ny = min(max(shape['cy'], y0), y1)
            if math.hypot(nx - shape['cx'], ny - shape['cy']) < shape['rx']:
                cost += 100
        for bx0, by0, bx1, by1 in placed:
            if x0 < bx1 and bx0 < x1 and y0 < by1 and by0 < y1:
                cost += 1000
        for bx0, by0, bx1, by1 in avoid:
            if x0 < bx1 and bx0 < x1 and y0 < by1 and by0 < y1:
                cost += 300
        return cost

    for i, shape in enumerate(shapes):
        w, h = labels[i]
        best = None
        for extra in (4, 16, 40):
            for step in range(36):
                a = math.radians(-90 + 10 * step)
                ux, uy = math.cos(a), math.sin(a)
                # the box's centre, far enough along (ux, uy) for the box to clear the circle
                reach = shape['rx'] + extra + abs(ux) * w / 2 + abs(uy) * h / 2
                x, y = shape['cx'] + ux * reach, shape['cy'] + uy * reach
                box = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
                cost = clash(box) + min(step, 36 - step) * 0.5 + extra * 0.2
                if best is None or cost < best[0]:
                    best = (cost, x, y, box)
            if best[0] < 50:
                break
        placed.append(best[3])
        spots.append((best[1], best[2]))
    return spots, placed


@functools.lru_cache(maxsize=256)
def _euler_layout(n, zones, labels):
    masks = [mask for mask, _ in zones]
    widths = {mask: list(ws) for mask, ws in zones}
    # sets with the same zones are laid out as one circle ("twins")
    zones_of = [frozenset(m for m in masks if m >> i & 1) for i in range(n)]
    circles, circle_of = [], []
    for i in range(n):
        same = [c for c, first in enumerate(circles) if zones_of[first] == zones_of[i]]
        circle_of.append(same[0] if same else len(circles))
        if not same:
            circles.append(i)
    k = len(circles)
    twins = [circle_of.count(c) for c in range(k)]
    extra = [_EULER_TWIN * (count - 1) for count in twins]
    cmasks = [sum(1 << c for c in {circle_of[i] for i in range(n) if m >> i & 1}) for m in masks]
    room = [_euler_room(widths[m]) for m in masks]
    relations = _euler_relations(k, cmasks)

    # several first guesses; the drawing with no zone missing and the least
    # blank area wins
    best = None
    orders = [list(range(k)), list(range(k))[::2] + list(range(k))[1::2]]
    for attempt in range(_EULER_TRIES):
        if attempt % 2:
            state = _euler_start_zones(k, cmasks, room, seed=attempt)
        else:
            order = orders[attempt // 2] if attempt // 2 < len(orders) else list(range(k))
            state = _euler_start(k, cmasks, room, relations, order, seed=attempt)
        state, unmet = _euler_descend(k, cmasks, room, relations, extra, state, _EULER_STEPS)
        missing = _euler_missing(k, cmasks, state)
        score = (len(missing), round(_euler_blank(k, cmasks, state), 2), unmet)
        if best is None or score < best[0]:
            best = (score, state, missing)
        if score[:2] == (0, 0):
            break
    _, state, missing = best

    def anchors_of(state):
        return {m: (state[3 * k + z], state[3 * k + len(masks) + z]) for z, m in enumerate(cmasks)}

    def circle_shapes(state):
        return [{'cx': state[c], 'cy': state[k + c], 'rx': state[2 * k + c], 'ry': state[2 * k + c], 'angle': 0}
                for c in range(k)]

    # make room where the words do not fit yet
    for _ in range(3):
        layout = {'shapes': circle_shapes(state)}
        anchors = anchors_of(state)
        top = min(s['cy'] - s['ry'] for s in layout['shapes'])
        bottom = max(s['cy'] + s['ry'] for s in layout['shapes'])
        rows = {row: _venn_runs(layout, row) for row in
                range(math.floor(top / _VENN_STEP) * _VENN_STEP, math.ceil(bottom) + _VENN_STEP, _VENN_STEP)}
        cramped = []
        for z, m in enumerate(cmasks):
            if m in missing:
                continue
            x, y = anchors[m]
            region = {'x': x, 'y': y, 'spans': _venn_spans(layout, rows, m, x, y)}
            if _venn_try(region, [w + 2 * _EULER_PAD for w in widths[masks[z]]], VENN_LINE) is None:
                cramped.append(z)
        if not cramped:
            break
        for z in cramped:
            room[z] = (room[z][0] * 1.2, room[z][1] * 1.2)
        state, _ = _euler_descend(k, cmasks, room, relations, extra, state, 250)
        missing = _euler_missing(k, cmasks, state)

    if missing and n <= VENN_MAX:
        return None
    missing = {masks[cmasks.index(m)] for m in missing}
    anchors = {masks[z]: xy for z, xy in enumerate(anchors_of(state).values())}
    # a shape per set: twins share a centre, each outline a little outside the last
    base = circle_shapes(state)
    shapes, seen = [], collections.Counter()
    for i in range(n):
        c = circle_of[i]
        r = base[c]['rx'] + _EULER_TWIN * seen[c]
        seen[c] += 1
        shapes.append({'cx': base[c]['cx'], 'cy': base[c]['cy'], 'rx': r, 'ry': r, 'angle': 0,
                       'colour': VENN_COLOURS[i % len(VENN_COLOURS)]})
    avoid = [(anchors[m][0] - room[z][0], anchors[m][1] - room[z][1], anchors[m][0] + room[z][0],
              anchors[m][1] + room[z][1]) for z, m in enumerate(masks) if m not in missing]
    spots, boxes = _euler_labels(shapes, labels, avoid)
    x0 = min([s['cx'] - s['rx'] for s in shapes] + [b[0] for b in boxes]) - _EULER_MARGIN
    y0 = min([s['cy'] - s['ry'] for s in shapes] + [b[1] for b in boxes]) - _EULER_MARGIN
    x1 = max([s['cx'] + s['rx'] for s in shapes] + [b[2] for b in boxes]) + _EULER_MARGIN
    y1 = max([s['cy'] + s['ry'] for s in shapes] + [b[3] for b in boxes]) + _EULER_MARGIN
    # move it all so the drawing starts at (0, 0)
    dx, dy = -math.floor(x0), -math.floor(y0)
    for shape, (lx, ly) in zip(shapes, spots):
        shape['cx'], shape['cy'] = round(shape['cx'] + dx, 2), round(shape['cy'] + dy, 2)
        shape['rx'] = shape['ry'] = round(shape['rx'], 2)
        shape['label_x'], shape['label_y'] = round(lx + dx, 1), round(ly + dy, 1)
    width, height = math.ceil(x1 + dx), math.ceil(y1 + dy)
    layout = {'n': n, 'kind': 'euler', 'width': width, 'height': height, 'shapes': shapes}
    rows = {row: _venn_runs(layout, row) for row in range(0, height + 1, _VENN_STEP)}
    regions = []
    for m in masks:
        if m in missing:
            continue
        x, y = round(anchors[m][0] + dx, 1), round(anchors[m][1] + dy, 1)
        regions.append({'mask': m, 'sets': [i for i in range(n) if m >> i & 1], 'x': x, 'y': y,
                        'spans': _venn_spans(layout, rows, m, x, y)})
    # combinations drawn though no reflex has them: blank, but clickable
    # (not the thin rings between twins' outlines): each at its point
    # farthest from the circles' edges, if that is far enough to matter
    thickest = collections.defaultdict(float)
    where = {}
    for row, runs in rows.items():
        for m, a, b in runs:
            x = (a + b) / 2
            room = min(min(abs(math.hypot(x - s['cx'], row - s['cy']) - s['rx']) for s in shapes), (b - a) / 2)
            if room > thickest[m]:
                thickest[m], where[m] = room, (x, row)
    drawn = {r['mask'] for r in regions}
    for m in sorted(thickest):
        if m not in drawn and m not in missing and thickest[m] > _EULER_TWIN:
            regions.append({'mask': m, 'sets': [i for i in range(n) if m >> i & 1],
                            'x': round(where[m][0], 1), 'y': where[m][1], 'spans': []})
    layout['regions'] = sorted(regions, key=lambda r: r['mask'])
    layout['missing'] = sorted(missing)
    layout['text_size'], layout['line_height'] = VENN_TEXT, VENN_LINE
    layout['text_min'] = VENN_TEXT_MIN
    layout['step'], layout['scales'] = _VENN_STEP, list(VENN_SCALES)
    return layout


def euler_layout(n, zones, labels=None):
    """The Euler diagram of n sets (2 to EULER_MAX): only the combinations of
    sets that have reflexes, each with room for its words.

    zones: {mask: [widths of its lines]} for the combinations that have
    reflexes (bit i of mask: set i; widths as for venn_place_lines);
    labels: per set, (width, height) of its name as drawn (in layout units).
    Returns a layout like venn_layout's (kind 'euler': circles, width and
    height to suit; regions for the zones, and blank ones for combinations
    the circles could not avoid), with missing, the zones that could not be
    drawn. With up to VENN_MAX sets, a zone that cannot be drawn gives the
    Venn diagram (kind 'venn') instead.
    """
    if not 2 <= n <= EULER_MAX:
        raise ValueError(f'an Euler diagram has 2 to {EULER_MAX} sets, not {n}')
    key = tuple(sorted((int(mask), tuple(round(float(w), 1) for w in ws))
                       for mask, ws in zones.items() if ws and 0 < int(mask) < 1 << n))
    labels = tuple((round(float(w), 1), round(float(h), 1)) for w, h in (labels or [(60, 18)] * n))
    if len(labels) != n:
        raise ValueError('a label size per set')
    import copy
    layout = _euler_layout(n, key, labels) if key else None
    return copy.deepcopy(layout) if layout is not None else venn_layout(n) if n <= VENN_MAX else None


def view_model(source):
    """The overlap view of a run's sets.xml as plain, JSON-ready data.

    Only the overlapping sets (those sharing a reflex with another set) and
    their reflexes are included; sets and reflexes are referred to by their
    position in the ``sets`` and ``reflexes`` lists.
    """
    sets, reflexes, details = read_sets_xml(source)
    ov = analyze(sets, reflexes)
    languages = list(details['languages'])
    for reflex in reflexes.values():
        if reflex.language not in languages:
            languages.append(reflex.language)

    set_at = {old: new for new, old in enumerate(ov.overlapping_sets())}
    reflex_keys = sorted(ov.cluster_reflexes(ov.overlapping_sets()),
                         key=lambda k: (languages.index(reflexes[k].language),
                                        reflexes[k].glyphs, reflexes[k].gloss, k))
    reflex_at = {key: n for n, key in enumerate(reflex_keys)}

    cluster_of_set = {}
    clusters = []
    tag_of = {}
    for number, cluster in enumerate(ov.clusters, 1):
        recons = [[(r['pfm'], r['rcn'].split()) for r in details['sets'][i]['recons']] or [('', [])]
                  for i in cluster]
        tags = set_tags([r[0][0] for r in recons], recons)
        tag_of.update(zip(cluster, tags))
        ordered = ov.order_cluster(cluster)
        rows = ov.order_rows(ordered, languages)
        members = set(cluster)
        pairs = [{'a': set_at[p.a], 'b': set_at[p.b],
                  'shared': sorted(reflex_at[k] for k in p.shared),
                  'fraction': round(p.fraction, 3), 'cause': p.cause}
                 for p in ov.pairs if p.a in members]
        for index in cluster:
            cluster_of_set[index] = number
        clusters.append({
            'n': number,
            'sets': [set_at[i] for i in ordered],
            'reflexes': [reflex_at[k] for k in rows],
            'multi': [reflex_at[k] for k in rows if len(ov.sets_of[k]) > 1],
            'pairs': pairs,
            'causes': dict(collections.Counter(p['cause'] for p in pairs)),
            'meaning': glosses(rows, reflexes),
        })

    out_sets = []
    for index in ov.overlapping_sets():
        cogset, info = ov.sets[index], details['sets'][index]
        recons = [dict(r, sup=sorted(reflex_at[k] for k in r['sup'] if k in reflex_at))
                  for r in info['recons']]
        out_sets.append({'id': cogset.id, 'mel': cogset.mel, 'melgloss': info['melgloss'],
                         'merged': info['merged'], 'recons': recons, 'tag': tag_of[index],
                         'meaning': glosses(cogset.reflexes, reflexes),
                         'reflexes': sorted(reflex_at[k] for k in cogset.reflexes),
                         'cluster': cluster_of_set[index]})
    out_reflexes = []
    for key in reflex_keys:
        reflex = reflexes[key]
        out_reflexes.append({'id': reflex.id, 'lg': reflex.language, 'lx': reflex.glyphs,
                             'lxf': details['lxf'].get(key, ''), 'gl': reflex.gloss,
                             'sets': sorted(set_at[i] for i in ov.sets_of[key]),
                             'cluster': cluster_of_set[ov.sets_of[key][0]]})
    return {
        'metrics': ov.metrics(),
        'languages': languages,
        'cause_labels': CAUSE_LABELS,
        'sets': out_sets,
        'reflexes': out_reflexes,
        'clusters': clusters,
    }
