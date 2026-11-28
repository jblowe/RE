"""Merge decisions for overlapping cognate sets.

Sometimes several cognate sets that share reflexes are really one cognate set
whose reflexes the table of correspondences reconstructs in more than one way
(see overlaps.py). A merge decision says so: "these sets are one set". The
decisions live next to the project's other inputs in ``PROJECT.merges.xml``::

    <merges>
      <merge id="1" mel="m345" note="...">
        <part mel="m345">
          <ref lg="gha" lx="¹ke" gl="itch"/> ...
          <pfm>Ake</pfm>
        </part>
        <part mel="m345"> ... </part>
      </merge>
    </merges>

Each ``part`` is one cognate set of a run, identified by its reflexes (language,
form and gloss, as overlaps.reflex_key) and its MEL, never by its number, which
changes from run to run. ``pfm`` is only there for people reading the file.

When a run starts, ``apply_merges`` finds the parts among the final sets and
replaces them by one set: the union of their reflexes, filed under one MEL, and
carrying every reconstruction of the parts. Each reconstruction remembers which
reflexes it actually derives (``ProtoForm.own_support``), so the usage counts
and the output can say which reflex goes with which reconstruction. Decisions
whose sets are no longer found are reported, not silently dropped.
"""

import collections
import os

import lxml.etree as ET

import overlaps

# reflexes: frozenset of (language, form, gloss); recons: the parts' proto-forms
# (for people; matching uses reflexes and mel only)
Part = collections.namedtuple('Part', 'mel reflexes recons')
Merge = collections.namedtuple('Merge', 'id mel note parts')

APPLIED, PARTIAL, STALE = 'applied', 'partial', 'stale'


def merges_path(project_path, project):
    """Where a project's merge decisions are kept."""
    return os.path.join(project_path, f'{project}.merges.xml')


# ── reading and writing ──────────────────────────────────────────────────────

def read_merges(path):
    """The merge decisions in a file; none when there is no file."""
    if not path or not os.path.isfile(path):
        return []
    root = ET.parse(path).getroot()
    merges = []
    for merge_el in root.findall('merge'):
        parts = []
        for part_el in merge_el.findall('part'):
            reflexes = frozenset((r.get('lg', ''), r.get('lx', ''), r.get('gl', ''))
                                 for r in part_el.findall('ref'))
            parts.append(Part(part_el.get('mel', ''), reflexes,
                              tuple(p.text or '' for p in part_el.findall('pfm'))))
        merges.append(Merge(merge_el.get('id', ''), merge_el.get('mel', ''),
                            merge_el.get('note', ''), tuple(parts)))
    return merges


def write_merges(path, merges):
    root = ET.Element('merges')
    for merge in merges:
        attrs = {'id': merge.id}
        if merge.mel:
            attrs['mel'] = merge.mel
        if merge.note:
            attrs['note'] = merge.note
        merge_el = ET.SubElement(root, 'merge', attrib=attrs)
        for part in merge.parts:
            part_el = ET.SubElement(merge_el, 'part', attrib={'mel': part.mel})
            for lg, lx, gl in sorted(part.reflexes):
                ET.SubElement(part_el, 'ref', attrib={'lg': lg, 'lx': lx, 'gl': gl})
            for pfm in part.recons:
                ET.SubElement(part_el, 'pfm').text = pfm
    with open(path, 'w', encoding='utf-8') as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n')
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def _same_parts(a, b):
    key = lambda parts: sorted((p.mel, sorted(p.reflexes)) for p in parts)
    return key(a) == key(b)


def add_merge(path, parts, mel='', note=''):
    """Record a decision to merge the given parts. Recording the same sets
    again returns the decision already there. Returns the Merge."""
    merges = read_merges(path)
    for existing in merges:
        if _same_parts(existing.parts, parts):
            return existing
    taken = [int(m.id) for m in merges if m.id.isdigit()]
    merge = Merge(str(max(taken, default=0) + 1), mel or '', note or '', tuple(parts))
    write_merges(path, merges + [merge])
    return merge


def remove_merge(path, merge_id):
    """Forget a decision; returns whether there was one."""
    merges = read_merges(path)
    kept = [m for m in merges if m.id != merge_id]
    if len(kept) == len(merges):
        return False
    write_merges(path, kept)
    return True


def parts_from_sets_xml(source, set_ids):
    """The parts for the sets of a run's sets.xml with the given ids.

    Raises KeyError for an id that is not there."""
    sets, reflexes, details = overlaps.read_sets_xml(source)
    by_id = {s.id: (s, d) for s, d in zip(sets, details['sets'])}
    parts = []
    for set_id in set_ids:
        cogset, info = by_id[set_id]
        parts.append(Part(cogset.mel,
                          frozenset((reflexes[k].language, reflexes[k].glyphs, reflexes[k].gloss)
                                    for k in cogset.reflexes),
                          tuple(r['pfm'] for r in info['recons'])))
    return parts


# ── applying ─────────────────────────────────────────────────────────────────

def _group_key(proto_form):
    keys = frozenset(overlaps.reflex_key(f.language, f.glyphs, f.gloss)
                     for f in proto_form.attested_support)
    return (keys, getattr(proto_form.mel, 'id', '') or '')


def _part_key(part):
    return (frozenset(overlaps.reflex_key(*r) for r in part.reflexes), part.mel)


def _union(sets):
    out = frozenset()
    for s in sets:
        out |= s
    return out


def apply_merges(proto_forms, merges):
    """Merge the sets the decisions name.

    proto_forms are the final root ProtoForms (one per reconstruction; those
    with the same supporting forms are one set). Returns (proto_forms, report),
    where report has one entry per decision:
    {'id', 'status': applied | partial | stale, 'parts', 'found'}. A decision
    is applied when at least two of its parts are found, and partial when some
    are missing. Decisions are applied in file order, so a later decision may
    name a set an earlier one made.
    """
    import RE

    groups = collections.OrderedDict()
    for proto_form in proto_forms:
        groups.setdefault(proto_form.supporting_forms, []).append(proto_form)
    groups = [{'support': support, 'forms': forms, 'key': _group_key(forms[0])}
              for support, forms in groups.items()]

    report = []
    for merge in merges:
        wanted = {_part_key(part): part for part in merge.parts}
        found = [g for g in groups if g['key'] in wanted]
        parts_found = {g['key'] for g in found}
        entry = {'id': merge.id, 'parts': len(wanted), 'found': len(parts_found)}
        if len(parts_found) < 2:
            entry['status'] = STALE
            report.append(entry)
            continue
        entry['status'] = APPLIED if len(parts_found) == len(wanted) else PARTIAL
        report.append(entry)

        mels = []                                   # the constituents' MELs, in order
        for g in found:
            mel = g['forms'][0].mel
            if mel is not None and getattr(mel, 'id', '') not in [getattr(m, 'id', '') for m in mels]:
                mels.append(mel)
        chosen = next((m for m in mels if getattr(m, 'id', '') == merge.mel), None)
        if chosen is None:
            biggest = max(found, key=lambda g: len(g['key'][0]))     # the first of the largest
            chosen = biggest['forms'][0].mel

        support = _union(g['support'] for g in found)
        attested = _union(f.attested_support for g in found for f in g['forms'][:1])
        by_corrs = collections.OrderedDict()
        for g in found:
            for pf in g['forms']:
                own = pf.own_support if pf.own_support is not None else pf.supporting_forms
                key = tuple(c.id for c in pf.correspondences)
                if key in by_corrs:
                    by_corrs[key].own_support = by_corrs[key].own_support | own
                    continue
                merged = RE.ProtoForm(pf.language, pf.correspondences, support, attested,
                                      chosen, sort_key=pf.sort_key)
                merged.own_support = frozenset(own)
                merged.merge_id = merge.id
                merged.merged_mels = tuple(mels)
                by_corrs[key] = merged
        new_forms = list(by_corrs.values())
        replaced = {id(g) for g in found}
        at = min(n for n, g in enumerate(groups) if id(g) in replaced)
        groups = [g for g in groups if id(g) not in replaced]
        groups.insert(at, {'support': support, 'forms': new_forms,
                           'key': (frozenset(overlaps.reflex_key(f.language, f.glyphs, f.gloss)
                                             for f in attested),
                                   getattr(chosen, 'id', '') or '')})
    return [pf for g in groups for pf in g['forms']], report
