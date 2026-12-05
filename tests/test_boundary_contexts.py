"""Boundaries in contexts (RE.CONTEXT_BOUNDARIES).

Rules see through a morph boundary, as the tokenizer does, and a clitic or
word boundary ends a phonological word: '#' is met before it, '$' after it.
A context may name a boundary next to the segment it conditions: '-' any
morph boundary, '-k' (right) or 'k-' (left) a morph boundary and k past it,
'=' a clitic boundary. Where the form marks no morph boundary, a table with
a morphology lets the morphology supply one: the reconstruction is made
only if an analysis has a morph boundary there. Without a morphology, only
the boundaries the form marks."""

import pytest

import RE
from morphology import Morph, Morphology, ROOT

LANGUAGE = 'x'


def parameters(rows=(), rules=(), morphology=None):
    """Each of p, t, k, s, z, a, i, u corresponds to itself, plus rows (ID,
    Context, Slot, *, x) and rules (RID, Context, Input, Outcome, Languages,
    Stage); K is p, t, k, s."""
    table = RE.TableOfCorrespondences([LANGUAGE])
    for segment in 'ptkszaiu':
        slot = 'V' if segment in 'aiu' else 'C'
        table.add_correspondence(RE.Correspondence.from_row(
            [segment, '', slot, segment, segment], [LANGUAGE]))
    for row in rows:
        table.add_correspondence(RE.Correspondence.from_row(list(row), [LANGUAGE]))
    for row in rules:
        table.add_rule(RE.Rule.from_row(list(row)))
    canon = RE.SyllableCanon({'V': ['a', 'i', 'u'], 'K': ['p', 't', 'k', 's']},
                             '(C*V)+C*', [], 'constituent')
    return RE.Parameters(table, canon, 'P', None, None, morphology)


def a_morphology():
    """PFX? ROOT END?: the prefix *iz, the endings *pa and *ta; a ROOT has at
    least two segments."""
    return Morphology('PFX? ROOT END?',
                      [Morph('IZ', 'PFX', 'prefix', 'iz', {}),
                       Morph('NOM', 'END', 'nominative', 'pa', {}),
                       Morph('INF', 'END', 'infinitive', 'ta', {})],
                      kinds={'END': 'inflection'}, shapes={ROOT: '..+'})


def reconstructions(form, params):
    """{(proto-form, where its morph boundaries are)} of form."""
    lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, form, 'gloss', 'x.1')])
    projections, statistics = RE.project_back([lexicon], params, RE.Statistics())
    attested = lexicon.forms[0]
    return {(RE.correspondences_as_proto_form_string(cs),
             statistics.morph_breaks.get((attested, cs), ()))
            for cs in projections}


def parses(form, params):
    """{the IDs of a parse of form}, boundaries as themselves."""
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms[LANGUAGE], next_map, blocked)
    return {' '.join(c.id or c.proto_form for c in cs) for cs in tokenize(form, RE.Statistics())}


# ── rules ───────────────────────────────────────────────────────────────────────

DEVOICE = ('devoice', '_k', 'z', 's', LANGUAGE, '1')     # x s before k may be *z


def test_a_rule_sees_through_a_morph_boundary():
    params = parameters(rules=[DEVOICE])
    assert ('pazka', ()) in reconstructions('paska', params)
    assert ('pazka', (3,)) in reconstructions('pas-ka', params)


def test_a_rule_s_word_end_is_before_a_clitic_or_word_boundary_too():
    params = parameters(rules=[('final', '_#', 'z', 's', LANGUAGE, '1')])
    assert ('paz', ()) in reconstructions('pas', params)
    assert ('paz ka', ()) in reconstructions('pas ka', params)
    assert ('paz=ka', ()) in reconstructions('pas=ka', params)
    assert ('paz-ka', ()) not in reconstructions('pas-ka', params)


def test_a_rule_s_word_start_is_after_a_clitic_or_word_boundary_too():
    params = parameters(rules=[('initial', '$_', 'z', 's', LANGUAGE, '1')])
    assert ('ka za', ()) in reconstructions('ka sa', params)
    assert ('ka=za', ()) in reconstructions('ka=sa', params)
    assert not any(proto == 'kaza' for proto, _ in reconstructions('ka-sa', params))


def test_a_rule_context_may_name_a_morph_boundary():
    prefix = ('prefix', '_-K', 'z', 's', LANGUAGE, '1')    # before a boundary and p, t, k, s
    params = parameters(rules=[prefix])
    assert ('izta', (2,)) in reconstructions('is-ta', params)
    assert not any(proto == 'izta' for proto, _ in reconstructions('ista', params))
    assert not any(proto == 'iza' for proto, _ in reconstructions('is-a', params))
    # on the left: x a just after a boundary may be *u
    params = parameters(rules=[('after', '-_', 'u', 'a', LANGUAGE, '1')])
    assert ('taku', (3,)) in reconstructions('tak-a', params)
    assert not any(proto == 'taku' for proto, _ in reconstructions('taka', params))


def test_a_rule_context_may_name_a_clitic_boundary():
    params = parameters(rules=[('clitic', '_=', 'z', 's', LANGUAGE, '1')])
    assert ('paz=ka', ()) in reconstructions('pas=ka', params)
    assert ('paz ka', ()) not in reconstructions('pas ka', params)


def test_the_morphology_supplies_a_morph_boundary_a_rule_names():
    params = parameters(rules=[('prefix', '_-K', 'z', 's', LANGUAGE, '1')],
                        morphology=a_morphology())
    # *iz-ta: IZ, then the ROOT *ta
    assert ('izta', (2,)) in reconstructions('ista', params)
    # *taz-ku: no analysis divides it there (ku is no morph, and there is one
    # ROOT), so it is not made; *tasku is
    found = reconstructions('tasku', params)
    assert ('tasku', ()) in found and not any(proto == 'tazku' for proto, _ in found)


# ── correspondences ─────────────────────────────────────────────────────────────

Z_BEFORE_BOUNDARY = ('z-', '_-', 'C', 'z', 's')    # x s for *z before a morph boundary


def test_a_correspondence_context_may_name_a_morph_boundary():
    params = parameters([Z_BEFORE_BOUNDARY])
    assert 'i z- - t a' in parses('is-ta', params)
    assert not any('z-' in p for p in parses('ista', params))
    # 'k-_': after k and a boundary, x a may be *u
    params = parameters([('u-', 'k-_', 'V', 'u', 'a')])
    assert 't a k - u-' in parses('tak-a', params)
    assert not any('u-' in p for p in parses('taka', params))
    assert not any('u-' in p for p in parses('tat-a', params))


def test_a_class_past_the_boundary():
    params = parameters([('z-K', '_-K', 'C', 'z', 's')])
    assert 'i z-K - t a' in parses('is-ta', params)
    assert not any('z-K' in p for p in parses('is-a', params))


def test_the_morphology_supplies_a_morph_boundary_a_correspondence_names():
    params = parameters([Z_BEFORE_BOUNDARY], morphology=a_morphology())
    assert ('izta', (2,)) in reconstructions('ista', params)
    found = reconstructions('tasku', params)
    assert ('tasku', ()) in found and ('tazku', (3,)) not in found


def test_a_morph_boundary_no_analysis_has_says_so():
    # x h is only *z before a morph boundary, which *taz-ku cannot have
    params = parameters([('z-', '_-', 'C', 'z', 'h')], morphology=a_morphology())
    lexicon = RE.Lexicon(LANGUAGE, [RE.ModernForm(LANGUAGE, 'tahku', 'gloss', 'x.1')])
    projections, statistics = RE.project_back([lexicon], params, RE.Statistics())
    assert not projections
    (failed,) = statistics.failed_parses
    assert failed.failure_reasons == [
        '*taz-ku: the morph canon has no place for a morph boundary where the form or a '
        'context puts one']


def test_a_correspondence_context_may_name_a_clitic_boundary():
    params = parameters([('z=', '_=', 'C', 'z', 's'), ('g=', '=_', 'C', 'g', 'k')])
    assert 'p a z= = k a' in parses('pas=ka', params)
    assert not any('z=' in p for p in parses('pas ka', params) | parses('pas', params))
    assert 'p a = g= a' in parses('pa=ka', params)
    assert not any('g=' in p for p in parses('pa ka', params) | parses('kapa', params))


def test_a_context_naming_a_boundary_blocks_nothing_by_paninis_principle():
    # s-, more specific than s, would keep s from coming before a boundary
    params = parameters([('s-', '_-', 'C', 's', 's'), ('-a', '-_', 'V', 'a', 'a')])
    assert {'p a s - k a', 'p a s- - k a'} <= parses('pas-ka', params)
    assert {'t a k - a', 't a k - -a'} <= parses('tak-a', params)


def test_a_clitic_boundary_stands_alone_in_a_correspondence_s_context():
    with pytest.raises(ValueError, match='stands alone'):
        RE.next_correspondence_map(parameters([('z=k', '_=k', 'C', 'z', 's')]))
