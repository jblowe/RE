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
