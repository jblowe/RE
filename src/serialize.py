import os
import re
import time
import collections
import lxml.etree as ET
import RE
import mel as mel_mod
import utils
from utils import spec_display, spec_for_storage
import inspect
import pickle
import json
import csv
import unicodedata

run_date = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())


PROVENANCE = ('copied-from', 'copied-on')    # attributes of a table made as a copy


def serialize_correspondence_file(filename, parameters, provenance=None):
    """Write parameters to filename. provenance: {'copied-from': table
    name, 'copied-on': date} for a table made as a copy of another (see
    proto_tables); by default, what the file written over has, so a copy
    stays one when it is saved."""
    root = correspondence_tree(parameters)
    if provenance is None:
        provenance = table_provenance(filename)
    for key in PROVENANCE:
        if provenance.get(key):
            root.set(key, provenance[key])
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def table_provenance(filename):
    """{'copied-from': ..., 'copied-on': ...} of the table in filename, as
    much as it has ({} for a table not made as a copy, or no file)."""
    try:
        for _event, root in ET.iterparse(filename, events=('start',)):
            return {key: root.get(key) for key in PROVENANCE if root.get(key)}
    except (OSError, ET.XMLSyntaxError):
        pass
    return {}


def correspondence_tree(parameters):
    """The <tableOfCorr> a .correspondences.xml of parameters (RE.Parameters)
    holds: its syllable canon, correspondences, rules and exceptions."""
    root = ET.Element('tableOfCorr')
    ET.SubElement(root, 'createdat').text = run_date
    params = ET.SubElement(root, 'parameters')
    syllable_canon = parameters.syllable_canon
    for cover, values in syllable_canon.sound_classes.items():
        ET.SubElement(params, 'class', name=cover,
                      value=','.join(values))
    ET.SubElement(params, 'canon', name='syllabe',
                  value=syllable_canon.regex.pattern)
    ET.SubElement(params, 'spec', name='supra_segmentals',
                  value=spec_for_storage(syllable_canon))
    ET.SubElement(params, 'context_match_type', name='context_match_type',
                  value=syllable_canon.context_match_type)
    for correspondence in parameters.table.correspondences:
        corr = ET.SubElement(root, 'corr', num=correspondence.id)
        attributes = {'syll': ','.join(correspondence.syllable_types)}
        if correspondence.context[0]:
            attributes['contextL'] = ','.join(correspondence.context[0])
        if correspondence.context[1]:
            attributes['contextR'] = ','.join(correspondence.context[1])
        ET.SubElement(corr, 'proto', **attributes).text = \
            correspondence.proto_form
        for language, forms in correspondence.daughter_forms.items():
            if forms != ['']:
                modern = ET.SubElement(corr, 'modern', dialecte=language)
                for form in forms:
                    if form != '':
                        ET.SubElement(modern, 'seg').text = form
    for rule in parameters.table.rules:
        r = ET.SubElement(root, 'rule', num=rule.id, stage=str(rule.stage))
        attributes = {}
        if rule.context[0]:
            attributes['contextL'] = ','.join(rule.context[0])
        if rule.context[1]:
            attributes['contextR'] = ','.join(rule.context[1])
        ET.SubElement(r, 'input', **attributes).text = \
            rule.input
        ET.SubElement(r, 'outcome', languages=','.join(rule.languages)).text = \
            ','.join(rule.outcome)
    '''
    <quirks>
        <quirk id="99">
          <sourceid>gha.99</sourceid>
          <lg>gha</lg>
          <lx>4straw</lx>
          <alt>3strum</alt>
          <analysis><slot>T</slot><value>3</value></analysis>
          <gl>gloss (optional)</gl>
          <note>note (optional)</note>
          <note>note(s) (repeatable)</note>
        </quirk>
    </quirks>
    :param quirks:
    :param filename:
    :return:
    '''
    for (number, (key, quirk)) in enumerate(sorted(parameters.table.quirks.items())):
        entry = ET.SubElement(root, 'quirk', attrib={'id': f'x{str(number + 1)}'})
        ET.SubElement(entry, 'source_id').text = quirk.source_id
        ET.SubElement(entry, 'lg').text = quirk.language
        ET.SubElement(entry, 'lx').text = quirk.form
        ET.SubElement(entry, 'gl').text = quirk.gloss
        ET.SubElement(entry, 'alternative').text = quirk.alternative
        if quirk.type:
            ET.SubElement(entry, 'type').text = quirk.type
        ET.SubElement(entry, 'analysis_slot').text = quirk.slot
        ET.SubElement(entry, 'analysis_value').text = quirk.value
        for note in list(quirk.notes):
            ET.SubElement(entry, 'note').text = note
    if getattr(parameters, 'morphology', None) is not None:
        import morphology
        morphology.morphology_element(root, parameters.morphology, ET)
    return root


def serialize_csv_correspondences(table, filename):
    # newline='': csv writes its own line ends (else Windows doubles them)
    with open(filename, 'w', encoding='utf-8', newline='') as csvfile:
        writer = csv.writer(csvfile, delimiter='\t')
        writer.writerow(table.correspondence_header_row())
        for c in table.correspondences:
            writer.writerow(c.as_row(table.daughter_languages))


def serialize_csv_rules(table, filename):
    # newline='': csv writes its own line ends (else Windows doubles them)
    with open(filename, 'w', encoding='utf-8', newline='') as csvfile:
        writer = csv.writer(csvfile, delimiter='\t')
        writer.writerow(table.rule_header_row())
        for rule in table.rules:
            writer.writerow(rule.as_row())


def serialize_csv_quirks(table, filename):
    # newline='': csv writes its own line ends (else Windows doubles them)
    with open(filename, 'w', encoding='utf-8', newline='') as csvfile:
        writer = csv.writer(csvfile, delimiter='\t')
        writer.writerow(table.quirks_header_row())
        for quirk in table.quirks.values():
            writer.writerow(quirk.as_row())


def serialize_lexicons(lexicons, project_name, dirname, ext='.data.xml'):
    for lexicon in lexicons:
        serialize_lexicon(
            lexicon,
            os.path.join(dirname,
                         f'{project_name}.{lexicon.language}{ext}'))


def serialize_lexicon(lexicon, filename):
    root = ET.Element('lexicon', attrib={'dialecte': lexicon.language})
    ET.SubElement(root, 'createdat').text = run_date

    for (number, form) in enumerate(lexicon.forms):
        entry = ET.SubElement(root, 'entry', attrib={'id': f'{lexicon.language.lower()}.{number + 1}'})
        try:
            ET.SubElement(entry, 'gl').text = form.gloss
        except:
            ET.SubElement(entry, 'gl').text = 'missing'
            print(f'error in {lexicon.language} {number} {form.glyphs} {form.gloss}')
        try:
            ET.SubElement(entry, 'hw').text = form.glyphs
        except:
            ET.SubElement(entry, 'hw').text = 'missing'
            print(f'conversion error in {lexicon.language} {number} {form.glyphs} {form.gloss}')
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def _same_normalization(new_text, old_text):
    # keep the file's Unicode normalization: the form shown in the GUI may
    # have been decomposed (NFD) on reading, while the file is usually NFC
    for nf in ('NFC', 'NFD'):
        if old_text and unicodedata.is_normalized(nf, old_text):
            return unicodedata.normalize(nf, new_text)
    return new_text


def _new_entry_id(language, used):
    """A fresh entry id numbered after the file's own: es236 after es235 (and
    es100.1), hawai.6 after hawai.5; language.N if no id has a number."""
    numbered = [m for m in (re.match(r'^(\D*)(\d+)', i) for i in used if i) if m]
    if numbered:
        prefix = numbered[-1].group(1)
        n = 1 + max(int(m.group(2)) for m in numbered if m.group(1) == prefix)
    else:
        prefix, n = f'{language}.', 1
    while f'{prefix}{n}' in used:
        n += 1
    return f'{prefix}{n}'


def _headword_normalization(entries):
    """'NFD' if the file's headwords are decomposed, else 'NFC'."""
    for entry in entries:
        text = entry.findtext('hw') or ''
        is_nfc = unicodedata.is_normalized('NFC', text)
        if is_nfc != unicodedata.is_normalized('NFD', text):
            return 'NFC' if is_nfc else 'NFD'
    return 'NFC'


def _append_entry(root, entry_id, glyphs, gloss):
    """Add <entry id=..><gl>gloss</gl><hw>glyphs</hw></entry> after the last
    entry of root, laid out (indented) like it."""
    entries = root.findall('entry')
    entry = ET.Element('entry', id=entry_id)
    ET.SubElement(entry, 'gl').text = gloss
    ET.SubElement(entry, 'hw').text = glyphs
    if not entries:
        entry.tail = '\n'
        root.append(entry)
        return entry
    last = entries[-1]

    def blank(text):
        return text if text is not None and not text.strip() else None
    # whitespace inside the entry, copied from the last one
    entry.text = blank(last.text)
    if len(last):
        entry[0].tail = blank(last[0].tail)
        entry[-1].tail = blank(last[-1].tail)
    # whitespace between entries, and after the last one
    between = blank(entries[-2].tail) if len(entries) > 1 else blank(last.tail)
    entry.tail = last.tail
    last.tail = between
    last.addnext(entry)
    return entry


def _nfc(text):
    return unicodedata.normalize('NFC', text or '')


def _entry_key(entry):
    """(glyphs, gloss) of an <entry>, taken the way read.read_lexicon takes
    them (glyphs from <hw>, gloss from <ngl> or else <gl>), in NFC."""
    hw = entry.find('hw')
    gloss = entry.find('ngl')
    if gloss is None:
        gloss = entry.find('gl')
    return (_nfc((hw.text or '').strip() if hw is not None else ''),
            _nfc(gloss.text if gloss is not None else ''))


def _form_key(form):
    return (_nfc(form.glyphs), _nfc(form.gloss))


def _update_entry(entry, form):
    """Write form's glyphs and gloss into entry, touching only what differs."""
    hw = entry.find('hw')
    if hw is None:
        hw = ET.Element('hw')
        entry.insert(0, hw)
    old_text = hw.text or ''
    # keep the whitespace that separates the headword from a <suffix>
    trailing = old_text[len(old_text.rstrip()):]
    if _nfc(form.glyphs) != _nfc(old_text.strip()):
        hw.text = _same_normalization(form.glyphs or '', old_text.strip()) + trailing
    gloss = entry.find('ngl')
    if gloss is None:
        gloss = entry.find('gl')
    if gloss is None:
        gloss = ET.SubElement(entry, 'gl')
    if _nfc(form.gloss) != _nfc(gloss.text):
        gloss.text = form.gloss


def deleted_forms(old_lexicon, new_lexicon):
    """The forms of old_lexicon (as last read or saved) that new_lexicon (as
    edited in the GUI) no longer has: rows that were deleted.

    Forms are paired by id, first with a form of the same glyphs and gloss
    (unchanged), then with any form left over with that id (edited), so an
    edited row is not taken for a deleted one. Forms with no id were never
    saved, so they are not counted."""
    exact = collections.Counter((f.id, _form_key(f)) for f in new_lexicon.forms if f.id)
    by_id = collections.Counter(f.id for f in new_lexicon.forms if f.id)
    unpaired = []
    for form in old_lexicon.forms:
        if not form.id:
            continue
        if exact[(form.id, _form_key(form))]:
            exact[(form.id, _form_key(form))] -= 1
            by_id[form.id] -= 1
        else:
            unpaired.append(form)
    deleted = []
    for form in unpaired:
        if by_id[form.id]:
            by_id[form.id] -= 1
        else:
            deleted.append(form)
    return deleted


def _remove_entry(entry):
    """Remove entry from its parent; lxml takes its tail with it, so the
    entry before it takes that tail when it was the last one."""
    previous, parent = entry.getprevious(), entry.getparent()
    if entry.getnext() is None and previous is not None:
        previous.tail = entry.tail
    parent.remove(entry)


def update_lexicon_in_place(filename, old_lexicon, new_lexicon,
                            remove_deleted=False):
    """Write the forms of new_lexicon (the lexicon as edited in the GUI)
    that differ from the entries of filename into it, leaving everything
    else in the file as it is. old_lexicon is the lexicon as last read from
    or saved to filename; if new_lexicon has the same forms, nothing is read
    or written.

    Forms are matched to entries by id. Some files have several entries with
    the same id, so a form first takes an entry with its id whose glyphs and
    gloss are the same as its own (it is unchanged); a form left over takes
    the next entry with its id that is left over (it was edited). The form
    goes into the .text of <hw> (child elements such as <suffix> are kept);
    the gloss into <ngl> if the entry has one, else <gl> -- the same
    elements read.read_lexicon takes them from.

    A form with no id, or whose id has no entry left over, is a new entry:
    it is added after the last entry, keeping its id if the file does not
    use it, else with a fresh one, which is set on the form (form.id) so
    that saving again updates that entry rather than adding another. Forms
    with neither glyphs nor gloss are skipped.

    Entries no form matches are kept, unless remove_deleted: then the entry
    of each form deleted_forms finds (one with that form's id, glyphs and
    gloss) is removed. Entries the GUI never had are always kept. Returns
    the ids updated, added or removed."""
    def rows(lexicon):
        return [(f.id or '', f.glyphs or '', f.gloss or '') for f in lexicon.forms]
    if rows(new_lexicon) == rows(old_lexicon):
        return []
    tree = ET.parse(filename)
    entries = list(tree.iterfind('entry'))
    left_over = collections.defaultdict(list)   # id -> entries, in file order
    for entry in entries:
        left_over[entry.get('id')].append(entry)
    changed = []
    for form in new_lexicon.forms:
        if not (form.glyphs or form.gloss):
            continue
        same = next((entry for entry in left_over.get(form.id or None, ())
                     if _entry_key(entry) == _form_key(form)), None)
        if same is None:
            changed.append(form)
        else:
            left_over[form.id].remove(same)
    deleted = deleted_forms(old_lexicon, new_lexicon) if remove_deleted else []
    if not changed and not deleted:
        return []
    normalization = _headword_normalization(entries)
    used = [entry.get('id') for entry in entries]
    updated = []
    for form in changed:
        if form.id and left_over.get(form.id):
            _update_entry(left_over[form.id].pop(0), form)
        else:
            if not form.id or form.id in used:
                form.id = _new_entry_id(new_lexicon.language, used)
            used.append(form.id)
            _append_entry(tree.getroot(), form.id,
                          unicodedata.normalize(normalization, form.glyphs or ''),
                          form.gloss or '')
        updated.append(form.id)
    for form in deleted:
        entry = next((entry for entry in left_over.get(form.id, ())
                      if _entry_key(entry) == _form_key(form)), None)
        if entry is not None:
            left_over[form.id].remove(entry)
            _remove_entry(entry)
            updated.append(form.id)
    if updated:
        # keep the file's own XML declaration (lxml would rewrite it with
        # single quotes) and end with a newline, so only edited lines change
        with open(filename, 'rb') as f:
            first_line = f.readline().rstrip(b'\r\n')
        declaration = (first_line if first_line.startswith(b'<?xml')
                       else b'<?xml version="1.0" encoding="UTF-8"?>')
        body = ET.tostring(tree.getroot(), encoding='utf-8')
        with open(filename, 'wb') as f:
            f.write(declaration + b'\n' + body + b'\n')
    return updated


def add_entry(root, form, number):
    rfx = ET.SubElement(root, 'rfx')
    if isinstance(form, RE.ModernForm):
        rfx.set('id', form.id)
        ET.SubElement(rfx, 'lx').text = form.glyphs
        # A failure carries the fuzzied form when neither version parsed.
        fuzzied = getattr(form, 'fuzzied', None)
        if fuzzied is not None:
            ET.SubElement(rfx, 'lxf').text = fuzzied.glyphs
    elif isinstance(form, RE.FuzzyForm):
        rfx.set('id', form.actual.id)
        ET.SubElement(rfx, 'lx').text = form.actual.glyphs
        ET.SubElement(rfx, 'lxf').text = form.glyphs
    elif isinstance(form, RE.QuirkyForm):
        rfx.set('id', form.actual.id)
        ET.SubElement(rfx, 'lx').text = form.actual.glyphs
        ET.SubElement(rfx, 'lxq').text = form.glyphs
    elif isinstance(form, RE.ProtoForm):
        ET.SubElement(rfx, 'lx').text = form.glyphs
    ET.SubElement(rfx, 'lg').text = form.language
    try:
        ET.SubElement(rfx, 'gl').text = form.gloss
    except:
        ET.SubElement(rfx, 'gl').text = 'missing'
    reasons = getattr(form, 'failure_reasons', None)
    if reasons:
        # each with its kind (parse_failures.kind_name), when the facts are known
        failure = getattr(form, 'failure_whys', None)
        kinds = failure.kinds(reasons) if failure is not None else {}
        reasons_el = ET.SubElement(rfx, 'reasons')
        for r in reasons:
            reason_el = ET.SubElement(reasons_el, 'reason')
            if kinds.get(r):
                reason_el.set('kind', kinds[r])
            reason_el.text = r
    why = why_element(form)
    if why is not None:
        rfx.append(why)
    return


def pieces_into(element, pieces):
    """pieces (see explain_failures) as element's content: text, <seg> (the
    segment where the parse stopped), <row id proto> (a row of the table,
    its label the text) and <tt> (letters of the table's own)."""
    import explain_failures             # (it imports RE, by parse_failures)
    last = None
    for piece in pieces:
        if isinstance(piece, str):
            if last is None:
                element.text = (element.text or '') + piece
            else:
                last.tail = (last.tail or '') + piece
            continue
        if piece[0] == 'segment':
            last = ET.SubElement(element, 'seg')
        elif piece[0] == 'row':
            last = ET.SubElement(element, 'row', id=piece[1], proto=piece[2])
        else:
            last = ET.SubElement(element, 'tt')
        last.text = (explain_failures.row_label(piece[1], piece[2]) if piece[0] == 'row'
                     else piece[1])
    return element


def form_tag(form):
    """The element of form's <rfx> (add_entry) that is form.glyphs."""
    return ('lxf' if isinstance(form, RE.FuzzyForm) else
            'lxq' if isinstance(form, RE.QuirkyForm) else 'lx')


def why_element(form):
    """<why>: what explain_failures says of form, failed (its failure_whys),
    or None if nothing is known:
      <form before seg rest [reached="yes"] [of]/>  the text parsed, split
          where the parse stopped (reached: the parse read the rest); of: the
          element of the <rfx> it is (form_tag), unless rules changed it
      <head>     the one sentence of what went wrong
      <strip><syl slot>…</strip>    the syllables, when the canon is why
      <caption>, <item><what/><says/></item>…   what the segment could be
      <read><chip ids>…</read>      what was read before it"""
    import explain_failures             # (it imports RE, by parse_failures)
    failure = getattr(form, 'failure_whys', None)
    if failure is None or not failure.whys:
        return None
    explanation = explain_failures.explain(form.language, failure)
    why = ET.Element('why')
    parts = explain_failures.form_parts(failure.text, failure)
    if parts is not None:
        before, segment, rest, reached = parts
        attributes = {'reached': 'yes'} if reached else {}
        if failure.text == RE.boundary_text(form.glyphs):
            attributes['of'] = form_tag(form)
        ET.SubElement(why, 'form', before=before, seg=segment, rest=rest, **attributes)
    pieces_into(ET.SubElement(why, 'head'), explanation.head)
    if explanation.strip:
        strip = ET.SubElement(why, 'strip')
        for text, slot in explanation.strip:
            ET.SubElement(strip, 'syl', slot=slot).text = text
    if explanation.items:
        pieces_into(ET.SubElement(why, 'caption'), explanation.caption)
        for what, says in explanation.items:
            item = ET.SubElement(why, 'item')
            pieces_into(ET.SubElement(item, 'what'), what)
            pieces_into(ET.SubElement(item, 'says'), says)
    if explanation.read:
        read = ET.SubElement(why, 'read')
        for text, ids in explanation.read:
            ET.SubElement(read, 'chip', ids=ids).text = text
    return why


def render_sets(forms, sets, languages, set_type, integer_ids=False):
    """integer_ids: number the sets 1, 2, 3 ... instead of 1.0, 2.0 ... (the
    part after the point is the level in a tree of proto-languages, so it is
    only worth writing when the run has one)."""
    def sort_forms(form, sf, level):
        # we need to output the supporting forms in the order specified by "languages"
        unfrozenset = [x for x in form.supporting_forms]
        lglist = [x.language for x in form.supporting_forms]
        emitted = set()
        for language in languages:
            try:
                indices = [i for i, x in enumerate(lglist) if x == language]
                for i in indices:
                    supporting_form = unfrozenset[i]
                    render_xml(sf, supporting_form, level + 1)
                    emitted.add(i)
            except:
                pass
        # Emit any remaining forms (intermediate proto-languages not in the leaf languages list)
        for i, supporting_form in enumerate(unfrozenset):
            if i not in emitted:
                render_xml(sf, supporting_form, level + 1)
        return

    def add_protoform_element(element, protoform):
        ET.SubElement(element, 'plg').text = protoform.language
        ET.SubElement(element, 'pfm').text = protoform.glyphs
        ET.SubElement(element, 'rcn').text = RE.correspondences_as_ids(protoform.correspondences).strip()
        # In a set made by merging overlapping sets, a reconstruction derives
        # only some of the set's reflexes: say which.
        own = getattr(protoform, 'own_support', None)
        if own is not None:
            derived = frozenset().union(*(f.attested_support for f in own))
            if derived != protoform.attested_support:
                sup = ET.SubElement(element, 'sup')
                for f in sorted(derived, key=lambda f: (f.language, f.glyphs, f.gloss or '')):
                    ET.SubElement(sup, 'ref', attrib={'lg': f.language, 'lx': f.glyphs,
                                                      'gl': f.gloss or '', 'id': f.id or ''})
        try:
            ET.SubElement(element, 'venn').text = form.venn
        except:
            pass

    def set_id(number, level):
        return str(number + 1) if integer_ids else f'{number + 1}.{level}'

    def render_xml(element, form, level):

        # handle merged case: a tuple (supporting_forms, [ProtoForm, ...]) produced
        # by grouping sets with identical reflexes; len > 1 means multiple reconstructions.
        if isinstance(form, tuple):
            if level != 0:
                element = ET.SubElement(element, 'subset', attrib={'level': str(level)})
            ET.SubElement(element, 'id').text = set_id(number, level)
            if len(form[1]) > 1:
                for protoform in form[1]:
                    reconstruction_block = ET.SubElement(element, 'multi')
                    add_protoform_element(reconstruction_block, protoform)
            else:
                add_protoform_element(element, form[1][0])
            if form[1][0].mel and form[1][0].mel.glosses:
                ET.SubElement(element, 'mel').text = ', '.join(form[1][0].mel.glosses)
                ET.SubElement(element, 'melid').text = form[1][0].mel.id
            if getattr(form[1][0], 'merge_id', None) is not None:
                merged = ET.SubElement(element, 'merged', attrib={'id': str(form[1][0].merge_id)})
                for merged_mel in form[1][0].merged_mels:
                    from_el = ET.SubElement(merged, 'from', attrib={'melid': merged_mel.id or ''})
                    from_el.text = ', '.join(merged_mel.glosses)
            sf = ET.SubElement(element, 'sf')
            sort_forms(form[1][0], sf, level)

        elif isinstance(form, RE.Stage0Form):
            # a form the Rules rebuilt before it was parsed: the reflex is the
            # form the language has (a ModernForm, or a quirky or fuzzied one)
            render_xml(element, form.modern, level)
        elif isinstance(form, RE.ModernForm):
            rfx = ET.SubElement(element, 'rfx')
            ET.SubElement(rfx, 'lg').text = form.language
            ET.SubElement(rfx, 'lx').text = form.glyphs
            ET.SubElement(rfx, 'gl').text = form.gloss
            ET.SubElement(rfx, 'id').text = form.id
            try:
                ET.SubElement(rfx, 'membership').text = form.membership
            except:
                pass
        elif isinstance(form, RE.FuzzyForm):
            # Fuzzied reflex: <lx> carries the original glyphs (preserved for
            # display / XSLT compatibility); <lxf> carries the fuzzied glyphs
            # that were actually used for parsing.  XSLT renders as "lx » lxf" (lxf grayed).
            rfx = ET.SubElement(element, 'rfx')
            ET.SubElement(rfx, 'lg').text = form.language
            ET.SubElement(rfx, 'lx').text = form.actual.glyphs
            ET.SubElement(rfx, 'lxf').text = form.glyphs
            ET.SubElement(rfx, 'gl').text = form.gloss
            ET.SubElement(rfx, 'id').text = form.actual.id
            try:
                ET.SubElement(rfx, 'membership').text = form.membership
            except:
                pass
        elif isinstance(form, RE.QuirkyForm):
            # Quirky reflex: <lx> carries the attested original glyphs;
            # <lxq> carries the quirk's alternative glyphs that were actually
            # used for parsing. XSLT renders as "lx <- lxq".
            rfx = ET.SubElement(element, 'rfx')
            ET.SubElement(rfx, 'lg').text = form.language
            ET.SubElement(rfx, 'lx').text = form.actual.glyphs
            ET.SubElement(rfx, 'lxq').text = form.glyphs
            ET.SubElement(rfx, 'gl').text = form.gloss
            ET.SubElement(rfx, 'id').text = form.actual.id
            try:
                ET.SubElement(rfx, 'membership').text = form.membership
            except:
                pass
        elif isinstance(form, RE.ProtoForm):
            if level != 0:
                element = ET.SubElement(element, 'subset', attrib={'level': str(level)})
            ET.SubElement(element, 'id').text = set_id(number, level)
            add_protoform_element(element, form)
            # Emit MEL gloss and id when a real MEL is associated (glosses is
            # non-empty for real Mel objects; default_mel has glosses=[]).
            if form.mel and form.mel.glosses:
                ET.SubElement(element, 'mel').text = ', '.join(form.mel.glosses)
                ET.SubElement(element, 'melid').text = form.mel.id
            sf = ET.SubElement(element, 'sf')
            sort_forms(form, sf, level)

    for number, form in enumerate(forms):
        entry = ET.SubElement(sets, 'set')
        render_xml(entry, form, 0)

    print(f'number of "{set_type}" {len(forms)}')
    return sets


def create_xml_sets(reconstruction, languages, only_with_mel):
    '''
    Here is the "classic schema" of cognate sets...

        <set>
          <id>779</id>
          <rcn>c2.c194.c23.</rcn>
          <pfm>Bse&#x2D0;</pfm>
          <mel>heart</mel>
          <melid>m6</melid>
          <sf>
            <rfx>
              <lg>ris</lg>
              <lx>&#xB2;se&#x2D0;</lx>
              <gl>to *know, know how</gl>
              <rn>850</rn>
              <hn>ris1119</hn>
            </rfx>
          </sf>
        </set>
    '''
    root = ET.Element('reconstruction', attrib={'protolanguage': reconstruction.language})
    ET.SubElement(root, 'createdat').text = run_date
    lgs = ET.SubElement(root, 'languages')
    for language in languages:
        ET.SubElement(lgs, 'lg').text = language

    sets = ET.SubElement(root, 'sets')

    # Always merge sets that share identical supporting forms, collecting all
    # competing reconstructions into a tuple so render_xml can emit <multi>
    # elements for them.  (Whether forms *reach* this point depends on
    # only_with_mel / strict, which is handled upstream in mel.associated_mels.)
    uniques = collections.defaultdict(list)
    for form in sorted(reconstruction.forms, key=lambda corrs: RE.correspondences_as_ids(corrs.correspondences)):
        uniques[form.supporting_forms].append(form)

    # No tree (no mesolanguages) means no levels, so plain integer set ids.
    # (Anything that did not come through RE.upstream has no flag: keep n.level.)
    flat = getattr(getattr(reconstruction, 'statistics', None), 'is_tree', True) is False
    ordered = sorted(uniques.items(), key=lambda recons: RE.correspondences_as_ids(recons[1][0].correspondences))
    render_sets(ordered, sets, languages, 'sets', integer_ids=flat)

    # The families above the word, when the table has a morphology: each
    # holds its sets by their ids here (as render_sets numbers them).
    statistics = getattr(reconstruction, 'statistics', None)
    families = getattr(statistics, 'families', None)
    if families:
        import morphology
        set_ids = {id(pf): (str(n + 1) if flat else f'{n + 1}.0')
                   for n, (_, pfs) in enumerate(ordered) for pf in pfs}
        morphology.families_element(root, families, statistics.morphology,
                                    lambda pf: set_ids.get(id(pf)), ET)

    isolates = ET.SubElement(root, 'isolates')
    # mel="no" tells the XSLT to suppress "No matching MEL" badges when the
    # project has no MEL file configured.  Absent attribute → assume yes (safe
    # default for XML files generated before this attribute was added).
    if not getattr(reconstruction, 'mel_used', True):
        isolates.set('mel', 'no')
    if hasattr(reconstruction, 'isolates_dict'):
        serialize_isolates_dict(reconstruction.isolates_dict, isolates, reconstruction)
    else:
        serialize_isolates_and_failures(reconstruction.isolates, isolates, 'isolates')

    failures = ET.SubElement(root, 'failures')
    # there is only one (big) set for failures, pass it in as a list
    serialize_isolates_and_failures(reconstruction.failures, failures, 'failures')

    return root


def serialize_sets(reconstruction, languages, filename, only_with_mel):
    root = create_xml_sets(reconstruction, languages, only_with_mel)
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def add_overlap_element(root, metrics):
    """Append an <overlap> element describing the overlapping cognate sets
    (see overlaps.Overlaps.metrics) to root. All counts are over the final
    cognate sets; a reflex "overlaps" when it belongs to more than one set."""
    scalars = ('sets', 'reflexes', 'reflexes_in_multiple_sets', 'sets_overlapping',
               'clusters', 'largest_cluster_sets', 'largest_cluster_reflexes',
               'max_sets_per_reflex', 'redundancy', 'pairs', 'pairs_mostly_shared')
    el = ET.SubElement(root, 'overlap', attrib={k: str(metrics[k]) for k in scalars})
    dist = ET.SubElement(el, 'sets_per_reflex')
    for n, reflexes in metrics['sets_per_reflex'].items():
        ET.SubElement(dist, 'bin', attrib={'sets': str(n), 'reflexes': str(reflexes)})
    sizes = ET.SubElement(el, 'cluster_sizes')
    for n, clusters in metrics['cluster_sizes'].items():
        ET.SubElement(sizes, 'bin', attrib={'sets': str(n), 'clusters': str(clusters)})
    causes = ET.SubElement(el, 'causes')
    for cause, pairs in metrics['causes'].items():
        ET.SubElement(causes, 'cause', attrib={'key': cause, 'pairs': str(pairs)})
    languages = ET.SubElement(el, 'languages')
    for language, counts in metrics['languages'].items():
        ET.SubElement(languages, 'lg', attrib={'name': language,
                                               'reflexes': str(counts['reflexes']),
                                               'multiple': str(counts['multiple'])})
    hubs = ET.SubElement(el, 'hubs')
    for hub in metrics['hubs']:
        hub_el = ET.SubElement(hubs, 'reflex', attrib={'id': hub['id'], 'lg': hub['language'],
                                                       'sets': str(hub['sets'])})
        ET.SubElement(hub_el, 'lx').text = hub['glyphs']
        ET.SubElement(hub_el, 'gl').text = hub['gloss']
    return el


def serialize_stats(stats, settings, args, filename):
    root = ET.Element('mel_analysis', attrib={'project': 'foo'})
    ET.SubElement(root, 'createdat').text = run_date

    settings_element = ET.SubElement(root, 'settings')
    try:
        ET.SubElement(settings_element, 'parm', attrib={'key': 'run', 'value': str(args.run)})
        ET.SubElement(settings_element, 'parm', attrib={'key': 'mel_filename', 'value': str(settings.mel_filename)})
        ET.SubElement(settings_element, 'parm',
                      attrib={'key': 'correspondences', 'value': settings.proto_languages[settings.upstream_target]})
        ET.SubElement(settings_element, 'parm', attrib={'key': 'strict', 'value': str(args.only_with_mel)})
        try:
            ET.SubElement(settings_element, 'parm', attrib={'key': 'fuzzyfile', 'value': settings.fuzzy_filename})
        except:
            ET.SubElement(settings_element, 'parm', attrib={'key': 'fuzzyfile', 'value': 'No fuzzying done.'})
        try:
            sc = settings.syllable_canon
            ET.SubElement(settings_element, 'parm', attrib={
                'key': 'context_match_type', 'value': str(sc.context_match_type)})
            ET.SubElement(settings_element, 'parm', attrib={
                'key': 'spec', 'value': spec_for_storage(sc)})
        except Exception:
            pass
    except:
        pass
    # for s in settings.other:
    #     ET.SubElement(settings_element, s).set('value', settings.other[s])

    # Present only on the coverage report's Statistics object (built by
    # coverage.build_coverage_statistics): the full language list, in tree
    # order, that the annotated <semantics> table below is keyed against.
    if getattr(stats, 'languages', None):
        langs_element = ET.SubElement(root, 'languages')
        for language in stats.languages:
            ET.SubElement(langs_element, 'lg').text = language

    lexicons = ET.SubElement(root, 'lexicons')
    totals = collections.Counter()
    for number, language in enumerate(sorted(stats.language_stats.keys())):
        entry = ET.SubElement(lexicons, 'lexicon', attrib={'language': language})
        for stat in stats.language_stats[language].keys():
            ET.SubElement(entry, stat).set('value', str(stats.language_stats[language][stat]))
            totals[stat] += stats.language_stats[language][stat]

    runstats = ET.SubElement(root, 'totals')
    for s in totals:
        ET.SubElement(runstats, s).set('value', str(totals[s]))

    try:
        correspondences_used = 0
        for reference_set in stats.correspondence_index.values():
            if len(reference_set) != 0:
                correspondences_used += 1
        if correspondences_used > 0:
            corrs = ET.SubElement(root, 'correspondences')
            for (c, sets) in sorted(list(stats.correspondence_index.items()), key=lambda u: len(u[1])):
                corr = ET.SubElement(corrs, 'correspondence', attrib={'value': str(c)})
                ET.SubElement(corr, 'used_in_cognate_sets').set('value', str(len(sets)))
            ET.SubElement(corrs, 'correspondences_used').set('value', str(correspondences_used))
    except Exception:
        pass

    try:
        rule_index = getattr(stats, 'rule_index', None)
        if rule_index:
            rules_used = sum(1 for forms in rule_index.values() if len(forms) != 0)
            if rules_used > 0:
                rules_el = ET.SubElement(root, 'rules')
                for (r, forms) in sorted(rule_index.items(), key=lambda u: len(u[1])):
                    rule_el = ET.SubElement(rules_el, 'rule', attrib={'value': r.brief_summary()})
                    ET.SubElement(rule_el, 'used_in_reconstructions').set('value', str(len(forms)))
                ET.SubElement(rules_el, 'rules_used').set('value', str(rules_used))
    except Exception:
        pass

    try:
        morph_index = getattr(stats, 'morph_index', None)
        if morph_index:
            morphs_el = ET.SubElement(root, 'morphs')
            for (m, forms) in sorted(morph_index.items(), key=lambda u: len(u[1])):
                morph_el = ET.SubElement(morphs_el, 'morph', attrib={'value': m.brief_summary()})
                ET.SubElement(morph_el, 'used_in_cognate_sets').set('value', str(len(forms)))
            ET.SubElement(morphs_el, 'morphs_used').set(
                'value', str(sum(1 for forms in morph_index.values() if forms)))
    except Exception:
        pass

    try:
        exception_index = getattr(stats, 'exception_index', None)
        if exception_index:
            exceptions_el = ET.SubElement(root, 'exceptions')
            for (q, forms) in sorted(exception_index.items(), key=lambda u: len(u[1])):
                exception_el = ET.SubElement(exceptions_el, 'exception', attrib={'value': q.brief_summary()})
                ET.SubElement(exception_el, 'used_in_cognate_sets').set('value', str(len(forms)))
            ET.SubElement(exceptions_el, 'exceptions_used').set(
                'value', str(sum(1 for forms in exception_index.values() if forms)))
    except Exception:
        pass

    try:
        quirk_usage = getattr(stats, 'quirk_usage', None)
        if quirk_usage:
            quirks_el = ET.SubElement(root, 'quirks')
            for qid in sorted(quirk_usage.keys()):
                counts = quirk_usage[qid]
                quirk_el = ET.SubElement(quirks_el, 'quirk', attrib={
                    'id': qid,
                    'value': stats.quirk_labels.get(qid, qid),
                })
                ET.SubElement(quirk_el, 'seen').set('value', str(counts['seen']))
                ET.SubElement(quirk_el, 'reconstructed').set('value', str(counts['reconstructed']))
            ET.SubElement(quirks_el, 'quirks_used').set('value', str(len(quirk_usage)))
    except Exception:
        pass

    # Reflexes in cognate sets counted against each table of correspondences
    # (see RE.tally_set_usage). Only non-zero counts are written; anything
    # absent is 0. A <seg> is identified by its position (idx) within its
    # <modern> cell, so the counts do not depend on how the table's glyphs are
    # normalized. REwww stamps these onto a copy of the table for display.
    toc_usage = getattr(stats, 'toc_usage', None)
    if toc_usage:
        usage_el = ET.SubElement(root, 'toc_usage')
        files = {}
        try:
            files = {proto: os.path.basename(path)
                     for proto, path in settings.proto_languages.items()}
        except Exception:
            pass
        for proto in sorted(toc_usage):
            counts = toc_usage[proto]
            attrs = {'proto': proto}
            if proto in files:
                attrs['file'] = files[proto]
            level_el = ET.SubElement(usage_el, 'level', attrib=attrs)
            by_row = collections.defaultdict(dict)    # num -> {language: {idx: n}}
            for (num, language, idx), n in counts['segs'].items():
                by_row[num].setdefault(language, {})[idx] = n
            for (num, language) in counts['cells']:
                by_row[num].setdefault(language, {})
            for num in sorted(counts['rows'], key=lambda x: (len(x), x)):
                row_el = ET.SubElement(level_el, 'corr', attrib={
                    'num': num, 'uses': str(counts['rows'][num])})
                for language in sorted(by_row.get(num, {})):
                    cell_el = ET.SubElement(row_el, 'modern', attrib={
                        'dialecte': language,
                        'uses': str(counts['cells'].get((num, language), 0))})
                    for idx in sorted(by_row[num][language]):
                        ET.SubElement(cell_el, 'seg', attrib={
                            'idx': str(idx), 'uses': str(by_row[num][language][idx])})

    overlap = getattr(stats, 'overlap', None)
    if overlap:
        add_overlap_element(root, overlap)
    merge_report = getattr(stats, 'merge_report', None)
    if merge_report:
        merges_el = ET.SubElement(root, 'merges')
        for entry in merge_report:
            ET.SubElement(merges_el, 'merge', attrib={k: str(v) for k, v in entry.items()})

    for name, value in stats.summary_stats.items():
        ET.SubElement(runstats, name).set('value', str(stats.summary_stats[name]))

    # mel_forms/pseudo_forms (present only on the coverage report's Statistics
    # object) carry the annotated per-language, per-status breakdown -- which
    # actual reflex landed under which MEL, and whether it ended up in a set,
    # an isolate, or a failure. Built once, directly from the run's finished
    # sets/isolates/failures (see coverage.build_annotated_coverage); nothing
    # here re-derives that from the XML.
    mel_forms = getattr(stats, 'mel_forms', None)
    languages = getattr(stats, 'languages', None)
    # The root-level reconstruction(s) (the Protoform itself) matched to each
    # MEL -- see coverage.build_annotated_coverage. Colored the same way as
    # mesolanguage badges (status: set|isolate).
    mel_reconstructions = getattr(stats, 'mel_reconstructions', None)
    # {mel_id: {gloss_text: xml:lang value}}, straight from the MEL file --
    # see mel.Mel.gloss_langs. Rendered on <gl> the same way mel2html.xsl
    # renders it directly from the MEL file itself.
    mel_gloss_langs = getattr(stats, 'mel_gloss_langs', None) or {}
    XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'

    try:
        if len(stats.mel_usage.items()) > 0:
            semantics = ET.SubElement(root, 'semantics')
            for mel in stats.mel_usage.items():
                mel_id = mel[0]
                entry = ET.SubElement(semantics, 'mel', attrib={'id': mel_id})
                gloss_langs = mel_gloss_langs.get(mel_id, {})
                for gl in mel[1]:
                    if gl == 'usage': continue
                    gl_element = ET.SubElement(entry, 'gl', attrib={'uses': str(mel[1][gl])})
                    gl_element.text = gl
                    lang = gloss_langs.get(gl)
                    if lang:
                        gl_element.set(XML_LANG, lang)
                if mel_reconstructions is not None:
                    for (glyphs, status) in mel_reconstructions.get(mel_id, []):
                        r_element = ET.SubElement(entry, 'reconstruction', attrib={'status': status})
                        r_element.text = glyphs
                if mel_forms is not None and languages:
                    for language in languages:
                        lg_element = ET.SubElement(entry, 'lg', attrib={'name': language})
                        for (glyphs, status, gl, ids) in mel_forms.get((mel_id, language), []):
                            form_element = ET.SubElement(lg_element, 'form', attrib={'status': status})
                            if gl:
                                form_element.set('gl', gl)
                            if ids:
                                form_element.set('lex', ' '.join(ids))
                            form_element.text = glyphs
            if mel_forms is not None and languages:
                pseudo_forms = getattr(stats, 'pseudo_forms', {}) or {}
                for gloss_text in sorted(pseudo_forms.keys()):
                    entry = ET.SubElement(semantics, 'mel', attrib={'id': '', 'pseudo': 'true'})
                    gl_element = ET.SubElement(entry, 'gl', attrib={'pseudo': 'true'})
                    gl_element.text = gloss_text
                    lang_forms = collections.defaultdict(list)
                    for (lang, glyphs, status, gl, ids) in pseudo_forms[gloss_text]:
                        lang_forms[lang].append((glyphs, status, gl, ids))
                    for language in languages:
                        lg_element = ET.SubElement(entry, 'lg', attrib={'name': language})
                        for (glyphs, status, gl, ids) in lang_forms.get(language, []):
                            form_element = ET.SubElement(lg_element, 'form', attrib={'status': status})
                            if gl:
                                form_element.set('gl', gl)
                            if ids:
                                form_element.set('lex', ' '.join(ids))
                            form_element.text = glyphs
    except:
        pass

    try:
        if len(stats.glosses_by_language.items()) > 0:
            glosses_by_language = ET.SubElement(root, 'glosses_by_language')
            for lg in stats.glosses_by_language:
                # we reuse the <mel> element here for each language
                list_of_glosses = ET.SubElement(glosses_by_language, 'mel', attrib={'id': lg})
                for g in sorted(stats.glosses_by_language[lg]):
                    gl_element = ET.SubElement(list_of_glosses, 'gl')
                    gl_element.text = g
                    gl_element.set('count', str(stats.glosses_by_language[lg][g]))
    except:
        pass

    try:
        if len(stats.unmatched_glosses) > 0:
            unmatched_glosses = ET.SubElement(root, 'unmatched_glosses')
            list_of_unmatched_glosses = ET.SubElement(unmatched_glosses, 'mel')
            for g in sorted(stats.unmatched_glosses):
                gl_element = ET.SubElement(list_of_unmatched_glosses, 'gl')
                gl_element.text = g
    except:
        pass

    try:
        if hasattr(stats, 'unmatched_by_language') and len(stats.unmatched_by_language) > 0:
            # Count how many languages each gloss appears in, to flag repeated ones.
            gloss_lang_count = collections.Counter()
            for language, glosses in stats.unmatched_by_language.items():
                for g in glosses:
                    gloss_lang_count[g] += 1
            unmatched_by_language = ET.SubElement(root, 'unmatched_by_language')
            for language in sorted(stats.unmatched_by_language):
                lg_element = ET.SubElement(unmatched_by_language, 'lg', attrib={'id': language})
                for g in sorted(stats.unmatched_by_language[language]):
                    gl_element = ET.SubElement(lg_element, 'gl')
                    gl_element.text = g
                    if gloss_lang_count[g] > 1:
                        gl_element.set('repeated', 'true')
    except:
        pass

    with open(filename, 'w', encoding='utf-8') as f:
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def serialize_evaluation(stats, filename, languages):
    root = ET.Element('stats', attrib={'project': 'foo'})
    ET.SubElement(root, 'createdat').text = run_date

    entry = ET.SubElement(root, 'totals')
    for k, v in stats.items():
        if 'sets_' == k[:5]:
            # if this is one of the 'sets' elements, make it a child of the root (not <totals>)
            element = ET.SubElement(root, k)
            render_sets(v, element, languages, k)
        elif k == 'graph':
            graph = stats['graph']
            refs = stats['refs']
            pfms = stats['pfms']

            # make the xml for the graph version
            element = ET.SubElement(root, 'graph')
            for node in graph:
                xnode = ET.SubElement(element, 'node')
                ET.SubElement(xnode, 'ref').set('value', node)
                for node2 in graph[node]:
                    ET.SubElement(xnode, 'pfm').set('value', node2)

            # make a json file of the graph version
            nodes = []
            links = []
            seen = set()
            # make a table of the overlapping sets
            for node in graph:
                nodes.append({'id': node, 'radius': len(graph[node]), 'group': 'rfx'})
                for node2 in graph[node]:
                    if node2 not in seen:
                        nodes.append({'id': node2, 'radius': len(graph[node]), 'group': 'pfm'})
                        seen.add(node2)
                    links.append({'source': node2, 'target': node, 'value': 2})

            with open(filename.replace('.xml', '.json'), 'w', encoding='utf-8') as f:
                f.write(json.dumps({'nodes': nodes, 'links': links}, indent=2))

            # for now, just handle the first 200 reflexes and first 100 protoforms for the table version
            refs = refs[:200]
            pset = set()
            [[pset.add(p) for p in graph[r]] for r in graph]
            pfms = list(pset)
            pfms = pfms[:100]

            # make the table version
            element = ET.SubElement(root, 'matrix')

            # make a table of the overlapping sets
            header = ET.SubElement(element, 'header')
            ET.SubElement(header, 'th').text = 'reflex'
            for p in pfms:
                ET.SubElement(header, 'th').text = p

            table = ET.SubElement(element, 'table')
            for i in range(len(refs)):
                tr = ET.SubElement(table, 'tr')
                ET.SubElement(tr, 'th').text = refs[i]
                for j in range(len(pfms)):
                    if pfms[j] in graph[refs[i]]:
                        ET.SubElement(tr, 'td').text = 'X'
                    else:
                        ET.SubElement(tr, 'td').text = ''

        elif k in 'pfms refs list_of_sf'.split(' '):
            pass
        elif type(v) == type(()):
            element = ET.SubElement(entry, k)
            element.set('value', str(v[0]))
            element.set('type', str(v[1]))
        else:
            ET.SubElement(entry, k).set('value', str(v))

    with open(filename, 'w', encoding='utf-8') as f:
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def serialize_mel_lexicon_annotated(mels, attested_lexicons, association, all_languages, mel_path, filename):
    """Write a MEL file annotated with matching forms from the raw lexicons.

    Each MEL row lists, per language, every lexicon entry whose gloss matches
    that MEL via the association table.  No set/isolate/failure status -- these
    are raw lexicon entries, not cognate-set members.

    attested_lexicons: {language: Lexicon} dict (same format coverage.py uses).
    """
    mel_basename = os.path.basename(mel_path) if mel_path else ''
    root = ET.Element('mel_analysis', attrib={'basedon': mel_basename})
    ET.SubElement(root, 'createdat').text = run_date

    langs_el = ET.SubElement(root, 'languages')
    for lg in all_languages:
        ET.SubElement(langs_el, 'lg').text = lg

    XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'

    # mel_id -> {language: [(glyphs, gl_text, ids)]}; ids are the lexicon entry
    # ids behind the pill (entries with the same form share one pill), for the
    # hover that shows the lexical record.
    mel_lex_forms = collections.defaultdict(lambda: collections.defaultdict(list))
    seen_keys = {}
    # (mel_id, mel_gloss) -> count of lexicon forms matched via that synonym
    synonym_usage: dict[tuple, int] = {}

    for language in all_languages:
        lex = attested_lexicons.get(language)
        if not lex:
            continue
        for form in lex.forms:
            gl = form.gloss or ''
            for mel_obj in (association.get(gl) or {}):
                key = (mel_obj.id, language, form.glyphs)
                if key not in seen_keys:
                    seen_keys[key] = []
                    mel_lex_forms[mel_obj.id][language].append((form.glyphs, gl, seen_keys[key]))
                if form.id and form.id not in seen_keys[key]:
                    seen_keys[key].append(form.id)
                for syn in mel_mod.matched_synonyms(association, gl, mel_obj):
                    k = (mel_obj.id, syn)
                    synonym_usage[k] = synonym_usage.get(k, 0) + 1

    semantics = ET.SubElement(root, 'semantics')
    for mel_obj in mels:
        mid = mel_obj.id
        if not mid:
            continue
        lang_forms = mel_lex_forms.get(mid, {})
        has_forms = any(lang_forms.get(lg) for lg in all_languages)
        entry = ET.SubElement(semantics, 'mel', attrib={'id': mid})
        if not has_forms:
            entry.set('unused', 'true')
        for gl_text in mel_obj.glosses:
            uses = synonym_usage.get((mid, gl_text), 0)
            gl_el = ET.SubElement(entry, 'gl', attrib={'uses': str(uses)})
            gl_el.text = gl_text
            lang = mel_obj.gloss_langs.get(gl_text)
            if lang:
                gl_el.set(XML_LANG, lang)
        # The normalized keys of each gloss (the candidates glosses are matched
        # on, see mel.normalize_gloss), one <norm> per <gl> in the same order,
        # for the MEL pane's KWIC view.
        for gl_text in mel_obj.glosses:
            norm_el = ET.SubElement(entry, 'norm')
            for key in mel_mod.normalize_gloss(gl_text):
                ET.SubElement(norm_el, 'k').text = key
        for language in all_languages:
            lg_el = ET.SubElement(entry, 'lg', attrib={'name': language})
            for (glyphs, gl_text, ids) in lang_forms.get(language, []):
                form_el = ET.SubElement(lg_el, 'form')
                if gl_text:
                    form_el.set('gl', gl_text)
                if ids:
                    form_el.set('lex', ' '.join(ids))
                form_el.text = glyphs

    with open(filename, 'w', encoding='utf-8') as f:
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def serialize_mels(mel_sets, mel_name, filename):
    '''
    <semantics>
      <mel id="m1">
        <gl>beer</gl>
      </mel>

    :param mel_sets:
    :param filename:
    :return:
    '''
    root = ET.Element('semantics', attrib={'basedon': mel_name})
    ET.SubElement(root, 'createdat').text = run_date

    for (number, mel) in enumerate(list(mel_sets)):
        entry = ET.SubElement(root, 'mel', attrib={'id': 'x' + str(number + 1).zfill(4)})
        for m in mel.glosses:
            ET.SubElement(entry, 'gl').text = m
    with open(filename, 'w', encoding='utf-8') as f:
        f.write(ET.tostring(root, pretty_print=True, encoding='unicode'))


def serialize_isolates_and_failures(re_items, re_element, item_name):
    ET.SubElement(re_element, 'createdat').text = run_date

    number = 0
    for (number, form) in enumerate(re_items):
        add_entry(re_element, form, number)

    print(f'number of "{item_name}" {number}')

    return


def serialize_isolates_dict(isolates_dict, re_element, reconstruction=None):
    """Serialize isolates with all reconstructions and structured reason annotations.

    Each reconstruction is emitted as a <recon> child:
      <recon><pfm>…</pfm><rcn>…</rcn></recon>   (one per distinct pfm/rcn pair)

    Reason elements:
      <matched_mel id="mN" glosses="gloss1, gloss2"/>
          One element per matched MEL.  Absent when no MEL matched ("No matching MEL").
      <in_set num="N" pfm="…" rcn="…" melid="mN" mel="gloss1, gloss2"/>
          One element per real cognate set that shares a reconstruction with this
          isolate.  Absent when no set shares a reconstruction ("No matching set").

    Derived display logic in XSLT (from presence/absence of the above):
      No matching MEL       no <matched_mel> children
      No matching set       no <in_set> children
      Found in set          one or more <in_set> elements (with hover summary)
      Matched a MEL         one or more <matched_mel> elements (with hover glosses)
      Excluded by semantics both <in_set> and <matched_mel> present
    """
    # Build pfm-glyphs → list of set-info dicts, in the same sort order that
    # render_sets uses when emitting <id> values, so set numbers match the output.
    pfm_to_sets: dict[str, list[dict]] = collections.defaultdict(list)
    if reconstruction is not None and hasattr(reconstruction, 'forms'):
        uniques: dict = collections.defaultdict(list)
        for form in sorted(reconstruction.forms,
                           key=lambda f: RE.correspondences_as_ids(f.correspondences)):
            uniques[form.supporting_forms].append(form)
        sorted_items = sorted(
            uniques.items(),
            key=lambda x: RE.correspondences_as_ids(x[1][0].correspondences))
        for set_num, (_, pfs) in enumerate(sorted_items, 1):
            for pf in pfs:
                pfm_to_sets[pf.glyphs].append({
                    'num':   str(set_num),
                    'pfm':   pf.glyphs,
                    'rcn':   RE.correspondences_as_ids(pf.correspondences).strip(),
                    'melid': pf.mel.id if pf.mel and pf.mel.glosses else '',
                    'mel':   ', '.join(pf.mel.glosses) if pf.mel and pf.mel.glosses else '',
                })

    ET.SubElement(re_element, 'createdat').text = run_date
    print(f'number of "isolates" {len(isolates_dict)}')
    # An isolate can have tens of thousands of reconstructions (one per parse
    # and MEL), most sharing their correspondences with others.
    rcn_of: dict[tuple, str] = {}       # correspondences -> their ids
    for number, (form, proto_forms) in enumerate(
            sorted(isolates_dict.items(), key=lambda x: x[0].language)):
        rfx = ET.SubElement(re_element, 'rfx')
        if isinstance(form, RE.ModernForm):
            rfx.set('id', form.id)
            ET.SubElement(rfx, 'lx').text = form.glyphs
        elif isinstance(form, RE.FuzzyForm):
            rfx.set('id', form.actual.id)
            ET.SubElement(rfx, 'lx').text = form.actual.glyphs
            ET.SubElement(rfx, 'lxf').text = form.glyphs
        elif isinstance(form, RE.QuirkyForm):
            rfx.set('id', form.actual.id)
            ET.SubElement(rfx, 'lx').text = form.actual.glyphs
            ET.SubElement(rfx, 'lxq').text = form.glyphs
        ET.SubElement(rfx, 'lg').text = form.language
        try:
            ET.SubElement(rfx, 'gl').text = form.gloss
        except Exception:
            ET.SubElement(rfx, 'gl').text = 'missing'

        # All reconstructions — deduplicated by (pfm, rcn) pair to avoid
        # emitting the same reconstruction twice when the same correspondences
        # appear under different MELs in singleton_support.
        seen_recons: dict[tuple, None] = {}
        for pf in proto_forms:
            rcn_str = rcn_of.get(pf.correspondences)
            if rcn_str is None:
                rcn_str = rcn_of[pf.correspondences] = \
                    RE.correspondences_as_ids(pf.correspondences).strip()
            key = (pf.glyphs, rcn_str)
            if key not in seen_recons:
                seen_recons[key] = None
                recon_el = ET.SubElement(rfx, 'recon')
                ET.SubElement(recon_el, 'pfm').text = pf.glyphs
                ET.SubElement(recon_el, 'rcn').text = rcn_str

        # Reason: Matched a MEL — deduplicated by MEL id
        seen_mel_ids: dict[str, None] = {}
        for pf in proto_forms:
            if pf.mel and pf.mel.glosses and pf.mel.id not in seen_mel_ids:
                seen_mel_ids[pf.mel.id] = None
                mel_el = ET.SubElement(rfx, 'matched_mel')
                mel_el.set('id', pf.mel.id)
                mel_el.set('glosses', ', '.join(pf.mel.glosses))

        # Reason: Found in set — one <in_set> per real cognate set that shares
        # a reconstruction with this isolate; deduplicated by set number.
        seen_set_nums: dict[str, None] = {}
        for pf in proto_forms:
            for info in pfm_to_sets.get(pf.glyphs, []):
                if info['num'] not in seen_set_nums:
                    seen_set_nums[info['num']] = None
                    in_el = ET.SubElement(rfx, 'in_set')
                    in_el.set('num',   info['num'])
                    in_el.set('pfm',   info['pfm'])
                    in_el.set('rcn',   info['rcn'])
                    in_el.set('melid', info['melid'])
                    in_el.set('mel',   info['mel'])


def serialize_fuzzy_coverage(fuzzy_filename, fuzzy_usage, output_filename):
    """Write an annotated copy of the fuzzy XML with per-<from> use counts.

    fuzzy_usage is a Counter keyed by (language, from_string).
    Each <from> element gets a 'uses' attribute; each <item> gets a
    'to_uses' attribute (sum of its <from> uses).
    """
    src = ET.parse(fuzzy_filename)
    root = src.getroot()
    for item in root.findall('item'):
        dial = item.attrib.get('dial', '')
        to_uses = 0
        for from_el in item.findall('from'):
            count = fuzzy_usage.get((dial, from_el.text or ''), 0)
            from_el.set('uses', str(count))
            to_uses += count
        item.set('to_uses', str(to_uses))
    with open(output_filename, 'wb') as f:
        f.write(ET.tostring(root, pretty_print=True, xml_declaration=True,
                            encoding='utf-8'))
