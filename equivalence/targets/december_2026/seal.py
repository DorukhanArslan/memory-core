"""Authenticate the source loader's observed file bytes against Git objects and locked npm archives."""

import base64
import hashlib
import json
from collections import defaultdict
import subprocess
import tarfile


def wire(value):
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def seal(upstream, installed_package, cache, release_archive, native):
    for name, checksum in native["sources"].items():
        git_bytes = subprocess.check_output(["git", "-C", upstream, "show", "HEAD:" + name])
        if digest(git_bytes) != checksum or digest((upstream / name).read_bytes()) != checksum:
            raise ValueError("Source differs from current release commit: " + name)
    install = installed_package.parent.parent
    lock = json.loads((install / "package-lock.json").read_bytes())["packages"]
    archive_inputs = defaultdict(dict)
    for relative, expected in native["installed"].items():
        full = installed_package.parent / relative
        if digest(full.read_bytes()) != expected:
            raise ValueError("Loaded dependency changed: " + relative)
        for ancestor in full.parents:
            owner = ancestor.relative_to(install).as_posix()
            if owner in lock and owner.startswith("node_modules/"):
                # npm embeds bundled dependencies in their parent's signed archive.
                if lock[owner].get("inBundle") and "integrity" not in lock[owner]:
                    continue
                archive_inputs[owner][full.relative_to(ancestor).as_posix()] = expected
                break
        else:
            raise ValueError("No lock entry for " + relative)
    packages = {}
    for owner, files in sorted(archive_inputs.items()):
        entry = lock[owner]
        algorithm, encoded = entry["integrity"].split("-", 1)
        if algorithm != "sha512":
            raise ValueError("Unknown package integrity for " + owner)
        expected_sha512 = base64.b64decode(encoded, validate=True).hex()
        if owner == "node_modules/openclaw":
            archive = release_archive
        else:
            archive = (
                cache
                / "_cacache/content-v2/sha512"
                / expected_sha512[:2]
                / expected_sha512[2:4]
                / expected_sha512[4:]
            )
        with archive.open("rb") as source:
            if hashlib.file_digest(source, "sha512").hexdigest() != expected_sha512:
                raise ValueError("Registry archive differs: " + owner)
        # npm establishes the top directory at extraction; a few registries use a non-package prefix.
        seen = set()
        with tarfile.open(archive, "r|gz") as tar:
            for member in tar:
                name = member.name.partition("/")[2]
                if name in files:
                    if (
                        name in seen
                        or not member.isfile()
                        or digest(tar.extractfile(member).read()) != files[name]
                    ):
                        raise ValueError(
                            "Module differs from authenticated archive: " + owner + "/" + name
                        )
                    seen.add(name)
        if seen != files.keys():
            raise ValueError("Incomplete archive verification: " + str(files.keys() - seen))
        packages[owner] = {
            "version": entry["version"],
            "integrity": entry["integrity"],
            "loadedFiles": len(files),
        }
    return {
        "loadedGitSources": native["sources"],
        "loadedPackageFileCount": len(native["installed"]),
        "loadedPackageFilesSha256": digest(wire(native["installed"])),
        "packages": packages,
    }
