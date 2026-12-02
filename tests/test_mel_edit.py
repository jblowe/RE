"""mel_edit: REgtk's MEL editor without GTK -- editing a MEL file in place,
and matching attested glosses to MELs one MEL at a time."""
import glob
import os
import shutil

import mel
import mel_edit
import read
import RE
import utils

PROJECTS = os.path.join(os.path.dirname(__file__), '..', 'projects')

FILE = '''<?xml version="1.0" encoding="utf-8"?>
<semantics>
  <mel id="rom-wn9">
    <gl>black</gl>
  </mel>
  <mel id="rom-wn10">
    <gl xml:lang="en" source="core">bone</gl>
    <gl>leg</gl>
  </mel>
</semantics>
'''


def document(tmp_path, text=FILE):
    path = tmp_path / 'X.hand.mel.xml'
    path.write_text(text, encoding='utf-8')
    return mel_edit.MelDocument(str(path)), path


def saved(d, path, remove_deleted=False):
    d.save(remove_deleted)
    return path.read_text(encoding='utf-8')


def test_reads_as_a_run_does():
    for path in glob.glob(os.path.join(PROJECTS, 'ROMANCE', '*.mel.xml')):
        expected = [(m.id, m.glosses, m.gloss_langs, m.gloss_sources)
                    for m in read.read_mel_file(path)]
        d = mel_edit.MelDocument(path)
        assert [(m.id, m.glosses, m.gloss_langs, m.gloss_sources)
                for m in d.mels if m.glosses] == expected


def test_saving_unchanged_changes_nothing(tmp_path):
    for path in glob.glob(os.path.join(PROJECTS, '*', '*.mel.xml')):
        if not os.path.isfile(path) or os.path.islink(os.path.dirname(path)):
            continue
        copy = tmp_path / os.path.basename(path)
        shutil.copy(path, copy)
        d = mel_edit.MelDocument(str(copy))
        d.save()
        with open(path, 'rb') as f:
            assert copy.read_bytes() == f.read(), path


def test_add_and_remove_glosses(tmp_path):
    d, path = document(tmp_path)
    black, bone = d.mels
    assert d.add_gloss(black, ' dark ') and black.glosses == ['black', 'dark']
    assert not d.add_gloss(black, 'dark')            # already there
    d.remove_gloss(bone, 'leg')
    assert d.changed
    assert saved(d, path) == FILE.replace(
        '    <gl>black</gl>\n', '    <gl>black</gl>\n    <gl>dark</gl>\n').replace(
        '    <gl>leg</gl>\n', '')
    assert not d.changed


def test_a_moved_gloss_keeps_its_attributes(tmp_path):
    d, path = document(tmp_path)
    black, bone = d.mels
    d.move_gloss(bone, 'bone', black)
    assert black.glosses == ['black', 'bone'] and bone.glosses == ['leg']
    assert black.gloss_langs == {'bone': 'en'} and black.gloss_sources == {'bone': 'core'}
    assert bone.gloss_langs == {}
    assert '<gl>black</gl>\n    <gl xml:lang="en" source="core">bone</gl>\n  </mel>' \
        in saved(d, path)


def test_new_mels(tmp_path):
    d, path = document(tmp_path)
    black, bone = d.mels
    new = d.new_mel(['white'], after=black)
    assert new.id == 'rom-wn11' and d.mels == [black, new, bone]
    last = d.new_mel()
    d.add_gloss(last, 'grey')
    assert d.mels[-1] is last and last.id == 'rom-wn12'
    assert saved(d, path) == FILE.replace(
        '  <mel id="rom-wn10">',
        '  <mel id="rom-wn11">\n    <gl>white</gl>\n  </mel>\n  <mel id="rom-wn10">').replace(
        '</semantics>', '  <mel id="rom-wn12">\n    <gl>grey</gl>\n  </mel>\n</semantics>')


def test_new_ids_follow_the_file():
    def new_id(ids):
        d = mel_edit.MelDocument.__new__(mel_edit.MelDocument)
        d.mels, d.deleted = [mel.Mel([], i) for i in ids], []
        return d.new_id()
    assert new_id(['rom001', 'rom002', 'rom220']) == 'rom221'
    assert new_id(['rom-wn1', 'rom-wn167']) == 'rom-wn168'
    assert new_id(['m0001', 'm0002', 'nf398']) == 'm0003'    # the commonest prefix
    assert new_id(['a', 'b']) == 'mel1' and new_id([]) == 'mel1'


def test_delete_merge_rename(tmp_path):
    d, path = document(tmp_path)
    black, bone = d.mels
    assert d.rename_gloss(bone, 'bone', 'bones') and bone.gloss_langs == {'bones': 'en'}
    d.merge(black, bone)
    assert d.mels == [black] and black.glosses == ['black', 'bones', 'leg']
    text = saved(d, path)
    assert 'rom-wn10' not in text and text.endswith('    <gl>leg</gl>\n  </mel>\n</semantics>\n')
    for gloss in ['black', 'bones', 'leg']:
        d.remove_gloss(black, gloss)
    assert saved(d, path).endswith('<mel id="rom-wn9">\n  </mel>\n</semantics>\n')
    d.add_gloss(black, 'black')                    # laid out as before
    d.delete_mel(black)
    assert saved(d, path, remove_deleted=True) == \
        '<?xml version="1.0" encoding="utf-8"?>\n<semantics>\n</semantics>\n'


def test_a_deleted_mel_stays_in_the_file_unless_removed(tmp_path):
    # REgtk asks on save whether to remove the MELs deleted
    d, path = document(tmp_path)
    black, bone = d.mels
    d.delete_mel(bone)
    assert d.mels == [black] and [m for m, _ in d.deleted] == [bone]
    assert d.new_id() == 'rom-wn11'               # its id is still in the file
    assert saved(d, path) == FILE and d.deleted == []
    assert [m.id for m in mel_edit.MelDocument(str(path)).mels] == ['rom-wn9', 'rom-wn10']
    d, path = document(tmp_path)
    d.delete_mel(d.mels[1])
    assert 'rom-wn10' not in saved(d, path, remove_deleted=True)


def test_an_empty_or_merged_mel_goes_at_once(tmp_path):
    d, path = document(tmp_path)
    black, bone = d.mels
    d.merge(black, bone)                           # nothing is lost
    empty = d.new_mel()
    d.delete_mel(empty)
    assert d.deleted == [] and 'rom-wn10' not in saved(d, path)


def test_a_new_mel_file(tmp_path):
    path = tmp_path / 'X.hand.mel.xml'
    d = mel_edit.create_mel_file(str(path), [['all'], ['and', 'with']])
    assert path.read_text(encoding='utf-8') == (
        '<?xml version="1.0" encoding="utf-8"?>\n<semantics>\n'
        '  <mel id="mel1">\n    <gl>all</gl>\n  </mel>\n'
        '  <mel id="mel2">\n    <gl>and</gl>\n    <gl>with</gl>\n  </mel>\n'
        '</semantics>\n')
    assert [(m.id, m.glosses) for m in read.read_mel_file(str(path))] == [
        ('mel1', ['all']), ('mel2', ['and', 'with'])]
    assert d.new_mel(['bone']).id == 'mel3'
    try:
        mel_edit.create_mel_file(str(path))
        assert False, 'overwrote the file'
    except FileExistsError:
        pass


def test_a_new_empty_mel_file(tmp_path):
    path = tmp_path / 'X.new.mel.xml'
    d = mel_edit.create_mel_file(str(path))
    assert d.mels == []
    d.new_mel(['water'])
    assert saved(d, path) == ('<?xml version="1.0" encoding="utf-8"?>\n<semantics>\n'
                              '  <mel id="mel1">\n    <gl>water</gl>\n  </mel>\n</semantics>\n')


def test_matching_agrees_with_a_run():
    settings = read.read_settings(os.path.abspath(os.path.join(PROJECTS, 'ROMANCE')),
                                  'ROMANCE', 'standard', mel_token='hand')
    lexicons = read.read_attested_lexicons(settings)
    mels = read.read_mel_file(settings.mel_filename)
    association = mel.compile_associated_mels(mels, utils.all_glosses(lexicons))
    matcher = mel_edit.MelMatcher(lexicons.values())
    for gloss in matcher.forms:
        assert set(matcher.mels_matching(gloss, mels)) == set(association.get(gloss, {}))
    assert sorted(matcher.unmatched()) == sorted(
        g for g in matcher.forms if not association.get(g))


def test_rematching_after_an_edit(tmp_path):
    d, path = document(tmp_path)
    black, bone = d.mels
    matcher = mel_edit.MelMatcher([RE.Lexicon('es', [
        RE.ModernForm('es', 'negro', 'black', 'es1'),
        RE.ModernForm('es', 'hueso', 'bone', 'es2'),
        RE.ModernForm('es', 'blanco', 'white', 'es3')])])
    for m in d.mels:
        matcher.update(m)
    assert matcher.unmatched() == ['white']
    d.add_gloss(black, 'white')
    matcher.update(black)
    assert matcher.unmatched() == [] and matcher.matches(black) == {'black', 'white'}
    d.delete_mel(black)
    matcher.update(black, deleted=True)
    assert sorted(matcher.unmatched()) == ['black', 'white']
    assert [f.glyphs for f in matcher.forms_of(matcher.matches(bone))] == ['hueso']
