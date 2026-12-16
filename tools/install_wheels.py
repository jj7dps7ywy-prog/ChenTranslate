"""Finish one local, pinned Windows runtime in a fresh staging directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import tempfile
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import urlopen
from zipfile import ZipFile


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def get_wheel(item, cache, offline):
    target = cache / item["file"]
    if not target.is_file():
        if offline:
            raise FileNotFoundError(f"Offline cache is missing {target.name}")
        if not item["url"].startswith("https://files.pythonhosted.org/"):
            raise ValueError("Unexpected wheel host")
        print("Downloading", target.name, flush=True)
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as output:
            temp = Path(output.name)
        try:
            for attempt in range(3):
                try:
                    with urlopen(item["url"], timeout=90) as response, temp.open("wb") as output:
                        shutil.copyfileobj(response, output, 1 << 20)
                    break
                except (URLError, TimeoutError, ConnectionError) as error:
                    if attempt == 2 or isinstance(error, HTTPError) and error.code < 500:
                        raise
                    sleep(2 ** attempt)
            if temp.stat().st_size != item["bytes"] or digest(temp) != item["sha256"]:
                raise ValueError(f"Download hash mismatch: {target.name}")
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    if target.stat().st_size != item["bytes"] or digest(target) != item["sha256"]:
        raise ValueError(f"Cache hash mismatch: {target.name}. Remove this one file and retry.")
    return target


def safe_member(name):
    path = PurePosixPath(name)
    if (not path.parts or path.is_absolute() or PureWindowsPath(name).drive or
            "\\" in name or any(part in (".", "..") or ":" in part or part.endswith((" ", ".")) or
            os.path.isreserved(part) for part in path.parts)):
        raise ValueError(f"Unexpected archive path: {name}")
    return path


def install_wheel(wheel, runtime):
    packages = runtime / "Lib/site-packages"
    with ZipFile(wheel) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            path = safe_member(entry.filename)
            target = packages / path
            if path.parts[0].endswith(".data"):
                group = path.parts[1]
                if group in ("purelib", "platlib"):
                    target = packages.joinpath(*path.parts[2:])
                elif group == "data":
                    target = runtime.joinpath(*path.parts[2:])
                elif group in ("headers", "scripts"):
                    continue
                else:
                    raise ValueError(f"Unsupported wheel layout: {path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open("xb") as output:
                shutil.copyfileobj(source, output, 1 << 20)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    here = Path(__file__).resolve().parent
    release = here.parent
    runtime = args.runtime.resolve()
    lock = json.loads((here / "runtime-lock.json").read_text(encoding="utf-8"))
    for item in lock["wheels"]:
        install_wheel(get_wheel(item, args.cache, args.offline), runtime)
    (runtime / "python313._pth").write_bytes(b"python313.zip\r\n.\r\nLib\\site-packages\r\n..\r\n")
    shutil.copytree(release / "vendor/llama", runtime / "llama")
    for line in (here / "critical.sha256").read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        rel = safe_member(name)
        file = (runtime.joinpath(*rel.parts[1:]) if rel.parts[0] == "runtime"
                else release / "App" / rel)
        if digest(file) != expected:
            raise ValueError(f"Runtime or model hash mismatch: {name}")
    print("All critical application files verified.", flush=True)


if __name__ == "__main__":
    main()
