"""Create a new project on disk -- what REgtk's New Project wizard does.

A new project is a directory holding

    NAME.<lang>.data.xml                 one lexicon per language
    NAME.standard.correspondences.xml    the table of correspondences

and an entry in projects.toml that names the directory.

A lexicon comes either from a file the user picked or from entries typed in
the wizard. An RE lexicon (XML) is copied as it is, so none of its other
fields (spellings, normalized glosses, xml:lang, ...) are lost; a table
(CSV/TSV) and typed entries are written as a new lexicon.

The table of correspondences starts out empty: it holds only the
<parameters> block every table needs to be read, with a placeholder
syllable canon the user replaces in the main window.
"""
import csv
import os
import re
import shutil
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import lxml.etree as ET

import RE
import projects
import read
import serialize

# Project names and language codes become parts of file names such as
# NAME.<lang>.data.xml, which are split on dots to find the language, so
# neither may contain a dot (or a path separator, or a space).
_NAME = re.compile(r'^[\w-]+$')

RECON_TOKEN = 'standard'
PLACEHOLDER_CANON = '(C*V)+C*'

_TABLE_HEADERS = {'form', 'forms', 'word', 'words', 'hw', 'headword',
                  'lexeme', 'lx', 'reflex', 'gloss', 'gl', 'meaning'}


@dataclass
class LanguageSource:
    """One lexicon of the new project.

    source_file is an RE lexicon (XML) to copy as it is; entries are then
    only a preview of it. Without a source_file, the (form, gloss) entries
    are written as a new lexicon."""
    code: str
    entries: List[Tuple[str, str]] = field(default_factory=list)
    source_file: Optional[str] = None


def repo_root() -> str:
    return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))


def default_directory(name: str) -> str:
    return os.path.join(repo_root(), 'projects', name)


def check_name(name: str, what: str = 'Project name') -> Optional[str]:
    """Why name cannot be used as a project name or language code, or None."""
    if not name:
        return f'{what} is empty.'
    if not _NAME.match(name):
        return (f'{what} "{name}" may only contain letters, digits, '
                f'"-" and "_" (no dots or spaces).')
    return None


def check_directory(directory: str) -> Optional[str]:
    """Why a new project cannot be made in directory, or None."""
    if not directory:
        return 'No folder chosen.'
    if os.path.exists(directory):
        if not os.path.isdir(directory):
            return f'{directory} is a file, not a folder.'
        if os.listdir(directory):
            return f'{directory} already exists and is not empty.'
    return None


def check_project(name: str, directory: str) -> Optional[str]:
    """Why a project called name cannot be made in directory, or None."""
    problem = check_name(name)
    if problem:
        return problem
    if name in (projects.get_dirs() or {}):
        return f'A project called "{name}" already exists.'
    return check_directory(directory)


def check_languages(languages: List[LanguageSource]) -> Optional[str]:
    """Why these lexicons cannot make up a project, or None."""
    if not languages:
        return 'Add at least one language.'
    seen = set()
    for language in languages:
        problem = check_name(language.code, 'Language code')
        if problem:
            return problem
        if language.code in seen:
            return f'Language "{language.code}" is listed twice.'
        seen.add(language.code)
        if language.source_file is None and not any(form for form, _ in language.entries):
            return f'Language "{language.code}" has no entries.'
    return None


def language_from_filename(path: str) -> str:
    """A language code guessed from a lexicon's file name:
    ROMANCE.es.data.xml -> es, spanish.csv -> spanish."""
    stem = os.path.basename(path)
    for suffix in ('.data.xml', '.xml', '.csv', '.tsv', '.tab', '.txt'):
        if stem.lower().endswith(suffix):
            stem = stem[:-len(suffix)]
            break
    stem = stem.rsplit('.', 1)[-1]
    return re.sub(r'[^\w-]+', '_', stem).strip('_')


def is_lexicon_xml(path: str) -> bool:
    return path.lower().endswith('.xml')


def read_lexicon_file(path: str) -> LanguageSource:
    """Read a lexicon the user picked: an RE lexicon (XML), or a table
    (CSV/TSV) whose first two columns are form and gloss."""
    if is_lexicon_xml(path):
        try:
            root = ET.parse(path).getroot()
        except ET.XMLSyntaxError as e:
            raise ValueError(f'{os.path.basename(path)} is not well-formed XML: {e}')
        if root.tag != 'lexicon':
            raise ValueError(f'{os.path.basename(path)} is not an RE lexicon '
                             f'(its root element is <{root.tag}>, not <lexicon>).')
        lexicon = read.read_lexicon(path)
        return LanguageSource(code=lexicon.language or language_from_filename(path),
                              entries=[(form.glyphs, form.gloss or '')
                                       for form in lexicon.forms],
                              source_file=path)
    return LanguageSource(code=language_from_filename(path),
                          entries=read_table_file(path))


def read_table_file(path: str) -> List[Tuple[str, str]]:
    """(form, gloss) rows of a CSV/TSV file: form in the first column, gloss
    in the second. A header row, blank rows and #-comment rows are skipped."""
    with open(path, encoding='utf-8-sig', newline='') as f:
        text = f.read()
    first_line = next((line for line in text.splitlines() if line.strip()), '')
    if '\t' in first_line:
        delimiter = '\t'
    else:
        try:
            delimiter = csv.Sniffer().sniff(first_line, delimiters=',;').delimiter
        except csv.Error:
            delimiter = ','
    rows = [row for row in csv.reader(text.splitlines(), delimiter=delimiter)
            if row and any(cell.strip() for cell in row)
            and not row[0].lstrip().startswith('#')]
    if rows and rows[0][0].strip().lower() in _TABLE_HEADERS:
        rows = rows[1:]
    return [(row[0].strip(), row[1].strip() if len(row) > 1 else '')
            for row in rows if row[0].strip()]


def lexicon_filename(name: str, code: str) -> str:
    return f'{name}.{code}.data.xml'


def correspondences_filename(name: str) -> str:
    return f'{name}.{RECON_TOKEN}.correspondences.xml'


def _copy_lexicon(source: str, destination: str, code: str) -> None:
    """Copy an RE lexicon, renaming its language to code if need be."""
    tree = ET.parse(source)
    if tree.getroot().get('dialecte') == code:
        shutil.copyfile(source, destination)
        return
    tree.getroot().set('dialecte', code)
    with open(destination, 'wb') as f:
        f.write(ET.tostring(tree, xml_declaration=True, encoding='utf-8'))
        f.write(b'\n')


def _write_lexicon(destination: str, code: str, entries) -> None:
    forms = [RE.ModernForm(code, form, gloss, None)
             for form, gloss in entries if form]
    serialize.serialize_lexicon(RE.Lexicon(code, forms), destination)


def _write_empty_correspondences(destination: str, name: str, codes) -> None:
    canon = RE.SyllableCanon({}, PLACEHOLDER_CANON, [], 'constituent', raw_spec='')
    table = RE.TableOfCorrespondences(list(codes))
    serialize.serialize_correspondence_file(
        destination, RE.Parameters(table, canon, name, None, None))


def create_project(name: str, directory: str,
                   languages: List[LanguageSource]) -> List[str]:
    """Make the project's directory and files and register it in
    projects.toml. Returns the files written. Nothing is left behind if
    any step fails."""
    problem = check_project(name, directory) or check_languages(languages)
    if problem:
        raise ValueError(problem)
    directory = os.path.abspath(directory)
    made_directory = not os.path.exists(directory)
    written = []
    try:
        os.makedirs(directory, exist_ok=True)
        for language in languages:
            path = os.path.join(directory, lexicon_filename(name, language.code))
            if language.source_file:
                _copy_lexicon(language.source_file, path, language.code)
            else:
                _write_lexicon(path, language.code, language.entries)
            written.append(path)
        path = os.path.join(directory, correspondences_filename(name))
        _write_empty_correspondences(path, name, [l.code for l in languages])
        written.append(path)
        projects.add_project(name, directory)
    except BaseException:
        if made_directory:
            shutil.rmtree(directory, ignore_errors=True)
        else:
            for path in written:
                if os.path.exists(path):
                    os.remove(path)
        raise
    return written
