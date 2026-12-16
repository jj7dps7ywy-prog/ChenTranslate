"""Assemble the public Windows preview in a new directory (Python 3.11+)."""
import argparse
from contextlib import ExitStack
from hashlib import file_digest
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
NAME = "ChenTranslate-1.0.0.2-preview-win-x64"
WORKERS = (
    "translate.py", "english_ocr.py", "screen_symbols.py", "screen_terms.py",
    "minecraft_locale.py", "minecraft_placements.py", "offline_models.py",
    "model_fidelity.py", "fidelity_checks.py", "fidelity_recovery.py",
    "procedural_fidelity.py", "translation_structure.py", "source_fact_spans.py",
    "candidate_layout.py", "source_web_spans.py", "source_technical_spans.py",
    "capture/window_selection_capture.py",
)
OCR = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/"
GGUF = "https://huggingface.co/IndexTeam/Index-Translate-2B-GGUF/resolve/3a0eca6ce931d88d00614d427ab3ed8ff0743902/Index-Translate-2B.Q6_K.gguf"
RUNNER = "https://github.com/ggml-org/llama.cpp/releases/download/b11193/llama-b11193-bin-win-vulkan-x64.zip"
ARGOS = "https://argos-net.com/v1/translate-en_zh-1_9.argosmodel"


def checksum(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def inventory(name):
    return {line[66:]: line[:64] for line in (TOOLS / name).read_text(encoding="utf-8").splitlines()}


def write_inventory(path, entries):
    path.write_bytes("".join(f"{sha}  {name}\n" for name, sha in sorted(entries.items())).encode("utf-8"))


def download(url, destination):
    print("Fetching", url.rsplit("/", 1)[1], flush=True)
    with urlopen(url, timeout=120) as source, destination.open("xb") as target:
        shutil.copyfileobj(source, target, 1 << 20)


def include_assets(source_app, package, scratch):
    files = inventory("assets.sha256")
    with ExitStack() as stack:
        archives = {}
        for name, sha in files.items():
            path = Path(name)
            runner = name.startswith("runtime/llama/")
            dest = package / ("vendor/llama" if runner else "App") / (path.name if runner else path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if source_app:
                source = source_app / path
                if runner and not source.is_file():
                    source = source_app.parent / "vendor/llama" / path.name
                shutil.copyfile(source, dest)
            elif name.startswith("licenses/"):
                shutil.copyfile(ROOT / "third_party" / path.name, dest)
            elif name == "models/english-ocr/LICENSE":
                shutil.copyfile(ROOT / "third_party/RapidOCR.txt", dest)
            elif path.suffix in (".gguf", ".onnx"):
                url = GGUF if path.suffix == ".gguf" else OCR + ("det/" if "_det_" in path.name else "rec/") + path.name
                download(url, dest)
            else:
                family = "llama" if runner else "argos"
                if family not in archives:
                    tmp = scratch / (family + ".zip")
                    download(RUNNER if runner else ARGOS, tmp)
                    if runner and checksum(tmp) != "a106346b30d79883626bd9cf9f0d787ff949eeaf3feaf6a4f31d41a2ecf9086b":
                        raise ValueError("llama.cpp release checksum mismatch")
                    archives[family] = stack.enter_context(ZipFile(tmp))
                archive = archives[family]
                member = path.name if runner else path.relative_to("models/translate-en_zh-1_9").as_posix()
                names = [n for n in archive.namelist() if n == member or n == "translate-en_zh-1_9/" + member]
                if len(names) != 1 or archive.getinfo(names[0]).file_size > 256 * 1024**2:
                    raise ValueError(f"Missing or ambiguous upstream archive entry: {name}")
                with archive.open(names[0]) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
            if checksum(dest) != sha:
                raise ValueError(f"Upstream file SHA-256 mismatch: {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, help="reuse an unpacked preview's App folder; default fetches upstream assets")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--zip", action="store_true", help="also create a GitHub Release asset and its checksum")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    package = out / NAME
    zip_path = out / (NAME + ".zip")
    sums = out / "SHA256SUMS.txt"
    if package.exists() or (args.zip and (zip_path.exists() or sums.exists())):
        raise FileExistsError("Choose a new output path to avoid overwriting an existing build.")
    with TemporaryDirectory(dir=out, prefix=".chen-build-") as temp:
        scratch = Path(temp)
        stage = scratch / NAME
        (stage / "tools").mkdir(parents=True)
        include_assets(args.assets.resolve() if args.assets else None, stage, scratch)
        critical = inventory("critical-deps.sha256")
        for name in WORKERS:
            dest = stage / "App" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
            critical[name] = checksum(dest)
        manifest = stage / "tools/critical.sha256"
        write_inventory(manifest, critical)
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(ROOT / "build.ps1"),
                        "-OutputPath", str(stage / "App/ChenTranslate.exe"),
                        "-ReleaseIntegrityManifest", str(manifest)], check=True)
        for name in ("Prepare.cmd", "Prepare.ps1"):
            shutil.copyfile(TOOLS / name, stage / name)
        for name in ("install_wheels.py", "runtime-lock.json"):
            shutil.copyfile(TOOLS / name, stage / "tools" / name)
        for name in ("LICENSE", "NOTICE", "THIRD_PARTY.md"):
            shutil.copyfile(ROOT / name, stage / name)
        for name in ("USAGE.md", "QUALITY.md"):
            shutil.copyfile(ROOT / "docs" / name, stage / name)
        shutil.copyfile(ROOT / "docs/START-HERE.md", stage / "README.md")
        write_inventory(stage / "FILES.sha256", {
            p.relative_to(stage).as_posix(): checksum(p) for p in stage.rglob("*") if p.is_file()
        })
        if args.zip:
            temp_zip = scratch / zip_path.name
            with ZipFile(temp_zip, "x", compression=ZIP_DEFLATED, compresslevel=3) as archive:
                for path in sorted(stage.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(stage).as_posix())
            write_inventory(scratch / sums.name, {zip_path.name: checksum(temp_zip)})
            temp_zip.rename(zip_path)
            (scratch / sums.name).rename(sums)
        stage.rename(package)
    print(package)


if __name__ == "__main__":
    main()
