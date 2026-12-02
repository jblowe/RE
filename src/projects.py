import os

try:
    import tomllib
except ImportError:
    import tomli as tomllib


def _config_path() -> str:
    here = os.path.abspath(os.path.dirname(__file__))
    return os.path.join(here, '..', 'projects.toml')


def _resolve_config(cfg: str) -> str:
    """The registry file to read: *cfg* if it exists, else the checked-in
    projects.toml.example beside it (a fresh clone or CI has no projects.toml,
    which is git-ignored). Returns *cfg* itself when neither exists."""
    if os.path.isfile(cfg):
        return cfg
    example = cfg + '.example'
    return example if os.path.isfile(example) else cfg


def _normalize_path(path_value: str, base_dir: str) -> str:
    p = os.path.expandvars(os.path.expanduser(path_value))
    if not os.path.isabs(p):
        p = os.path.normpath(os.path.join(base_dir, p))
    return os.path.abspath(p)


def get_dirs(root: str = 'projects'):
    """Return a mapping of project label -> directory path.

    Primary source is projects.toml at repo root; when that is absent the
    projects.toml.example beside it is used instead.
    """
    cfg = _resolve_config(_config_path())
    try:
        if os.path.isfile(cfg):
            base_dir = os.path.abspath(os.path.dirname(cfg))
            with open(cfg, 'rb') as f:
                m = tomllib.load(f)
            return {k: _normalize_path(v, base_dir) for k, v in m.items()}
    except Exception:
        raise Exception(f'Could not find or perhaps parse {cfg}')


def _toml_string(s: str) -> str:
    """s as a TOML basic string, quotes included."""
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'


def add_project(name: str, directory: str) -> None:
    """Register project *name* at *directory* in projects.toml.

    The entry is appended, so the comments and layout of an existing
    projects.toml are kept. When there is no projects.toml yet, it is started
    from projects.toml.example, so the projects listed until now stay listed.
    A directory inside the repository is written relative to it, as the
    example does; any other directory is written as given. The key is always
    quoted, so a name is never read as a dotted (nested) key."""
    global projects
    cfg = _config_path()
    if name in (get_dirs() or {}):
        raise ValueError(f"A project named '{name}' is already registered")
    if os.path.isfile(cfg):
        with open(cfg, encoding='utf-8') as f:
            text = f.read()
    elif os.path.isfile(cfg + '.example'):
        with open(cfg + '.example', encoding='utf-8') as f:
            text = f.read()
    else:
        text = ''
    if text and not text.endswith('\n'):
        text += '\n'
    repo_root = os.path.abspath(os.path.dirname(cfg))
    directory = os.path.abspath(directory)
    if directory.startswith(repo_root + os.sep):
        path = os.path.relpath(directory, repo_root).replace(os.sep, '/')
    else:
        path = directory
    text += f'{_toml_string(name)} = {_toml_string(path)}\n'
    with open(cfg, 'w', encoding='utf-8') as f:
        f.write(text)
    projects = get_dirs('projects')


def find_path(root: str, path: str):
    """Resolve a project label to a directory.

    root is kept for backward compatibility with older callers.
    """
    projects_map = get_dirs(root)
    if path == 'all':
        return projects_map
    if path in projects_map:
        resolved = projects_map[path]
        if not os.path.isdir(resolved):
            raise Exception(f"Project '{path}' path does not exist: {resolved}")
        return resolved
    raise Exception("project not found.")


# keep legacy module-level vars
projects = get_dirs('projects')
