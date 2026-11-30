# -*- coding: utf-8 -*-
"""How the TGTM input glosses match the MEL (read-only; new engine with POS codes).  Writes report.md and TSVs next to this script.
Run: ~/miniconda3/envs/main/bin/python docs/tgtm-proposals/gloss-match-analysis/analyze.py"""
import sys, os, re, collections, unicodedata, statistics
import xml.etree.ElementTree as ET
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, REPO + '/src')
import read, mel, pos
# Data directory holding TGTM/, TGTM94SETS/ ...: set RE_TAMANGISH_FILES, else a sibling of the repo.
R = os.path.join(os.environ.get('RE_TAMANGISH_FILES', os.path.join(REPO, '..', 'RE-Tamangish-Files')), 'TGTM') + '/'
LGS = 'gha mar pra ris sahu syang tag tuk'.split()
MELS = {'conservative': REPO + '/docs/tgtm-proposals/TGTM.conservative.mel.xml', 'broad': REPO + '/docs/tgtm-proposals/TGTM.broad.mel.xml'}
XL = '{http://www.w3.org/XML/1998/namespace}lang'

# ---- input: forms (language, id, gloss, ps) ---------------------------------------------------------------------------------------------
forms = []
for lg in LGS:
    f = R + f'TGTM.{lg}.data.xml'
    L = read.read_lexicon(f)
    ps = {e.attrib.get('id'): (e.findtext('ps') or '').strip() for e in ET.parse(f).getroot().iter('entry')}
    for x in L.forms:
        if x.gloss: forms.append((lg, x.id, x.gloss, ps.get(x.id, '')))
FORMS_BY_GLOSS = collections.defaultdict(list)
for lg, i, g, p in forms: FORMS_BY_GLOSS[g].append((lg, i, p))
GLOSSES = sorted(FORMS_BY_GLOSS)

def typed(gloss):
    """[(token lowercased, type)]: raw (the whole gloss), phrase (a segment), phrasal (a phrasal verb), word (one word of a longer phrase)"""
    phrases = set(mel.normalize_gloss_phrases(gloss))
    out = [(gloss.lower(), 'raw')]
    for t in mel.normalize_gloss(gloss):
        k = 'phrase' if t in phrases else 'phrasal' if ' ' in t else 'word'
        out.append((t.lower(), k))
    return out
WHOLE = {'raw', 'phrase', 'phrasal'}
def tier(a, b):          # a = the input token's type, b = the MEL token's type
    if a in WHOLE and b in WHOLE: return 1
    if a in WHOLE: return 2                 # the MEL gloss is a longer phrase that contains the input gloss as a word
    if b in WHOLE: return 3                 # the input gloss is a longer phrase that contains the MEL gloss as a word
    return 4                                # both are fragments

# ---- ps -> code (simulation only) ---------------------------------------------------------------------------------------------------
PSMAP = {'n': 'n', 'v': 'v', 'adj': 'adj', 'adv': 'adv', 'pron': 'pron', 'v itr': 'vi', 'v tr': 'vt', 'v tr &amp; itr': 'v', 'v tr et itr': 'v', 'v tr/itr': 'v', 'v tr & itr': 'v',
         'vb': 'v', 'prep': 'prep'}
def ps_code(p): return PSMAP.get(p.strip().lower())

out = []
P = lambda *a: out.append(' '.join(str(x) for x in a))
def tsv(name, header, rows):
    with open(HERE + '/' + name, 'w', encoding='utf-8') as f:
        f.write('\t'.join(header) + '\n')
        for r in rows: f.write('\t'.join(str(x) for x in r) + '\n')

P('# How the TGTM input glosses match the MEL (2026-11-29)\n')
P('New engine (POS codes), strict. Input = the glosses the engine uses (`ngl`, else `gl`) of the 8 TGTM lexicons: **%s forms, %s distinct glosses**. MELs: the proposed `conservative` and `broad`. Read-only; the numbers come from `analyze.py`.\n' % ('{:,}'.format(len(forms)), '{:,}'.format(len(GLOSSES))))
P('**How a match is classified.** A gloss and a MEL gloss each yield *tokens*: the raw gloss, whole phrases (one per segment), phrasal verbs, and single *words* taken out of longer phrases. They match when a token of each has the same base and compatible POS codes. **Tier 1**: both sides whole (raw, phrase, phrasal verb). **Tier 2**: the input gloss is whole and the MEL gloss is a longer phrase containing it as a word (input `eat`, MEL gloss `eat food`). **Tier 3**: the input gloss is a longer phrase and a word of it matches a whole MEL gloss (input `large tree leech`, MEL gloss `tree`). **Tier 4**: both are fragments. Tier 1 is what a MEL author means; tier 2 is usually harmless; tiers 3 and 4 are the engine being generous.\n')

TYPED = {g: typed(g) for g in GLOSSES}
summary = {}
for name, path in MELS.items():
    mels = read.read_mel_file(path)
    meta = {}
    for m in ET.parse(path).getroot():
        meta[m.get('id')] = {g.text.strip(): (g.get('source') or 'core', g.get('layer') or '', g.get(XL) or '') for g in m.findall('gl') if g.text and g.text.strip()}
    idx = collections.defaultdict(list)                 # base -> [(mel id, mel gloss, type, code)]
    for m in mels:
        for mg in m.glosses:
            for tok, ty in typed(mg):
                b, c = pos.split_token(tok)
                idx[b].append((m.id, mg, ty, c))
    # per gloss: {mel id: best tier}, plus details
    best = {}; used = set(); pairs_by_frag = collections.Counter(); mels_by_frag = collections.defaultdict(set); code_pairs = 0
    for g in GLOSSES:
        d = {}
        for tok, ty in TYPED[g]:
            b, c = pos.split_token(tok)
            for mid, mg, mty, mc in idx.get(b, ()):
                if not pos.compatible(c, mc): continue
                t = tier(ty, mty)
                if mid not in d or t < d[mid][0]: d[mid] = (t, mg, b)
                used.add((mid, mg))
                if t > 2: pairs_by_frag[b] += 1; mels_by_frag[b].add(mid)
        best[g] = d
    nform = lambda gs: sum(len(FORMS_BY_GLOSS[g]) for g in gs)
    matched = [g for g in GLOSSES if best[g]]; unmatched = [g for g in GLOSSES if not best[g]]
    P('## %s MEL\n' % name)
    P('**Coverage.** %s of %s distinct glosses match at least one MEL (%.1f%%); %s of %s forms (%.1f%%). Unmatched: %s glosses, %s forms.\n' % (
        '{:,}'.format(len(matched)), '{:,}'.format(len(GLOSSES)), 100 * len(matched) / len(GLOSSES), '{:,}'.format(nform(matched)), '{:,}'.format(len(forms)), 100 * nform(matched) / len(forms),
        '{:,}'.format(len(unmatched)), '{:,}'.format(nform(unmatched))))
    # strength
    cls = collections.Counter(); clsf = collections.Counter()
    NAMES = ['a MEL by whole-phrase match (tier 1)', 'no tier 1, but a MEL gloss that contains it as a word (tier 2)', 'only through a word of the input gloss (tier 3 or 4)']
    for g in matched:
        bt = min(v[0] for v in best[g].values())
        k = NAMES[0] if bt == 1 else NAMES[1] if bt == 2 else NAMES[2]
        cls[k] += 1; clsf[k] += len(FORMS_BY_GLOSS[g])
    P('**How strong is the best match of each gloss?**\n')
    P('| best match | glosses | forms |\n|---|---:|---:|')
    for k in NAMES: P('| %s | %s | %s |' % (k, '{:,}'.format(cls[k]), '{:,}'.format(clsf[k])))
    P('')
    # ambiguity by tier
    n1 = [sum(1 for v in best[g].values() if v[0] == 1) for g in matched]; nall = [len(best[g]) for g in matched]
    def bins(xs, edges=((0, 0), (1, 1), (2, 3), (4, 9), (10, 10**6))): return [sum(1 for x in xs if lo <= x <= hi) for lo, hi in edges]
    P('**MELs per gloss** (glosses, not forms):\n')
    P('| MELs | 0 | 1 | 2–3 | 4–9 | 10+ | mean / median / max |\n|---|---:|---:|---:|---:|---:|---|')
    P('| by whole-phrase match (tier 1) | ' + ' | '.join('{:,}'.format(x) for x in bins(n1)) + ' | %.1f / %d / %d |' % (statistics.mean(n1), statistics.median(n1), max(n1)))
    P('| all matches | ' + ' | '.join('{:,}'.format(x) for x in bins(nall)) + ' | %.1f / %d / %d |' % (statistics.mean(nall), statistics.median(nall), max(nall)))
    P('\nSo of the matches a gloss has, about %.0f%% are fragment matches on average (all matches %.1f per gloss, whole-phrase %.1f).\n' % (100 * (1 - sum(n1) / sum(nall)), statistics.mean(nall), statistics.mean(n1)))
    # widest glosses
    wide = sorted(matched, key=lambda g: -len(best[g]))[:12]
    P('**The glosses with the most MELs** (all matches / whole-phrase):\n')
    P('| gloss | forms | MELs | tier 1 |\n|---|---:|---:|---:|')
    for g in wide: P('| `%s` | %d | %d | %d |' % (g.replace('|', '/').replace('\n', ' ')[:70], len(FORMS_BY_GLOSS[g]), len(best[g]), sum(1 for v in best[g].values() if v[0] == 1)))
    P('')
    # hubs
    hubs = sorted(pairs_by_frag, key=lambda b: -len(mels_by_frag[b]))[:25]
    P('**Fragment hubs**: the words that connect the most MELs through tier 3 and 4 matches (a word of a longer input gloss matching a MEL gloss):\n')
    P('| word | MELs reached | (gloss, MEL) pairs |\n|---|---:|---:|')
    for b in hubs[:15]: P('| `%s` | %d | %d |' % (b, len(mels_by_frag[b]), pairs_by_frag[b]))
    P('')
    tsv('fragment-hubs-%s.tsv' % name, ['word', 'mels_reached', 'fragment_pairs'], [(b, len(mels_by_frag[b]), pairs_by_frag[b]) for b in sorted(pairs_by_frag, key=lambda b: -len(mels_by_frag[b]))])
    tsv('per-gloss-%s.tsv' % name, ['gloss', 'forms', 'mels_all', 'mels_tier1', 'best_tier', 'mel_ids_tier1'],
        [(g.replace('\t', ' ').replace('\n', ' '), len(FORMS_BY_GLOSS[g]), len(best[g]), sum(1 for v in best[g].values() if v[0] == 1), min([v[0] for v in best[g].values()] or [0]),
          ','.join(sorted(m for m, v in best[g].items() if v[0] == 1)[:8])) for g in GLOSSES])
    # unmatched
    def utype(g):
        if re.search(r'[一-鿿]', g): return 'contains Chinese characters'
        if re.fullmatch(r'[\W\d_]*', g): return 'no letters'
        w = g.split()
        if len(w) >= 6: return 'long description (6+ words)'
        if re.search(r'\b(imperative|plural|particle|suffix|prefix|marker|affix|verbal|adverbializer|optative|auxiliary|classifier|measure|demonstrative|negative)\b', g, re.I): return 'grammatical gloss'
        if re.search(r'^\W*(\d|[12]sg|[123](sg|pl|du))', g): return 'person / number gloss'
        return 'other'
    uc = collections.Counter(); ex = collections.defaultdict(list)
    for g in unmatched:
        k = utype(g); uc[k] += len(FORMS_BY_GLOSS[g]); ex[k].append(g)
    P('**Unmatched glosses** (%d; by kind, forms): ' % len(unmatched) + '; '.join('%s %d' % (k, n) for k, n in uc.most_common()) + '\n')
    for k, _ in uc.most_common(4): P('- %s, e.g. %s' % (k, ', '.join('`%s`' % x.replace('\n', ' ')[:50] for x in ex[k][:6])))
    P('')
    tsv('unmatched-%s.tsv' % name, ['gloss', 'forms', 'kind', 'languages'], [(g.replace('\t', ' ').replace('\n', ' '), len(FORMS_BY_GLOSS[g]), utype(g), ' '.join(sorted({l for l, _, _ in FORMS_BY_GLOSS[g]}))) for g in unmatched])
    # unused MEL glosses
    allg = [(i, g) for i, d in meta.items() for g in d]
    unused = [(i, g) for i, g in allg if (i, g) not in used]
    byl = collections.Counter((meta[i][g][0], meta[i][g][1]) for i, g in unused); tot = collections.Counter((meta[i][g][0], meta[i][g][1]) for i, g in allg)
    P('**MEL glosses that match no input gloss:** %s of %s (%.1f%%). By layer: ' % ('{:,}'.format(len(unused)), '{:,}'.format(len(allg)), 100 * len(unused) / len(allg)) + '; '.join('%s/%s %d of %d' % (k[0], k[1] or '-', byl[k], tot[k]) for k in sorted(tot, key=lambda k: -tot[k])) + '\n')
    tsv('unused-mel-glosses-%s.tsv' % name, ['mel', 'gloss', 'source', 'layer'], [(i, g, meta[i][g][0], meta[i][g][1]) for i, g in unused])
    # POS
    codes = collections.Counter()
    for m in mels:
        for mg in m.glosses:
            for c in {pos.split_token(t)[1] for t in mel.normalize_gloss_phrases(mg)}:
                if c: codes[c] += 1
    P('**POS codes in this MEL:** %s MEL glosses carry a code (%s).\n' % ('{:,}'.format(sum(codes.values())), ', '.join('%s %d' % x for x in codes.most_common())))
    # simulation: input code from <ps> on the whole-phrase tokens of a form's gloss
    lost_pairs = lost_forms = zero_forms = tested = pairs_total = 0
    for g in GLOSSES:
        for lg, i, p in FORMS_BY_GLOSS[g]:
            c0 = ps_code(p)
            if not c0 or not best[g]: continue
            tested += 1
            mset = set()
            for tok, ty in TYPED[g]:
                b, c = pos.split_token(tok)
                use = c0 if (ty in ('phrase',) and c is None) else c            # only whole phrases take the entry's code
                for mid, mg, mty, mc in idx.get(b, ()):
                    if pos.compatible(use, mc): mset.add(mid)
            pairs_total += len(best[g]); lost = len(best[g]) - len(mset)
            lost_pairs += lost; lost_forms += bool(lost); zero_forms += not mset
    P('**What a code on the input would do** (simulation, not implemented): the `<ps>` of each lexicon entry mapped to a code (n, v, vi, vt, adj, adv, pron; entries with several or other values stay unmarked) and given to the whole-phrase tokens of its gloss. Of %s forms with a usable `<ps>` that match a MEL now, **%s (%.1f%%) would lose at least one MEL**, %s (form, MEL) pairs of %s in all (%.1f%%), and %s would lose all of them.\n' % (
        '{:,}'.format(tested), '{:,}'.format(lost_forms), 100 * lost_forms / max(tested, 1), '{:,}'.format(lost_pairs), '{:,}'.format(pairs_total), 100 * lost_pairs / max(pairs_total, 1), '{:,}'.format(zero_forms)))
    # ---- the sets of a run: how do the members match the set's MEL? --------------------------------------------------------------------
    sp = os.environ.get('SETS_' + name.upper())
    if sp and os.path.exists(sp):
        tiers = collections.Counter(); nsets = 0; allwhole = 0; anyfrag = 0; halffrag = 0; nofrag_whole = 0; rows = []; fragonly = 0
        by_size = collections.defaultdict(lambda: [0, 0])
        for st in ET.parse(sp).getroot().iter('set'):
            mid = (st.findtext('melid') or '').strip()
            mem = [((r.findtext('gl') or '').strip(), r.findtext('lg') or '') for r in st.iter('rfx')]
            ts = []
            for g, lg in mem:
                v = best.get(g, {}).get(mid)
                ts.append(v[0] if v else 0)
            if not mid or not mem: continue
            nsets += 1
            for t in ts: tiers[t] += 1
            frag = sum(1 for t in ts if t >= 3)
            allwhole += frag == 0; anyfrag += frag > 0; halffrag += frag * 2 >= len(ts); fragonly += frag == len(ts)
            k = '2' if len(ts) == 2 else '3-4' if len(ts) <= 4 else '5+'
            by_size[k][0] += 1; by_size[k][1] += frag > 0
            if frag * 2 >= len(ts): rows.append((st.findtext('pfm'), mid, len(ts), frag, ' | '.join('%s[%s]' % (g[:40].replace('\n', ' '), t) for (g, lg), t in zip(mem, ts))))
        tot = sum(tiers.values())
        P('**The sets of the run** (strict, fuzzy on, `C2023-09-14-ed`; %s sets, %s members): each member is matched to the set\'s MEL by a whole-phrase match (tier 1) for **%.1f%%** of the members, by a MEL gloss that contains it as a word (tier 2) for **%.1f%%**, through a word of the input gloss (tier 3 or 4) for **%.1f%%**%s.\n' % (
            '{:,}'.format(nsets), '{:,}'.format(tot), 100 * tiers[1] / tot, 100 * tiers[2] / tot, 100 * (tiers[3] + tiers[4]) / tot, ('; %d members are not matched to it at all' % tiers[0]) if tiers[0] else ''))
        P('| sets in which … | sets | share |\n|---|---:|---:|')
        P('| no member matches only through a word of its input gloss (tiers 1–2 only) | %s | %.1f%% |' % ('{:,}'.format(allwhole), 100 * allwhole / nsets))
        P('| at least one member matches only through a word of its input gloss | %s | %.1f%% |' % ('{:,}'.format(anyfrag), 100 * anyfrag / nsets))
        P('| half or more of the members match only that way | %s | %.1f%% |' % ('{:,}'.format(halffrag), 100 * halffrag / nsets))
        P('| every member matches only that way | %s | %.1f%% |' % ('{:,}'.format(fragonly), 100 * fragonly / nsets))
        P('\nSets with such a member, by set size (members): ' + '; '.join('%s: %d of %d' % (k, v[1], v[0]) for k, v in sorted(by_size.items())) + '\n')
        tsv('sets-mostly-fragment-%s.tsv' % name, ['proto', 'mel', 'members', 'fragment_members', 'glosses[tier]'], rows)
    summary[name] = dict(matched=len(matched), unmatched=len(unmatched))
open(HERE + '/report.md', 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print('\n'.join(out))
