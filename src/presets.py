"""Run setups and presets: what a run reconstructs, from which languages,
with which tables of correspondences, read from which lexicons.

A project has a lexicon named after each language (cz.data.xml), and may
have others that declare the same language (<lexicon dialecte="cz">), such
as cz.BIG.data.xml. It has one or more tables of correspondences
(PROJECT.<name>.correspondences.xml). A setup says which table a run uses,
or which tree of proto-languages it reconstructs in stages, each from its
own table; which languages it reads; and which of a language's lexicons. A
preset is a setup saved in the project, PROJECT.<name>.preset.toml, so that
anyone who has the project can choose it (REcli -p NAME, or the project
chooser). ROMANCE has two:

    table = "standard"                  # ROMANCE.standard.preset.toml

    [tree]                              # ROMANCE.tree.preset.toml: the top first
    PIWR = ["PWR", "it", "scn"]
    PWR = ["PIR", "fr"]
    PIR = ["es", "pt", "oldpt"]

A proto-language of a tree uses the table named after it
(ROMANCE.PIR.correspondences.xml), or the one a [tables] table gives it
(PIR = "standard"). Any preset may also say

    languages = ["bcs", "cz", "pl"]     # which; leave out for all of them

    [lexicons]                          # where not the one named after it
    cz = "cz.BIG.data.xml"

A preset with no table or tree uses the table chosen beside it.

A language may read another language's column of its table, as a dialect
with no column of its own yet may be tried with a sister dialect's
correspondences (see proto_tables.borrow_columns):

    [columns]                           # language = the one whose column it reads
    syang = "tuk"

A preset of before, a list of lexicons (lexicons = ["cz.BIG.data.xml",
...]), is read as their languages each reading that lexicon.

Which preset a person last used, and how they changed it, is theirs, not
the project's: the project chooser remembers it in re_settings.toml."""
import json
import os
import re

from utils import find_candidates, lexicon_language, list_attested_languages, resolve_file

SUFFIX = '.preset.toml'


class RunSetup:
    """languages: the languages a run reads, None for all of them (of the
    project, or of its tree); lexicons: {language: lexicon filename, in the
    project folder} where a language reads another lexicon than the one
    named after it; table: the table of correspondences (its name, as in
    PROJECT.<name>.correspondences.xml), None for the one chosen beside the
    setup; tree: {proto-language: [daughters]}, the top first, to
    reconstruct in stages (None: no tree, one proto-language from the
    table); tables: {proto-language: table name} where a proto-language of
    the tree uses another table than the one named after it; columns:
    {language: the language whose column of its table it reads}, where a
    language reads another's column than its own."""
    def __init__(self, languages=None, lexicons=None, table=None, tree=None, tables=None,
                 columns=None):
        self.languages = list(languages) if languages is not None else None
        self.lexicons = dict(lexicons or {})
        self.table = table or None
        self.tree = {proto: list(daughters) for proto, daughters in tree.items()} if tree else None
        self.tables = dict(tables or {})
        self.columns = dict(columns or {})

    def _key(self):
        return (self.languages, self.lexicons, self.table,
                list(self.tree.items()) if self.tree else None, self.tables, self.columns)

    def __eq__(self, other):
        return isinstance(other, RunSetup) and self._key() == other._key()

    def __repr__(self):
        extra = ''.join(f', {name}={value!r}' for name, value in
                        (('table', self.table), ('tree', self.tree), ('tables', self.tables),
                         ('columns', self.columns))
                        if value)
        return f'RunSetup({self.languages!r}, {self.lexicons!r}{extra})'

    def as_dict(self):
        """As TOML has it (in a preset, or in re_settings.toml)."""
        d = {}
        if self.table:
            d['table'] = self.table
        if self.languages is not None:
            d['languages'] = list(self.languages)
        if self.tree:
            d['tree'] = {proto: list(daughters) for proto, daughters in self.tree.items()}
        if self.tables:
            d['tables'] = dict(self.tables)
        if self.lexicons:
            d['lexicons'] = dict(self.lexicons)
        if self.columns:
            d['columns'] = dict(self.columns)
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(d.get('languages'), d.get('lexicons'), d.get('table'), d.get('tree'),
                   d.get('tables'), d.get('columns'))

    def upstream_text(self):
        """The tree as the upstream setting writes it ('' for none)."""
        return '; '.join(f'{proto}: {", ".join(daughters)}'
                         for proto, daughters in (self.tree or {}).items())


DEFAULT = RunSetup()     # every language, each from the lexicon named after it


def preset_path(project_path, project_code, name):
    return os.path.join(project_path, f'{project_code}.{name}{SUFFIX}')


def read_preset(project_path, project_code, name):
    """The RunSetup a preset holds, its lexicons checked: each must be in
    the project and declare its language."""
    try:
        import tomllib
    except ImportError:
        import tomli as tomllib
    filename = resolve_file(project_path, project_code, name, SUFFIX)
    if filename is None:
        raise Exception(f"--preset '{name}' does not resolve to an existing file in "
                        f"{project_path} (expected {project_code}.{name}{SUFFIX})")
    with open(filename, 'rb') as f:
        data = tomllib.load(f)
    shown = os.path.basename(filename)
    lexicons = data.get('lexicons', {})
    languages = data.get('languages')
    table, tree, tables = data.get('table'), data.get('tree'), data.get('tables', {})
    columns = data.get('columns', {})
    if isinstance(lexicons, list):      # a preset of before: a list of lexicons
        listed = {}
        for name_ in lexicons:
            language = _declared(project_path, name_, shown)
            if language in listed:
                raise Exception(f'{shown} names two lexicons of {language}: '
                                f'{listed[language]} and {name_}')
            listed[language] = name_
        lexicons = listed
    for language, name_ in lexicons.items():
        declared = _declared(project_path, name_, shown)
        if declared not in (language, own_language(project_path, project_code, language)):
            raise Exception(f'{shown} has {name_} for {language}, but it is a lexicon of {declared}')
    for name_ in [table] + list(tables.values()):
        if name_ and not resolve_file(project_path, project_code, name_, TABLE_SUFFIX):
            raise Exception(f'{shown} names the table {name_}, but there is no '
                            f'{project_code}.{name_}{TABLE_SUFFIX}')
    if tree:
        tree = ordered_tree(tree)
        problems = tree_problems(tree, list_attested_languages(project_path))
        if problems:
            raise Exception(f'{shown}: {problems[0]}')
        for proto in tree:
            if proto not in tables and not table and \
                    not resolve_file(project_path, project_code, proto, TABLE_SUFFIX):
                raise Exception(f'{shown}: the proto-language {proto} has no table '
                                f'({project_code}.{proto}{TABLE_SUFFIX}, or one in [tables])')
    problem = columns_problem(columns, list_attested_languages(project_path))
    if problem:
        raise Exception(f'{shown}: {problem}')
    if languages is None and not lexicons and not table and not tree and not columns:
        raise Exception(f'{shown} gives no table, tree, languages, lexicons or columns '
                        f'(table = "...", a [tree] table, languages = [...], or a [lexicons] '
                        f'or [columns] table)')
    return RunSetup(languages, lexicons, table, tree, tables, columns)


def columns_problem(columns, languages):
    """Why columns ({language: the language whose column it reads}) cannot
    be read, the project having languages; None if it can."""
    if not isinstance(columns, dict):
        return 'columns must be a table: language = "the language whose column it reads"'
    for language, source in columns.items():
        if not isinstance(source, str) or not source:
            return f'{language} must name the language whose column it reads'
        if language not in languages:
            return f'{language} is to read the column of {source}, but has no lexicon'
        if source == language:
            return f'{language} is to read the column of {source}, its own'
    return None


def ordered_tree(tree):
    """tree ({proto-language: [daughters]}) with its top first and each
    proto-language before its daughters, as read_settings takes it (a
    tree with no single top is left as it is: tree_problems says why)."""
    daughters = {d for ds in tree.values() for d in ds}
    tops = [proto for proto in tree if proto not in daughters]
    if len(tops) != 1:
        return dict(tree)
    ordered = {}
    def visit(proto):
        if proto in tree and proto not in ordered:
            ordered[proto] = list(tree[proto])
            for daughter in tree[proto]:
                visit(daughter)
    visit(tops[0])
    for proto in tree:          # any not under the top (a cycle)
        ordered.setdefault(proto, list(tree[proto]))
    return ordered


def tree_problems(tree, attested=None):
    """Why tree cannot be reconstructed (see reconstruction_tree.problems)."""
    import reconstruction_tree
    return reconstruction_tree.problems(
        reconstruction_tree.parse(RunSetup(tree=tree).upstream_text()), attested)


def _declared(project_path, name, shown):
    filename = os.path.join(project_path, name)
    if not os.path.isfile(filename):
        raise Exception(f'{shown} names {name}, which is not in {project_path}')
    language = lexicon_language(filename)
    if not language:
        raise Exception(f'{name} declares no language (<lexicon dialecte="...">)')
    return language


def own_language(project_path, project_code, language):
    """The language the lexicon named after language declares (GERMANIC's
    Gothic-O.data.xml declares GotP), or language if it declares none."""
    own = resolve_file(project_path, project_code, language, '.data.xml')
    return (lexicon_language(own) if own else None) or language


def write_preset(project_path, project_code, name, setup):
    """Save setup as the preset name; returns its filename."""
    def strings(values):
        return '[' + ', '.join(json.dumps(v, ensure_ascii=False) for v in values) + ']'
    lines = ['# What a run reconstructs, from which languages, tables and lexicons '
             '(see src/presets.py).']
    if setup.table:
        lines.append(f'table = {json.dumps(setup.table, ensure_ascii=False)}')
    if setup.languages is not None:
        lines.append(f'languages = {strings(setup.languages)}')
    for title, table in (('tree', setup.tree), ('tables', setup.tables),
                         ('lexicons', setup.lexicons), ('columns', setup.columns)):
        if table:
            lines += ['', f'[{title}]']
            lines += [f'{_key(key)} = {strings(value) if isinstance(value, list) else json.dumps(value, ensure_ascii=False)}'
                      for key, value in table.items()]
    filename = preset_path(project_path, project_code, name)
    with open(filename, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return filename


def _key(language):
    bare = language.replace('-', '').replace('_', '')
    return language if bare.isascii() and bare.isalnum() else json.dumps(language, ensure_ascii=False)


def preset_names(project_path, project_code):
    """The presets of a project, by name."""
    return find_candidates(project_path, SUFFIX[1:], project_code)


TABLE_SUFFIX = '.correspondences.xml'


def project_tables(project_path, project_code):
    """{table name: its filename}, as find_candidates names them (cz from
    SLAVIC.cz.correspondences.xml), by name."""
    names = find_candidates(project_path, TABLE_SUFFIX[1:], project_code)
    return {name: os.path.basename(resolve_file(project_path, project_code, name, TABLE_SUFFIX))
            for name in names}


def table_name(project_code, filename):
    """The name of the table filename (cz from SLAVIC.cz.correspondences.xml)."""
    name = os.path.basename(filename)[:-len(TABLE_SUFFIX)]
    return name[len(project_code) + 1:] if name.startswith(project_code + '.') else name


def table_proto_language(project_path, project_code, table):
    """The proto-language a run with the table (a name) alone reconstructs,
    as read_settings names it."""
    from read import read_protolanguage_from_correspondences
    filename = resolve_file(project_path, project_code, table, TABLE_SUFFIX)
    name = read_protolanguage_from_correspondences(filename) if filename else None
    return name or project_code.capitalize()[:4]


def project_lexicons(project_path, project_code):
    """{language: [its lexicons' filenames]}, the languages in the project's
    order, each one's own lexicon (named after it) first, then the others
    that declare its language, by name."""
    files = sorted(f for f in os.listdir(project_path) if f.endswith('.data.xml'))
    declared = {f: lexicon_language(os.path.join(project_path, f)) for f in files}
    result = {}
    for language in list_attested_languages(project_path):
        own = resolve_file(project_path, project_code, language, '.data.xml')
        own = os.path.basename(own) if own else None
        same = {language, declared.get(own)} - {None}
        others = [f for f in files if f != own and declared[f] in same]
        result[language] = ([own] if own else []) + others
    return result


def check_name(name):
    """Why name cannot name a preset, or None if it can."""
    if not name:
        return 'Give it a name.'
    if not re.fullmatch(r'[\w-]+', name):
        return 'Use letters, digits, - and _ only.'
    return None
