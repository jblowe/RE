"""An exception (quirk) has a type: the kind of story the linguist tells
about it (morphology, borrowing, ...), kept in the table's XML and CSV and
counted in the run's notes."""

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
