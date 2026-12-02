"""Add projects already on disk to projects.toml -- what REgtk's Import
Project dialog does.

A folder is an RE project if it holds lexicons, files named
NAME.<lang>.data.xml (or <lang>.data.xml). Importing it adds one line to
projects.toml naming the folder; its files stay where they are and are not
changed, except that a project with no table of correspondences gets an
empty one (NAME.standard.correspondences.xml, as New Project makes), since
a project cannot be opened without one.

The user may pick a project's folder or a folder holding several projects
(e.g. a repository of private projects); then each folder in it that is a
project is offered.
"""
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import new_project
import projects
from utils import find_candidates, list_attested_languages


@dataclass
class FoundProject:
    """A project folder, as the Import Project dialog lists it."""
    directory: str
    name: str                          # suggested name: the folder's
    languages: List[str]               # those with lexicons
    tables: List[str]                  # tables of correspondences
    mels: List[str]
    registered_as: Optional[str] = None   # already in projects.toml


def _registry() -> Dict[str, str]:
    return projects.get_dirs() or {}


def _same_folder(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def registered_name(directory: str, registry=None) -> Optional[str]:
    """The name directory is registered under in projects.toml, if any (the
    same folder by another path, e.g. through a symbolic link, counts)."""
    registry = _registry() if registry is None else registry
    for name, path in registry.items():
        if _same_folder(path, directory):
            return name
    return None


def _languages(directory: str) -> List[str]:
    try:
        return list_attested_languages(directory)
    except OSError:          # unreadable, or not a folder
        return []


def is_project(directory: str) -> bool:
    return os.path.isdir(directory) and bool(_languages(directory))


def suggest_name(directory: str, taken) -> str:
    """A name for the project in directory: the folder's name, made usable
    as a project name, and numbered if it is taken."""
    base = os.path.basename(os.path.normpath(directory))
    base = re.sub(r'[^\w-]+', '_', base).strip('_') or 'project'
    name, n = base, 2
    while name in taken:
        name, n = f'{base}_{n}', n + 1
    return name


def find_projects(directory: str) -> List[FoundProject]:
    """The projects in directory: directory itself if it is a project, or
    else each folder in it that is one."""
    directory = os.path.abspath(os.path.expanduser(directory))
    if not os.path.isdir(directory):
        return []
    if is_project(directory):
        folders = [directory]
    else:
        try:
            names = sorted(os.listdir(directory), key=str.casefold)
        except OSError:
            names = []
        folders = [os.path.join(directory, name) for name in names
                   if not name.startswith('.')
                   and is_project(os.path.join(directory, name))]
    registry = _registry()
    taken = set(registry)
    found = []
    for folder in folders:
        registered = registered_name(folder, registry)
        name = registered or suggest_name(folder, taken)
        taken.add(name)
        found.append(FoundProject(
            directory=folder, name=name, languages=_languages(folder),
            tables=find_candidates(folder, 'correspondences.xml', name),
            mels=find_candidates(folder, 'mel.xml', name),
            registered_as=registered))
    return found


def check_import(chosen: List[Tuple[str, str]]) -> Optional[str]:
    """Why these (name, folder) pairs cannot be added to projects.toml, or
    None."""
    if not chosen:
        return 'Choose a project to add.'
    registry = _registry()
    seen = set()
    for name, directory in chosen:
        problem = new_project.check_name(name)
        if problem:
            return problem
        if name in registry:
            return f'A project called "{name}" already exists.'
        if name in seen:
            return f'Two projects are called "{name}".'
        seen.add(name)
        if not is_project(directory):
            return f'{directory} holds no lexicons (*.data.xml).'
        other = registered_name(directory, registry)
        if other:
            return f'{directory} is already in the list, as {other}.'
    return None


def import_projects(chosen: List[Tuple[str, str]]) -> List[str]:
    """Add each (name, folder) to projects.toml, giving a project with no
    table of correspondences an empty one. Returns the files written."""
    problem = check_import(chosen)
    if problem:
        raise ValueError(problem)
    written = []
    try:
        for name, directory in chosen:
            if not find_candidates(directory, 'correspondences.xml', name):
                path = os.path.join(directory, new_project.correspondences_filename(name))
                new_project.write_empty_correspondences(path, name, _languages(directory))
                written.append(path)
    except BaseException:
        for path in written:
            if os.path.exists(path):
                os.remove(path)
        raise
    for name, directory in chosen:
        projects.add_project(name, directory)
    return written
