#!/usr/bin/env python3
"""
Validador de seguridad y privacidad para pre-commit (suite local 01_mini_tools_ai).

Bloquea commits que intenten incluir:
- Audios, logs, respaldos o temporales (*.wav, *.mp3, *.m4a, *.ogg, *.flac, *.log, *.log.*, *.bak, *.tmp)
- Carpetas de datos privados (reuniones/*, grabaciones/*, transcripciones/*, traducciones/*, reunion_*)
- Configuración personal o secretos locales (config.json, .env, .env.*, *.pem, *.key, *.p12, *.pfx)
- Claves privadas o API keys dentro del contenido de archivos de texto preparados para commit

Uso:
  python scripts/security_precommit_check.py                # Revisa archivos en staging de Git
  python scripts/security_precommit_check.py --files a.wav config.json   # Prueba simulada
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Tuple

FORBIDDEN_EXTENSIONS = frozenset({
    ".wav", ".mp3", ".m4a", ".ogg", ".flac",
    ".log", ".bak", ".tmp",
    ".pem", ".key", ".p12", ".pfx", ".kdbx",
})

FORBIDDEN_DIRS = frozenset({
    "reuniones",
    "grabaciones",
    "transcripciones",
    "traducciones",
    "test_reuniones_sync",
})

FORBIDDEN_FILENAMES = frozenset({
    "config.json",
    ".env",
})

ALLOWED_EXACT_NAMES = frozenset({
    ".gitkeep",
    ".env.example",
    "config.example.json",
})

LOG_ROTATION_RE = re.compile(r"\.log\.\d+$", re.IGNORECASE)
ENV_FILE_RE = re.compile(r"^\.env\..+$", re.IGNORECASE)
GLOSSARY_PERSONAL_RE = re.compile(r"^(?:biblioteca|glosario)_.*\.json$", re.IGNORECASE)

SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("Clave privada PEM/OpenSSH", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("Token de GitHub", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b")),
    ("API Key tipo OpenAI/Anthropic", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}\b")),
    ("API Key de Google", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Bearer Token / Secret hardcodeado", re.compile(r"(?i)\b(?:api_key|secret_key|access_token|private_key)\s*[:=]\s*['\"][A-Za-z0-9_\-\.]{16,}['\"]")),
)

TEXT_SCAN_EXTENSIONS = frozenset({
    ".py", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".bat", ".cmd", ".ps1", ".vbs", ".sh", ".env", ".js", ".ts",
})


def _normalize_relpath(raw_path: str) -> str:
    norm = raw_path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def check_path_rules(rel_path: str) -> List[str]:
    """Evalúa si una ruta relativa viola las reglas de archivos prohibidos."""
    reasons: List[str] = []
    norm = _normalize_relpath(rel_path)
    parts = [p for p in norm.split("/") if p]
    if not parts:
        return reasons

    filename = parts[-1]
    lower_name = filename.lower()

    if lower_name in ALLOWED_EXACT_NAMES:
        return reasons

    # 1. Nombres exactos prohibidos (config.json, .env, .env.*, biblioteca_*.json, glosario_*.json)
    if lower_name in FORBIDDEN_FILENAMES or ENV_FILE_RE.match(lower_name) or GLOSSARY_PERSONAL_RE.match(lower_name):
        reasons.append(f"Archivo de configuración/secretos/glosario personal prohibido: '{norm}'")

    # 2. Extensiones prohibidas o logs rotados (*.log.1, *.log.2)
    ext = Path(lower_name).suffix
    if LOG_ROTATION_RE.search(lower_name):
        reasons.append(f"Archivo de log rotado prohibido (*.log.*): '{norm}'")
    elif ext in FORBIDDEN_EXTENSIONS:
        reasons.append(f"Extensión sensible o temporal prohibida ({ext}): '{norm}'")

    # 3. Directorios o prefijos de sesiones privadas
    for part in parts[:-1]:
        if part.lower() in FORBIDDEN_DIRS:
            reasons.append(f"Directorio de datos privados prohibido ('{part}/'): '{norm}'")
            break
    if lower_name.startswith("reunion_"):
        reasons.append(f"Archivo de sesión privada prohibido ('reunion_*'): '{norm}'")

    return reasons


def check_file_contents(repo_root: Path, rel_path: str) -> List[str]:
    """Escanea contenido de archivos de texto en busca de claves privadas o API keys."""
    reasons: List[str] = []
    norm = _normalize_relpath(rel_path)
    # Evitar falsos positivos al escanear las propias regex de este script
    if norm.endswith("scripts/security_precommit_check.py"):
        return reasons

    ext = Path(norm.lower()).suffix
    if ext not in TEXT_SCAN_EXTENSIONS:
        return reasons

    full_path = repo_root / norm
    if not full_path.is_file():
        return reasons

    try:
        if full_path.stat().st_size > 2 * 1024 * 1024:
            return reasons
        content = full_path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return reasons

    for label, pattern in SECRET_PATTERNS:
        if pattern.search(content):
            reasons.append(f"Posible secreto detectado ({label}) en '{norm}'")

    return reasons


def get_staged_files(repo_root: Path) -> List[str]:
    """Obtiene la lista de archivos añadidos, copiados, modificados o renombrados en staging."""
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Error consultando git diff --cached: {err}")
    raw = proc.stdout.decode("utf-8", errors="replace")
    return [p for p in raw.split("\0") if p]


def inspect_files(
    repo_root: Path,
    files: Iterable[str],
    scan_contents: bool = True,
) -> List[str]:
    violations: List[str] = []
    for rel_path in files:
        violations.extend(check_path_rules(rel_path))
        if scan_contents:
            violations.extend(check_file_contents(repo_root, rel_path))
    return violations


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Guardián pre-commit de seguridad y privacidad para repositorios locales."
    )
    parser.add_argument(
        "--repo-root",
        default=".",
        help="Ruta raíz del repositorio Git (por defecto: directorio actual).",
    )
    parser.add_argument(
        "--files",
        nargs="*",
        default=None,
        help="Lista explícita de rutas a validar (modo prueba/simulación sin leer git index).",
    )
    parser.add_argument(
        "--no-content-scan",
        action="store_true",
        help="Omitir escaneo de patrones de secretos en el contenido de archivos.",
    )
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    if args.files is not None:
        target_files = list(args.files)
    else:
        try:
            target_files = get_staged_files(repo_root)
        except RuntimeError as exc:
            print(f"[SEGURIDAD] {exc}", file=sys.stderr)
            return 1

    violations = inspect_files(
        repo_root=repo_root,
        files=target_files,
        scan_contents=not args.no_content_scan,
    )

    if violations:
        print("\n[BLOQUEADO POR SEGURIDAD / PRIVACIDAD]", file=sys.stderr)
        print("Se detectaron archivos o secretos que NO deben subirse a Git:\n", file=sys.stderr)
        for v in violations:
            print(f"  - {v}", file=sys.stderr)
        print(
            "\nAcción sugerida: retira los archivos del staging con:\n"
            "  git reset HEAD <archivo>\n",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
