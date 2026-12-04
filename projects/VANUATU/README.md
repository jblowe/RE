# VANUATU

Seventeen languages of northern Vanuatu, with reconstructions to Proto-North-Vanuatu, called `PNV` in RE. The
data and the tables of correspondences are the work of Alex François; the lexical data are in SIL
Toolbox format.

The files RE reads are **checked in**, so you can run the project straight away (below). A
script regenerates them from the original sources if you ever need to.

## Running the project

From `src/`:

```
python3 REcli.py upstream VANUATU --run test --recon standard --mel hand -w
```

or choose the project in the web interface (REwww). With the `standard` correspondences and the
`hand` MEL, matching strictly (`-w`), a run finds 928 sets, 363 isolates and 1343 failures, using
94 correspondences.

* `--recon` picks the table of correspondences (the part of the file name before
  `.correspondences.xml`): `standard`, `experimental`, `AlexF_Vanuatu_v1`, `AlexF_Vanuatu_2019_7_10`.
* `--mel` picks the Meaning Element List: `hand`, `clics`, `wordnet`.

## What is here

### Languages

One lexicon per language, `<code>.data.xml`. The code is also the column heading in the tables of
correspondences.

| code | language | code | language | code | language |
|------|----------|------|----------|------|----------|
| `hiw` | Hiw | `vra` | Vera'a | `drg` | Dorig |
| `ltg` | Lo-Toga | `vrs` | Vurës | `kro` | Koro |
| `lhi` | Lehali | `msn` | Mwesen | `olr` | Olrat |
| `lyp` | Löyöp | `mta` | Mota | `lkn` | Lakon |
| `vlw` | Volow | `num` | Nume | `mrl` | Mwerlap |
| `mtp` | Mwotlap | `lmg` | Lemerig | | |

### Tables of correspondences (ToC)

| file | rows | notes |
|------|------|-------|
| `VANUATU.standard.correspondences.*` | 98 | the working table; a copy of the 2019-07-10 table |
| `AlexF_Vanuatu_2019_7_10.correspondences.*` | 98 | Alex François's table of 10 July 2019 |
| `AlexF_Vanuatu_v1.correspondences.*` | 93 | an earlier version |
| `VANUATU.experimental.correspondences.*` | 31 | a smaller, experimental table, with a different syllable canon |

Each has a `.csv` (the source, one row per correspondence) and a `.xml` (what RE reads). There is
also an `.xlsx` of the experimental table. Every `.xml` names its proto-language,
`<protolanguage>PNV</protolanguage>` (Proto-North-Vanuatu), which is what RE labels the
reconstructed forms and the run with. (In the Toolbox file the same proto-language's forms are
the `\pnv` field.)

A row of the CSV is: id, proto-segment, context in the etymon (`left_right`, e.g. `ˈ_V(C)V`),
position in the new syllable (onset or coda; informational, RE does not use it), the segment
type (`C`, `c`, `V`, `v`), then one column per language, with `|` between variants.

* A side of a context that mentions `C`, `V` or the stress mark `ˈ` is dropped when the CSV is
  converted, because RE cannot use contexts of that kind; plain segments (`/` separating
  alternatives) are kept.
* Segment types become the sound classes `C`, `c`, `V` and `v`, built from the proto-segments in
  the table.
* The syllable canon is set by file name, not read from the CSV: `(c?v)?(C?Vc?w)+` for all tables
  but the experimental one, which uses `(c?vc?)?(C?Vc?)+`. Context matching is by glyphs.

### Meaning Element Lists (MEL)

| file | notes |
|------|-------|
| `VANUATU.hand.mel.xml` | the usual one. It was made from the Toolbox file (below) and has been edited by hand since |
| `VANUATU.clics.mel.xml` | CLICS-based |
| `VANUATU.wordnet.mel.xml` | WordNet-based |

### The Toolbox source

`AlexF_NorthVan-reconstructions_01.txt` holds 558 records. Each record is one reconstructed form
(`\pnv`) with its gloss (`\psm`) and, after them, the reflex of each language under its code
(`\hiw`, `\ltg`, ...). A language field may be followed by `\sem`, the gloss of that particular
reflex. Other fields (`\pncv`, `\poc`, `\cf`, `\ps`, `\et`, `\nt`, `\dt`, ...) are notes and are ignored.

## Comparing RE's sets with Alex's records (`compare_to_toolbox.py`)

Each record in the Toolbox file is Alex's own cognate set, so RE's result can be checked against it,
and re-checked whenever the ToC, the MEL or the data change. Make a run, then:

```
cd projects/VANUATU
python3 compare_to_toolbox.py                       # the newest run in runs/
python3 compare_to_toolbox.py runs/VANUATU.<run>.sets.xml -o report.md
```

It prints a short report (or writes it, with `-o`, together with `report.records.tsv`: one row
per Alex record, with its outcome, the best RE set, and Alex's reconstruction and gloss). It needs
only the run's `sets.xml` and the lexicons here. The report says:

1. What happened to Alex's reflexes: in a set, isolate, or failed to parse (and why).
2. What happened to each of his records: all of it in one RE set ("whole"), some of it ("partial"),
   none, or blocked by parse failures; and whether the set also holds reflexes from other records.
3. How many of RE's sets lie within one Alex record, and the mixed ones that draw on the most.
4. Pairs of reflexes in different languages: *recall* (Alex's pairs that RE also puts together) and
   *precision* (RE's pairs that Alex also has together).

How it matches: a reflex is its (language, form, gloss), because RE counts two identical reflexes
once even when Alex lists them under two records; and a record is one `\pnv` with all its senses
(`\psm`), read back from the Toolbox file.

Cautions. Alex's records are the reference we have, not a gold standard, so "mixed" sets and
"missed" records are places to look, not errors. And `VANUATU.hand.mel.xml` was made from this same
file, so with it the meanings agree by construction: use `--mel wordnet` or `--mel clics` for a
comparison that does not lean on his glosses.

## Regenerating the RE files (`pipeline_manual.sh`)

You do **not** need this to run the project. Use it only when the Toolbox file or one of the CSV
tables changes. It is a manual pipeline: RE never runs it, and it overwrites the generated files.

```
cd projects/VANUATU
./pipeline_manual.sh
```

It needs Python 3 with RE's own dependencies (`lxml`, `regex`, ...), and nothing else. The Toolbox
reader is Michael Goodman's SIL Toolbox File Module, <https://github.com/goodmami/toolbox> (MIT
licence), which is included here in `toolbox/` with its licence; `toolbox/README.txt` says which
commit it is. It is *not* the `toolbox` package on PyPI, which is an unrelated library with the
same import name; the script always uses the copy in `toolbox/`. The module is old, but
`make_from_toolbox.py` patches over its one Python 3.10+ incompatibility, so it is kept exactly as
upstream has it.

The script puts the repository's `src/` on the Python path and runs `make_from_toolbox.py`, which
does two things.

**1. CSV to correspondences.** Each `*.correspondences.csv` is read and written as
`*.correspondences.xml` (rules above), with `<protolanguage>PNV</protolanguage>` added after
`<createdat>`.

**2. Toolbox to lexicons.** The Toolbox file is read record by record, and for each language field
that has a value, an entry `<entry id=N>` with `<hw>` (the form) and `<gl>` (the gloss) goes into
`<code>.data.xml`; `N` is the number of the record, so entries from the same record share an id.

* The gloss is the reflex's own `\sem` if it has one, and otherwise the record's `\psm`; a
  reflex with neither gets the gloss `placeholder`.
* The form is cleaned before it is written:
  * forms containing `{...}` (bracketed, not used) are skipped;
  * text in parentheses, `??` and `?` are removed;
  * a leading `n-` is removed, and so are `-k` and `-n`;
  * anything before a backslash is removed, and everything from the first `/` or `-` onwards, so
    a variant after a `/` is lost (variants joined by `~` are kept as they stand);
  * a form that is empty after this is skipped.

It also writes `VANUATU.toolbox.mel.xml`, the MEL as the Toolbox file gives it, to compare with the
hand-edited MEL. **It does not touch `VANUATU.hand.mel.xml`.**

The files it overwrites are `<code>.data.xml` (17), `*.correspondences.xml` (4) and
`VANUATU.toolbox.mel.xml`. Review the changes with `git diff` before committing. The
`<createdat>` line in each correspondences file changes on every run.

## Notes

* Do not edit the `.xml` files by hand; change the Toolbox file or the CSV and regenerate.
* The form cleaning in step 2 is lossy (anything after a `/` or `-` is dropped), and
  `placeholder` glosses mean a reflex has no gloss in the source. Both affect matching against a MEL.
