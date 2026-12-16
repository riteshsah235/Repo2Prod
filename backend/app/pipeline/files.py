"""Fast, pruned file walks.

``Path.rglob("*")`` descends into every folder (a committed ``node_modules`` or ``vendor``
can hold 100,000 files) and only then lets the caller drop the paths it does not want. On a
small CPU that walk holds the interpreter for minutes, and in the embedded worker it froze
the website while a big multi-language repository was cloned or analysed. These helpers
never enter the skipped folders, never follow symlinks, and return paths in a stable order.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path


def _sort_key(rel: str) -> tuple[str, ...]:
    return tuple(rel.split("/"))


def iter_files(
    root: Path,
    *,
    skip_dirs: set[str] | frozenset[str] = frozenset(),
    skip_hidden_dirs: bool = False,
    skip_dir: Callable[[str], bool] | None = None,
) -> Iterator[tuple[str, Path]]:
    """Yield ``(relative posix path, path)`` for regular files under ``root``.

    Folders named in ``skip_dirs``, hidden folders (when ``skip_hidden_dirs``) and folders
    for which ``skip_dir(name)`` is true are pruned before the walk enters them. Symlinks are
    neither followed nor returned.
    """
    root = Path(root)
    if not root.is_dir():
        return
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        base = root / rel_dir if rel_dir else root
        try:
            entries = sorted(os.scandir(base), key=lambda e: e.name)
        except OSError:
            continue
        subdirs: list[str] = []
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    name = entry.name
                    if (
                        name in skip_dirs
                        or (skip_hidden_dirs and name.startswith("."))
                        or (skip_dir is not None and skip_dir(name))
                    ):
                        continue
                    subdirs.append(rel)
                elif entry.is_file(follow_symlinks=False):
                    yield rel, Path(entry.path)
            except OSError:
                continue
        # Depth-first in name order, like sorted(rglob) on path parts.
        stack.extend(reversed(subdirs))


def list_files(root: Path, **kwargs) -> list[tuple[str, Path]]:
    """``iter_files`` sorted by path parts (the order ``sorted(root.rglob('*'))`` gives)."""
    return sorted(iter_files(root, **kwargs), key=lambda item: _sort_key(item[0]))


def iter_symlinks(root: Path) -> Iterator[Path]:
    """Every symlink under ``root``, in every folder (none are skipped: this is for safety)."""
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames + filenames:
            path = Path(dirpath, name)
            if path.is_symlink():
                yield path
