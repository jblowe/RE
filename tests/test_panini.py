"""Pāṇini's principle: of two correspondences for the same proto-segment, the
one with the narrower context blocks the other wherever both fit.

Each case parses daughter forms with a tiny table, with the principle on
and, as a control, off (SyllableCanon.apply_panini)."""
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


# Word boundaries: $_ and _# block too. (The start of the word is the
# initial marker, whose proto-form is $; the end of the word is not a
# correspondence, so next_correspondence_map records a correspondence that
# may not end the word under (c, RE.WORD_END).)

def test_word_initial_context_blocks():
    prothesis = [('s1', '', 'C', 's', 's'), ('s2', '$_', 'C', 's', 'z')]
    assert parses(prothesis, 'za') == ['s2 a']
    assert parses(prothesis, 'sa') == []                    # s1 blocked word-initially
    assert parses(prothesis, 'asa') == ['a s1 a']           # elsewhere s1 applies
    assert parses(prothesis, 'sa', panini=False) == ['s1 a']


def test_word_final_context_blocks():
    devoicing = [('d1', '', 'C', 'd', 'd'), ('d2', '_#', 'C', 'd', 't')]
    assert parses(devoicing, 'pat') == ['p a d2']
    assert parses(devoicing, 'pad') == []                   # d1 blocked word-finally
    assert parses(devoicing, 'pada') == ['p a d1 a']        # elsewhere d1 applies
    assert parses(devoicing, 'pad', panini=False) == ['p a d1']


def test_word_final_within_a_wider_right_context():
    # _# is narrower than _V,#: word-finally d2 wins, before a vowel d1
    devoicing = [('d1', '_V,#', 'C', 'd', 'd'), ('d2', '_#', 'C', 'd', 't')]
    assert parses(devoicing, 'pad') == []
    assert parses(devoicing, 'pat') == ['p a d2']
    assert parses(devoicing, 'pada') == ['p a d1 a']


def test_word_final_with_a_left_context_too():
    # V_# (after a vowel, word-final) blocks a context-free d1 word-finally
    # only after a vowel
    devoicing = [('d1', '', 'C', 'd', 'd'), ('d2', 'V_#', 'C', 'd', 't')]
    assert parses(devoicing, 'pad') == []                   # after a: blocked
    assert parses(devoicing, 'pat') == ['p a d2']
    assert parses(devoicing, 'apnd') == ['a p n d1']        # after n: d1 ends the word
    assert parses(devoicing, 'pad', panini=False) == ['p a d1']


def test_word_final_different_left_contexts_do_not_block():
    # V_# is not narrower than n_ on the left, so neither blocks the other
    rows = [('d1', 'n_', 'C', 'd', 'd'), ('d2', 'V_#', 'C', 'd', 't')]
    assert parses(rows, 'pand') == ['p a n d1']


def test_whole_word_context():
    rows = [('s1', '', 'C', 's', 's'), ('s2', '$_V', 'C', 's', 'z')]
    assert parses(rows, 'za') == ['s2 a']
    assert parses(rows, 'sa') == []                         # word-initial, before a vowel
    assert parses(rows, 'sna') == ['s1 n a']                # word-initial, not before a vowel


def test_failure_reason_names_the_principle():
    devoicing = [('d1', '', 'C', 'd', 'd'), ('d2', '_#', 'C', 'd', 't')]
    table = RE.TableOfCorrespondences([LANGUAGE])
    for row in BASE + devoicing:
        table.add_correspondence(RE.Correspondence.from_row(list(row), [LANGUAGE]))
    canon = RE.SyllableCanon({}, '(C*V)+C*', [], 'constituent')
    parameters = RE.Parameters(table, canon, 'P', None, None)
    next_map, blocked_given_map = RE.next_correspondence_map(parameters)
    tokenize = RE.make_tokenizer(parameters, lambda c: c.daughter_forms[LANGUAGE],
                                 next_map, blocked_given_map)
    statistics = RE.Statistics()
    assert tokenize('pad', statistics) == set()
    reasons = ' '.join(statistics._pending_failure_reasons or [])
    assert "d1 blocked by Panini's principle at word-final" in reasons


def test_keeping_a_general_row_off_the_boundary_still_works():
    """A context without the marker, naming what may stand there, was the
    way round the boundaries before they blocked; it still works."""
    prothesis = [('s1', 'C,V_', 'C', 's', 's'), ('s2', '$_', 'C', 's', 'z')]
    assert parses(prothesis, 'sa') == []
    assert parses(prothesis, 'asa') == ['a s1 a']
    devoicing = [('d1', '_C,V', 'C', 'd', 'd'), ('d2', '_#', 'C', 'd', 't')]
    assert parses(devoicing, 'pad') == []
    assert parses(devoicing, 'pada') == ['p a d1 a']


# Slots: a row blocks another only where it could stand itself, in the
# slots of the syllable canon the two share. The canon here is HALE73's in
# small: an onset C, then a whole rhyme R or a vowel V and its final F; a
# syllable after the first may have no onset, so between vowels p may be an
# onset (lo.pa) or a final (lop.a).
OPEN_CANON = 'C?(R|VF)(C?(R|VF))*'
SLOT_BASE = [('l', '', 'C', 'l', 'l'), ('a', '', 'R,V', 'a', 'a'),
             ('p', '', 'C', 'p', 'p'), ('pF', '', 'F', 'p', 'p')]


def slot_parses(rows, form, canon=OPEN_CANON, panini=True):
    """The parses of form with SLOT_BASE and rows, as strings of ids."""
    table = RE.TableOfCorrespondences([LANGUAGE])
    for row in SLOT_BASE + rows:
        table.add_correspondence(RE.Correspondence.from_row(list(row), [LANGUAGE]))
    canon = RE.SyllableCanon({'V': ['a', 'o']}, canon, [], 'constituent')
    canon.apply_panini = panini
    parameters = RE.Parameters(table, canon, 'P', None, None)
    next_map, blocked_given_map = RE.next_correspondence_map(parameters)
    tokenize = RE.make_tokenizer(parameters, lambda c: c.daughter_forms[LANGUAGE],
                                 next_map, blocked_given_map)
    return sorted(' '.join(c.id for c in parse)
                  for parse in tokenize(form, RE.Statistics()))


# HALE73: *o / _p, a V only (before a final p), > tuk ə; elsewhere *o > o
CLOSED_O = [('o1', '', 'R,V', 'o', 'o'), ('o2', '_p', 'V', 'o', 'ə')]


def test_a_row_blocks_another_only_in_the_slots_it_has():
    # *lo.pa: o1 is an R, where o2 cannot stand, so o2 does not block it
    assert slot_parses(CLOSED_O, 'lopa') == ['l o1 p a']
    # *lop.la: o is a V before the final p, where o2 stands and blocks o1
    assert slot_parses(CLOSED_O, 'lopla') == []
    assert slot_parses(CLOSED_O, 'ləpla') == ['l o2 pF l a']
    assert slot_parses(CLOSED_O, 'lopla', panini=False) == ['l o1 pF l a']


def test_rows_blocking_in_slots_that_make_up_all_of_another_s_block_it_everywhere():
    rows = CLOSED_O + [('o3', '_p', 'R', 'o', 'u')]   # *o / _p as an R too
    assert slot_parses(rows, 'lopa') == []
    assert slot_parses(rows, 'lupa') == ['l o3 p a']


def test_rows_with_no_slot_in_common_block_nothing():
    # lenition of an onset t after a vowel says nothing of a final t
    rows = [('t1', '', 'F', 't', 't'), ('t2', 'V_', 'C', 't', 'd')]
    assert slot_parses(rows, 'latla') == ['l a t1 l a']
    assert slot_parses(rows, 'lada') == ['l a t2 a']


def test_a_narrower_left_context_blocks_a_row_in_its_own_slots_only():
    rows = [('t1', '', 'C,F', 't', 't'), ('t2', 'V_', 'C', 't', 'd')]
    assert slot_parses(rows, 'latla') == ['l a t1 l a']     # t1 a final after a
    # an onset t after a vowel is t2's, so lata is only lat.a, t1 a final
    assert slot_parses(rows, 'lata') == ['l a t1 a']
    assert slot_parses(rows, 'ta') == ['t1 a']               # not after a vowel


def test_a_narrower_context_on_both_sides_blocks_in_its_own_slots_only():
    rows = [('b1', '', 'C,F', 'b', 'p'), ('b2', 'V_V', 'C', 'b', 'v')]
    assert slot_parses(rows, 'lava') == ['l a b2 a']
    # between vowels an onset b is b2's, but b1 may be a final: lab.a
    assert slot_parses(rows, 'lapa') == ['l a b1 a', 'l a p a', 'l a pF a']


def test_a_narrower_word_final_context_blocks_in_its_own_slots_only():
    # a word may end in a consonant outside the syllable (C); d2 is a final
    rows = [('d1', '', 'C,F', 'd', 'd'), ('d2', '_#', 'F', 'd', 't')]
    canon = OPEN_CANON + 'C?'
    assert slot_parses(rows, 'lat', canon) == ['l a d2']
    assert slot_parses(rows, 'lad', canon) == ['l a d1']    # d1 a C, not a final
    assert slot_parses(rows, 'lad', canon, panini=False) == ['l a d1']
