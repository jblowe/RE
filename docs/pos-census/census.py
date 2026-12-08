# -*- coding: utf-8 -*-
"""Census of part-of-speech cues in MEL glosses and lexicon glosses (step 1 of the POS-marking plan).  Read-only.

Writes census-parens.tsv (every parenthetical piece, by source) and census.md (the summary).
Run:  ~/miniconda3/envs/main/bin/python docs/pos-census/census.py
"""
import re, sys, os, glob, collections
from lxml import etree
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO + '/src')
import read
XL = '{http://www.w3.org/XML/1998/namespace}lang'
# Data directory holding TGTM/, TGTM94SETS/ ...: set RE_TAMANGISH_FILES, else a sibling of the repo.
TGTM = os.path.join(os.environ.get('RE_TAMANGISH_FILES', os.path.join(REPO, '..', 'RE-Tamangish-Files')), 'TGTM') + '/'

# the proposed taxonomy: spelling (dots, underscores, spaces removed, lowercased) -> code
ALIAS = {}
for code, spellings in {
    'v':    'to v vb verb',
    'vt':   'tr trans vt vtr vtrans transitive',
    'vi':   'itr intr vi vitr vintr intrans intransitive',
    'n':    'n noun',
    'adj':  'adj adjective',
    'adv':  'adv adverb',
    'prep': 'prep preposition',
    'pron': 'pron pronoun',
}.items():
    for s in spellings.split(): ALIAS[s] = code
STATIVE = {'be', 'tobe', 'être', 'etre'}                    # '(be, to_)': support verb inside the parenthesis

def key(piece): return re.sub(r'[\s._]+', '', piece.lower())

def brackets(t):
    """balanced (...), [...], <...> pieces of a gloss -> [(open char, content)]; unbalanced openers are ignored"""
    out, stack = [], []
    for i, ch in enumerate(t):
        if ch in '([<': stack.append((ch, i))
        elif ch in ')]>' and stack:
            o, j = stack.pop()
            if {'(': ')', '[': ']', '<': '>'}[o] == ch and not stack: out.append((o, t[j + 1:i]))
            elif {'(': ')', '[': ']', '<': '>'}[o] != ch: stack.clear()
    return out

def sources():
    mels, lex = [], []
    for f in sorted(glob.glob(REPO + '/projects/*/*.mel.xml')): mels.append((os.path.basename(os.path.dirname(f)) + '/' + os.path.basename(f), f))
    for t in ('hand', 'hand-extended-v4', 'broad', 'conservative'):
        p = TGTM + 'TGTM.%s.mel.xml' % t
        if os.path.exists(p): mels.append(('TGTM/TGTM.%s.mel.xml' % t, p))
    for f in sorted(glob.glob(REPO + '/projects/*/*.data.xml')): lex.append((os.path.basename(os.path.dirname(f)), f))
    for f in sorted(glob.glob(TGTM + 'TGTM.*.data.xml')): lex.append(('TGTM', f))
    return mels, lex

def load():
    mels, lex = sources()
    M = []      # (source, project, gloss, lang)
    for name, f in mels:
        try: root = etree.parse(f).getroot()
        except Exception as e: print('skip', name, e); continue
        for g in root.iter('gl'):
            if g.text and g.text.strip(): M.append((name, name.split('/')[0], g.text.strip(), g.get(XL) or ''))
    Lx = []
    for proj, f in lex:
        try: L = read.read_lexicon(f)
        except Exception as e: print('skip', f, str(e)[:60]); continue
        for x in L.forms:
            if x.gloss: Lx.append((os.path.basename(f), proj, x.gloss.strip(), ''))
    return M, Lx

def analyse(rows):
    """rows: (source, project, gloss, lang).  Returns counters keyed by (project, kind) etc."""
    pieces = collections.Counter()           # (project, bracket, piece-as-written) -> n
    examples = {}
    cues = collections.Counter()
    conflicts = []
    for src, proj, g, lang in rows:
        cues[(proj, 'glosses')] += 1
        bs = brackets(g)
        codes = []
        for o, c in bs:
            if o != '(':
                pieces[(proj, o, c.strip().lower())] += 1; examples.setdefault((o, c.strip().lower()), g); continue
            for p in re.split(r'[;,]', c):
                p = p.strip()
                if not p: continue
                pieces[(proj, '(', p.lower())] += 1; examples.setdefault(('(', p.lower()), g)
                if key(p) in ALIAS: codes.append(ALIAS[key(p)])
        bare = re.sub(r'\([^()]*\)|\[[^\]]*\]|<[^>]*>', '', g).strip()
        lead_to = bool(re.match(r'^\*?to\s+\S', bare, re.I))
        lead_be = bool(re.match(r'^\*?(to\s+)?be\s+\S', bare, re.I))
        tail = re.search(r',\s*(to\s+be|to|be|become|get|make|être|avoir)\s*[.)]*\s*$', bare, re.I)
        if lead_to: cues[(proj, 'leading "to X"')] += 1
        if lead_be: cues[(proj, 'leading "be X" / "to be X"')] += 1
        if tail: cues[(proj, 'trailing ", %s"' % tail.group(1).lower())] += 1
        if codes: cues[(proj, 'parenthetical POS marker')] += 1
        if len(set(codes)) > 1: conflicts.append(('two different codes in parentheses', g, proj))
        if codes and lead_to and 'v' not in codes and 'vt' not in codes and 'vi' not in codes: conflicts.append(('"to X" but a non-verb marker', g, proj))
        if codes and lead_be and not lead_to and set(codes) - {'adj'}: conflicts.append(('"be X" with a marker other than adj', g, proj))
        if re.search(r'\(to\)', g, re.I): conflicts.append(('"(to)" marker: verb marker or preposition?', g, proj))
        if lead_be and re.match(r'^\*?(to\s+)?be\s+(a|an|the)\s', bare, re.I): conflicts.append(('"be a/an/the X": noun phrase, left unmarked', g, proj))
    return pieces, examples, cues, conflicts

def ps_values():
    """the <ps> values of the lexicon entries (the engine does not read them)"""
    c = collections.Counter()
    for proj, f in sources()[1]:
        try: t = open(f, encoding='utf8').read()
        except Exception: continue
        for v in re.findall(r'<ps>([^<]*)</ps>', t): c[(proj, v.strip())] += 1
    return c

def main():
    M, Lx = load()
    out = []
    P = lambda *a: out.append(' '.join(str(x) for x in a))
    P('# Census of part-of-speech cues (step 1, 2026-11-29)\n')
    P('Generated by `census.py`; read-only. `gl` = the gloss the engine reads. "Recognised" means a spelling the *proposed* taxonomy would map to a code (v, vt, vi, n, adj, adv, prep, pron); see `ALIAS` in the script.\n')
    allres = {}
    for label, rows in (('MEL glosses', M), ('Lexicon glosses', Lx)):
        pieces, examples, cues, conflicts = analyse(rows)
        allres[label] = (pieces, examples, cues, conflicts, rows)
    # A. corpus
    P('## A. What was scanned\n')
    P('| kind | project / MEL file group | glosses |\n|---|---|---:|')
    for label in allres:
        c = collections.Counter(r[1] for r in allres[label][4])
        for proj, n in sorted(c.items()): P('|', label, '|', proj, '|', '{:,}'.format(n), '|')
    P('\n(MEL glosses are counted per file, so a gloss in several MEL files of one project is counted several times. TGTM MEL files: legacy `hand`, `hand-extended-v4`, and the proposed `broad` and `conservative`.)\n')
    # B. cues
    P('## B. Cues, by project\n')
    for label in allres:
        cues = allres[label][2]
        kinds = sorted({k for (_, k) in cues if k != 'glosses'})
        P('### %s\n' % label)
        projs = sorted({p for (p, _) in cues})
        P('| cue | ' + ' | '.join(projs) + ' |'); P('|---|' + '---:|' * len(projs))
        P('| (all glosses) | ' + ' | '.join('{:,}'.format(cues[(p, 'glosses')]) for p in projs) + ' |')
        for k in kinds: P('|', k, '| ' + ' | '.join('{:,}'.format(cues[(p, k)]) if cues[(p, k)] else '' for p in projs) + ' |')
        P('')
    # C. parenthetical pieces
    P('## C. Parenthetical pieces\n')
    tsv = open(HERE + '/census-parens.tsv', 'w', encoding='utf-8'); tsv.write('kind\tbracket\tpiece\trecognised_code\tcount\tprojects\texample_gloss\n')
    for label in allres:
        pieces, examples, cues, conflicts, rows = allres[label]
        tot = collections.Counter(); projs = collections.defaultdict(collections.Counter)
        for (proj, o, p), n in pieces.items(): tot[(o, p)] += n; projs[(o, p)][proj] += n
        rec = collections.defaultdict(collections.Counter); unrec_short = []; longs = 0; longn = 0
        for (o, p), n in tot.items():
            code = ALIAS.get(key(p)) if o == '(' else None
            if o == '(' and key(p) in STATIVE: code = 'be*'
            tsv.write('%s\t%s\t%s\t%s\t%d\t%s\t%s\n' % (label, o, p, code or '', n, ' '.join('%s:%d' % x for x in projs[(o, p)].most_common()), examples[(o, p)].replace('\t', ' ')))
            if code: rec[code][p] += n
            elif o == '(' and len(key(p)) <= 7 and re.fullmatch(r"[a-zà-ÿ]+", key(p)): unrec_short.append((n, p))
            else: longs += 1; longn += n
        P('### %s\n' % label)
        P('**Recognised POS spellings** (parenthetical), by code (count per spelling as written):\n')
        for code in ('v', 'vt', 'vi', 'n', 'adj', 'adv', 'prep', 'pron', 'be*'):
            if rec[code]: P('- `%s` (%s): ' % (code, '{:,}'.format(sum(rec[code].values()))) + ', '.join('`%s` %d' % (p, n) for p, n in rec[code].most_common()))
        P('')
        P('**Short unrecognised parentheticals** (abbreviation-like: letters only, at most 7): candidates to add to the taxonomy or to leave as qualifiers.\n')
        unrec_short.sort(reverse=True)
        P('| piece | count | example gloss |\n|---|---:|---|')
        for n, p in unrec_short[:45]: P('| `%s` | %d | %s |' % (p, n, examples[('(', p)].replace('|', '/')))
        P('\n(%d further short pieces in the TSV.)  Longer pieces and brackets: %d distinct, %d occurrences; they remain qualifiers.\n' % (max(0, len(unrec_short) - 45), longs, longn))
        pb = collections.Counter()
        for (proj, o, p), n in pieces.items():
            if o in '[<': pb[(o, p)] += n
        if pb: P('Square / angle brackets (always dropped): ' + ', '.join('`%s%s%s` %d' % (o, p, {'[': ']', '<': '>'}[o], n) for (o, p), n in pb.most_common(12)) + '\n')
    # D. conflicts / risks
    P('## D. Conflicts and risks for the new rules\n')
    for label in allres:
        conflicts = allres[label][3]
        c = collections.Counter(k for k, _, _ in conflicts)
        P('### %s\n' % label)
        if not c: P('none\n'); continue
        for k, n in c.most_common():
            ex = []
            for kk, g, proj in conflicts:
                if kk == k and g not in ex: ex.append(g)
                if len(ex) >= 6: break
            P('- **%s**: %d.  e.g. %s' % (k, n, '; '.join('`%s`' % e for e in ex)))
        P('')
    # E. lexware ps
    P('## E. The lexicons\' `<ps>` field (not read by the engine)\n')
    ps = ps_values(); tot = collections.Counter(); byproj = collections.defaultdict(collections.Counter)
    for (proj, v), n in ps.items(): tot[v] += n; byproj[v][proj] += n
    P('| `ps` | count | projects |\n|---|---:|---|')
    for v, n in tot.most_common(40): P('| `%s` | %d | %s |' % (v, n, ', '.join('%s %d' % x for x in byproj[v].most_common(4))))
    open(HERE + '/census.md', 'w', encoding='utf-8').write('\n'.join(out) + '\n')
    tsv.close()
    print('\n'.join(out)[:6000])

main()
