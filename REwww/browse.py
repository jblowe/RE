"""REwww/browse.py – the Browse pane.

Lists the XML files in a project's directory, grouped by type, and renders a
chosen one with the standard stylesheet for its type. Only the project
directory itself is read (not its runs/ folder), and only these kinds of file:
.xml; presets (PROJECT.<name>.preset.toml, listed first) and legacy data files
(.DAT and .DIS), which are shown as plain text; and .csv and .tsv files (listed
last), which are shown as tables.

A file's type comes from its root element, not from its name, so files named
in older ways (DIS.classes.xml, fromMM.xml, ...) are recognised too. An XML
file whose root is not one of the known ones is listed under "Other XML" and
shown as indented source. That includes class files (root <parameters>, e.g.
DIS.classes.xml): the one stylesheet named for parameters,
params2html-view.xsl, matches a different, older root (<params>).
"""

import csv
import html as _html
import io
import os

import lxml.etree as ET

import browse_diff
import presets
import xslt


# (key, group label, root element, standard stylesheet, alternative views)
# Group order is the order of this list. A view is (key, label, stylesheet);
# the first view is the default and is the type's standard rendering.
TYPES = [
    ('toc',           'Tables of correspondences', 'tableOfCorr',    'toc2html-view.xsl',          []),
    ('fuzzy',         'Fuzzy rules',               'fuzzy',          'fuzzy2html.xsl',             []),
    ('mel',           'MELs',                      'semantics',      'mel2html.xsl',               []),
    ('lexicon',       'Lexicons',                  'lexicon',        'lexicon2html.xsl',
        [('paragraph', 'Paragraph', 'lexicon2html.xsl'),
         ('table',     'Table',     'lexicon2table.xsl'),
         ('lexware',   'Lexware',   'lexicon2lexware.xsl')]),
    ('sets',          'Sets',                      'reconstruction', 'sets2html.xsl',
        [('paragraph', 'Paragraph', 'sets2html.xsl'),
         ('table',     'Table',     'sets2tabular.xsl')]),
    ('slot_analysis', 'Slot analysis reports',     'slot_analysis',  'slot-analysis2html.xsl',     []),
]
PRESET_KEY   = 'preset'
PRESET_LABEL = 'Presets'
OTHER_KEY   = 'other'
OTHER_LABEL = 'Other XML (shown as source)'
DATA_KEY    = 'data'
DATA_LABEL  = 'Legacy data files'
DATA_SUFFIXES = ('.dat', '.dis')            # in either case
CSV_KEY     = 'csv'
CSV_LABEL   = '.CSV files'
CSV_SUFFIXES = ('.csv', '.tsv')             # in either case

# Types the Browse pane can edit: type key -> edit-form stylesheet. The forms
# are saved by routes.py (_build_toc_xml / _build_mel_xml / _build_fuz_xml).
EDITORS = {
    'toc':   'toc2html-edit.xsl',
    'mel':   'mel2html-edit.xsl',
    'fuzzy': 'fuzzy2html-edit.xsl',
}

_BY_ROOT = {t[2]: t for t in TYPES}
_ORDER   = {t[0]: i + 1 for i, t in enumerate(TYPES)}
_ORDER[PRESET_KEY] = 0                      # presets come first
_ORDER[OTHER_KEY] = len(TYPES) + 1
_ORDER[DATA_KEY]  = len(TYPES) + 2
_ORDER[CSV_KEY]   = len(TYPES) + 3          # tables of text come last

# A file shown as source or as text is cut off here, so a huge file cannot
# stall the browser.
MAX_SOURCE_CHARS = 1_000_000


def _root_name(path):
    """Local name of the file's root element, or None if it cannot be read
    as XML. Stops at the first element, so large files cost almost nothing."""
    try:
        for _event, el in ET.iterparse(path, events=('start',)):
            return ET.QName(el.tag).localname
    except (ET.XMLSyntaxError, OSError):
        return None
    return None


FAMILIES_VIEW = 'families-'   # + a level's name: the families of that level


def _sets_views(path):
    """Isolates / failures views, offered only when the sets file has any;
    and a view for each level of families above the word (Roots, Stems: the
    coarsest first) when it has them (its table had a morphology)."""
    try:
        root = ET.parse(path).getroot()
    except (ET.XMLSyntaxError, OSError):
        return []
    views = []
    if root.find('.//isolates/rfx') is not None:
        views.append(('isolates', 'Isolates', 'isolates2html.xsl'))
    if root.find('.//failures/rfx') is not None:
        views.append(('failures', 'Failures', 'failures2html.xsl'))
    for level in reversed(root.findall('families/level')):
        name = level.get('name', '')
        views.append((FAMILIES_VIEW + name, name[:1].upper() + name[1:] + 's',
                      'families2html.xsl'))
    return views


def is_preset(name):
    return name.lower().endswith(presets.SUFFIX)


def is_data(name):
    return name.lower().endswith(DATA_SUFFIXES)


def is_csv(name):
    return name.lower().endswith(CSV_SUFFIXES)


def is_listed(name):
    """Whether a file of this name is one the pane shows."""
    return (not name.startswith('.')
            and (name.lower().endswith('.xml') or is_preset(name)
                 or is_data(name) or is_csv(name)))


def classify(path):
    """(type key, group label, [view key/label dicts]) for a listed file."""
    if is_preset(path):
        return PRESET_KEY, PRESET_LABEL, []
    if is_data(path):
        return DATA_KEY, DATA_LABEL, []
    if is_csv(path):
        return CSV_KEY, CSV_LABEL, []
    root = _root_name(path)
    t = _BY_ROOT.get(root)
    if t is None:
        return OTHER_KEY, OTHER_LABEL, []
    key, label, _root, _xsl, views = t
    views = list(views)
    if key == 'sets':
        views += _sets_views(path)
    return key, label, [{'key': k, 'label': lab} for k, lab, _ in views]


def list_files(project_path):
    """The project directory's listed files, ordered by type and then name.

    Each entry: {name, type, group, size, views, diff, editable}; diff is
    'ready' if the file can be compared with an earlier commit, 'stub' if that
    is planned, or None (browse_diff.status); editable is True for the types
    in EDITORS.
    """
    entries = []
    try:
        names = os.listdir(project_path)
    except OSError:
        return []
    for name in names:
        full = os.path.join(project_path, name)
        if not is_listed(name) or not os.path.isfile(full):
            continue
        key, group, views = classify(full)
        entries.append({'name': name, 'type': key, 'group': group,
                        'size': os.path.getsize(full), 'views': views,
                        'diff': browse_diff.status(key),
                        'editable': key in EDITORS})
    entries.sort(key=lambda e: (_ORDER[e['type']], e['name'].lower()))
    return entries


def resolve(project_path, name):
    """Absolute path of a listed file, or None.

    Only a bare file name directly inside the project directory is accepted:
    no sub-directories, no '..', nothing that resolves outside the project
    (symbolic links included), and only the kinds of file that are listed.
    """
    if not name or os.path.basename(name) != name or not is_listed(name):
        return None
    root = os.path.realpath(project_path)
    full = os.path.realpath(os.path.join(project_path, name))
    if os.path.dirname(full) != root or not os.path.isfile(full):
        return None
    return full


def _cut(text):
    """(text cut to MAX_SOURCE_CHARS, the note saying so, or '')."""
    if len(text) <= MAX_SOURCE_CHARS:
        return text, ''
    return (text[:MAX_SOURCE_CHARS],
            '<p class="text-muted small">Shown up to the first '
            f'{MAX_SOURCE_CHARS:,} characters.</p>')


def _source_html(path):
    try:
        text = ET.tostring(ET.parse(path), pretty_print=True,
                           encoding='unicode')
    except (ET.XMLSyntaxError, OSError) as exc:
        return (f'<p class="text-danger">Could not read '
                f'<code>{_html.escape(os.path.basename(path))}</code> as XML: '
                f'{_html.escape(str(exc))}</p>')
    text, note = _cut(text)
    return ('<p class="text-muted small">No stylesheet for this kind of XML; '
            'showing the source.</p>'
            f'{note}<pre class="browse-source">{_html.escape(text)}</pre>')


def _read_text(path):
    """(the start of a file that is not XML, the note saying it was cut, or ''),
    raising OSError."""
    with open(path, encoding='utf-8-sig', errors='replace', newline=None) as f:
        return _cut(f.read(MAX_SOURCE_CHARS + 1))


def _unreadable(path, exc):
    return (f'<p class="text-danger">Could not read '
            f'<code>{_html.escape(os.path.basename(path))}</code>: '
            f'{_html.escape(str(exc))}</p>')


def _text_html(path):
    """A file that is not XML (a preset, a data file), as it is on disk."""
    try:
        text, note = _read_text(path)
    except OSError as exc:
        return _unreadable(path, exc)
    return f'{note}<pre class="browse-source">{_html.escape(text)}</pre>'


def _delimiter(path, text):
    """Tab or comma. A .tsv file has tabs; so do many files named .csv, so
    those are judged by their first lines (comment lines aside)."""
    if path.lower().endswith('.tsv'):
        return '\t'
    lines = [line for line in text.split('\n', 200)[:200]
             if line.strip() and not line.startswith('#')]
    return '\t' if 2 * sum('\t' in line for line in lines) > len(lines) else ','


def _is_number(cell):
    return cell.strip().replace('.', '', 1).isdigit()


def _is_heading(row):
    """Whether a table's first row names its columns: most of its cells are
    not numbers (a list such as "12<tab>be" has no heading row)."""
    cells = [c for c in row if c.strip()]
    return 2 * sum(map(_is_number, cells)) < len(cells)


def _table_html(path):
    """A .csv or .tsv file as a table. Empty rows are left out; a line starting
    with # that has nothing in its other cells is a comment, across the table."""
    try:
        text, note = _read_text(path)
    except OSError as exc:
        return _unreadable(path, exc)
    delimiter = _delimiter(path, text)
    # In a tab-delimited file a quotation mark is just a character; read as a
    # quote, a stray one would run many lines into one cell.
    quoting = csv.QUOTE_NONE if delimiter == '\t' else csv.QUOTE_MINIMAL
    try:
        rows = [row for row in csv.reader(io.StringIO(text), delimiter=delimiter,
                                          quoting=quoting)
                if any(c.strip() for c in row)]
    except csv.Error as exc:
        return _unreadable(path, exc)
    if not rows:
        return '<p class="text-muted">The file is empty.</p>'

    def comment(row):
        return row[0].startswith('#') and not any(c.strip() for c in row[1:])

    width = max((len(r) for r in rows if not comment(r)), default=1)

    def cells(row, tag):
        row = row + [''] * (width - len(row))
        return ''.join(f'<{tag}>{_html.escape(c)}</{tag}>' for c in row)

    head, body = '', []
    seen_data = False
    for row in rows:
        if comment(row):
            body.append(f'<tr><td colspan="{width}" class="text-muted">'
                        f'{_html.escape(row[0])}</td></tr>')
            continue
        if not seen_data and _is_heading(row):
            head = f'<thead><tr>{cells(row, "th")}</tr></thead>'
        else:
            body.append(f'<tr>{cells(row, "td")}</tr>')
        seen_data = True
    return (f'{note}<div class="table-responsive">'
            '<table class="table table-sm table-bordered table-striped browse-table">'
            f'{head}<tbody>{"".join(body)}</tbody></table></div>')


def render(path, view=None):
    """HTML for a file, from the standard stylesheet for its type.

    view picks one of the type's alternative views; an unknown or missing view
    gives the standard one.
    """
    key, _group, _views = classify(path)
    if key in (PRESET_KEY, DATA_KEY):
        return _text_html(path)
    if key == CSV_KEY:
        return _table_html(path)
    if key == OTHER_KEY:
        return _source_html(path)
    t = next(t for t in TYPES if t[0] == key)
    stylesheet = t[3]
    if key == 'sets' and view and view.startswith(FAMILIES_VIEW):
        return xslt.xml_to_html(path, 'families2html.xsl',
                                {'level': view[len(FAMILIES_VIEW):], 'browse': '1'})
    if key == 'sets':
        extra = {'isolates': 'isolates2html.xsl', 'failures': 'failures2html.xsl'}
        known = {k: s for k, _l, s in t[4]}
        known.update(extra)
        stylesheet = known.get(view, stylesheet)
    else:
        stylesheet = {k: s for k, _l, s in t[4]}.get(view, stylesheet)
    return xslt.xml_to_html(path, stylesheet)


def render_edit(path):
    """The edit form for a file of an editable type (EDITORS), as HTML wrapped
    in a div carrying the file's name; None if the type has no editor."""
    key = classify(path)[0]
    stylesheet = EDITORS.get(key)
    if stylesheet is None:
        return None
    name = os.path.basename(path)
    params = {'mel_filename': name} if key == 'mel' else None
    form = xslt.xml_to_html(path, stylesheet, params)
    return f'<div data-browse-file="{_html.escape(name, quote=True)}">{form}</div>'
