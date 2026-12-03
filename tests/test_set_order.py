"""A cognate set's forms are in the order the user gave them: languages as the
columns of the table of correspondences, a language's forms as the entries
of its lexicon; their spelling only breaks ties."""
import contextlib
import io
import os

import RE
import read

PROJECTS = os.path.join(os.path.dirname(__file__), '..', 'projects')


def test_a_sets_forms_follow_the_table_and_the_lexicons():
    with contextlib.redirect_stdout(io.StringIO()):
        settings = read.read_settings(os.path.realpath(os.path.join(PROJECTS, 'ROMANCE')),
                                      'ROMANCE', 'standard')
        lexicons = read.read_attested_lexicons(settings)
        result = RE.upstream(settings, lexicons)
    result = result[0] if isinstance(result, tuple) else result
    params = next(iter(RE.parameter_tree_from_settings(settings, None).values()))
    columns = params.table.daughter_languages
    assert columns != sorted(columns)          # else this would test nothing
    entry = {id(form): i for lexicon in lexicons.values() for i, form in enumerate(lexicon.forms)}
    several = 0
    for proto_form in result.forms:
        forms = proto_form.sorted_supporting_forms()
        order = [(columns.index(f.language), min(entry[id(a)] for a in f.attested_support))
                 for f in forms]
        assert order == sorted(order), [(f.language, f.glyphs) for f in forms]
        several += len({f.language for f in forms}) > 2
    assert several > 10
