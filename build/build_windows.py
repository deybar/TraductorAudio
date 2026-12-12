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


def _parse_ver_tuple(ver: str):
    clean = str(ver or "2.0.1").lstrip("vV").split("-", 1)[0]
    nums = [int(x) if x.isdigit() else 0 for x in clean.split(".")]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums[:4])


def _write_version_file(
    path: str,
    version: str,
    file_desc: str,
    internal_name: str,
    orig_filename: str,
):
    vt = _parse_ver_tuple(version)
    vstr = ".".join(str(n) for n in vt)
    content = (
        "# UTF-8\n"
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers={vt},\n"
        f"    prodvers={vt},\n"
        "    mask=0x3f,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo([\n"
        "      StringTable(\n"
        "        '040904B0',\n"
        "        [\n"
        "          StringStruct('CompanyName', 'Suite IA Local (deybar)'),\n"
        f"          StringStruct('FileDescription', '{file_desc}'),\n"
        f"          StringStruct('FileVersion', '{vstr}'),\n"
        f"          StringStruct('InternalName', '{internal_name}'),\n"
        "          StringStruct('LegalCopyright', 'Copyright (c) 2026 Deybar Mora Segura - MIT License'),\n"
        f"          StringStruct('OriginalFilename', '{orig_filename}'),\n"
        "          StringStruct('ProductName', 'Suite IA Local'),\n"
        f"          StringStruct('ProductVersion', '{vstr}'),\n"
        "        ]\n"
        "      )\n"
        "    ]),\n"
        "    VarFileInfo([VarStruct('Translation', [1033, 1200])])\n"
        "  ]\n"
        ")\n"
    )
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def main():
    parser = argparse.ArgumentParser(description=f"Build Windows artifacts for {APP_NAME}")
    parser.add_argument("--version", default="2.0.1")
    parser.add_argument("--skip-inno", action="store_true")
    parser.add_argument("--output-dir", default=os.path.join(REPO_ROOT, "dist"))
    args = parser.parse_args()

    out_dir = os.path.abspath(args.output_dir)
    stage_root = os.path.join(out_dir, "stage")
    work_dir = os.path.join(REPO_ROOT, "build", "work")
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(stage_root, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)

    ver_file = os.path.join(work_dir, f"{APP_NAME}_version.txt")
    _write_version_file(
        ver_file,
        args.version,
        file_desc="Traductor de Audio en Tiempo Real (100% Local)",
        internal_name=APP_NAME,
        orig_filename=f"{APP_NAME}.exe",
    )

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--windowed",
        "--noupx",
        "--noconfirm",
        "--clean",
        "--name",
        APP_NAME,
        "--version-file",
        ver_file,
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
