"""Collect a bounded proposal from the Codex checkout without publishing it."""

import argparse
import json
import subprocess
from pathlib import Path

from automation.policy import MAX_CHANGES, MAX_FILE_BYTES, allowed_path


def git(worktree, *args):
    return subprocess.check_output(["git", "-C", str(worktree), *args])


def collect(worktree, base):
    if git(worktree, "rev-parse", "HEAD").decode().strip() != base:
        raise ValueError("Agent changed the approved base commit")
    # Include tracked modifications and new files without touching the Git index.
    tracked = git(worktree, "diff", "--name-only", "--no-renames", "-z", base)
    new = git(worktree, "ls-files", "--others", "--exclude-standard", "-z")
    names = sorted(set((tracked + new).decode().split("\0")) - {""})
    if not 1 <= len(names) <= MAX_CHANGES or not all(map(allowed_path, names)):
        raise ValueError("Agent changes are empty or outside the pilot source and test paths")
    changes = []
    for name in names:
        path = worktree / name
        if path.resolve() != path or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError(f"Agent output is not a small regular file: {name}")
        changes.append({"path": name, "content": path.read_text(encoding="utf-8")})
    return changes


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("worktree", type=Path)
    parser.add_argument("base")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    changes = collect(args.worktree.resolve(), args.base)
    args.destination.write_text(json.dumps(changes, ensure_ascii=False), encoding="utf-8")
