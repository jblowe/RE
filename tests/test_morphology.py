"""Morphology (src/morphology.py): the morph canon, the analyses of a
reconstruction into morphs, the keys of the levels above the word, reading
and writing a table's <morphology> section, and the families made of
reconstructions alike at a level."""

import itertools
import pickle
import types

import lxml.etree as ET
import pytest

import morphology
import read
import RE
import wordwise
import serialize
from morphology import Level, Morph, Morphology, ROOT

LANGUAGES = ['x', 'y']


def table(rows=()):
    """Each of p, t, k, a, i, u corresponds to itself in x and y, plus rows
    (ID, Context, Slot, *, x, y)."""
    t = RE.TableOfCorrespondences(LANGUAGES)
    for segment in 'ptkaiu':
        slot = 'V' if segment in 'aiu' else 'C'
        t.add_correspondence(RE.Correspondence.from_row(
            [segment, '', slot, segment, segment, segment], LANGUAGES))
    for row in rows:
        t.add_correspondence(RE.Correspondence.from_row(list(row), LANGUAGES))
    return t


def a_morphology(**kw):
    """ROOT SFX? END?: SFX *ka, END (inflection) *ti and *pa; ROOT of the
    shape ..+, two segments or more, matched against the syllable types of
    table() (a run gives it its own table's)."""
    args = dict(canon='ROOT SFX? END?',
                morphs=[Morph('DIM', 'SFX', 'diminutive', 'ka', {}),
                        Morph('INF', 'END', 'infinitive', 'ti', {}),
                        Morph('NOM', 'END', 'nominative', 'pa', {})],
                kinds={'END': 'inflection'}, shapes={ROOT: '..+'})
    args.update(kw)
    m = Morphology(**args)
    m.listed_correspondences(table().correspondences)
    return m


def parameters(rows=(), morph=None):
    canon = RE.SyllableCanon({'V': ['a', 'i', 'u']}, '(CV)+', [], 'constituent')
    return RE.Parameters(table(rows), canon, 'P', None, None,
                         morph if morph is not None else a_morphology())


def cs_of(text, t=None):
    """The correspondences of a proto-form, one a letter; ' ' a word boundary."""
    t = t or table()
    by_id = {c.id: c for c in t.correspondences}
    return tuple(RE.BOUNDARIES[ch] if ch in RE.BOUNDARIES else by_id[ch] for ch in text)


def shown(m, cs, level=None, breaks=()):
    return sorted(m.display(cs, a, level) for a in m.analyses(cs, breaks))


# ── the morph canon ─────────────────────────────────────────────────────────────

def test_the_slots_of_a_canon_in_order():
    assert morphology.canon_slots('PFX? ROOT SFX* THM? END?') == \
        ['PFX', 'ROOT', 'SFX', 'THM', 'END']
    assert morphology.canon_slots('(PFX ROOT | ROOT) TH.A?') == ['PFX', 'ROOT', 'TH.A']


def test_the_canon_says_which_sequences_of_slots_are_words():
    m = Morphology('PFX? ROOT SFX* END?')
    assert m.matches(['ROOT'])
    assert m.matches(['PFX', 'ROOT', 'SFX', 'SFX', 'END'])
    assert not m.matches(['ROOT', 'PFX'])
    assert not m.matches(['END'])
    assert m.matches(['PFX'], partial=True)
    assert not m.matches(['END', 'ROOT'], partial=True)


def test_a_canon_must_have_a_root_and_the_slots_its_morphs_are_in():
    with pytest.raises(ValueError, match='ROOT'):
        Morphology('PFX STEM END')
    with pytest.raises(ValueError, match='THM'):
        Morphology('ROOT END?', [Morph('A', 'THM', '', 'a', {})])


def test_a_canon_that_is_no_regular_expression_says_so():
    with pytest.raises(ValueError, match='cannot be read'):
        Morphology('ROOT (END')


def test_a_level_keeps_slots_of_the_canon():
    with pytest.raises(ValueError, match='PFX'):
        Morphology('ROOT END?', levels=[Level('base', ['PFX', 'ROOT'])])
    with pytest.raises(ValueError, match='no name'):
        Morphology('ROOT END?', levels=[Level('', ['ROOT'])])


# ── levels ──────────────────────────────────────────────────────────────────────

def test_by_default_word_stem_and_root():
    levels = a_morphology().levels
    assert [l.name for l in levels] == ['word', 'stem', 'root']
    assert [sorted(l.slots) for l in levels] == \
        [['END', 'ROOT', 'SFX'], ['ROOT', 'SFX'], ['ROOT']]


def test_a_level_like_the_one_below_it_is_left_out():
    # no inflection slot: the stem is the word
    assert [l.name for l in Morphology('ROOT SFX?').levels] == ['word', 'root']
    assert [l.name for l in Morphology('ROOT').levels] == ['word']


def test_a_canon_may_declare_its_own_levels():
    m = Morphology('PFX? ROOT SFX?', levels=[Level('base', ['PFX', 'ROOT']),
                                              Level('root', [ROOT])])
    assert [(l.name, sorted(l.slots)) for l in m.levels] == \
        [('word', ['PFX', 'ROOT', 'SFX']), ('base', ['PFX', 'ROOT']), ('root', ['ROOT'])]


# ── analyses ────────────────────────────────────────────────────────────────────

def test_a_word_is_a_root_and_the_listed_morphs_the_canon_allows():
    m = a_morphology()
    assert shown(m, cs_of('tapati')) == ['tapa-ti', 'tapati']
    assert shown(m, cs_of('tapakati')) == ['tapa-ka-ti', 'tapaka-ti', 'tapakati']
    # *ka is not an END, and an END does not come before an SFX
    assert shown(m, cs_of('tapatika')) == ['tapati-ka', 'tapatika']


def test_a_root_s_shape_may_say_how_many_segments_it_has_at_least():
    assert shown(a_morphology(), cs_of('tati')) == ['ta-ti', 'tati']
    assert shown(a_morphology(shapes={ROOT: '...+'}), cs_of('tati')) == ['tati']
    assert shown(a_morphology(shapes={ROOT: '...+'}), cs_of('tapati')) == ['tapa-ti', 'tapati']


def with_shape(pattern, rows=()):
    """a_morphology with this shape for the ROOT, and the table (of rows) it
    is used with, whose syllable types the shape is matched against."""
    t = table(rows)
    m = a_morphology(shapes={ROOT: pattern})
    m.listed_correspondences(t.correspondences)
    return m, t


def test_a_root_has_its_shape():
    # C+VC*|VC+: a vowel, with a consonant before or after it; not a vowel
    # alone, nor two vowels
    m, t = with_shape('C+VC*|VC+')
    assert shown(m, cs_of('pati', t)) == ['pa-ti']
    assert shown(m, cs_of('apti', t)) == ['ap-ti']
    assert shown(m, cs_of('ati', t)) == []
    assert shown(a_morphology(shapes={}), cs_of('ati')) == ['a-ti', 'ati']


def test_words_alike_but_for_their_syllable_types_have_the_roots_that_fit():
    # kuti and iuti have the same morph in the same place, *ti, so the same
    # analyses but for their roots' shapes: ku fits C+VC*, iu does not
    m, t = with_shape('C+VC*|VC+')
    assert shown(m, cs_of('kuti', t)) == ['ku-ti']
    assert shown(m, cs_of('iuti', t)) == []
    assert shown(m, cs_of('kuti', t)) == ['ku-ti']


def test_the_analyses_tried_are_those_whose_roots_fit():
    # ta-ti comes before tati, but its root is too short for ...+: the one
    # analysis tried is tati
    m = a_morphology(shapes={ROOT: '...+'})
    cs = cs_of('tati')
    assert [m.display(cs, a) for a in m.analyses_of_shape(m.shape(cs), (), 1)] == ['tati']


def test_a_root_s_shape_is_met_by_any_of_its_rows_syllable_types():
    # *i is a V, and a y in the row i-weak: the shape is of the proto-forms,
    # whichever of their rows a reconstruction has
    m, t = with_shape('C+y', [('i-weak', '', 'y', 'i', 'i', 'i')])
    assert shown(m, cs_of('piti', t)) == ['pi-ti']


def test_a_root_s_shape_holds_in_a_morphology_read_back_from_a_checkpoint():
    m, t = with_shape('C+VC*|VC+')
    back = pickle.loads(pickle.dumps(m))
    assert back.shapes == {ROOT: 'C+VC*|VC+'}
    assert shown(back, cs_of('ati', t)) == []
    assert shown(back, cs_of('pati', t)) == ['pa-ti']


def test_a_shape_must_be_a_pattern_for_a_slot_of_the_canon():
    with pytest.raises(ValueError, match='shape of the slot ROOT'):
        Morphology('ROOT END?', shapes={ROOT: 'C+('})
    with pytest.raises(ValueError, match='shape for slots'):
        Morphology('ROOT END?', shapes={'SFX': 'C'})


def test_a_root_without_its_shape_is_in_no_family():
    # x ta-ti and y ta-pa share a root *ta, but a root that must end in a
    # consonant (C+VC+) cannot be *ta, and *tati and *tapa are two vowels
    entries = {'x': [('tati', 'to ta')], 'y': [('tapa', 'ta')]}
    _, families = run(entries, morph=a_morphology(shapes={}))
    assert [f.display for f in families['root']] == ['√ta']
    _, families = run(entries, morph=a_morphology(shapes={ROOT: 'C+VC+'}))
    assert families['root'] == []


def test_a_morph_boundary_the_form_marks_must_fall_between_morphs():
    m = a_morphology()
    assert shown(m, cs_of('tapakati'), breaks=(4,)) == ['tapa-ka-ti']
    assert shown(m, cs_of('tapakati'), breaks=(6,)) == ['tapa-ka-ti', 'tapaka-ti']
    # nothing has a boundary after *tap
    assert shown(m, cs_of('tapakati'), breaks=(3,)) == []


def test_each_word_is_analysed_by_itself():
    m = a_morphology()
    assert shown(m, cs_of('kuku tapati')) == ['kuku tapa-ti', 'kuku tapati']
    # each word must have an analysis: with roots of three or more, *ti has none
    assert shown(a_morphology(shapes={ROOT: '...+'}), cs_of('ti tapati')) == []


# ── how bound a slot's morph is ─────────────────────────────────────────────────

def with_refl(bound='affix word', canon='ROOT SFX? END? REFL?'):
    """a_morphology with REFL *ku after the ending, as bound as bound, and
    left out of the stem as END is."""
    return a_morphology(canon=canon,
                        morphs=[Morph('DIM', 'SFX', 'diminutive', 'ka', {}),
                                Morph('INF', 'END', 'infinitive', 'ti', {}),
                                Morph('NOM', 'END', 'nominative', 'pa', {}),
                                Morph('REFL', 'REFL', 'reflexive', 'ku', {})],
                        kinds={'END': 'inflection', 'REFL': 'inflection'},
                        bounds={'REFL': bound})


def slots(m, cs):
    """The slots of each analysis of cs."""
    return sorted(tuple(slot for (slot, _, _, _) in a) for a in m.analyses(cs))


def test_a_morph_bound_as_a_word_stands_beyond_a_space_with_no_root():
    # bcs bojati se: REFL a word of its own, leaning on the word before; as
    # an affix too, fused (rus bojatʹsja)
    m = with_refl('affix word')
    assert slots(m, cs_of('tapati ku')) == [(ROOT, 'END', 'REFL'), (ROOT, 'REFL')]
    assert shown(m, cs_of('tapati ku')) == ['tapa-ti ku', 'tapati ku']
    assert (ROOT, 'END', 'REFL') in slots(m, cs_of('tapatiku'))
    # bound as an affix only, as every slot is unless it says otherwise, *ku
    # beyond a space is a word with its root
    assert slots(with_refl('affix'), cs_of('tapati ku')) == \
        [(ROOT, 'END', ROOT), (ROOT, ROOT)]


def test_a_phrase_parsed_a_word_at_a_time_is_placed_whole():
    # x su is REFL only, listed: a word of its own after tapati, but alone,
    # with no root, no word (as bcs se of bojati se)
    m = a_morphology(canon='ROOT SFX? END? REFL?',
                     morphs=[Morph('INF', 'END', 'infinitive', 'ti', {}),
                             Morph('REFL', 'REFL', 'reflexive', 'ku', {'x': ['su']})],
                     kinds={'END': 'inflection', 'REFL': 'inflection'},
                     bounds={'REFL': 'affix word'})
    x = tokenizer(parameters(morph=m), 'x')
    assert x('tapati su') == {'t a p a t i # REFL'}
    assert x('su') == set()


def x_su(bound):
    """x su is REFL only, listed, as bound as bound."""
    return a_morphology(canon='ROOT SFX? END? REFL?',
                        morphs=[Morph('INF', 'END', 'infinitive', 'ti', {}),
                                Morph('REFL', 'REFL', 'reflexive', 'ku', {'x': ['su']})],
                        kinds={'END': 'inflection', 'REFL': 'inflection'},
                        bounds={'REFL': bound})


def project_x(form, m):
    lexicon = RE.Lexicon('x', [RE.ModernForm('x', form, 'g', 'x.1')])
    return RE.project_back([lexicon], parameters(morph=m), RE.Statistics(), words=True)


def test_a_phrase_with_a_word_leaning_on_another_is_judged_whole_and_kept_word_by_word():
    (phrase,), _ = project_x('tapati su', x_su('affix word'))
    assert isinstance(phrase, wordwise.Phrase) and phrase.readings.leaning
    assert {' '.join(c.id for c in wordwise.reading_of_words(words))
            for product in phrase.readings.products
            for words in itertools.product(*product)} == {'t a p a t i # REFL'}


def test_a_phrase_with_a_word_the_canon_has_no_place_for_says_which():
    # su, bound to the word before it, is no word alone: the failure is that
    # word's, after the text of the words before it
    reconstructions, statistics = project_x('tapati su', x_su('affix'))
    assert not reconstructions
    (failed,) = statistics.failed_parses
    assert failed.failure_reasons == ['*ku: the morph canon has no place for REFL']
    assert failed.failure_whys.before == 'tapati '
    assert [(why.place, why.end) for why in failed.failure_whys.whys] == [(7, 9)]


def test_a_slot_bound_only_beyond_a_boundary_is_not_read_inside_a_word():
    m = with_refl('word')
    assert all('REFL' not in a for a in slots(m, cs_of('tapatiku')))
    assert slots(m, cs_of('tapati ku')) == [(ROOT, 'END', 'REFL'), (ROOT, 'REFL')]


def test_a_clitic_is_read_beyond_an_equals_sign_and_not_beyond_a_space():
    m = with_refl('clitic')
    assert slots(m, cs_of('tapati=ku')) == [(ROOT, 'END', 'REFL'), (ROOT, 'REFL')]
    assert all('REFL' not in a for a in slots(m, cs_of('tapati ku')))


def test_a_morph_whose_slot_comes_first_leans_on_the_word_after_it():
    # a proclitic, as Limbu kha=: the canon puts its slot before the root
    m = with_refl('clitic', canon='REFL? ROOT SFX? END?')
    assert slots(m, cs_of('ku=tapati')) == [('REFL', ROOT), ('REFL', ROOT, 'END')]
    # where the canon cannot place it, the word has its root, as it would
    # with no morph bound so
    assert slots(with_refl('affix word'), cs_of('ku tapati')) == \
        [(ROOT, ROOT), (ROOT, ROOT, 'END')]


def test_a_word_that_leans_on_another_is_left_out_of_a_level_that_sets_its_slot_aside():
    m = with_refl('affix word')
    cs = cs_of('tapati ku')
    assert keys(m, cs, 'stem') == {'tapa', 'tapati'}
    assert keys(m, cs, 'root') == {'tapa', 'tapati'}
    stem, root = m.levels[1:]
    assert shown(m, cs, stem) == ['tapa-', 'tapati']
    assert shown(m, cs, root) == ['√tapa', '√tapati']
    # the word level keeps it, with the boundary
    assert keys(m, cs, 'word') == {'tapati ku'}


def test_a_word_that_leans_on_another_joins_its_stem_family():
    # x's REFL is a word of its own, y has none: one stem, *tapa-
    entries = {'x': [('tapati ku', 'to tapa oneself')], 'y': [('tapati', 'to tapa')]}
    _, families = run(entries, morph=with_refl('affix word'))
    assert ['x tapati ku', 'y tapati'] in [members(f) for f in families['stem']]
    _, families = run(entries, morph=with_refl('affix'))
    assert ['x tapati ku', 'y tapati'] not in [members(f) for f in families['stem']]


def test_how_bound_a_slot_is_must_be_said_in_its_degrees_for_a_slot_of_the_canon():
    with pytest.raises(ValueError, match='bound as loose'):
        with_refl('affix loose')
    with pytest.raises(ValueError, match='slots the morph canon'):
        Morphology('ROOT END?', bounds={'REFL': 'word'})
    with pytest.raises(ValueError, match='affix only'):
        Morphology('ROOT END?', bounds={ROOT: 'word'})
    # affix alone is as every slot is, and not kept
    assert Morphology('ROOT END?', bounds={'END': 'affix'}).bounds == {}


def test_a_morphology_read_back_keeps_how_bound_its_slots_are():
    m = with_refl('affix word')
    cs = cs_of('tapati ku')
    read_back = pickle.loads(pickle.dumps(m))
    assert read_back.bounds == {'REFL': frozenset({'affix', 'word'})}
    assert slots(read_back, cs) == slots(m, cs)


def test_the_same_morph_may_be_more_than_one_correspondence():
    # *ti written as one correspondence, as a table may
    t = table([('ti', '', 'C', 'ti', 'ti', 'ti')])
    by_id = {c.id: c for c in t.correspondences}
    cs = tuple(by_id[i] for i in ['t', 'a', 'p', 'a', 'ti'])
    assert shown(a_morphology(), cs) == ['tapa-ti', 'tapati']


# ── keys ────────────────────────────────────────────────────────────────────────

def keys(m, cs, level_name, supra=()):
    level = next(l for l in m.levels if l.name == level_name)
    return {RE.correspondences_as_proto_form_string(m.key(cs, a, level, supra))
            for a in m.analyses(cs, (), supra)}


def test_a_key_keeps_the_slots_of_its_level():
    m = a_morphology()
    assert keys(m, cs_of('tapakati'), 'stem') == {'tapaka', 'tapakati'}
    assert keys(m, cs_of('tapakati'), 'root') == {'tapa', 'tapaka', 'tapakati'}
    assert keys(m, cs_of('kuku tapati'), 'stem') == {'kuku tapa', 'kuku tapati'}


def test_rows_of_one_proto_segment_make_one_key():
    # Havlík's law: the table writes the yer of *kortŭk- as ŭ-strong in
    # *kortŭkŭ and as ŭ-weak in *kortŭkĭjĭ; at the stem they are one ŭ
    t = table([('u-strong', '', 'V', 'u', 'u', 'u'), ('u-weak', '', 'V', 'u', '', '')])
    by_id = {c.id: c for c in t.correspondences}
    strong = tuple(by_id[i] for i in ['t', 'u-strong', 'p', 'a', 't', 'i'])
    weak = tuple(by_id[i] for i in ['t', 'u-weak', 'p', 'a', 'p', 'a'])
    m = a_morphology()
    stem = m.levels[1]
    (a,) = [a for a in m.analyses(strong) if len(a) == 2]
    (b,) = [b for b in m.analyses(weak) if len(b) == 2]
    assert m.key(strong, a, stem) == m.key(weak, b, stem)
    assert strong[:4] != weak[:4]


def test_suprasegmentals_are_left_out_of_parsing_and_keys():
    acute = 'a\u0301'
    t = table([('á', '', 'V', acute, acute, acute)])
    by_id = {c.id: c for c in t.correspondences}
    cs = tuple(by_id[i] for i in ['t', 'á', 'p', 'a', 't', 'i'])
    m = a_morphology()
    assert keys(m, cs, 'stem', supra={'́'}) == {'tapa', 'tapati'}


def test_a_key_has_the_segments_of_a_listed_morph_it_keeps():
    # the listed *ka is one place of two proto-segments, k and a
    m = affixes(DIM=['si'])
    t = table()
    (dim,) = m.listed_correspondences(t.correspondences)
    cs = cs_of('tapa', t) + (dim,) + cs_of('ti', t)
    assert keys(m, cs, 'stem') == {'tapaka'}
    assert keys(m, cs, 'root') == {'tapa'}


def test_a_morphology_read_back_analyses_and_keys_as_before():
    # (in a checkpoint) without what it keeps to go faster, which it makes
    # anew: keys of the proto-segments of this program (segment), as before
    m = a_morphology()
    cs = cs_of('kuku tapakati')
    stem = m.levels[1]
    before = [(m.display(cs, a), m.key(cs, a, stem)) for a in m.analyses(cs)]
    assert not {'_starts', '_searched', '_parts'} & set(m.__getstate__())
    read_back = pickle.loads(pickle.dumps(m))
    assert [(read_back.display(cs, a), read_back.key(cs, a, stem))
            for a in read_back.analyses(cs)] == before


def test_display_at_a_level_marks_what_it_leaves_out():
    m = a_morphology()
    cs = cs_of('tapakati')
    (a,) = [a for a in m.analyses(cs) if len(a) == 3]
    assert m.display(cs, a) == 'tapa-ka-ti'
    assert m.display(cs, a, m.levels[1]) == 'tapa-ka-'
    # a root is not marked as one between morphs (-tapa-, an infix?): after a √
    assert m.display(cs, a, m.levels[2]) == '√tapa'
    assert morphology.key_text('tapa-ka-') == '*tapa-ka-' and morphology.key_text('√tapa') == '√tapa'


# ── reading and writing ─────────────────────────────────────────────────────────

XML = """<tableOfCorr>
  <morphology>
    <canon value="PFX? ROOT SFX* END?">
      <slot name="END" kind="inflection"/>
      <slot name="ROOT" shape="C+VC*|VC+"/>
      <slot name="SFX" bound="clitic affix"/>
      <level name="base" slots="PFX ROOT"/>
    </canon>
    <morph id="O" slot="PFX" function="around"><proto>o</proto></morph>
    <morph id="ADJ.LONG" slot="END" function="definite adj.">
      <proto>ĭjĭ</proto>
      <modern dialecte="rus"><seg>ij</seg><seg>yj</seg></modern>
    </morph>
    <morph id="NEW" slot="SFX"/>
  </morphology>
</tableOfCorr>"""


def describe(m):
    return (m.canon, m.kinds, m.shapes, m.bounds,
            [(l.name, sorted(l.slots)) for l in m.declared_levels],
            [(x.id, x.slot, x.function, x.proto, x.reflexes) for x in m.morphs])


def test_a_morphology_section_is_read():
    m = morphology.read_morphology(ET.fromstring(XML))
    assert describe(m) == (
        'PFX? ROOT SFX* END?', {'END': 'inflection'}, {ROOT: 'C+VC*|VC+'},
        {'SFX': frozenset({'affix', 'clitic'})},
        [('base', ['PFX', 'ROOT'])],
        [('O', 'PFX', 'around', 'o', {}),
         ('ADJ.LONG', 'END', 'definite adj.', 'ĭjĭ', {'rus': ['ij', 'yj']}),
         ('NEW', 'SFX', '', '', {})])


def test_a_slot_s_retired_min_is_refused_and_says_what_to_write():
    with pytest.raises(ValueError, match=r'min="2", which is no longer read.*shape="\.\.\+"'):
        morphology.read_morphology(ET.fromstring(XML.replace(
            '<slot name="ROOT" shape="C+VC*|VC+"/>', '<slot name="ROOT" min="2"/>')))


def test_a_table_without_one_has_no_morphology():
    assert morphology.read_morphology(ET.fromstring('<tableOfCorr/>')) is None


def test_a_morphology_section_needs_a_canon():
    with pytest.raises(ValueError, match='canon'):
        morphology.read_morphology(ET.fromstring(
            '<tableOfCorr><morphology><canon value=" "/></morphology></tableOfCorr>'))


def test_what_is_written_is_read_back():
    m = morphology.read_morphology(ET.fromstring(XML))
    root = ET.Element('tableOfCorr')
    morphology.morphology_element(root, m, ET)
    assert describe(morphology.read_morphology(root)) == describe(m)
    # how bound a slot is, in the order of the degrees
    assert root.find('morphology/canon/slot[@name="SFX"]').get('bound') == 'affix clitic'


def test_a_table_keeps_its_morphology_when_saved(tmp_path):
    params = parameters()
    path = tmp_path / 'P.correspondences.xml'
    serialize.serialize_correspondence_file(str(path), params)
    again = read.read_correspondence_file(str(path), 'P', None, None)
    assert again.morphology is not None
    assert describe(again.morphology) == describe(params.morphology)


# ── listed reflexes ─────────────────────────────────────────────────────────────

def with_listed(**reflexes):
    """a_morphology, its INF *ti listing reflexes {language: [reflexes]}."""
    return a_morphology(morphs=[Morph('DIM', 'SFX', 'diminutive', 'ka', {}),
                                Morph('INF', 'END', 'infinitive', 'ti', reflexes),
                                Morph('NOM', 'END', 'nominative', 'pa', {})])


def tokenizer(params, language):
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms[language], next_map, blocked)
    return lambda form: {' '.join(c.id for c in cs) for cs in tokenize(form, RE.Statistics())}


def test_an_ending_s_listed_reflex_is_matched_whole_at_the_end_of_a_word():
    # y's infinitive is -su, which no sound correspondence makes of *ti
    params = parameters(morph=with_listed(y=['-su']))
    y = tokenizer(params, 'y')
    assert y('tapasu') == {'t a p a INF'}
    assert y('tasupa') == set() and y('sutapa') == set()     # only at the end
    # x lists none: its ending is parsed by the sound correspondences, and
    # that parse is the morph too, as its reflexes are the regular ones
    assert tokenizer(params, 'x')('tapati') == {'t a p a t i', 't a p a INF'}
    assert tokenizer(params, 'x')('tapasu') == set()


def test_a_listed_morph_of_one_segment_blocks_no_row_by_panini():
    # NOM *i, listed in y only, at the end of a word only (_#), is no row of
    # the table: the regular *i still ends x's words, and y's
    params = parameters(morph=a_morphology(morphs=[Morph('NOM', 'END', 'nominative', 'i',
                                                         {'y': ['e']})]))
    x, y = tokenizer(params, 'x'), tokenizer(params, 'y')
    assert 't a p i' in x('tapi')
    assert y('tape') == {'t a p NOM'}
    assert 't a p i' in y('tapi')
    # nor does a row of the table block the morph (k1 / t_#, more specific)
    params = parameters(rows=[('i2', 't_#', 'V', 'i', 'u', 'u')],
                        morph=a_morphology(morphs=[Morph('NOM', 'END', 'nominative', 'i',
                                                         {'y': ['e']})]))
    assert tokenizer(params, 'y')('tate') == {'t a t NOM'}


def test_a_blank_cell_s_reading_of_a_listed_morph_aligns_by_its_regular_reflexes():
    # the usage counts align each reflex of a set to its reconstruction: x's
    # tapati, read as *t a p a INF, shows INF as the correspondences make *ti
    params = parameters(morph=with_listed(y=['su']))
    (inf,) = RE.parsing_correspondences(params)[len(params.table.correspondences):]
    assert inf.regular == {'x': ['ti'], 'y': ['ti']}
    assert RE.reflexes_of(inf, 'x') == ['ti'] and RE.reflexes_of(inf, 'y') == ['su']
    cs = cs_of('tapa', params.table) + (inf,)
    aligned = RE.align_parse(cs, 'tapati', lambda c: RE.reflexes_of(c, 'x'))
    assert [(c.id, i) for c, i in aligned] == [('t', 0), ('a', 0), ('p', 0), ('a', 0), ('INF', 0)]


def test_a_blank_cell_s_regular_parse_is_the_morph_only_where_the_morph_may_go():
    x = tokenizer(parameters(morph=with_listed(y=['su'])), 'x')
    assert x('tatipa') == {'t a t i p a'}                 # an ending: at the end only
    x = tokenizer(parameters(morph=affixes(DIM=['si'])), 'x')
    assert x('katapa') == {'k a t a p a'}                 # no suffix before the root
    assert x('tapakati') == {'t a p a k a t i', 't a p a DIM t i'}
    # a filled cell lists the language's reflexes: a regular parse is not the morph
    x = tokenizer(parameters(morph=with_listed(x=['pu'], y=['su'])), 'x')
    assert x('tapati') == {'t a p a t i'} and x('tapapu') == {'t a p a p u', 't a p a INF'}


def test_an_ending_s_listed_reflex_joins_a_set_and_its_family():
    # x's cell is blank: its tapati is regular, and in the set with y's tapasu
    entries = {'x': [('tapati', 'to tap')], 'y': [('tapasu', 'to tap'), ('tapapa', 'a tap')]}
    words, families = run(entries, with_listed(y=['su']))
    assert [(w.glyphs, sorted(f'{a.language} {a.glyphs}' for a in w.attested_support))
            for w in words] == [('tapati', ['x tapati', 'y tapasu'])]
    (family,) = family_of(families, 'stem', 'y tapasu')
    assert family.display == 'tapa-' and members(family) == ['x tapati', 'y tapapa', 'y tapasu']
    # without the listed reflex, y tapasu parses as nothing
    words, families = run(entries)
    assert words == [] and family_of(families, 'stem', 'y tapasu') == []


def test_a_lost_ending_is_listed_as_zero_and_a_word_that_lost_it_alone_is_left_to_its_family():
    # y lost the infinitive as a morph (not by a sound law): its listed ∅
    # puts y tapa in the set of x tapati, as *tapa-INF
    entries = {'x': [('tapati', 'to tap')], 'y': [('tapa', 'to tap')]}
    words, families = run(entries, with_listed(y=['∅']))
    assert [(w.glyphs, sorted(f'{a.language} {a.glyphs}' for a in w.attested_support))
            for w in words] == [('tapati', ['x tapati', 'y tapa'])]
    # the hidden ending is a second reading: the one without it is kept
    assert tokenizer(parameters(morph=with_listed(y=['∅'])), 'y')('tapa') == {
        't a p a', 't a p a INF'}
    # a word that lost it alone has nothing listed: no set, but one stem family
    words, families = run(entries)
    assert words == []
    (family,) = family_of(families, 'stem', 'y tapa')
    assert family.display == 'tapa-' and members(family) == ['x tapati', 'y tapa']


def test_a_lost_prefix_or_suffix_is_listed_as_zero_as_an_ending_is():
    # each listed ∅ is taken once a place (∅ ∅ is ∅), so a ∅ suffix or
    # prefix, which could follow itself, ends
    def sets(words):
        return [(w.glyphs, sorted(f'{a.language} {a.glyphs}' for a in w.attested_support))
                for w in words]
    words, _ = run({'x': [('tapakati', 'to tap a little')], 'y': [('tapati', 'to tap a little')]},
                   affixes(DIM=['∅']))
    assert sets(words) == [('tapakati', ['x tapakati', 'y tapati'])]
    words, _ = run({'x': [('patapa', 'to retap')], 'y': [('tapa', 'to retap')]}, affixes(PA=['∅']))
    assert sets(words) == [('patapa', ['x patapa', 'y tapa'])]
    assert tokenizer(parameters(morph=affixes(DIM=['∅'])), 'y')('tapa') == {'t a p a', 't a p a DIM'}


def test_a_chain_of_zeros_with_no_end_stops_the_run_and_says_why():
    # two ∅ correspondences with no context may follow one another: CV CV …
    rows = [('h0', '', 'C', 'h', 'h', '∅'), ('e0', '', 'V', 'e', 'e', '∅')]
    with pytest.raises(RE.EndlessParse, match=r'^Parsing y would never end: h0 \*h, e0 \*e are ∅ '
                                              r'in y, .*canon allows CV CV …\)\. Give one of them'):
        run({'x': [('tapa', 'a tap')], 'y': [('tapa', 'a tap')]}, rows=rows)
    # run anyway (REgtk asks first): a parse that does not end fails, naming the chain
    lexicons = [RE.Lexicon('y', [RE.ModernForm('y', 'tapa', 'a tap', 'y.0')])]
    with pytest.raises(RE.EndlessParse, match=r'^Parsing y never ended \(it ran out of recursion\): '
                                              r'h0 \*h, e0 \*e are ∅ in y'):
        RE.project_back(lexicons, parameters(rows), RE.Statistics(), endless_ok=True)
    # the syllable canon ends a chain of one ∅ consonant (no CC), and
    # Panini one that a more specific row blocks (*e after *h is e)
    assert tokenizer(parameters(rows[:1]), 'y')('tapa') == {'t a p a'}
    assert 't a p a' in tokenizer(parameters(rows + [('e1', 'h_', 'V', 'e', 'e', 'e')]), 'y')('tapa')


def test_an_analysis_keeps_a_listed_ending_as_its_morph():
    m = with_listed(y=['su'])
    t = table()
    (listed,) = m.listed_correspondences(t.correspondences)
    assert isinstance(listed, morphology.Listed) and listed.proto_form == 'ti'
    cs = cs_of('tapa', t) + (listed,)
    # the ending is INF, never part of the root (*tapati, undivided, is not an analysis)
    assert [[(slot, mm.id if mm else None) for slot, mm, _, _ in a] for a in m.analyses(cs)] == [
        [(ROOT, None), ('END', 'INF')]]
    assert shown(m, cs) == ['tapa-ti'] and shown(m, cs, m.levels[1]) == ['tapa-']


def test_an_allomorph_is_a_row_with_its_morph_s_id_slot_and_function():
    # as SLAVIC's INF *ti and INF *tʹi: each lists its own reflexes, a
    # reconstruction's proto-form says which, and the gloss is the function
    m = a_morphology(morphs=[Morph('INF', 'END', 'infinitive', 'ti', {'y': ['su']}),
                             Morph('INF', 'END', 'infinitive', 'ki', {'y': ['so']})])
    params = parameters(morph=m)
    y = tokenizer(params, 'y')
    assert y('tapasu') == {'t a p a INF'} and y('tapaso') == {'t a p a INF'}
    assert tokenizer(params, 'x')('tapaki') == {'t a p a k i', 't a p a INF'}
    inf, inf1 = RE.parsing_correspondences(params)[len(params.table.correspondences):]
    cs = cs_of('tapa', params.table) + (inf1,)
    assert [morphology.functions(a) for a in m.analyses(cs)] == [['infinitive']]
    assert shown(m, cs) == ['tapa-ki']
    assert morphology.allomorphic(m) == {'INF'}


def test_a_listed_ending_has_the_syllable_types_of_its_segments():
    types = {'t': {'C'}, 'i': {'V', 'v'}, 'ti': {'CV'}}
    assert morphology._syllable_types('ti', types, [1, 2]) == {'CV', 'Cv'}
    assert morphology._syllable_types('tu', types, [1, 2]) == set()    # no u
    (listed,) = with_listed(y=['su']).listed_correspondences(table().correspondences)
    assert listed.syllable_types == ['CV'] and listed.context == (None, ['#'])
    assert listed.pieces == ('t', 'i')
    assert morphology._finest('ti', types, [1, 2]) == ('t', 'i')


def test_the_same_listed_correspondences_for_the_same_table():
    m = with_listed(y=['su'])
    t = table()
    assert m.listed_correspondences(t.correspondences)[0] is \
        m.listed_correspondences(list(t.correspondences))[0]
    other = table([('s', '', 'C', 's', 's', 's')])
    assert m.listed_correspondences(other.correspondences)[0] is not \
        m.listed_correspondences(t.correspondences)[0]


def test_listed_reflexes_that_are_not_parsed_say_why():
    m = Morphology('PFX? ROOT SFX? END?',
                   [Morph('DIM', 'SFX', '', '', {'y': ['ka']}),
                    Morph('END.E', 'END', '', 'e', {'y': ['ej']}),
                    Morph('INF', 'END', '', 'ti', {'y': []})])
    # DIM, an innovation, is parsed (see the innovations below)
    assert [(type(c).__name__, c.id) for c in m.listed_correspondences(table().correspondences)] == \
        [('Innovation', 'DIM')]
    assert m.listed_notes == [
        'END.E: *e cannot be written with the proto-forms of the correspondences; '
        'its listed reflexes are not parsed']


def test_only_a_morph_nothing_may_follow_is_matched_at_the_end_of_a_word_only():
    m = Morphology('PFX* ROOT SFX* END?')
    assert m.followed('PFX') and m.followed('ROOT') and m.followed('SFX')
    assert not m.followed('END')
    assert not Morphology('ROOT (SFX END)?').followed('END')
    assert Morphology('ROOT (SFX END)?').followed('SFX')


def affixes(**listed):
    """PFX? ROOT SFX? END?: PFX *pa, SFX *ka, END *ti, each listing
    listed[id]: {language: reflexes}, or reflexes in y."""
    def reflexes(mid):
        given = listed.get(mid, {})
        return given if isinstance(given, dict) else {'y': given}
    return Morphology('PFX? ROOT SFX? END?',
                      [Morph('PA', 'PFX', '', 'pa', reflexes('PA')),
                       Morph('DIM', 'SFX', '', 'ka', reflexes('DIM')),
                       Morph('INF', 'END', '', 'ti', reflexes('INF'))],
                      {'END': 'inflection'}, shapes={ROOT: '..+'})


def test_the_run_notes_where_a_listed_morph_is_matched():
    params = parameters(morph=affixes(PA=['su'], INF=['so']))
    notes = [RE.listed_note(c) for c in RE.parsing_correspondences(params)[len(params.table.correspondences):]]
    assert notes == ['listed reflexes of PA (*pa), where the morph canon places it: y su',
                     'listed reflexes of INF (*ti), at the end of a word: y so']


def _fronting(opaque):
    """*t is c in x before *i (t-i); the ending E *ika lists y e, opaque or not."""
    m = a_morphology(canon='ROOT END?',
                     morphs=[Morph('E', 'END', '', 'ika', {'y': ['e']}, opaque=opaque)])
    return parameters(rows=[('t-i', '_i', 'C', 't', 'c', 't')], morph=m)


def test_a_listed_morph_shows_its_neighbours_contexts_the_segment_at_its_edge():
    # sound change sees through the boundary: the t before E *ika is before
    # an *i, so it is t-i, and x's tapacika is the ending E as y's tapate is
    params = _fronting(opaque=False)
    assert tokenizer(params, 'y')('tapate') == {'t a p a t-i E'}
    assert tokenizer(params, 'x')('tapacika') == {'t a p a t-i i k a', 't a p a t-i E'}


def test_an_opaque_listed_morph_shows_them_only_its_whole_proto_form():
    # as if analogy had levelled the stem: the t before E is not before an *i
    params = _fronting(opaque=True)
    assert tokenizer(params, 'y')('tapate') == {'t a p a t E'}
    assert tokenizer(params, 'x')('tapacika') == {'t a p a t-i i k a'}


def test_opaque_is_read_and_written_with_the_morph():
    xml = XML.replace('<morph id="O" slot="PFX" function="around">',
                      '<morph id="O" slot="PFX" function="around" opaque="yes">')
    m = morphology.read_morphology(ET.fromstring(xml))
    assert [x.opaque for x in m.morphs] == [True, False, False]
    parent = ET.Element('tableOfCorr')
    morphology.morphology_element(parent, m, ET)
    assert [e.get('opaque') for e in parent.iter('morph')] == ['yes', None, None]


def test_a_prefix_s_listed_reflex_is_matched_where_the_canon_puts_a_prefix():
    y = tokenizer(parameters(morph=affixes(PA=['su'])), 'y')
    assert y('sutapa') == {'PA t a p a'}
    # nor in the middle of a word nor at its end: no prefix goes there
    assert y('tasupa') == set() and y('tapasu') == set()


def test_a_suffix_s_listed_reflex_is_matched_inside_a_word_or_at_its_end():
    y = tokenizer(parameters(morph=affixes(DIM=['si'])), 'y')
    assert y('tapasiti') == {'t a p a DIM t i'}
    assert y('tapasi') == {'t a p a DIM'}
    assert y('sitapa') == set()                       # no suffix before the root


def test_listed_affixes_may_follow_one_another():
    y = tokenizer(parameters(morph=affixes(PA=['su'], DIM=['si'], INF=['so'])), 'y')
    assert y('sutapasiso') == {'PA t a p a DIM INF'}
    assert y('tapasosi') == set()                     # the ending before the suffix


def test_a_form_whose_listed_morph_the_canon_cannot_place_says_so():
    params = parameters(morph=affixes(DIM=['si']))
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms['y'], next_map, blocked)
    statistics = RE.Statistics()
    assert tokenize('sitapa', statistics) == set()
    assert statistics._pending_failure_reasons == ['*katapa: the morph canon has no place for DIM']


def test_a_listed_suffix_inside_a_word_joins_a_set():
    entries = {'x': [('tapakati', 'to tap a little')], 'y': [('tapasiti', 'to tap a little')]}
    words, _ = run(entries, affixes(DIM={'x': ['ka'], 'y': ['si']}))
    assert [(w.glyphs, sorted(f'{a.language} {a.glyphs}' for a in w.attested_support))
            for w in words] == [('tapakati', ['x tapakati', 'y tapasiti'])]
    # x's cell blank: its regular *ka is the morph too, one set either way
    words, families = run(entries, affixes(DIM=['si']))
    assert [(w.glyphs, sorted(f'{a.language} {a.glyphs}' for a in w.attested_support))
            for w in words] == [('tapakati', ['x tapakati', 'y tapasiti'])]
    (stem,) = family_of(families, 'stem', 'y tapasiti')
    assert stem.display == 'tapa-ka-' and members(stem) == ['x tapakati', 'y tapasiti']


class _Set:
    """A set as the morph index sees it."""
    def __init__(self, correspondences):
        self.correspondences, self.attested_support = correspondences, frozenset()


def test_the_morph_index_has_the_sets_each_morph_is_in():
    m = with_listed(y=['su'])
    t = table()
    (inf,) = m.listed_correspondences(t.correspondences)
    inf_morph, dim, nom = next(x for x in m.morphs if x.id == 'INF'), m.morphs[0], m.morphs[2]
    tapati, listed, tapakapa = (_Set(cs_of('tapati', t)), _Set(cs_of('tapa', t) + (inf,)),
                                _Set(cs_of('tapakapa', t)))
    index = morphology.morph_index(m, [tapati, listed, tapakapa])
    # a regular *ti where the canon puts an ending, and the listed one, are INF
    assert index[inf_morph] == {tapati, listed}
    assert index[dim] == {tapakapa} and index[nom] == {tapakapa}
    assert inf_morph.brief_summary() == 'Morph: INF: END *ti (infinitive)'
    assert Morph('DIM', 'SFX', '', '', {}).brief_summary() == 'Morph: DIM: SFX no proto-form'


def test_a_run_s_statistics_index_the_morphs_of_its_sets():
    params = parameters(morph=with_listed(y=['su']))
    lexicons = [RE.Lexicon('x', [RE.ModernForm('x', 'tapati', 'to tap', 'x.0')]),
                RE.Lexicon('y', [RE.ModernForm('y', 'tapasu', 'to tap', 'y.0')])]
    word_sets, statistics = RE.batch_upstream(lexicons, params, False, True, None)
    forms = [RE.ProtoForm('P', cs, support, attested, mel) for cs, support, attested, mel in word_sets]
    RE.Lexicon('P', forms, statistics).finalize_statistics(params)
    used = {m.id: sorted(f.glyphs for f in sets) for m, sets in statistics.morph_index.items() if sets}
    assert used == {'INF': ['tapati']}


# ── families ────────────────────────────────────────────────────────────────────

def run(entries, morph=None, rows=()):
    """The word sets and the families of a project with lexicons
    {language: [(form, gloss)]} (and rows, as table has them)."""
    params = parameters(rows, morph=morph)
    lexicons = [RE.Lexicon(lg, [RE.ModernForm(lg, f, g, f'{lg}.{i}')
                                for i, (f, g) in enumerate(forms)])
                for lg, forms in entries.items()]
    word_sets, statistics = RE.batch_upstream(lexicons, params, False, True, None)
    words = [types.SimpleNamespace(attested_support=s[2], correspondences=s[0], glyphs=
                                   RE.correspondences_as_proto_form_string(s[0]))
             for s in word_sets]
    return words, morphology.families(params.morphology, statistics, words, None, False)


def test_a_run_says_what_it_is_doing_as_it_goes():
    # REgtk shows it beside its spinner: a language at a time, the sets,
    # then each level of families, named as the morphology names them
    said = []
    params = parameters()
    lexicons = [RE.Lexicon(lg, [RE.ModernForm(lg, f, 'g', f'{lg}.{i}')
                                for i, f in enumerate(forms)])
                for lg, forms in {'x': ['tapati'], 'y': ['tapapa']}.items()]
    word_sets, statistics = RE.batch_upstream(lexicons, params, False, True, None, said.append)
    morphology.families(params.morphology, statistics, [], None, False, progress=said.append)
    assert said == ['Parsing x', 'Parsing y', 'Making sets', 'Stem families', 'Root families']


def members(family):
    return sorted(f'{a.language} {a.glyphs}' for a in family.attested)


def family_of(families, level, form):
    language, glyphs = form.split(None, 1)
    return [f for f in families[level]
            if any(a.language == language and a.glyphs == glyphs for a in f.attested)]


def test_a_family_s_alternatives_are_other_reconstructions_not_the_word_undivided():
    # tapati is tapa-ti, or tapati with no ending: the stem *tapati has the
    # same reflexes as *tapa-, but it is the same word undivided
    _, families = run({'x': [('tapati', 'to tap')], 'y': [('tapati', 'to tap')]})
    (stem,) = families['stem']
    assert stem.display == 'tapa-' and stem.alternatives == []
    # another key analysed as far as the family's is another reconstruction
    # of it, and is kept, once; one analysed less is left out
    family = morphology.Family('stem', 'k', 'tapa-', [], frozenset(), None)
    best = {'k': (None, 'AB'), 'l': (None, 'AB'), 'm': (None, 'AB'), 'n': (None, 'A')}
    show = {'k': 'tapa-', 'l': 'tapo-', 'm': 'tapo-', 'n': 'tapati'}.get
    sets = [(key,) for key in 'lmn']
    assert morphology.alternatives(family, sets, best, show) == [('l', 'tapo-')]


def test_families_are_in_the_order_of_their_letters():
    # not the hyphens, the * or √, nor the diacritics (ǫ is an o, not after z)
    keys = ['√krǫgl', 'o-krǫgl-', 'krug-', 'krok-', 'kuku-', 'oba-', '√bort']
    assert sorted(keys, key=morphology.sort_key) == [
        '√bort', '√krǫgl', 'krok-', 'krug-', 'kuku-', 'oba-', 'o-krǫgl-']


def test_inflected_forms_of_one_stem_are_a_family():
    words, families = run({'x': [('tapati', 'to tap')], 'y': [('tapapa', 'a tap')]})
    assert words == []                       # no word set: the endings differ
    (family,) = family_of(families, 'stem', 'x tapati')
    assert family.display == 'tapa-'
    assert members(family) == ['x tapati', 'y tapapa']
    assert family.joined == family.attested  # in no word set


def test_a_family_means_its_reflexes_glosses_the_commonest_first():
    _, families = run({'x': [('tapati', 'tap'), ('tapapa', 'pat')], 'y': [('tapapa', 'tap')]})
    (family,) = family_of(families, 'stem', 'x tapati')
    assert morphology.family_meaning(family) == (['tap', 'pat'], False)
    assert morphology.meaning_text(['a', 'b', 'c'], most=2) == 'a, b, …'
    # glosses with commas in them are kept apart (HALE73's √ri)
    assert morphology.meaning_text(['in, inside of', 'in, to', 'into']) == 'in, inside of; in, to; into'
    # a MEL it was grouped by does not say what it means: a broad one has
    # glosses no reflex has (HALE73's ¹apa "father", by "épais, fat, father, …")
    family.mel = types.SimpleNamespace(id='m1', glosses=['épais', 'fat', 'pat', 'tap'])
    assert morphology.family_meaning(family) == (['tap', 'pat'], False)


def test_a_family_whose_reflexes_share_no_gloss_says_its_meanings_differ():
    _, families = run({'x': [('tapati', 'to tap')], 'y': [('tapapa', 'a tap')]})
    (family,) = family_of(families, 'stem', 'x tapati')
    assert morphology.family_meaning(family) == (['a tap', 'to tap'], True)
    assert morphology.in_no_set(family) == family.attested


def test_a_family_whose_sets_share_no_gloss_says_its_meanings_differ():
    # as SLAVIC's *my-: *my "we" and *myti "to wash", each set's reflexes
    # sharing its gloss
    _, families = run({'x': [('tapati', 'to tap'), ('tapapa', 'a pat')],
                       'y': [('tapati', 'to tap'), ('tapapa', 'a pat')]})
    (family,) = family_of(families, 'stem', 'x tapati')
    assert len(family.children) == 2
    assert morphology.family_meaning(family) == (['a pat', 'to tap'], True)
    # a reflex in no set that shares a gloss with a set joins its word
    _, families = run({'x': [('tapati', 'to tap'), ('tapapa', 'to tap')],
                       'y': [('tapati', 'to tap')]})
    (family,) = family_of(families, 'stem', 'x tapati')
    assert morphology.family_meaning(family) == (['to tap'], False)
    # glosses are compared by their senses
    assert morphology.senses('this, that') == {'this', 'that'}
    assert morphology.senses('Long (time)') == {'long'}
    assert morphology.senses('head (archaic or poetic') == {'head'}
    _, families = run({'x': [('tapati', 'this, that'), ('tapapa', 'this')],
                       'y': [('tapati', 'this, that')]})
    (family,) = family_of(families, 'stem', 'x tapati')
    assert morphology.family_meaning(family)[1] is False


def test_a_root_family_holds_the_stem_families():
    words, families = run({'x': [('tapati', 'to tap'), ('tapakati', 'to tap a little')],
                           'y': [('tapapa', 'a tap'), ('tapakapa', 'a little tap')]})
    stems = sorted(f.display for f in families['stem'])
    assert 'tapa-' in stems and 'tapa-ka-' in stems
    (root,) = [f for f in families['root'] if f.display == '√tapa']
    assert members(root) == ['x tapakati', 'x tapati', 'y tapakapa', 'y tapapa']
    assert sorted(c.display for c in root.children) == ['tapa-', 'tapa-ka-']
    assert morphology.groups(root) == 2
    assert not root.joined


def tapapa():
    """(morphology, families) of x and y tapapa "eye", and x papa "father":
    tapapa is tapa-pa or ta-papa, and nothing in the morphology says which."""
    morph = a_morphology(canon='PFX? ROOT END?',
                         morphs=[Morph('TA', 'PFX', 'prefix ta-', 'ta', {}),
                                 Morph('NOM', 'END', 'nominative', 'pa', {})],
                         shapes={ROOT: '...+'})
    _, families = run({'x': [('tapapa', 'eye'), ('papa', 'father')],
                       'y': [('tapapa', 'eye')]}, morph=morph)
    return morph, families


def test_a_root_family_takes_a_form_by_every_analysis():
    # tapapa is in √tapa, and in √papa with x papa "father" (as SLAVIC's
    # oko, ok-o or o-ko, is in √ok and in √ko with bcs ko "who"). √papa
    # says it has tapapa as ta-papa, so the look-alike shows as one.
    morph, families = tapapa()
    (stem,) = family_of(families, 'stem', 'x tapapa')
    assert stem.display == 'tapa-'
    assert sorted(r.display for r in family_of(families, 'root', 'x tapapa')) == [
        '√papa', '√tapa']
    (papa,) = family_of(families, 'root', 'x papa')
    assert members(papa) == ['x papa', 'x tapapa', 'y tapapa']
    (how,) = [analysis for form, (_, analysis) in papa.how.items()
              if form.language == 'x' and form.glyphs == 'tapapa']
    assert [(slot, end - start) for (slot, _, start, end) in how] == [('PFX', 2), ('ROOT', 4)]


def test_a_family_has_every_analysis_that_puts_a_reconstruction_in_it():
    morph, families = tapapa()
    (stem,) = family_of(families, 'stem', 'x tapapa')
    ((cs, found),) = stem.splits.items()
    assert [morph.display(cs, analysis) for analysis in found] == ['tapa-pa', 'ta-papa', 'tapapa']
    assert stem.analyses[cs] is found[0]        # the one it is shown by


def test_a_stem_in_a_root_is_shown_by_the_analysis_that_puts_it_in_both():
    # the stem *tapa- ~ *ta-papa is in √tapa as tapa-pa and in √papa as
    # ta-papa (as SLAVIC's *ok-, oko, is *o-ko in √ko): its key and its
    # set are shown so there
    morph, families = tapapa()
    (stem,) = family_of(families, 'stem', 'x tapapa')
    roots = {root.display: root for root in family_of(families, 'root', 'x tapapa')}
    ((_, proto_forms),) = morphology.word_sets(stem)
    assert morphology.keys_under(stem, roots['√papa'], morph) == ['ta-papa']
    assert [shown[:2] for shown in morphology.set_shown(stem, proto_forms, morph, roots['√papa'])] == [
        ('ta-papa', ['prefix ta-'])]
    assert morphology.keys_under(stem, roots['√tapa'], morph) == ['tapa-']
    assert [shown[:2] for shown in morphology.set_shown(stem, proto_forms, morph, roots['√tapa'])] == [
        ('tapa-pa', ['nominative'])]
    # by itself, the stem is shown as it is in the Stems
    assert [shown[:2] for shown in morphology.set_shown(stem, proto_forms, morph)] == [
        ('tapa-pa', ['nominative'])]


def compounds():
    """(morphology, families) of x and y kapa "foot" and kapa tiku
    "stamp", x tiku "fall" and y kapa puti "knee" (as HALE73's ³pali,
    ³pali ⁴pjoba, ⁴pja-lə, ³pəle ²puʈi): a morphology of ROOT SFX?, whose
    root families hold the word sets (HALE73's ROOT SFX*)."""
    morph = a_morphology(canon='ROOT SFX?', kinds={},
                         morphs=[Morph('DIM', 'SFX', 'diminutive', 'ka', {})])
    _, families = run({'x': [('kapa', 'foot'), ('kapa tiku', 'stamp'), ('tiku', 'fall')],
                       'y': [('kapa', 'foot'), ('kapa tiku', 'stamp'), ('kapa puti', 'knee')]},
                      morph=morph)
    return morph, families


def test_a_compound_is_in_the_family_of_each_of_its_roots_and_its_own_inside_them():
    # kapa tiku is in √kapa and in √tiku, as STEDT has it; its own family,
    # keyed by its roots, a √ before each, is held in each of theirs as a
    # stem family is in its root's, and is not listed among them
    morph, families = compounds()
    roots = {f.display: f for f in families['root']}
    assert sorted(roots) == ['√kapa', '√tiku']
    kapa, tiku = roots['√kapa'], roots['√tiku']
    (compound,) = morphology.compounds_in(kapa)
    assert morphology.compounds_in(tiku) == [compound]
    assert compound.compound and compound.display == '√kapa √tiku'
    assert morphology.kind_of(compound) == 'compound' and morphology.kind_of(kapa) == 'root'
    assert members(compound) == ['x kapa tiku', 'y kapa tiku']
    assert [w.glyphs for w in compound.children] == ['kapa tiku']
    # √kapa holds the set *kapa beside it, and joins y kapa puti, a compound
    # of one language, which makes no family of its own
    assert [c.glyphs for c in kapa.children if not isinstance(c, morphology.Family)] == ['kapa']
    assert members(types.SimpleNamespace(attested=kapa.joined)) == ['y kapa puti']
    assert members(types.SimpleNamespace(attested=tiku.joined)) == ['x tiku']
    # in each root's family it is shown by its roots, and its set by the
    # analysis that puts it in both
    assert morphology.keys_under(compound, kapa, morph) == ['√kapa √tiku']
    ((_, proto_forms),) = morphology.word_sets(compound)
    assert [s[0] for s in morphology.set_shown(compound, proto_forms, morph, tiku)] == ['kapa tiku']
    assert morphology.interesting(tiku) and morphology.groups(kapa) == 2


def test_a_compound_s_family_is_written_once_and_held_by_its_roots():
    morph, families = compounds()
    root = ET.Element('sets')
    morphology.families_element(root, families, morph, lambda proto_form: None, ET)
    (level,) = root.iter('level')
    assert level.get('families') == '2'
    by_key = {f.get('key'): f for f in level.iter('family')}
    assert sorted(by_key) == ['√kapa', '√kapa √tiku', '√tiku']
    compound = by_key['√kapa √tiku']
    assert compound.get('compound') == 'yes'
    for key in ('√kapa', '√tiku'):
        assert [m.get('ref') for m in by_key[key].iter('member')] == [compound.get('id')]
    notes = morphology.summary(families)
    assert notes == ['root level: 2 families, and 1 compound in them, 1 of them group more '
                     'than one set; 2 reflexes are in a family but in no set below it']


def test_a_word_one_reading_has_as_a_particle_is_no_root_s_in_another(monkeypatch):
    # x u is *u or *o: x tapati ku is *tapa-ti ku, REFL a word of its own, or
    # *tapati ko, a compound of a root *ko; it is in no √ko with y ko, as
    # bcs bojati se, *boj-a-ti sę, is in no √se as *boj-a-ti se
    entries = {'x': [('tapati ku', 'to tapa oneself')], 'y': [('ko', 'a ko'), ('tapati', 'to tapa')]}
    rows = [('o', '', 'V', 'o', 'u', 'o')]
    _, families = run(entries, morph=with_refl('affix word'), rows=rows)
    assert family_of(families, 'root', 'y ko') == []
    assert family_of(families, 'root', 'x tapati ku')
    # (were its readings each judged alone, it would be)
    monkeypatch.setattr(morphology, 'rootless_words', lambda analyses: set())
    _, families = run(entries, morph=with_refl('affix word'), rows=rows)
    assert [members(f) for f in family_of(families, 'root', 'y ko')] == [['x tapati ku', 'y ko']]


def test_a_split_refines_itself_and_the_splits_it_divides_further():
    R, E, S, P = (ROOT, None), ('END', 'NOM'), ('SFX', 'DIM'), ('PFX', 'TA')
    assert morphology.refines((R, E), (R, E))
    assert morphology.refines((R, S, E), (R, E))        # *mat-ŭk-a, *matk-a
    assert morphology.refines((R, E), (R,))             # *tapa-ki, *tapaki undivided
    assert morphology.refines((P, R, S, E), (P, R, E))
    assert not morphology.refines((R,), (R, E))
    assert not morphology.refines((R, E), (P, R))       # *ok-o, *o-ko
    assert not morphology.refines((P, R), (R, E))
    assert not morphology.refines((R, E, R), (R, E))    # two roots: only itself


def test_a_form_in_a_set_is_in_the_families_only_by_its_set_s_reconstruction():
    # x k is *k or *q, y's only *k: x kapa, in the set *kapa with y kapa, is
    # not also *qa-pa, in a stem family *qa- with y qati (as SLAVIC's bcs
    # oblak, in *obolkŭ, was not to be *o-blak-ŭ beside rus óblako)
    entries = {'x': [('kapa', 'a cloud')], 'y': [('kapa', 'a cloud'), ('qati', 'to cloud')]}
    words, families = run(entries, rows=[('q', '', 'C', 'q', 'k', 'q')])
    assert [(w.glyphs, members(types.SimpleNamespace(attested=w.attested_support)))
            for w in words] == [('kapa', ['x kapa', 'y kapa'])]
    assert family_of(families, 'stem', 'y qati') == []
    (stem,) = family_of(families, 'stem', 'x kapa')
    assert stem.display == 'ka-' and stem.children == words


def test_a_word_set_is_a_child_of_its_stem_family():
    words, families = run({'x': [('tapati', 'to tap'), ('tapapa', 'a tap')],
                           'y': [('tapati', 'to tap')]})
    assert [w.glyphs for w in words] == ['tapati']
    (family,) = [f for f in families['stem'] if f.display == 'tapa-']
    assert members(family) == ['x tapapa', 'x tapati', 'y tapati']
    assert family.children == words
    assert members(types.SimpleNamespace(attested=family.joined)) == ['x tapapa']


# Allomorphs, rows with one ID (INF *ti, INF *ki): the stem decides which
# it takes, so a stem family holds one

def with_allomorphs(*morphs):
    return a_morphology(morphs=[Morph('DIM', 'SFX', 'diminutive', 'ka', {}),
                                Morph('INF', 'END', 'infinitive', 'ti', {}),
                                Morph('NOM', 'END', 'nominative', 'pa', {})] + list(morphs))


def test_a_stem_takes_one_allomorph_of_its_ending():
    # tapa-ti and tapa-ki are two stems *tapa-, as SLAVIC's *te-ti 'cut' and
    # *te-tʹi 'flow'; the NOM tapapa, which has neither, may be either's
    _, families = run({'x': [('tapati', 'to cut'), ('tapaki', 'to flow'), ('tapapa', 'a cut')],
                       'y': [('tapati', 'to cut'), ('tapaki', 'to flow')]},
                      with_allomorphs(Morph('INF', 'END', 'infinitive', 'ki', {})))
    assert sorted((f.display, members(f)) for f in families['stem']) == [
        ('tapa- (INF *ki)', ['x tapaki', 'x tapapa', 'y tapaki']),
        ('tapa- (INF *ti)', ['x tapapa', 'x tapati', 'y tapati'])]
    # the root's stems choose their own endings: one root
    (root,) = families['root']
    assert root.display == '√tapa'
    assert members(root) == ['x tapaki', 'x tapapa', 'x tapati', 'y tapaki', 'y tapati']


def test_a_root_takes_one_allomorph_of_its_suffix():
    # DIM *ka and *ku: the root decides; tapa-ka-ti and tapa-ku-ti are two roots
    _, families = run({'x': [('tapakati', 'to tap a little'), ('tapakuti', 'to pat a little')],
                       'y': [('tapakati', 'to tap a little'), ('tapakuti', 'to pat a little')]},
                      with_allomorphs(Morph('DIM', 'SFX', 'diminutive', 'ku', {})))
    roots = sorted((f.display, members(f)) for f in families['root'])
    assert ('√tapa (DIM *ka)', ['x tapakati', 'y tapakati']) in roots
    assert ('√tapa (DIM *ku)', ['x tapakuti', 'y tapakuti']) in roots
    assert '√tapa' not in [f.display for f in families['root']]


def test_a_key_whose_allomorphs_take_the_same_forms_is_not_split():
    # y's -su is either allomorph (as rus -ij is ADJ.LONG *ŭjĭ or *ĭjĭ):
    # one family, its forms read by the allomorph whose row comes first
    entries = {'x': [('tapapa', 'a tap')], 'y': [('tapasu', 'to tap'), ('tapapa', 'a tap')]}
    for first, second in (('ti', 'ki'), ('ki', 'ti')):
        _, families = run(entries, a_morphology(morphs=[
            Morph('INF', 'END', 'infinitive', first, {'y': ['su']}),
            Morph('INF', 'END', 'infinitive', second, {'y': ['su']}),
            Morph('NOM', 'END', 'nominative', 'pa', {})]))
        (stem,) = families['stem']
        assert stem.display == 'tapa-' and members(stem) == ['x tapapa', 'y tapapa', 'y tapasu']
        (cs, _), = [how for form, how in stem.how.items() if form.glyphs == 'tapasu']
        assert cs[-1].proto_form == first


def test_variants_any_stem_takes_are_morphs_of_their_own_and_block_nothing():
    # INF.KI: another ID, the same function
    _, families = run({'x': [('tapati', 'to tap'), ('tapaki', 'to tap')],
                       'y': [('tapati', 'to tap'), ('tapaki', 'to tap')]},
                      with_allomorphs(Morph('INF.KI', 'END', 'infinitive', 'ki', {})))
    (stem,) = family_of(families, 'stem', 'x tapaki')
    assert stem.display == 'tapa-'
    assert members(stem) == ['x tapaki', 'x tapati', 'y tapaki', 'y tapati']


def test_without_allomorphs_nothing_is_split():
    m = with_allomorphs()
    assert morphology.allomorphic(m) == frozenset()
    assert morphology.allomorph_choices([frozenset({('INF', 'ti')})]) == []
    choices = morphology.allomorph_choices([frozenset({('INF', 'ti')}), frozenset({('INF', 'ki')})])
    assert sorted(map(sorted, choices)) == [[('INF', 'ki')], [('INF', 'ti')]]
    assert morphology.agrees(frozenset(), choices[0])
    assert morphology.choice_text(frozenset({('INF', 'tʹi')})) == 'INF *tʹi'


def sets_xml(entries, params=None):
    """The sets XML (as REcli and REwww write it) of a run of a project with
    lexicons {language: [(form, gloss)]}, by params (parameters())."""
    params = params or parameters()
    lexicons = {lg: RE.Lexicon(lg, [RE.ModernForm(lg, f, g, f'{lg}.{i}')
                                    for i, (f, g) in enumerate(forms)])
                for lg, forms in entries.items()}
    B = RE.upstream_tree('P', {'P': list(entries)}, {'P': params}, lexicons, False, None)
    RE.add_families(B, params, None, False)
    B.statistics.is_tree = False
    B.isolates_dict = RE.extract_isolates(B)
    B.isolates = sorted(B.isolates_dict, key=lambda x: x.language)
    B.failures = sorted(B.statistics.failed_parses, key=lambda x: x.language)
    return serialize.create_xml_sets(B, list(entries), False)


def test_the_sets_xml_has_the_families_after_the_sets_holding_them_by_id():
    root = sets_xml({'x': [('tapati', 'to tap'), ('tapapa', 'a tap'),
                           ('tapakati', 'to tap a little'), ('kuputi', 'to cook')],
                     'y': [('tapati', 'to tap'), ('tapakapa', 'a little tap'),
                           ('kuputi', 'to cook')]})
    assert [c.tag for c in root][2:4] == ['sets', 'families']
    set_ids = {s.findtext('pfm'): s.findtext('id') for s in root.find('sets')}
    levels = root.find('families').findall('level')
    # a level for each above the word, the finest first, with the slots it sets aside
    assert [(lv.get('name'), lv.get('drops')) for lv in levels] == [
        ('stem', 'END'), ('root', 'SFX')]
    stems = {f.get('key'): f for f in levels[0]}
    assert sorted(stems) == ['*kupu-', '*tapa-', '*tapa-ka-']
    tapa = stems['*tapa-']
    assert tapa.get('id').startswith('stem.') and tapa.get('languages') == 'x y'
    assert tapa.get('reflexes') == '3' and tapa.get('single') is None
    assert tapa.findtext('meaning') == 'to tap, a tap'
    # its set, by its id in <sets>, with the analysis that puts it here
    (held,) = tapa.findall('set')
    assert held.get('ref') == set_ids['tapati']
    assert [(a.text, a.get('fn')) for a in held] == [('tapa-ti', 'infinitive')]
    # the reflex in no set, joined by its reconstruction
    (joined,) = tapa.findall('joined')
    assert [(a.text, a.get('fn')) for a in joined.findall('analysis')] == [
        ('tapa-pa', 'nominative')]
    assert [(r.findtext('lg'), r.findtext('lx'), r.findtext('gl')) for r in
            joined.findall('rfx')] == [('x', 'tapapa', 'a tap')]
    assert stems['*tapa-ka-'].find('meaning').get('differ') == 'yes'
    # one set and nothing else: a view may hide it
    assert stems['*kupu-'].get('single') == 'yes'
    # a root holds its stems by their ids
    (tap_root,) = [f for f in levels[1] if f.get('key') == '√tapa']
    assert [(m.get('ref'), m.get('key')) for m in tap_root.findall('member')] == [
        (tapa.get('id'), '*tapa-'), (stems['*tapa-ka-'].get('id'), '*tapa-ka-')]
    assert tap_root.get('reflexes') == '5'
    # a root that is all of one stem says so
    (cook_root,) = [f for f in levels[1] if f.get('key') == '√kupu']
    assert cook_root.get('single') == 'yes'
    assert [m.get('same') for m in cook_root.findall('member')] == ['yes']


def test_a_sets_xml_with_no_morphology_has_no_families():
    params = parameters()
    params.morphology = None
    root = sets_xml({'x': [('tapati', 'to tap')], 'y': [('tapati', 'to tap')]}, params)
    assert root.find('sets') is not None and root.find('families') is None


def test_the_summary_counts_the_families():
    _, families = run({'x': [('tapati', 'to tap')], 'y': [('tapapa', 'a tap')]})
    (stem, root) = morphology.summary(families)
    assert stem.startswith('stem level: ')
    assert root.startswith('root level: ')


def test_saving_a_table_on_the_web_keeps_its_morphology(client, tmp_path):
    # the web's table editor does not edit the morphology: it keeps it
    import routes
    path = tmp_path / 'P.correspondences.xml'
    root = ET.fromstring(XML)
    ET.SubElement(ET.SubElement(root, 'parameters'), 'canon', value='(CV)+')
    path.write_bytes(ET.tostring(root, encoding='utf-8'))
    with routes._runs_lock:
        routes._runs['morph-test'] = {'id': 'morph-test', 'project': 'P', 'status': 'done',
                                      'files': {'recon': [str(path)]}}
    try:
        r = client.post('/api/save_toc/morph-test',
                        json={'fields': {'canon': '(CV)+'}, 'dialects': [],
                              'file_path': str(path)})
        assert r.get_json().get('ok'), r.get_json()
    finally:
        with routes._runs_lock:
            routes._runs.pop('morph-test', None)
    saved = morphology.read_morphology(ET.parse(str(path)).getroot())
    assert describe(saved) == describe(morphology.read_morphology(ET.fromstring(XML)))


# ── families on the web ─────────────────────────────────────────────────────────

FAMILY_ENTRIES = {'x': [('tapati', 'to tap'), ('tapapa', 'a tap'),
                        ('tapakati', 'to tap a little'), ('kuputi', 'to cook')],
                  'y': [('tapati', 'to tap'), ('tapakapa', 'a little tap'),
                        ('kuputi', 'to cook')]}


def families_page(root, level=None):
    """REwww's Families view (families2html.xsl) of a sets XML, parsed."""
    import xslt
    html = xslt.xml_to_html_from_tree(ET.ElementTree(root), 'families2html.xsl',
                                      {'level': level} if level else None)
    return ET.fromstring(html.encode('utf-8'), ET.HTMLParser(encoding='utf-8'))


def text_of(element):
    return ' '.join(''.join(element.itertext()).split())


def family_div(page, key):
    (fam,) = [f for f in page.iter('div') if f.get('class') == 'fam'
              and f.findtext(".//span[@class='fam-key']") == key]
    return fam


def test_the_families_view_shows_the_coarsest_level_first_each_family_holding_the_level_below():
    root = sets_xml(FAMILY_ENTRIES)
    set_ids = {s.findtext('pfm'): s.findtext('id') for s in root.find('sets')}
    page = families_page(root)
    (view,) = page.xpath("//div[@class='fam-view']")
    assert view.get('data-level') == 'root'
    # a button for each level, the coarsest first, with its count of families
    buttons = page.xpath('//button[@data-fam-level]')
    assert [(b.get('data-fam-level'), text_of(b)) for b in buttons] == [
        ('root', 'Roots 2'), ('stem', 'Stems 3')]
    assert 'active' in buttons[0].get('class').split()
    assert 'Hide roots with only one stem' in text_of(page.xpath("//label[@class='fam-check']")[0])
    tap = family_div(page, '√tapa')
    assert tap.get('data-single') is None
    assert text_of(tap.xpath(".//span[@class='fam-counts']")[0]) == '5 reflexes in 2 languages'
    # its stems, each with its sets (their reflexes from <sets>) and its
    # reflexes in no set
    stems = tap.xpath(".//div[@class='fam-member']")
    assert [m.findtext(".//span[@class='fam-member-key']") for m in stems] == [
        '*tapa-', '*tapa-ka-']
    (line,) = stems[0].xpath(".//div[@class='fam-set']")
    (link,) = line.xpath(".//a[@class='fam-set-link']")
    assert link.get('data-set-num') == set_ids['tapati']
    assert text_of(line) == f"{set_ids['tapati']} *tapa-ti infinitive · x tapati, y tapati"
    (joined,) = stems[0].xpath(".//div[@class='fam-joined']")
    assert text_of(joined) == '+ *tapa-pa nominative · x tapapa (in no set)'
    # a root that is all of one stem shows its sets as its own, and may be hidden
    cook = family_div(page, '√kupu')
    assert cook.get('data-single') == 'yes'
    assert cook.xpath(".//div[@class='fam-member']") == []
    assert len(cook.xpath(".//div[@class='fam-set']")) == 1


def test_the_families_view_shows_the_level_asked_for():
    root = sets_xml(FAMILY_ENTRIES)
    page = families_page(root, 'stem')
    assert page.xpath("//div[@class='fam-view']/@data-level") == ['stem']
    assert 'Hide stems with only one set' in text_of(page.xpath("//label[@class='fam-check']")[0])
    assert family_div(page, '*tapa-ka-').xpath(".//span[@class='fam-differ']")
    # a level the run does not have: the coarsest
    assert families_page(root, 'word').xpath("//div[@class='fam-view']/@data-level") == ['root']


def test_a_set_s_other_analyses_fold_behind_n_more():
    root = sets_xml(FAMILY_ENTRIES)
    analysis = root.find(".//family[@key='*tapa-']/set/analysis")
    for other in ('tap-ati', 'ta-pati'):
        ET.SubElement(analysis.getparent(), 'analysis', fn='other').text = other
    page = families_page(root, 'stem')
    line = family_div(page, '*tapa-').xpath(".//div[@class='fam-set']")[0]
    (more,) = line.xpath(".//button[@class='fam-more']")
    assert text_of(more) == '… 2 more' and more.get('data-more') == '2'
    (folded,) = line.xpath(".//div[@class='fam-more-list']")
    assert [text_of(d) for d in folded] == ['*tap-ati other', '*ta-pati other']


def test_a_run_with_no_morphology_has_no_families_to_show():
    params = parameters()
    params.morphology = None
    root = sets_xml({'x': [('tapati', 'to tap')], 'y': [('tapati', 'to tap')]}, params)
    assert 'no morphology' in text_of(families_page(root))


def test_the_web_serves_a_run_s_families_and_says_it_has_them(client, tmp_path, monkeypatch):
    import json
    import routes
    sets_file = tmp_path / 'P.r1.sets.xml'
    sets_file.write_bytes(ET.tostring(sets_xml(FAMILY_ENTRIES), encoding='utf-8'))
    monkeypatch.setitem(routes._runs, 'fam-run', {
        'id': 'fam-run', 'project': 'P', 'status': 'done', 'log': [], 'error': None,
        'has_families': True, 'files': {'sets': str(sets_file)}})
    assert client.get('/api/poll/fam-run').get_json()['has_families'] is True
    html = client.get('/api/tab/fam-run/families?level=stem').get_data(as_text=True)
    assert 'data-level="stem"' in html and '*tapa-ka-' in html
    assert 'data-level="root"' in client.get('/api/tab/fam-run/families').get_data(as_text=True)
    # a run loaded from the history keeps the flag it was saved with
    monkeypatch.setattr(routes, '_runs', {})
    monkeypatch.setattr(routes.runlog, 'get_run', lambda run_id: {
        'run_id': run_id, 'project': 'P', 'run_name': 'r1', 'params': {},
        'has_families': True, 'files': {'sets': str(sets_file)}})
    loaded = client.post('/api/load_run', data=json.dumps({'run_id': 'hist'}),
                         content_type='application/json').get_json()
    assert loaded['has_families'] is True


def test_browse_offers_a_sets_file_s_families_a_view_for_each_level(tmp_path):
    import browse
    sets_file = tmp_path / 'P.r1.sets.xml'
    sets_file.write_bytes(ET.tostring(sets_xml(FAMILY_ENTRIES), encoding='utf-8'))
    views = browse.classify(str(sets_file))[2]
    assert [(v['key'], v['label']) for v in views][-2:] == [
        ('families-root', 'Roots'), ('families-stem', 'Stems')]
    page = ET.fromstring(browse.render(str(sets_file), 'families-stem').encode('utf-8'),
                         ET.HTMLParser(encoding='utf-8'))
    assert page.xpath("//div[@class='fam-view']/@data-level") == ['stem']
    # Browse has the levels as its views, and the file need not be the run loaded
    assert page.xpath('//button[@data-fam-level]') == []
    assert page.xpath("//a[@class='fam-set-link']") == []
    assert page.xpath("//span[@class='fam-set-id']")


# ── innovations ─────────────────────────────────────────────────────────────────

USU = Morph('USU', 'SFX', 'hypocoristic', '', {'y': ['-su-']})     # y only; s is no segment
SA = Morph('SA', 'PFX', 'demonstrative', '', {'y': ['sa-']})
SO = Morph('SO', 'END', 'vocative', '', {'y': ['-so']})
NOM = Morph('NOM', 'END', 'nominative', 'a', {})                   # regular


def innovating(*morphs, rows=()):
    """PFX? ROOT SFX? END?: the regular SFX *ka and END *ti (inflection), and
    morphs, innovations; ROOT two segments or more."""
    m = Morphology('PFX? ROOT SFX? END?',
                   [Morph('DIM', 'SFX', '', 'ka', {}), Morph('INF', 'END', '', 'ti', {})]
                   + list(morphs), {'END': 'inflection'}, shapes={ROOT: '..+'})
    return parameters(rows, morph=m)


def reconstructions(params, language, form):
    """{proto-form string} of form."""
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms[language], next_map, blocked)
    return {RE.correspondences_as_proto_form_string(cs) for cs in tokenize(form, RE.Statistics())}


def test_an_innovation_is_read_where_the_canon_places_it_and_adds_nothing_to_the_proto_form():
    params = innovating(USU, SA)
    y = tokenizer(params, 'y')
    assert y('tapasuti') == {'t a p a USU t i'}
    assert reconstructions(params, 'y', 'tapasuti') == {'tapa‹USU›ti'}
    assert y('satapa') == {'SA t a p a'}
    assert reconstructions(params, 'y', 'satapa') == {'‹SA›tapa'}
    assert y('sutapa') == set() and y('tapasa') == set()     # where no suffix, no prefix goes
    # only in the languages that list it
    assert tokenizer(params, 'x')('tapasuti') == set()


def test_an_innovation_is_a_morph_of_its_slot_in_an_analysis():
    params = innovating(USU)
    m = params.morphology
    (usu,) = [c for c in RE.parsing_correspondences(params) if c.id == 'USU']
    cs = cs_of('tapa', params.table) + (usu,) + cs_of('ti', params.table)
    assert shown(m, cs) == ['tapa-‹USU›-ti']
    stem, root = [level for level in m.levels if level.name != morphology.WORD]
    assert shown(m, cs, stem) == ['tapa-‹USU›-'] and shown(m, cs, root) == ['√tapa']
    assert morphology.sort_key('tapa-‹USU›-')[0] == 'tapausu'


def test_the_syllable_canon_does_not_see_an_innovation():
    # (CV)+: *tap‹USU›-a is checked as *tapa, which fits; were USU seen as
    # the CV its reflex is, it would be CVC CV V
    assert tokenizer(innovating(USU, NOM), 'y')('tapsua') == {'t a p USU a'}


def test_an_innovation_s_neighbours_see_no_segment_there():
    # *t before *a is c in y; before USU the t is not before an *a
    params = innovating(USU, NOM, rows=[('t-a', '_a', 'C', 't', 'c', 'c')])
    y = tokenizer(params, 'y')
    assert y('paca') == {'p a t-a a'}
    assert y('pacsua') == set()
    assert y('patsua') == {'p a t USU a'}


def test_a_context_that_names_a_morph_boundary_is_met_at_an_innovation_s_edges():
    # *t before a morph boundary is c in y: an innovation is a morph
    params = innovating(USU, NOM, rows=[('t-', '_-', 'C', 't', 'c', 'c')])
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms['y'], next_map, blocked)
    assert {' '.join(c.id for c in cs) for cs in tokenize('pacsua', RE.Statistics())} == \
        {'p a t- - USU a'}
    # and after it: *a after a morph boundary is e in y
    params = innovating(USU, NOM, rows=[('a-', '-_', 'V', 'a', 'e', 'e')])
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms['y'], next_map, blocked)
    assert {' '.join(c.id for c in cs) for cs in tokenize('patsue', RE.Statistics())} == \
        {'p a t USU - a-'}
    # but not one that names a segment past the boundary: USU has none
    params = innovating(USU, NOM, rows=[('t-a', '_-a', 'C', 't', 'c', 'c')])
    assert tokenizer(params, 'y')('pacsua') == set()


def test_an_innovation_blocks_and_is_blocked_by_nothing():
    # by Panini's principle a correspondence blocks only one with its
    # proto-form: h, y's h after *a with none, does not keep USU from
    # following an *a, nor SO, an ending (_#), USU from ending a word
    params = innovating(USU, SO, rows=[('h', 'a_', '', '', 'h', 'h')])
    y = tokenizer(params, 'y')
    assert y('tapasuti') == {'t a p a USU t i'}
    assert y('tapasu') == {'t a p a USU'}
    assert y('tapaso') == {'t a p a SO'}


def test_the_run_notes_an_innovation_s_reflexes():
    params = innovating(USU, SO)
    notes = [RE.listed_note(c) for c in RE.parsing_correspondences(params)[len(params.table.correspondences):]]
    assert notes == ['listed reflexes of USU (an innovation, no proto-form), where the morph '
                     'canon places it: y su',
                     'listed reflexes of SO (an innovation, no proto-form), at the end of a word: y so']


def test_an_innovation_is_matched_after_the_rules():
    # y z may be an earlier s: the innovation is read in the form the Rules rebuild
    params = innovating(USU)
    params.table.add_rule(RE.Rule.from_row(['z', '', 's', 'z', 'y', '1']))
    lexicon = RE.Lexicon('y', [RE.ModernForm('y', 'tapazuti', 'to tap', 'y.0')])
    projections, _ = RE.project_back([lexicon], params, RE.Statistics())
    assert {RE.correspondences_as_proto_form_string(cs) for cs in projections} == {'tapa‹USU›ti'}


def test_an_innovation_of_one_language_is_found_again_where_its_slot_is_dropped():
    entries = {'x': [('tapati', 'to tap')], 'y': [('tapasuti', 'to tap gently')]}
    words, families = run(entries, innovating(USU).morphology)
    assert words == []          # *tapati and *tapa‹USU›ti are not one word
    assert family_of(families, 'stem', 'y tapasuti') == []
    (root,) = family_of(families, 'root', 'y tapasuti')
    assert root.display == '√tapa' and members(root) == ['x tapati', 'y tapasuti']


def test_an_innovation_languages_share_makes_a_set_of_them():
    shared = Morph('USU', 'SFX', 'hypocoristic', '', {'x': ['si'], 'y': ['su']})
    entries = {'x': [('tapasiti', 'to tap gently')], 'y': [('tapasuti', 'to tap gently')]}
    words, families = run(entries, innovating(shared).morphology)
    assert [(w.glyphs, sorted(f'{a.language} {a.glyphs}' for a in w.attested_support))
            for w in words] == [('tapa‹USU›ti', ['x tapasiti', 'y tapasuti'])]
    (stem,) = family_of(families, 'stem', 'y tapasuti')
    assert stem.display == 'tapa-‹USU›-'
