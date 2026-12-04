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
ROMANCE's PWR table has PIR ˈ for *ˈ, or ∅)."""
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


def add_missing_columns(parameter_tree, upstream, project_path, project_code, table_files):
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
    files."""
    in_tree = len(parameter_tree) > 1
    taken = False
    for proto, parameters in parameter_tree.items():
        table = parameters.table
        if table.daughter_languages and not in_tree:
            continue
        missing = [d for d in upstream.get(proto, []) if d not in table.daughter_languages]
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
