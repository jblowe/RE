"""Run setups and presets: which languages a run reads, and from which
lexicons.

A project has a lexicon named after each language (cz.data.xml), and may
have others that declare the same language (<lexicon dialecte="cz">), such
as cz.BIG.data.xml. A setup says which languages a run reads, and which of
a language's lexicons. A preset is a setup saved in the project,
PROJECT.<name>.preset.toml, so that anyone who has the project can choose
it (REcli -p NAME, or the project chooser):

    languages = ["bcs", "cz", "pl"]     # which; leave out for all of them

    [lexicons]                          # where not the one named after it
    cz = "cz.BIG.data.xml"

A preset of before, a list of lexicons (lexicons = ["cz.BIG.data.xml",
...]), is read as their languages each reading that lexicon.

Which preset a person last used, and how they changed it, is theirs, not
the project's: the project chooser remembers it in re_settings.toml."""
import json
import os
import re

from utils import lexicon_language, list_attested_languages, resolve_file

SUFFIX = '.preset.toml'


class RunSetup:
    """languages: the languages a run reads, None for all of them (of the
    project, or of its reconstruction tree); lexicons: {language: lexicon
    filename, in the project folder} where a language reads another lexicon
    than the one named after it."""
    def __init__(self, languages=None, lexicons=None):
        self.languages = list(languages) if languages is not None else None
        self.lexicons = dict(lexicons or {})

    def __eq__(self, other):
        return (isinstance(other, RunSetup) and self.languages == other.languages
                and self.lexicons == other.lexicons)

    def __repr__(self):
        return f'RunSetup({self.languages!r}, {self.lexicons!r})'

    def as_dict(self):
        """As TOML has it (in a preset, or in re_settings.toml)."""
        d = {}
        if self.languages is not None:
            d['languages'] = list(self.languages)
        if self.lexicons:
            d['lexicons'] = dict(self.lexicons)
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(d.get('languages'), d.get('lexicons'))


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
    if languages is None and not lexicons:
        raise Exception(f'{shown} lists no languages and no lexicons '
                        f'(languages = [...], or a [lexicons] table)')
    return RunSetup(languages, lexicons)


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
    lines = ['# Which languages a run reads, and from which lexicons (see src/presets.py).']
    if setup.languages is not None:
        lines.append('languages = [' + ', '.join(json.dumps(lg, ensure_ascii=False)
                                                 for lg in setup.languages) + ']')
    if setup.lexicons:
        lines += ['', '[lexicons]']
        lines += [f'{_key(lg)} = {json.dumps(fn, ensure_ascii=False)}'
                  for lg, fn in setup.lexicons.items()]
    filename = preset_path(project_path, project_code, name)
    with open(filename, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return filename


def _key(language):
    bare = language.replace('-', '').replace('_', '')
    return language if bare.isascii() and bare.isalnum() else json.dumps(language, ensure_ascii=False)


def preset_names(project_path, project_code):
    """The presets of a project, by name."""
    from utils import find_candidates
    return find_candidates(project_path, SUFFIX[1:], project_code)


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
