# PROTOTYPE (2026-11-29, not in src/): the matching pass with a policy for matches that go through a word of a longer input gloss.
# It was run by pasting this over mel.compile_associated_mels in a scratch copy of src/ and setting MATCHMODE:
#     ''  every match (the engine as it is)      A   drop tier 3 and 4 (words of the input gloss)
#     B   tier 3/4 only for a gloss with no tier 1/2 match (fallback)      C<N>  tier 3/4 only from input segments of at most N words (C3, C2)
# Tiers: 1 both whole, 2 input whole / MEL gloss a longer phrase, 3 word of a longer input / whole MEL gloss, 4 both fragments.
# See gloss-match-analysis/report.md and section 4.11 of TGTM-mel-comparison.md.
def _typed_tokens(gloss):
    """{lowercased candidate: 'whole' | 'word'}: the raw gloss, the segment tokens and phrasal verbs are whole; single words of a longer phrase are words"""
    phrases = set(normalize_gloss_phrases(gloss))
    seglen = {}
    for ph in phrases:
        base = split_pos(ph.lower())[0]
        n = len(base.split())
        for w in base.split():
            seglen[w] = min(seglen.get(w, 99), n)
    out = {gloss.lower(): 'whole'}
    for t in normalize_gloss(gloss):
        k = 'whole' if (t in phrases or ' ' in t) else 'word'
        if out.get(t.lower()) != 'whole':
            out[t.lower()] = k
    _SEGLEN[gloss] = seglen
    return out
_SEGLEN = {}

def compile_associated_mels(mels, glosses):
    import os
    mode = os.environ.get('MATCHMODE', '')
    if mels is None:
        return None
    association = collections.defaultdict(lambda: collections.defaultdict(set))
    norm_to_glosses = collections.defaultdict(list)
    for gloss in glosses:
        for lc, ty in _typed_tokens(gloss).items():
            base, code = split_pos(lc)
            norm_to_glosses[base].append((code, gloss, ty))
    cand = collections.defaultdict(list)       # gloss -> [(tier, mel, mel gloss)]
    for mel in mels:
        for mel_gloss in mel.glosses:
            association[mel_gloss][mel].add(mel_gloss)
            for lc, mty in _typed_tokens(mel_gloss).items():
                base, code = split_pos(lc)
                for gcode, gloss, ity in norm_to_glosses.get(base, ()):
                    if _pos.compatible(code, gcode):
                        tier = 1 if (ity == 'whole' and mty == 'whole') else 2 if ity == 'whole' else 3 if mty == 'whole' else 4
                        if tier > 2 and mode.startswith('C') and _SEGLEN.get(gloss, {}).get(base, 99) > int(mode[1:]): continue    # a word of a long gloss
                        cand[gloss].append((tier, mel, mel_gloss))
    for gloss, lst in cand.items():
        best = min(t for t, _, _ in lst)
        for tier, mel, mg in lst:
            if mode == 'A' and tier > 2: continue                 # no matches through a word of the input gloss
            if mode == 'B' and tier > 2 and best <= 2: continue   # words of the input gloss only when nothing else matches
            association[gloss][mel].add(mg)
    return association

