#!/usr/bin/env python3
"""
Merge MELs that share glosses into a more parsimonious MEL file.

Usage:
    python merge_mels.py [options] mel1.xml [mel2.xml ...] > merged.mel.xml

One file or many; a single file is just the degenerate case. The merged MEL
file goes to STDOUT. Everything else (summary, warnings, the report of
glosses that are still in more than one MEL) goes to STDERR; --log FILE
additionally writes a JSON-lines record of every decision.

Why not simply merge every pair of MELs that share a gloss?  Because that is
transitive closure, and gloss overlap chains: on real MEL files it routinely
collapses 95% of the MELs into one (heart -> pain -> run).  A MEL, to RE, is a
tolerance relation, not an equivalence class, so this script clusters with
*average linkage* instead: two clusters merge only if the *average* similarity
over all pairs of their MELs is high enough, which a single shared gloss
cannot achieve.

Pipeline:
  1. Read every file. Each <gl> is normalized with mel.normalize_gloss_phrases
     and lowercased; the resulting phrase-level strings are the glosses used
     for merging and the ones written to the output. Empty glosses (<gl/>)
     are dropped (otherwise every MEL with an empty gloss would "share" it),
     and MELs left with no glosses are dropped. Glosses that normalize to
     nothing are dropped too, and counted.
  2. Absorb duplicates and subsets: a MEL whose gloss set equals or is
     contained in another's is folded into it (its id is kept in the
     survivor's <sources>), as filter_mel.py / RE's filter_subsets do.
  3. Similarity: for every pair of surviving MELs, the IDF-weighted Jaccard
     similarity of their gloss sets (see idf_weights / similarity_matrix).
  4. Components. A *component* is a group of MELs that can possibly end up
     together: MELs are linked when their pairwise similarity is at least the
     merge threshold (or the --sweep-floor, whichever is lower), and a
     component is a connected group of such links. This is exact, not a
     heuristic: two clusters only merge when their *average* similarity
     reaches the threshold, which needs at least one pair at or above it, so
     no merge ever crosses a component boundary. (Linking MELs merely because
     they share a gloss, as earlier versions did, puts nearly everything in
     one giant component, because glosses like 'body' and 'give' occur in
     hundreds of MELs; on the TGTM files 85-95% of the MELs fell into one.)
     Components larger than --component-limit are warned about and left
     unmerged, unless --allow-large.
  5. Within each component, average-linkage clustering (UPGMA) over the
     similarity matrix: shared glosses that occur in many MELs ('body',
     'give') count for less than rare ones. Merging stops when the best
     average similarity falls below --threshold. A merge that would make a
     MEL with more than --max-size glosses is refused.
  6. Each cluster becomes one new MEL (new id) holding the union of its
     glosses. The ids of every original MEL that went into it are kept in
     <sources><originalid file="...">id</originalid>...</sources>.

Glosses may still appear in more than one merged MEL (the clusters are not a
partition of the glosses); the leftovers are reported, not removed.

The report on STDERR also says which input glosses were dropped or omitted,
describes the components, and gives statistics on the similarity values to
help choose --threshold: the distribution of pairwise similarities, of the
similarities at which merges happen, how the result changes with the
threshold (a sweep from --sweep-floor upwards, from one clustering run: UPGMA
merges in non-increasing order of similarity, so the clusters at any higher
threshold are a prefix of that run), and how cohesive each merged MEL is
(mean, SD, median and minimum pairwise similarity of the MELs inside it).

The output does not depend on the order of the input files or of the MELs
within them: MELs are sorted by (file, natural id) first, and ties in the
clustering are broken by that order.
"""

import argparse
import collections
import itertools
import json
import math
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components as connected_components_graph

# Make sure sibling modules are importable when run from any working directory.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mel import normalize_gloss_phrases

_XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'

# 0.35: below ~0.25 most merges hang on a single shared gloss ('urine', 'shy',
# 'come'/'seed'); at 0.40+ none do. Merging is the permissive direction (a
# false merge makes RE build false sets; a missed one just leaves today's
# overlapping MELs), so this errs conservative. Tuned by sweeping the TGTM
# hand/clics/wordnet/stedt-reduced MELs and reading sample merges per band.
DEFAULT_THRESHOLD = 0.35
DEFAULT_MAX_SIZE = 40
DEFAULT_COMPONENT_LIMIT = 2000
DEFAULT_ID_PREFIX = 'merged'
# The sweep of thresholds starts here (one clustering run at this floor serves
# every higher threshold). 0 switches the sweep off.
DEFAULT_SWEEP_FLOOR = 0.15


def warn(*args):
    print(*args, file=sys.stderr)


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------

class SrcMel:
    """One MEL as read from a file, glosses already normalized."""
    __slots__ = ('file', 'id', 'keys', 'langs', 'order')

    def __init__(self, file, id, keys, langs):
        self.file = file            # label of the file it came from
        self.id = id
        self.keys = keys            # frozenset of normalized glosses
        self.langs = langs          # {key: set of xml:lang values seen (None = no attribute)}
        self.order = None           # position in the global sort

    @property
    def name(self):
        return f'{self.file}:{self.id}'


def _natural(text):
    parts = re.split(r'(\d+)', text or '')
    return [int(p) if i % 2 else p for i, p in enumerate(parts)]


def read_mel_file(path, label, stats):
    """Parse one MEL file into SrcMels. Raises on unreadable/invalid input
    (read.read_mel_file swallows errors, which is the wrong thing here)."""
    root = ET.parse(path).getroot()
    mels = []
    for i, el in enumerate(root.iterfind('mel')):
        mel_id = el.attrib.get('id')
        if mel_id is None:
            mel_id = f'#{i + 1}'
        langs = collections.defaultdict(set)
        for gl in el.iterfind('gl'):
            text = (gl.text or '').strip()
            if not text:
                stats['empty_glosses'] += 1
                continue
            stats['glosses_read'] += 1
            stats.setdefault('raw_glosses', set()).add(text)
            lang = gl.attrib.get(_XML_LANG)
            keys = [phrase.lower().strip() for phrase in normalize_gloss_phrases(text)]
            keys = [k for k in keys if k]
            if not keys:
                # e.g. a gloss that is only a parenthetical: nothing to merge on
                stats['glosses_unnormalizable'] += 1
                examples = stats.setdefault('unnormalizable_examples', [])
                if len(examples) < 10 and text not in examples:
                    examples.append(text)
            for key in keys:
                langs[key].add(lang)
                stats.setdefault('input_keys', set()).add(key)
        if not langs:
            stats['empty_mels'] += 1
            continue
        mels.append(SrcMel(label, mel_id, frozenset(langs), dict(langs)))
    return mels


def read_mel_files(paths, stats):
    seen = {}
    unique = []
    for p in paths:
        real = os.path.realpath(p)
        if real in seen:
            warn(f'warning: {p} given more than once; reading it once')
            continue
        seen[real] = p
        unique.append(p)
    labels = [os.path.basename(p) for p in unique]
    if len(set(labels)) != len(labels):
        warn('warning: input files share a base name; using full paths as '
             'source labels')
        labels = list(unique)
    mels = []
    for p, label in zip(unique, labels):
        got = read_mel_file(p, label, stats)
        stats['files'].append((label, len(got)))
        mels.extend(got)
    mels.sort(key=lambda m: (m.file, _natural(m.id)))
    for n, m in enumerate(mels):
        m.order = n
    stats['mels_read'] = len(mels)
    return mels


# ---------------------------------------------------------------------------
# Absorbing duplicates and subsets
# ---------------------------------------------------------------------------

class Unit:
    """A MEL (or a MEL plus the duplicates/subsets folded into it) that
    enters clustering. `members` are SrcMels, `langs` is merged across them."""

    def __init__(self, glosses, langs, members):
        self.glosses = glosses
        self.langs = langs
        self.members = members

    @property
    def order(self):
        return min(m.order for m in self.members)


def absorb_subsets(mels, events):
    """Fold every MEL whose gloss set equals or is contained in another's
    into that other (equal: the first in order survives; subset: the smallest
    superset, first in order on a tie). Returns the surviving Units."""
    # 1. equal gloss sets
    by_set = collections.OrderedDict()
    for m in mels:
        by_set.setdefault(m.keys, []).append(m)
    reps = [group[0] for group in by_set.values()]
    folded = {m.order: [] for m in reps}     # survivor order -> absorbed SrcMels
    for group in by_set.values():
        for dup in group[1:]:
            folded[group[0].order].append(dup)
            events.append({'event': 'absorbed', 'why': 'duplicate',
                           'mel': dup.name, 'into': group[0].name})

    # 2. proper subsets: smallest strict superset, resolving chains at the end
    index = collections.defaultdict(list)     # gloss -> reps containing it
    for m in reps:
        for g in m.keys:
            index[g].append(m)
    parent = {}
    for m in sorted(reps, key=lambda m: (len(m.keys), m.order)):
        rarest = min(m.keys, key=lambda g: (len(index[g]), g))
        best = None
        for cand in index[rarest]:
            if len(cand.keys) > len(m.keys) and m.keys < cand.keys:
                if best is None or (len(cand.keys), cand.order) < (len(best.keys), best.order):
                    best = cand
        if best is not None:
            parent[m.order] = best
    by_order = {m.order: m for m in reps}

    def root(m):
        while m.order in parent:
            m = parent[m.order]
        return m

    members = {m.order: [m] + folded[m.order] for m in reps}
    survivors = []
    for m in reps:
        if m.order in parent:
            r = root(m)
            members[r.order].extend(members[m.order])
            events.append({'event': 'absorbed', 'why': 'subset',
                           'mel': m.name, 'into': r.name})
        else:
            survivors.append(m)

    units = []
    for m in survivors:
        mem = sorted(members[m.order], key=lambda s: s.order)
        langs = collections.defaultdict(set)
        for s in mem:
            for key, ls in s.langs.items():
                langs[key] |= ls
        units.append(Unit(m.keys, dict(langs), mem))
    units.sort(key=lambda u: u.order)
    return units


# ---------------------------------------------------------------------------
# Components, similarity, clustering
# ---------------------------------------------------------------------------

def connected_components(units):
    """Groups of unit indices linked by shared glosses, each in unit order."""
    parent = list(range(len(units)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first = {}
    for i, u in enumerate(units):
        for g in u.glosses:
            if g in first:
                a, b = find(first[g]), find(i)
                if a != b:
                    parent[max(a, b)] = min(a, b)
            else:
                first[g] = i
    groups = collections.defaultdict(list)
    for i in range(len(units)):
        groups[find(i)].append(i)
    return sorted(groups.values(), key=lambda g: g[0])


def idf_weights(units):
    """ln(1 + N/df): always positive, small for glosses found in many MELs."""
    df = collections.Counter(g for u in units for g in u.glosses)
    n = len(units)
    return {g: math.log(1.0 + n / c) for g, c in df.items()}


def similarity_matrix(glosssets, weight, dtype=np.float64, chunk=512):
    """Dense IDF-weighted Jaccard similarity for a list of gloss sets, with
    -inf on the diagonal."""
    n = len(glosssets)
    vocab = {}
    rows, cols = [], []
    for i, gs in enumerate(glosssets):
        for g in gs:
            rows.append(i)
            cols.append(vocab.setdefault(g, len(vocab)))
    wv = np.zeros(len(vocab), dtype=dtype)
    for g, j in vocab.items():
        wv[j] = weight[g]
    M = sp.csr_matrix((np.ones(len(rows), dtype=dtype), (rows, cols)),
                      shape=(n, len(vocab)))
    Mw = M.multiply(wv).tocsr()
    total = np.asarray(Mw.sum(axis=1), dtype=dtype).ravel()
    S = np.empty((n, n), dtype=dtype)
    MT = M.T.tocsc()
    for lo in range(0, n, chunk):
        hi = min(lo + chunk, n)
        inter = (Mw[lo:hi] @ MT).toarray()
        union = total[lo:hi, None] + total[None, :] - inter
        S[lo:hi] = inter / union
    np.fill_diagonal(S, -np.inf)
    return S


def similarity_edges(units, weight, floor, pair_stats, chunk=512):
    """All pairs of units whose similarity is at least `floor`, as arrays
    (rows, cols, sims) with row < col; the similarity of *every* pair that
    shares a gloss is also fed to `pair_stats`.

    Uses the same arithmetic as similarity_matrix, so a pair is an edge here
    exactly when its dense-matrix entry is >= floor (a hair of slack guards
    the boundary)."""
    n = len(units)
    vocab = {}
    rows, cols = [], []
    for i, u in enumerate(units):
        for g in u.glosses:
            rows.append(i)
            cols.append(vocab.setdefault(g, len(vocab)))
    wv = np.zeros(len(vocab))
    for g, j in vocab.items():
        wv[j] = weight[g]
    M = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, len(vocab)))
    Mw = M.multiply(wv).tocsr()
    total = np.asarray(Mw.sum(axis=1)).ravel()
    MT = M.T.tocsc()
    out_r, out_c, out_s = [], [], []
    for lo in range(0, n, chunk):
        hi = min(lo + chunk, n)
        inter = (Mw[lo:hi] @ MT).tocoo()
        r = inter.row + lo
        c = inter.col
        d = inter.data
        keep = c > r
        r, c, d = r[keep], c[keep], d[keep]
        sim = d / (total[r] + total[c] - d)
        pair_stats.add(sim)
        e = sim >= floor - 1e-12
        out_r.append(r[e])
        out_c.append(c[e])
        out_s.append(sim[e])
    if out_r:
        return (np.concatenate(out_r), np.concatenate(out_c),
                np.concatenate(out_s))
    return np.zeros(0, int), np.zeros(0, int), np.zeros(0)


def components_from_edges(n, rows, cols):
    """Connected components of the graph on 0..n-1 with the given edges:
    lists of indices, each ascending, ordered by first index."""
    graph = sp.coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n))
    _, label = connected_components_graph(graph, directed=False)
    groups = collections.defaultdict(list)
    for i, lab in enumerate(label):
        groups[int(lab)].append(i)
    return sorted(groups.values(), key=lambda g: g[0])


class PairStats:
    """Running summary of many similarity values in [0, 1]: exact count,
    mean and SD; quantiles from a fine histogram (bins 1/BINS wide)."""
    BINS = 400

    def __init__(self):
        self.hist = np.zeros(self.BINS, dtype=np.int64)
        self.n = 0
        self.total = 0.0
        self.total_sq = 0.0

    def add(self, values):
        v = np.asarray(values, dtype=np.float64)
        if not v.size:
            return
        self.n += int(v.size)
        self.total += float(v.sum())
        self.total_sq += float((v * v).sum())
        h, _ = np.histogram(v, bins=self.BINS, range=(0.0, 1.0))
        self.hist += h

    @property
    def mean(self):
        return self.total / self.n if self.n else float('nan')

    @property
    def sd(self):
        if not self.n:
            return float('nan')
        return math.sqrt(max(0.0, self.total_sq / self.n - self.mean ** 2))

    def quantile(self, q):
        if not self.n:
            return float('nan')
        cum = np.cumsum(self.hist)
        target = q * self.n
        b = int(np.searchsorted(cum, target, side='left'))
        b = min(b, self.BINS - 1)
        before = cum[b - 1] if b else 0
        frac = (target - before) / max(1, self.hist[b])
        return (b + min(max(frac, 0.0), 1.0)) / self.BINS

    def count_at_least(self, t):
        """Number of values >= t (to within one bin)."""
        b = int(math.floor(t * self.BINS + 1e-9))
        return int(self.hist[b:].sum())


def describe(values):
    """(n, mean, sd, min, q1, median, q3, max) of a list of numbers."""
    v = np.asarray(values, dtype=np.float64)
    if not v.size:
        return (0,) + (float('nan'),) * 7
    return (int(v.size), float(v.mean()), float(v.std()), float(v.min()),
            float(np.percentile(v, 25)), float(np.median(v)),
            float(np.percentile(v, 75)), float(v.max()))


def pair_sim(a, b, weight):
    """IDF-weighted Jaccard similarity of two gloss sets."""
    inter = sum(weight[g] for g in a & b)
    if not inter:
        return 0.0
    return inter / (sum(weight[g] for g in a) + sum(weight[g] for g in b) - inter)


def average_linkage(S, glosssets, floor, max_size, names):
    """UPGMA over the similarity matrix S (modified in place).

    Repeatedly merges the pair of clusters with the highest average
    similarity (averaged over all pairs of original MELs, so MELs that share
    nothing count as 0), until the best is below `floor`. A pair whose
    union would exceed `max_size` glosses is refused: it is set to -inf, and
    since averaging with -inf stays -inf, it can never be merged later
    either (a bigger cluster only makes the union bigger).

    Returns the steps taken, in order, as (kind, sim, i, j, event) with kind
    'merge' or 'refused' and i < j indices into `glosssets` (cluster j is
    folded into cluster i). The similarities never increase along the list
    (average linkage is monotone), so the result of running with any
    threshold at or above `floor` is exactly the steps with sim >= it:
    see replay()."""
    n = len(glosssets)
    sets = [set(g) for g in glosssets]
    members = [[i] for i in range(n)]
    count = np.ones(n, dtype=S.dtype)
    active = np.ones(n, dtype=bool)
    best_idx = np.argmax(S, axis=1)
    best_val = S[np.arange(n), best_idx].copy()
    steps = []

    def recompute(k):
        j = int(np.argmax(S[k]))
        best_idx[k] = j
        best_val[k] = S[k, j]

    while True:
        i = int(np.argmax(best_val))
        v = float(best_val[i])
        if not v >= floor:              # also stops on -inf
            break
        j = int(best_idx[i])
        if i > j:
            i, j = j, i
        union = sets[i] | sets[j]
        label = lambda ms: [names[x] for x in ms]
        if len(union) > max_size:
            steps.append(('refused', v, i, j,
                          {'event': 'refused', 'why': 'max-size',
                           'sim': round(v, 4), 'size': len(union),
                           'left': label(members[i]), 'right': label(members[j])}))
            S[i, j] = S[j, i] = -np.inf
            recompute(i)
            recompute(j)
            continue
        steps.append(('merge', v, i, j,
                      {'event': 'merge', 'sim': round(v, 4), 'size': len(union),
                       'left': label(members[i]), 'right': label(members[j]),
                       'shared': sorted(sets[i] & sets[j])}))
        row = (count[i] * S[i] + count[j] * S[j]) / (count[i] + count[j])
        S[i, :] = row
        S[:, i] = row
        S[i, i] = -np.inf
        S[j, :] = -np.inf
        S[:, j] = -np.inf
        active[j] = False
        best_val[j] = -np.inf
        sets[i] = union
        members[i].extend(members[j])
        members[j] = []
        count[i] += count[j]
        recompute(i)
        # Rows whose best partner was i or j must be redone; others can only
        # have improved through the changed column i.
        stale = np.nonzero(active & ((best_idx == i) | (best_idx == j)))[0]
        for k in stale:
            if k != i:
                recompute(int(k))
        better = np.nonzero(active & (S[:, i] > best_val))[0]
        for k in better:
            best_idx[k] = i
            best_val[k] = S[k, i]
    return steps


def replay(n, steps, threshold):
    """The clustering that average_linkage would have produced with
    `threshold` (>= its floor): apply every merge step with sim >= threshold.

    Returns (clusters, mean_pair, merges, refused): clusters is a list of
    sorted index lists ordered by first index; mean_pair[k] is the mean
    similarity over all pairs of MELs inside clusters[k] (None for a
    singleton), tracked exactly from the merge similarities; merges and
    refused count the steps used."""
    members = [[i] for i in range(n)]
    pair_sum = [0.0] * n
    merges = refused = 0
    for kind, v, i, j, _ in steps:
        if v < threshold:
            continue
        if kind == 'refused':
            refused += 1
            continue
        pair_sum[i] += pair_sum[j] + len(members[i]) * len(members[j]) * v
        members[i].extend(members[j])
        members[j] = []
        merges += 1
    out = sorted(((sorted(ms), pair_sum[r]) for r, ms in enumerate(members) if ms),
                 key=lambda c: c[0][0])
    clusters = [c for c, _ in out]
    mean_pair = [ps / (len(c) * (len(c) - 1) / 2) if len(c) > 1 else None
                 for c, ps in out]
    return clusters, mean_pair, merges, refused


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def merge_units(units, threshold, max_size, component_limit, allow_large,
                events, stats, sweep_floor=DEFAULT_SWEEP_FLOOR):
    """Cluster `units`; returns a list of clusters, each a list of Units.
    Statistics about the run are left in `stats` (see report())."""
    weight = idf_weights(units)
    floor = min(threshold, sweep_floor) if sweep_floor else threshold
    pairs = PairStats()
    stats['gloss_linked_groups'] = sorted(
        (len(c) for c in connected_components(units)), reverse=True)
    r, c, s = similarity_edges(units, weight, floor, pairs)
    at_threshold = s >= threshold - 1e-12
    stats['component_sizes_at_threshold'] = sorted(
        (len(g) for g in components_from_edges(
            len(units), r[at_threshold], c[at_threshold])), reverse=True)

    def split(comp, f):
        """The parts of `comp` when only pairs with similarity >= f link."""
        local = {i: k for k, i in enumerate(comp)}
        m = np.isin(r, comp) & (s >= f - 1e-12)
        lr = np.array([local[x] for x in r[m]], dtype=int)
        lc = np.array([local[x] for x in c[m]], dtype=int)
        return [[comp[k] for k in part]
                for part in components_from_edges(len(comp), lr, lc)]

    comps = []                  # records of the components that were clustered
    fixed = []                  # clusters that cannot change with the threshold
    stats['component_sizes'] = []

    def process(comp, comp_floor):
        if len(comp) > component_limit and not allow_large:
            if comp_floor < threshold - 1e-9:
                # Too big only because of the sweep floor: raise the floor a
                # notch and split again (the result at --threshold is the
                # same, the components are just smaller; the sweep below
                # the raised floor is then approximate for these MELs).
                nxt = min(threshold, round(comp_floor + 0.05, 2))
                for part in split(comp, nxt):
                    process(part, nxt)
                return
            warn(f'warning: component of {len(comp)} MELs exceeds '
                 f'--component-limit {component_limit}; left unmerged '
                 f'(use --allow-large to cluster it anyway)')
            stats['components'] += 1
            stats['largest_component'] = max(stats['largest_component'], len(comp))
            stats['component_sizes'].append(len(comp))
            stats['skipped_components'].append(len(comp))
            events.append({'event': 'skipped-component', 'size': len(comp),
                           'first': units[comp[0]].members[0].name})
            fixed.extend([units[i]] for i in comp)
            return
        stats['components'] += 1
        stats['largest_component'] = max(stats['largest_component'], len(comp))
        stats['component_sizes'].append(len(comp))
        if len(comp) == 1:
            stats['singleton_components'] += 1
            fixed.append([units[comp[0]]])
            return
        if comp_floor > floor + 1e-9:
            stats['stats_incomplete'] += len(comp)
            stats['max_comp_floor'] = max(stats['max_comp_floor'], comp_floor)
        t0 = time.time()
        dtype = np.float64 if len(comp) <= component_limit else np.float32
        glosssets = [units[i].glosses for i in comp]
        S = similarity_matrix(glosssets, weight, dtype)
        names = [units[i].members[0].name for i in comp]
        steps = average_linkage(S, glosssets, comp_floor, max_size, names)
        del S
        comps.append({'idx': comp, 'glosssets': glosssets, 'steps': steps,
                      'floor': comp_floor})
        if len(comp) > component_limit:
            warn(f'  clustered component of {len(comp)} MELs in '
                 f'{time.time() - t0:.1f}s')

    for comp in components_from_edges(len(units), r, c):
        process(comp, floor)

    # The clustering at the real threshold, from the recorded steps.
    clusters = []               # (first unit order, [Unit], cohesion or None)
    for u in fixed:
        clusters.append((u[0].order, u, None))
    merge_steps = []
    for rec in comps:
        for kind, v, i, j, ev in rec['steps']:
            if v >= threshold:
                events.append(ev)
                if kind == 'refused':
                    stats['refused'] += 1
        cl, mean_pair, _, _ = replay(len(rec['idx']), rec['steps'], threshold)
        for members, mp in zip(cl, mean_pair):
            us = [units[rec['idx'][k]] for k in members]
            coh = None
            if len(members) > 1:
                coh = cohesion([rec['glosssets'][k] for k in members], weight)
            clusters.append((min(u.order for u in us), us, coh))
        merge_steps.extend(v for kind, v, *_ in rec['steps'] if kind == 'merge')
    clusters.sort(key=lambda c: c[0])
    stats['cohesion'] = [c[2] for c in clusters]
    stats['pair_stats'] = pairs
    stats['sweep'] = {
        'comps': comps, 'fixed': [[g.glosses for g in cl] for cl in fixed],
        'floor': floor, 'weight': weight}
    stats['merge_sims'] = merge_steps
    return [c[1] for c in clusters]


COHESION_LIMIT = 400        # MELs in one merged MEL, above which pairs aren't enumerated


def cohesion(glosssets, weight):
    """Pairwise similarities among the MELs that were merged into one:
    dict(k, mean, sd, median, min), or None if there are too many to list."""
    k = len(glosssets)
    if k > COHESION_LIMIT:
        return None
    sims = [pair_sim(a, b, weight) for a, b in itertools.combinations(glosssets, 2)]
    v = np.asarray(sims)
    return {'k': k, 'mean': float(v.mean()), 'sd': float(v.std()),
            'median': float(np.median(v)), 'min': float(v.min())}


def sweep_table(stats, thresholds, max_size):
    """One row per threshold: what the clustering would look like."""
    sw = stats['sweep']
    rows = []
    for t in thresholds:
        sizes = [len(set().union(*g)) for g in sw['fixed']]
        merged = merges = refused = 0
        means = []
        approx = False
        for rec in sw['comps']:
            if t < rec['floor'] - 1e-12:
                approx = True
            cl, mean_pair, m, rf = replay(len(rec['idx']), rec['steps'], t)
            merges += m
            refused += rf
            for members, mp in zip(cl, mean_pair):
                sizes.append(len(set().union(*(rec['glosssets'][k] for k in members))))
                if len(members) > 1:
                    merged += 1
                    means.append(mp)
        rows.append({'threshold': t, 'merges': merges, 'refused': refused,
                     'mels': len(sizes), 'merged_mels': merged,
                     'mean_size': float(np.mean(sizes)) if sizes else 0.0,
                     'largest': max(sizes) if sizes else 0,
                     'over20': sum(1 for x in sizes if x > 20),
                     'median_cohesion': float(np.median(means)) if means else None,
                     'approx': approx})
    return rows


def build_output(clusters, prefix):
    """[(new_id, sources [SrcMel], {key: lang or None})], one per cluster."""
    width = max(3, len(str(len(clusters))))
    out = []
    for n, cluster in enumerate(clusters, 1):
        sources = sorted((m for u in cluster for m in u.members),
                         key=lambda m: m.order)
        langs = collections.defaultdict(set)
        for u in cluster:
            for key, ls in u.langs.items():
                langs[key] |= ls
        glosses = {}
        for key in sorted(langs):
            known = {l for l in langs[key] if l}
            glosses[key] = next(iter(known)) if len(known) == 1 else None
        out.append((f'{prefix}{n:0{width}d}', sources, glosses))
    return out


def write_mel_file(merged, out):
    out.write('<?xml version="1.0" encoding="utf-8"?>\n<semantics>\n')
    for mel_id, sources, glosses in merged:
        out.write(f'  <mel id={quoteattr(mel_id)}>\n    <sources>\n')
        for s in sources:
            out.write(f'      <originalid file={quoteattr(s.file)}>'
                      f'{escape(s.id)}</originalid>\n')
        out.write('    </sources>\n')
        for key, lang in glosses.items():
            attr = f' xml:lang={quoteattr(lang)}' if lang else ''
            out.write(f'    <gl{attr}>{escape(key)}</gl>\n')
        out.write('  </mel>\n')
    out.write('</semantics>\n')


def _fmt(x, nd=3):
    return 'n/a' if x is None or (isinstance(x, float) and math.isnan(x)) else f'{x:.{nd}f}'


def _histogram_lines(values, lo, hi, step, label, width=40):
    """Text histogram of `values` in bands [lo, lo+step), ... up to hi."""
    edges = [lo + k * step for k in range(int(round((hi - lo) / step)) + 1)]
    counts = [0] * (len(edges) - 1)
    for v in values:
        k = min(int((v - lo) / step + 1e-9), len(counts) - 1)
        if k >= 0:
            counts[k] += 1
    peak = max(counts) if counts and max(counts) else 1
    lines = [f'  {label}']
    for k, c in enumerate(counts):
        bar = '#' * max(1 if c else 0, round(width * c / peak))
        lines.append(f'    {edges[k]:.2f}-{edges[k + 1]:.2f} {c:7d} {bar}')
    return lines


def omitted_glosses(stats, merged):
    """Normalized glosses present in the input but absent from the output
    (computed, not assumed: merging only ever unions glosses, so this should
    be empty)."""
    out_keys = {g for _, _, gl in merged for g in gl}
    return sorted(stats.get('input_keys', set()) - out_keys)


def report(stats, merged, max_size, threshold=DEFAULT_THRESHOLD):
    n_gloss = collections.Counter(g for _, _, gl in merged for g in gl)
    multi = {g: c for g, c in n_gloss.items() if c > 1}
    sizes = sorted((len(gl) for _, _, gl in merged), reverse=True)
    merged_mels = [m for m in merged if len(m[1]) > 1]
    lost = omitted_glosses(stats, merged)
    raw = len(stats.get('raw_glosses', ()))
    in_keys = len(stats.get('input_keys', ()))
    comp = stats['component_sizes']
    multi_comp = [c for c in comp if c > 1]
    skipped = stats['skipped_components']
    glink = stats.get('gloss_linked_groups', [])
    warn(f"""
merge_mels summary
  files read             {len(stats['files'])}  ({', '.join(f'{f}: {n}' for f, n in stats['files'])})
  MELs read              {stats['mels_read']}
  empty MELs dropped     {stats['empty_mels']}
  duplicates/subsets     {stats['absorbed']} folded into another MEL
  MELs out               {len(merged)}  ({len(merged_mels)} built from >1 source MEL, counting duplicates/subsets absorbed; {sum(1 for c in stats['cohesion'] if c)} from >1 distinct MEL)
  merges refused         {stats['refused']}  (would exceed --max-size {max_size})
  inputs over max-size   {stats['over_cap']}  (kept as they are)
  largest MELs (glosses) {sizes[:5]}
  glosses still in >1 MEL {len(multi)}  ({100 * len(multi) / max(1, len(n_gloss)):.0f}%)""")
    if multi:
        top = sorted(multi.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        warn('  most repeated: ' + ', '.join(f'{g} ({c})' for g, c in top))

    dropped = stats['empty_glosses'] + stats['glosses_unnormalizable']
    warn(f"""
glosses (input -> output)
  <gl> elements read       {stats['glosses_read'] + stats['empty_glosses']}
    dropped: empty <gl/>   {stats['empty_glosses']}
    dropped: normalize to nothing  {stats['glosses_unnormalizable']}{'  e.g. ' + ', '.join(repr(x) for x in stats['unnormalizable_examples'][:5]) if stats.get('unnormalizable_examples') else ''}
    kept                   {stats['glosses_read']}  ({raw} distinct as written)
  distinct normalized glosses  in input {in_keys}, in output {len(n_gloss)}
  input glosses omitted from the output: {len(lost)}""" + (
        '  e.g. ' + ', '.join(lost[:10]) if lost else '') + f"""
  (the {dropped} dropped <gl> elements had nothing left to merge on; merging
   itself never discards a gloss)""")

    gl_big = glink[0] if glink else 0
    warn(f"""
components (groups of MELs that could possibly merge)
  Two MELs are linked when their similarity is at least the lower of
  --threshold and --sweep-floor; a component is a connected group of links.
  Merges never cross components. Linking by shared gloss alone would give
  {len(glink)} groups here, the biggest with {gl_big} of {sum(glink)} MELs.
  components             {stats['components']}  ({stats['singleton_components']} are a single MEL that nothing is similar enough to; {len(multi_comp)} have 2+ MELs)
  largest component      {stats['largest_component']} MELs
  sizes of the 2+ components: {_size_bands(multi_comp)}
  at --threshold {threshold}: {sum(1 for c in stats['component_sizes_at_threshold'] if c > 1)} components of 2+ MELs, largest {max(stats['component_sizes_at_threshold'], default=0)}
  skipped (over --component-limit): {len(skipped)} components, {sum(skipped)} MELs left unmerged""")
    if stats['stats_incomplete']:
        warn(f"  note: {stats['stats_incomplete']} MELs sit in components over --component-limit "
             f"at the sweep floor, so they were clustered only from similarity "
             f"{stats['max_comp_floor']:.2f} upward; sweep rows below that undercount "
             f"merges (marked approx.), the rest are exact")

    pairs = stats['pair_stats']
    ms = describe(stats['merge_sims'])
    done = describe([v for v in stats['merge_sims'] if v >= threshold])
    warn(f"""
similarity statistics (IDF-weighted Jaccard; to help choose --threshold)
  pairs of MELs that share >=1 gloss: {pairs.n}
    mean {_fmt(pairs.mean)}  SD {_fmt(pairs.sd)}  median {_fmt(pairs.quantile(.5))}  \
quartiles {_fmt(pairs.quantile(.25))}/{_fmt(pairs.quantile(.75))}  p90 {_fmt(pairs.quantile(.9))}  p99 {_fmt(pairs.quantile(.99))}
    at or above {threshold}: {pairs.count_at_least(threshold)}  ({100 * pairs.count_at_least(threshold) / max(1, pairs.n):.1f}%)
  similarity at which each merge happened (all merges down to the sweep floor):
    n {ms[0]}  mean {_fmt(ms[1])}  SD {_fmt(ms[2])}  min {_fmt(ms[3])}  quartiles {_fmt(ms[4])}/{_fmt(ms[5])}/{_fmt(ms[6])}  max {_fmt(ms[7])}
  ...of those at or above {threshold} (the merges made): n {done[0]}  mean {_fmt(done[1])}  median {_fmt(done[5])}""")
    if stats['merge_sims']:
        lo = math.floor(min(stats['merge_sims']) * 20) / 20
        hi = min(1.0, math.ceil(max(stats['merge_sims']) * 20 + 1e-9) / 20)
        warn('\n'.join(_histogram_lines(stats['merge_sims'], lo, max(hi, lo + 0.05), 0.05,
                                        'merges by similarity band (a valley suggests a natural threshold):')))

    coh = [c for c in stats['cohesion'] if c]
    if coh:
        means, mins, sds = [c['mean'] for c in coh], [c['min'] for c in coh], [c['sd'] for c in coh]
        dm, dn = describe(means), describe(mins)
        warn(f"""
cohesion of the {len(coh)} MELs clustered from 2+ distinct MELs (pairwise similarity of the MELs inside each one)
  per-MEL mean:  mean {_fmt(dm[1])}  SD {_fmt(dm[2])}  min {_fmt(dm[3])}  quartiles {_fmt(dm[4])}/{_fmt(dm[5])}/{_fmt(dm[6])}  max {_fmt(dm[7])}
  per-MEL minimum pair:  mean {_fmt(dn[1])}  median {_fmt(dn[5])}  lowest {_fmt(dn[3])}
  per-MEL SD of pairs:   mean {_fmt(float(np.mean(sds)))}
  (full per-MEL figures are in the --log 'output' records)""")
        weakest = sorted(zip(coh, [m for m, c in zip(merged, stats['cohesion']) if c]),
                         key=lambda x: x[0]['mean'])[:5]
        warn('  weakest merged MELs (lowest mean pairwise similarity):')
        for c, (mel_id, srcs, gl) in weakest:
            shown = ', '.join(list(gl)[:12]) + (' ...' if len(gl) > 12 else '')
            warn(f"    {mel_id}  mean {_fmt(c['mean'])}  min {_fmt(c['min'])}  "
                 f"{c['k']} MELs, {len(gl)} glosses: {shown}")

    rows = stats.get('sweep_rows', [])
    if rows:
        warn('\nthreshold sweep (one run; the row marked * is --threshold)')
        warn('  threshold  merges  MELs out  merged  mean size  largest  >20 glosses  median cohesion')
        last = max([k for k, r in enumerate(rows) if r['merges']] or [0])
        for r in rows[:last + 2]:
            mark = '*' if abs(r['threshold'] - threshold) < 1e-9 else ' '
            warn(f"  {r['threshold']:8.2f}{mark} {r['merges']:7d} {r['mels']:9d} {r['merged_mels']:7d} "
                 f"{r['mean_size']:10.2f} {r['largest']:8d} {r['over20']:12d} "
                 f"{_fmt(r['median_cohesion']):>15}" + ('  (approx.)' if r['approx'] else ''))


def _size_bands(sizes):
    bands = [(2, 2), (3, 5), (6, 20), (21, 100), (101, 1000), (1001, None)]
    parts = []
    for lo, hi in bands:
        n = sum(1 for s in sizes if s >= lo and (hi is None or s <= hi))
        if n:
            parts.append(f"{lo}{'+' if hi is None else ('' if hi == lo else '-' + str(hi))}: {n}")
    return ', '.join(parts) or 'none'


def merge_files(paths, threshold=DEFAULT_THRESHOLD, max_size=DEFAULT_MAX_SIZE,
                component_limit=DEFAULT_COMPONENT_LIMIT, allow_large=False,
                id_prefix=DEFAULT_ID_PREFIX, events=None, stats=None,
                sweep_floor=DEFAULT_SWEEP_FLOOR):
    """Read `paths` and return the merged MELs as build_output's list."""
    events = [] if events is None else events
    stats = collections.Counter() if stats is None else stats
    stats.update({'empty_glosses': 0, 'empty_mels': 0, 'refused': 0,
                  'components': 0, 'largest_component': 0,
                  'singleton_components': 0, 'glosses_read': 0,
                  'glosses_unnormalizable': 0, 'stats_incomplete': 0,
                  'max_comp_floor': 0})
    stats.setdefault('files', [])
    stats.setdefault('skipped_components', [])
    mels = read_mel_files(paths, stats)
    units = absorb_subsets(mels, events)
    stats['absorbed'] = len(mels) - len(units)
    stats['over_cap'] = sum(1 for u in units if len(u.glosses) > max_size)
    clusters = merge_units(units, threshold, max_size, component_limit,
                           allow_large, events, stats, sweep_floor)
    grid = sorted({round(0.05 * k, 2) for k in range(1, 20)
                   if 0.05 * k >= stats['sweep']['floor'] - 1e-9} | {threshold})
    stats['sweep_rows'] = sweep_table(stats, grid, max_size)
    return build_output(clusters, id_prefix)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description='Merge MELs by average-linkage clustering on shared '
                    'normalized glosses. Merged MEL file on STDOUT, report '
                    'on STDERR.')
    ap.add_argument('mels', nargs='+', metavar='MEL.xml')
    ap.add_argument('--threshold', type=float, default=DEFAULT_THRESHOLD,
                    help='minimum average similarity (IDF-weighted Jaccard, '
                         '0-1] for two clusters to merge (default %(default)s)')
    ap.add_argument('--max-size', type=int, default=DEFAULT_MAX_SIZE,
                    help='refuse merges that would give a MEL more than this '
                         'many glosses (default %(default)s)')
    ap.add_argument('--component-limit', type=int,
                    default=DEFAULT_COMPONENT_LIMIT,
                    help='warn about, and leave unmerged, components of more '
                         'MELs than this (default %(default)s)')
    ap.add_argument('--allow-large', action='store_true',
                    help='cluster components over --component-limit anyway '
                         '(needs ~4*n^2 bytes of memory)')
    ap.add_argument('--sweep-floor', type=float, default=DEFAULT_SWEEP_FLOOR,
                    help='cluster down to this similarity (if lower than '
                         '--threshold) so the report can show what every '
                         'threshold from here up would give; the output '
                         'still uses --threshold. 0 disables the sweep '
                         '(default %(default)s)')
    ap.add_argument('--id-prefix', default=DEFAULT_ID_PREFIX,
                    help='prefix for new MEL ids (default %(default)s)')
    ap.add_argument('--log', metavar='FILE',
                    help='write every absorb/merge/refusal as JSON lines')
    args = ap.parse_args(argv)
    if not 0 < args.threshold <= 1:
        ap.error('--threshold must be in (0, 1]')
    if args.max_size < 1:
        ap.error('--max-size must be at least 1')
    if not 0 <= args.sweep_floor < 1:
        ap.error('--sweep-floor must be in [0, 1)')

    events, stats = [], collections.Counter()
    try:
        merged = merge_files(args.mels, args.threshold, args.max_size,
                             args.component_limit, args.allow_large,
                             args.id_prefix, events, stats,
                             sweep_floor=args.sweep_floor)
    except (OSError, ET.ParseError) as e:
        sys.exit(f'merge_mels: cannot read input: {e}')

    try:
        out = open(sys.stdout.fileno(), 'w', encoding='utf-8', closefd=False)
    except (AttributeError, OSError, ValueError):   # e.g. captured stdout
        out = sys.stdout
    write_mel_file(merged, out)
    out.flush()
    report(stats, merged, args.max_size, args.threshold)
    if args.log:
        with open(args.log, 'w', encoding='utf-8') as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')
            for row in stats.get('sweep_rows', []):
                f.write(json.dumps({'event': 'sweep', **row}) + '\n')
            for (mel_id, sources, glosses), coh in zip(merged, stats['cohesion']):
                f.write(json.dumps({'event': 'output', 'id': mel_id,
                                    'sources': [s.name for s in sources],
                                    'glosses': list(glosses),
                                    'cohesion': coh},
                                   ensure_ascii=False) + '\n')


if __name__ == '__main__':
    main()
