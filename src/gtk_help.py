"""REgtk's help: Help > Reconstruction Engine Help (F1) opens a window with
a topic per page, and CONTEXT_TOOLTIP explains the notation of contexts on
the Context column of the correspondences and rules."""
import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk

CONTEXT_TOOLTIP = (
    '<b>left_right</b>: where this row applies (blank: anywhere)\n'
    '<tt>$_     word-initial\n'
    '_#     word-final only\n'
    '_V,#   before a vowel, or word-final\n'
    'V_     after a V (a sound class)\n'
    'V_V    between Vs\n'
    '_i,e   before i or e</tt>\n'
    'A right context without # keeps the row from ending a word.\n'
    'Help ▸ Contexts and Markers explains more.')

HELP_TOPICS = [
    ('start', 'Getting Started', """<big><b>Getting started</b></big>

A project is a folder holding one lexicon per language (<tt>PROJECT.<i>lang</i>.data.xml</tt>) and one or more tables of correspondences (<tt>PROJECT.<i>name</i>.correspondences.xml</tt>). <tt>projects.toml</tt> lists the projects.

• <b>File ▸ Open Project…</b> lists them. Choose, if you like, a <b>MEL</b> (a list of meanings grouping glosses: with one, only forms whose glosses share a meaning go into a set) and a <b>fuzzy</b> file. Below them is what the run reconstructs: a proto-language, with its table of correspondences (click the table to choose another), over the project’s languages. Untick a language to leave it out of the run, or click its lexicon to read another one of that language (a lexicon declares its language, <tt>&lt;lexicon dialecte="cz"&gt;</tt>, so <tt>cz.BIG.data.xml</tt> beside <tt>cz.data.xml</tt> is another lexicon of cz, and the tables serve it as they are). To reconstruct in stages, select languages and click <b>Split Off…</b>: they become a subgroup, with copies of the tables to edit (see Reconstruction Trees). The <b>?</b> beside <b>Save as Preset…</b> sums this up. The <b>Preset</b> menu above chooses a preset: a table or tree, languages and lexicons saved in the project, <tt>PROJECT.<i>name</i>.preset.toml</tt>, for anyone who has it (and for <tt>REcli -p <i>name</i></tt>); ROMANCE has <b>standard</b> (its standard table) and <b>tree</b> (in stages). With <b>None</b>, choose them yourself. Once you change what a preset shows it says <i>changed</i>: <b>Save to</b> the preset, <b>Save as Preset…</b> a new one, or just open the project as it is (after a split, <b>Save as Preset…</b> alone: see Reconstruction Trees). The project list remembers what you chose, the preset and your changes to it, for next time; that is yours, not the project’s (it is kept in <tt>re_settings.toml</tt>). In the window, the button beside <b>Batch All Upstream</b> names what the next run uses (<i>Preset: BIG · MEL: hand · Fuzzy: none</i>; the status bar names the table or tree); click it, or choose <b>Run ▸ Run Setup…</b>, to change any of it in the project open, and <b>Use These Settings</b>. A table stays as it is, edited or not, where a proto-language keeps it, and so does the lexicon of a language that stays, edits and all; if a table, lexicon or MEL file put away has changes not saved, you are asked first whether to save the project. The last run is kept, so the next one is compared with it (when both reconstruct the same proto-language at the top). <b>New Project…</b> there makes a project from your lexicon files or from entries you type. <b>Import Project…</b> adds a project folder you already have to the list (or every project in a folder of them, such as a repository of private projects); its files stay where they are.
• The window: the lexicons top left, with the syllable canon, correspondences, rules and exceptions below them; the cognate sets top right, with the log, isolates, failed parses and index below. The lexicons’ tabs, and the forms of each set, follow the order of the table’s language columns; a language’s forms in a set keep the order of its lexicon.
• <b>Batch All Upstream</b> (<b>Run ▸ Batch All Upstream</b>, Ctrl-R) reconstructs: every form of every lexicon is parsed into correspondences, and forms whose parses give the same proto-form make a set. While it runs, the button is greyed out; when it is done, the line beside it says when, how many sets it made, and how many sets were gained and lost since the previous run (click that to compare).
• Change the tables, run again, and compare: <b>Run ▸ Compare with Previous Run…</b> lists the sets lost and gained since the previous run (also after changing the languages, MEL or fuzzy file).
• <b>File ▸ Save Project</b> (Ctrl-S) writes the tables and lexicons back to the project. <b>Checkpoints</b> keep the whole state in one file, to go back to later (a checkpoint made by another version of the program cannot be loaded).
• The <b>?</b> button at the end of the run row (and at the top of the MEL, lexicon, Compare Tables and Overlapping Sets windows) sums up how to use the window, with a link to its topic here.
"""),
    ('correspondences', 'Correspondences', """<big><b>The table of correspondences</b></big>

Each row says how one proto-segment shows up in each daughter language.

• <b>ID</b> names the row. The IDs column of the Sets pane lists the rows a reconstruction used; click one to jump to its row.
• <b>Context</b> limits where the row applies (blank: anywhere). See <b>Contexts and Markers</b>.
• <b>Slot</b>: the syllable position(s) the segment fills, e.g. <tt>C</tt>, <tt>V</tt>, or several: <tt>O,G,v</tt>. The slots of a whole form must fit the syllable canon.
• <b>*</b>: the proto-segment.
• then one column per daughter: its reflex. Alternatives are comma-separated (<tt>d, ∅</tt>). <tt>∅</tt> means the language has nothing there: the segment was lost. A blank cell means the row does not apply in that language.

Several rows may share a proto-segment, in different contexts. Where two rows for the same proto-segment both fit, the one with the narrower context wins: see <b>Pāṇini’s Principle</b>.

<b>Add</b> (Ctrl-N), <b>Duplicate Row</b> (Ctrl-D: a copy with a new ID such as <tt>c12.1</tt>) and <b>Delete</b> edit the rows. <b>Disable Row</b> keeps a row in the file but leaves it out of runs (also in a row’s right-click menu). Click a column header to sort the rows by it (again: the other way); rows stay put while you edit them. With <b>View ▸ Colour Tables by Last Run</b> ticked (it is off at first), the table shows after a run what the cognate sets used, each comma-separated value of a cell apart (and on the ID, the whole row): on a red ground, used by no reflex in the sets; on a light red one, by a single reflex. <b>View ▸ Show Usage Counts</b> shows each value’s count after it. The sound classes show the same for each member: how often the rows for that proto-segment were used. What you type in a cell is kept when you click elsewhere; Escape cancels it.

<b>File ▸ Import</b> and <b>Export</b> read and write the correspondences, rules or exceptions of the proto-language whose tab is shown, as CSV files: tab-separated when exported, and tab-, comma- or semicolon-separated when imported, so a file saved from a spreadsheet can be imported (save it as UTF-8: in Excel, <i>CSV UTF-8</i>). Importing replaces the rows of that table only.

<b>View ▸ Compare Tables…</b> compares two tables of correspondences, as diff compares files: this project’s (as you have edited them), any table of a project in the project list (e.g. DEMO93’s with TGTM’s), or a file (a <tt>.correspondences.xml</tt>, or a CSV). Rows are matched by their ID, and those left over by proto-form, context and slot; or, if you choose, by proto-form, context and slot and then by ID (as the web interface compares two versions of a table, so a row renumbered is the same row), or by those alone. Languages are matched by name, those of one table only at the end, marked ◀ or ▶. The other pages compare the rest of the tables as the web interface does: <b>Rules</b>, <b>Exceptions</b>, <b>Sound Classes</b> and <b>Syllable Canon</b> (a CSV has none of them); a tab says what differs on its page (≠ changed, ◀ ▶ only in one table). A changed cell shows the left value, an arrow and the right one: the letters only the left has in red, those only the right has in green. Comma-separated items count apart (a cell’s values, each side of a context, a slot, a rule’s outcome and languages, a sound class), and a changed item is marked character by character. <b>Only differences</b> and a language narrow it down, a double-click shows a correspondence of this project’s table, and <b>Export as CSV…</b> writes the correspondences out.
"""),
    ('contexts', 'Contexts and Markers', """<big><b>Contexts and markers</b></big>

A context is written <tt><i>left</i>_<i>right</i></tt>: what must come before the segment, an underscore, and what must come after it. Either side may be empty, meaning anything; an empty context means anywhere.

<tt>$_        word-initial: $ marks the start of the word
_#        word-final only: # marks the end of the word
_V,#      before a vowel, or word-final
V_V       between vowels (V being a sound class)
_i,e      before i or e: a side may list several items
t,d,tʰ_   after t, d or tʰ
$_#       the whole word
_-        before a morph boundary
k-_       after k and a morph boundary
_-K       before a morph boundary and a member of K
_=        before a clitic boundary</tt>

• An item is a proto-segment or the name of a sound class (defined under <b>Syllable Canon ▸ Sound Classes</b>), which stands for each of its members.
• Items are matched against the neighbouring proto-segments of the parse, not the daughter’s letters. With <b>Context match type</b> <tt>constituent</tt>, an item must be the whole neighbouring proto-segment; with <tt>glyphs</tt>, the proto-form before must end with it (or the one after must begin with it).
• <b>Word-final position:</b> a row whose right context is given but does not include <tt>#</tt> cannot end a word. Write <tt>_V,#</tt>, not <tt>_V</tt>, if it can.
• Segments listed as <b>Supra-segmentals</b> (stress, tone marks…) are looked past when the context after a segment is checked.
• A <tt>/</tt> is ignored, so <tt>/ V_V</tt> works too.
• <b>Boundaries</b>: a form may mark <tt>-</tt> between morphs, <tt>=</tt> before a clitic and a space between words. Contexts look past a morph boundary, and <tt>$</tt> and <tt>#</tt> are the start and end of each word of a phrase. An item may name a boundary beside the segment: <tt>-</tt> alone is any morph boundary, <tt>-K</tt> after the <tt>_</tt> (or <tt>K-</tt> before it) a morph boundary with K beyond it, and <tt>=</tt> a clitic boundary (alone, in a row). Where the form marks no morph boundary, a table with a Morphology lets the morph analysis supply one: the reconstruction is made only if one of its analyses has a morph boundary there (rus <tt>sʺjestʹ</tt> as *sŭ-jesti, by a row for rus ʺ with <tt>_-</tt>). Without a Morphology, only the boundaries the form marks count. A row whose context names a boundary does not block another by Pāṇini’s principle.
• Rules use the same notation, <tt>$</tt>, <tt>#</tt> and boundaries included.
"""),
    ('panini', 'Pāṇini’s Principle', """<big><b>Pāṇini’s principle</b></big>

When two rows reconstruct the same proto-segment and one has the narrower context, it wins wherever both fit: the other row is not used there. This lets you write a general row and its exceptions without spelling out every context for the general one.

A context is narrower when it says more: any context against none, or a part of another (<tt>_i</tt> is narrower than <tt>_i,e</tt>; with <tt>V</tt> = a, e, i, o, <tt>_i,e</tt> is narrower than <tt>_V</tt>). It must be narrower on one side and the same on the other, or narrower on both. Rows for <tt>_i</tt> and <tt>_e</tt> do not block each other.

<b>Example</b>: *k became tʃ before front vowels, as in Italian.

<tt>ID   Context   Slot   *   it
k1             C      k   k
k2   _i,e      C      k   tʃ</tt>

• <b>tʃena</b> reconstructs as *kena, with k2.
• <b>kana</b> reconstructs as *kana, with k1: before a only k1 fits.
• <b>kena</b> does not parse: before e both rows fit, k2 is the narrower, so k1 is blocked there, and by k2 *ke should be tʃe. (Without the principle, kena would parse as *kena with k1, although the table says *k became tʃ before e.) Give such a form an exception, or a row of its own.

It works the same with a left context (a row for <tt>V_</tt> blocks a context-free row after a vowel) and with both (<tt>V_V</tt> blocks it between vowels).

<b>At word boundaries too</b>: a row for <tt>$_</tt> blocks a context-free row word-initially, and a row for <tt>_#</tt> blocks it word-finally. So at the end of a word <tt>_#</tt> beats <tt>_V,#</tt>, and after a vowel at the end of a word <tt>V_#</tt> beats a row with no context.
"""),
    ('canon', 'Syllable Canon', """<big><b>Syllable canon</b></big>

• <b>Syllable regex</b>: a regular expression over the <b>Slot</b> letters of the correspondences. A parse is kept only if its sequence of slots matches it, e.g. <tt>(C*V)+C*</tt>, or for ROMANCE something like <tt>((S?C?C)?j?(vC?))*…</tt>. A new project starts with the placeholder <tt>(C*V)+C*</tt>.
• <b>Sound Classes</b>: names for sets of proto-segments, e.g. <tt>V</tt> = <tt>a, e, i, o, u</tt>, to use in contexts.
• <b>Supra-segmentals</b>: marks such as stress <tt>ˈ</tt> or tones, comma-separated. A combining mark can be written by its code point, <tt>U+0303</tt>.
• <b>Context match type</b>: <tt>constituent</tt> or <tt>glyphs</tt>; see <b>Contexts and Markers</b>.
"""),
    ('rules', 'Rules', """<big><b>Rules</b></big>

Rules undo sound changes that happened in some daughters only, before their forms are compared.

• <b>Outcome</b>: what the language has now; <b>Input</b>: what it had before the change. Where a form has the outcome, it is read as the input.
• <b>Languages</b>: the daughters the rule applies to (comma-separated).
• <b>Stage</b> (1 or more): rules are undone from the highest stage down, so number the most recent change highest. A blank stage is stage 1.
• <b>Context</b>, as for correspondences (<tt>$_</tt>, <tt>_#</tt>, sound classes…). It is matched against the form as the rule rebuilds it, so it uses the form’s own characters (a tone as it is written, e.g. <tt>⁴</tt>, not a proto-tone of the table). Each comma-separated item is a sound class or characters, not both: <tt>P</tt> or <tt>ba</tt>, but not <tt>Pa</tt>; either may follow a boundary (<tt>_-P</tt>, <tt>_-ba</tt>: see Contexts and Markers). A morph boundary the rule needs and the form does not mark is put in the form it rebuilds, for the Morphology to find (rus <tt>z</tt> → <tt>s</tt> / <tt>_-p,-t,-k,…</tt> reads <tt>raspevátʹ</tt> as <tt>raz-pevátʹ</tt>).
• A segment that was <b>lost</b>: write its Outcome as <tt>∅</tt> (or leave it blank). <tt>r</tt> → <tt>∅</tt> / <tt>b_aẽ</tt> puts the r back between b and aẽ. Likewise an Input of <tt>∅</tt> takes out a segment that was added.
• With a fuzzy file, each form is tried both as it is and as fuzzied (whichever parses is kept), and the rules apply to both, so a context written for the form as it is in the lexicon works.

The Sets pane shows each stage of such a form (lines starting with <tt>&gt;</tt>), with the rules applied.

<b>Add</b> (Ctrl-N), <b>Duplicate Row</b> (Ctrl-D) and <b>Delete</b> edit the rules, as in the table of correspondences.
"""),
    ('exceptions', 'Exceptions', """<big><b>Exceptions</b></big>

An exception has a form parsed as if it were another one: the <b>Alternative</b>, which you write the way the table expects. Use it for irregular forms, loans and the like.

• <b>Language</b>, <b>Form</b>, <b>Gloss</b>: the lexicon entry. <b>Notes</b>: why.
• To make one, right-click a form in any pane (lexicons, sets, isolates, failed parses…) and choose <b>Make new/find existing exception</b>, or select it and press Ctrl-E (⌘E on a Mac). This opens the exception, ready for its Alternative.
• A form parsed through its exception reads <tt>!! <i>form</i> (expected ‡<i>alternative</i>)</tt> in the Sets pane, and is marked <tt>‡</tt> in Isolates and Failed Parses.
"""),
    ('morphology', 'Morphology', """<big><b>Morphology</b></big>

A table may have a morphology (below the Exceptions): the morphs of the proto-language and the order they come in. Words are still reconstructed whole; each reconstruction is then analysed into morphs, and the run also makes sets of the reconstructions that share a stem or a root, its <b>families</b> (see Results: the button at the end of the Sets pane’s bar, and <b>View ▸ Etymological Dictionary…</b>). A prototype: see <tt>doc/morphology.org</tt>.

• <b>Slot Canon</b>: the slots, a row each, in the order they come (drag a row to move it): how often each <b>Occurs</b> (once, optional, any number, one or more), which levels keep it (<b>Word</b> keeps them all; a column of boxes for each level above it, by default <b>Stem</b> and <b>Root</b>), and the <b>Fewest segments</b> of <tt>ROOT</tt>, which keeps a root from being a single segment. <tt>ROOT</tt> is what is left once the other slots are filled, and every level keeps it. A level keeps no slot the level below it drops. <b>Add level</b> adds one above the others; click a level’s header to rename or remove it. With no slots the table has no morphology.
• Below the slots, the <b>Canon</b> made from them (<tt>PFX? ROOT SFX* THM? END?</tt>). A table whose canon is a pattern, with groups or alternatives (<tt>(PFX ROOT | ROOT) END?</tt>), keeps it as it is: the slots are its slots, and how often each occurs is the pattern’s.
• <b>Morphs</b>: <b>ID</b>, the <b>Slot</b> it goes in (one of the slots; renaming a slot renames it), its <b>Function</b>, its proto-form (<b>*</b>), and whether it is <b>Opaque</b>. A reconstruction is analysed into the listed morphs whose proto-forms it has where the canon allows them, and one ROOT. Every analysis that fits is kept. A language column lists a morph’s reflexes where they are not regular (comma-separated, cz <tt>ý</tt>, rus <tt>yj, ij</tt>): they are matched whole, as one correspondence whose proto-form is the morph’s, wherever the canon can place the morph (a prefix at the start, a suffix inside a word or at its end, an ending at the end only), and a reconstruction’s IDs show it as the morph (click it for the morph’s row). The correspondences beside it see the proto-segment at its edge, as sound change sees through a morph boundary (*dobr-ŭjĭ: the r before a back vowel); tick <b>Opaque</b> for them to see only its whole proto-form, which a context naming a class of segments never matches, as when analogy levelled the stem before it. A language left blank has the regular reflexes: it parses the morph by the correspondences, and that parse is the morph too, where the canon can place it, so it is in one set with the listed reflexes (bcs <tt>dati</tt>, cz <tt>dáti</tt> with pl <tt>dać</tt>, rus <tt>datʹ</tt> under *da-ti, where INF lists only pl <tt>ć</tt> and rus <tt>tʹ</tt>). An allomorph is a row of its own, in the same slot with the same function, and an ID of its own (INF.1, *tʹi, beside INF, *ti): a reconstruction’s IDs say which it has, and its gloss is the function. A morph with no proto-form is an <b>innovation</b>, an affix only the languages that list reflexes for it have (rus <tt>ušk</tt>, as in mátuška): it is read where they have them and the canon can place it, adds nothing to the proto-form, which writes it as its ID in ‹ › (*mat‹USK›a), is not seen by the syllable canon, and shows its neighbours’ contexts no segment, only the morph boundaries at its edges. A word with one is in a set only with words that share it, and in the families of the levels that drop its slot (√mat).
• A form may mark its morph boundaries with <tt>-</tt> (<tt>krát-k-ý</tt>): an analysis must then have a boundary there.
• Disabled morphs are saved, not used. The morphology is saved with the table, as its <tt>&lt;morphology&gt;</tt> section.
"""),
    ('lexicons', 'Lexicons', """<big><b>Lexicons</b></big>

• The lexicons pane has a tab per language. Double-click a form or gloss to edit it. Ctrl-N adds an entry, Ctrl-D duplicates the selected one.
• <b>Ctrl-F</b> in the lexicons (or <b>Edit ▸ Find in Lexicons…</b>) opens a search bar above them: what you type filters every lexicon at once, by form, gloss or both, until you close it (Escape). It matches <b>whole words</b> (<i>go</i> finds “to go”, not “good”), or choose the whole form or gloss, or any part of a word. <b>All Languages</b> lists what is found in every lexicon at once; click an entry to see it in its lexicon, or right-click it for the form menu (Ctrl-E makes or finds its exception). Right-click a form and choose <b>Find this gloss in every lexicon</b> to list every form with its gloss, across the languages. (To include synonyms, use <b>Show the MEL of this gloss</b>: the MEL window lists the forms of every gloss in that MEL.)
• Click a column header to sort. Rows stay where they are while you edit them, and an entry you edit stays shown by the filter until you change it.
• <b>Edit ▸ Edit lexical data…</b> opens the lexicons in a window of their own, with <b>Add</b> (Ctrl-N) and <b>Delete</b>; Ctrl-D duplicates an entry. New entries get the next ID of the file when you save.
• The <b>ə</b> button at the right of the status bar (and in the lexicon editor) pops up phonetic characters (∅, ə, ŋ, ʃ, tone letters, combining marks…) and those of your project: click one to type it where the cursor is, e.g. in a cell you are editing.
• Saving after deleting entries asks first: remove them from the lexicon files, keep them in the files, or cancel.
• Right-click a form for its actions; <b>Show sets containing this form</b> filters the Sets pane down to them.
"""),
    ('mels', 'MELs', """<big><b>MELs</b></big>

A MEL (in the project's <tt>PROJECT.<i>name</i>.mel.xml</tt>) is a meaning: a list of glosses that count as the same. When a project is opened with a MEL, only forms whose glosses match the same MEL go into a set together; a gloss matches a MEL if, once normalized (asides in brackets, leading <i>to</i> and the like taken off, split at commas, …), it shares a word or phrase with one of the MEL's glosses. Forms whose glosses match no MEL go into no set.

<b>Edit ▸ MELs…</b> opens the MELs in a window of their own. (For a project opened without a MEL, it offers to start a MEL file, <tt>PROJECT.<i>name</i>.mel.xml</tt>: with a MEL for each gloss of the lexicons, to drag the glosses that mean the same into one MEL, or with none. The project list offers it from then on.) In the window:
• The MELs, each above its glosses, with the number of forms each matches. Type in <b>Filter</b> to find a MEL or a gloss.
• Select a MEL or a gloss to see the forms it matches; right-click a form there for the form menu.
• <b>Glosses in no MEL</b>: the glosses of the lexicons that no MEL matches, the commonest first. Their forms go into no set.
• Drag a gloss onto a MEL to move it there, onto <b>New MEL…</b> (or below the last MEL) to make a new MEL of it, or onto the glosses in no MEL to take it out of its MEL. Drag a gloss in no MEL onto a MEL to add it. Drag a MEL onto another to merge them. Dragging to the top or bottom edge of the list scrolls it.
• Right-click for the rest: add, rename and remove glosses, make and delete MELs. Delete removes the selected gloss or MEL; F2 renames the selected gloss.

Right-click a form anywhere for <b>Show the MEL of this gloss</b> and <b>New MEL of this gloss</b>. In the Sets pane, click a set's MEL to see it in the MEL window.

The next run uses the MELs as edited. <b>File ▸ Save Project</b> (or <b>Save Project</b> in the MEL window) writes them to the MEL file, which keeps its layout and the attributes of each gloss. If you deleted MELs, saving first asks whether to remove them from the file, as it does for deleted lexicon entries. (Glosses edited in the lexicons are matched again when the project is opened again.)
"""),
    ('tree', 'Reconstruction Trees', """<big><b>Reconstructing in stages</b></big>

By default one proto-language is reconstructed from all the lexicons with one table. To reconstruct in stages (as ROMANCE’s <b>tree</b> preset does: Proto-Ibero-Romance from Spanish and Portuguese, then Proto-Western-Romance from it and French, …), build the tree where the languages are listed, in the project list or the run setup popover (<b>Run ▸ Run Setup…</b>):

• Select languages and click <b>Split Off…</b> (the <b>New Proto-language</b> button, while languages are selected): they become a subgroup, a proto-language reconstructed from them in a stage before the one above it. Give it a name, and say what tables to make. By default, <b>copies</b> of the table above: one for the subgroup, and one for the stage above with a column for the subgroup that starts as its proto-forms (as if it kept them), so the subgroup’s sets reach the top at once; edit them where it differs. The table you had (<tt>standard</tt>, say) stays as it is. Splitting again inside a stage whose table is a copy already copies only for the new subgroup. Or keep the table above (saving gives it the subgroup’s column), or make no tables yet. Double-click a proto-language to rename it. With no language selected, <b>New Proto-language</b> makes an empty one under the proto-language selected: drag languages into it.
• <b>Remove Proto-language</b> on a subgroup split off in this session offers to undo the split: to delete the copies made for it and give the stage above its table back.
• Drag rows to move them, from one proto-language to another or beside a row. <b>Remove Proto-language</b> gives its daughters to the one above it.
• Each proto-language uses its own table, <tt>PROJECT.<i>name</i>.correspondences.xml</tt>, if the project has one; click it to choose another. A new proto-language with no table of its own has none yet (<i>no table</i>): choose one, or make one for it, with <b>Empty Table</b> or <b>Copy of…</b> beside the problem, or <b>New empty table</b> and <b>Copy of …</b> at the bottom of its menu of tables. The new table is named after it (<tt>ROMANCE.Proto1.correspondences.xml</tt>), with a column for each of its daughters. An empty one has no correspondences yet, and the syllable canon and sound classes of the table above it. A copy has everything the other table has, for its daughters; it notes what it was copied from, and says so here (<i>· copy of standard</i>) and in <b>Compare Tables</b>, which offers that table to compare it with. Renamed, a proto-language keeps a table made for it.
• A table has a column for each daughter of its proto-language: a language moved into a stage gets an empty one in that stage’s table, or, in a copy, the one the table it was copied from has. A daughter that is a proto-language (a subgroup split off) starts with each correspondence’s proto-form, as if it kept the segments of the stage above, so its sets reach the top at once: edit it where it differs (ROMANCE’s PWR table has PIR ˈ or ∅ for *ˈ). Filled in so, the table is changed, to save; to leave a table such as <tt>standard</tt> as it is, give the stage above a copy of it.
• Removing a proto-language whose table was made for it in this session offers to delete the table too, if nothing else uses it (no other proto-language, preset, or the run of the project open).
• A language left unticked is not in the tree; tick it to put it under the top.

<b>Save as Preset…</b> keeps the tree in the project, e.g. <tt>ROMANCE.tree.preset.toml</tt>:
<tt>[tree]
PIWR = ["PWR", "it", "scn"]
PWR = ["PIR", "fr"]
PIR = ["es", "pt", "oldpt"]</tt>
(each proto-language with its daughters; a <tt>[tables]</tt> table gives a proto-language another table than its own, <tt>PIR = "standard"</tt>). After a split, or with a table made in this session, <b>Save to</b> the preset you started from steps aside, so as not to turn it into the experiment: <b>Save as Preset…</b> starts with the subgroup’s name (give the preset’s own name to save over it).
"""),
    ('results', 'Results', """<big><b>Results</b></big>

• <b>Sets</b>: each reconstruction with its supporting forms. Filter by an attested language, form or gloss. In the IDs column, click a correspondence to jump to its row. When a table has a morphology, the button at the end of the bar (<b>Sets ▾</b>) shows the run’s <b>families</b> instead, a level’s, each level saying what it sets aside: a <b>stem family</b> holds the sets alike but for their endings (*kortŭk-: *kortŭk-ŭ, *kortŭk-ŭjĭ), a <b>root family</b> the stem families alike but for their prefixes, suffixes and themes (√stop: *stop-, *stop-adl-), written as its root after a √ (√stop, where *-stop- would read as an infix); a root that is one stem holds that stem’s sets. Families are in the order of their letters, hyphens and diacritics aside. A family’s row gives its meaning (its MEL’s glosses, or else its reflexes’ glosses, the commonest first; “meanings differ” when no two reflexes share one, as words that only look alike do), and holds its stem families or its sets, each set as its analysis into morphs (<tt>*kortŭk-ŭjĭ</tt>) with the functions of its listed morphs, and its meaning where it is not the family’s; a set of several reconstructions holds them, each by its own analysis where that puts it in the family. A reflex the family has that nothing it holds has comes under the reconstruction it joins by, with that reconstruction’s analysis, as a set’s reflexes do. <b>Hide stem families that have only one set</b> (in the same popover, off at first; among roots, <b>Hide root families that have only one stem family</b>) leaves out a family that holds one thing and no reflex outside it, as it says no more than that. Untick <b>Show stem families inside root families</b> for a root family to hold its sets as a stem family does, without the stem families between. Double-click a family to read its entry in the Etymological Dictionary. Right-click a family for its entry and the families above or below it, a set for the families it is in (and, among families, the set among the Sets).
• <b>Log</b>: what the run did.
• <b>Isolates</b>: forms that parsed but are in no set, with the reconstructions they allow.
• <b>Failed Parses</b>: forms the table cannot parse at all.
• <b>Table index</b>: for each correspondence, rule, morph and exception, the sets that use it (a morph: the sets that have it in one of their analyses; an exception: the sets its form joins by its alternative); rows used by none show what may be unneeded.
• <b>Run ▸ Compare with Previous Run…</b>: sets lost and gained since the previous run.
• <b>View ▸ Etymological Dictionary…</b>: the sets of the last run laid out as an etymological dictionary has them, to read rather than to work in (a set’s ids and MEL are in the Sets pane, a click away), with a list of them to the left and a search; when a table has a morphology, its families too (<b>Roots</b> | <b>Stems</b> | <b>Words</b>). A word’s entry (a set’s) gives its reconstruction and meaning, then its reflexes; a family’s, its key and meaning, then its sets, each by its analysis, the functions of its morphs and its reflexes (a reflex’s gloss only where it is not the entry’s meaning); a root’s entry holds its stem families, each with its sets. A reflex in none of a family’s sets has a line as a set does, under the reconstruction it joins by (not a link: it is no set). Which of a key’s, or a set’s, reconstructions comes first is arbitrary: the first is shown, and a <b>…</b> that unfolds the others (<b>«</b> folds them again), each divided as the first is (*kĭrǫgl- beside *krǫgl-; the word undivided, *krǫglŭjĭ, is not another). Tick <b>Counts</b> for how many reflexes each entry has, in how many languages, beside its key. As in the Sets pane, <b>Hide stem families that have only one set</b> (among roots, <b>… only one stem family</b>) leaves those out. Click a set, or a family’s key, to show it in the Sets pane; right-click a reflex for the form menu. In the Sets pane, a set’s or a family’s <b>Read its dictionary entry</b> (or a family double-clicked) shows its entry here.
• <b>View ▸ Show sets indexed by lexicons…</b>: each attested form with the sets it is in.
• <b>View ▸ Overlapping Sets…</b>: the sets of the last run that share reflexes (a reflex is in several sets when their reconstructions or meanings differ), as the web interface’s Overlaps tab shows them. On the left, the reflexes in more than one set, or the clusters (chains of sets sharing reflexes), with a search and filters; on the right, the chosen cluster as a table: a column per set (its reconstruction and meaning), a row per reflex grouped by language, ● where the reflex is in the set, on yellow when it is in more than one of the sets shown. Sets with the same reconstruction are told apart by the correspondence ids they differ in, in brackets, and sets with the same correspondences too (split by meaning) by a gloss of their MEL that the other’s lacks; a header’s tooltip lists each reconstruction with all its ids. Click a set’s header for its details and <b>Show in the Sets pane</b>. <b>Euler</b> draws two to ten of those sets instead (tick them above the diagram; at first the chosen reflex’s sets), a circle per set and only the combinations of sets that have reflexes, with each region’s reflexes written in it (language and form, the chosen reflex in bold), as in Lowe and Mazaudon 1994 (figures 19–21); with <b>Glosses</b> ticked, a list beside the diagram gives their meanings, region by region (a row of squares shows the sets a region is in), as theirs does. Sets with the same reflexes share a circle, drawn with an outline each. A combination the circles cannot avoid is left blank; one they cannot make room for is listed under the diagram (with up to four sets, the Venn diagram is drawn instead). A region that has too many reflexes ends with “+N more”. The diagram is for finding what keeps sets apart: click a region (or ctrl-click sets’ names) to compare its sets, with why they are apart (“they would be one set if MELs m1 and m2 were one”), each reconstruction’s correspondence ids, those they differ in marked, and each MEL with the glosses they share in bold; ids, MELs and sets are links to the correspondence’s row, the MEL window and the Sets pane. Clicking a region’s row in the list does the same. Click a set’s name for a popover with the same links, <b>Show in the Sets pane</b> and <b>Compare with its overlaps</b>; hover a name for its ids and MEL, a word for its whole meaning and the sets it is in that are not drawn. The <b>?</b> button sums up how to read the window. The web interface’s Overlaps tab has the same diagram.
"""),
    ('keys', 'Keyboard', """<big><b>Keyboard</b></big>

<tt>Ctrl-S          Save Project
Ctrl-E          Make or find the exception for the selected form
Ctrl-F          In the lexicons: filter them (Escape closes the search bar)
Ctrl-N          In a table or lexicon: add a row
Ctrl-D          In a table or lexicon: duplicate the selected row
Ctrl-+, Ctrl--  Zoom in, zoom out
Ctrl-R          Batch All Upstream: run
F1              This help
Tab             In a table, move to the next cell while editing
Escape          Cancel editing a cell (clicking elsewhere keeps it)</tt>
Typing in a list jumps to the first row containing what you type.

On a Mac, use ⌘ instead of Ctrl.
"""),
]

class HelpWindow(Gtk.Window):
    """The help: a page per topic, chosen in a sidebar."""
    def __init__(self, parent):
        super().__init__(title='Reconstruction Engine Help', transient_for=parent)
        self.set_default_size(820, 600)
        self.stack = Gtk.Stack()
        for name, title, markup in HELP_TOPICS:
            label = Gtk.Label(xalign=0, yalign=0, margin=16)
            label.set_line_wrap(True)
            label.set_max_width_chars(80)
            label.set_selectable(True)
            label.set_markup(markup.strip())
            scroller = Gtk.ScrolledWindow()
            scroller.add(label)
            self.stack.add_titled(scroller, name, title)
        sidebar = Gtk.StackSidebar()
        sidebar.set_stack(self.stack)
        box = Gtk.Box()
        box.pack_start(sidebar, False, False, 0)
        box.pack_start(self.stack, True, True, 0)
        self.add(box)
        # closing hides it, so it opens again where it was
        self.connect('delete-event', lambda window, event: window.hide_on_delete())

    def show_topic(self, name=None):
        self.show_all()
        if name:
            self.stack.set_visible_child_name(name)
        self.present()
