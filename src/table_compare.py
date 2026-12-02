"""Comparing two tables of correspondences, as diff compares files: by rows,
by language columns, and within a changed value by characters.

Rows are matched by their ID -- tables of related projects keep them, e.g.
DEMO93's C794DEM and TGTM's C794 share all their IDs -- and rows left over
by proto-form, context and slot; with match='proto', by those alone (for
tables whose IDs mean nothing to each other). An ID used more than once in a
table (TGTM's C2023-09-14 has three) says little: the rows sharing it are
paired by what they hold (see similarity), and those it pairs with nothing
are matched like the rest. Languages are matched by name.

Everything comma-separated is compared item by item, as the web interface
counts a table's usage: a cell's variants ("d, ∅"), each side of a context
("_i,e"), a slot ("O,Z"). An item on one side only is added or removed as a
whole; an item changed into another is compared character by character
(grapheme by grapheme, so ẽ counts as one). Items in another order are the
same. Text is compared in NFC, so tables normalized
differently (NFD to match glyphs, NFC otherwise) compare as they read.

compare() gives a Comparison: its rows (RowPair) in the left table's order,
each row only in the right table after the row it follows there, and a
summary; Comparison.write_csv writes it out. GTK-free: see gtk_compare.py
for the window.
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
import read
import utils

SAME, CHANGED, LEFT, RIGHT = 'same', 'changed', 'left', 'right'   # RowPair.status
FIELDS = ['ID', '*', 'Context', 'Slot']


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
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if tag == 'equal':
            ops += [('same', v) for v in left[i1:i2]]
        elif tag == 'delete':
            ops += [('removed', v) for v in left[i1:i2]]
        elif tag == 'insert':
            ops += [('added', v) for v in right[j1:j2]]
        else:   # replace: pair them off, the rest removed or added
            pairs = min(i2 - i1, j2 - j1)
            for a, b in zip(left[i1:i1 + pairs], right[j1:j1 + pairs]):
                ops.append(('changed', a, b, char_diff(a, b)))
            ops += [('removed', v) for v in left[i1 + pairs:i2]]
            ops += [('added', v) for v in right[j1 + pairs:j2]]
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
    lc = left.context if left is not None else (None, None)
    rc = right.context if right is not None else (None, None)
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
    """How alike two rows are, to pair rows that share a repeated ID: the
    same proto-form, context and slot count most, then the same proto-form,
    then each language whose values are the same. 0: nothing alike."""
    score = 100 if key(a) == key(b) else 10 if nfc(a.proto_form) == nfc(b.proto_form) else 0
    return score + sum(1 for language in languages
                       if sorted(variants(a, language)) == sorted(variants(b, language)))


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
    """RowPairs of left and right rows: matched by ID (unless match is
    'proto'; an ID used more than once on either side pairs the rows sharing
    it by similarity), then by key; in the left's order, a row only in the
    right after the row it follows there."""
    partner = {}                                   # left index -> (right index, how)
    taken = set()
    if match == 'id':
        left_by_id, right_by_id = collections.defaultdict(list), collections.defaultdict(list)
        for i, c in enumerate(left):
            left_by_id[nfc(c.id)].append(i)
        for j, c in enumerate(right):
            right_by_id[nfc(c.id)].append(j)
        for id_, lefts in left_by_id.items():
            rights = right_by_id.get(id_, [])
            if len(lefts) == 1 and len(rights) == 1:
                partner[lefts[0]] = (rights[0], 'id')
                taken.add(rights[0])
                continue
            # a repeated ID: the most alike rows first, nothing alike not at all
            pairs = sorted(((similarity(left[i], right[j], languages), i, j)
                            for i in lefts for j in rights), key=lambda p: -p[0])
            for score, i, j in pairs:
                if score > 0 and i not in partner and j not in taken:
                    partner[i] = (j, 'repeated id')
                    taken.add(j)
    by_key = collections.defaultdict(collections.deque)
    for j, c in enumerate(right):
        if j not in taken:
            by_key[key(c)].append(j)
    for i, c in enumerate(left):
        if i not in partner and by_key.get(key(c)):
            j = by_key[key(c)].popleft()
            partner[i] = (j, 'proto')
            taken.add(j)
    rows = [RowPair(c, right[partner[i][0]] if i in partner else None,
                    partner[i][1] if i in partner else None, languages)
            for i, c in enumerate(left)]
    left_repeated, right_repeated = repeated
    for row in rows:
        row.repeated = (nfc(row.left.id) in left_repeated
                        or (row.right is not None and nfc(row.right.id) in right_repeated))
    # each right-only row goes after the row of the right row before it
    row_of_right = {j: i for i, (j, _) in partner.items()}
    after = collections.defaultdict(list)          # row index (-1: the top) -> right-only rows
    anchor = -1
    for j, c in enumerate(right):
        if j in row_of_right:
            anchor = row_of_right[j]
        else:
            row = RowPair(None, c, None, languages)
            row.repeated = nfc(c.id) in right_repeated
            after[anchor].append(row)
    ordered = list(after[-1])
    for i, row in enumerate(rows):
        ordered.append(row)
        ordered += after[i]
    return ordered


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
    if filename.lower().endswith(('.csv', '.tsv', '.txt')):
        table = RE.TableOfCorrespondences([])
        table.correspondences_from_csv(filename)
        return table
    with contextlib.redirect_stdout(io.StringIO()):   # notes about the proto-language
        return read.read_correspondence_file(filename, 'P', None, None).table
