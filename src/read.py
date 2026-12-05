import xml.etree.ElementTree as ET
import csv
import io
import os
import RE
import mel
import pickle
import json
import presets
from utils import *  # includes parse_spec_value, spec_display

def read_correspondence_file(filename, name, mels, fuzzy_filename,
                             context_match_type=None):
    """Return syllable canon and table of correspondences.

    `mels` is the already-parsed MEL list (or None) for the whole run -- the
    MEL file is read once, up front, and the same list is shared by every
    proto-language node in the tree rather than being re-read/re-parsed here.
    """
    tree = ET.parse(filename)
    syllable_canon = read_syllable_canon(tree.find('parameters'),
                                        context_match_type_override=context_match_type)
    norm = nfd if syllable_canon.context_match_type == 'glyphs' else nfc
    import morphology
    return RE.Parameters(read_correspondences(tree, norm),
                         syllable_canon,
                         name,
                         mels,
                         read_fuzzy_file(fuzzy_filename, norm)
                         if fuzzy_filename else None,
                         morphology.read_morphology(tree, norm))


def read_syllable_canon(parameters, context_match_type_override=None):
    raw_classes = {}
    raw_supra = []
    raw_spec_str = None   # verbatim <spec value="…"> string from XML
    raw_regex = None
    context_match_type = 'constituent'
    for parameter in parameters:
        if parameter.tag == 'class':
            raw_classes[parameter.attrib.get('name')] = \
                [x.strip() for x in parameter.attrib.get('value').split(',')]
        if parameter.tag == 'canon':
            raw_regex = parameter.attrib.get('value')
        if parameter.tag == 'spec':
            raw_spec_str = parameter.attrib.get('value', '')
            raw_supra = parse_spec_value(raw_spec_str)
        if parameter.tag == 'context_match_type':
            context_match_type = parameter.attrib.get('value')
    if context_match_type_override is not None:
        context_match_type = context_match_type_override
    norm = nfd if context_match_type == 'glyphs' else nfc
    sound_classes = {k: [norm(x) for x in v] for k, v in raw_classes.items()}
    if raw_regex is None:
        raise ValueError(
            "Correspondences file is missing a <canon> element inside <parameters>. "
            "The file may be corrupted or incomplete. "
            "Restore it from a backup or re-add the <canon value=\"…\"/> line."
        )
    regex = norm(raw_regex)
    supra_segmentals = [norm(x) for x in raw_supra]
    return RE.SyllableCanon(sound_classes, regex, supra_segmentals, context_match_type,
                            raw_spec=raw_spec_str)

# Compute all daughter languages referenced in the correspondence
# section of tree.
def all_daughter_languages(tree):
    # dicts are now guaranteed to be sorted by Python
    daughter_languages = dict()
    for correspondence in tree.iterfind('corr'):
        for dialect in correspondence.iterfind('modern'):
            daughter_languages[dialect.attrib.get('dialecte')] = True
    return list(daughter_languages.keys())

def read_context(contextL, contextR, norm=nfc):
    """(left, right) context of a row from its contextL and contextR
    attributes (comma-separated; None where absent), normalized like the
    rest of the table, so that a context matches the forms."""
    def side(text):
        return [norm(x.strip()) for x in text.split(',')] if text else None
    return side(contextL), side(contextR)

def read_correspondences(tree, norm=nfc):
    daughter_languages = all_daughter_languages(tree)
    table = RE.TableOfCorrespondences(daughter_languages)
    for correspondence in tree.iterfind('corr'):
        daughter_forms = {name: '' for name in daughter_languages}
        for dialect in correspondence.iterfind('modern'):
            daughter_forms[dialect.attrib.get('dialecte')] = \
                [norm(seg.text) for seg in dialect.iterfind('seg')
                 if seg.text is not None]
        proto_form_info = correspondence.find('proto')
        contextL = proto_form_info.attrib.get('contextL')
        contextR = proto_form_info.attrib.get('contextR')
        context = read_context(contextL, contextR, norm)
        table.add_correspondence(
            RE.Correspondence(
                correspondence.attrib.get('num'),
                context,
                [x.strip() for x
                 in proto_form_info.attrib.get('syll').split(',')],
                norm(proto_form_info.text),
                daughter_forms))
    for rule in tree.iterfind('rule'):
        daughter_forms = {name: '' for name in daughter_languages}
        input_info = rule.find('input')
        contextL = input_info.attrib.get('contextL')
        contextR = input_info.attrib.get('contextR')
        context = read_context(contextL, contextR, norm)
        outcome_info = rule.find('outcome')
        languages = [x.strip() for x in outcome_info.attrib.get('languages').split(',')]
        table.add_rule(
            RE.Rule(
                rule.attrib.get('num'),
                context,
                # a lost segment may be written as an empty <outcome/>
                norm(input_info.text or ''),
                [x.strip() for x
                 in norm(outcome_info.text or '').split(',')],
                languages,
                int(rule.attrib.get('stage'))))
    for quirk in tree.iterfind('quirk'):
        table.add_quirk(
            RE.Quirk(quirk.attrib.get('id') or '',
                     norm(quirk.find('source_id').text) or '',
                     norm(quirk.find('lg').text) or '',
                     norm(quirk.find('lx').text) or '',
                     norm(quirk.find('gl').text) or '',
                     norm(quirk.find('alternative').text) or '',
                     norm(quirk.find('analysis_slot').text) or '',
                     norm(quirk.find('analysis_value').text) or '',
                     [norm(q.text) for q in quirk.findall('note')],
                     type=norm(quirk.findtext('type') or '').strip()))
    return table

def skip_comments(reader):
    """The rows of a CSV reader but blank ones and comments (a # in the
    first cell)."""
    for row in reader:
        if not any(cell.strip() for cell in row) or '#' in row[0]:
            continue
        yield row


def read_csv_table(filename, columns=0):
    """(header, rows) of a CSV file, separated by tabs (as File > Export
    writes them), commas or semicolons (as spreadsheets save them),
    whichever its first line has most of. Blank rows and comments are
    skipped (see skip_comments), and each row is padded with empty cells to
    the header's width (at least columns), since a spreadsheet may leave out
    empty cells at the end of a row."""
    try:
        with open(filename, 'r', encoding='utf-8-sig', newline='') as csvfile:
            text = csvfile.read()
    except UnicodeDecodeError:
        raise ValueError(f'{os.path.basename(filename)} is not UTF-8 text. Save it as '
                         f'UTF-8 (in Excel: CSV UTF-8) and import it again.') from None
    first_line = next((line for line in text.splitlines() if line.strip()), '')
    delimiter = max('\t,;', key=first_line.count)
    rows = list(skip_comments(csv.reader(io.StringIO(text), delimiter=delimiter)))
    if not rows:
        raise ValueError(f'{os.path.basename(filename)} has no header row.')
    header, rows = rows[0], rows[1:]
    width = max(len(header), columns)
    return header, [row + [''] * (width - len(row)) for row in rows]


def read_csv_correspondences(filename, daughter_languages):
    table = RE.TableOfCorrespondences(daughter_languages)
    with open(filename, 'r', encoding='utf-8') as csvfile:
        reader = csv.reader(csvfile, delimiter='\t')
        # element of redundancy here, but we can't assume order
        n1 = list(skip_comments(reader))
        names = [x.strip() for x in n1[0][5:]]
        for row in n1[1:]:
            row = [r.replace('=',',') for r in row]
            reordered_row = [row[0], row[4], row[2], row[3]] + row[5:]
            table.add_correspondence(
                RE.Correspondence.from_row(reordered_row, names))
    return table

# xml reading
def parse_upstream(upstream_str):
    result = {}
    for u in upstream_str.split(';'):
        u = u.strip()
        if not u:
            continue
        [pl, lgs] = u.split(':')
        pl = pl.strip()
        lgs = [l.strip() for l in lgs.split(',')]
        result[pl] = lgs
    return result

def read_settings(project_path, project_code, recon_token, mel_token=None, fuzzy_token=None, upstream=None, context_match_type=None, preset=None, setup=None):
# f read_settings(filename, mel=None, recon=None, fuzzy=None):

    """Build RE.ProjectSettings from project directory and parameters.

    setup (a presets.RunSetup), or else the preset it names, says which
    languages to read, and from which lexicons; a language it does not give
    a lexicon reads the one named after it. Its table is read if no
    recon_token is given, and its tree if no upstream is; the setup leaves
    languages out of the tree, and a language it runs may read another's
    column of its table (settings.columns: see proto_tables.borrow_columns).
    upstream: text (PIWR: PWR, it, scn; ...), or {proto-language:
    [daughters]}, the top first."""
    if setup is None and preset:
        setup = presets.read_preset(project_path, project_code, preset)
    setup = setup or presets.DEFAULT
    recon_token = recon_token or setup.table
    if not upstream and setup.tree:
        upstream = setup.tree
    languages = None
    # downstream = []
    proto_language = None
    proto_languages = None
    mel_filenames = {}
    reconstructions = {}
    fuzzy_filenames = {}
    other = {}
    upstream_map = None
    if upstream:
        upstream_map = dict(upstream) if isinstance(upstream, dict) else parse_upstream(upstream)
        proto_lang_keys = set(upstream_map.keys())
        languages = [lg for lgs in upstream_map.values() for lg in lgs if lg not in proto_lang_keys]
    # 1) correspondences
    recon_file = resolve_file(project_path, project_code, recon_token, '.correspondences.xml')
    if recon_file is None and upstream_map is None:
        raise Exception(f"Could not find correspondences file for -t/--recon '{recon_token}' in {project_path}")
    elif upstream_map is not None:
        proto_languages = {}
        for pl in upstream_map.keys():
            if pl in setup.tables:
                pl_recon_file = resolve_file(project_path, project_code, setup.tables[pl],
                                             '.correspondences.xml')
                if pl_recon_file is None:
                    raise Exception(f"No table {setup.tables[pl]} for proto-language '{pl}' in "
                                    f"{project_path}: expected {project_code}.{setup.tables[pl]}"
                                    f".correspondences.xml")
            else:
                pl_recon_file = resolve_file(project_path, project_code, pl, '.correspondences.xml')
            if pl_recon_file is not None:
                # Each proto-language has its own correspondences file — use it.
                print(f'using {pl} correspondences: {pl_recon_file}')
            elif recon_file is not None:
                # Fall back to the -t/--recon file for this level.
                pl_recon_file = recon_file
                print(f'using -t/--recon {recon_token} for {pl}: {recon_file}')
            else:
                raise Exception(
                    f"No correspondences file found for proto-language '{pl}' in {project_path}. "
                    f"Expected {project_code}.{pl}.correspondences.xml")
            proto_languages[pl] = pl_recon_file
    else:
        proto_language = read_protolanguage_from_correspondences(os.path.join(project_path, recon_file))
        if proto_language is None:
            proto_language = project_code.capitalize()[:4]
            print(f"Could not determine protolanguage for {recon_file}.")
            print(f"Using 1st 4 letters of project, title case: {proto_language}")
        else:
            print(f'using protolanguage {proto_language} from {recon_file}')
        proto_languages = {proto_language: recon_file}

    upstream_target = next(iter(proto_languages))

    # 2) languages / attested lexicons
    if languages is None:
        languages = list_attested_languages(project_path)
        if setup.languages is not None:
            unknown = [lg for lg in setup.languages if lg not in languages]
            if unknown:
                raise Exception(f"The languages {', '.join(unknown)} have no lexicon "
                                f"in {project_path}")
            languages = [lg for lg in languages if lg in setup.languages]
    elif setup.languages is not None:
        # the tree, without the languages the setup leaves out
        languages = [lg for lg in languages if lg in setup.languages]
        upstream_map = {pl: [lg for lg in lgs if lg in proto_lang_keys or lg in setup.languages]
                        for pl, lgs in upstream_map.items()}
        empty = [pl for pl, lgs in upstream_map.items() if not lgs]
        if empty:
            raise Exception(f"{', '.join(empty)} has no languages left in the tree "
                            f"once the setup leaves some out")
    if not languages and setup.languages is not None:
        raise Exception('The setup leaves every language out: choose at least one to run')
    if not languages:
        raise Exception(f'No attested lexicons found in {project_path} (expected *.<LANG>.data.xml)')

    attested = {}
    for lg in languages:
        fn = (os.path.join(project_path, setup.lexicons[lg]) if lg in setup.lexicons
              else resolve_file(project_path, project_code, lg, '.data.xml'))
        if not fn or not os.path.isfile(fn):
            raise Exception(f"Language '{lg}' requested, but file not found: "
                            f"{setup.lexicons.get(lg) or f'*.{lg}.data.xml'}")
        attested[lg] = fn

    # 3) MEL / fuzzy
    mel_file = resolve_file(project_path, project_code, mel_token, '.mel.xml')
    if mel_token is not None and mel_file is None:
        raise Exception(f"--mel '{mel_token}' does not resolve to an existing file in {project_path} (expected {project_code}.{mel_token}.mel.xml)")

    fuzzy_file = resolve_file(project_path, project_code, fuzzy_token, '.fuz.xml')
    if fuzzy_token is not None and fuzzy_file is None:
        raise Exception(
            f"--fuzzy '{fuzzy_token}' does not resolve to an existing file in {project_path}. "
            f"Tried {project_code}.{fuzzy_token}.fuz.xml and {project_code}.{fuzzy_token}.xml")

    # 4) action graph
    upstream_graph = upstream_map if upstream_map is not None else {upstream_target: languages}
    downstream = []
    other = {
        'title': f'{project_code} reconstruction ({recon_token or upstream_target})',
        'mels': {},
        'fuzzies': {},
        'reconstructions': {},
    }

    # 5) Auto-detect context_match_type from the upstream-target correspondences
    #    file when the caller has not supplied an explicit override.  This
    #    ensures that read_attested_lexicons later applies the same Unicode
    #    normalisation (NFC vs NFD) as the correspondence table itself — without
    #    this, a 'glyphs'-mode project loads lexicons in NFC while rule tokens
    #    are NFD, causing every form with a combining character to fail.
    if context_match_type is None:
        first_corr = os.path.join(project_path,
                                  next(iter(proto_languages.values())))
        try:
            _sc = read_syllable_canon(ET.parse(first_corr).find('parameters'))
            context_match_type = _sc.context_match_type
        except Exception:
            pass

    # Decisions to merge overlapping cognate sets, if the project has any
    merges_file = f'{project_code}.merges.xml'
    if not os.path.isfile(os.path.join(project_path, merges_file)):
        merges_file = None

    return RE.ProjectSettings(
        project_path,
        mel_file,
        attested,
        proto_languages,
        upstream_target,
        upstream_graph,
        downstream,
        other,
        fuzzy_filename=fuzzy_file,
        context_match_type=context_match_type,
        merges_filename=merges_file,
        columns={language: source for language, source in setup.columns.items()
                 if language in attested},
    )


# returns a generator returning the modern form and its gloss
def read_lexicon(xmlfile, norm=nfc):
    tree = ET.parse(xmlfile)
    language = tree.getroot().attrib.get('dialecte')
    forms = [RE.ModernForm(language,
                           # .text stops at the first child element, so a
                           # headword like "¹hə <suffix>-nə</suffix>" yields
                           # "¹hə " -- strip the trailing space or the form
                           # can never parse.
                           norm((entry.find('hw').text or '').strip())
                           if entry.find('hw') is not None
                           else '',
                           # fallback to provided gloss if there is no
                           # 'normalized' gloss
                           entry.find('ngl').text
                           if entry.find('ngl') is not None
                           else entry.find('gl').text,
                           entry.attrib.get('id')
                           )
             for entry in tree.iterfind('entry')]
    return RE.Lexicon(language, forms, [])

# returns a generator returning the modern form and its gloss
def create_lexicon_from_parms(language_forms):
    lexicons = {}
    for language,form in language_forms:
        forms = [RE.ModernForm(language,form,'','')]
        lexicons[language] = RE.Lexicon(language, forms, [])
    return lexicons


def read_attested_lexicons(settings, languages=None):
    """The lexicons of settings (of languages only, if given)."""
    norm = nfd if getattr(settings, 'context_match_type', None) == 'glyphs' else nfc
    return {language: read_lexicon(os.path.join(settings.directory_path,
                                                settings.attested[language]),
                                   norm=norm)
            for language in (settings.attested if languages is None else languages)}


def read_tabular_lexicons(filename, columns, delimiter='\t'):
    (gloss_column, id_column, data_start_column) = columns
    with open(filename, 'r', encoding='utf-8') as csvfile:
        reader = csv.reader(csvfile, delimiter=delimiter)
        # element of redundancy here, but we can't assume order
        n1 = list(skip_comments(reader))
        names = [x.strip() for x in n1[0][data_start_column:]]
        #names = [x.strip() for x in list(skip_comments(reader))[data_start_column:]]
        forms_dict = {name: [] for name in names}
        for row in n1[1:]:
            gloss = row[gloss_column]
            id = row[id_column]
            for language, form in zip(names, row[data_start_column:]):
                form = form.strip()
                if form:
                    forms_dict[language].append(RE.ModernForm(language, form, gloss, id))
        return [RE.Lexicon(language, forms, []) for language, forms in forms_dict.items()]


def read_header_line(filename, delimiter='\t'):
    with open(filename, 'r', encoding='utf-8') as csvfile:
        reader = csv.reader(csvfile, delimiter=delimiter)
        # return first row (header)
        return skip_comments(reader)


_XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'


def read_mel_file(filename):
    try:
        tree = ET.parse(filename)
        mels = []
        for child in tree.iterfind('mel'):
            # Skip empty <gl/> elements (e.g. <gl pivot="notfound"/>): their
            # text is None, which crashed gloss matching downstream.
            gl_elements = [seg for seg in child.iterfind('gl')
                           if seg.text and seg.text.strip()]
            if not gl_elements:
                continue
            glosses = [seg.text for seg in gl_elements]
            gloss_langs = {seg.text: seg.attrib[_XML_LANG]
                           for seg in gl_elements if _XML_LANG in seg.attrib}
            # Optional provenance, e.g. source="core" | "extra" (see
            # docs/TGTM-mel-comparison.md). Carried, not yet used for matching.
            gloss_sources = {seg.text: seg.attrib['source']
                             for seg in gl_elements if 'source' in seg.attrib}
            mels.append(mel.Mel(glosses, child.attrib.get('id'), gloss_langs,
                                gloss_sources))
        return mels
    except:
        print(f'could not process mel file: {filename}')
        return []


def get_element(language, entry, field):
    # return element.text if element else ''
    element = entry.find(field)
    if element is None:
        id = entry.attrib['id']
        print(f'Missing {field} field: {language}, id: {id}')
        return ''
    else:
        return element.text


# Return a map from representatives to the class they map to.
def read_fuzzy_file(filename, norm=nfc):
    mapping = dict()
    for child in ET.parse(filename).iterfind('item'):
        dialect = child.attrib.get('dial')
        target = norm(child.attrib.get('to'))
        for representative in child:
            previous_target = mapping.get(representative, False)
            if previous_target:
                raise Exception(f'ambiguous fuzzing for {representative}',
                                'it maps to both {target} and {previous_target}')
            else:
                mapping[(dialect, norm(representative.text))] = target
    return mapping

def read_proto_lexicon(filename):
    with open(filename, 'rb') as f:
        return pickle.load(f)
