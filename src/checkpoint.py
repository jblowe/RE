"""Checkpoints: the lexicons and the parameter tree, pickled, so that work in
REgtk can be saved as it is and taken up again.

A checkpoint holds the program's own objects, so one made by another
version of the program may not fit the code that loads it. Each checkpoint
records CHECKPOINT_VERSION, and one with another version is refused.
Increase it when a change to the classes a checkpoint holds (those of RE:
forms, lexicons, tables, the canon) would leave older checkpoints'
objects unusable, e.g. when an attribute is added."""
import pickle

# 1: checkpoints made before versions were recorded (to 2026-12-02)
CHECKPOINT_VERSION = 2


class InvalidCheckpoint(Exception):
    """A file that cannot be loaded as a checkpoint; the message says why."""


# All the data needed to reconstruct a Checkpoint.
class CheckpointData:
    def __init__(self, lexicons, parameter_tree):
        self.lexicons = lexicons
        self.parameter_tree = parameter_tree
        self.version = CHECKPOINT_VERSION

def save_checkpoint_to_path(path, checkpoint_data):
    with open(path, 'wb') as f:
        pickle.dump(checkpoint_data, f)
    return path

def load_checkpoint_from_path(path):
    """The CheckpointData in path. Raises InvalidCheckpoint if the file is
    not a checkpoint, is damaged, or was made by another version of the
    program (and OSError if it cannot be read)."""
    with open(path, 'rb') as f:
        try:
            checkpoint_data = pickle.load(f)
        except Exception as e:   # not a pickle, cut short, classes since renamed, ...
            raise InvalidCheckpoint(
                f'It is not a checkpoint, or it is damaged ({type(e).__name__}: {e}).') from e
    if not isinstance(checkpoint_data, CheckpointData):
        raise InvalidCheckpoint('It is not a checkpoint.')
    version = getattr(checkpoint_data, 'version', 1)   # unpickling skips __init__
    if version != CHECKPOINT_VERSION:
        raise InvalidCheckpoint(
            f'It was made by {"an older" if version < CHECKPOINT_VERSION else "a newer"} '
            f'version of the Reconstruction Engine, whose checkpoints this version '
            f'cannot load (checkpoint format {version}; this version reads format '
            f'{CHECKPOINT_VERSION}).')
    return checkpoint_data
