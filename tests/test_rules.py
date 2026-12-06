"""Rules undo sound changes in some daughters before their forms are parsed:
where a form has a rule's outcome, it is read as the rule's input.

Losses: an outcome of ∅ (or a blank) means the segment was lost, so the
rule puts its input back; an input of ∅ takes out a segment that was added.
Contexts and typed text are normalized like the rest of the table."""
import unicodedata

import RE
import read
import serialize

LANGUAGE = 'x'
SEGMENTS = ['a', 'e', 'i', 'b', 'p', 'r', 'n']


def parameters(rules, classes=None, match='constituent'):
    table = RE.TableOfCorrespondences([LANGUAGE])
    for segment in SEGMENTS:
        slot = 'V' if segment in 'aei' else 'C'
        table.add_correspondence(RE.Correspondence.from_row(
            [segment, '', slot, segment, segment], [LANGUAGE]))
    for row in rules:   # RID, Context, Input, Outcome, Languages, Stage
        table.add_rule(RE.Rule.from_row(list(row)))
    canon = RE.SyllableCanon(classes or {'V': ['a', 'e', 'i'], 'P': ['p', 'b']},
                             '(C*V)+C*', [], match)
    return RE.Parameters(table, canon, 'P', None, None)


def rebuilt(rules, form, **kw):
    """The earlier forms rules make of form (not the form itself)."""
    apply = RE.make_apply_rules(parameters(rules, **kw), LANGUAGE)
    return sorted({candidate for candidate, history in apply(form) if history})


def test_an_outcome_of_zero_puts_a_lost_segment_back():
    rule = ('r-loss', 'b_a', 'r', '∅', LANGUAGE, '1')
    assert rebuilt([rule], 'ban') == ['bran']
    assert rebuilt([rule], 'pan') == []                  # not after p
    assert rebuilt([rule], 'bin') == []                  # not before i


def test_a_blank_outcome_is_the_same():
    assert rebuilt([('r-loss', 'b_a', 'r', '', LANGUAGE, '1')], 'ban') == ['bran']


def test_a_class_in_the_context():
    assert rebuilt([('r-loss', 'P_a', 'r', '∅', LANGUAGE, '1')], 'pan') == ['pran']


def test_a_loss_at_either_end_of_the_word():
    assert rebuilt([('final', 'a_#', 'n', '∅', LANGUAGE, '1')], 'ba') == ['ban']
    assert rebuilt([('initial', '$_a', 'e', '∅', LANGUAGE, '1')], 'an') == ['ean']


def test_a_loss_without_a_context_is_put_back_once_per_place():
    # this used to recurse until Python gave up (RecursionError); now r may
    # come back at any of the three places, at most once at each
    assert rebuilt([('r-loss', '', 'r', '∅', LANGUAGE, '1')], 'ab') == [
        'abr', 'arb', 'arbr', 'rab', 'rabr', 'rarb', 'rarbr']


def test_an_input_of_zero_takes_out_an_added_segment():
    assert rebuilt([('epenthesis', 'r_#', '∅', 'e', LANGUAGE, '1')], 'bare') == ['bar']


def test_stages_apply_from_the_highest_down():
    rules = [('r-loss', 'b_a', 'r', '∅', LANGUAGE, '1'),
             ('i-lowering', 'b_n', 'i', 'a', LANGUAGE, '2')]
    # stage 2 makes bin of ban, then stage 1 puts r back only where b_a remains
    assert rebuilt(rules, 'ban') == ['bin', 'bran']


def test_the_rebuilt_form_is_parsed():
    params = parameters([('r-loss', 'b_a', 'r', '∅', LANGUAGE, '1')])
    next_map, blocked = RE.next_correspondence_map(params)
    tokenize = RE.make_tokenizer(params, lambda c: c.daughter_forms[LANGUAGE],
                                 next_map, blocked)
    apply = RE.make_apply_rules(params, LANGUAGE)
    parsed = {RE.correspondences_as_proto_form_string(parse)
              for candidate, _ in apply('ban')
              for parse in tokenize(candidate, RE.Statistics())}
    assert 'bran' in parsed


def test_a_rule_with_a_blank_outcome_survives_saving(tmp_path):
    # written as an empty <outcome/>, which reading used to fail on
    params = parameters([('r-loss', 'b_a', 'r', '', LANGUAGE, '1')])
    path = str(tmp_path / 'X.t.correspondences.xml')
    serialize.serialize_correspondence_file(path, params)
    rule, = read.read_correspondence_file(path, 'P', None, None).table.rules
    assert (rule.input, rule.outcome, rule.context) == ('r', [''], (['b'], ['a']))


def test_contexts_are_read_normalized_like_the_forms(tmp_path):
    # a table matching glyphs keeps its text decomposed (NFD), like its
    # lexicons; a context typed with a composed ẽ must be too, to match
    composed = unicodedata.normalize('NFC', 'aẽ')
    params = parameters([('r-loss', '_' + composed, 'br', 'b', LANGUAGE, '1')], match='glyphs')
    params.table.correspondences[0].context = (None, [composed])
    path = str(tmp_path / 'X.t.correspondences.xml')
    serialize.serialize_correspondence_file(path, params)
    table = read.read_correspondence_file(path, 'P', None, None).table
    decomposed = unicodedata.normalize('NFD', 'aẽ')
    assert table.rules[0].context == (None, [decomposed])
    assert table.correspondences[0].context == (None, [decomposed])
    assert rebuilt([('r-loss', '_' + decomposed, 'br', 'b', LANGUAGE, '1')],
                   'b' + decomposed, match='glyphs') == ['br' + decomposed]


def test_a_form_a_rule_rebuilt_is_among_its_set_s_reflexes_in_the_sets_xml():
    # x ban is read as *bran (r lost after b before a): the set's reflexes in
    # the sets XML have it, as x wrote it
    languages = ['x', 'y']
    table = RE.TableOfCorrespondences(languages)
    for segment in SEGMENTS:
        slot = 'V' if segment in 'aei' else 'C'
        table.add_correspondence(RE.Correspondence.from_row(
            [segment, '', slot, segment, segment, segment], languages))
    table.add_rule(RE.Rule.from_row(['r-loss', 'b_a', 'r', '∅', 'x', '1']))
    canon = RE.SyllableCanon({'V': ['a', 'e', 'i']}, '(C*V)+C*', [], 'constituent')
    params = RE.Parameters(table, canon, 'P', None, None)
    lexicons = {lg: RE.Lexicon(lg, [RE.ModernForm(lg, glyphs, 'brown', f'{lg}.0')])
                for lg, glyphs in (('x', 'ban'), ('y', 'bran'))}
    B = RE.upstream_tree('P', {'P': languages}, {'P': params}, lexicons, False, None)
    B.statistics.is_tree = False
    B.isolates_dict = RE.extract_isolates(B)
    B.failures = []
    root = serialize.create_xml_sets(B, languages, False)
    (found,) = root.find('sets')
    assert found.findtext('pfm') == 'bran'
    assert [(r.findtext('lg'), r.findtext('lx'), r.findtext('id')) for r in found.iter('rfx')] == [
        ('x', 'ban', 'x.0'), ('y', 'bran', 'y.0')]


def test_the_coverage_shows_a_rebuilt_form_as_the_language_has_it():
    import coverage
    modern = RE.ModernForm('x', 'ban', 'brown', 'x.0')
    rebuilt_form = RE.Stage0Form(modern, [('bran', [])])
    assert coverage._reflex_display(rebuilt_form) == ('ban', 'brown')
    assert coverage._reflex_id(rebuilt_form) == 'x.0'
