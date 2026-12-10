"""
Gestor de Biblioteca Personal de Glosario Técnico (100% Local, Exportable e Importable).

Almacena las palabras y frases propias del usuario FUERA del repositorio Git
(en %LOCALAPPDATA%\\SuiteIALocal\\asistente_reunion\\biblioteca_glosario.json)
y permite importar/exportar paquetes externos en formatos JSON, TXT o CSV.
"""

from __future__ import annotations

import os
import re
import json
import threading
from datetime import datetime
from typing import Dict, Any, List, Optional, Tuple


def get_glossary_data_dir() -> str:
    """Devuelve el directorio externo compartido de la Suite donde viven las bibliotecas locales."""
    base_dir = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    suite_dir = os.path.join(base_dir, "SuiteIALocal")
    data_dir = os.path.join(suite_dir, "glosario")
    os.makedirs(data_dir, exist_ok=True)

    # Migración automática transparente desde ubicación anterior específica de AsistenteDeReunion
    new_lib = os.path.join(data_dir, "biblioteca_glosario.json")
    legacy_lib = os.path.join(suite_dir, "asistente_reunion", "biblioteca_glosario.json")
    if not os.path.exists(new_lib) and os.path.exists(legacy_lib):
        try:
            import shutil
            shutil.copy2(legacy_lib, new_lib)
        except Exception:
            pass
    return data_dir


def get_default_library_path() -> str:
    """Ruta por defecto de la biblioteca personal del usuario (fuera del repositorio)."""
    return os.path.join(get_glossary_data_dir(), "biblioteca_glosario.json")


def get_external_packs_dir() -> str:
    """Carpeta externa donde residen los paquetes instalables aparte (ej. inglés técnico)."""
    packs_dir = os.path.join(get_glossary_data_dir(), "packs")
    os.makedirs(packs_dir, exist_ok=True)
    return packs_dir


class GlossaryManager:
    """
    Administra la biblioteca local de términos técnicos, frases en inglés y alias fonéticos:
    - Persistencia atómica en JSON fuera del repositorio
    - Alta/edición/eliminación/activación por término
    - Importación y exportación en .json / .txt / .csv (modos 'merge' y 'replace')
    - Generación acotada de `initial_prompt` y `hotwords` para Faster-Whisper
    - Corrección determinística post-ASR mediante alias fonéticos explícitos
    """

    def __init__(self, library_path: Optional[str] = None):
        self.library_path = os.path.abspath(library_path) if library_path else get_default_library_path()
        self._lock = threading.RLock()
        self._entries: List[Dict[str, Any]] = []
        self._compiled_alias_rules: Optional[List[Tuple[re.Pattern[str], str]]] = None
        self.load()

    @staticmethod
    def _normalize_term(raw: str) -> str:
        return re.sub(r"\s+", " ", str(raw or "").strip())

    @staticmethod
    def _normalize_category(raw: Optional[str]) -> str:
        cat = re.sub(r"\s+", "_", str(raw or "propias").strip().lower())
        return cat or "propias"

    @staticmethod
    def _normalize_aliases(raw_aliases: Any, term: str) -> List[str]:
        if not raw_aliases:
            return []
        if isinstance(raw_aliases, str):
            items = [x.strip() for x in re.split(r"[,;\n]+", raw_aliases)]
        elif isinstance(raw_aliases, list):
            items = [str(x).strip() for x in raw_aliases]
        else:
            return []

        term_lower = term.lower()
        seen = set()
        cleaned: List[str] = []
        for al in items:
            norm = re.sub(r"\s+", " ", al)
            if not norm or norm.lower() == term_lower:
                continue
            key = norm.lower()
            if key not in seen:
                seen.add(key)
                cleaned.append(norm)
        return cleaned

    @classmethod
    def _normalize_entry(
        cls,
        raw_entry: Any,
        default_category: str = "propias",
        default_source: str = "user",
    ) -> Optional[Dict[str, Any]]:
        if isinstance(raw_entry, str):
            term = cls._normalize_term(raw_entry)
            if not term:
                return None
            return {
                "term": term,
                "category": cls._normalize_category(default_category),
                "aliases": [],
                "source": default_source if default_source in ("user", "imported") else "user",
                "enabled": True,
            }

        if not isinstance(raw_entry, dict):
            return None

        term = cls._normalize_term(raw_entry.get("term") or raw_entry.get("word") or "")
        if not term:
            return None

        category = cls._normalize_category(raw_entry.get("category") or default_category)
        aliases = cls._normalize_aliases(raw_entry.get("aliases"), term)
        src = str(raw_entry.get("source") or default_source).strip().lower()
        if src not in ("user", "imported"):
            src = default_source
        enabled = bool(raw_entry.get("enabled", True))
        return {
            "term": term,
            "category": category,
            "aliases": aliases,
            "source": src,
            "enabled": enabled,
        }

    def _invalidate_cache(self):
        self._compiled_alias_rules = None

    def load(self) -> List[Dict[str, Any]]:
        """Carga la biblioteca desde disco (sin fallar si aún no existe)."""
        with self._lock:
            self._entries = []
            self._invalidate_cache()
            if not os.path.exists(self.library_path):
                return []
            try:
                with open(self.library_path, "r", encoding="utf-8") as fh:
                    payload = json.load(fh)
                raw_list = payload.get("entries", []) if isinstance(payload, dict) else payload
                if isinstance(raw_list, list):
                    seen = set()
                    for item in raw_list:
                        norm = self._normalize_entry(item)
                        if not norm:
                            continue
                        key = norm["term"].lower()
                        if key in seen:
                            continue
                        seen.add(key)
                        self._entries.append(norm)
            except Exception:
                self._entries = []
            return [dict(e) for e in self._entries]

    def save(self):
        """Persiste la biblioteca en disco usando escritura atómica."""
        with self._lock:
            os.makedirs(os.path.dirname(self.library_path), exist_ok=True)
            payload = {
                "version": 1,
                "name": "Biblioteca Personal de Glosario",
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "entries": self._entries,
            }
            tmp_path = f"{self.library_path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self.library_path)

    def migrate_legacy_string(self, legacy_csv: str) -> int:
        """Si la biblioteca aún no existe en disco y hay un glosario previo en config, lo migra."""
        with self._lock:
            if os.path.exists(self.library_path) and len(self._entries) > 0:
                return 0
            clean = (legacy_csv or "").strip()
            if not clean:
                return 0
            stats = self.add_terms(clean, category="propias", source="user")
            return stats["added"]

    def _upsert_entries_unlocked(
        self,
        incoming: List[Dict[str, Any]],
        mode: str = "merge",
    ) -> Dict[str, int]:
        if mode == "replace":
            self._entries = []

        index_by_key: Dict[str, int] = {
            e["term"].lower(): idx for idx, e in enumerate(self._entries)
        }
        added = 0
        updated = 0

        for item in incoming:
            norm = self._normalize_entry(item)
            if not norm:
                continue
            key = norm["term"].lower()
            if key in index_by_key:
                existing = self._entries[index_by_key[key]]
                changed = False
                # Fusionar alias nuevos sin duplicar
                existing_aliases = {a.lower() for a in existing.get("aliases", [])}
                for al in norm["aliases"]:
                    if al.lower() not in existing_aliases:
                        existing.setdefault("aliases", []).append(al)
                        existing_aliases.add(al.lower())
                        changed = True
                if existing.get("category") in ("propias", "") and norm["category"] != "propias":
                    existing["category"] = norm["category"]
                    changed = True
                if mode == "replace" and existing.get("enabled") != norm["enabled"]:
                    existing["enabled"] = norm["enabled"]
                    changed = True
                if changed:
                    updated += 1
            else:
                index_by_key[key] = len(self._entries)
                self._entries.append(norm)
                added += 1

        self._invalidate_cache()
        self.save()
        return {"added": added, "updated": updated, "total": len(self._entries)}

    def add_terms(
        self,
        raw_text: str,
        category: str = "propias",
        aliases: Optional[List[str]] = None,
        source: str = "user",
    ) -> Dict[str, int]:
        """Agrega una o varias palabras/frases separadas por coma o salto de línea."""
        parts = [p.strip() for p in re.split(r"[\n,;]+", str(raw_text or "")) if p.strip()]
        if not parts:
            with self._lock:
                return {"added": 0, "updated": 0, "total": len(self._entries)}

        norm_cat = self._normalize_category(category)
        incoming: List[Dict[str, Any]] = []
        for idx, part in enumerate(parts):
            term_aliases = aliases if (aliases and len(parts) == 1) else []
            entry = self._normalize_entry(
                {
                    "term": part,
                    "category": norm_cat,
                    "aliases": term_aliases or [],
                    "source": source,
                    "enabled": True,
                },
                default_category=norm_cat,
                default_source=source,
            )
            if entry:
                incoming.append(entry)

        with self._lock:
            return self._upsert_entries_unlocked(incoming, mode="merge")

    def remove_terms(self, terms: List[str]) -> int:
        """Elimina términos por coincidencia exacta case-insensitive."""
        targets = {self._normalize_term(t).lower() for t in (terms or []) if self._normalize_term(t)}
        if not targets:
            return 0
        with self._lock:
            before = len(self._entries)
            self._entries = [e for e in self._entries if e["term"].lower() not in targets]
            removed = before - len(self._entries)
            if removed > 0:
                self._invalidate_cache()
                self.save()
            return removed

    def set_entry_enabled(self, term: str, enabled: bool) -> bool:
        key = self._normalize_term(term).lower()
        if not key:
            return False
        with self._lock:
            for e in self._entries:
                if e["term"].lower() == key:
                    e["enabled"] = bool(enabled)
                    self._invalidate_cache()
                    self.save()
                    return True
        return False

    def set_all_enabled(self, enabled: bool) -> int:
        with self._lock:
            changed = 0
            target = bool(enabled)
            for e in self._entries:
                if e.get("enabled", True) != target:
                    e["enabled"] = target
                    changed += 1
            if changed:
                self._invalidate_cache()
                self.save()
            return changed

    def list_entries(
        self,
        category: Optional[str] = None,
        search: str = "",
        only_enabled: bool = False,
    ) -> List[Dict[str, Any]]:
        cat_filter = self._normalize_category(category) if (category and category != "todas") else None
        q = (search or "").strip().lower()
        with self._lock:
            out: List[Dict[str, Any]] = []
            for e in self._entries:
                if only_enabled and not e.get("enabled", True):
                    continue
                if cat_filter and e.get("category") != cat_filter:
                    continue
                if q:
                    in_term = q in e["term"].lower()
                    in_alias = any(q in a.lower() for a in e.get("aliases", []))
                    in_cat = q in e.get("category", "").lower()
                    if not (in_term or in_alias or in_cat):
                        continue
                out.append(dict(e))
            return out

    def get_categories(self) -> List[str]:
        with self._lock:
            cats = sorted({e.get("category", "propias") for e in self._entries if e.get("category")})
            return cats

    def get_counts(self) -> Tuple[int, int]:
        """Retorna (total, activos)."""
        with self._lock:
            total = len(self._entries)
            active = sum(1 for e in self._entries if e.get("enabled", True))
            return total, active

    def export_library(self, filepath: str) -> int:
        """Exporta la biblioteca completa a .json o .txt."""
        if not filepath:
            raise ValueError("Ruta de exportación vacía.")
        ext = os.path.splitext(filepath)[1].lower()
        with self._lock:
            snapshot = [dict(e) for e in self._entries]
            os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
            tmp_path = f"{filepath}.tmp"
            if ext == ".txt":
                lines = [
                    "# Biblioteca de Glosario - Asistente de Reunión Local",
                    "# Formato: término  o  término = alias1, alias2",
                    "",
                ]
                for e in snapshot:
                    aliases = e.get("aliases") or []
                    if aliases:
                        lines.append(f"{e['term']} = {', '.join(aliases)}")
                    else:
                        lines.append(e["term"])
                with open(tmp_path, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(lines) + "\n")
            else:
                payload = {
                    "version": 1,
                    "name": "Biblioteca Personal de Glosario",
                    "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "entries": snapshot,
                }
                with open(tmp_path, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh, ensure_ascii=False, indent=2)
            os.replace(tmp_path, filepath)
            return len(snapshot)

    def import_library(self, filepath: str, mode: str = "merge") -> Dict[str, int]:
        """
        Importa términos desde .json (estructurado, lista o dict por categoría) o .txt/.csv.
        mode='merge' conserva y fusiona términos existentes; mode='replace' reemplaza la biblioteca.
        """
        if not filepath or not os.path.exists(filepath):
            raise FileNotFoundError(f"No existe el archivo a importar: {filepath}")
        if mode not in ("merge", "replace"):
            mode = "merge"

        ext = os.path.splitext(filepath)[1].lower()
        parsed: List[Dict[str, Any]] = []

        if ext == ".json":
            with open(filepath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and isinstance(data.get("entries"), list):
                for raw in data["entries"]:
                    norm = self._normalize_entry(raw, default_source="imported")
                    if norm:
                        norm["source"] = norm.get("source") or "imported"
                        parsed.append(norm)
            elif isinstance(data, list):
                for raw in data:
                    norm = self._normalize_entry(raw, default_category="ingles_tecnico", default_source="imported")
                    if norm:
                        parsed.append(norm)
            elif isinstance(data, dict):
                for cat, items in data.items():
                    if isinstance(items, list):
                        for raw in items:
                            norm = self._normalize_entry(raw, default_category=str(cat), default_source="imported")
                            if norm:
                                parsed.append(norm)
        else:
            with open(filepath, "r", encoding="utf-8") as fh:
                content = fh.read()
            for raw_line in content.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    left, right = line.split("=", 1)
                    term = self._normalize_term(left)
                    aliases = self._normalize_aliases(right, term)
                    norm = self._normalize_entry(
                        {"term": term, "category": "importadas", "aliases": aliases, "source": "imported", "enabled": True},
                        default_category="importadas",
                        default_source="imported",
                    )
                    if norm:
                        parsed.append(norm)
                else:
                    for part in [p.strip() for p in line.split(",") if p.strip()]:
                        norm = self._normalize_entry(part, default_category="importadas", default_source="imported")
                        if norm:
                            parsed.append(norm)

        with self._lock:
            return self._upsert_entries_unlocked(parsed, mode=mode)

    def _ordered_enabled_entries_unlocked(self) -> List[Dict[str, Any]]:
        user_entries = [e for e in self._entries if e.get("enabled", True) and e.get("source") == "user"]
        imported_entries = [e for e in self._entries if e.get("enabled", True) and e.get("source") != "user"]
        return user_entries + imported_entries

    def build_asr_prompt_terms(self, max_chars: int = 520, max_terms: int = 55) -> str:
        """
        Devuelve una lista acotada de términos activos para `initial_prompt` de Whisper,
        priorizando las palabras propias del usuario y respetando el límite de tokens.
        """
        with self._lock:
            ordered = self._ordered_enabled_entries_unlocked()
            chosen: List[str] = []
            cur_len = 0
            for e in ordered:
                if len(chosen) >= max_terms:
                    break
                term = e["term"]
                add_len = len(term) + (2 if chosen else 0)
                if cur_len + add_len > max_chars:
                    continue
                chosen.append(term)
                cur_len += add_len
            return ", ".join(chosen)

    def build_hotwords_string(self, max_chars: int = 400, max_terms: int = 45) -> Optional[str]:
        """Devuelve cadena de palabras clave para `hotwords` de Faster-Whisper (o None si vacía)."""
        with self._lock:
            ordered = self._ordered_enabled_entries_unlocked()
            chosen: List[str] = []
            cur_len = 0
            for e in ordered:
                if len(chosen) >= max_terms:
                    break
                term = e["term"]
                add_len = len(term) + (2 if chosen else 0)
                if cur_len + add_len > max_chars:
                    continue
                chosen.append(term)
                cur_len += add_len
            return ", ".join(chosen) if chosen else None

    def get_all_terms_string(self, max_terms: int = 200) -> str:
        """Cadena completa de términos activos para refinamiento post-reunión con LLM."""
        with self._lock:
            ordered = self._ordered_enabled_entries_unlocked()
            return ", ".join(e["term"] for e in ordered[:max_terms])

    def apply_alias_corrections(self, text: str) -> str:
        """
        Aplica reemplazos determinísticos por límite de palabra para entradas activas
        que definan alias fonéticos explícitos (ej. 'sampol' -> 'samples').
        """
        if not text:
            return text

        with self._lock:
            if self._compiled_alias_rules is None:
                rules: List[Tuple[re.Pattern[str], str]] = []
                pairs: List[Tuple[str, str]] = []
                for e in self._entries:
                    if not e.get("enabled", True):
                        continue
                    term = e["term"]
                    for alias in e.get("aliases", []):
                        if len(alias.strip()) >= 4:
                            pairs.append((alias.strip(), term))
                # Alias más largos primero para evitar reemplazos parciales
                pairs.sort(key=lambda p: len(p[0]), reverse=True)
                for alias, term in pairs:
                    pattern = re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)
                    rules.append((pattern, term))
                self._compiled_alias_rules = rules
            rules_snapshot = list(self._compiled_alias_rules)

        result = text
        for pattern, replacement in rules_snapshot:
            result = pattern.sub(lambda _m, rep=replacement: rep, result)
        return result
