"""File and candidate checks shared by the worker and trusted publisher."""

import hashlib
import io
import json
import re
import zipfile

MAX_CHANGES = 20
MAX_FILE_BYTES = 48 * 1024
_FILE = re.compile(r"(?:src/pilot_demo/|tests/)(?:[A-Za-z_][\w-]*/)*[A-Za-z_][\w-]*\.py", re.ASCII)
SHA = re.compile(r"[0-9a-f]{40}")


def allowed_path(name):
    return isinstance(name, str) and _FILE.fullmatch(name) is not None


def validate_changes(changes):
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CHANGES:
        raise ValueError("Expected a bounded list of code changes")
    names = set()
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"path", "content"}:
            raise ValueError("Each change must contain a path and UTF-8 content")
        name, content = change["path"], change["content"]
        if not allowed_path(name) or name in names:
            raise ValueError("Duplicate or disallowed code path")
        if not isinstance(content, str) or "\0" in content or len(content.encode()) > MAX_FILE_BYTES:
            raise ValueError("Code change is not a small text file")
        names.add(name)
    return changes


def read_candidate(bundle, commit):
    if not SHA.fullmatch(commit):
        raise ValueError("Invalid candidate commit")
    try:
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            if sorted(archive.namelist()) != ["manifest.json", "pilot.zip"]:
                raise ValueError("Unexpected files in the candidate artifact")
            if archive.getinfo("manifest.json").file_size > 4096 or archive.getinfo("pilot.zip").file_size > 2**20:
                raise ValueError("Candidate artifact exceeds the expected size")
            manifest = json.loads(archive.read("manifest.json"))
            content = archive.read("pilot.zip")
    except zipfile.BadZipFile as error:
        raise ValueError("Candidate artifact is not a valid ZIP") from error
    digest = hashlib.sha256(content).hexdigest()
    if manifest != {"commit": commit, "file": "pilot.zip", "sha256": digest}:
        raise ValueError("Candidate manifest or checksum does not match")
    return content, digest
