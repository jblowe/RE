"""Pāṇini's principle: of two correspondences for the same proto-segment, the
one with the narrower context blocks the other wherever both fit.

Each case parses daughter forms with a tiny table, with the principle on
and, as a control, off (SyllableCanon.apply_panini)."""
import pytest

import RE

LANGUAGE = 'x'
# identity rows for the segments the examples need
BASE = [('a', '', 'V', 'a', 'a'), ('e', '', 'V', 'e', 'e'), ('i', '', 'V', 'i', 'i'),
        ('o', '', 'V', 'o', 'o'), ('n', '', 'C', 'n', 'n'), ('p', '', 'C', 'p', 'p')]


def parses(rows, form, panini=True):
    """The parses of form, as strings of correspondence ids. Sound classes:
    V (the vowels) and C (the consonants)."""
    table = RE.TableOfCorrespondences([LANGUAGE])
    for row in BASE + rows:   # ID, Context, Slot, *, reflex
        table.add_correspondence(RE.Correspondence.from_row(list(row), [LANGUAGE]))
    classes = {'V': ['a', 'e', 'i', 'o'], 'C': ['n', 'p', 's', 'd']}
    canon = RE.SyllableCanon(classes, '(C*V)+C*', [], 'constituent')
    canon.apply_panini = panini
    parameters = RE.Parameters(table, canon, 'P', None, None)
    next_map, blocked_given_map = RE.next_correspondence_map(parameters)
    tokenize = RE.make_tokenizer(parameters, lambda c: c.daughter_forms[LANGUAGE],
                                 next_map, blocked_given_map)
    return sorted(' '.join(c.id for c in parse)
                  for parse in tokenize(form, RE.Statistics()))


# The example in Help > Pāṇini's Principle: Italian-style palatalization.
PALATALIZATION = [('k1', '', 'C', 'k', 'k'), ('k2', '_i,e', 'C', 'k', 'tʃ')]


def test_narrower_right_context_wins():
    assert parses(PALATALIZATION, 'tʃena') == ['k2 e n a']
    assert parses(PALATALIZATION, 'kana') == ['k1 a n a']   # only k1 fits before a
    assert parses(PALATALIZATION, 'kena') == []             # k1 blocked before e
    assert parses(PALATALIZATION, 'kena', panini=False) == ['k1 e n a']


def test_narrower_left_context_wins():
    lenition = [('t1', '', 'C', 't', 't'), ('t2', 'V_', 'C', 't', 'd')]
    assert parses(lenition, 'pada') == ['p a t2 a']
    assert parses(lenition, 'ta') == ['t1 a']               # not after a vowel
    assert parses(lenition, 'pata') == []                   # t1 blocked after a
    assert parses(lenition, 'pata', panini=False) == ['p a t1 a']


def test_narrower_on_both_sides_wins():
    intervocalic = [('b1', '', 'C', 'b', 'p'), ('b2', 'V_V', 'C', 'b', 'v')]
    assert parses(intervocalic, 'ava') == ['a b2 a']
    assert parses(intervocalic, 'apa') == ['a p a']         # not *aba: b1 blocked
    assert parses(intervocalic, 'apa', panini=False) == ['a b1 a', 'a p a']
    assert parses(intervocalic, 'pa') == ['b1 a', 'p a']    # word-initially both stay


def test_a_subset_of_a_context_is_narrower():
    rows = [('k1', '_V', 'C', 'k', 'k'), ('k2', '_i,e', 'C', 'k', 'tʃ')]
    assert parses(rows, 'kena') == []                       # {i, e} is within V
    assert parses(rows, 'kana') == ['k1 a n a']


def test_neither_narrower_neither_blocks():
    rows = [('k1', '_i', 'C', 'k', 'k'), ('k2', '_e', 'C', 'k', 'tʃ')]
    assert parses(rows, 'kina') == ['k1 i n a']
    assert parses(rows, 'tʃena') == ['k2 e n a']


# Word boundaries: $ and # take part in matching contexts but not in
# blocking, so a row for $_ or _# does not keep a context-free row from
# applying there too. (next_correspondence_map prunes transitions between
# correspondences; the start of the word is skipped, and its end is not a
# transition.) Recorded here; Help > Pāṇini's Principle says so.

@pytest.mark.xfail(strict=True, reason='$_ does not block a context-free row word-initially')
def test_word_initial_context_blocks():
    prothesis = [('s1', '', 'C', 's', 's'), ('s2', '$_', 'C', 's', 'z')]
    assert parses(prothesis, 'za') == ['s2 a']
    assert parses(prothesis, 'sa') == []


@pytest.mark.xfail(strict=True, reason='_# does not block a context-free row word-finally')
def test_word_final_context_blocks():
    devoicing = [('d1', '', 'C', 'd', 'd'), ('d2', '_#', 'C', 'd', 't')]
    assert parses(devoicing, 'pat') == ['p a d2']
    assert parses(devoicing, 'pad') == []


def test_word_boundaries_today():
    """What happens now, which the two tests above would change."""
    prothesis = [('s1', '', 'C', 's', 's'), ('s2', '$_', 'C', 's', 'z')]
    devoicing = [('d1', '', 'C', 'd', 'd'), ('d2', '_#', 'C', 'd', 't')]
    assert parses(prothesis, 'sa') == ['s1 a']
    assert parses(devoicing, 'pad') == ['p a d1']


def test_keeping_a_general_row_off_the_boundary():
    """The way round it that the help gives: a context without the marker,
    naming what may stand there."""
    prothesis = [('s1', 'C,V_', 'C', 's', 's'), ('s2', '$_', 'C', 's', 'z')]
    assert parses(prothesis, 'sa') == []
    assert parses(prothesis, 'asa') == ['a s1 a']
    devoicing = [('d1', '_C,V', 'C', 'd', 'd'), ('d2', '_#', 'C', 'd', 't')]
    assert parses(devoicing, 'pad') == []
    assert parses(devoicing, 'pada') == ['p a d1 a']
