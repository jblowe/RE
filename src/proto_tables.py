"""Tables of correspondences made for a proto-language, to try a new
subgrouping before there is a table for it: an empty one, or a copy of
another table, which notes what it was copied from (<tableOfCorr
copied-from="standard" copied-on="2026-12-04">). Either is named after its
proto-language (ROMANCE.Proto1.correspondences.xml), so a tree finds it
without a [tables] entry (see presets).

A table's languages are those its correspondences name, so a table may
have no column for a daughter of its proto-language: add_missing_columns
gives it one, to type its reflexes in. A daughter that is itself a
proto-language (a subgroup split off) starts with each correspondence's
proto-form as its reflex, as if it kept the segments of the stage above
unchanged, so its sets reach the top at once; edit where it differs (as
ROMANCE's PWR table has PIR ˈ for *ˈ, or ∅).

Closely related dialects can share a column too. A run may read a
language with a sister's column (a run setup's columns, syang = "tuk"),
to try it before it has a column of its own: borrow_columns gives it a
copy of that column for the run only, the table staying as it is. Or a
column may be copied into the table for good (copy_columns), the copy
then edited as the language's own."""
import datetime
import os
import re

import RE
import read
import serialize
from presets import TABLE_SUFFIX
from utils import resolve_file

PLACEHOLDER_CANON = '(C*V)+C*'      # an empty table's, with no table to take one from


def table_filename(project_code, name):
    return f'{project_code}.{name}{TABLE_SUFFIX}'


def free_name(project_path, project_code, proto):
    """A name for a new table of proto: its name (what a file name cannot
    hold made _), or that and -2, -3, ... if the project has a table of
    that name."""
    base = re.sub(r'[^\w-]', '_', proto) or 'table'
    name, n = base, 1
    while os.path.exists(os.path.join(project_path, table_filename(project_code, name))):
        n += 1
        name = f'{base}-{n}'
    return name


def read_table(project_path, project_code, name):
    """The RE.Parameters of the table name of the project."""
    filename = resolve_file(project_path, project_code, name, TABLE_SUFFIX)
    if filename is None:
        raise FileNotFoundError(f'The project has no table {name} '
                                f'({table_filename(project_code, name)})')
    return read.read_correspondence_file(filename, name, None, None)


def unchanged(correspondence):
    """The reflex of a proto-language that kept correspondence's proto-form."""
    return [correspondence.proto_form] if correspondence.proto_form else ''


def make_table(project_path, project_code, proto, daughters, source=None, beside=None,
               protos=(), today=None):
    """Write a new table for proto (a proto-language) with a column for
    each of daughters, and return its name (see free_name). With source (a
    table name), a copy of that table: its correspondences, rules and
    exceptions, cut down to the daughters (a daughter it has no column for
    gets an empty one, or, if it is one of protos, the proto-language
    daughters, the proto-forms: see unchanged), and its syllable canon,
    sound classes and morphology. Without, an empty table, with the syllable canon and sound
    classes of the table beside (a name: the table of the stage above,
    say), or a placeholder canon with none."""
    daughters = list(daughters)
    name = free_name(project_path, project_code, proto)
    provenance = {}
    if source:
        copied = read_table(project_path, project_code, source)
        table = RE.TableOfCorrespondences(daughters)
        have = copied.table.daughter_languages
        for c in copied.table.correspondences:
            c.daughter_forms = {d: c.daughter_forms.get(d, '') if d in have or d not in protos
                                else unchanged(c) for d in daughters}
            table.add_correspondence(c)
        for rule in copied.table.rules:
            rule.languages = [lg for lg in rule.languages if lg in daughters]
            if rule.languages:
                table.add_rule(rule)
        for quirk in copied.table.quirks.values():
            if quirk.language in daughters:
                table.add_quirk(quirk)
        parameters = RE.Parameters(table, copied.syllable_canon, proto, None, None,
                                   copied.morphology)
        provenance = {'copied-from': source,
                      'copied-on': (today or datetime.date.today()).isoformat()}
    else:
        canon = (read_table(project_path, project_code, beside).syllable_canon if beside
                 else RE.SyllableCanon({}, PLACEHOLDER_CANON, [], 'constituent', raw_spec=''))
        parameters = RE.Parameters(RE.TableOfCorrespondences(daughters), canon, proto, None, None)
    path = os.path.join(project_path, table_filename(project_code, name))
    with open(path, 'x', encoding='utf-8'):     # (not over a table made meanwhile)
        pass
    serialize.serialize_correspondence_file(path, parameters, provenance)
    return name


def copied_from(filename):
    """The name of the table the table in filename was copied from, or None."""
    return serialize.table_provenance(filename).get('copied-from')


def _copied(reflexes):
    return list(reflexes) if isinstance(reflexes, (list, tuple)) else reflexes


def copy_columns(parameters, columns):
    """Make each language of columns ({language: the language whose column
    it takes}) read as the other does, in parameters (RE.Parameters), in
    place: its reflexes in each correspondence, the rules it is in, and
    its listed reflexes of morphs become the other's, as the table has
    them (so syang = "tuk", tuk = "gha" gives syang tuk's own column). A
    language the table has no column for gets one, after the column it
    copies. Its exceptions stay its own. Raises ValueError if the table
    has no column to copy."""
    table = parameters.table
    have = list(table.daughter_languages)
    missing = sorted({source for source in columns.values() if source not in have})
    if missing:
        raise ValueError(f'The table has no column for {", ".join(missing)} to copy')
    copies = {}         # a source -> the languages copying it, in columns' order
    for language, source in columns.items():
        copies.setdefault(source, []).append(language)
    order = []
    for language in have:
        order.append(language)
        order += [copy for copy in copies.get(language, ()) if copy not in have]
    table.daughter_languages = list(dict.fromkeys(order))
    for c in table.correspondences:
        before = dict(c.daughter_forms)
        for language, source in columns.items():
            c.daughter_forms[language] = _copied(before.get(source, ''))
    for rule in list(table.rules):
        rule.languages = copied_languages(rule.languages, columns)
        if not rule.languages:      # it was only theirs
            table.rules.remove(rule)
    morphology = getattr(parameters, 'morphology', None)
    if morphology is not None:
        for morph in morphology.morphs:
            before = dict(morph.reflexes)
            for language, source in columns.items():
                if source in before:
                    morph.reflexes[language] = _copied(before[source])
                else:
                    morph.reflexes.pop(language, None)
        morphology._listed = None       # (made for the reflexes it had)
    return parameters


def copied_languages(languages, columns):
    """The languages of a rule that are in it once the languages of
    columns ({language: the language whose column it takes}) take others'
    columns: those copying a language of it, after that language, and not
    those copying one not in it."""
    copies = {}
    for language, source in columns.items():
        copies.setdefault(source, []).append(language)
    result = []
    for language in languages:
        if language not in columns:
            result.append(language)
        result += copies.get(language, [])
    return list(dict.fromkeys(result))


def holder(parameter_tree, upstream, language):
    """The proto-language whose table language (a daughter) is read with:
    the one upstream ({proto-language: daughters}) puts it under, or in a
    run with one table, that table's; None if none."""
    for proto, daughters in (upstream or {}).items():
        if language in daughters and proto in parameter_tree:
            return proto
    return next(iter(parameter_tree)) if len(parameter_tree) == 1 else None


def borrow_columns(parameter_tree, upstream, columns):
    """For a run: give each language of columns ({language: the language
    whose column it reads}) a copy of that column of its table (see
    copy_columns), in parameter_tree ({proto-language: RE.Parameters}), in
    place; the tables' files stay as they are. upstream: {proto-language:
    daughters}. Raises ValueError if a language's table has no column for
    the language it is to read as."""
    by_proto = {}
    for language, source in (columns or {}).items():
        proto = holder(parameter_tree, upstream, language)
        if proto is None:
            continue        # not in the run
        if source not in parameter_tree[proto].table.daughter_languages:
            raise ValueError(f'{language} is to read the column of {source}, but the table of '
                             f'{proto} has no column for {source}')
        by_proto.setdefault(proto, {})[language] = source
    for proto, borrowed in by_proto.items():
        copy_columns(parameter_tree[proto], borrowed)
    return parameter_tree


def add_missing_columns(parameter_tree, upstream, project_path, project_code, table_files,
                        borrowed=()):
    """Give each table of parameter_tree ({proto-language: RE.Parameters})
    a column for each daughter of its proto-language (upstream:
    {proto-language: daughters}) it has none for: in any run an empty
    table, which has no columns; in a tree, any table (a language moved
    into a stage of its own, say). table_files: {proto-language: its
    table's filename, in project_path}. A copy takes such a daughter's
    reflexes from the table it was copied from, by correspondence ID, where
    that table has them; else a daughter that is a proto-language takes
    the proto-forms (see unchanged), and a language none. Returns whether
    any reflexes were filled in so: the tables then differ from their
    files. A language of borrowed (a run setup's columns: it reads
    another's column) gets none."""
    in_tree = len(parameter_tree) > 1
    taken = False
    for proto, parameters in parameter_tree.items():
        table = parameters.table
        if table.daughter_languages and not in_tree:
            continue
        missing = [d for d in upstream.get(proto, [])
                   if d not in table.daughter_languages and d not in borrowed]
        if not missing:
            continue
        source = copied_from(os.path.join(project_path, table_files.get(proto, ''))) \
            if table_files.get(proto) else None
        found = {}
        if source and table.correspondences:
            try:
                source_table = read_table(project_path, project_code, source).table
            except Exception as e:     # gone, or unreadable: the columns stay empty
                print(f'The reflexes of {", ".join(missing)} cannot be taken from {source}: {e}')
                source_table = None
            if source_table is not None:
                found = {c.id: c.daughter_forms for c in source_table.correspondences}
        source_has = {d for forms in found.values() for d in forms}
        table.daughter_languages = list(table.daughter_languages) + missing
        for c in table.correspondences:
            for d in missing:
                if d in source_has:
                    forms = found.get(c.id, {}).get(d, '')
                elif d in upstream:     # a proto-language
                    forms = unchanged(c)
                else:
                    forms = ''
                c.daughter_forms[d] = forms
                taken = taken or any(forms)
    return taken
