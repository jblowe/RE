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


def sets_from_xml(source):
    """CogSets from a run's sets.xml: a file path, or a parsed lxml tree/element.

    Returns (sets, reflexes) like sets_from_forms.
    """
    import lxml.etree as ET
    root = ET.parse(source).getroot() if isinstance(source, str) else source
    if hasattr(root, 'getroot'):
        root = root.getroot()
    sets_el = root if root.tag == 'sets' else root.find('sets')
    sets, reflexes = [], {}
    if sets_el is None:
        return sets, reflexes
    for set_el in sets_el.findall('set'):
        recons = [(m.findtext('pfm') or '') for m in set_el.findall('multi')]
        if not recons:
            recons = [set_el.findtext('pfm') or '']
        keys = set()
        for rfx in set_el.findall('.//sf//rfx'):
            language = rfx.findtext('lg') or ''
            glyphs = rfx.findtext('lx') or ''
            gloss = rfx.findtext('gl') or ''
            rid = rfx.findtext('id') or ''
            key = reflex_key(language, glyphs, gloss)
            keys.add(key)
            reflexes.setdefault(key, Reflex(key, rid, language, glyphs, gloss))
        sets.append(CogSet(set_el.findtext('id') or str(len(sets) + 1),
                           set_el.findtext('melid') or '',
                           tuple(sorted(set(recons))),
                           frozenset(keys)))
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
    pairs           every Pair of sets sharing at least one reflex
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
        self.pairs = self._pairs()
        self.clusters = self._clusters()

    def _pairs(self):
        shared = collections.defaultdict(set)
        for key in self.multi:
            for a, b in itertools.combinations(self.sets_of[key], 2):
                shared[(a, b)].add(key)
        pairs = []
        for (a, b), keys in sorted(shared.items()):
            sa, sb = self.sets[a], self.sets[b]
            same_mel = sa.mel == sb.mel
            same_recon = bool(set(sa.recons) & set(sb.recons))
            if same_mel and same_recon:
                cause = CAUSE_SAME
            elif same_mel:
                cause = CAUSE_RECON
            elif same_recon:
                cause = CAUSE_MEL
            else:
                cause = CAUSE_BOTH
            smaller = min(len(sa.reflexes), len(sb.reflexes)) or 1
            pairs.append(Pair(a, b, frozenset(keys), len(keys) / smaller, cause))
        return pairs

    def _clusters(self):
        parent = list(range(len(self.sets)))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for pair in self.pairs:
            parent[find(pair.b)] = find(pair.a)
        members = collections.defaultdict(list)
        for pair in self.pairs:
            for index in (pair.a, pair.b):
                members[find(index)].append(index)
        clusters = [sorted(set(indexes)) for indexes in members.values()]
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

    def metrics(self):
        """The overlap figures reported in the statistics, as plain data."""
        n_reflexes = len(self.sets_of)
        overlapping = self.overlapping_sets()
        per_set_count = collections.Counter(len(self.sets_of[k]) for k in self.multi)
        cluster_sizes = collections.Counter(len(c) for c in self.clusters)
        causes = collections.Counter(pair.cause for pair in self.pairs)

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
            'pairs': len(self.pairs),
            'pairs_mostly_shared': sum(1 for p in self.pairs if p.fraction >= MOSTLY_SHARED),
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
