"""Build the SLAVIC project's BIG lexicons, <lang>.BIG.data.xml.

A BIG lexicon is its language's Swadesh lexicon (<lang>.data.xml), every
entry as it is, followed by the forms two published word lists add to it:

  IDS     Key & Comrie (eds.), The Intercontinental Dictionary Series,
          ids.clld.org, CC-BY 4.0: ~1300 meanings in 22 semantic fields.
          OCS, Serbo-Croatian, Czech, Polish (and Russian, unused: it drops
          many soft signs and marks no stress).
  NEL     Dellert et al. 2020, NorthEuraLex 0.9, northeuralex.org, CC-BY 4.0:
          ~1000 meanings. Slovene, Russian, Croatian, Czech, Polish.

Both are read from their CLDF releases (the cldf/ folder of
github.com/intercontinental-dictionary-series/ids and of
github.com/lexibank/northeuralex). Forms are rewritten in the Swadesh
lexicons' conventions:

  ocs  IDS's ą is ǫ, ch is x, ' is ʹ, ì and ǎ are ĭ and ŭ; unattested (*) forms and bound
       morphemes (-) are left out
  rus  NorthEuraLex's Cyrillic, transliterated as rus.data.xml is (x, šč,
       ʹ, ʺ; je/ja/ju after a vowel or initially; ё as jó, or ó after a
       hushing consonant), with the stress its IPA marks on every word of
       more than one syllable
  sl   NorthEuraLex's tonemic accents are dropped (plain orthography)
  cz   IDS's d’ t’ are ď ť
  bcs  IDS (Serbian) and NorthEuraLex (Croatian), Latin script
  all  a reflexive se, si, się, sę is dropped; other multi-word forms are
       left out

A run reads them when the preset SLAVIC.BIG.preset.toml is chosen (REcli's
-p BIG, the preset menu of REgtk's project chooser); otherwise it reads the
Swadesh lexicons. A form already in the Swadesh lexicon is not added again.
Each meaning has one gloss in every BIG lexicon: the Swadesh lexicons' own
for a concept they have (see swadesh_glosses), else IDS's name for it, else
NorthEuraLex's (see nel_gloss); the word lists' meanings are matched by
Concepticon id. A
new entry's id names its source and its row there, e.g. cz.IDS.202-4-374-1
or sl.NEL.slv-94_hill-2.

usage: python3 slavic_big_lexicons.py IDS_CLDF_DIR NORTHEURALEX_CLDF_DIR [PROJECT_DIR]
(PROJECT_DIR: this script's folder, projects/SLAVIC, if not given)
"""
import csv
import os
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict

import xml.etree.ElementTree as ET

SOURCES = {        # Swadesh lexicon: [(word list, its language id), ...]
    'ocs': [('IDS', '199')],
    'bcs': [('IDS', '201'), ('NEL', 'hrv')],
    'cz': [('IDS', '202'), ('NEL', 'ces')],
    'pl': [('IDS', '203'), ('NEL', 'pol')],
    'rus': [('NEL', 'rus')],
    'sl': [('NEL', 'slv')],
}

REFLEXIVES = {'se', 'si', 'się', 'sę', 'sja'}

CREDIT = (' {lang}.data.xml, then forms (ids {lang}.IDS.* and {lang}.NEL.*) from '
          'Key & Comrie (eds.), The Intercontinental Dictionary Series, ids.clld.org, '
          'and Dellert et al. 2020, NorthEuraLex 0.9, northeuralex.org; both CC-BY 4.0. '
          'Made by src/slavic_big_lexicons.py. ')


def nfc(s):
    return unicodedata.normalize('NFC', s)


def nfd(s):
    return unicodedata.normalize('NFD', s)


def read_csv(path):
    with open(path, encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


# --- Russian: NorthEuraLex Cyrillic + IPA -> rus.data.xml's transliteration

CYR = dict(zip('абвгдежзийклмнопрстуфхцчшщъыьэ',
               ['a', 'b', 'v', 'g', 'd', 'e', 'ž', 'z', 'i', 'j', 'k', 'l', 'm',
                'n', 'o', 'p', 'r', 's', 't', 'u', 'f', 'x', 'c', 'č', 'š', 'šč',
                'ʺ', 'y', 'ʹ', 'e']))
CYR_VOWELS = set('аеёиоуыэюя')
HUSHING = set('жшчщц')
IPA_VOWELS = set('aɐəɪiɨeɛoɔuʊæɵʉɑɒʌɤyøœ')


def ipa_nuclei(ipa):
    """The IPA's vowels, in order: (vowel, stressed?). NorthEuraLex marks a
    stressed vowel with ˑ (or ˈ before its syllable). Russian has no
    diphthongs, so each vowel is a syllable."""
    nuclei, stress_next = [], False
    chars = nfd(ipa)
    for i, ch in enumerate(chars):
        if ch == 'ˈ':
            stress_next = True
        elif ch in IPA_VOWELS:
            stressed = stress_next or chars[i + 1:i + 2] == 'ˑ'
            nuclei.append([ch, stressed])
            stress_next = False
    return nuclei


def russian(cyrillic, ipa):
    """Transliterate one Russian word as rus.data.xml does; None if its
    vowels and the IPA's do not line up."""
    word = nfc(cyrillic.lower())
    vowels = [i for i, ch in enumerate(word) if ch in CYR_VOWELS]
    nuclei = ipa_nuclei(ipa)
    if len(vowels) != len(nuclei):
        return None
    # ё is unwritten: an е the IPA reads [o] (or [ɵ])
    yo = {v for v, (ipa_v, _) in zip(vowels, nuclei) if word[v] in 'её' and ipa_v in 'oɔɵ'}
    stressed = [v for v, (_, s) in zip(vowels, nuclei) if s]
    if not stressed and yo:
        stressed = sorted(yo)[:1]
    stress = stressed[0] if len(vowels) > 1 and stressed else None
    out = []
    for i, ch in enumerate(word):
        prev = word[i - 1] if i else ''
        after_consonant = prev and prev not in CYR_VOWELS and prev not in 'ъь'
        if ch in 'её' and (ch == 'ё' or i in yo):
            if prev in HUSHING:
                t = 'o'
            else:
                t = 'jo'
        elif ch == 'е':
            t = 'e' if after_consonant else 'je'
        elif ch == 'я':
            t = 'ja'
        elif ch == 'ю':
            t = 'ju'
        elif ch in CYR:
            t = CYR[ch]
        else:
            return None
        if i == stress:
            t = t[:-1] + nfc(t[-1] + '́')
        out.append(t)
    return ''.join(out)


# --- the other languages' clean-up

def clean_ocs(form):
    form = (nfc(form).replace('ą', 'ǫ').replace('ch', 'x').replace("'", 'ʹ')
            .replace('ì', 'ĭ').replace('ǎ', 'ŭ'))
    if '*' in form or form.startswith('-') or form.endswith('-'):
        return None
    return form.replace('-', '')


def clean_cz(form):
    return nfc(form).replace('dʼ', 'ď').replace('tʼ', 'ť').replace('d’', 'ď').replace('t’', 'ť')


def clean_sl(form):
    # drop the tonemic accents; keep č š ž
    kept = ''.join(ch for ch in nfd(form) if ch not in '̀́̂̑̏')
    return nfc(kept)


def clean_bcs(form):
    return nfc(form).replace('͜', '')


CLEAN = {'ocs': clean_ocs, 'cz': clean_cz, 'sl': clean_sl, 'bcs': clean_bcs,
         'pl': nfc}

LETTER = re.compile(r'^[^\W\d_]+$')


def one_word(form):
    """The form without a reflexive particle, if it is then a single word
    of letters only; else None."""
    words = form.split()
    while len(words) > 1 and words[-1] in REFLEXIVES:
        words.pop()
    if len(words) != 1:
        return None
    word = words[0]
    return word if LETTER.match(word.replace('ʹ', 'a').replace('ʺ', 'a')) else None


# --- reading the word lists

def ids_forms(ids_dir, wanted):
    parameters = {r['ID']: r for r in read_csv(os.path.join(ids_dir, 'parameters.csv'))}
    for row in read_csv(os.path.join(ids_dir, 'forms.csv')):
        if row['Language_ID'] in wanted:
            p = parameters[row['Parameter_ID']]
            yield row['Language_ID'], row['ID'], row['Form'], p['Name'], p['Concepticon_ID']


POS = {'N': 'n', 'V': 'vb', 'A': 'adj', 'ADV': 'adv', 'NUM': 'num', 'PRN': 'pron',
       'PRP': 'prep', 'CNJ': 'conj'}


def nel_gloss(p):
    """A NorthEuraLex meaning's gloss, which its English name ('smoke',
    noun and verb) is not: its Concepticon gloss ('smoke (emit smoke)'),
    else its name and part of speech ('stick (vb)')."""
    if p['Concepticon_Gloss']:
        return p['Concepticon_Gloss'].lower()
    pos = p['NorthEuralex_Gloss'].rsplit('::', 1)[-1].lstrip('F')
    return f"{p['Name']} ({POS.get(pos, pos.lower())})"


def nel_forms(nel_dir, wanted):
    parameters = {r['ID']: r for r in read_csv(os.path.join(nel_dir, 'parameters.csv'))}
    for row in read_csv(os.path.join(nel_dir, 'forms.csv')):
        if row['Language_ID'] in wanted:
            p = parameters[row['Parameter_ID']]
            form = (russian(row['Value'], row['Form']) if row['Language_ID'] == 'rus'
                    else row['Value'])
            yield row['Language_ID'], row['ID'], form, nel_gloss(p), p['Concepticon_ID']


def glosses(ids_dir):
    """One gloss per Concepticon id: IDS's meaning name."""
    by_concept = {}
    for r in read_csv(os.path.join(ids_dir, 'parameters.csv')):
        if r['Concepticon_ID']:
            by_concept.setdefault(r['Concepticon_ID'], r['Name'])
    return by_concept


# The Concepticon ids of the Swadesh glosses the word lists name otherwise,
# or ambiguously ('fish': FISH, not FISHING). The other glosses are matched
# by name (see swadesh_glosses); viper, journey, at, in, with, half moon,
# long (time) and the like are in neither word list.
SWADESH_CONCEPTS = {
    'he, she, it (3sg)': ('1211', '262'),   # HE; HE OR SHE OR IT
    'long': ('1203',),
    'fish': ('227',),
    'stick': ('1295',),
    'bark (of a tree)': ('1204',),
    'fat (noun)': ('323',),                 # FAT (ORGANIC SUBSTANCE)
    'hand': ('1277',),
    'guts': ('1991',),                      # INTESTINES
    'back': ('1291',),
    'breast': ('1402',),
    'to blow': ('175', '176'),              # of wind; with the mouth
    'to hear': ('1408',),
    'to fear': ('1419',),                   # FEAR (BE AFRAID)
    'to sleep': ('1585',),
    'to fight': ('1423',),
    'to fly': ('1441',),
    'to walk': ('1443',),
    'to lie (as in a bed)': ('1411',),
    'to turn (intransitive)': ('1444',),    # TURN AROUND
    'to give': ('1447',),
    'to wash': ('1453',),
    'to count': ('1420',),
    'water': ('948',),
    'rain': ('658',),                       # RAIN (PRECIPITATION)
    'smoke': ('778',),                      # SMOKE (EXHAUST)
    'to burn': ('141', '1428'),             # transitive; intransitive
    'dull (as a knife)': ('379',),          # BLUNT
    'dry': ('1398',),
    'name': ('1405',),
}


def name_key(name):
    return re.sub(r'^to ', '', name.lower().strip())


def swadesh_glosses(project_dir, ids_dir, nel_dir):
    """{Concepticon id: the Swadesh lexicons' gloss for it}, so that a form
    added for a concept they have bears their gloss ('tongue (organ)', not
    IDS's 'tongue'). A gloss is matched by SWADESH_CONCEPTS, else by its
    name, less a leading 'to ' (and then less what is in parentheses),
    being the name or Concepticon gloss of exactly one concept of the word
    lists. Where several glosses have one concept ('mother', 'mother
    (archaic)'), the first in the lexicons wins."""
    names = defaultdict(set)
    for folder in (ids_dir, nel_dir):
        for r in read_csv(os.path.join(folder, 'parameters.csv')):
            if r['Concepticon_ID']:
                for name in (r['Name'], r['Concepticon_Gloss']):
                    names[name_key(name)].add(r['Concepticon_ID'])
    by_concept = {}
    for lang in ('cz', 'pl', 'bcs', 'sl', 'rus', 'ocs'):
        root = ET.parse(os.path.join(project_dir, f'{lang}.data.xml')).getroot()
        for entry in root.iter('entry'):
            gloss = (entry.findtext('gl') or '').strip()
            concepts = SWADESH_CONCEPTS.get(gloss)
            if concepts is None:
                key = name_key(gloss)
                found = names.get(key) or names.get(re.sub(r'\s*\(.*?\)', '', key).strip())
                concepts = tuple(found) if found and len(found) == 1 else ()
            for concept in concepts:
                by_concept.setdefault(concept, gloss)
    return by_concept


def build(ids_dir, nel_dir, project_dir):
    gloss_of = glosses(ids_dir)
    swadesh = swadesh_glosses(project_dir, ids_dir, nel_dir)
    wanted = defaultdict(set)
    for sources in SOURCES.values():
        for source, lid in sources:
            wanted[source].add(lid)
    rows = defaultdict(list)    # (source, language id) -> rows
    for row in ids_forms(ids_dir, wanted['IDS']):
        rows['IDS', row[0]].append(row)
    for row in nel_forms(nel_dir, wanted['NEL']):
        rows['NEL', row[0]].append(row)

    report = {}
    for lang, sources in SOURCES.items():
        swadesh_file = os.path.join(project_dir, f'{lang}.data.xml')
        root = ET.parse(swadesh_file).getroot()
        have = {nfc((e.findtext('hw') or '').strip()) for e in root.iter('entry')}
        seen = set()
        counts = Counter()
        added = []
        for source, lid in sources:
            for _, row_id, form, name, concept in rows[source, lid]:
                gloss = (swadesh.get(concept)
                         or (gloss_of.get(concept, name) if source == 'NEL' else name))
                if form is None:
                    counts['unconvertible'] += 1
                    continue
                form = CLEAN.get(lang, nfc)(form)
                word = one_word(form) if form else None
                if word is None:
                    counts['not one word'] += 1
                    continue
                if word in have:
                    counts['in the Swadesh lexicon'] += 1
                    continue
                if (word, gloss) in seen:
                    counts['repeated'] += 1
                    continue
                seen.add((word, gloss))
                counts[f'added from {source}'] += 1
                if concept in swadesh:
                    counts['added with a Swadesh gloss'] += 1
                added.append((f'{lang}.{source}.{row_id}', gloss, word))
        created = root.find('createdat')
        if created is None:
            created = ET.Element('createdat')
            root.insert(0, created)
        created.text = time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime())
        root.insert(list(root).index(created) + 1, ET.Comment(CREDIT.format(lang=lang)))
        for entry_id, gloss, word in added:
            entry = ET.SubElement(root, 'entry', id=entry_id)
            ET.SubElement(entry, 'gl').text = gloss
            ET.SubElement(entry, 'hw').text = word
        big_file = os.path.join(project_dir, f'{lang}.BIG.data.xml')
        ET.indent(root, space='  ')
        with open(big_file, 'w', encoding='utf-8') as f:
            f.write(ET.tostring(root, encoding='unicode') + '\n')
        report[lang] = (len(have), len(root.findall('entry')), counts)
    return report


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    project_dir = sys.argv[3] if len(sys.argv) == 4 else os.path.dirname(os.path.abspath(__file__))
    for lang, (swadesh, total, counts) in build(*sys.argv[1:3], project_dir).items():
        print(f'{lang}.BIG.data.xml: {total} entries ({swadesh} Swadesh forms); '
              + ', '.join(f'{n} {what}' for what, n in sorted(counts.items())))


if __name__ == '__main__':
    main()
