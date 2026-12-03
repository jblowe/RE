"""With a fuzzy file, a form fuzzying changes is parsed both as it is and as
fuzzied, and whichever parses is kept: fuzzying adds a way to read a form,
it never takes away one the table allows. (For a while only the fuzzied
form was parsed, so a form the table read as it was could be lost.)"""
import RE

LANGUAGE = 'x'


def parameters(fuzzy):
    table = RE.TableOfCorrespondences([LANGUAGE])
    for row in [('1', '', 'C', 'p', 'p'), ('2', '', 'C', 'b', 'b'),
                ('3', '', 'V', 'a', 'a'), ('4', '', 'V', 'e', 'e, ae')]:
        table.add_correspondence(RE.Correspondence.from_row(list(row), [LANGUAGE]))
    canon = RE.SyllableCanon({}, 'CV', [], 'constituent')   # one syllable
    return RE.Parameters(table, canon, 'P', None,
                         {(LANGUAGE, f): t for f, t in fuzzy.items()})


def parsed(fuzzy, *glyphs):
    """{proto-form: [each form supporting it: its glyphs, + if fuzzied]}"""
    forms = [RE.ModernForm(LANGUAGE, g, 'gloss', f'x.{i}') for i, g in enumerate(glyphs)]
    reconstructions, _ = RE.project_back([RE.Lexicon(LANGUAGE, forms)], parameters(fuzzy),
                                         RE.Statistics())
    return {RE.correspondences_as_proto_form_string(cs):
            sorted(f.glyphs + ('+' if isinstance(f, RE.FuzzyForm) else '') for f in support)
            for cs, support in reconstructions.items()}


def test_a_form_the_table_reads_as_it_is_is_kept_though_fuzzying_breaks_it():
    # fuzzy turns ae into ẽa, which the table does not have; ae parses as *e
    assert parsed({'ae': 'ẽa'}, 'bae') == {'be': ['bae']}


def test_a_form_only_its_fuzzied_spelling_parses_is_kept_fuzzied():
    assert parsed({'o': 'a'}, 'po') == {'pa': ['pa+']}


def test_a_form_both_parse_is_in_each_reconstruction_once():
    # 'pae' parses as it is (*pe) and fuzzied to 'pe' (*pe as well): once there
    assert parsed({'ae': 'e'}, 'pae') == {'pe': ['pae']}


def test_a_form_neither_parses_fails_with_its_fuzzied_form_attached():
    form = RE.ModernForm(LANGUAGE, 'qo', 'gloss', 'x.1')
    _, statistics = RE.project_back([RE.Lexicon(LANGUAGE, [form])], parameters({'o': 'u'}),
                                    RE.Statistics())
    assert statistics.failed_parses == [form] and form.fuzzied.glyphs == 'qu'
