"""table_compare: tables of correspondences compared by rows (matched by ID,
else by proto-form, context and slot), language columns, and comma-separated
items, a changed item character by character."""
import unicodedata

import RE
import table_compare as tc


def table(languages, rows):
    t = RE.TableOfCorrespondences(languages)
    for row in rows:   # ID, Context, Slot, *, a reflex per language
        t.add_correspondence(RE.Correspondence.from_row(list(row), languages))
    return t


LEFT = table(['es', 'it', 'man'], [
    ('c1', '', 'C', 'p', 'p', 'p', 'p'),
    ('c2', '_i,e', 'C', 'k', 'tʃ', 'tʃ', 'k'),
    ('c3', '', 'V', 'a', 'a', 'a, ã', 'a'),
    ('c4', '', 'C', 't', 't', 't', 't'),
])
RIGHT = table(['es', 'it', 'pra'], [
    ('c1', '', 'C', 'p', 'p', 'p', 'b'),
    ('c2', 'i,e_', 'C', 'k', 'tʃ', 'ttʃ', 'k'),
    ('c9', '', 'C', 't', 't', 't', 't'),          # c4 under another ID
    ('c5', '', 'C', 'n', 'n', 'n', 'n'),
    ('c3', '', 'V', 'a', 'ã, a', 'a, e', 'a'),
])


def rows_by_id(comparison):
    return {(row.left.id if row.left else None, row.right.id if row.right else None): row
            for row in comparison.rows}


def test_languages_by_name():
    c = tc.compare(LEFT, RIGHT, 'L', 'R')
    assert (c.shared, c.left_only, c.right_only) == (['es', 'it'], ['man'], ['pra'])
    assert c.languages == ['es', 'it', 'man', 'pra']


def test_rows_by_id_then_by_proto_context_and_slot():
    c = tc.compare(LEFT, RIGHT, 'L', 'R')
    rows = rows_by_id(c)
    assert rows[('c1', 'c1')].matched_by == 'id' and rows[('c1', 'c1')].status == tc.SAME
    assert rows[('c4', 'c9')].matched_by == 'proto'           # its ID differs
    assert rows[('c4', 'c9')].status == tc.CHANGED and rows[('c4', 'c9')].fields['ID'].changed
    assert rows[(None, 'c5')].status == tc.RIGHT


def test_a_row_only_on_the_right_follows_the_row_it_follows_there():
    c = tc.compare(LEFT, RIGHT, 'L', 'R')
    order = [(row.left.id if row.left else None, row.right.id if row.right else None) for row in c.rows]
    assert order == [('c1', 'c1'), ('c2', 'c2'), ('c3', 'c3'), ('c4', 'c9'), (None, 'c5')]


def test_match_by_proto_only():
    c = tc.compare(LEFT, RIGHT, 'L', 'R', match='proto')
    rows = rows_by_id(c)
    assert rows[('c1', 'c1')].matched_by == 'proto'
    assert ('c2', None) in rows and (None, 'c2') in rows        # its context differs


def test_cells_compare_item_by_item():
    c = tc.compare(LEFT, RIGHT, 'L', 'R')
    rows = rows_by_id(c)
    assert rows[('c3', 'c3')].cells['es'].changed              # 'a' and 'ã, a': ã added
    assert rows[('c3', 'c3')].cells['es'].ops == [('added', 'ã'), ('same', 'a')]
    assert rows[('c3', 'c3')].cells['it'].ops == [('same', 'a'), ('changed', 'ã', 'e', [('removed', 'ã'), ('added', 'e')])]
    assert rows[('c2', 'c2')].cells['it'].ops == [
        ('changed', 'tʃ', 'ttʃ', [('added', 't'), ('same', 'tʃ')])]


def test_items_in_another_order_are_the_same():
    left = table(['x'], [('c1', '', 'C', 'd', 'd, ∅')])
    right = table(['x'], [('c1', '', 'C', 'd', '∅, d')])
    assert tc.compare(left, right).rows[0].status == tc.SAME


def test_contexts_and_slots_item_by_item():
    c = tc.compare(LEFT, RIGHT, 'L', 'R')
    context = rows_by_id(c)[('c2', 'c2')].fields['Context']
    assert context.ops == [('added', 'i'), ('added', 'e'), ('sep', '_'), ('removed', 'i'), ('removed', 'e')]
    left = table(['x'], [('c1', '', 'O,Z', 'd', 'd')])
    right = table(['x'], [('c1', '', 'O', 'd', 'd')])
    assert tc.compare(left, right).rows[0].fields['Slot'].ops == [('same', 'O'), ('removed', 'Z')]


def test_characters_are_graphemes_and_normalization_does_not_matter():
    assert tc.char_diff('ẽ', 'e') == [('removed', 'ẽ'), ('added', 'e')]   # not e + ◌̃ apart
    left = table(['x'], [('c1', '', 'V', 'e', unicodedata.normalize('NFD', 'ẽ'))])
    right = table(['x'], [('c1', '', 'V', 'e', unicodedata.normalize('NFC', 'ẽ'))])
    assert tc.compare(left, right).rows[0].status == tc.SAME


def test_summary():
    c = tc.compare(LEFT, RIGHT, 'L', 'R')
    assert c.summary() == ('3 matched by ID, 1 by proto-form, context and slot; 3 rows differ '
                           '(1 in proto-form, context or slot; 3 cells), 1 the same; 0 only in L, '
                           '1 only in R. Languages: 2 in both; man only in L; pra only in R.')


def test_csv(tmp_path):
    c = tc.compare(LEFT, RIGHT, 'L', 'R')
    path = tmp_path / 'compare.csv'
    c.write_csv(str(path))
    lines = [line.split('\t') for line in path.read_text(encoding='utf-8').splitlines()]
    assert lines[0][:4] == ['Status', 'Matched by', 'ID (L)', 'ID (R)']
    assert lines[0][-2:] == ['man (L)', 'pra (R)']
    assert lines[1][:2] == ['same', 'id'] and lines[-1][0] == 'only in R'
    assert len(lines) == 1 + len(c.rows)


def test_read_a_table_from_csv(tmp_path):
    import serialize
    path = tmp_path / 'left.csv'
    serialize.serialize_csv_correspondences(LEFT, str(path))
    again = tc.read_table(str(path))
    assert tc.compare(LEFT, again).counts()[0][tc.SAME] == len(LEFT.correspondences)


def test_rows_sharing_a_repeated_id_are_paired_by_what_they_hold():
    # TGTM's C2023-09-14 uses some IDs twice: order says nothing then
    left = table(['x', 'y'], [
        ('4', '_W', 'T', 'B', '4', '2'),
        ('4', '_W', 'T', 'B', '9', '9'),          # same ID, mostly other values
        ('7', '', 'C', 'k', 'k', 'k'),
        ('7', '', 'C', 't', 't', 't'),            # same ID, another proto-form
    ])
    right = table(['x', 'y'], [
        ('4', '_W', 'T', 'B', '9', '9'),
        ('7', '', 'C', 't', 't', 't'),
        ('8', '', 'C', 'k', 'k', 'k'),            # the other 7, under a new ID
    ])
    c = tc.compare(left, right, 'L', 'R')
    rows = {(row.left and (row.left.id, row.left.daughter_forms['x'][0]),
             row.right and (row.right.id, row.right.daughter_forms['x'][0])): row for row in c.rows}
    assert rows[(('4', '9'), ('4', '9'))].matched_by == 'repeated id'        # not the first 4
    assert rows[(('4', '9'), ('4', '9'))].status == tc.SAME
    assert rows[(('4', '4'), None)].status == tc.LEFT
    assert rows[(('7', 't'), ('7', 't'))].matched_by == 'repeated id'
    assert rows[(('7', 'k'), ('8', 'k'))].matched_by == 'proto'              # left over: by proto
    assert all(row.repeated for row in c.rows if row.left and row.left.id in ('4', '7'))
    assert c.repeated == ({'4', '7'}, set())
    assert c.summary().endswith('IDs used more than once in L: 4, 7.')


def test_match_by_content_then_id():
    # as the web's diff of two versions of a table matches rows: a row
    # renumbered is the same row, and a row changed keeps its ID
    left = table(['x'], [('c1', '', 'C', 'p', 'p'), ('c2', '', 'C', 'k', 'k'), ('c3', '', 'C', 't', 't')])
    right = table(['x'], [('c1', '', 'C', 'n', 'n'), ('c2', '', 'C', 'p', 'p'),
                          ('c3', '', 'C', 'k', 'k'), ('c4', '', 'V', 't', 't')])
    rows = rows_by_id(tc.compare(left, right, 'L', 'R', match='content'))
    assert rows[('c1', 'c2')].matched_by == 'proto' and rows[('c1', 'c2')].fields['ID'].changed
    assert rows[('c2', 'c3')].matched_by == 'proto'
    # t's slot changed, and its ID went to the row that holds k: t is in one table each
    assert rows[('c3', None)].status == tc.LEFT and rows[(None, 'c4')].status == tc.RIGHT
    by_id = rows_by_id(tc.compare(left, right, 'L', 'R'))
    assert by_id[('c1', 'c1')].status == tc.CHANGED                 # by ID: p changed into n
    assert set(tc.MATCHES) == {'id', 'content', 'proto'}


def test_content_then_id_pairs_what_content_leaves_by_id():
    left = table(['x'], [('c1', '', 'C', 'p', 'p'), ('c2', '', 'C', 'k', 'k')])
    right = table(['x'], [('c1', '', 'V', 'p', 'p'), ('c2', '', 'C', 'k', 'k')])   # c1's slot changed
    rows = rows_by_id(tc.compare(left, right, 'L', 'R', match='content'))
    assert rows[('c2', 'c2')].matched_by == 'proto' and rows[('c2', 'c2')].status == tc.SAME
    assert rows[('c1', 'c1')].matched_by == 'id' and rows[('c1', 'c1')].fields['Slot'].changed


def table_file(tmp_path, name, regex='V', classes='a,e', rules='', quirks=''):
    """A .correspondences.xml with a syllable canon, a row, rules and exceptions."""
    path = tmp_path / f'{name}.correspondences.xml'
    path.write_text(f'''<tableOfCorr><parameters>
      <class name="V" value="{classes}"/>
      <canon name="syllabe" value="{regex}"/>
      <spec name="supra_segmentals" value=""/>
      <context_match_type name="context_match_type" value="constituent"/>
    </parameters>
    <corr num="c1"><proto syll="V">a</proto><modern dialecte="x"><seg>a</seg></modern></corr>
    {rules}{quirks}</tableOfCorr>''', encoding='utf-8')
    return str(path)


def rule(num, input, outcome, languages='x'):
    return (f'<rule num="{num}" stage="1"><input contextR="t">{input}</input>'
            f'<outcome languages="{languages}">{outcome}</outcome></rule>')


def quirk(form, alternative, gloss='g'):
    return (f'<quirk id="q"><source_id/><lg>x</lg><lx>{form}</lx><gl>{gloss}</gl>'
            f'<alternative>{alternative}</alternative><analysis_slot/><analysis_value/></quirk>')


def test_the_rest_of_two_tables(tmp_path):
    # rules, exceptions, sound classes and the syllable canon, as the web compares them
    left = tc.read_parameters(table_file(tmp_path, 'l', rules=rule('r1', 'e', 'o,ó') + rule('r2', 'é', 'ó'),
                                         quirks=quirk('levo', 'lev') + quirk('pravo', 'prav')))
    right = tc.read_parameters(table_file(tmp_path, 'r', regex='V+', classes='a,e,i',
                                          rules=rule('r1', 'e', 'e,ɛ') + rule('r9', 'zz', 'z'),
                                          quirks=quirk('levo', 'levx') + quirk('pravo', 'prav')))
    parts = tc.compare_parts(left, right)
    assert [part for part, _, _ in tc.PARTS] == list(parts)
    rules = {r.cells[0].left[0] if r.status != tc.RIGHT else r.cells[0].right[0]: r for r in parts['rules']}
    assert rules['r1'].status == tc.CHANGED and rules['r1'].cells[3].changed      # its outcome
    assert [op[0] for op in rules['r1'].cells[3].ops] == ['changed', 'changed']   # o > e, ó > ɛ
    assert rules['r2'].status == tc.LEFT and rules['r9'].status == tc.RIGHT
    assert [r.cells[0].left for r in parts['rules']] == [['r1'], ['r2'], ['r9']]  # r2 where it was
    # an exception is its language, form and gloss: its alternative changed, it is the same one
    levo = [r for r in parts['exceptions'] if r.cells[1].left == ['levo']]
    assert len(levo) == 1 and levo[0].status == tc.CHANGED
    assert levo[0].cells[3].ops[0][:3] == ('changed', 'lev', 'levx')
    assert [r.status for r in parts['exceptions'] if r.cells[1].left == ['pravo']] == [tc.SAME]
    assert [(r.status, [op for op in r.cells[1].ops if op[0] != 'same']) for r in parts['classes']] == [
        (tc.CHANGED, [('added', 'i')])]
    canon = {r.cells[0].left[0]: r for r in parts['canon']}
    assert set(canon) == {'Syllable regex', 'Supra-segmentals', 'Context match type'}
    assert canon['Syllable regex'].status == tc.CHANGED and canon['Context match type'].status == tc.SAME
    summary = tc.parts_summary(parts, 'L', 'R')
    assert summary.startswith('Rules: 1 differ, 1 only in L, 1 only in R; Exceptions: 1 differ;')


def test_the_rest_of_a_table_and_itself(tmp_path):
    left = tc.read_parameters(table_file(tmp_path, 'l', rules=rule('r1', 'e', 'o'), quirks=quirk('levo', 'lev')))
    parts = tc.compare_parts(left, left)
    assert all(r.status == tc.SAME for rows in parts.values() for r in rows)
    assert tc.parts_summary(parts, 'L', 'R') == 'Rules, exceptions, sound classes and syllable canon: the same.'
    assert tc.read_parameters(str(tmp_path / 'a.csv')) is None        # a CSV: correspondences only
