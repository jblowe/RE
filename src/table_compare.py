"""Comparing two tables of correspondences, as diff compares files: by rows,
by language columns, and within a changed value by characters.

Rows are matched by their ID -- tables of related projects keep them, e.g.
DEMO93's C794DEM and TGTM's C794 share all their IDs -- and rows left over
by proto-form, context and slot; with match='content', by proto-form,
context and slot first and the rest by ID (as the web interface's diff of two
versions of a table matches them, so a row renumbered is the same row); with
match='proto', by proto-form, context and slot alone (for tables whose IDs
mean nothing to each other). An ID used more than once in a table (TGTM's
C2023-09-14 has three) says little: the rows sharing it are paired by what
they hold (diff_common.likeness), and those it pairs with nothing are matched
like the rest. Languages are matched by name. The pairing, the order of the
rows and the diff of a cell's items are diff_common's, which the web's
differs use too.

Everything comma-separated is compared item by item, as the web interface
counts a table's usage: a cell's variants ("d, ∅"), each side of a context
("_i,e"), a slot ("O,Z"). An item on one side only is added or removed as a
whole; an item changed into another is compared character by character
(grapheme by grapheme, so ẽ counts as one). Items in another order are the
same. Text is compared in NFC, so tables normalized
differently (NFD to match glyphs, NFC otherwise) compare as they read.

compare() gives a Comparison: its rows (RowPair) in the left table's order,
each row only in the right table after the row it follows there, and a
summary; Comparison.write_csv writes it out.

compare_parts() compares the rest of two tables -- rules, exceptions, sound
classes, the syllable canon -- as the web interface's diff does (diff_toc),
each value shown as a cell is (ValueDiff). GTK-free: see gtk_compare.py for
the window.
"""
import collections
import contextlib
import csv
import difflib
import io
import os
import unicodedata

import regex

import RE
import diff_common
import diff_toc
import read
import serialize
import utils

SAME, CHANGED, LEFT, RIGHT = 'same', 'changed', 'left', 'right'   # RowPair.status
FIELDS = ['ID', '*', 'Context', 'Slot']
MATCHES = {'id': 'Rows matched by ID',          # compare(match=...): how rows are matched
           'content': 'Rows matched by proto-form, context and slot, then ID',
           'proto': 'Rows matched by proto-form, context and slot'}


def nfc(text):
    return unicodedata.normalize('NFC', text or '')


def graphemes(text):
    return regex.findall(r'\X', text)


def char_diff(a, b):
    """How text a became b: [(op, text)], op 'same', 'removed' or 'added',
    by graphemes."""
    a, b = graphemes(a), graphemes(b)
    ops = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            ops.append(('same', ''.join(a[i1:i2])))
            continue
        if i2 > i1:
            ops.append(('removed', ''.join(a[i1:i2])))
        if j2 > j1:
            ops.append(('added', ''.join(b[j1:j2])))
    return ops


class ValueDiff:
    """How the items of a cell or field differ: ops are ('same', v),
    ('removed', v), ('added', v) or ('changed', a, b, char_diff(a, b)), in
    order, and in a context ('sep', '_') between its two sides."""

    def __init__(self, left, right, ops):
        self.left, self.right, self.ops = left, right, ops

    @property
    def changed(self):
        return any(op[0] not in ('same', 'sep') for op in self.ops)


def variants_diff(left, right):
    """ValueDiff of two lists of variants."""
    left = [nfc(v) for v in left if nfc(v)]
    right = [nfc(v) for v in right if nfc(v)]
    if sorted(left) == sorted(right):
        return ValueDiff(left, right, [('same', v) for v in left])
    ops = []
    for op in diff_common.list_ops(left, right):
        if op[0] == 'added':
            ops.append(('added', right[op[1]]))
        elif op[0] == 'changed':
            a, b = left[op[1]], right[op[2]]
            ops.append(('changed', a, b, char_diff(a, b)))
        else:   # same, removed
            ops.append((op[0], left[op[1]]))
    return ValueDiff(left, right, ops)


def text_diff(a, b):
    """ValueDiff of two single values (a field)."""
    a, b = nfc(a), nfc(b)
    if a == b:
        return ValueDiff([a], [b], [('same', a)] if a else [])
    if not a or not b:
        return ValueDiff([a], [b], [('added', b)] if b else [('removed', a)])
    return ValueDiff([a], [b], [('changed', a, b, char_diff(a, b))])


def context_diff(left, right):
    """ValueDiff of two rows' contexts: the items of each side as variants,
    with ('sep', '_') between the sides."""
    return contexts_diff(left.context if left is not None else (None, None),
                         right.context if right is not None else (None, None))


def contexts_diff(lc, rc):
    """ValueDiff of two contexts ((items before or None, items after or None))."""
    texts = [RE.context_as_string(lc)], [RE.context_as_string(rc)]
    if lc == (None, None) and rc == (None, None):
        return ValueDiff(*texts, [])
    return ValueDiff(*texts, variants_diff(lc[0] or [], rc[0] or []).ops + [('sep', '_')]
                     + variants_diff(lc[1] or [], rc[1] or []).ops)


def variants(correspondence, language):
    value = correspondence.daughter_forms.get(language) if correspondence else None
    return [v for v in (value or []) if v]


def fields(correspondence):
    """The ID, *, Context and Slot of a row, as text."""
    if correspondence is None:
        return dict.fromkeys(FIELDS, '')
    return {'ID': correspondence.id or '', '*': correspondence.proto_form or '',
            'Context': RE.context_as_string(correspondence.context),
            'Slot': ','.join(correspondence.syllable_types or [])}


def key(correspondence):
    """What matches rows whose IDs do not: proto-form, context and slot."""
    f = fields(correspondence)
    return (nfc(f['*']), nfc(f['Context']), nfc(f['Slot']))


def similarity(a, b, languages):
    """How alike two rows are, to pair rows that share a repeated ID (see
    diff_common.likeness), by the languages given."""
    def held(c):
        return key(c), nfc(c.proto_form), {language: variants(c, language) for language in languages}
    return diff_common.likeness(held(a), held(b))


class RowPair:
    """A row of the left table and its match in the right (either None if
    the row is only in the other table). matched_by: 'id', 'repeated id'
    (an ID used more than once, paired by what the rows hold), 'proto' or
    None; repeated: its ID is used more than once in its table."""

    repeated = False

    def __init__(self, left, right, matched_by, languages):
        self.left, self.right, self.matched_by = left, right, matched_by
        lf, rf = fields(left), fields(right)
        self.fields = {'ID': text_diff(lf['ID'], rf['ID']),
                       '*': text_diff(lf['*'], rf['*']),
                       'Context': context_diff(left, right),
                       'Slot': variants_diff(left.syllable_types if left else [],
                                             right.syllable_types if right else [])}
        self.cells = {language: variants_diff(variants(left, language), variants(right, language))
                      for language in languages}

    @property
    def status(self):
        if self.right is None:
            return LEFT
        if self.left is None:
            return RIGHT
        if any(d.changed for d in self.fields.values()) or any(d.changed for d in self.cells.values()):
            return CHANGED
        return SAME

    def differs_in(self, language):
        return self.status in (LEFT, RIGHT) or self.cells[language].changed


class Comparison:
    def __init__(self, left, right, left_name, right_name, match):
        self.left_name, self.right_name, self.match = left_name, right_name, match
        left_languages, right_languages = list(left.daughter_languages), list(right.daughter_languages)
        self.shared = [l for l in left_languages if l in right_languages]
        self.left_only = [l for l in left_languages if l not in right_languages]
        self.right_only = [l for l in right_languages if l not in left_languages]
        self.repeated = (repeated_ids(left), repeated_ids(right))   # IDs used more than once
        self.rows = _pair_rows(list(left.correspondences), list(right.correspondences),
                               match, self.shared, self.repeated)
        # a language in one table only: its cells, shown as they are
        for row in self.rows:
            for language in self.left_only:
                row.cells[language] = ValueDiff(variants(row.left, language), [], [
                    ('same', v) for v in variants(row.left, language)])
            for language in self.right_only:
                row.cells[language] = ValueDiff([], variants(row.right, language), [
                    ('same', v) for v in variants(row.right, language)])

    @property
    def languages(self):
        return self.shared + self.left_only + self.right_only

    def counts(self):
        statuses = collections.Counter(row.status for row in self.rows)
        matched = collections.Counter(row.matched_by for row in self.rows if row.matched_by)
        field_rows = sum(1 for row in self.rows if row.status == CHANGED
                         and any(row.fields[f].changed for f in ('*', 'Context', 'Slot')))
        cells = sum(1 for row in self.rows if row.status == CHANGED
                    for language in self.shared if row.cells[language].changed)
        return statuses, matched, field_rows, cells

    def summary(self):
        statuses, matched, field_rows, cells = self.counts()
        by = f'{matched["id"]} matched by ID'
        if matched['repeated id']:
            by += f', {matched["repeated id"]} among rows sharing an ID, by what they hold'
        if self.match == 'proto' or matched['proto']:
            by = (f'{matched["proto"]} matched by proto-form, context and slot' if self.match == 'proto'
                  else f'{by}, {matched["proto"]} by proto-form, context and slot')
        text = (f'{by}; {utils_plural(statuses[CHANGED], "row")} differ'
                f' ({field_rows} in proto-form, context or slot; {utils_plural(cells, "cell")})'
                f', {statuses[SAME]} the same; {statuses[LEFT]} only in {self.left_name},'
                f' {statuses[RIGHT]} only in {self.right_name}.')
        languages = f' Languages: {len(self.shared)} in both'
        if self.left_only:
            languages += f'; {", ".join(self.left_only)} only in {self.left_name}'
        if self.right_only:
            languages += f'; {", ".join(self.right_only)} only in {self.right_name}'
        repeated = ''.join(f' IDs used more than once in {name}: {", ".join(sorted(ids))}.'
                           for name, ids in zip((self.left_name, self.right_name), self.repeated) if ids)
        return text + languages + '.' + repeated

    def write_csv(self, filename):
        """Write the comparison: a line per row, a column per field and
        language of each table (tab-separated, as File > Export writes)."""
        status_text = {SAME: 'same', CHANGED: 'changed', LEFT: f'only in {self.left_name}',
                       RIGHT: f'only in {self.right_name}'}
        header = ['Status', 'Matched by']
        for name in FIELDS + self.shared:
            header += [f'{name} ({self.left_name})', f'{name} ({self.right_name})']
        header += [f'{l} ({self.left_name})' for l in self.left_only]
        header += [f'{l} ({self.right_name})' for l in self.right_only]
        with open(filename, 'w', encoding='utf-8', newline='') as f:
            writer = csv.writer(f, delimiter='\t')
            writer.writerow(header)
            for row in self.rows:
                lf, rf = fields(row.left), fields(row.right)
                line = [status_text[row.status], row.matched_by or '']
                for name in FIELDS:
                    line += [lf[name], rf[name]]
                for language in self.shared:
                    line += [', '.join(variants(row.left, language)),
                             ', '.join(variants(row.right, language))]
                line += [', '.join(variants(row.left, l)) for l in self.left_only]
                line += [', '.join(variants(row.right, l)) for l in self.right_only]
                writer.writerow(line)


def utils_plural(n, one):
    return f'{n} {one if n == 1 else one + "s"}'


def repeated_ids(table):
    """The IDs used by more than one row of table."""
    counts = collections.Counter(nfc(c.id) for c in table.correspondences)
    return {i for i, n in counts.items() if n > 1}


def _pair_rows(left, right, match, languages, repeated=(set(), set())):
    """RowPairs of left and right rows, matched as match says (see the
    module's docstring) by diff_common.pair: in the left's order, a row only
    in the right after the row it follows there (diff_common.interleave)."""
    by_id = diff_common.Similar(lambda c: nfc(c.id), lambda a, b: similarity(a, b, languages))
    rules = {'id': [by_id, key], 'content': [key, by_id], 'proto': [key]}[match]
    how = {}
    partner, _ = diff_common.pair(left, right, *rules, how=how)   # right index -> left index
    left_repeated, right_repeated = repeated

    def matched_by(j):
        if rules[how[j]] is key:
            return 'proto'
        return 'repeated id' if nfc(right[j].id) in left_repeated | right_repeated else 'id'

    rows = []
    for i, j in diff_common.interleave(len(left), len(right), partner):
        row = RowPair(left[i] if i is not None else None, right[j] if j is not None else None,
                      matched_by(j) if i is not None and j is not None else None, languages)
        row.repeated = ((i is not None and nfc(left[i].id) in left_repeated)
                        or (j is not None and nfc(right[j].id) in right_repeated))
        rows.append(row)
    return rows


def compare(left, right, left_name='left', right_name='right', match='id'):
    """Compare two TableOfCorrespondences (see the module's docstring)."""
    return Comparison(left, right, left_name, right_name, match)


# -- tables to compare -----------------------------------------------------------

def project_tables(project_dirs):
    """(project, table token, file) of every table of correspondences of the
    projects in project_dirs (name -> folder), as the project list has them."""
    tables = []
    for name, folder in sorted(project_dirs.items()):
        if not os.path.isdir(folder):
            continue
        for token in utils.find_candidates(folder, 'correspondences.xml', name):
            filename = utils.resolve_file(folder, name, token, '.correspondences.xml')
            if filename:
                tables.append((name, token, filename))
    return tables


def read_table(filename):
    """The TableOfCorrespondences in a file: a project's .correspondences.xml,
    or a CSV of correspondences (as File > Export writes them)."""
    parameters = read_parameters(filename)
    if parameters is not None:
        return parameters.table
    table = RE.TableOfCorrespondences([])
    table.correspondences_from_csv(filename)
    return table


def read_parameters(filename):
    """The RE.Parameters (table and syllable canon) of a .correspondences.xml,
    or None for a CSV, which holds correspondences only."""
    if filename.lower().endswith(('.csv', '.tsv', '.txt')):
        return None
    with contextlib.redirect_stdout(io.StringIO()):   # notes about the proto-language
        return read.read_correspondence_file(filename, 'P', None, None)


# -- the rest of the tables ---------------------------------------------------------

_HEADERS = RE.TableOfCorrespondences([])
PARTS = [('rules', 'Rules', _HEADERS.rule_header_row()),        # (part, title, columns), as
         ('exceptions', 'Exceptions', _HEADERS.quirks_header_row()),   # REgtk's sheets have them
         ('classes', 'Sound Classes', ['Class', 'Constituents']),
         ('canon', 'Syllable Canon', ['Setting', 'Value'])]
SETTINGS = {'canon': 'Syllable regex', 'spec': 'Supra-segmentals',
            'context_match_type': 'Context match type'}


class PartRow:
    """A rule, an exception, a sound class or a setting of the syllable
    canon of the left table and its match in the right: status (SAME,
    CHANGED, LEFT or RIGHT) and a ValueDiff a column. A row in one table
    only has its values on both sides of its ValueDiffs."""

    def __init__(self, status, cells):
        self.status, self.cells = status, cells


def table_tree(parameters):
    """The XML of a table (RE.Parameters) as serialize writes it, for
    diff_toc. REgtk keeps no ID for an exception (it numbers them as it
    writes them): its ID here is what identifies it in a table, its
    language, form and gloss, so diff_toc matches an exception whose
    alternative changed by it."""
    root = serialize.correspondence_tree(parameters)
    for quirk in root.iter('quirk'):
        quirk.set('id', '\t'.join(quirk.findtext(tag) or '' for tag in ('lg', 'lx', 'gl')))
    return root


def compare_parts(left, right):
    """The rest of two tables (RE.Parameters), compared by diff_toc as the
    web interface compares them: {part: [PartRow]} (parts as PARTS names
    them), in the right table's order with a row only in the left where it
    was there. A row diff_toc marks changed only where the values read the
    same (another Unicode normalization) is the same, as in compare."""
    trees = []
    for parameters in (left, right):
        root = table_tree(parameters)
        for corr in root.findall('corr'):          # compare compares them
            root.remove(corr)
        trees.append(root)
    annotated, _ = diff_toc.annotate(*trees)
    settings = list(annotated.find('parameters'))
    return {'rules': [_part_row(e, _rule_values) for e in annotated.findall('rule')],
            'exceptions': [_part_row(e, _exception_values) for e in annotated.findall('quirk')],
            'classes': [_part_row(e, _class_values) for e in settings if e.tag == 'class'],
            'canon': [_part_row(e, _setting_values) for e in settings if e.tag in SETTINGS]}


def _items(text):
    return [item.strip() for item in text.split(',')] if text else []


def _field(element, name, side, fields):
    """A field of element as the left ('old') or right table has it."""
    if side == 'old' and element.get('diff_' + name):
        return element.get('old_' + name)
    return fields[name](element)


def _rule_values(e, side):
    field = lambda name: _field(e, name, side, diff_toc.RULE_FIELDS)
    context = tuple(_items(field(name)) or None for name in ('contextL', 'contextR'))
    return [field('num'), context, field('input'), _items(field('outcome')),
            _items(field('languages')), field('stage')]


def _exception_values(e, side):
    return [_field(e, name, side, diff_toc.QUIRK_FIELDS) for name in ('lg', 'lx', 'gl', 'alternative', 'type', 'notes')]


_VALUE = {'value': lambda e: e.get('value') or ''}


def _class_values(e, side):
    return [e.get('name') or '', _items(_field(e, 'value', side, _VALUE))]


def _setting_values(e, side):
    return [SETTINGS[e.tag], _field(e, 'value', side, _VALUE)]


def _value_diff(left, right):
    """ValueDiff of a value as text, items (a list) or a context (a tuple)."""
    if isinstance(left, tuple):
        return contexts_diff(left, right)
    if isinstance(left, list):
        return variants_diff(left, right)
    return text_diff(left, right)


def _part_row(element, values):
    status = {'added': RIGHT, 'deleted': LEFT}.get(element.get('diff'))
    if status is not None:
        return PartRow(status, [_value_diff(v, v) for v in values(element, 'new')])
    cells = [_value_diff(a, b) for a, b in zip(values(element, 'old'), values(element, 'new'))]
    return PartRow(CHANGED if any(cell.changed for cell in cells) else SAME, cells)


def parts_summary(parts, left_name, right_name):
    """What differs in the rest of two tables, in a sentence."""
    said = []
    for part, title, _ in PARTS:
        statuses = collections.Counter(row.status for row in parts[part])
        bits = [f'{statuses[CHANGED]} differ' if statuses[CHANGED] else '',
                f'{statuses[LEFT]} only in {left_name}' if statuses[LEFT] else '',
                f'{statuses[RIGHT]} only in {right_name}' if statuses[RIGHT] else '']
        if any(bits):
            said.append(f'{title}: {", ".join(b for b in bits if b)}')
    return ('; '.join(said) + '.') if said else 'Rules, exceptions, sound classes and syllable canon: the same.'

