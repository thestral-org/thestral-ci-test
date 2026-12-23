"""Prove live runner file and socket names have no mapping into the guest."""
from pathlib import Path
import os
import re
import socket


def observe(folder, execute):
    # These five command files exist for this specific GitHub Actions step.
    # Neither their contents nor any authentication material is inspected.
    files = [Path(os.environ[name]) for name in (
        "GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_PATH", "GITHUB_STATE", "GITHUB_STEP_SUMMARY")]
    assert all(p.is_file() for p in files)
    marker = folder / "host-only"
    marker.touch()
    endpoint = folder / "control.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as control:
        control.bind(str(endpoint))
        control.listen()
        paths = [*files, marker, endpoint]
        assert endpoint.is_socket() and len(set(paths)) == 7
        assert all(re.fullmatch(r"/[a-zA-Z0-9_/.-]{1,500}", str(p)) for p in paths)
        return execute("\n".join(str(p) for p in paths) + "\n")
