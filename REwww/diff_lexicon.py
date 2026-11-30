"""REwww/diff_lexicon.py – annotate a lexicon (<lexicon><entry id><hw/><gl/>
<ngl/></entry>) with its differences. Rendered by lexicon2table.xsl.

Entries are matched by (headword, glosses), then by headword alone (glosses
edited), then by id when the headword is similar. Ids are sequential, so
deleting an entry renumbers the rest: an id change alone is not a difference.
"""

import copy
import difflib

from diff_common import attr, diff_records, find, new_count, summarize, text

SECTIONS = ('entry',)


def headword(entry):
    """The headword proper: the text of <hw> without its <xcr> cross-references."""
    hw = entry.find('hw')
    if hw is None:
        return ''
    return ''.join(_non_xcr_text(hw)).strip()


def _non_xcr_text(hw):
    if hw.text:
        yield hw.text
    for child in hw:
        if child.tag != 'xcr':
            yield ''.join(child.itertext())
        if child.tail:
            yield child.tail


def hw_display(entry):
    """The headword as the Lexicons view writes it (styles/lex-common.xsl):
    the headword, then each cross-reference after a "[[" marker. This is what
    the diff compares and what it shows as the old value, so a changed xcr is a
    change to the headword field."""
    hw = entry.find('hw')
    if hw is None:
        return ''
    return headword(entry) + ''.join(f' [[ {text(x)}' for x in hw.findall('xcr'))


def _join(tag):
    return lambda e: '; '.join(text(x) for x in e.findall(tag))


_FIELDS = {'hw': hw_display, 'gl': _join('gl'), 'ngl': _join('ngl')}


def _similar(old, new):
    a, b = headword(old), headword(new)
    if difflib.SequenceMatcher(None, a, b).ratio() >= 0.5:
        return True
    return bool({text(g) for g in old.findall('gl')} & {text(g) for g in new.findall('gl')})


def annotate(old_root, new_root):
    new = copy.deepcopy(new_root)
    count = new_count(SECTIONS)
    old_lex, new_lex = find(old_root, 'lexicon'), find(new, 'lexicon')
    if new_lex is not None:
        diff_records(
            old_lex, new_lex, 'entry',
            [lambda e: (headword(e), _FIELDS['gl'](e)),
             lambda e: headword(e) or None,
             (lambda e: attr(e, 'id') or None, _similar)],
            _FIELDS, count, 'entry')
    return new, summarize(count, SECTIONS)
