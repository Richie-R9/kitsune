"""Compare a signed download with a fresh build. Zen must still verify the actual signature."""

import argparse
import hashlib
from pathlib import Path
import tempfile
import zipfile

from build_extension import build, project_version

SIGNATURE_FILES = {"META-INF/cose.manifest", "META-INF/cose.sig", "META-INF/manifest.mf",
                   "META-INF/mozilla.sf", "META-INF/mozilla.rsa"}


def compare(signed, source):
    expected = {p.relative_to(source).as_posix(): p for p in source.rglob("*") if p.is_file()}
    with zipfile.ZipFile(signed) as archive:
        names = set(archive.namelist())
        if len(names) != len(archive.namelist()) or names != set(expected) | SIGNATURE_FILES:
            raise ValueError("File list differs from the reviewed package and expected signature files")
        for name, original in expected.items():
            wanted = original.read_bytes()
            # Mozilla's packaging step can strip the final newline of manifest.json.
            if name == "manifest.json" and archive.getinfo(name).file_size == len(wanted) - 1:
                wanted = wanted.removesuffix(b"\n")
            if archive.getinfo(name).file_size != len(wanted) or archive.read(name) != wanted:
                raise ValueError(f"Payload mismatch in {name}")
    return hashlib.sha256(signed.read_bytes()).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xpi", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        source = build("background", Path(temp, "clean"), project_version())
        print(compare(args.xpi, source))
