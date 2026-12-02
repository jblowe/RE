"""Checkpoints (REgtk's File > Create/Load Checkpoint) pickle the lexicons
and the parameter tree. A ModernForm's attested_support holds the form
itself, which pickle and deepcopy could not restore until ModernForm got a
__reduce__."""
import copy
import os
import pickle

import pytest

import checkpoint
import read
import RE

ROMANCE = os.path.join(os.path.dirname(__file__), '..', 'projects', 'ROMANCE')


def test_a_modern_form_survives_pickle_and_deepcopy():
    form = RE.ModernForm('es', 'agwa', 'water', 'es1')
    form.failure_reasons = ['a reason']
    for again in (pickle.loads(pickle.dumps(form)), copy.deepcopy(form)):
        assert again == form and again is not form
        assert (again.id, again.failure_reasons) == ('es1', ['a reason'])
        assert again.attested_support == frozenset([again])
        assert next(iter(again.attested_support)) is again


def test_deepcopy_of_a_reconstruction_with_its_forms():
    # as RE.make_set does
    forms = [RE.ModernForm('es', 'agwa', 'water', 'es1'),
             RE.ModernForm('it', 'akkwa', 'water', 'it1')]
    proto = RE.ProtoForm('P', [], forms, frozenset(forms), None)
    again = copy.deepcopy(proto)
    assert again.supporting_forms == forms
    assert again.attested_support == frozenset(again.supporting_forms)


def test_checkpoint_round_trip(tmp_path):
    settings = read.read_settings(os.path.abspath(ROMANCE), 'ROMANCE', 'standard')
    lexicons = read.read_attested_lexicons(settings)
    tree = RE.parameter_tree_from_settings(settings, None)
    path = str(tmp_path / 'ROMANCE.rechk')
    checkpoint.save_checkpoint_to_path(path, checkpoint.CheckpointData(lexicons, tree))

    loaded = checkpoint.load_checkpoint_from_path(path)
    assert loaded.lexicons.keys() == lexicons.keys()
    for language, lexicon in lexicons.items():
        assert ([(f.glyphs, f.gloss, f.id) for f in loaded.lexicons[language].forms]
                == [(f.glyphs, f.gloss, f.id) for f in lexicon.forms])
        assert all(f in f.attested_support for f in loaded.lexicons[language].forms)
    [(name, parameters)] = tree.items()
    assert ([c.id for c in loaded.parameter_tree[name].table.correspondences]
            == [c.id for c in parameters.table.correspondences])


# ---- files that are not valid checkpoints ------------------------------------

def checkpoint_file(tmp_path, data):
    path = str(tmp_path / 'x.rechk')
    with open(path, 'wb') as f:
        pickle.dump(data, f)
    return path


def refused(path):
    with pytest.raises(checkpoint.InvalidCheckpoint) as e:
        checkpoint.load_checkpoint_from_path(path)
    return str(e.value)


def small_checkpoint():
    return checkpoint.CheckpointData(
        {'es': RE.Lexicon('es', [RE.ModernForm('es', 'agwa', 'water', 'es1')])}, {})


def test_a_checkpoint_records_its_version(tmp_path):
    loaded = checkpoint.load_checkpoint_from_path(checkpoint_file(tmp_path, small_checkpoint()))
    assert loaded.version == checkpoint.CHECKPOINT_VERSION


def test_not_a_pickle(tmp_path):
    path = tmp_path / 'x.rechk'
    path.write_text('<lexicon dialecte="es"/>\n')
    assert 'not a checkpoint, or it is damaged' in refused(str(path))


def test_cut_short(tmp_path):
    path = checkpoint_file(tmp_path, small_checkpoint())
    with open(path, 'r+b') as f:
        f.truncate(os.path.getsize(path) // 2)
    assert 'damaged' in refused(path)


def test_something_else_pickled(tmp_path):
    assert refused(checkpoint_file(tmp_path, {'lexicons': {}})) == 'It is not a checkpoint.'


def test_made_before_versions_were_recorded(tmp_path):
    # as the checkpoints of 2025 are
    old = small_checkpoint()
    del old.version
    assert 'an older version' in refused(checkpoint_file(tmp_path, old))


def test_made_by_a_newer_version(tmp_path):
    new = small_checkpoint()
    new.version = checkpoint.CHECKPOINT_VERSION + 1
    assert 'a newer version' in refused(checkpoint_file(tmp_path, new))
