"""src/diff_common.py – helpers shared by the per-type differs (diff_*.py).

A differ takes the old and new root elements of an XML file and returns a copy
of the new tree annotated with attributes that a stylesheet renders:

    diff="added"     the element is new
    diff="deleted"   the element was in the old version only (a copy of it is
                     placed at its old position)
    diff="changed"   the element is in both versions but differs

and, on a row element, one set per changed field:

    diff_<field>="changed"   old_<field>="<old value>"   [norm_<field>="1"]

For list items (a <seg>, <from>, <gl>, ...): old="<old value>" [norm="1"].
norm marks a change that is only a Unicode normalization difference (NFC vs
NFD), which looks identical on screen.

Records are matched by key, not position (see pair()), so renumbering or
inserting a record does not make everything after it look changed.

The matching (pair, Similar, likeness), the order of two matched lists merged
(interleave) and the item-by-item diff of a list (list_ops) are not only the
web's: table_compare.py, REgtk's Compare Tables, pairs and orders the rows of
two tables of correspondences and diffs their cells with them too.
"""

import copy
import difflib
import unicodedata
from collections import Counter, defaultdict

KINDS = ('added', 'deleted', 'changed')


# ── small helpers ─────────────────────────────────────────────────────────────

def text(el):
    """All the text of el (including inside child elements, e.g. a headword
    with a <suffix>), stripped; '' for a missing element."""
    return ''.join(el.itertext()).strip() if el is not None else ''


def attr(el, name):
    return (el.get(name) or '') if el is not None else ''


def nfc(s):
    return unicodedata.normalize('NFC', s)


def find(root, tag):
    """root itself if it is <tag>, else its first <tag> descendant, else None."""
    if root.tag == tag:
        return root
    return root.find('.//' + tag)


def mark_subtree(el, kind, tags=()):
    """Mark el, and the descendants named in tags, with kind."""
    el.set('diff', kind)
    if tags:
        for sub in el.iter(*tags):
            sub.set('diff', kind)


def has_diff(el):
    """True if el or anything inside it carries a diff annotation."""
    for e in el.iter():
        if any(k == 'diff' or k.startswith('diff_') for k in e.attrib):
            return True
    return False


def new_count(sections):
    return {s: defaultdict(int) for s in sections}


def summarize(count, sections):
    """{section: {added, deleted, changed}} from a new_count() tally."""
    return {s: {k: count[s][k] for k in KINDS} for s in sections}


# ── matching ──────────────────────────────────────────────────────────────────

class Overlap:
    """A pairing rule: match items that share members, best Jaccard overlap
    first, provided it is at least min_ratio. items(el) -> iterable of hashables."""
    def __init__(self, items, min_ratio=0.5):
        self.items = items
        self.min_ratio = min_ratio


class Similar:
    """A pairing rule: items with the same key(el) pair up (None never
    matches); where more than one on a side has a key -- an ID a table uses
    more than once -- the most alike pair first, by score(old, new) (see
    likeness), and a pair scoring 0 does not pair at all."""
    def __init__(self, key, score):
        self.key = key
        self.score = score


def likeness(a, b):
    """How alike two rows are, to pair rows that share an ID: a and b are
    (key, proto-form, {column: values}). The same key (proto-form, context
    and slot) counts most, then the same proto-form, then each column whose
    values are the same, in any order. 0: nothing alike."""
    score = 100 if a[0] == b[0] else 10 if a[1] == b[1] else 0
    return score + sum(1 for column, values in a[2].items()
                       if column in b[2] and sorted(b[2][column]) == sorted(values))


def pair(olds, news, *rules, how=None):
    """Match old items to new items.

    Each rule is tried in order on whatever is still unmatched. A rule is
      - a function key(el) -> hashable (None never matches); items with the same
        key pair up in document order;
      - (key, guard): as above, but an old item only pairs if guard(old, new);
      - an Overlap or a Similar.

    Returns ({new index: old index}, [indexes of unmatched old items]). If how
    is a dict, how[new index] is the number of the rule that matched it."""
    new_to_old = {}
    used = set()
    for number, rule in enumerate(rules):
        before = set(new_to_old)
        _pair_rule(olds, news, rule, new_to_old, used)
        if how is not None:
            how.update(dict.fromkeys(new_to_old.keys() - before, number))
    return new_to_old, [i for i in range(len(olds)) if i not in used]


def _pair_rule(olds, news, rule, new_to_old, used):
    if isinstance(rule, Overlap):
        _pair_overlap(olds, news, rule, new_to_old, used)
    elif isinstance(rule, Similar):
        _pair_similar(olds, news, rule, new_to_old, used)
    else:
        _pair_key(olds, news, rule, new_to_old, used)


def _pair_key(olds, news, rule, new_to_old, used):
    key, guard = rule if isinstance(rule, tuple) else (rule, None)
    buckets = defaultdict(list)
    for i, o in enumerate(olds):
        if i not in used:
            k = key(o)
            if k is not None:
                buckets[k].append(i)
    for j, n in enumerate(news):
        if j in new_to_old:
            continue
        k = key(n)
        if k is None:
            continue
        cands = buckets.get(k) or []
        for pos, i in enumerate(cands):
            if guard is None or guard(olds[i], n):
                new_to_old[j] = i
                used.add(i)
                del cands[pos]
                break


def _pair_similar(olds, news, rule, new_to_old, used):
    old_by, new_by = defaultdict(list), defaultdict(list)
    for i, o in enumerate(olds):
        if i not in used and rule.key(o) is not None:
            old_by[rule.key(o)].append(i)
    for j, n in enumerate(news):
        if j not in new_to_old and rule.key(n) is not None:
            new_by[rule.key(n)].append(j)
    for k, js in new_by.items():
        is_ = old_by.get(k, [])
        if len(is_) == 1 and len(js) == 1:           # the key's only items: they pair
            pairs = [(1, is_[0], js[0])]
        else:                                         # the most alike first
            pairs = sorted(((rule.score(olds[i], news[j]), i, j) for i in is_ for j in js),
                           key=lambda p: -p[0])
        for score, i, j in pairs:
            if score > 0 and i not in used and j not in new_to_old:
                new_to_old[j] = i
                used.add(i)


def _pair_overlap(olds, news, rule, new_to_old, used):
    index = defaultdict(list)
    old_items = {}
    for i, o in enumerate(olds):
        if i in used:
            continue
        items = set(rule.items(o))
        old_items[i] = items
        for it in items:
            index[it].append(i)
    for j, n in enumerate(news):
        if j in new_to_old:
            continue
        items = set(rule.items(n))
        votes = Counter()
        for it in items:
            for i in index.get(it, ()):
                if i not in used:
                    votes[i] += 1
        best, best_ratio = None, 0.0
        for i, shared in votes.items():
            ratio = shared / len(items | old_items[i])
            if ratio > best_ratio or (ratio == best_ratio and best is not None and i < best):
                best, best_ratio = i, ratio
        if best is not None and best_ratio >= rule.min_ratio:
            new_to_old[j] = best
            used.add(best)


def interleave(base, other, partner):
    """Two matched lists merged, in the base list's order: (base index, other
    index or None) for each base item, and (None, other index) for each
    unpaired other item, after the base item paired with the nearest paired
    other item before it (at the top when there is none). base and other are
    the lists' lengths, partner is {other index: base index}."""
    after = defaultdict(list)            # base index (-1: the top) -> unpaired other items
    anchor = -1
    for j in range(other):
        if j in partner:
            anchor = partner[j]
        else:
            after[anchor].append(j)
    base_partner = {i: j for j, i in partner.items()}
    merged = [(None, j) for j in after[-1]]
    for i in range(base):
        merged.append((i, base_partner.get(i)))
        merged += [(None, j) for j in after[i]]
    return merged


def insert_deleted(parent, olds, news, new_to_old, deleted):
    """Put copies of the deleted old items into parent, each after the new item
    matched to its nearest preceding surviving old item (or before the first new
    item when there is none), as interleave orders them. Returns the copies."""
    deleted = set(deleted)
    copies = []
    previous = None                      # what the next copy goes after
    for j, i in interleave(len(news), len(olds), {i: j for j, i in new_to_old.items()}):
        if j is not None:
            previous = news[j]
            continue
        if i not in deleted:
            continue
        c = copy.deepcopy(olds[i])
        c.tail = None
        if previous is not None:
            parent.insert(parent.index(previous) + 1, c)
        elif news:
            parent.insert(parent.index(news[0]), c)
        else:
            parent.append(c)
        previous = c
        copies.append(c)
    return copies


def list_ops(a, b):
    """How the list a became b, item by item (by difflib; items compared as
    they are): ('same', i, j), ('changed', i, j), ('added', j), ('removed',
    i), in order. In a run replaced, its items are paired off in order as
    changed, the rest of b's are added and then the rest of a's removed."""
    ops = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            ops += [('same', i1 + k, j1 + k) for k in range(i2 - i1)]
            continue
        paired = min(i2 - i1, j2 - j1) if tag == 'replace' else 0
        ops += [('changed', i1 + k, j1 + k) for k in range(paired)]
        ops += [('added', j) for j in range(j1 + paired, j2)]
        ops += [('removed', i) for i in range(i1 + paired, i2)]
    return ops


# ── diffing ───────────────────────────────────────────────────────────────────

def compare_fields(old, new, fields):
    """Mark the fields (name -> function(element) -> str) that differ."""
    for name, fn in fields.items():
        a, b = fn(old), fn(new)
        if a != b:
            new.set('diff_' + name, 'changed')
            new.set('old_' + name, a)
            if nfc(a) == nfc(b):
                new.set('norm_' + name, '1')


def diff_records(old_parent, new_parent, tag, rules, fields, count, section,
                 on_match=None, subtree_tags=()):
    """Diff the <tag> children of two parents, matched by rules (see pair()),
    marking added / deleted / changed. on_match(old, new) is called for each
    matched pair first (to diff what is inside). Deleted records are copied
    into new_parent at their old position."""
    olds = old_parent.findall(tag) if old_parent is not None else []
    news = new_parent.findall(tag)
    new_to_old, deleted = pair(olds, news, *rules)
    for j, n in enumerate(news):
        if j not in new_to_old:
            mark_subtree(n, 'added', subtree_tags)
            count[section]['added'] += 1
            continue
        o = olds[new_to_old[j]]
        compare_fields(o, n, fields)
        if on_match:
            on_match(o, n)
        if has_diff(n):
            n.set('diff', 'changed')
            count[section]['changed'] += 1
    for c in insert_deleted(new_parent, olds, news, new_to_old, deleted):
        mark_subtree(c, 'deleted', subtree_tags)
        count[section]['deleted'] += 1
    return news


def diff_list(old_parent, new_parent, tag, sig, shown, count, section):
    """Diff the ordered <tag> children of two matched parents (the <seg>s of a
    cell, the <from>s of a fuzzy item, the <gl>s of a MEL, ...).

    sig(el) -> hashable decides whether two items are equal; shown(el) -> str
    is what a changed item's old value is displayed as. Marks the parent
    diff="changed" when anything inside differs."""
    olds = old_parent.findall(tag)
    news = new_parent.findall(tag)
    after_last = [0]

    def place(seg, before_index):
        """Insert a deleted copy before news[before_index], or at the end."""
        c = copy.deepcopy(seg)
        c.tail = None
        c.set('diff', 'deleted')
        if before_index < len(news):
            new_parent.insert(new_parent.index(news[before_index]), c)
        elif news:
            new_parent.insert(new_parent.index(news[-1]) + 1 + after_last[0], c)
            after_last[0] += 1
        else:
            new_parent.append(c)
        count[section]['deleted'] += 1

    next_new = 0                         # the new item a deleted copy goes before
    for op in list_ops([sig(s) for s in olds], [sig(s) for s in news]):
        if op[0] == 'removed':
            place(olds[op[1]], next_new)
            continue
        next_new = op[-1] + 1
        if op[0] == 'added':
            news[op[1]].set('diff', 'added')
            count[section]['added'] += 1
        elif op[0] == 'changed':
            o, n = olds[op[1]], news[op[2]]
            n.set('diff', 'changed')
            n.set('old', shown(o))
            if nfc(text(o)) == nfc(text(n)) and text(o) != text(n):
                n.set('norm', '1')
            count[section]['changed'] += 1
    if any(s.get('diff') for s in new_parent.findall(tag)):
        new_parent.set('diff', 'changed')
