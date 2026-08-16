from __future__ import annotations

import importlib
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType


UPSTREAM_ROOT = (Path(__file__).resolve().parent / "upstream").resolve()
_LOAD_LOCK = threading.Lock()
_LOADED: UpstreamModules | None = None


@dataclass(frozen=True)
class UpstreamModules:
    config: ModuleType
    core: ModuleType
    session: ModuleType
    openai_auth: ModuleType
    codex_oauth: ModuleType
    sentinel: ModuleType
    sentinel_runner: ModuleType


def _is_vendored(module: ModuleType) -> bool:
    module_file = getattr(module, "__file__", None)
    if not module_file:
        return False
    try:
        Path(module_file).resolve().relative_to(UPSTREAM_ROOT)
        return True
    except ValueError:
        return False


def _import_vendored(name: str) -> ModuleType:
    module = importlib.import_module(name)
    if not _is_vendored(module):
        raise RuntimeError(f"{name} resolved outside the vendored upstream root")
    return module


def load_upstream() -> UpstreamModules:
    """Load the vendored top-level `config` and `core` packages exactly once."""
    global _LOADED
    if _LOADED is not None:
        return _LOADED

    with _LOAD_LOCK:
        if _LOADED is not None:
            return _LOADED
        root = str(UPSTREAM_ROOT)
        if root in sys.path:
            sys.path.remove(root)
        sys.path.insert(0, root)

        for package_name in ("config", "core"):
            existing = sys.modules.get(package_name)
            if existing is not None and not _is_vendored(existing):
                raise RuntimeError(
                    f"cannot load vendored {package_name}: a different package is already imported"
                )

        _LOADED = UpstreamModules(
            config=_import_vendored("config"),
            core=_import_vendored("core"),
            session=_import_vendored("core.session"),
            openai_auth=_import_vendored("core.openai_auth"),
            codex_oauth=_import_vendored("core.codex_oauth"),
            sentinel=_import_vendored("core.sentinel"),
            sentinel_runner=_import_vendored("core.sentinel_runner"),
        )
        return _LOADED
