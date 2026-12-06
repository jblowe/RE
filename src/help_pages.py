"""The pages of REgtk's Help, as blocks for a renderer to lay out
(gtk_help draws them as GTK widgets): headings, paragraphs, bullets,
notation lists, preformatted text, notes, and worked examples.

An Example is executable: it holds a small table (its correspondences, and
any rules, exceptions, morphs and MELs), the forms of its lexicons, and the
lines it shows, each a claim about what RE does with them (this form
reconstructs as *x with row f1; that one does not parse; these make a set).
tests/test_help_examples.py builds each example's table, runs RE on its
forms and checks every line, so the Help shows only what RE does.

Markup is Pango's (<b>, <i>, <tt>); code in a Notation row, a Pre block or
an example's table is plain text."""

from dataclasses import dataclass, field

VOWELS = set('aeiouəɛɔæɨy')


# ── blocks ──────────────────────────────────────────────────────────────────────

@dataclass
class Heading:
    """A section's title."""
    text: str


@dataclass
class Para:
    markup: str


@dataclass
class Bullets:
    """Items with a hanging indent."""
    items: list


@dataclass
class Notation:
    """(code, markup) rows: the code in monospace, what it means beside it."""
    rows: list


@dataclass
class Pre:
    """Preformatted text, as a file has it."""
    text: str


@dataclass
class Note:
    """Good to know, in a quieter voice."""
    markup: str


# ── what an example shows ───────────────────────────────────────────────────────
# A form is written 'language form' (es hilo); a reconstruction with its *,
# divided into morphs as the Morphology analyses it where it has hyphens
# (*da-ti), or as the proto-form the run makes (*mat‹USK›a).

@dataclass
class Gives:
    """form → *recon ids: the form has the reconstruction, with the rows
    named (some of those it uses)."""
    form: str
    recon: str
    ids: str = ''
    note: str = ''


@dataclass
class Fails:
    """form ✗ why: the form does not parse."""
    form: str
    why: str


@dataclass
class Not:
    """form ✗ *recon why: the form parses, but not as that."""
    form: str
    recon: str
    why: str


@dataclass
class InSet:
    """forms → one set *recon: a cognate set of the run has exactly the
    forms, under the reconstruction."""
    forms: list
    recon: str
    note: str = ''


@dataclass
class NoSet:
    """forms ✗ no set: no set of the run has them all."""
    forms: list
    why: str


@dataclass
class InFamily:
    """forms → key (level family): a family of the run, at that level, has
    exactly those reflexes."""
    forms: list
    level: str
    key: str


@dataclass
class Example:
    """A table and forms, and what RE makes of them (lines). rows are
    correspondences (ID, Context, Slot, *, then a reflex per language);
    the letters of same correspond to themselves in every language (rows
    not shown; a vowel's slot is V, any other's C). classes: the sound
    classes (default V, the vowels of the table, and C, the rest); canon:
    the syllable regex over slots. rules: (Context, Input, Outcome,
    Languages, Stage); exceptions: (form, alternative); morphs: (ID, Slot,
    Function, *, {language: listed reflexes}, opaque) in the slots of
    morph_canon, the inflections those slots (END); root_shape: the
    ROOT's shape (two segments or more unless it says otherwise); bounds:
    {slot: how bound it is}; mels: (id, [glosses]); glosses: {form:
    gloss}. The lexicons are the forms the lines name, and extra."""
    title: str
    languages: list
    rows: list = field(default_factory=list)
    lines: list = field(default_factory=list)
    same: str = ''
    classes: dict = None
    canon: str = '(C*V)+C*'
    show_slot: bool = False
    rules: list = field(default_factory=list)
    exceptions: list = field(default_factory=list)
    morph_canon: str = ''
    morphs: list = field(default_factory=list)
    inflections: tuple = ('END',)
    root_shape: str = '..+'
    bounds: dict = field(default_factory=dict)
    mels: list = field(default_factory=list)
    glosses: dict = field(default_factory=dict)
    extra: list = field(default_factory=list)
    note: str = ''

    def all_rows(self):
        """The rows shown and those of same, as the table has them."""
        rows = [tuple(r) for r in self.rows]
        for letter in self.same:
            slot = 'V' if letter in VOWELS else 'C'
            rows.append((letter, '', slot, letter) + (letter,) * len(self.languages))
        return rows

    def sound_classes(self):
        if self.classes is not None:
            return {name: list(members) for name, members in self.classes.items()}
        protos = sorted({r[3] for r in self.all_rows()})
        return {'V': [p for p in protos if p in VOWELS],
                'C': [p for p in protos if p not in VOWELS]}

    def forms(self):
        """The forms of the lexicons, (language, form), in the order named."""
        named = []
        for line in self.lines:
            for text in getattr(line, 'forms', None) or [line.form]:
                if text not in named:
                    named.append(text)
        named += [f for f in self.extra if f not in named]
        return [tuple(text.split(' ', 1)) for text in named]


def form_markup(text):
    """es hilo, the language in a quieter voice; not in italics, which many
    fonts have no IPA for (tʃ)."""
    language, form = text.split(' ', 1)
    return f'<span alpha="65%">{escape(language)}</span> {escape(form)}'


def escape(text):
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


# ── the examples ────────────────────────────────────────────────────────────────

TWO_LANGUAGES = Example(
    'a set from two languages',
    ['es', 'it'],
    rows=[('p', '', 'C', 'p', 'b', 'p'),
          ('k', '', 'C', 'k', 'g', 'k')],
    same='a',
    lines=[Gives('es baga', '*paka', 'p k'),
           Gives('it paka', '*paka', 'p k'),
           InSet(['es baga', 'it paka'], '*paka')],
    note='Each form is parsed into rows, and forms whose parses give the same '
         'proto-form make a set.')

WORD_INITIAL = Example(
    'word-initial *f',
    ['es', 'it'],
    rows=[('f1', '$_', 'C', 'f', 'h', 'f'),
          ('f2', '', 'C', 'f', 'f', 'f')],
    same='ailotu',
    lines=[Gives('es hilo', '*filo', 'f1'),
           Gives('it filo', '*filo', 'f1', 'f1 blocks f2 at the start'),
           Gives('es tufo', '*tufo', 'f2'),
           Fails('es ahilo', 'h is *f only at the start')])

BETWEEN_VOWELS = Example(
    'between vowels',
    ['es', 'it'],
    rows=[('t1', 'V_V', 'C', 't', 'd', 't'),
          ('t2', '', 'C', 't', 't', 't')],
    same='aeilrv',
    lines=[Gives('es vida', '*vita', 't1'),
           Gives('es tela', '*tela', 't2'),
           Fails('es vita', 'between vowels t1 blocks t2, and t1 is d'),
           Fails('es dar', 'd is *t only between vowels')])

WORD_FINAL = Example(
    'word-final, and a segment lost',
    ['es', 'it'],
    rows=[('s1', '_#', 'C', 's', 's', '∅'),
          ('s2', '', 'C', 's', 's', 's')],
    same='aelm',
    lines=[Gives('es amas', '*amas', 's1'),
           Gives('it ama', '*amas', 's1', 'the s is lost'),
           Gives('it sale', '*sale', 's2'),
           Not('it sale', '*sal', '∅ is *s only at the end')])

MORPH_BOUNDARY = Example(
    'before a morph boundary',
    ['x', 'y'],
    rows=[('z1', '_-', 'C', 'z', 's', 'z'),
          ('z2', '', 'C', 'z', 'z', 'z')],
    same='art',
    lines=[Gives('x ras-ta', '*razta', 'z1'),
           Gives('y raz-ta', '*razta'),
           Fails('x rasta', 'no boundary is marked, and z1 needs one')],
    note='The forms mark the boundary with a hyphen, which the reconstruction leaves '
         'out. With a Morphology, an analysis can supply one where the form marks none.')

PANINI = Example(
    '*k became tʃ before front vowels',
    ['it'],
    rows=[('k1', '', 'C', 'k', 'k'),
          ('k2', '_i,e', 'C', 'k', 'tʃ')],
    same='aen',
    lines=[Gives('it tʃena', '*kena', 'k2'),
           Gives('it kana', '*kana', 'k1', 'before a only k1 fits'),
           Fails('it kena', 'before e k2 blocks k1, and by k2 *ke is tʃe')],
    note='Without the principle, kena would parse as *kena with k1, although the '
         'table says *k became tʃ before e. Give such a form an exception, or a row '
         'of its own.')

SLOT_PANINI = Example(
    '*o became ə before a final p',
    ['x'],
    rows=[('o1', '', 'R,V', 'o', 'o'),
          ('o2', '_p', 'V', 'o', 'ə'),
          ('a', '', 'R,V', 'a', 'a'),
          ('p', '', 'C', 'p', 'p'),
          ('pF', '', 'F', 'p', 'p')],
    same='l',
    canon='C?(R|VF)(C?(R|VF))*',
    show_slot=True,
    lines=[Gives('x lopa', '*lopa', 'o1 p', 'o ends a syllable (R), where o2 cannot stand'),
           Gives('x ləpla', '*lopla', 'o2 pF'),
           Fails('x lopla', 'o is a V before the final p, where o2 blocks o1')],
    note='The canon has R for a vowel ending a syllable and V F for a vowel and its final. '
         'If o2 blocked o1 before every p, x lopa could not be *lopa at all.')

CANON = Example(
    'a parse the canon rules out',
    ['x'],
    rows=[('i', '', 'V', 'i', 'i'),
          ('j', '', 'C', 'j', 'i')],
    same='pa',
    canon='(C?V)+',
    show_slot=True,
    lines=[Gives('x pia', '*pia'),
           Not('x pia', '*pja', 'CCV: (C?V)+ has no two Cs together')],
    note='x i is *i (V) or *j (C), and the canon decides.')

RULE = Example(
    'undoing es f > h',
    ['es', 'it'],
    rows=[('f', '', 'C', 'f', 'f', 'f')],
    same='ilo',
    rules=[('$_', 'f', 'h', 'es', '1')],
    lines=[Gives('es hilo', '*filo', 'f', 'read as filo'),
           Gives('it filo', '*filo', 'f'),
           InSet(['es hilo', 'it filo'], '*filo')])

EXCEPTION = Example(
    'a learned word',
    ['es', 'it'],
    rows=[('f1', '$_', 'C', 'f', 'h', 'f'),
          ('f2', '', 'C', 'f', 'f', 'f')],
    same='ino',
    exceptions=[('es fino', 'hino')],
    lines=[Gives('es fino', '*fino', 'f1', 'by its exception, as ‡hino'),
           InSet(['es fino', 'it fino'], '*fino')],
    note='es fino keeps its f, as a learned word does: f1 blocks f2 at the start, so '
         'without the exception it does not parse.')

LISTED = Example(
    'a listed reflex',
    ['cz', 'pl'],
    same='dati',
    morph_canon='ROOT END?',
    morphs=[('INF', 'END', 'infinitive', 'ti', {'pl': ['ć']}, False)],
    lines=[Gives('pl dać', '*da-ti', 'INF'),
           Gives('cz dati', '*da-ti'),
           InSet(['cz dati', 'pl dać'], '*dati')],
    note='pl ć is no regular reflex of *ti; listed under INF, it is read as the '
         'morph, and cz, blank, parses *ti by the rows.')

ALLOMORPH = Example(
    'two allomorphs of INF',
    ['x'],
    same='aikst',
    morph_canon='ROOT END?',
    morphs=[('INF', 'END', 'infinitive', 'ti', {}, False),
            ('INF', 'END', 'infinitive', 'si', {}, False)],
    lines=[Gives('x kati', '*ka-ti'),
           Gives('x kasi', '*ka-si')],
    note='Both rows are INF, glossed infinitive; the reconstruction says which '
         'allomorph a word has.')

OPAQUE = Example(
    'an opaque morph',
    ['x', 'y'],
    rows=[('k1', '', 'C', 'k', 'k', 'k'),
          ('k2', '_F', 'C', 'k', 'tʃ', 'tʃ')],
    same='paei',
    classes={'F': ['i', 'e'], 'V': ['a', 'e', 'i'], 'C': ['k', 'p']},
    morph_canon='ROOT END?',
    morphs=[('NOM', 'END', 'nominative', 'ei', {'y': ['ei']}, True)],
    lines=[Gives('x patʃei', '*pak-ei', 'k2'),
           Gives('y pakei', '*pak-ei', 'k1 NOM', 'k2’s _F sees no e in NOM'),
           Gives('y patʃi', '*paki', 'k2')],
    note='y levelled the stem: its k stays before the ending -ei. Listed and opaque, '
         'NOM shows k2’s context (_F) no front vowel. Not opaque, y pakei would not '
         'parse: k2 would see the e and block k1.')

INNOVATION = Example(
    'an innovation',
    ['x', 'rus'],
    same='amtu',
    rows=[('š', '', 'C', 'š', 'š', 'š'),
          ('k', '', 'C', 'k', 'k', 'k')],
    morph_canon='ROOT SFX? END?',
    morphs=[('USK', 'SFX', 'hypocoristic', '', {'rus': ['ušk']}, False),
            ('NOM', 'END', 'nominative', 'a', {}, False)],
    lines=[Gives('rus matuška', '*mat‹USK›a', 'USK'),
           Gives('rus mata', '*mata'),
           InFamily(['rus mata', 'rus matuška', 'x mata'], 'root', '√mat')],
    note='USK has no proto-form: only rus has it. It adds nothing to the proto-form, '
         'which writes it as its ID, and the root family drops it.')

MARKED = Example(
    'a boundary the form marks',
    ['x'],
    same='aikpt',
    morph_canon='ROOT SFX? END?',
    morphs=[('K', 'SFX', 'diminutive', 'k', {}, False),
            ('I', 'END', 'adjective', 'i', {}, False)],
    lines=[Gives('x pat-k-i', '*pat-k-i'),
           Not('x pat-k-i', '*patk-i', 'the form marks a boundary after t'),
           Gives('x patki', '*patk-i', note='unmarked, every analysis that fits')])

ROOT_SHAPE = Example(
    'a root with a vowel',
    ['x', 'y'],
    same='bdior',
    morph_canon='PFX? ROOT END?',
    root_shape='.*V.*',
    morphs=[('DO', 'PFX', 'up to', 'do', {}, False),
            ('ADJ', 'END', 'adjective', 'i', {}, False)],
    lines=[Gives('x dobri', '*dobr-i'),
           Not('x dobri', '*do-br-i', 'the root br has no vowel'),
           InSet(['x dobri', 'y dobri'], '*dobri')],
    note='With the shape ..+, two segments or more, *do-br-i would be a reading too, with '
         'a root br.')

BOUND = Example(
    'a morph written after a space',
    ['x', 'y'],
    same='abeikst',
    morph_canon='ROOT SFX? END? REFL?',
    inflections=('END', 'REFL'),
    bounds={'REFL': 'affix word'},
    morphs=[('DIM', 'SFX', 'diminutive', 'k', {}, False),
            ('INF', 'END', 'infinitive', 'ti', {}, False),
            ('REFL', 'REFL', 'reflexive', 'se', {}, False)],
    lines=[Gives('x bati se', '*ba-ti se'),
           Gives('y batise', '*ba-ti-se'),
           InFamily(['x bati se', 'y batise'], 'stem', '*ba-')],
    note='x writes REFL after a space, y inside the word. x se has no root of its own: it '
         'leans on bati, and the stem drops it with the ending, inflections both.')

FAMILIES = Example(
    'stem and root families',
    ['x', 'y'],
    same='aikpt',
    morph_canon='ROOT SFX? END?',
    morphs=[('DIM', 'SFX', 'diminutive', 'ka', {}, False),
            ('INF', 'END', 'infinitive', 'ti', {}, False),
            ('NOM', 'END', 'nominative', 'pa', {}, False)],
    glosses={'x tapati': 'to tap', 'y tapati': 'to tap', 'x tapapa': 'a tap',
             'x tapakati': 'to tap a little', 'y tapakapa': 'a little tap'},
    lines=[InSet(['x tapati', 'y tapati'], '*tapa-ti'),
           InFamily(['x tapapa', 'x tapati', 'y tapati'], 'stem', '*tapa-'),
           InFamily(['x tapakati', 'y tapakapa'], 'stem', '*tapa-ka-'),
           InFamily(['x tapakati', 'x tapapa', 'x tapati', 'y tapakapa', 'y tapati'],
                    'root', '√tapa')],
    note='x tapapa is in no set (y has no *tapa-pa), but its stem family has it. '
         'A stem drops the ending (END); a root drops the suffix (SFX) too.')

ALLOMORPH_FAMILIES = Example(
    'a stem takes one allomorph',
    ['x', 'y'],
    same='aikpst',
    morph_canon='ROOT SFX? END?',
    morphs=[('INF', 'END', 'infinitive', 'ti', {}, False),
            ('INF', 'END', 'infinitive', 'si', {}, False),
            ('NOM', 'END', 'nominative', 'pa', {}, False)],
    glosses={'x tapati': 'to cut', 'y tapati': 'to cut', 'x tapasi': 'to flow',
             'y tapasi': 'to flow', 'x tapapa': 'a cut'},
    lines=[InFamily(['x tapapa', 'x tapati', 'y tapati'], 'stem', '*tapa- (INF *ti)'),
           InFamily(['x tapapa', 'x tapasi', 'y tapasi'], 'stem', '*tapa- (INF *si)'),
           InFamily(['x tapapa', 'x tapasi', 'x tapati', 'y tapasi', 'y tapati'],
                    'root', '√tapa')],
    note='tapa-ti and tapa-si are two stems; x tapapa, with neither allomorph, may be '
         'either’s. The root family holds both: a root’s stems choose their own endings.')

MEL = Example(
    'two glosses in one MEL',
    ['x', 'y'],
    same='aikptu',
    mels=[('m1', ['foot', 'leg'])],
    glosses={'x tapa': 'foot', 'y tapa': 'leg', 'x kipu': 'hand', 'y kipu': 'stone'},
    lines=[InSet(['x tapa', 'y tapa'], '*tapa', 'foot and leg are both in m1'),
           NoSet(['x kipu', 'y kipu'], 'hand and stone are in no MEL')])

LOST_MORPH = Example(
    'a morph lost by sound change, and one lost as a morph',
    ['it', 'es', 'ro'],
    rows=[('e1', 'r_#', 'V', 'e', 'e', '∅', 'e'),
          ('e2', '', 'V', 'e', 'e', 'e', 'e')],
    same='dormia',
    morph_canon='ROOT END?',
    morphs=[('INF', 'END', 'infinitive', 're', {'ro': ['∅']}, False)],
    lines=[Gives('es dormir', '*dormi-re', 'e1', 'the e lost by sound change'),
           Gives('es mar', '*mare', 'e1', 'and in a noun too'),
           Gives('ro dormi', '*dormi-re', 'INF', 'the ending listed as ∅'),
           Gives('ro mare', '*mare', 'e1', 'the e kept'),
           Gives('ro mare', '*mare-re', 'INF', 'and read with INF hidden as well'),
           InSet(['it dormire', 'es dormir', 'ro dormi'], '*dormire'),
           InSet(['es mar', 'ro mare'], '*mare')],
    note='es drops a final e after r wherever it is, so e1 does it, and INF’s es column '
         'stays blank. ro keeps the e of mare, so its dormi lost -re as a morph: INF lists '
         '∅ for ro.')

EXAMPLES = [TWO_LANGUAGES, WORD_INITIAL, BETWEEN_VOWELS, WORD_FINAL, MORPH_BOUNDARY,
            PANINI, SLOT_PANINI, CANON, RULE, EXCEPTION, LISTED, LOST_MORPH, ALLOMORPH, OPAQUE,
            INNOVATION,
            MARKED, ROOT_SHAPE, BOUND, FAMILIES, ALLOMORPH_FAMILIES, MEL]


# ── the pages ───────────────────────────────────────────────────────────────────

START = [
    Para('A project is a folder holding one lexicon per language '
         '(<tt>PROJECT.<i>lang</i>.data.xml</tt>) and one or more tables of '
         'correspondences (<tt>PROJECT.<i>name</i>.correspondences.xml</tt>). '
         '<tt>projects.toml</tt> lists the projects.'),
    Heading('Opening a project'),
    Bullets([
        '<b>File ▸ Open Project…</b> lists them. Choose, if you like, a <b>MEL</b> (a list of '
        'meanings grouping glosses: with one, only forms whose glosses share a meaning go '
        'into a set) and a <b>fuzzy</b> file.',
        'Below them is what the run reconstructs: a proto-language, with its table of '
        'correspondences (click the table to choose another), over the project’s languages. '
        'Untick a language to leave it out of the run, or click its lexicon to read another '
        'one of that language. A lexicon declares its language, '
        '<tt>&lt;lexicon dialecte="cz"&gt;</tt>, so <tt>cz.BIG.data.xml</tt> beside '
        '<tt>cz.data.xml</tt> is another lexicon of cz, and the tables serve it as they are.',
        'Right-click a language to read it with another’s column of the table, a sister '
        'dialect’s, say (see Correspondences: <b>Dialects sharing a column</b>).',
        'To reconstruct in stages, select languages and click <b>Split Off…</b>: they become a '
        'subgroup, with copies of the tables to edit (see Reconstruction Trees).',
        '<b>New Project…</b> there makes a project from your lexicon files or from entries you '
        'type. <b>Import Project…</b> adds a project folder you already have to the list (or '
        'every project in a folder of them, such as a repository of private projects); its '
        'files stay where they are.']),
    Heading('Presets'),
    Para('The <b>Preset</b> menu chooses a preset: a table or tree, languages and lexicons '
         'saved in the project, <tt>PROJECT.<i>name</i>.preset.toml</tt>, for anyone who has '
         'it (and for <tt>REcli -p <i>name</i></tt>). ROMANCE has <b>standard</b> (its '
         'standard table) and <b>tree</b> (in stages). With <b>None</b>, choose them yourself.'),
    Bullets([
        'Once you change what a preset shows it says <i>changed</i>: <b>Save to</b> the preset, '
        '<b>Save as Preset…</b> a new one, or just open the project as it is (after a split, '
        '<b>Save as Preset…</b> alone: see Reconstruction Trees).',
        'The project list remembers what you chose, the preset and your changes to it, for '
        'next time; that is yours, not the project’s (it is kept in <tt>re_settings.toml</tt>).',
        'The <b>?</b> beside <b>Save as Preset…</b> sums this up.']),
    Heading('The window'),
    Bullets([
        'The lexicons top left, with the syllable canon, correspondences, rules and exceptions '
        'below them; the cognate sets top right, with the log, isolates, failed parses and '
        'index below.',
        'The lexicons’ tabs, and the forms of each set, follow the order of the table’s '
        'language columns; a language’s forms in a set keep the order of its lexicon.',
        'The button beside <b>Batch All Upstream</b> names what the next run uses '
        '(<i>Preset: BIG · MEL: hand · Fuzzy: none</i>; the status bar names the table or '
        'tree). Click it, or choose <b>Run ▸ Run Setup…</b>, to change any of it in the '
        'project open, and <b>Use These Settings</b>.',
        'A table stays as it is, edited or not, where a proto-language keeps it, and so does '
        'the lexicon of a language that stays, edits and all. If a table, lexicon or MEL file '
        'put away has changes not saved, you are asked first whether to save the project.',
        'The <b>?</b> button at the end of the run row (and at the top of the MEL, lexicon, '
        'Compare Tables and Overlapping Sets windows) sums up how to use the window, with a '
        'link to its topic here.']),
    Heading('Running'),
    Bullets([
        '<b>Batch All Upstream</b> (<b>Run ▸ Batch All Upstream</b>, Ctrl-R) reconstructs: '
        'every form of every lexicon is parsed into correspondences, and forms whose parses '
        'give the same proto-form make a set (Correspondences has an example). While it runs, '
        'the button is greyed out, and the line beside it says what it is doing '
        '(<i>Parsing cz…</i>, <i>Making sets…</i>, <i>Stem families…</i>); when it is done, '
        'when, in how long, and how many sets were gained and lost since the previous run '
        '(click that to compare). What it made is counted in the Log.',
        'Change the tables, run again, and compare: <b>Run ▸ Compare with Previous Run…</b> '
        '(or <b>View ▸ Show quick compare…</b>, the same) '
        'lists the sets lost and gained since the previous run (also after changing the '
        'languages, MEL or fuzzy file). The last run is kept, so the next one is compared '
        'with it, when both reconstruct the same proto-language at the top.']),
    Heading('Saving'),
    Bullets([
        '<b>File ▸ Save Project</b> (Ctrl-S) writes the tables and lexicons back to the '
        'project.',
        '<b>Checkpoints</b> keep the whole state in one file, to go back to later (a '
        'checkpoint made by another version of the program cannot be loaded).']),
]

CORRESPONDENCES = [
    Para('Each row says how one proto-segment shows up in each daughter language.'),
    Notation([
        ('ID', 'names the row. The IDs column of the Sets pane lists the rows a '
               'reconstruction used; click one to jump to its row.'),
        ('Context', 'where the row applies (blank: anywhere). See <b>Contexts and Markers</b>.'),
        ('Slot', 'the syllable position(s) the segment fills: <tt>C</tt>, <tt>V</tt>, or '
                 'several, <tt>O,G,v</tt>. The slots of a whole form must fit the syllable '
                 'canon.'),
        ('*', 'the proto-segment.'),
        ('es it …', 'a column per daughter: its reflex. Alternatives are comma-separated '
                    '(<tt>d, ∅</tt>). <tt>∅</tt>: the language has nothing there, the segment '
                    'was lost. Blank: the row does not apply in that language.')]),
    TWO_LANGUAGES,
    Para('Several rows may share a proto-segment, in different contexts. Where two rows for '
         'the same proto-segment both fit, the one with the narrower context wins: see '
         '<b>Pāṇini’s Principle</b>.'),
    Para('A row that is ∅ in a language needs something to stop it repeating, such as a '
         'context: see <b>Contexts and Markers ▸ A ∅ needs a context</b>.'),
    Heading('Editing'),
    Bullets([
        '<b>Add</b> (Ctrl-N), <b>Duplicate Row</b> (Ctrl-D: a copy with a new ID such as '
        '<tt>c12.1</tt>) and <b>Delete</b> edit the rows. <b>Disable Row</b> keeps a row in '
        'the file but leaves it out of runs (also in a row’s right-click menu).',
        'Click a column header to sort the rows by it (again: the other way); rows stay put '
        'while you edit them. What you type in a cell is kept when you click elsewhere; '
        'Escape cancels it.',
        'With <b>View ▸ Colour Tables by Last Run</b> ticked (off at first), the table shows '
        'after a run what the cognate sets used, each comma-separated value of a cell apart '
        '(and on the ID, the whole row): on a red ground, used by no reflex in the sets; on a '
        'light red one, by a single reflex. <b>View ▸ Show Usage Counts</b> shows each '
        'value’s count after it. The sound classes show the same for each member: how often '
        'the rows for that proto-segment were used.']),
    Heading('Dialects sharing a column'),
    Para('Closely related dialects may share their correspondences. To run a dialect with a '
         'sister’s column before it has a column of its own:'),
    Bullets([
        '<b>Try it</b>: in the run setup (<b>Run ▸ Run Setup…</b>, or the project list), '
        'right-click the dialect and choose <b>Read with the Column of ▸</b> its sister. Its '
        'lexicon then says <i>· tuk’s column</i>, and a run gives it a copy of that column, with '
        'the rules its sister is in and its listed morph reflexes; its exceptions stay its own. '
        'The table stays as it is. <b>Its Own</b> goes back. A dialect the table has no column '
        'for says <i>no column</i> there, and is not run until it reads one (<b>Read With…</b> '
        'beside the note). A preset keeps the choice, <tt>[columns]</tt> <tt>syang = "tuk"</tt>; '
        'in a tree, a dialect reads a column of its own stage’s table.',
        'With <b>View ▸ Colour Tables by Last Run</b>, the sister’s cells count the dialect’s '
        'reflexes too.',
        '<b>Keep it</b>: right-click the sister’s column header and choose <b>Duplicate '
        'Column…</b> (or <b>Edit ▸ Duplicate a Column…</b>), and name the dialect. Its column '
        'is a copy of the sister’s, after it, and it is in the rules its sister is in, with its '
        'listed morph reflexes; edit them as its own, and save the project to keep them. A '
        'dialect that read the sister’s column reads its own from then on. Naming a column the '
        'table has replaces it (you are asked first): its reflexes, rules and listed reflexes '
        'become the sister’s.']),
    Heading('Import and export'),
    Para('<b>File ▸ Import</b> and <b>Export</b> read and write the correspondences, rules or '
         'exceptions of the proto-language whose tab is shown, as CSV files: tab-separated '
         'when exported, and tab-, comma- or semicolon-separated when imported, so a file '
         'saved from a spreadsheet can be imported (save it as UTF-8: in Excel, '
         '<i>CSV UTF-8</i>). Importing replaces the rows of that table only.'),
    Heading('Comparing tables'),
    Para('<b>View ▸ Compare Tables…</b> compares two tables of correspondences, as diff '
         'compares files: this project’s (as you have edited them), any table of a project in '
         'the project list (DEMO93’s with TGTM’s, say), or a file (a '
         '<tt>.correspondences.xml</tt>, or a CSV).'),
    Bullets([
        'Rows are matched by their ID, and those left over by proto-form, context and slot; '
        'or, if you choose, by proto-form, context and slot and then by ID (as the web '
        'interface compares two versions of a table, so a row renumbered is the same row), or '
        'by those alone. Languages are matched by name, those of one table only at the end, '
        'marked ◀ or ▶.',
        'The other pages compare the rest of the tables as the web interface does: '
        '<b>Rules</b>, <b>Exceptions</b>, <b>Sound Classes</b> and <b>Syllable Canon</b> (a '
        'CSV has none of them); a tab says what differs on its page (≠ changed, ◀ ▶ only in '
        'one table).',
        'A changed cell shows the left value, an arrow and the right one: the letters only '
        'the left has in red, those only the right has in green. Comma-separated items count '
        'apart (a cell’s values, each side of a context, a slot, a rule’s outcome and '
        'languages, a sound class), and a changed item is marked character by character.',
        '<b>Only differences</b> and a language narrow it down, a double-click shows a '
        'correspondence of this project’s table, and <b>Export as CSV…</b> writes the '
        'correspondences out.']),
]

CONTEXTS = [
    Para('A context says where a row applies: what must come before the segment, an '
         'underscore, and what must come after it, <tt><i>left</i>_<i>right</i></tt>. Either '
         'side may be empty, meaning anything; an empty context means anywhere.'),
    Notation([
        ('$_', 'word-initial: <tt>$</tt> marks the start of the word'),
        ('_#', 'word-final only: <tt>#</tt> marks the end of the word'),
        ('_V,#', 'before a vowel, or word-final'),
        ('V_V', 'between vowels (V a sound class)'),
        ('_i,e', 'before i or e: a side may list several items'),
        ('t,d,tʰ_', 'after t, d or tʰ'),
        ('$_#', 'the whole word'),
        ('_-', 'before a morph boundary'),
        ('k-_', 'after k and a morph boundary'),
        ('_-K', 'before a morph boundary and a member of K'),
        ('_=', 'before a clitic boundary')]),
    WORD_INITIAL,
    BETWEEN_VOWELS,
    WORD_FINAL,
    Heading('A ∅ needs a context'),
    Para('A ∅ takes no letters of the form, so nothing in the form stops it from being read '
         'again at the same place. Above, s1 is ∅ in it only at the end of a word, so it '
         '<i>ama</i> is *amas, once: nothing follows the end of a word. With s1’s context '
         'blank, it <i>ama</i> could be *amas, *amass, *amasss … with no end, since the canon '
         '<tt>(C*V)+C*</tt> lets consonants pile up.'),
    Para('So a ∅ row needs something that stops it repeating: a context (s1’s <tt>_#</tt>), '
         'a more specific row that blocks it (see <b>Pāṇini’s Principle</b>), or a canon that '
         'does not allow the repeat (<tt>(CV)+C?</tt> has no two consonants in a row). Two ∅ '
         'rows can also take turns: a ∅ *h and a ∅ *e with no contexts give *he, *hehe, … '
         'under any canon with CV syllables.'),
    Para('Before a run, RE looks for such rows in each language. <b>Batch All Upstream</b> '
         'shows them, each a link to its row, and asks whether to run anyway; REcli stops and '
         'names them (<i>Parsing it would never end: s1 *s is ∅ in it …</i>). If you run '
         'anyway and the chain really has no end, the run fails, naming the same rows.'),
    Heading('What a context matches'),
    Bullets([
        'An item is a proto-segment or the name of a sound class (defined under '
        '<b>Syllable Canon ▸ Sound Classes</b>), which stands for each of its members.',
        'Items are matched against the neighbouring proto-segments of the parse, not the '
        'daughter’s letters. With <b>Context match type</b> <tt>constituent</tt>, an item '
        'must be the whole neighbouring proto-segment; with <tt>glyphs</tt>, the proto-form '
        'before must end with it (or the one after must begin with it).',
        '<b>Word-final position:</b> a row whose right context is given but does not include '
        '<tt>#</tt> cannot end a word. Write <tt>_V,#</tt>, not <tt>_V</tt>, if it can.',
        'Segments listed as <b>Supra-segmentals</b> (stress, tone marks…) are looked past '
        'when the context after a segment is checked.',
        'A <tt>/</tt> is ignored, so <tt>/ V_V</tt> works too.',
        'Rules use the same notation, <tt>$</tt>, <tt>#</tt> and boundaries included.']),
    Heading('Boundaries'),
    Para('A form may mark <tt>-</tt> between morphs, <tt>=</tt> before a clitic and a space '
         'between words. Contexts look past a morph boundary, and <tt>$</tt> and <tt>#</tt> '
         'are the start and end of each word of a phrase. An item may name a boundary beside '
         'the segment: <tt>-</tt> alone is any morph boundary, <tt>-K</tt> after the '
         '<tt>_</tt> (or <tt>K-</tt> before it) a morph boundary with K beyond it, and '
         '<tt>=</tt> a clitic boundary (alone, in a row).'),
    MORPH_BOUNDARY,
    Bullets([
        'Where the form marks no morph boundary, a table with a Morphology lets the morph '
        'analysis supply one: the reconstruction is made only if one of its analyses has a '
        'morph boundary there (rus <tt>sʺjestʹ</tt> as *sŭ-jesti, by a row for rus ʺ with '
        '<tt>_-</tt>). Without a Morphology, only the boundaries the form marks count.',
        'A row whose context names a boundary does not block another by Pāṇini’s '
        'principle.']),
    Note('A right context without <tt>#</tt> keeps a row from ending a word: write '
         '<tt>_V,#</tt> if it may.'),
]

PANINI_PAGE = [
    Para('When two rows reconstruct the same proto-segment and one has the narrower context, '
         'it wins wherever both fit: the other row is not used there. This lets you write a '
         'general row and its exceptions without spelling out every context for the general '
         'one.'),
    Para('A context is narrower when it says more: any context against none, or a part of '
         'another (<tt>_i</tt> is narrower than <tt>_i,e</tt>; with <tt>V</tt> = a, e, i, o, '
         '<tt>_i,e</tt> is narrower than <tt>_V</tt>). It must be narrower on one side and '
         'the same on the other, or narrower on both. Rows for <tt>_i</tt> and <tt>_e</tt> do '
         'not block each other.'),
    PANINI,
    Para('It works the same with a left context (a row for <tt>V_</tt> blocks a context-free '
         'row after a vowel) and with both (<tt>V_V</tt> blocks it between vowels).'),
    Heading('At word boundaries too'),
    Para('A row for <tt>$_</tt> blocks a context-free row word-initially, and a row for '
         '<tt>_#</tt> blocks it word-finally. So at the end of a word <tt>_#</tt> beats '
         '<tt>_V,#</tt>, and after a vowel at the end of a word <tt>V_#</tt> beats a row with '
         'no context. (Contexts and Markers has an example: it <i>filo</i> is *filo by f1, '
         'not f2.)'),
    Heading('Only in its own slots'),
    Para('A row blocks another only where it could stand itself: in the slots (the '
         '<b>Slot</b> column) the two share. A row for *o before p in slot V, a vowel before '
         'a final, blocks a context-free *o of slots R, V where *o is a V before a final p, '
         'but not where it is an R, ending a syllable before an onset p. Rows with no slot in '
         'common do not block each other.'),
    SLOT_PANINI,
]

CANON_PAGE = [
    Notation([
        ('Syllable regex', 'a regular expression over the <b>Slot</b> letters of the '
                           'correspondences. A parse is kept only if its sequence of slots '
                           'matches it: <tt>(C*V)+C*</tt>, or for ROMANCE something like '
                           '<tt>((S?C?C)?j?(vC?))*…</tt>. A new project starts with the '
                           'placeholder <tt>(C*V)+C*</tt>.'),
        ('Sound Classes', 'names for sets of proto-segments, <tt>V</tt> = '
                          '<tt>a, e, i, o, u</tt>, to use in contexts.'),
        ('Supra-segmentals', 'marks such as stress <tt>ˈ</tt> or tones, comma-separated. A '
                             'combining mark can be written by its code point, '
                             '<tt>U+0303</tt>.'),
        ('Context match type', '<tt>constituent</tt> or <tt>glyphs</tt>; see <b>Contexts and '
                               'Markers</b>.')]),
    CANON,
]

RULES_PAGE = [
    Para('Rules undo sound changes that happened in some daughters only, before their forms '
         'are compared.'),
    Notation([
        ('Outcome', 'what the language has now. Where a form has the outcome, it is read as '
                    'the input.'),
        ('Input', 'what it had before the change.'),
        ('Languages', 'the daughters the rule applies to (comma-separated).'),
        ('Stage', '1 or more: rules are undone from the highest stage down, so number the '
                  'most recent change highest. A blank stage is stage 1.'),
        ('Context', 'as for correspondences (<tt>$_</tt>, <tt>_#</tt>, sound classes…).')]),
    RULE,
    Heading('Good to know'),
    Bullets([
        'A rule’s context is matched against the form as the rule rebuilds it, so it uses the '
        'form’s own characters (a tone as it is written, <tt>⁴</tt>, not a proto-tone of the '
        'table). Each comma-separated item is a sound class or characters, not both: '
        '<tt>P</tt> or <tt>ba</tt>, but not <tt>Pa</tt>; either may follow a boundary '
        '(<tt>_-P</tt>, <tt>_-ba</tt>: see Contexts and Markers).',
        'A morph boundary the rule needs and the form does not mark is put in the form it '
        'rebuilds, for the Morphology to find (rus <tt>z</tt> → <tt>s</tt> / '
        '<tt>_-p,-t,-k,…</tt> reads <tt>raspevátʹ</tt> as <tt>raz-pevátʹ</tt>).',
        'A segment that was <b>lost</b>: write its Outcome as <tt>∅</tt> (or leave it blank). '
        '<tt>r</tt> → <tt>∅</tt> / <tt>b_aẽ</tt> puts the r back between b and aẽ. Likewise '
        'an Input of <tt>∅</tt> takes out a segment that was added.',
        'With a fuzzy file, each form is tried both as it is and as fuzzied (whichever parses '
        'is kept), and the rules apply to both, so a context written for the form as it is in '
        'the lexicon works.',
        'The Sets pane shows each stage of such a form (lines starting with <tt>&gt;</tt>), '
        'with the rules applied.',
        '<b>Add</b> (Ctrl-N), <b>Duplicate Row</b> (Ctrl-D) and <b>Delete</b> edit the rules, '
        'as in the table of correspondences.']),
]

EXCEPTIONS_PAGE = [
    Para('An exception has a form parsed as if it were another one: the <b>Alternative</b>, '
         'which you write the way the table expects. Use it for irregular forms, loans and the '
         'like.'),
    Notation([
        ('Language, Form, Gloss', 'the lexicon entry.'),
        ('Alternative', 'the form as the table would have it.'),
        ('Notes', 'why.')]),
    EXCEPTION,
    Bullets([
        'To make one, right-click a form in any pane (lexicons, sets, isolates, failed '
        'parses…) and choose <b>Make new/find existing exception</b>, or select it and press '
        'Ctrl-E (⌘E on a Mac). This opens the exception, ready for its Alternative.',
        'A form parsed through its exception reads <tt>!! <i>form</i> (expected '
        '‡<i>alternative</i>)</tt> in the Sets pane, and is marked <tt>‡</tt> in Isolates and '
        'Failed Parses.']),
]

MORPHOLOGY_PAGE = [
    Para('A table may have a morphology (below the Exceptions): the morphs of the '
         'proto-language and the order they come in. Words are still reconstructed whole; '
         'each reconstruction is then analysed into morphs, and the run also makes sets of '
         'the reconstructions that share a stem or a root, its <b>families</b> (see '
         'Families). A prototype: see <tt>doc/morphology.org</tt>.'),
    Heading('The slot canon'),
    Para('The slots, a row each, in the order they come (drag a row to move it). A row says '
         'how often the slot <b>Occurs</b>, which levels keep it, and its <b>Form</b>: click '
         'a slot’s Form to change it. Below the slots is the <b>Canon</b> made from them.'),
    Notation([
        ('PFX? ROOT SFX* END?', 'a canon: <tt>?</tt> optional, <tt>*</tt> any number, '
                                '<tt>+</tt> one or more, nothing once'),
        ('(PFX ROOT | ROOT) END?', 'a canon with groups or alternatives, kept as the table '
                                   'has it: the rows list its slots, and how often each '
                                   'occurs is the pattern’s'),
    ]),
    Heading('√ ROOT and its shape'),
    Para('<b>√ ROOT</b> is what is left once the other slots are filled. Every morphology '
         'has it: it occurs once, every level keeps it, and it is not renamed or removed. A '
         'new morphology starts with it; ROOT alone, with no morphs, is no morphology.'),
    Para('ROOT’s Form is its <b>shape</b>: a pattern its correspondences’ syllable types must '
         'make, written as the syllable canon is, in the letters of the <b>Syllable</b> '
         'column. It keeps a short morph, matched wherever a form has it, from leaving a root '
         'of one consonant. With no shape a root is one segment or more.'),
    Notation([
        ('..+', 'two segments or more'),
        ('.*V.*', 'a vowel'),
        ('C+[VYy][CVYy]*|[VYy]C[CVYy]*', 'SLAVIC’s: a vowel or yer, and a consonant. A '
                                         'proto-segment with rows of two types (ŭ: Y and '
                                         'y) meets it with either'),
    ]),
    ROOT_SHAPE,
    Heading('How bound a slot is'),
    Para('Another slot’s Form says where its morphs may stand: one or more of'),
    Notation([
        ('affix', 'inside their word, as every slot’s may unless it says otherwise (shown '
                  'greyed)'),
        ('clitic', 'beyond a <tt>=</tt>: <tt>bati=se</tt>'),
        ('word', 'beyond a space: <tt>bati se</tt>'),
    ]),
    Para('A word beyond a <tt>=</tt> or a space that such morphs fill wholly leans on the word '
         'before it, or on the one after if the canon puts its slot before ROOT, and has no '
         'root of its own. The degrees say how the languages write a morph, not what a '
         'grammar calls it: bcs se is a clitic, but bcs writes it after a space, so SLAVIC’s '
         'REFL is <tt>affix · word</tt>, and bcs <tt>bojati se</tt> is in the stem family '
         '*boj-a- with rus <tt>bojátʹsja</tt>.'),
    BOUND,
    Heading('Levels'),
    Para('<b>Word</b> keeps every slot; a column of boxes for each level above it (by default '
         '<b>Stem</b> and <b>Root</b>) says which it keeps. A level keeps no slot the level '
         'below it drops. <b>Add level</b> adds one above the others; click a level’s header '
         'to rename or remove it.'),
    Para('The table file keeps the slots in its <tt>&lt;morphology&gt;</tt> section, SLAVIC’s '
         'as'),
    Pre('<morphology>\n'
        '  <canon value="PFX? ROOT SFX* THM? END? REFL?">\n'
        '    <slot name="ROOT" shape="C+[VYy][CVYy]*|[VYy]C[CVYy]*"/>\n'
        '    <slot name="END" kind="inflection"/>\n'
        '    <slot name="REFL" kind="inflection" bound="affix word"/>\n'
        '  </canon>\n'
        '  <morph id="INF" slot="END" function="infinitive"><proto>ti</proto></morph>\n'
        '  …\n'
        '</morphology>'),
    Heading('Morphs'),
    Para('A morph has an <b>ID</b>, the <b>Slot</b> it goes in (one of the slots; renaming a '
         'slot renames it), its <b>Function</b>, its proto-form (<b>*</b>), and whether it is '
         '<b>Opaque</b>. A reconstruction is analysed into the listed morphs whose proto-forms '
         'it has where the canon allows them, and one ROOT. Every analysis that fits is kept. '
         'Disabled morphs are saved, not used. The morphology is saved with the table, as its '
         '<tt>&lt;morphology&gt;</tt> section.'),
    Heading('Listed reflexes'),
    Para('A language column lists a morph’s reflexes where they are not regular '
         '(comma-separated: cz <tt>ý</tt>, rus <tt>yj, ij</tt>). They are matched whole, as '
         'one correspondence whose proto-form is the morph’s, wherever the canon can place '
         'the morph (a prefix at the start, a suffix inside a word or at its end, an ending at '
         'the end only), and a reconstruction’s IDs show it as the morph (click it for the '
         'morph’s row). A language left blank has the regular reflexes: it parses the morph '
         'by the correspondences, and that parse is the morph too, where the canon can place '
         'it, so it is in one set with the listed reflexes.'),
    LISTED,
    Para('The correspondences beside a listed morph see the proto-segment at its edge, as '
         'sound change sees through a morph boundary (*dobr-ŭjĭ: the r before a back '
         'vowel).'),
    Heading('A morph that is lost'),
    Para('Where a language has lost a morph, look at the same sounds outside the morph.'),
    Bullets([
        'Lost there too: it is sound change, a row of the table. Spanish <i>dormir</i> lost '
        'the -e of *dormire just as <i>mar</i> ‘sea’ lost the -e of *mare, so es is ∅ for *e '
        'after r at the end of a word, and INF’s es column stays blank.',
        'Kept there: the morph was lost as a morph. Romanian <i>dormi</i> lost the -re of '
        '*dormire, yet <i>mare</i> ‘sea’ keeps it, so INF lists <tt>∅</tt> for ro. A prefix '
        'or a suffix is listed as ∅ the same way.',
        'Lost in a word or a few: list nothing. Czech <i>několik</i> lost the -o of *nekoliko, '
        'which other Czech words keep. It is in no set with them, but it is in their stem '
        'family.']),
    LOST_MORPH,
    Para('A listed ∅ gives every word of the language a second reading with the morph '
         'hidden: ro <i>mare</i> is also *mare-re. That reading joins a set only where '
         'another language has the morph, as it <i>dormire</i> does for ro <i>dormi</i>, but '
         'each listed ∅ makes the run do more work.'),
    Heading('Allomorphs'),
    Para('An allomorph is a row of its own with the <b>same ID</b> as the morph, in the same '
         'slot with the same function: INF *ti and INF *tʹi (the infinitive of velar stems, '
         '*tek-ti &gt; *tetʹi) are one morph, INF. Its gloss is the function, and the '
         'reconstruction says which allomorph a word has.'),
    ALLOMORPH,
    Para('The stem decides which allomorph it takes, so a family never holds two (Help ▸ '
         'Families). Variants that any stem may take are not allomorphs in this sense: give '
         'each an ID of its own and the same function, and they block nothing.'),
    Heading('Opaque morphs'),
    Para('Tick <b>Opaque</b> for the correspondences beside a listed morph to see only its '
         'whole proto-form, which a context naming a class of segments never matches, as when '
         'analogy levelled the stem before it.'),
    OPAQUE,
    Heading('Innovations'),
    Para('A morph with no proto-form is an <b>innovation</b>, an affix only the languages that '
         'list reflexes for it have (rus <tt>ušk</tt>, as in mátuška). It is read where they '
         'have them and the canon can place it, and adds nothing to the proto-form, which '
         'writes it as its ID in ‹ ›. The syllable canon does not see it, and its neighbours’ '
         'contexts see no segment, only the morph boundaries at its edges. A word with one is '
         'in a set only with words that share it, and in the families of the levels that drop '
         'its slot.'),
    INNOVATION,
    Heading('Boundaries the forms mark'),
    Para('A form may mark its morph boundaries with <tt>-</tt> (<tt>krát-k-ý</tt>): an '
         'analysis must then have a boundary there.'),
    MARKED,
]

FAMILIES_PAGE = [
    Para('When a table has a morphology, a run also makes the <b>families</b> above the word: '
         'the reconstructions alike at a level, once the slots the level sets aside are '
         'dropped. A <b>stem family</b> holds the sets alike but for their endings (*kortŭk-: '
         '*kortŭk-ŭ, *kortŭk-ŭjĭ); a <b>root family</b> holds the stem families alike but for '
         'their prefixes, suffixes and themes (√stop: *stop-, *stop-adl-), written as its root '
         'after a √ (where *-stop- would read as an infix). A root that is one stem holds that '
         'stem’s sets.'),
    FAMILIES,
    Heading('Allomorphs'),
    Para('A stem takes one allomorph of its ending (rows with one ID: Help ▸ Morphology), so '
         'a stem family never holds two: *te-tʹi ‘flow’ and *te-ti ‘cut’ are two stems, '
         '<tt>*te- (INF *tʹi)</tt> and <tt>*te- (INF *ti)</tt>, and a form with neither '
         'allomorph may be in both. In the same way a root takes one allomorph of its prefixes '
         'and suffixes. A root family may hold stems with different endings, since each stem '
         'chooses its own. A key whose sets could have either allomorph is one family, shown '
         'without one.'),
    ALLOMORPH_FAMILIES,
    Heading('Compounds'),
    Para('A compound, a lexeme of words apart each with its root (HALE73 ³pali ⁴pjoba '
         '‘stamp’, of ‘foot’ and ‘fall’), is in the root family of each of its roots, as STEDT '
         'lists a compound under each etymon. Where more than one language has it, it has a '
         'family of its own, held in each of its roots’ families and shown there with a √ '
         'before each root (<tt>√ᴬbalje √ᴮbjaː</tt>), among the sets by its key; a compound of '
         'one language is a reflex the root families join. A word that one reading of an '
         'entry has as a particle is no root’s in another: bcs bojati se, *boj-a-ti sę, is in '
         'no √se as *boj-a-ti se. Right-click a compound for the families of its roots; in the '
         'Etymological Dictionary it is a subhead in the entry of each.'),
    Heading('What a family shows'),
    Bullets([
        'Its key, and its meaning: its reflexes’ glosses, the commonest first (not its '
        'MEL’s, which a broad MEL fills with glosses no reflex has). “Meanings differ” marks words that only look alike: a stem family '
        'whose sets, and reflexes in no set, fall into groups that share no gloss (*my-: '
        '*my ‘we’, *myti ‘to wash’), and a root family (or one holding compounds, whose '
        'meanings are their own) no two of whose reflexes share one. '
        'Glosses are compared by their senses: split at commas, a remark in parentheses '
        'aside (‘long (time)’ is ‘long’).',
        'Its stem families, or its sets, each set as its analysis into morphs '
        '(<tt>*kortŭk-ŭjĭ</tt>) with the functions of its listed morphs, and its meaning where '
        'it is not the family’s. A set of several reconstructions holds them, each by its own '
        'analysis where that puts it in the family.',
        'In a root family, each stem family and its sets are shown by the analysis that puts '
        'them in the root: SLAVIC’s oko is the stem <tt>*ok-</tt>, <tt>*ok-o</tt> in '
        '<tt>√ok</tt>, and <tt>*o-ko</tt>, with a prefix o-, in <tt>√ko</tt>.',
        'A reflex the family has that nothing it holds has, under the reconstruction it joins '
        'by, with that reconstruction’s analysis, as a set’s reflexes do.',
        'Families are in the order of their letters, hyphens and diacritics aside.',
        'Which of a key’s, or a set’s, reconstructions comes first is arbitrary: the first is '
        'shown, and the others unfold behind it, each divided as the first is (*kĭrǫgl- '
        'beside *krǫgl-; the word undivided, *krǫglŭjĭ, is not another).']),
    Heading('In the Sets pane'),
    Bullets([
        'The button at the end of the bar (<b>Sets ▾</b>) shows a level’s families instead of '
        'the sets, each level saying what it sets aside.',
        'A family’s row gives its key and, after a ~, its other reconstructions, as a set’s '
        'row does (<tt>√ᴬalje ~ √ᴬaʰlje</tt>; a … where there are more).',
        '<b>Hide stem families that have only one set</b> (in the same popover, off at first; '
        'among roots, <b>Hide root families that have only one stem family</b>) leaves out a '
        'family that holds one thing and no reflex outside it, as it says no more than that.',
        '<b>Hide words found in only one language</b> (among roots, <b>Hide stems found in only '
        'one language</b>; in the same popover, off at first) leaves out the reflexes in no '
        'set that a family has: their exact word (or stem) reconstruction is only supported by '
        '1 language, but matches more when parsing the stem (or root). A family is then '
        'judged without them: on SLAVIC, 51 of the 374 root families are left out.',
        'Untick <b>Show stem families inside root families</b> for a root family to hold its '
        'sets as a stem family does, without the stem families between.',
        'Double-click a family to read its entry in the Etymological Dictionary. Right-click a '
        'family for its entry and the families above or below it, a set for the families it '
        'is in (and, among families, the set among the Sets).']),
    Heading('In the Etymological Dictionary'),
    Para('<b>View ▸ Etymological Dictionary…</b> has the families too (<b>Roots</b> | '
         '<b>Stems</b> | <b>Words</b>). A family’s entry gives its key and meaning, then its '
         'sets, each by its analysis, the functions of its morphs and its reflexes (a reflex’s '
         'gloss only where it is not the entry’s meaning); a root’s entry holds its stem '
         'families, each with its sets. A reflex in none of a family’s sets has a line as a set '
         'does, under the reconstruction it joins by (not a link: it is no set). A <b>…</b> '
         'unfolds a key’s other reconstructions (<b>«</b> folds them again), each a link as the '
         'first is. Tick '
         '<b>Counts</b> for how many reflexes each entry has, in how many languages. '
         '<b>Hide ▾</b> leaves out families of one thing, and reflexes found in only one '
         'language, as in the Sets pane.'),
    Heading('Elsewhere'),
    Bullets([
        'Every run’s sets XML has them, in a <tt>&lt;families&gt;</tt> section after '
        '<tt>&lt;sets&gt;</tt>, and REcli writes those that group or join to '
        '<tt>PROJECT.<i>run</i>.families.txt</tt>.',
        'The web interface has a <b>Families</b> tab for such a run (Roots | Stems, a search, '
        'the same hiding, Counts), and its Browse tab shows the levels as views of a sets '
        'file.']),
]

LEXICONS_PAGE = [
    Bullets([
        'The lexicons pane has a tab per language. Double-click a form or gloss to edit it. '
        'Ctrl-N adds an entry, Ctrl-D duplicates the selected one.',
        'Click a column header to sort. Rows stay where they are while you edit them, and an '
        'entry you edit stays shown by the filter until you change it.',
        'Right-click a form for its actions; <b>Show sets containing this form</b> filters the '
        'Sets pane down to them.']),
    Heading('Finding'),
    Bullets([
        '<b>Ctrl-F</b> in the lexicons (or <b>Edit ▸ Find in Lexicons…</b>) opens a search bar '
        'above them: what you type filters every lexicon at once, by form, gloss or both, '
        'until you close it (Escape).',
        'It matches <b>whole words</b> (<i>go</i> finds “to go”, not “good”), or choose the '
        'whole form or gloss, or any part of a word.',
        '<b>All Languages</b> lists what is found in every lexicon at once; click an entry to '
        'see it in its lexicon, or right-click it for the form menu (Ctrl-E makes or finds its '
        'exception).',
        'Right-click a form and choose <b>Find this gloss in every lexicon</b> to list every '
        'form with its gloss, across the languages. To include synonyms, use <b>Show the MEL '
        'of this gloss</b>: the MEL window lists the forms of every gloss in that MEL.']),
    Heading('Editing'),
    Bullets([
        '<b>Edit ▸ Edit lexical data…</b> opens the lexicons in a window of their own, with '
        '<b>Add</b> (Ctrl-N) and <b>Delete</b>; Ctrl-D duplicates an entry. New entries get '
        'the next ID of the file when you save.',
        'The <b>ə</b> button at the right of the status bar (and in the lexicon editor) pops '
        'up phonetic characters (∅, ə, ŋ, ʃ, tone letters, combining marks…) and those of your '
        'project: click one to type it where the cursor is, in a cell you are editing, say.',
        'Saving after deleting entries asks first: remove them from the lexicon files, keep '
        'them in the files, or cancel.']),
]

MELS_PAGE = [
    Para('A MEL (in the project’s <tt>PROJECT.<i>name</i>.mel.xml</tt>) is a meaning: a list '
         'of glosses that count as the same. When a project is opened with a MEL, only forms '
         'whose glosses match the same MEL go into a set together. A gloss matches a MEL if, '
         'once normalized (asides in brackets, leading <i>to</i> and the like taken off, '
         'split at commas, …), it shares a word or phrase with one of the MEL’s glosses. '
         'Forms whose glosses match no MEL go into no set.'),
    MEL,
    Heading('The MEL window'),
    Para('<b>Edit ▸ MELs…</b> opens the MELs in a window of their own. For a project opened '
         'without a MEL, it offers to start a MEL file, <tt>PROJECT.<i>name</i>.mel.xml</tt>: '
         'with a MEL for each gloss of the lexicons, to drag the glosses that mean the same '
         'into one MEL, or with none. The project list offers it from then on.'),
    Bullets([
        'The MELs, each above its glosses, with the number of forms each matches. Type in '
        '<b>Filter</b> to find a MEL or a gloss.',
        'Select a MEL or a gloss to see the forms it matches; right-click a form there for the '
        'form menu.',
        '<b>Glosses in no MEL</b>: the glosses of the lexicons that no MEL matches, the '
        'commonest first. Their forms go into no set.',
        'Drag a gloss onto a MEL to move it there, onto <b>New MEL…</b> (or below the last '
        'MEL) to make a new MEL of it, or onto the glosses in no MEL to take it out of its '
        'MEL. Drag a gloss in no MEL onto a MEL to add it. Drag a MEL onto another to merge '
        'them. Dragging to the top or bottom edge of the list scrolls it.',
        'Right-click for the rest: add, rename and remove glosses, make and delete MELs. '
        'Delete removes the selected gloss or MEL; F2 renames the selected gloss.']),
    Para('Right-click a form anywhere for <b>Show the MEL of this gloss</b> and <b>New MEL of '
         'this gloss</b>. In the Sets pane, click a set’s MEL to see it in the MEL window.'),
    Heading('Saving'),
    Para('The next run uses the MELs as edited. <b>File ▸ Save Project</b> (or <b>Save '
         'Project</b> in the MEL window) writes them to the MEL file, which keeps its layout '
         'and the attributes of each gloss. If you deleted MELs, saving first asks whether to '
         'remove them from the file, as it does for deleted lexicon entries. (Glosses edited '
         'in the lexicons are matched again when the project is opened again.)'),
]

TREE_PAGE = [
    Para('By default one proto-language is reconstructed from all the lexicons with one '
         'table. To reconstruct in stages (as ROMANCE’s <b>tree</b> preset does: '
         'Proto-Ibero-Romance from Spanish and Portuguese, then Proto-Western-Romance from it '
         'and French, …), build the tree where the languages are listed, in the project list '
         'or the run setup popover (<b>Run ▸ Run Setup…</b>).'),
    Heading('Splitting off a subgroup'),
    Bullets([
        'Select languages and click <b>Split Off…</b> (the <b>New Proto-language</b> button, '
        'while languages are selected): they become a subgroup, a proto-language '
        'reconstructed from them in a stage before the one above it. Give it a name, and say '
        'what tables to make.',
        'By default, <b>copies</b> of the table above: one for the subgroup, and one for the '
        'stage above with a column for the subgroup that starts as its proto-forms (as if it '
        'kept them), so the subgroup’s sets reach the top at once; edit them where it differs. '
        'The table you had (<tt>standard</tt>, say) stays as it is. Splitting again inside a '
        'stage whose table is a copy already copies only for the new subgroup. Or keep the '
        'table above (saving gives it the subgroup’s column), or make no tables yet.',
        'Double-click a proto-language to rename it. With no language selected, <b>New '
        'Proto-language</b> makes an empty one under the proto-language selected: drag '
        'languages into it.',
        '<b>Remove Proto-language</b> on a subgroup split off in this session offers to undo '
        'the split: to delete the copies made for it and give the stage above its table back. '
        'Otherwise it gives its daughters to the one above it.',
        'Drag rows to move them, from one proto-language to another or beside a row.',
        'A language left unticked is not in the tree; tick it to put it under the top.']),
    Heading('Each stage’s table'),
    Bullets([
        'Each proto-language uses its own table, <tt>PROJECT.<i>name</i>.correspondences.xml'
        '</tt>, if the project has one; click it to choose another.',
        'A new proto-language with no table of its own has none yet (<i>no table</i>): choose '
        'one, or make one for it, with <b>Empty Table</b> or <b>Copy of…</b> beside the '
        'problem, or <b>New empty table</b> and <b>Copy of …</b> at the bottom of its menu of '
        'tables. The new table is named after it (<tt>ROMANCE.Proto1.correspondences.xml</tt>), '
        'with a column for each of its daughters.',
        'An empty table has no correspondences yet, and the syllable canon and sound classes '
        'of the table above it. A copy has everything the other table has, for its daughters; '
        'it notes what it was copied from, and says so here (<i>· copy of standard</i>) and in '
        '<b>Compare Tables</b>, which offers that table to compare it with. Renamed, a '
        'proto-language keeps a table made for it.',
        'A table has a column for each daughter of its proto-language: a language moved into '
        'a stage gets an empty one in that stage’s table, or, in a copy, the one the table it '
        'was copied from has; one read with another’s column (see Correspondences: '
        '<b>Dialects sharing a column</b>) reads that column of its stage’s table instead.',
        'A daughter that is a proto-language (a subgroup split off) starts with each '
        'correspondence’s proto-form, as if it kept the segments of the stage above, so its '
        'sets reach the top at once: edit it where it differs (ROMANCE’s PWR table has PIR '
        'ˈ or ∅ for *ˈ). Filled in so, the table is changed, to save; to leave a table such as '
        '<tt>standard</tt> as it is, give the stage above a copy of it.',
        'Removing a proto-language whose table was made for it in this session offers to '
        'delete the table too, if nothing else uses it (no other proto-language, preset, or '
        'the run of the project open).']),
    Heading('Saving the tree'),
    Para('<b>Save as Preset…</b> keeps the tree in the project, '
         '<tt>ROMANCE.tree.preset.toml</tt> say, each proto-language with its daughters:'),
    Pre('[tree]\n'
        'PIWR = ["PWR", "it", "scn"]\n'
        'PWR = ["PIR", "fr"]\n'
        'PIR = ["es", "pt", "oldpt"]'),
    Para('A <tt>[tables]</tt> table gives a proto-language another table than its own, '
         '<tt>PIR = "standard"</tt>. After a split, or with a table made in this session, '
         '<b>Save to</b> the preset you started from steps aside, so as not to turn it into '
         'the experiment: <b>Save as Preset…</b> starts with the subgroup’s name (give the '
         'preset’s own name to save over it).'),
]

RESULTS_PAGE = [
    Notation([
        ('Sets', 'each reconstruction with its supporting forms. Filter by an attested '
                 'language, form or gloss. In the IDs column, click a correspondence to jump '
                 'to its row. When a table has a morphology, the button at the end of the bar '
                 'shows its families instead (see Families). Right-click a form (here or in any '
                 'pane) and choose <b>Show all reconstructions of this form</b> to see every one '
                 'the tables as they are allow it, set or no set, as Isolates shows them; those '
                 'its fuzzied form adds are under a heading of their own.'),
        ('Log', 'what the run did.'),
        ('Isolates', 'forms that parsed but are in no set, with the reconstructions they '
                     'allow: the first 11 of each, then <i>Show 10 more</i>, which shows the '
                     'next ten when clicked (until the next run).'),
        ('Failed Parses', 'forms the table cannot parse at all. The segment where a form\'s '
                          'parse stopped is red, and what it did not reach is grey. Click a '
                          'form to see why: what the segment could have been and why each row '
                          'may not be it (click a row to show it), what was read before it, '
                          'and its syllables, when the canon is why.'),
        ('Table index', 'for each correspondence, rule, morph and exception, the sets that '
                        'use it (a morph: the sets that have it in one of their analyses; an '
                        'exception: the sets its form joins by its alternative); rows used by '
                        'none show what may be unneeded.')]),
    Heading('More views'),
    Bullets([
        '<b>Run ▸ Compare with Previous Run…</b> (or <b>View ▸ Show quick compare…</b>): '
        'sets lost and gained since the previous run.',
        '<b>View ▸ Show sets indexed by lexicons…</b>: each attested form with the sets it is '
        'in.',
        '<b>View ▸ Etymological Dictionary…</b>: the sets of the last run laid out as an '
        'etymological dictionary has them, to read rather than to work in (a set’s ids and MEL '
        'are in the Sets pane, a click away), with a list of them to the left and a search. A '
        'word’s entry (a set’s) gives its reconstruction and meaning, then its reflexes. '
        'Click a set to show it in the Sets pane; right-click a reflex for the form menu. In '
        'the Sets pane, a set’s <b>Read its dictionary entry</b> shows its entry here. With a '
        'morphology, it has the families too (see Families).']),
    Heading('Overlapping sets'),
    Para('<b>View ▸ Overlapping Sets…</b> shows the sets of the last run that share reflexes '
         '(a reflex is in several sets when their reconstructions or meanings differ), as the '
         'web interface’s Overlaps tab does. The <b>?</b> button sums up how to read the '
         'window.'),
    Bullets([
        'On the left, the reflexes in more than one set, or the clusters (chains of sets '
        'sharing reflexes), with a search and filters.',
        'On the right, the chosen cluster as a table: a column per set (its reconstruction and '
        'meaning: its reflexes’ glosses, the commonest first, not its MEL’s), a row per reflex grouped by language, ● where the reflex is in the set, on '
        'yellow when it is in more than one of the sets shown.',
        'Sets with the same reconstruction are told apart by the correspondence ids they '
        'differ in, in brackets, and sets with the same correspondences too (split by '
        'meaning) by a gloss of their reflexes that the other’s lack; a header’s tooltip lists '
        'each reconstruction with all its ids. Click a set’s header for its details and '
        '<b>Show in the Sets pane</b>.']),
    Heading('The Euler diagram'),
    Bullets([
        '<b>Euler</b> draws two to ten of those sets instead (tick them above the diagram; at '
        'first the chosen reflex’s sets): a circle per set and only the combinations of sets '
        'that have reflexes, with each region’s reflexes written in it (language and form, the '
        'chosen reflex in bold), as in Lowe and Mazaudon 1994 (figures 19–21).',
        'With <b>Glosses</b> ticked, a list beside the diagram gives their meanings, region by '
        'region (a row of squares shows the sets a region is in), as theirs does.',
        'Sets with the same reflexes share a circle, drawn with an outline each. A combination '
        'the circles cannot avoid is left blank; one they cannot make room for is listed under '
        'the diagram (with up to four sets, the Venn diagram is drawn instead). A region that '
        'has too many reflexes ends with “+N more”.',
        'The diagram is for finding what keeps sets apart: click a region (or ctrl-click '
        'sets’ names) to compare its sets, with why they are apart (“they would be one set if '
        'MELs m1 and m2 were one”), each reconstruction’s correspondence ids, those they '
        'differ in marked, and each MEL with the glosses they share in bold; ids, MELs and '
        'sets are links to the correspondence’s row, the MEL window and the Sets pane. '
        'Clicking a region’s row in the list does the same.',
        'Click a set’s name for a popover with the same links, <b>Show in the Sets pane</b> '
        'and <b>Compare with its overlaps</b>; hover a name for its ids and MEL, a word for '
        'its whole meaning and the sets it is in that are not drawn. The web interface’s '
        'Overlaps tab has the same diagram.']),
]

KEYS_PAGE = [
    Notation([
        ('Ctrl-S', 'Save Project'),
        ('Ctrl-E', 'make or find the exception for the selected form'),
        ('Ctrl-F', 'in the lexicons: filter them (Escape closes the search bar)'),
        ('Ctrl-N', 'in a table or lexicon: add a row'),
        ('Ctrl-D', 'in a table or lexicon: duplicate the selected row'),
        ('Ctrl-+, Ctrl--', 'zoom in, zoom out'),
        ('Ctrl-R', 'Batch All Upstream: run'),
        ('F1', 'this help'),
        ('Tab', 'in a table, move to the next cell while editing'),
        ('Escape', 'cancel editing a cell (clicking elsewhere keeps it)')]),
    Para('Typing in a list jumps to the first row containing what you type.'),
    Note('On a Mac, use ⌘ instead of Ctrl.'),
]

# (name, title in the sidebar, heading of the page, blocks); the names are
# what help buttons and menus open (gtk_common.help_button)
PAGES = [
    ('start', 'Getting Started', 'Getting started', START),
    ('correspondences', 'Correspondences', 'The table of correspondences', CORRESPONDENCES),
    ('contexts', 'Contexts and Markers', 'Contexts and markers', CONTEXTS),
    ('panini', 'Pāṇini’s Principle', 'Pāṇini’s principle', PANINI_PAGE),
    ('canon', 'Syllable Canon', 'Syllable canon', CANON_PAGE),
    ('rules', 'Rules', 'Rules', RULES_PAGE),
    ('exceptions', 'Exceptions', 'Exceptions', EXCEPTIONS_PAGE),
    ('morphology', 'Morphology', 'Morphology', MORPHOLOGY_PAGE),
    ('families', 'Families', 'Families', FAMILIES_PAGE),
    ('lexicons', 'Lexicons', 'Lexicons', LEXICONS_PAGE),
    ('mels', 'MELs', 'MELs', MELS_PAGE),
    ('tree', 'Reconstruction Trees', 'Reconstructing in stages', TREE_PAGE),
    ('results', 'Results', 'Results', RESULTS_PAGE),
    ('keys', 'Keyboard', 'Keyboard', KEYS_PAGE),
]
