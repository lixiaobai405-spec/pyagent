"""Path helpers for read-only project inspection."""

import os
import stat
import subprocess


def is_link(path, info=None):
    if info is None:
        try:
            info = path.lstat()
        except OSError:
            return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def git_files(directory, pathspec=None, *, literal=False):
    """List tracked and visible untracked paths, relative to directory."""
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(LC_ALL="C", GIT_OPTIONAL_LOCKS="0")
    command = ["git", "-c", "core.fsmonitor=false"]
    if literal:
        command.append("--literal-pathspecs")
    command.extend(["ls-files", "--cached", "--others", "--exclude-standard", "-z", "--"])
    if pathspec is not None:
        command.append(pathspec)
    try:
        result = subprocess.run(command, cwd=directory, env=env, capture_output=True, timeout=4, check=False)
    except FileNotFoundError:
        if any((parent / ".git").exists() for parent in (directory, *directory.parents)):
            raise ValueError("Git is required to apply ignore rules in this repository") from None
        return None
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Could not list files with Git") from None
    if b"not a git repository" in result.stderr and result.returncode != 0:
        return None
    if result.returncode != 0:
        raise ValueError("Could not list files with Git")
    names = {os.fsdecode(name) for name in result.stdout.split(b"\0") if name}
    return sorted(names, key=lambda name: (name.count("/"), name))
