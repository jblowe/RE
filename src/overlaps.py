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
import itertools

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
    for number, cluster in enumerate(ov.clusters, 1):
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
        })

    out_sets = []
    for index in ov.overlapping_sets():
        cogset, info = ov.sets[index], details['sets'][index]
        recons = [dict(r, sup=sorted(reflex_at[k] for k in r['sup'] if k in reflex_at))
                  for r in info['recons']]
        out_sets.append({'id': cogset.id, 'mel': cogset.mel, 'melgloss': info['melgloss'],
                         'merged': info['merged'], 'recons': recons,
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
