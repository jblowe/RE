"""Trying a new subgrouping before there is a table for it: a table can be
made for a new proto-language, empty or a copy of another table (which
notes what it was copied from), and a table gets a column for each
daughter of its proto-language."""
import datetime

import pytest

import proto_tables
import serialize
from tests.test_presets import project  # noqa: F401  (a fixture)

RICH = ('<tableOfCorr><parameters><class name="V" value="a,i"/><canon value="(C*V)+C*"/>'
        '</parameters>'
        '<corr num="1"><proto syll="C">p</proto><modern dialecte="a"><seg>p</seg></modern>'
        '<modern dialecte="b"><seg>f</seg></modern></corr>'
        '<corr num="2"><proto syll="V">a</proto><modern dialecte="a"><seg>a</seg></modern>'
        '<modern dialecte="b"><seg>e</seg></modern></corr>'
        '<rule num="r1" stage="1"><input>p</input><outcome languages="b">f</outcome></rule>'
        '<rule num="r2" stage="1"><input>a</input><outcome languages="a,b">a</outcome></rule>'
        '<quirk id="x1"><source_id>a.1</source_id><lg>a</lg><lx>ti</lx><gl>water</gl>'
        '<alternative>ta</alternative><analysis_slot/><analysis_value/></quirk>'
        '<quirk id="x2"><source_id>b.1</source_id><lg>b</lg><lx>ti</lx><gl>water</gl>'
        '<alternative>te</alternative><analysis_slot/><analysis_value/></quirk>'
        '</tableOfCorr>\n')
DAY = datetime.date(2026, 12, 4)


@pytest.fixture
def rich(project):
    """The project P, with a table S of two correspondences for a and b."""
    (project / 'P.S.correspondences.xml').write_text(RICH)
    return project


def read_made(project, name):
    return proto_tables.read_table(str(project), 'P', name)


def forms(parameters):
    return {c.id: dict(c.daughter_forms) for c in parameters.table.correspondences}


# ── making a table ──────────────────────────────────────────────────────────────

def test_an_empty_table_takes_the_canon_of_the_table_above(rich):
    name = proto_tables.make_table(str(rich), 'P', 'Proto1', ['a', 'b'], beside='S')
    assert name == 'Proto1' and (rich / 'P.Proto1.correspondences.xml').exists()
    made = read_made(rich, 'Proto1')
    assert made.table.correspondences == [] and made.table.rules == []
    assert made.syllable_canon.sound_classes == {'V': ['a', 'i']}
    assert proto_tables.copied_from(str(rich / 'P.Proto1.correspondences.xml')) is None
    # with no table to take it from, a placeholder
    proto_tables.make_table(str(rich), 'P', 'Proto2', ['a'])
    assert read_made(rich, 'Proto2').syllable_canon.regex.pattern == proto_tables.PLACEHOLDER_CANON


def test_a_copy_has_the_columns_of_its_daughters_and_says_what_it_copies(rich):
    name = proto_tables.make_table(str(rich), 'P', 'Proto1', ['a', 'Q'], source='S', today=DAY)
    made = read_made(rich, name)
    # b's column is gone, the proto-language Q has an empty one
    assert forms(made) == {'1': {'a': ['p'], 'Q': []}, '2': {'a': ['a'], 'Q': []}}
    assert [(r.id, r.languages) for r in made.table.rules] == [('r2', ['a'])]
    assert [q.language for q in made.table.quirks.values()] == ['a']
    assert made.syllable_canon.sound_classes == {'V': ['a', 'i']}
    filename = str(rich / 'P.Proto1.correspondences.xml')
    assert serialize.table_provenance(filename) == {'copied-from': 'S', 'copied-on': '2026-12-04'}
    # and stays one when it is saved
    serialize.serialize_correspondence_file(filename, made)
    assert proto_tables.copied_from(filename) == 'S'


def test_a_table_is_named_after_its_proto_language(rich):
    assert proto_tables.make_table(str(rich), 'P', 'Proto1', ['a']) == 'Proto1'
    assert proto_tables.make_table(str(rich), 'P', 'Proto1', ['a']) == 'Proto1-2'
    assert proto_tables.make_table(str(rich), 'P', 'S', ['a']) == 'S-2'     # not over S
    assert proto_tables.make_table(str(rich), 'P', 'Proto Ibero*', ['a']) == 'Proto_Ibero_'


def test_a_daughter_gets_a_column_in_a_tree(rich):
    def tree(**tables):
        return {proto: read_made(rich, name) for proto, name in tables.items()}
    proto_tables.make_table(str(rich), 'P', 'Y', ['a'], source='S')
    parameters = tree(X='S', Y='Y')
    files = {'X': 'P.S.correspondences.xml', 'Y': 'P.Y.correspondences.xml'}
    # X's table has no column for its daughters Y and c; Y's, a copy of S, none for b
    assert proto_tables.add_missing_columns(parameters, {'X': ['Y', 'c'], 'Y': ['a', 'b']},
                                            str(rich), 'P', files)
    assert parameters['X'].table.daughter_languages == ['a', 'b', 'Y', 'c']
    assert forms(parameters['X'])['1']['c'] == ''
    # b's reflexes are taken from S, where Y was copied from
    assert parameters['Y'].table.daughter_languages == ['a', 'b']
    assert forms(parameters['Y'])['1'] == {'a': ['p'], 'b': ['f']}
    # a run with one table: only an empty table gets columns
    one = tree(P='S')
    assert not proto_tables.add_missing_columns(one, {'P': ['a', 'b', 'c']}, str(rich), 'P',
                                                {'P': 'P.S.correspondences.xml'})
    assert one['P'].table.daughter_languages == ['a', 'b']
    empty = tree(P='T')
    proto_tables.add_missing_columns(empty, {'P': ['a', 'b']}, str(rich), 'P',
                                     {'P': 'P.T.correspondences.xml'})
    assert empty['P'].table.daughter_languages == ['a', 'b']
