"""
Script de empaquetado reproducible para Windows (PyInstaller + ZIP portable + Inno Setup opcional)
para TraductorAudio.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile

APP_NAME = "TraductorAudio"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _find_iscc() -> str:
    which = shutil.which("ISCC") or shutil.which("iscc")
    if which:
        return which
    candidates = [
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return ""


def _zip_dir_flat(src_dir: str, zip_path: str):
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for root, _, files in os.walk(src_dir):
            for fname in sorted(files):
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, src_dir).replace("\\", "/")
                zf.write(full, arcname=rel)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_sha256sums(out_dir: str):
    entries = []
    for fname in sorted(os.listdir(out_dir)):
        if fname.lower().endswith((".zip", ".exe")):
            full = os.path.join(out_dir, fname)
            if os.path.isfile(full):
                entries.append(f"{_sha256_file(full)}  {fname}")
    sums_path = os.path.join(out_dir, "SHA256SUMS.txt")
    with open(sums_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(entries) + ("\n" if entries else ""))


def main():
    parser = argparse.ArgumentParser(description=f"Build Windows artifacts for {APP_NAME}")
    parser.add_argument("--version", default="2.0.0")
    parser.add_argument("--skip-inno", action="store_true")
    parser.add_argument("--output-dir", default=os.path.join(REPO_ROOT, "dist"))
    args = parser.parse_args()

    out_dir = os.path.abspath(args.output_dir)
    stage_root = os.path.join(out_dir, "stage")
    work_dir = os.path.join(REPO_ROOT, "build", "work")
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(stage_root, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--windowed",
        "--noconfirm",
        "--clean",
        "--name",
        APP_NAME,
        "--distpath",
        stage_root,
        "--workpath",
        work_dir,
        "--specpath",
        work_dir,
        "--collect-binaries",
        "faster_whisper",
        "--collect-data",
        "faster_whisper",
        "--collect-binaries",
        "ctranslate2",
        "--collect-binaries",
        "onnxruntime",
        "--collect-binaries",
        "sherpa_onnx",
        "--collect-data",
        "argostranslate",
        "--hidden-import",
        "pyaudiowpatch",
        os.path.join(REPO_ROOT, "main.py"),
    ]
    subprocess.run(cmd, cwd=REPO_ROOT, check=True)

    app_stage = os.path.join(stage_root, APP_NAME)
    zip_path = os.path.join(out_dir, f"{APP_NAME}-win64-portable.zip")
    _zip_dir_flat(app_stage, zip_path)

    if not args.skip_inno:
        iscc = _find_iscc()
        iss = os.path.join(REPO_ROOT, "build", "installer.iss")
        if iscc and os.path.isfile(iss):
            subprocess.run(
                [
                    iscc,
                    f"/DAppVersion={args.version}",
                    f"/DSourceDir={app_stage}",
                    f"/DOutputDir={out_dir}",
                    iss,
                ],
                cwd=REPO_ROOT,
                check=True,
            )

    _write_sha256sums(out_dir)
    print(f"[OK] {APP_NAME} v{args.version} empaquetado en {out_dir}")


if __name__ == "__main__":
    main()
