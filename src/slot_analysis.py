"""
slot_analysis.py — analyse input-lexicon forms by ToC slot.

For each language, parses every lexicon form using RE's existing tokenizer
and builds a three-part report:
  1. Slot/phoneme frequency table (text-consuming correspondences only;
     null/epenthetic correspondences are silently dropped; all parses counted)
  2. Structural type frequency table (slot-letter sequences, e.g. T/I/R)
  3. No-parse forms

Fuzzy substitution is applied to forms before tokenizing when a fuzzy_map
is supplied, so languages with numeric tone marks (mar, syang, tang) parse
correctly against a ToC that uses ¹²³⁴/X tone correspondences.
"""

import collections
import datetime
import itertools
import re as _re
import unicodedata
import xml.etree.ElementTree as ET

import RE
import read as re_read

# Canonical display order for slots
SLOT_ORDER = ['T', 'O', 'I', 'L', 'G', 'R', 'V', 'F']
_SLOT_RANK = {s: i for i, s in enumerate(SLOT_ORDER)}

_NULL_SEGS = frozenset(['∅', '', None])

# Maximum structural-type patterns shown per language in the report
MAX_STRUCT_TYPES = 20


class FakeStats:
    def add_debug_note(self, *a):
        pass


# ── Helpers ───────────────────────────────────────────────────────────────────

def _non_null_segs(accessor_result):
    """Segments that actually consume characters from the input form."""
    return [s for s in accessor_result if s not in _NULL_SEGS]


def _infer_slot(corr, next_consuming_slot):
    """
    Resolve ambiguous slot assignment for multi-slot correspondences (e.g. R/V).
    next_consuming_slot is the slot of the next text-consuming correspondence,
    or None if there is none.
    """
    stypes = corr.syllable_types
    if len(stypes) == 1:
        return stypes[0]
    # R/V: if followed by an F-slot correspondence it was V; otherwise R
    if set(stypes) == {'R', 'V'}:
        return 'V' if next_consuming_slot == 'F' else 'R'
    return stypes[0]


def _process_parse(form_nfd, parse, accessor):
    """
    Walk form_nfd left-to-right, returning a tuple of (slot, phoneme) for
    every correspondence that consumed at least one character.
    Null/epenthetic correspondences (those whose accessor values are all in
    _NULL_SEGS, or whose non-null segs don't match the remaining text) are
    skipped silently.
    """
    result = []
    pos = 0
    n = len(parse)

    for i, c in enumerate(parse):
        if not c.id:
            continue  # initial marker

        segs = sorted(_non_null_segs(accessor(c)), key=len, reverse=True)
        if not segs:
            continue  # correspondence is null for this language

        matched = None
        for seg in segs:
            end = pos + len(seg)
            if end <= len(form_nfd) and form_nfd[pos:end] == seg:
                matched = seg
                break
        if not matched:
            continue  # fired as epenthesis / null alternative

        # Infer slot: look ahead for the next text-consuming correspondence
        next_slot = None
        for j in range(i + 1, n):
            nxt = parse[j]
            if not nxt.id:
                continue
            if _non_null_segs(accessor(nxt)):
                next_slot = nxt.syllable_types[0] if nxt.syllable_types else None
                break

        slot = _infer_slot(c, next_slot)
        result.append((slot, matched))
        pos += len(matched)

    return tuple(result)


def _read_forms(lex_path):
    """Return list of (nfd_form, original_form, gloss) from a lexicon XML."""
    tree = ET.parse(lex_path)
    out = []
    for entry in tree.getroot().findall('entry'):
        hw = entry.find('hw')
        gl = entry.find('gl')
        if hw is not None and hw.text:
            orig = hw.text.strip()
            nfd = unicodedata.normalize('NFD', orig)
            gloss = (gl.text or '').strip() if gl is not None else ''
            out.append((nfd, orig, gloss))
    return out


def _build_lang_fuzzy(fuzzy_map, lang):
    """Extract the per-language sub-map from a full fuzzy_map, keyed by from-string."""
    return {from_str: to_str
            for (dialect, from_str), to_str in fuzzy_map.items()
            if dialect == lang}


def _build_seg_slots(params, lang):
    """Map each non-null segment for `lang` to the set of slots it fills."""
    seg_slots = collections.defaultdict(set)
    for c in params.table.correspondences:
        try:
            vals = c.daughter_forms.get(lang, [])
        except AttributeError:
            continue
        for seg in vals:
            if seg not in _NULL_SEGS:
                for slot in c.syllable_types:
                    seg_slots[seg].add(slot)
    return dict(seg_slots)


def _build_known_segs(params, lang):
    """All non-null segments in the ToC for `lang`, across ALL slots.

    Unlike _build_seg_slots (which only keeps correspondences in SLOT_ORDER),
    this includes every correspondence — e.g. syll=A (accent/stress) rows —
    so that characters like ˈ are correctly recognised as known.
    """
    known = set()
    for c in params.table.correspondences:
        try:
            vals = c.daughter_forms.get(lang, [])
        except AttributeError:
            continue
        for seg in vals:
            if seg not in _NULL_SEGS:
                known.add(seg)
    return known


def _find_unknown_spans(form_nfd, known_segs):
    """
    Walk form_nfd, consuming known segments greedily (longest-match first).
    Returns list of (text, is_unknown) tuples; adjacent same-kind spans are merged.
    Unknown spans extend to include following combining characters.
    """
    segs_sorted = sorted(known_segs, key=len, reverse=True)
    spans = []

    def _add(text, unknown):
        # Merge adjacent unknown spans (for bold display), but keep known spans
        # separate so _struct_pattern can look up each segment's slot(s).
        if unknown and spans and spans[-1][1]:
            spans[-1] = (spans[-1][0] + text, True)
        else:
            spans.append((text, unknown))

    pos = 0
    while pos < len(form_nfd):
        matched = None
        for seg in segs_sorted:
            end = pos + len(seg)
            if form_nfd[pos:end] == seg:
                matched = seg
                break
        if matched:
            _add(matched, False)
            pos += len(matched)
        else:
            cluster = form_nfd[pos]
            pos += 1
            while pos < len(form_nfd) and unicodedata.category(form_nfd[pos]).startswith('M'):
                cluster += form_nfd[pos]
                pos += 1
            _add(cluster, True)
    return spans


def _struct_pattern(spans, seg_slots):
    """
    Slot-pattern string for a no-parse form.
    Each span produces exactly one token: a bare letter if unambiguous (e.g. 'T'),
    parenthesised alternatives if not (e.g. '(R,V)'), or '?' if unknown.
    Tokens are concatenated: 'TOR', 'T(O,I)(R,V)I'.
    Only canonical slots (SLOT_ORDER) are used.
    """
    tokens = []
    for text, is_unknown in spans:
        if is_unknown:
            tokens.append('?')
        else:
            slots = seg_slots.get(text, set())
            if not slots:
                tokens.append('?')
            else:
                ordered = sorted(slots, key=lambda s: (_SLOT_RANK.get(s, len(SLOT_ORDER)), s))
                tokens.append(RE.pretty_join(ordered))
    return ''.join(tokens)


_PATTERN_TOKEN = _re.compile(r'\([^)]+\)|[A-Z?]')

def _context_failure(pattern, struct_type_counts):
    """True if pattern (no ?) concretizes to any known syllable type.

    'TO(R,V)' expands to 'TOR' and 'TOV'; if either is in struct_type_counts
    the structure is valid for this language and the failure is a context
    (next_map) constraint rather than a structural one.
    """
    if '?' in pattern:
        return False
    tokens = _PATTERN_TOKEN.findall(pattern)
    choices = [t[1:-1].split(',') if t.startswith('(') else [t] for t in tokens]
    return any(''.join(c) in struct_type_counts
               for c in itertools.product(*choices))


# ── Core analysis ─────────────────────────────────────────────────────────────

def analyze_language(params, lang, lex_path, next_map, blocked_map, fuzzy_map=None):
    """
    Analyze one language's lexicon against the loaded ToC.

    fuzzy_map: full project fuzzy mapping {(dialect, from_str): to_str}, or None.
    Returns dict with keys:
      lang, total, n_parsed, n_fallback, slot_counts, struct_type_counts, no_parses
    no_parses items: {orig, gloss, context, spans} where spans is [(text, is_unknown)].
    """
    accessor = lambda c: [v for v in c.daughter_forms.get(lang, []) if v is not None]
    tokenize = RE.make_tokenizer(params, accessor, next_map, blocked_map)
    lang_fuzzy = _build_lang_fuzzy(fuzzy_map, lang) if fuzzy_map else {}
    seg_slots  = _build_seg_slots(params, lang)   # SLOT_ORDER slots only (for counting)
    known_segs = _build_known_segs(params, lang)  # all slots (for known/unknown display)

    slot_counts = collections.defaultdict(collections.Counter)
    struct_type_counts = collections.Counter()
    no_parses = []
    n_parsed = 0
    n_fallback = 0
    stats = FakeStats()
    forms = _read_forms(lex_path)

    # Character inventory: NFC codepoints across all forms, flagged against ToC.
    # Use known_segs (all slots) so accent/stress correspondences count as known.
    # Normalise to NFC so precomposed forms match char_counts below.
    known_chars = {ch for seg in known_segs
                   for ch in unicodedata.normalize('NFC', seg)}
    char_counts = collections.Counter()
    for _, form_orig, _ in forms:
        for ch in unicodedata.normalize('NFC', form_orig):
            char_counts[ch] += 1

    def _apply_fuzzy(s):
        return RE.fuzzy_string(lang_fuzzy, s) if lang_fuzzy else s

    def _count_parse_set(form_text, raw_parses):
        processed = {_process_parse(form_text, p, accessor) for p in raw_parses}
        stmap = {}
        for pp in processed:
            st = tuple(sl for sl, _ in pp)
            if st not in stmap:
                stmap[st] = pp
        for st in stmap:
            struct_type_counts[''.join(st)] += 1
        seen = set()
        for pp in stmap.values():
            for slot, phoneme in pp:
                if (slot, phoneme) not in seen:
                    slot_counts[slot][phoneme] += 1
                    seen.add((slot, phoneme))

    for form_nfd, form_orig, gloss in forms:
        parse_form = _apply_fuzzy(form_nfd)
        raw_parses = tokenize(parse_form, stats)

        if raw_parses:
            n_parsed += 1
            _count_parse_set(parse_form, raw_parses)
            continue

        # Whitespace-split fallback
        orig_parts = form_nfd.split()
        if len(orig_parts) > 1:
            fuzz_parts = [_apply_fuzzy(p) for p in orig_parts]
            part_parses = [tokenize(fp, stats) for fp in fuzz_parts]
            if all(part_parses):
                n_fallback += 1
                for fp, pp in zip(fuzz_parts, part_parses):
                    _count_parse_set(fp, pp)
                continue
            for orig_p, fuzz_p, pp in zip(orig_parts, fuzz_parts, part_parses):
                if not pp:
                    spans = _find_unknown_spans(fuzz_p, known_segs)
                    no_parses.append({
                        'orig': unicodedata.normalize('NFC', orig_p),
                        'gloss': gloss,
                        'context': form_orig,
                        'spans': spans,
                        'pattern': _struct_pattern(spans, seg_slots),
                    })
            continue

        spans = _find_unknown_spans(parse_form, known_segs)
        no_parses.append({
            'orig': form_orig,
            'gloss': gloss,
            'context': '',
            'spans': spans,
            'pattern': _struct_pattern(spans, seg_slots),
        })

    for np in no_parses:
        pat = np.get('pattern', '')
        has_unknown = any(unk for _, unk in np['spans'])
        if has_unknown or not pat:
            np['label'] = ''
        elif _context_failure(pat, struct_type_counts):
            np['label'] = 'context'
        else:
            np['label'] = 'struct'

    char_inventory = []
    for ch in sorted(char_counts, key=ord):
        is_known = ch in known_chars  # both NFC
        is_combining = unicodedata.category(ch).startswith('M')
        try:
            name = unicodedata.name(ch)
        except ValueError:
            name = 'UNKNOWN'
        char_inventory.append({
            'char': ch,
            'count': char_counts[ch],
            'known': is_known,
            'combining': is_combining,
            'cp': f'U+{ord(ch):04X}',
            'name': name,
        })

    return {
        'lang': lang,
        'total': len(forms),
        'n_parsed': n_parsed,
        'n_fallback': n_fallback,
        'slot_counts': dict(slot_counts),
        'struct_type_counts': struct_type_counts,
        'no_parses': no_parses,
        'char_inventory': char_inventory,
    }


def analyze_project(corr_path, lang_lex_map, fuzzy_path=None):
    """
    Analyze all languages in a project.

    corr_path:    path to the correspondences.xml file
    lang_lex_map: {lang_code: lexicon_xml_path} in display order
    fuzzy_path:   optional path to a .fuz.xml file (applied before tokenizing)

    Returns list of per-language result dicts.
    """
    params = re_read.read_correspondence_file(corr_path, 'analysis', None, None)
    next_map, blocked_map = RE.next_correspondence_map(params)
    if fuzzy_path:
        from utils import nfd, nfc
        norm = nfd if params.syllable_canon.context_match_type == 'glyphs' else nfc
        fuzzy_map = re_read.read_fuzzy_file(fuzzy_path, norm)
    else:
        fuzzy_map = None
    return [
        analyze_language(params, lang, lex_path, next_map, blocked_map, fuzzy_map)
        for lang, lex_path in lang_lex_map.items()
    ]


# ── XML serialization ─────────────────────────────────────────────────────────

def to_xml(results, project='', toc='', fuzzy=''):
    """Serialize analysis results to an lxml Element tree (root: slot_analysis)."""
    import lxml.etree as LET

    root = LET.Element('slot_analysis')
    if project:
        root.set('project', project)
    if toc:
        root.set('toc', toc)
    if fuzzy:
        root.set('fuzzy', fuzzy)
    root.set('date', datetime.date.today().isoformat())

    for r in results:
        lang_el = LET.SubElement(root, 'language')
        lang_el.set('id', r['lang'])
        lang_el.set('total', str(r['total']))
        lang_el.set('parsed', str(r['n_parsed']))
        lang_el.set('fallback', str(r['n_fallback']))
        lang_el.set('no_parse', str(len(r['no_parses'])))

        chars_el = LET.SubElement(lang_el, 'characters')
        for ci in r.get('char_inventory', []):
            c_el = LET.SubElement(chars_el, 'char')
            c_el.set('text', ci['char'])
            c_el.set('count', str(ci['count']))
            c_el.set('known', 'true' if ci['known'] else 'false')
            if ci['combining']:
                c_el.set('combining', 'true')
            c_el.set('cp', ci['cp'])
            c_el.set('name', ci['name'])

        slots_el = LET.SubElement(lang_el, 'slots')
        all_slots = list(SLOT_ORDER) + sorted(
            s for s in r['slot_counts'] if s not in _SLOT_RANK)
        for slot in all_slots:
            if slot not in r['slot_counts']:
                continue
            slot_el = LET.SubElement(slots_el, 'slot')
            slot_el.set('id', slot)
            for ph, cnt in r['slot_counts'][slot].most_common():
                ph_el = LET.SubElement(slot_el, 'phoneme')
                ph_el.set('text', ph)
                ph_el.set('count', str(cnt))

        st_el = LET.SubElement(lang_el, 'syllable_types')
        for pattern, cnt in r['struct_type_counts'].most_common():
            t_el = LET.SubElement(st_el, 'type')
            t_el.set('pattern', pattern)
            t_el.set('count', str(cnt))

        np_el = LET.SubElement(lang_el, 'no_parses')
        for np in r['no_parses']:
            f_el = LET.SubElement(np_el, 'form')
            f_el.set('orig', np['orig'])
            f_el.set('gloss', np['gloss'])
            if np['context']:
                f_el.set('context', np['context'])
            if np.get('pattern'):
                f_el.set('pattern', np['pattern'])
            if np.get('label'):
                f_el.set('label', np['label'])
            for text, is_unknown in np['spans']:
                s_el = LET.SubElement(f_el, 'span')
                s_el.set('text', text)
                if is_unknown:
                    s_el.set('unknown', 'true')

    return root


def write_xml(results, out_path, project='', toc='', fuzzy=''):
    """Write analysis results as XML to out_path."""
    import lxml.etree as LET
    root = to_xml(results, project=project, toc=toc, fuzzy=fuzzy)
    tree = LET.ElementTree(root)
    LET.indent(tree, space='  ')
    tree.write(out_path, xml_declaration=True, encoding='UTF-8', pretty_print=True)


# ── Text report ───────────────────────────────────────────────────────────────

def format_text_report(results, project='', toc='', max_no_parse=40):
    lines = []
    hdr = 'Slot Analysis'
    if project:
        hdr += f'  |  project: {project}'
    if toc:
        hdr += f'  |  ToC: {toc}'
    lines.append(hdr)
    lines.append('=' * 72)

    for r in results:
        lang = r['lang']
        total = r['total']
        n_parsed = r['n_parsed']
        n_fallback = r['n_fallback']
        n_no = len(r['no_parses'])
        n_types = len(r['struct_type_counts'])
        lines.append(
            f'\nLANGUAGE: {lang}   '
            f'{total} forms  |  {n_parsed} parsed  |  '
            f'{n_fallback} fallback  |  '
            f'{n_no} no-parse  |  {n_types} syllable types'
        )
        lines.append('-' * 72)

        sc = r['slot_counts']
        any_slot = False
        all_slots = list(SLOT_ORDER) + sorted(s for s in sc if s not in _SLOT_RANK)
        for slot in all_slots:
            if slot not in sc:
                continue
            any_slot = True
            items = '  '.join(
                f'{ph} ({cnt})'
                for ph, cnt in sc[slot].most_common()
            )
            lines.append(f'  {slot:3s}  {items}')
        if not any_slot:
            lines.append('  (no parsed forms)')

        if r['struct_type_counts']:
            lines.append(f'\n  Syllable types ({n_types}):')
            for pattern, cnt in r['struct_type_counts'].most_common(MAX_STRUCT_TYPES):
                lines.append(f'    {pattern}  [{cnt}]')
            if n_types > MAX_STRUCT_TYPES:
                lines.append(f'    … and {n_types - MAX_STRUCT_TYPES} more')

        if r['no_parses']:
            lines.append(f'\n  No parse ({n_no}):')
            for np in r['no_parses'][:max_no_parse]:
                dregs = ''.join(t for t, unk in np['spans'] if unk)
                note = f'  [context: {np["context"]}]' if np['context'] else ''
                dreg_note = f'  [unknown: {dregs}]' if dregs else ''
                label = np.get('label', '')
                pat_note = (f'  [{label} · {np["pattern"]}]' if label
                            else f'  [{np["pattern"]}]') if np.get('pattern') else ''
                lines.append(f'    {np["orig"]}  ({np["gloss"]}){note}{dreg_note}{pat_note}')
            if n_no > max_no_parse:
                lines.append(f'    … and {n_no - max_no_parse} more')

    return '\n'.join(lines)
