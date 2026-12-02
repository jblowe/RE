"""Editing a MEL file -- what REgtk's MEL editor does, without GTK.

A MEL file groups glosses into MELs (meanings): forms go into a set together
only if their glosses match the same MEL.

    <semantics>
      <mel id="rom-wn14">
        <gl>correct</gl>
        <gl>straight</gl>
      </mel>
      ...

MelDocument reads a MEL file into the mel.Mel objects a run uses, and each
edit changes those objects and the file's elements together, so the next
run sees it. A MEL deleted with its glosses stays in the file until a save
is told to remove it (see deleted), as REgtk asks first. save() writes the
file back changed only where it was edited:
its layout, its other elements (e.g. <totals>) and the attributes of each
<gl> (xml:lang, source, ...) stay as they were, moving with the gloss.

MelMatcher says which attested glosses a MEL matches, as
mel.compile_associated_mels decides it for a run, but one MEL at a time, so
an edit only rematches the MEL edited.
"""
import collections
import re

import lxml.etree as ET

import mel

_XML_LANG = '{http://www.w3.org/XML/1998/namespace}lang'


class MelDocument:
    def __init__(self, filename):
        self.filename = filename
        self.tree = ET.parse(filename)
        self.root = self.tree.getroot()
        self.mels = []          # the Mel objects, in the file's order
        self._elements = {}     # Mel -> its <mel> element
        for element in self.root.iterfind('mel'):
            gls = [gl for gl in element.iterfind('gl') if gl.text and gl.text.strip()]
            m = mel.Mel([gl.text for gl in gls], element.get('id'),
                        {gl.text: gl.get(_XML_LANG) for gl in gls if gl.get(_XML_LANG)},
                        {gl.text: gl.get('source') for gl in gls if gl.get('source')})
            self.mels.append(m)
            self._elements[m] = element
        self.changed = False
        # (Mel, element) of the MELs deleted with their glosses since the
        # file was read or saved; their elements are still in the file
        self.deleted = []

    # -- glosses ------------------------------------------------------------

    def _gloss_element(self, m, gloss):
        return next(gl for gl in self._elements[m].iterfind('gl') if gl.text == gloss)

    def add_gloss(self, m, gloss, element=None):
        """Add gloss to m; element is the <gl> to use (one taken from another
        MEL keeps its attributes). Returns False if m has it already."""
        if element is None:
            gloss = gloss.strip()
            element = ET.Element('gl')
            element.text = gloss
        if not gloss or gloss in m.glosses:
            return False
        parent = self._elements[m]
        if len(parent):
            _insert_after(parent[-1], element)
        else:   # lay it out like a MEL that has glosses
            model = next((e for e in self._elements.values() if len(e)), None)
            parent.text = model.text if model is not None else '\n    '
            element.tail = model[-1].tail if model is not None else '\n  '
            parent.append(element)
        m.glosses.append(gloss)
        if element.get(_XML_LANG):
            m.gloss_langs[gloss] = element.get(_XML_LANG)
        if element.get('source'):
            m.gloss_sources[gloss] = element.get('source')
        self.changed = True
        return True

    def remove_gloss(self, m, gloss):
        """Remove gloss from m; returns its <gl> element."""
        element = self._gloss_element(m, gloss)
        _remove(element)
        m.glosses.remove(gloss)
        m.gloss_langs.pop(gloss, None)
        m.gloss_sources.pop(gloss, None)
        self.changed = True
        return element

    def move_gloss(self, m, gloss, to):
        """Move gloss from m to the MEL to (just removed if it has it)."""
        if to is m:
            return
        element = self.remove_gloss(m, gloss)
        self.add_gloss(to, gloss, element)

    def rename_gloss(self, m, gloss, new):
        new = new.strip()
        if not new or new == gloss or new in m.glosses:
            return False
        self._gloss_element(m, gloss).text = new
        m.glosses[m.glosses.index(gloss)] = new
        for attributes in (m.gloss_langs, m.gloss_sources):
            if gloss in attributes:
                attributes[new] = attributes.pop(gloss)
        self.changed = True
        return True

    # -- MELs -----------------------------------------------------------------

    def new_id(self):
        """An unused id like the file's: rom-wn167 -> rom-wn168, rom220 ->
        rom221 (zero-padded if the file's are)."""
        ids = {m.id for m in self.mels} | {m.id for m, _ in self.deleted}
        numbered = [re.match(r'^(.*?)(\d+)$', i) for i in ids if i]
        numbered = [x for x in numbered if x]
        prefix = (collections.Counter(x.group(1) for x in numbered).most_common(1)[0][0]
                  if numbered else 'mel')
        numbers = [x.group(2) for x in numbered if x.group(1) == prefix]
        width = len(numbers[0]) if any(n.startswith('0') for n in numbers) else 0
        n = max((int(x) for x in numbers), default=0) + 1
        while f'{prefix}{n:0{width}d}' in ids:
            n += 1
        return f'{prefix}{n:0{width}d}'

    def new_mel(self, glosses=(), after=None):
        """A new MEL with glosses, after the MEL after (default: last)."""
        element = ET.Element('mel', id=self.new_id())
        m = mel.Mel([], element.get('id'))
        previous = self._elements[after] if after is not None else (
            self._elements[self.mels[-1]] if self.mels else None)
        if previous is not None:
            _insert_after(previous, element)
            self.mels.insert(self.mels.index(after) + 1 if after is not None
                             else len(self.mels), m)
        else:
            self.root.text, element.tail = '\n  ', '\n'
            self.root.append(element)
            self.mels.append(m)
        self._elements[m] = element
        for gloss in glosses:
            self.add_gloss(m, gloss)
        self.changed = True
        return m

    def delete_mel(self, m):
        """Delete m. If it has glosses, it stays in the file until save() is
        told to remove the MELs deleted; an empty MEL goes at once."""
        element = self._elements.pop(m)
        self.mels.remove(m)
        if m.glosses:
            self.deleted.append((m, element))
        else:
            _remove(element)
        self.changed = True

    def merge(self, into, m):
        """Move m's glosses into the MEL into, and delete m."""
        for gloss in list(m.glosses):
            self.move_gloss(m, gloss, into)
        self.delete_mel(m)

    # -- the file ---------------------------------------------------------------

    def save(self, remove_deleted=False):
        """Write the file; with remove_deleted, without the MELs deleted
        (else they stay in the file, and come back when it is read again).
        What comes before and after the root element (the
        XML declaration, which lxml would rewrite, processing instructions,
        and the whitespace between them) is kept as it was. (A character
        escaped though it need not be, like &quot; in text, comes back
        unescaped: lxml does not keep how it was written.)"""
        for _, element in self.deleted:
            if remove_deleted:
                _remove(element)
        self.deleted = []
        with open(self.filename, 'rb') as f:
            data = f.read()
        tag = self.root.tag.encode()
        start = re.search(rb'<' + re.escape(tag) + rb'[\s>/]', data)
        end = data.rfind(b'</' + tag + b'>')
        before = data[:start.start()] if start else b''
        after = data[end + len(tag) + 3:] if end >= 0 else b'\n'
        with open(self.filename, 'wb') as f:
            f.write(before + ET.tostring(self.root, encoding='utf-8', with_tail=False) + after)
        self.changed = False


def create_mel_file(filename, groups=()):
    """Write a new MEL file, with a MEL (mel1, mel2, ...) for each list of
    glosses in groups, and return it as a MelDocument. An existing file is
    not overwritten (FileExistsError)."""
    root = ET.Element('semantics')
    root.text = '\n  ' if groups else '\n'
    for i, glosses in enumerate(groups, 1):
        element = ET.SubElement(root, 'mel', id=f'mel{i}')
        element.text, element.tail = '\n    ' if glosses else '\n  ', '\n  '
        for gloss in glosses:
            ET.SubElement(element, 'gl').text = gloss
            element[-1].tail = '\n    '
        if glosses:
            element[-1].tail = '\n  '
    if groups:
        root[-1].tail = '\n'
    with open(filename, 'xb') as f:
        f.write(b'<?xml version="1.0" encoding="utf-8"?>\n'
                + ET.tostring(root, encoding='utf-8') + b'\n')
    return MelDocument(filename)


def _insert_after(sibling, element):
    """Put element after sibling, laid out like the siblings: the whitespace
    between two of them before it, and, if sibling was the last, the
    whitespace that closed the parent after it."""
    previous = sibling.getprevious()
    between = previous.tail if previous is not None else sibling.getparent().text
    element.tail = sibling.tail
    if sibling.getnext() is None:
        sibling.tail = between
    sibling.addnext(element)


def _remove(element):
    """Remove element; lxml takes its tail with it, so when it is the last
    child the one before it (or the parent) takes that tail."""
    previous, parent = element.getprevious(), element.getparent()
    if element.getnext() is None:
        if previous is not None:
            previous.tail = element.tail
        else:
            parent.text = element.tail
    parent.remove(element)


class MelMatcher:
    """Which attested glosses each MEL matches. Making one normalizes every
    attested gloss (seconds for a large project, more the first time, when
    WordNet is loaded); matching a MEL is quick after that."""

    def __init__(self, lexicons):
        self.forms = collections.defaultdict(list)    # attested gloss -> forms
        for lexicon in lexicons:
            for form in lexicon.forms:
                if form.gloss:
                    self.forms[form.gloss].append(form)
        self._index = collections.defaultdict(list)   # base -> [(POS code, gloss)]
        for gloss in self.forms:
            for candidate in mel._candidates_lower(gloss):
                base, code = mel.split_pos(candidate)
                self._index[base].append((code, gloss))
        self._matches = {}                      # Mel -> frozenset of glosses
        self.mel_count = collections.Counter()  # gloss -> MELs matching it

    def glosses_matching(self, mel_glosses):
        """The attested glosses that MEL glosses mel_glosses match, as
        compile_associated_mels matches them."""
        found = {g for g in mel_glosses if g in self.forms}
        for mel_gloss in mel_glosses:
            for candidate in mel._candidates_lower(mel_gloss):
                base, code = mel.split_pos(candidate)
                found.update(gloss for gcode, gloss in self._index.get(base, ())
                             if mel.pos_compatible(code, gcode))
        return frozenset(found)

    def matches(self, m):
        if m not in self._matches:
            self.update(m)
        return self._matches[m]

    def update(self, m, deleted=False):
        """Rematch m after an edit (or forget it, if deleted)."""
        self.mel_count.subtract(self._matches.pop(m, ()))
        if not deleted:
            self._matches[m] = self.glosses_matching(m.glosses)
            self.mel_count.update(self._matches[m])

    def forms_of(self, glosses):
        return sorted((form for gloss in glosses for form in self.forms[gloss]),
                      key=lambda form: (form.language, form.glyphs))

    def unmatched(self):
        """The attested glosses no MEL matches (once every MEL is matched)."""
        return [gloss for gloss in self.forms if self.mel_count[gloss] <= 0]

    def mels_matching(self, gloss, mels):
        return [m for m in mels if gloss in self.matches(m)]
