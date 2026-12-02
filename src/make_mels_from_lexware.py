
#!/usr/bin/env python3
"""
make_mels_from_lexware.py

Parse Lexware band-format files (.DAT) and build MEL synonym sets as XML.

- Bands included in MELs: dff (French gloss), dfe (English gloss), gl (misc gloss).
- One MEL per lexical record (by default, a record starts at a line beginning with "lx"
  or at a blank-line boundary). All gloss fragments found in that record are grouped
  together in a <mel> element.
- We preserve the original gloss tokens to guarantee 100% coverage. We also emit a
  sanitized version (if different) to help with downstream normalization. You can
  turn off sanitized duplicates with --no-sanitize-duplicates.

Output shape (resembles TGTM.hand.mel.xml):

  <mels created="YYYY-MM-DD">
    <mel id="m1">
      <gl>abandon</gl>
      <gl>cast away</gl>
      <gl>eviter</gl>
    </mel>
    ...
  </mels>

USAGE
-----
    python make_mels_from_lexware.py /path/to/RE/projects/TGTM -o TGTM.auto.mel.xml

You can point it at either a directory (it will pick up *.DAT) or a list of files.
"""

from __future__ import annotations
import sys, re, unicodedata, html
from datetime import datetime
from pathlib import Path
import argparse
import xml.etree.ElementTree as ET
from typing import Iterable, List, Dict, Tuple


# -- Configuration knobs -------------------------------------------------------

# Bands that contain glosses to include in MELs
GLOSS_BANDS = {"dff", "dfe", "gl"}

# Split patterns inside a single band line that encodes multiple glosses
# Prefer semicolons and slashes; commas are conservative (only split when clearly enumerative).
SEPARATOR_RE = re.compile(
    r"\s*(?:;|/| · |•|\u00b7|\s*\bor\b\s*|\s*\bet\b\s*|\s*\bou\b\s*)\s*",
    flags=re.IGNORECASE,
)

# When a comma looks truly enumerative (e.g., "A, B, C") rather than descriptive
ENUMERATIVE_COMMA_RE = re.compile(r"\s*,\s*(?=[^()]*\b(?:and|or|et|ou)\b|[^()]*\w+\s*,)")

# Drop common parenthetical POS / meta markers but keep the core text.
PARENS_TAG_RE = re.compile(
    r"\s*\((?:fig\.|lit\.|metaph\.*|poet\.*|obs\.*|slang|arch\.*|colloq\.*|v\.*|n\.*|adj\.*|adv\.*|tr\.*|intr\.*|vt|vi|n\.pl\.*|pl\.)\)\s*",
    flags=re.IGNORECASE,
)

# Leading "to " (English infinitive) removal (kept as sanitized variant only)
LEADING_TO_RE = re.compile(r"^\s*to\s+(?=\w)", flags=re.IGNORECASE)

# Generic key:value / key<TAB>value matcher for Lexware bands
BAND_LINE_RE = re.compile(r"^\s*([A-Za-z0-9_]{1,8})\s*[:=\t ]\s*(.*?)\s*$")

# New-record trigger bands (typical Lexware: 'lx' for lexeme). We also split on blank lines.
NEW_RECORD_BANDS = {"lx", "lx1", "lx2", "lx3"}


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def smart_split_gloss(raw: str) -> List[str]:
    """Split a raw band value into multiple gloss tokens conservatively."""
    s = raw.strip().strip(";")
    if not s:
        return []
    # First, split on strong separators (;, /, bullets, or/et/ou)
    parts = SEPARATOR_RE.split(s)
    tokens: List[str] = []
    for p in parts:
        p = p.strip().strip(";")
        if not p:
            continue
        # Consider comma splitting only if it looks enumerative
        if ENUMERATIVE_COMMA_RE.search(p):
            tokens.extend([x.strip() for x in p.split(",") if x.strip()])
        else:
            tokens.append(p)
    # Final cleanup
    out = []
    for t in tokens:
        t = t.strip().strip(";").strip()
        t = re.sub(r"\s+", " ", t)
        if t:
            out.append(t)
    return out


def sanitize_gloss(g: str) -> str:
    """Produce a lightly normalized gloss variant (do not lose information)."""
    s = g
    # Remove POS-like parenthetical tags only (keep semantic ones)
    s = PARENS_TAG_RE.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" ;,.")
    # Lowercase English "to " infinitive marker
    s = LEADING_TO_RE.sub("", s)
    # Normalize quotes and dashes
    s = s.replace("’", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    # Single spaces, NFC
    s = nfc(s.strip())
    return s


def parse_lexware_records(paths: Iterable[Path]) -> Iterable[Dict[str, List[str]]]:
    """
    Yield records as dicts: band -> [values...].
    Record boundaries: a line starting with a "new-record" band (e.g., 'lx'),
    or blank lines between band blocks.
    """
    current: Dict[str, List[str]] = {}
    seen_any_line = False

    def push_current():
        nonlocal current
        if any(k in current for k in GLOSS_BANDS):
            yield_rec = current
        else:
            yield_rec = None
        current = {}
        return yield_rec

    for p in paths:
        try:
            data = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            data = p.read_text(encoding="latin-1", errors="replace")
        for line in data.splitlines():
            line = line.rstrip("\n")
            if not line.strip():
                # blank line ends a record
                if seen_any_line:
                    rec = push_current()
                    if rec:
                        yield rec
                    seen_any_line = False
                continue

            m = BAND_LINE_RE.match(line)
            if not m:
                # Non-band line; treat as continuation of previous band if any
                if current:
                    # append to a synthetic 'cont' band (ignored) or skip
                    last_key = next(reversed(current))
                    current[last_key][-1] = f"{current[last_key][-1]} {line.strip()}".strip()
                else:
                    # orphan line; ignore
                    pass
                seen_any_line = True
                continue

            key, val = m.group(1).lower(), m.group(2).strip()
            seen_any_line = True

            # New record band? If we already have content, flush it before starting a new one.
            if key in NEW_RECORD_BANDS and current:
                rec = push_current()
                if rec:
                    yield rec

            # Accumulate band values
            current.setdefault(key, []).append(val)

        # flush at end of file
        if current:
            rec = push_current()
            if rec:
                yield rec
        current = {}
        seen_any_line = False


def records_to_mels(records: Iterable[Dict[str, List[str]]],
                    dedupe_casefold: bool = True,
                    include_sanitized_dupes: bool = True) -> List[List[str]]:
    """
    Convert records into MELs (list of gloss strings per record).
    We include 100% of original gloss tokens; optionally also include sanitized variants
    when they differ.
    """
    mels: List[List[str]] = []
    for rec in records:
        glosses_raw: List[str] = []
        # Collect from targeted bands
        for band in GLOSS_BANDS:
            for val in rec.get(band, []):
                glosses_raw.extend(smart_split_gloss(val))

        # Deduplicate (case-insensitive if requested), preserve order
        seen = set()
        norm = lambda s: nfc(s.casefold() if dedupe_casefold else s)
        ordered_raw: List[str] = []
        for g in glosses_raw:
            key = norm(g)
            if key not in seen:
                seen.add(key)
                ordered_raw.append(nfc(g.strip()))

        # Add sanitized variants (if different & not already present)
        if include_sanitized_dupes:
            for g in list(ordered_raw):
                sg = sanitize_gloss(g)
                if sg and norm(sg) not in set(map(norm, ordered_raw)):
                    ordered_raw.append(sg)

        # Only keep non-empty MELs
        if ordered_raw:
            mels.append(ordered_raw)
    return mels


def write_mels_xml(mels: List[List[str]], out_path: Path):
    root = ET.Element("mels", created=datetime.utcnow().strftime("%Y-%m-%d"))
    for i, mel in enumerate(mels, start=1):
        mel_el = ET.SubElement(root, "mel", id=f"m{i}")
        for gl in mel:
            gl_el = ET.SubElement(mel_el, "gl")
            gl_el.text = gl
    # Pretty print
    indent_xml(root)
    tree = ET.ElementTree(root)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(out_path, encoding="utf-8", xml_declaration=True)


def indent_xml(elem: ET.Element, level: int = 0):
    i = "\n" + level * "  "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        for e in elem:
            indent_xml(e, level + 1)
        if not elem.tail or not elem.tail.strip():
            elem.tail = i
    else:
        if level and (not elem.tail or not elem.tail.strip()):
            elem.tail = i


def collect_dat_files(inputs: List[str]) -> List[Path]:
    files: List[Path] = []
    for s in inputs:
        p = Path(s)
        if p.is_dir():
            files.extend(sorted([q for q in p.rglob("*.DAT")]))
        elif p.is_file():
            if p.suffix.lower() == ".dat":
                files.append(p)
        else:
            # allow glob patterns
            for q in Path().glob(s):
                if q.is_file() and q.suffix.lower() == ".dat":
                    files.append(q)
    # Unique, stable
    uniq = []
    seen = set()
    for f in files:
        rp = f.resolve()
        if rp not in seen:
            seen.add(rp)
            uniq.append(rp)
    return uniq


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build MEL XML from Lexware .DAT files")
    parser.add_argument("inputs", nargs="+", help="Input directory and/or .DAT files (glob ok)")
    parser.add_argument("-o", "--output", default="auto.mel.xml", help="Output XML file path")
    parser.add_argument("--no-sanitize-duplicates", action="store_true",
                        help="Do not append sanitized variants when they differ")
    parser.add_argument("--no-casefold-dedupe", action="store_true",
                        help="Deduplicate glosses case-sensitively (default is case-insensitive)")
    args = parser.parse_args(argv)

    files = collect_dat_files(args.inputs)
    if not files:
        print("No .DAT files found in the given inputs.", file=sys.stderr)
        return 2

    records = list(parse_lexware_records(files))
    mels = records_to_mels(records,
                           dedupe_casefold=not args.no_casefold_dedupe,
                           include_sanitized_dupes=not args.no_sanitize_duplicates)
    out_path = Path(args.output)
    write_mels_xml(mels, out_path)
    print(f"Wrote {len(mels)} MELs to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
