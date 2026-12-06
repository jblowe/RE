"""An exception (quirk) has a type: the kind of story the linguist tells
about it (morphology, borrowing, ...), kept in the table's XML and CSV and
counted in the run's notes."""

import itertools
import types

import lxml.etree as ET

import RE
import read
import serialize


def quirk(language='cz', form='krátký', gloss='short', alternative='krátek',
          type='', notes=('!! morphology hack !!',)):
    return RE.Quirk('', '', language, form, gloss, alternative, '', '', list(notes),
                    type=type)


def parameters_with(*quirks):
    table = RE.TableOfCorrespondences(['cz'])
    table.add_correspondence(RE.Correspondence('1', (None, None), ['C'], 'k', {'cz': ['k']}))
    for q in quirks:
        table.add_quirk(q)
    canon = RE.SyllableCanon({}, 'C+', [], 'constituent')
    return RE.Parameters(table, canon, 'P', None, None)


def test_a_row_has_type_before_notes():
    assert RE.TableOfCorrespondences([]).quirks_header_row() == \
        ['Language', 'Form', 'Gloss', 'Alternative', 'Type', 'Notes']
    q = quirk(type='morphology')
    assert q.as_row() == ['cz', 'krátký', 'short', 'krátek', 'morphology', '!! morphology hack !!']
    back = RE.Quirk.from_row(q.as_row())
    assert (back.type, back.notes, back.alternative) == \
        ('morphology', ['!! morphology hack !!'], 'krátek')


def test_type_survives_the_xml():
    tree = serialize.correspondence_tree(parameters_with(quirk(type='morphology')))
    assert tree.find('quirk/type').text == 'morphology'
    table = read.read_correspondences(ET.ElementTree(tree))
    (q,) = table.quirks.values()
    assert q.type == 'morphology'


def test_an_untyped_exception_writes_no_type():
    tree = serialize.correspondence_tree(parameters_with(quirk()))
    assert tree.find('quirk/type') is None
    (q,) = read.read_correspondences(ET.ElementTree(tree)).quirks.values()
    assert q.type == ''


def test_csv_with_type(tmp_path):
    path = tmp_path / 'x.exceptions.csv'
    table = parameters_with(quirk(type='borrowing')).table
    serialize.serialize_csv_quirks(table, str(path))
    again = RE.TableOfCorrespondences(['cz'])
    again.quirks_from_csv(str(path))
    (q,) = again.quirks.values()
    assert (q.type, q.notes) == ('borrowing', ['!! morphology hack !!'])


def test_csv_exported_before_types_keeps_its_notes(tmp_path):
    path = tmp_path / 'old.exceptions.csv'
    path.write_text('Language\tForm\tGloss\tAlternative\tNotes\n'
                    'cz\tmlha\tfog\tmhla\tMetathesis.\n', encoding='utf-8')
    table = RE.TableOfCorrespondences(['cz'])
    table.quirks_from_csv(str(path))
    (q,) = table.quirks.values()
    assert (q.alternative, q.type, q.notes) == ('mhla', '', ['Metathesis.'])


def test_note_counts_exceptions_by_type():
    quirks = [quirk(type='morphology'), quirk(form='pravý', type='morphology'),
              quirk(form='mlha', type='metathesis'), quirk(form='déšť')]
    assert RE.exception_types_note(quirks) == \
        'exceptions by type: metathesis 1, morphology 2, untyped 1'


# ── the table index ─────────────────────────────────────────────────────────────

def a_run_with(*quirks):
    """x tapa and y tapu, 'to tap', with p, t, a, u each themselves in both."""
    table = RE.TableOfCorrespondences(['x', 'y'])
    for segment in 'ptau':
        table.add_correspondence(RE.Correspondence(
            segment, (None, None), ['V' if segment in 'au' else 'C'], segment,
            {'x': [segment], 'y': [segment]}))
    for q in quirks:
        table.add_quirk(q)
    params = RE.Parameters(table, RE.SyllableCanon({'V': ['a', 'u']}, '(CV)+', [], 'constituent'),
                           'P', None, None)
    lexicons = [RE.Lexicon('x', [RE.ModernForm('x', 'tapa', 'to tap', 'x.0')]),
                RE.Lexicon('y', [RE.ModernForm('y', 'tapu', 'to tap', 'y.0')])]
    word_sets, statistics = RE.batch_upstream(lexicons, params, False, True, None)
    forms = [RE.ProtoForm('P', cs, support, attested, mel)
             for cs, support, attested, mel in word_sets]
    RE.Lexicon('P', forms, statistics).finalize_statistics(params)
    return statistics


def test_the_table_index_has_the_sets_each_exception_brings_a_form_into():
    tapu = quirk('y', 'tapu', 'to tap', 'tapa', type='analogy')
    unused = quirk('x', 'tapi', 'to tap', 'tapa')
    statistics = a_run_with(tapu, unused)
    index = {q.form: sorted(f.glyphs for f in sets) for q, sets in statistics.exception_index.items()}
    assert index == {'tapu': ['tapa'], 'tapi': []}
    assert tapu.brief_summary() == 'Exception: y tapu (to tap) → ‡tapa (analogy)'
    assert quirk(gloss='').brief_summary() == 'Exception: cz krátký → ‡krátek'


def test_a_tree_whose_upper_table_has_exceptions_reads_its_proto_language_daughter():
    # Q's daughters are P (reconstructed from x and y) and z; Q's table has
    # an exception, looked for in P's forms too, which have no gloss
    def table_of(*languages):
        table = RE.TableOfCorrespondences(list(languages))
        for segment in 'ptau':
            table.add_correspondence(RE.Correspondence(
                segment, (None, None), ['V' if segment in 'au' else 'C'], segment,
                {language: [segment] for language in languages}))
        return table
    canon = RE.SyllableCanon({'V': ['a', 'u']}, '(CV)+', [], 'constituent')
    upper = table_of('P', 'z')
    upper.add_quirk(quirk('z', 'tupa', 'to tap', 'tapa'))
    params = {'Q': RE.Parameters(upper, canon, 'Q', None, None),
              'P': RE.Parameters(table_of('x', 'y'), canon, 'P', None, None)}
    lexicons = {language: RE.Lexicon(language, [RE.ModernForm(language, glyphs, 'to tap',
                                                              f'{language}.0')])
                for language, glyphs in [('x', 'tapa'), ('y', 'tapa'), ('z', 'tupa')]}
    result = RE.upstream_tree('Q', {'Q': ['P', 'z'], 'P': ['x', 'y']}, params, lexicons,
                              False, None)
    assert [(f.glyphs, sorted(r.glyphs for r in f.attested_support)) for f in result.forms] == \
        [('tapa', ['tapa', 'tapa', 'tupa'])]


def test_the_statistics_xml_counts_the_sets_of_each_exception(tmp_path):
    statistics = a_run_with(quirk('y', 'tapu', 'to tap', 'tapa'))
    statistics.language_stats = {}
    out = tmp_path / 'stats.xml'
    serialize.serialize_stats(statistics, types.SimpleNamespace(proto_languages={}),
                              types.SimpleNamespace(run='r', only_with_mel=False), str(out))
    exceptions = ET.parse(str(out)).getroot().find('exceptions')
    (exception,) = exceptions.findall('exception')
    assert exception.get('value') == 'Exception: y tapu (to tap) → ‡tapa'
    assert exception.find('used_in_cognate_sets').get('value') == '1'
    assert exceptions.find('exceptions_used').get('value') == '1'


# ── what a run keeps ────────────────────────────────────────────────────────────

def test_a_run_keeps_the_singletons_of_its_isolates_only():
    # y's a may also be *u (u2), so y tapa has singleton reconstructions
    # (*tapu, *tupa, ...) beside *tapa, the set it is in with x tapa; y pata
    # is in no set
    table = RE.TableOfCorrespondences(['x', 'y'])
    for segment in 'ptau':
        table.add_correspondence(RE.Correspondence(
            segment, (None, None), ['V' if segment in 'au' else 'C'], segment,
            {'x': [segment], 'y': [segment]}))
    table.add_correspondence(RE.Correspondence('u2', (None, None), ['V'], 'u', {'x': ['u'], 'y': ['a']}))
    params = RE.Parameters(table, RE.SyllableCanon({'V': ['a', 'u']}, '(CV)+', [], 'constituent'),
                           'P', None, None)
    lexicons = [RE.Lexicon('x', [RE.ModernForm('x', 'tapa', 'to tap', 'x.0')]),
                RE.Lexicon('y', [RE.ModernForm('y', 'tapa', 'to tap', 'y.0'),
                                 RE.ModernForm('y', 'pata', 'to pat', 'y.1')])]
    word_sets, statistics = RE.batch_upstream(lexicons, params, False, True, None)
    assert {f.glyphs for _, _, attested, _ in word_sets for f in attested} == {'tapa'}
    kept = [(RE.correspondences_as_proto_form_string(cs), {f.glyphs for f in attested})
            for cs, _, attested, _ in statistics.singleton_support]
    assert all(forms == {'pata'} for _, forms in kept)
    assert sorted(proto for proto, _ in kept) == ['pata', 'patu', 'puta', 'putu']


def test_a_display_may_take_only_the_first_reconstructions_of_each_isolate():
    a, b, c, d = (RE.Correspondence(x, (None, None), ['V'], x, {'x': [x]}) for x in 'abcd')
    statistics = types.SimpleNamespace(singleton_support=[
        ((cs,), frozenset([form]), frozenset([form]), None)
        for cs, form in [(a, 'pata'), (b, 'pata'), (c, 'pata'), (d, 'kapa')]])
    lexicon = types.SimpleNamespace(forms=[], statistics=statistics, language='P')
    assert {f: [p.glyphs for p in ps] for f, ps in RE.extract_isolates(lexicon).items()} == \
        {'pata': ['a', 'b', 'c'], 'kapa': ['d']}
    assert {f: [p.glyphs for p in ps] for f, ps in RE.extract_isolates(lexicon, 2).items()} == \
        {'pata': ['a', 'b'], 'kapa': ['d']}


def test_an_isolates_reconstructions_come_in_one_order_whatever_order_its_singletons_do():
    # A run's singletons come in no fixed order (a form's parses are a set
    # of tuples of correspondences, which hash by address), so the
    # reconstructions are ordered by their correspondences: each one's id
    # (right-aligned, as correspondences_as_ids writes it: b before ADJ),
    # then its proto-form, which tells apart listed morphs of one id.
    a, b, c = (RE.Correspondence(x, (None, None), ['V'], x, {'x': [x]}) for x in 'abc')
    long_u = RE.Correspondence('ADJ', (None, None), ['V'], 'u', {'x': ['u']})
    long_i = RE.Correspondence('ADJ', (None, None), ['V'], 'i', {'x': ['i']})
    pata = RE.ModernForm('x', 'pata', 'to pat', 'x.1')
    for order in itertools.permutations([(c,), (a, b), (a,), (a, long_u), (a, long_i)]):
        statistics = types.SimpleNamespace(singleton_support=[
            (cs, frozenset([pata]), frozenset([pata]), None) for cs in order])
        lexicon = types.SimpleNamespace(forms=[], statistics=statistics, language='P')
        assert [p.glyphs for p in RE.extract_isolates(lexicon)[pata]] == \
            ['a', 'ab', 'ai', 'au', 'c']
        assert [p.glyphs for p in RE.extract_isolates(lexicon, 3)[pata]] == ['a', 'ab', 'ai']


def test_an_isolates_reconstructions_after_the_first_are_made_when_asked():
    # (as REgtk's Isolates pane shows more): the first n of them all
    a, b, c = (RE.Correspondence(x, (None, None), ['V'], x, {'x': [x]}) for x in 'abc')
    pata = RE.ModernForm('x', 'pata', 'to pat', 'x.1')
    statistics = types.SimpleNamespace(singleton_support=[
        (cs, frozenset([pata]), frozenset([pata]), None) for cs in [(c,), (a, b), (a,), (b,)]])
    lexicon = types.SimpleNamespace(forms=[], statistics=statistics, language='P')
    shown = RE.extract_isolates(lexicon, 2)[pata]
    assert [p.glyphs for p in shown] == ['a', 'ab'] and shown.total == 4
    assert [p.glyphs for p in shown.first(3)] == ['a', 'ab', 'b']
    assert [p.glyphs for p in shown.first(9)] == ['a', 'ab', 'b', 'c']
    assert not isinstance(RE.extract_isolates(lexicon)[pata], RE.Reconstructions)


def test_isolates_come_in_the_order_of_the_forms_whose_parses_first_gave_them():
    # pata was parsed first, and gave *k and *l first, which bata and zata
    # (parsed later) also have: pata comes first, then bata and zata by
    # spelling, in whatever order pata's parses came; then kapa, which only
    # its own parse gave. With pata in a set, bata and zata come first.
    k, l, m = (RE.Correspondence(x, (None, None), ['V'], x, {'x': [x]}) for x in 'klm')
    pata, zata, bata, kapa = (RE.ModernForm('x', glyphs, 'g', glyphs)
                              for glyphs in ['pata', 'zata', 'bata', 'kapa'])
    keys = {(k,): [pata, zata], (l,): [pata, bata], (m,): [kapa]}
    def singleton(cs):
        support = frozenset(keys[cs])
        return (cs, support, support, None)
    for first, second in [((k,), (l,)), ((l,), (k,))]:
        statistics = types.SimpleNamespace(
            keys=keys, singleton_support=[singleton(first), singleton(second), singleton((m,))])
        lexicon = types.SimpleNamespace(forms=[], statistics=statistics, language='P')
        assert [f.glyphs for f in RE.extract_isolates(lexicon)] == ['pata', 'bata', 'zata', 'kapa']
        lexicon.forms = [types.SimpleNamespace(attested_support=frozenset([pata]))]
        assert [f.glyphs for f in RE.extract_isolates(lexicon)] == ['bata', 'zata', 'kapa']
