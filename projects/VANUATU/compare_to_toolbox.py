#!/usr/bin/env python3
"""Compare the cognate sets RE found with Alex François's records in the Toolbox file.

Alex's cognate sets are the records of AlexF_NorthVan-reconstructions_01.txt: a
reconstruction (\\pnv) with the reflexes of the languages beneath it.  A record
may have several \\psm lines (senses); these are still one reconstruction, and one
record here.  make_from_toolbox.py writes a block number into each lexicon entry
as its id (one block per \\psm stretch), and this script maps blocks back to
Alex's records by reading the Toolbox file again.

Reflexes are matched by (language, form, gloss) rather than by id: RE treats two
identical reflexes as one, even when Alex lists the same form under two records.

Usage (from anywhere):

    python3 compare_to_toolbox.py                      # the newest run in runs/
    python3 compare_to_toolbox.py runs/VANUATU.x.sets.xml
    python3 compare_to_toolbox.py runs/VANUATU.x.sets.xml -o report.md

With -o the report goes to that file, and a table with one row per Alex record
(outcome, best RE set, his reconstruction and gloss) to <name>.records.tsv.

Two things to keep in mind when reading the result:
  * VANUATU.hand.mel.xml was made from this same Toolbox file, so a run with the
    hand MEL agrees with Alex on meaning by construction and mostly tests the
    sound correspondences.  A run with --mel wordnet or --mel clics does not lean
    on his glosses.
  * Alex's records are the reference we have, not a gold standard.  Read "mixed
    sets" and "missed records" as places to look, not as errors.
"""

import argparse
import collections
import glob
import itertools
import os
import re
import sys
import unicodedata

from lxml import etree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLBOX_FILE = os.path.join(HERE, 'AlexF_NorthVan-reconstructions_01.txt')


def nfc(text):
    return unicodedata.normalize('NFC', ' '.join((text or '').split()))


def identity(lg, form, gloss):
    return (lg, nfc(form), nfc(gloss))


# ── Alex's records ─────────────────────────────────────────────────────────────

def read_blocks():
    """block id -> (record number, reconstruction, gloss), numbering blocks the way
    make_from_toolbox.py does.  A record is one \\pnv; its blocks are the stretches
    of fields between its \\pnv / \\psm lines.  Returns {} if the Toolbox module
    cannot be used (then every block is taken as a record)."""
    try:
        import collections.abc
        if not hasattr(collections, 'Sequence'):
            collections.Sequence = collections.abc.Sequence
        sys.path.insert(0, os.path.join(HERE, 'toolbox'))
        import toolbox
        blocks, record, proto, psm = {}, 0, None, None
        with open(TOOLBOX_FILE, encoding='utf-8', errors='ignore') as f:
            for event, result in toolbox.iterparse(toolbox.read_toolbox_file(f),
                                                   ['\\pnv', '\\psm']):
                if event == 'key':
                    marker, value = result
                    if marker == '\\pnv':
                        record, proto, psm = record + 1, value, None
                    else:
                        psm = value
                else:
                    blocks[len(blocks) + 1] = (record, proto or '', ' '.join((psm or '').split()))
        return blocks
    except Exception as exc:
        print(f'note: could not read Alex\'s reconstructions from the Toolbox file ({exc}); '
              'treating each lexicon id as a record', file=sys.stderr)
        return {}


def read_alex(languages, blocks):
    """record -> set of reflex identities; identity -> set of records;
    record -> (reconstruction, gloss); and the number of entries with empty forms."""
    records = collections.defaultdict(set)
    of = collections.defaultdict(set)
    labels = {}
    empty = 0
    for lg in languages:
        path = os.path.join(HERE, f'{lg}.data.xml')
        if not os.path.isfile(path):
            sys.exit(f'missing lexicon {path} (run pipeline_manual.sh?)')
        for entry in ET.parse(path).getroot().iter('entry'):
            form = (entry.findtext('hw') or '').strip()
            if not form:
                empty += 1
                continue
            block = int(entry.get('id'))
            record, proto, psm = blocks.get(block, (block, '', ''))
            ident = identity(lg, form, entry.findtext('gl'))
            records[record].add(ident)
            of[ident].add(record)
            if record not in labels or (psm and psm not in labels[record][1]):
                old = labels.get(record, (proto, ''))
                labels[record] = (proto, (old[1] + ' | ' + psm).strip(' |') if psm else old[1])
    return records, of, labels, empty


# ── RE's result ────────────────────────────────────────────────────────────────

def read_run(path):
    root = ET.parse(path).getroot()
    languages = [lg.text for lg in root.find('languages')]
    ident = lambda r: identity(r.findtext('lg'), r.findtext('lx'), r.findtext('gl'))
    sets = [(s.findtext('id'), {ident(r) for r in s.iter('rfx')}) for s in root.find('sets')]
    isolates = {ident(r) for r in root.find('isolates').iter('rfx')}
    failures = {ident(r): [(x.text or '') for x in r.iter('reason')]
                for r in root.find('failures').iter('rfx')}
    return languages, sets, isolates, failures


def reason_kind(reasons):
    """The kinds of reason RE gave for a form it could not parse."""
    kinds = set()
    for text in reasons:
        low = text.lower()
        if 'syllable' in low:
            kinds.add('syllable canon')
        if 'context' in low:
            kinds.add('context')
        if 'not found' in low:
            kinds.add('no correspondence')
    return ' + '.join(sorted(kinds)) if kinds else 'other'


# ── the comparison ─────────────────────────────────────────────────────────────

def pairs_of(identities):
    """Pairs of reflexes in different languages (each a frozenset of two)."""
    return {frozenset(p) for p in itertools.combinations(sorted(set(identities)), 2)
            if p[0][0] != p[1][0]}


def compare(alex, of, labels, sets, isolates, failures):
    in_set = collections.defaultdict(list)
    set_members = {}
    for sid, members in sets:
        set_members[sid] = members
        for ident in members:
            in_set[ident].append(sid)
    fate = {ident: ('set' if ident in in_set else 'isolate' if ident in isolates
                    else 'failure' if ident in failures else 'unaccounted') for ident in of}

    rows = []
    for rid in sorted(alex):
        idents = alex[rid]
        langs = {i[0] for i in idents}
        parsed = {i for i in idents if fate[i] in ('set', 'isolate')}
        proto, gloss = labels.get(rid, ('', ''))
        row = dict(id=rid, proto=proto, gloss=gloss, n_lg=len(langs), n=len(idents),
                   n_parsed=len(parsed), n_failed=sum(fate[i] == 'failure' for i in idents),
                   best='', overlap=0, extras=0)
        if len(langs) < 2:
            row['outcome'] = 'single language (no cognate set possible)'
        elif len({i[0] for i in parsed}) < 2:
            row['outcome'] = 'blocked: fewer than 2 languages parsed'
        else:
            best, best_overlap = None, 0
            for sid in sorted({sid for i in parsed for sid in in_set.get(i, [])}):
                overlap = len(set_members[sid] & parsed)
                if overlap > best_overlap or (overlap == best_overlap and best is not None
                                              and len(set_members[sid]) < len(set_members[best])):
                    best, best_overlap = sid, overlap
            if best is None or best_overlap < 2:
                row['outcome'] = 'none: no set holds two of its reflexes'
            else:
                extras = len(set_members[best] - idents)
                row.update(best=best, overlap=best_overlap, extras=extras)
                kind = 'whole' if best_overlap == len(parsed) else 'partial'
                row['outcome'] = f'{kind}, exact' if extras == 0 else f'{kind}, with reflexes of other records'
        rows.append(row)

    # RE's sets: does one Alex record hold all of a set?
    purity = []
    for sid, members in sets:
        holders = set.intersection(*(of[i] for i in members)) if all(i in of for i in members) else set()
        drawn = collections.Counter(r for i in members for r in of.get(i, ()))
        purity.append((sid, holders, drawn, len(members)))

    alex_all, alex_parsed = set(), set()
    for idents in alex.values():
        alex_all |= pairs_of(idents)
        alex_parsed |= pairs_of(i for i in idents if fate[i] in ('set', 'isolate'))
    re_pairs = set()
    for members in set_members.values():
        re_pairs |= pairs_of(members)
    pairs = dict(alex_all=len(alex_all), alex_parsed=len(alex_parsed), re=len(re_pairs),
                 hit_all=len(alex_all & re_pairs), hit_parsed=len(alex_parsed & re_pairs))
    return fate, rows, purity, pairs


# ── the report ─────────────────────────────────────────────────────────────────

def pct(a, b):
    return f'{100 * a / b:.1f}%' if b else 'n/a'


def table(rows, header):
    lines = ['| ' + ' | '.join(header) + ' |', '|' + '|'.join(['---'] * len(header)) + '|']
    lines += ['| ' + ' | '.join(str(c) for c in r) + ' |' for r in rows]
    return '\n'.join(lines)


def report(path, languages, alex, labels, empty, sets, isolates, failures, fate, rows, purity, pairs):
    out, w = [], None
    out = []
    w = out.append
    n_reflex = len(fate)
    w('# RE sets compared with Alex François\'s Toolbox records\n')
    w(f'Run: `{os.path.basename(os.path.dirname(path))}/{os.path.basename(path)}`  \n'
      f'{len(languages)} languages; {len(alex)} Alex records; {n_reflex} distinct reflexes; '
      f'RE found {len(sets)} sets, {len(isolates)} isolates, {len(failures)} failures.\n')
    w('A record is one of Alex\'s reconstructions with its reflexes (all its senses together). '
      'The hand MEL was made from the same file, so with it meaning agrees by construction.\n')
    if empty:
        w(f'({empty} lexicon entries with an empty form are left out; RE ignores them too.)\n')

    # 1
    w('## 1. What happened to Alex\'s reflexes\n')
    c = collections.Counter(fate.values())
    rows1 = [('in at least one RE set', c['set'], pct(c['set'], n_reflex)),
             ('isolate (parsed, but in no set)', c['isolate'], pct(c['isolate'], n_reflex)),
             ('failed to parse', c['failure'], pct(c['failure'], n_reflex))]
    if c['unaccounted']:
        rows1.append(('not in the run at all', c['unaccounted'], pct(c['unaccounted'], n_reflex)))
    w(table(rows1, ['reflexes', 'n', '%']) + '\n')
    kinds = collections.Counter(reason_kind(failures[i]) for i, f in fate.items() if f == 'failure')
    if kinds:
        w('Parse failures, by reason:\n')
        w(table([(k, v, pct(v, c['failure'])) for k, v in kinds.most_common()],
                ['reason', 'n', '% of failures']) + '\n')

    # 2
    w('## 2. What happened to Alex\'s records\n')
    w('Judged on the reflexes RE could parse (failures are counted above). "Best set" is the RE set '
      'holding most of them.\n')
    oc = collections.Counter(r['outcome'] for r in rows)
    order = ['whole, exact', 'whole, with reflexes of other records', 'partial, exact',
             'partial, with reflexes of other records', 'none: no set holds two of its reflexes',
             'blocked: fewer than 2 languages parsed', 'single language (no cognate set possible)']
    w(table([(o, oc[o], pct(oc[o], len(rows))) for o in order if oc[o]],
            ['outcome', 'records', '% of all']) + '\n')
    w('* **whole**: one RE set holds every parsed reflex of the record; **exact**: and nothing else.\n'
      '* **partial**: the best set holds some of them; the others are isolates or in other sets.\n'
      '* **with reflexes of other records**: that set also holds reflexes that are not in this record.\n')

    # 3
    w('## 3. RE\'s sets\n')
    pure = sum(1 for _, holders, _, _ in purity if holders)
    mixed = [p for p in purity if not p[1]]
    w(f'{pure} of {len(sets)} sets ({pct(pure, len(sets))}) lie entirely within one Alex record; '
      f'{len(mixed)} bring together reflexes that no single record holds.\n')
    if mixed:
        mixed.sort(key=lambda p: (-len(p[2]), p[0]))
        w('The mixed sets that draw on the most records (reflexes drawn from each record, by reconstruction):\n')
        w(table([(sid, ', '.join(f'{labels.get(r, ("", ""))[0] or r}×{n}' for r, n in drawn.most_common()[:5])
                  + (' …' if len(drawn) > 5 else ''), len(drawn)) for sid, _, drawn, _ in mixed[:10]],
                ['set', 'Alex records (reflexes)', '# records']) + '\n')

    # 4
    w('## 4. Pairs of reflexes\n')
    w('A pair is two reflexes in different languages that sit together. *Recall*: the share of Alex\'s '
      'pairs that RE also puts together. *Precision*: the share of RE\'s pairs that Alex also has together.\n')
    rec_all = pairs['hit_all'] / pairs['alex_all'] if pairs['alex_all'] else 0
    prec = pairs['hit_all'] / pairs['re'] if pairs['re'] else 0
    f1 = 2 * prec * rec_all / (prec + rec_all) if prec + rec_all else 0
    w(table([('Alex\'s pairs', pairs['alex_all'], ''),
             ('  of which RE could parse both forms', pairs['alex_parsed'], pct(pairs['alex_parsed'], pairs['alex_all'])),
             ('RE\'s pairs (from its sets)', pairs['re'], ''),
             ('pairs both have', pairs['hit_all'], ''),
             ('**recall**, of all Alex\'s pairs', pct(pairs['hit_all'], pairs['alex_all']), ''),
             ('**recall**, of the pairs RE could parse', pct(pairs['hit_parsed'], pairs['alex_parsed']), ''),
             ('**precision**', pct(pairs['hit_all'], pairs['re']), ''),
             ('F1 (all pairs)', f'{f1:.3f}', '')], ['', 'n', '']) + '\n')
    return '\n'.join(out)


def write_records(path, rows):
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\t'.join(['record', 'alex_reconstruction', 'alex_gloss', 'languages', 'reflexes', 'parsed',
                           'failed', 'outcome', 'best_set', 'in_best_set', 'extras_in_best_set']) + '\n')
        for r in rows:
            f.write('\t'.join(str(x) for x in (
                r['id'], r['proto'], r['gloss'], r['n_lg'], r['n'], r['n_parsed'], r['n_failed'],
                r['outcome'], r['best'], r['overlap'], r['extras'])) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('sets', nargs='?', help='a *.sets.xml (default: the newest in runs/)')
    ap.add_argument('-o', '--out', help='write the report here, and the per-record table to <out>.records.tsv')
    args = ap.parse_args()

    path = args.sets
    if not path:
        found = sorted(glob.glob(os.path.join(HERE, 'runs', '*.sets.xml')), key=os.path.getmtime)
        if not found:
            sys.exit('no runs/*.sets.xml: make a run first, or name a sets file')
        path = found[-1]
    path = os.path.abspath(path)

    languages, sets, isolates, failures = read_run(path)
    alex, of, labels, empty = read_alex(languages, read_blocks())
    fate, rows, purity, pairs = compare(alex, of, labels, sets, isolates, failures)
    text = report(path, languages, alex, labels, empty, sets, isolates, failures, fate, rows, purity, pairs)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            f.write(text)
        stem = re.sub(r'\.md$', '', args.out)
        write_records(stem + '.records.tsv', rows)
        print(f'wrote {args.out} and {stem}.records.tsv')
    else:
        print(text)


if __name__ == '__main__':
    main()
