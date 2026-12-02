"""serialize.update_lexicon_in_place: what REgtk's Save does to a lexicon
file, for edited entries and for entries added in the GUI."""
import unicodedata

import read
import RE
import serialize

FILE = '''<?xml version="1.0" encoding="UTF-8"?>
<lexicon dialecte="es">
  <entry id="es1">
    <gl>I</gl>
    <spell>yo</spell>
    <hw>jo</hw>
  </entry>
  <entry id="es2.1">
    <gl>you</gl>
    <hw>tu</hw>
  </entry>
</lexicon>
'''


def setup(tmp_path, text=FILE):
    path = tmp_path / 'X.es.data.xml'
    path.write_text(text, encoding='utf-8')
    return str(path), read.read_lexicon(str(path))


def with_forms(lexicon, *extra):
    """lexicon as the GUI would hand it back: its forms, then rows added."""
    forms = [RE.ModernForm(f.language, f.glyphs, f.gloss, f.id) for f in lexicon.forms]
    forms += [RE.ModernForm(lexicon.language, glyphs, gloss, '') for glyphs, gloss in extra]
    return RE.Lexicon(lexicon.language, forms)


def test_added_entry_is_appended_like_the_others(tmp_path):
    path, old = setup(tmp_path)
    new = with_forms(old, ('el', 'he'))
    assert serialize.update_lexicon_in_place(path, old, new) == ['es3']
    assert new.forms[-1].id == 'es3'
    with open(path, encoding='utf-8') as f:
        assert f.read() == FILE.replace(
            '  </entry>\n</lexicon>',
            '  </entry>\n  <entry id="es3">\n    <gl>he</gl>\n    <hw>el</hw>\n  </entry>\n</lexicon>')
    assert [(f.glyphs, f.gloss, f.id) for f in read.read_lexicon(path).forms][-1] == \
        ('el', 'he', 'es3')


def test_saving_again_does_not_add_it_twice(tmp_path):
    path, old = setup(tmp_path)
    new = with_forms(old, ('el', 'he'))
    serialize.update_lexicon_in_place(path, old, new)
    again = with_forms(new)
    assert serialize.update_lexicon_in_place(path, new, again) == []
    again.forms[-1].gloss = 'he, him'
    assert serialize.update_lexicon_in_place(path, new, again) == ['es3']
    forms = read.read_lexicon(path).forms
    assert len(forms) == 3 and forms[-1].gloss == 'he, him'


def test_an_entry_repeating_an_existing_one_is_still_added(tmp_path):
    path, old = setup(tmp_path)
    new = with_forms(old, ('jo', 'I'))
    assert new == old          # Lexicon equality cannot tell them apart...
    assert serialize.update_lexicon_in_place(path, old, new) == ['es3']
    assert len(read.read_lexicon(path).forms) == 3   # ...but the file can


def test_several_new_entries_and_blank_rows(tmp_path):
    path, old = setup(tmp_path)
    new = with_forms(old, ('el', 'he'), ('', ''), ('', 'only a gloss'))
    assert serialize.update_lexicon_in_place(path, old, new) == ['es3', 'es4']
    assert new.forms[3].id == ''      # the blank row was skipped
    assert [(f.glyphs, f.gloss) for f in read.read_lexicon(path).forms][2:] == \
        [('el', 'he'), ('', 'only a gloss')]


def test_edits_and_additions_together(tmp_path):
    path, old = setup(tmp_path)
    new = with_forms(old, ('el', 'he'))
    new.forms[0].glyphs = 'ʝo'
    assert serialize.update_lexicon_in_place(path, old, new) == ['es1', 'es3']
    text = open(path, encoding='utf-8').read()
    assert '<hw>ʝo</hw>' in text and '<spell>yo</spell>' in text


def test_new_entry_in_a_decomposed_file_is_decomposed(tmp_path):
    nfd = unicodedata.normalize('NFD', 'ã')
    path, old = setup(tmp_path, FILE.replace('<hw>tu</hw>', f'<hw>t{nfd}</hw>'))
    serialize.update_lexicon_in_place(path, old, with_forms(old, ('mão', 'hand')))
    assert f'<hw>m{nfd}o</hw>' in open(path, encoding='utf-8').read()


def test_new_entry_ids():
    assert serialize._new_entry_id('es', ['es1', 'es100.1', 'es2']) == 'es101'
    assert serialize._new_entry_id('hawai', ['hawai.1', 'hawai.5']) == 'hawai.6'
    assert serialize._new_entry_id('x', ['a', 'b']) == 'x.1'
    assert serialize._new_entry_id('x', ['x.1']) == 'x.2'
    assert serialize._new_entry_id('x', []) == 'x.1'


DUPLICATE_IDS = FILE.replace('</lexicon>', '''  <entry id="es2.1">
    <gl>you</gl>
    <hw>bos</hw>
  </entry>
</lexicon>''')


def test_entries_sharing_an_id_are_left_alone(tmp_path):
    # ROMANCE and SLAVIC lexicons have entries with the same id; matching by
    # id alone wrote one's form over the other's
    path, old = setup(tmp_path, DUPLICATE_IDS)
    new = with_forms(old, ('el', 'he'))
    assert serialize.update_lexicon_in_place(path, old, new) == ['es3']
    assert [(f.glyphs, f.id) for f in read.read_lexicon(path).forms] == [
        ('jo', 'es1'), ('tu', 'es2.1'), ('bos', 'es2.1'), ('el', 'es3')]


def test_editing_one_of_two_entries_sharing_an_id(tmp_path):
    path, old = setup(tmp_path, DUPLICATE_IDS)
    new = with_forms(old)
    new.forms[2].glyphs = 'βos'
    assert serialize.update_lexicon_in_place(path, old, new) == ['es2.1']
    assert [f.glyphs for f in read.read_lexicon(path).forms] == ['jo', 'tu', 'βos']


def test_rows_in_another_order_change_nothing(tmp_path):
    path, old = setup(tmp_path, DUPLICATE_IDS)
    before = open(path, encoding='utf-8').read()
    new = with_forms(old)
    new.forms.reverse()          # the GUI sorted the rows
    assert serialize.update_lexicon_in_place(path, old, new) == []
    assert open(path, encoding='utf-8').read() == before


def test_a_form_whose_id_the_file_lacks_keeps_it(tmp_path):
    path, old = setup(tmp_path)
    new = with_forms(old)
    new.forms.append(RE.ModernForm('es', 'el', 'he', 'es77'))
    assert serialize.update_lexicon_in_place(path, old, new) == ['es77']
    assert read.read_lexicon(path).forms[-1].id == 'es77'


def test_lexicon_with_no_entries(tmp_path):
    path, old = setup(tmp_path, '<lexicon dialecte="es">\n</lexicon>\n')
    new = with_forms(old, ('el', 'he'))
    assert serialize.update_lexicon_in_place(path, old, new) == ['es.1']
    assert [(f.glyphs, f.id) for f in read.read_lexicon(path).forms] == [('el', 'es.1')]


# ---- rows deleted in the lexicon editor ------------------------------------

def without(lexicon, *indices):
    new = with_forms(lexicon)
    new.forms = [f for i, f in enumerate(new.forms) if i not in indices]
    return new


def test_deleted_forms():
    old = RE.Lexicon('es', [RE.ModernForm('es', 'jo', 'I', 'es1'),
                            RE.ModernForm('es', 'tu', 'you', 'es2'),
                            RE.ModernForm('es', 'bos', 'you', 'es2'),
                            RE.ModernForm('es', 'new', '', '')])
    assert serialize.deleted_forms(old, without(old, 1)) == [old.forms[1]]
    assert serialize.deleted_forms(old, without(old, 2)) == [old.forms[2]]
    edited = with_forms(old)
    edited.forms[0].glyphs = 'ʝo'          # edited, not deleted
    edited.forms.pop(3)                     # never saved: not counted
    assert serialize.deleted_forms(old, edited) == []


def test_deleted_rows_are_kept_unless_asked(tmp_path):
    path, old = setup(tmp_path)
    before = open(path, encoding='utf-8').read()
    assert serialize.update_lexicon_in_place(path, old, without(old, 0)) == []
    assert open(path, encoding='utf-8').read() == before


def test_deleted_rows_are_removed_when_asked(tmp_path):
    path, old = setup(tmp_path)
    assert serialize.update_lexicon_in_place(path, old, without(old, 1),
                                             remove_deleted=True) == ['es2.1']
    with open(path, encoding='utf-8') as f:   # the last entry: no stray indent
        assert f.read() == FILE.replace(
            '  <entry id="es2.1">\n    <gl>you</gl>\n    <hw>tu</hw>\n  </entry>\n', '')


def test_removing_one_of_two_entries_sharing_an_id(tmp_path):
    path, old = setup(tmp_path, DUPLICATE_IDS)
    serialize.update_lexicon_in_place(path, old, without(old, 1), remove_deleted=True)
    assert [(f.glyphs, f.id) for f in read.read_lexicon(path).forms] == [
        ('jo', 'es1'), ('bos', 'es2.1')]


def test_entries_the_gui_never_had_are_kept(tmp_path):
    path, old = setup(tmp_path)
    # an entry added to the file outside the GUI after it was read
    with open(path, encoding='utf-8') as f:
        text = f.read()
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text.replace('</lexicon>', '<entry id="es9"><gl>x</gl><hw>x</hw></entry>\n</lexicon>'))
    serialize.update_lexicon_in_place(path, old, without(old, 0), remove_deleted=True)
    assert [f.id for f in read.read_lexicon(path).forms] == ['es2.1', 'es9']
