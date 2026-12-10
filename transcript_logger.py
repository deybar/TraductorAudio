"""
Registro automático de transcripciones y traducciones en formato principal Markdown (.md)
con metadatos YAML, respaldo sincronizado en texto plano (.txt) y ruta de audio (.wav).
Organiza las conversaciones con marcas de tiempo e identificación del interlocutor.
"""

import os
import json
import time
import threading
from datetime import datetime
from typing import Optional, Dict, Any, List


def _format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "00:00"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


class TranscriptLogger:
    def __init__(self, base_dir: str = "transcripciones", auto_init: bool = True):
        self.base_dir = os.path.abspath(base_dir)
        self.current_filepath: Optional[str] = None      # Principal: .md
        self.current_txt_filepath: Optional[str] = None  # Respaldo: .txt
        self.current_wav_filepath: Optional[str] = None  # Audio sincronizado: .wav
        self.current_json_filepath: Optional[str] = None # Timeline: .json
        self.session_id: str = ""
        self.start_iso_time: str = ""
        self.entries: List[Dict[str, Any]] = []
        self._lock = threading.Lock()

        # Rastreador del último interlocutor para formato continuo
        self._last_speaker: Optional[str] = None
        self._last_time: float = 0.0
        self._current_es_len: int = 0
        self._entry_count: int = 0
        self._session_metadata: Dict[str, Any] = {}

        self._ensure_dir()
        if auto_init:
            self._init_session_files()

    def _ensure_dir(self):
        if not os.path.exists(self.base_dir):
            try:
                os.makedirs(self.base_dir, exist_ok=True)
            except Exception as e:
                print(f"[ERROR] No se pudo crear carpeta de transcripciones: {e}")

    def _init_session_files(self, metadata: Optional[Dict[str, Any]] = None):
        self._ensure_dir()
        now = datetime.now()
        timestamp = now.strftime("%Y%m%d_%H%M%S")
        base_name = f"transcripcion_{timestamp}"
        self.session_id = base_name
        self.start_iso_time = now.strftime("%Y-%m-%d %H:%M:%S")

        self.current_filepath = os.path.join(self.base_dir, f"{base_name}.md")
        self.current_txt_filepath = os.path.join(self.base_dir, f"{base_name}.txt")
        self.current_wav_filepath = os.path.join(self.base_dir, f"{base_name}.wav")
        self.current_json_filepath = os.path.join(self.base_dir, f"{base_name}.json")
        self.entries = []
        self._entry_count = 0

        meta = dict(metadata or {})
        self._session_metadata = meta

        audio_source = meta.get("audio_source", "loopback")
        source_label = "Micrófono" if audio_source == "microphone" else "Audio del PC (WASAPI Loopback)"
        model_size = meta.get("model_size", "base.en")
        latency_mode = meta.get("latency_mode", "ultra_fast")
        wav_name = os.path.basename(self.current_wav_filepath)
        txt_name = os.path.basename(self.current_txt_filepath)
        json_name = os.path.basename(self.current_json_filepath)

        # 1. Encabezado Markdown con frontmatter YAML y metadatos ricos
        md_header = (
            "---\n"
            'titulo: "Transcripción y Traducción en Tiempo Real"\n'
            f'fecha: "{now.strftime("%Y-%m-%d")}"\n'
            f'hora_inicio: "{now.strftime("%H:%M:%S")}"\n'
            'modo: "100% Offline / Privado (Local)"\n'
            'idioma_origen: "en"\n'
            'idioma_destino: "es"\n'
            f'fuente_audio: "{audio_source}"\n'
            f'modelo_ia: "{model_size}"\n'
            f'latencia: "{latency_mode}"\n'
            f'archivo_audio: "{wav_name}"\n'
            f'timeline_json: "{json_name}"\n'
            f'respaldo_txt: "{txt_name}"\n'
            "---\n\n"
            "# Transcripción y Traducción en Tiempo Real\n\n"
            "| Campo | Valor |\n"
            "| :--- | :--- |\n"
            f"| **Inicio de sesión** | `{now.strftime('%Y-%m-%d %H:%M:%S')}` |\n"
            f"| **Fuente de audio** | {source_label} |\n"
            f"| **Modelo Whisper** | `{model_size}` |\n"
            f"| **Audio grabado** | `{wav_name}` |\n"
            f"| **Timeline JSON** | `{json_name}` |\n"
            f"| **Respaldo TXT** | `{txt_name}` |\n\n"
            "## Transcripción\n\n"
        )

        # 2. Encabezado TXT de respaldo
        sep = "=" * 70
        txt_header = (
            f"{sep}\n"
            f"   TRANSCRIPCIÓN Y TRADUCCIÓN LOCAL EN TIEMPO REAL (RESPALDO TXT)\n"
            f"   Inicio de sesión: {now.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"   Fuente: {source_label} | Modelo: {model_size}\n"
            f"   Markdown: {os.path.basename(self.current_filepath)} | Audio: {wav_name}\n"
            f"{sep}\n\n"
        )

        try:
            with open(self.current_filepath, "w", encoding="utf-8") as f:
                f.write(md_header)
        except Exception as e:
            print(f"[ERROR] Al inicializar archivo Markdown: {e}")

        try:
            with open(self.current_txt_filepath, "w", encoding="utf-8") as f:
                f.write(txt_header)
        except Exception as e:
            print(f"[ERROR] Al inicializar archivo TXT de respaldo: {e}")

        self._write_json_unlocked()

    def _write_json_unlocked(self, duration_sec: Optional[float] = None, audio_saved: bool = True):
        """Escribe de forma atómica el timeline .json sincronizado con .wav y .md."""
        if not self.current_json_filepath:
            return
        inferred_dur = duration_sec
        if inferred_dur is None:
            inferred_dur = max((float(e.get("end_sec", 0.0)) for e in self.entries), default=0.0)
        distinct_speakers = sorted(list(set(e["speaker"] for e in self.entries if e.get("speaker"))))
        wav_name = (
            os.path.basename(self.current_wav_filepath)
            if (audio_saved and self.current_wav_filepath)
            else ""
        )
        payload = {
            "session_id": self.session_id,
            "app": "traductor_audio",
            "title": "Transcripción y Traducción en Tiempo Real",
            "date": self.start_iso_time,
            "audio_file": wav_name,
            "markdown_file": os.path.basename(self.current_filepath) if self.current_filepath else "",
            "txt_file": os.path.basename(self.current_txt_filepath) if self.current_txt_filepath else "",
            "duration_seconds": round(float(inferred_dur or 0.0), 2),
            "duration_formatted": _format_duration(inferred_dur),
            "metadata": dict(self._session_metadata),
            "speakers": distinct_speakers,
            "total_segments": len(self.entries),
            "segments": self.entries,
        }
        tmp_path = f"{self.current_json_filepath}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp_path, self.current_json_filepath)
        except Exception as e:
            print(f"[ERROR] Al escribir timeline JSON: {e}")
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass

    def log_entry(
        self,
        speaker: str,
        text_en: str,
        text_es: str,
        start_sec: Optional[float] = None,
        end_sec: Optional[float] = None,
        source: str = "pc",
    ):
        """
        Registra una intervención de forma continua en Markdown (.md), timeline (.json) y respaldo (.txt):
        - Mantiene compatibilidad con llamadas de 3 argumentos (speaker, text_en, text_es).
        - Si es la misma persona hablando, anexa el texto sin duplicar encabezados.
        """
        if not self.current_filepath:
            self._init_session_files()

        now = time.time()
        with self._lock:
            ts = datetime.now().strftime("%H:%M:%S")
            prev_end = float(self.entries[-1]["end_sec"]) if self.entries else 0.0
            has_rel = start_sec is not None or end_sec is not None
            s_sec = max(0.0, float(start_sec if start_sec is not None else prev_end))
            e_sec = max(s_sec, float(end_sec if end_sec is not None else s_sec))
            time_range = f"{_format_duration(s_sec)} ➔ {_format_duration(e_sec)}"

            entry_obj = {
                "id": len(self.entries) + 1,
                "start": round(s_sec, 2),
                "end": round(e_sec, 2),
                "start_sec": round(s_sec, 2),
                "end_sec": round(e_sec, 2),
                "time_range": time_range,
                "clock_time": ts,
                "speaker": speaker,
                "source": source,
                "text_en": text_en,
                "text_es": text_es,
                "text": text_es,
            }
            self.entries.append(entry_obj)

            is_continuation = (
                self._last_speaker == speaker
                and (now - self._last_time < 7.5)
                and self._current_es_len < 450
            )

            if is_continuation:
                md_entry = (
                    f"**ES:** {text_es}\n"
                    f"> *EN:* {text_en}\n\n"
                )
                txt_entry = (
                    f"ES: {text_es}\n"
                    f"EN: {text_en}\n\n"
                )
                self._last_time = now
                self._current_es_len += len(text_es)
            else:
                rel_tag = f"`[{time_range}]` " if has_rel else ""
                md_entry = (
                    f"### {rel_tag}`{ts}` — {speaker}\n\n"
                    f"**ES:** {text_es}\n"
                    f"> *EN:* {text_en}\n\n"
                )
                txt_rel = f"[{time_range}] " if has_rel else ""
                txt_entry = (
                    f"{txt_rel}[{ts}] [{speaker}]\n"
                    f"ES: {text_es}\n"
                    f"EN: {text_en}\n\n"
                )
                self._last_speaker = speaker
                self._last_time = now
                self._current_es_len = len(text_es)

            self._entry_count += 1

            try:
                with open(self.current_filepath, "a", encoding="utf-8") as f:
                    f.write(md_entry)
                    f.flush()
            except Exception as e:
                print(f"[ERROR] Al escribir en archivo Markdown: {e}")

            if self.current_txt_filepath:
                try:
                    with open(self.current_txt_filepath, "a", encoding="utf-8") as f:
                        f.write(txt_entry)
                        f.flush()
                except Exception as e:
                    print(f"[ERROR] Al escribir en archivo TXT de respaldo: {e}")

            self._write_json_unlocked()

    def get_current_filepath(self) -> Optional[str]:
        return self.current_filepath

    def get_current_txt_filepath(self) -> Optional[str]:
        return self.current_txt_filepath

    def get_current_wav_filepath(self) -> Optional[str]:
        return self.current_wav_filepath

    def get_current_json_filepath(self) -> Optional[str]:
        return self.current_json_filepath

    def get_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.entries)

    def save_json(self, duration_sec: Optional[float] = None, audio_saved: bool = True):
        """Fuerza la escritura del timeline .json de la sesión actual."""
        with self._lock:
            self._write_json_unlocked(duration_sec=duration_sec, audio_saved=audio_saved)

    def new_session(self, metadata: Optional[Dict[str, Any]] = None) -> str:
        """Inicia una nueva sesión creando archivos sincronizados .md, .txt y ruta .wav."""
        with self._lock:
            self._last_speaker = None
            self._last_time = 0.0
            self._current_es_len = 0
            self._init_session_files(metadata=metadata)
            return self.current_filepath

    def finalize_session(self, duration_sec: Optional[float] = None, audio_saved: bool = True) -> Optional[str]:
        """Agrega resumen de cierre en .md y pie de cierre en .txt y devuelve la ruta principal (.md)."""
        with self._lock:
            if not self.current_filepath or not os.path.exists(self.current_filepath):
                return None

            end_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            dur_str = _format_duration(duration_sec)
            wav_name = os.path.basename(self.current_wav_filepath) if (audio_saved and self.current_wav_filepath and os.path.exists(self.current_wav_filepath)) else "Sin audio"
            txt_name = os.path.basename(self.current_txt_filepath) if self.current_txt_filepath else "N/A"
            json_name = os.path.basename(self.current_json_filepath) if self.current_json_filepath else "N/A"

            self._write_json_unlocked(duration_sec=duration_sec, audio_saved=audio_saved)

            md_footer = (
                "---\n\n"
                "## Resumen de Sesión\n\n"
                f"- **Fin de grabación:** `{end_str}`\n"
                f"- **Duración de audio:** `{dur_str}`\n"
                f"- **Fragmentos transcritos:** `{self._entry_count}`\n"
                f"- **Archivo de audio:** `{wav_name}`\n"
                f"- **Timeline JSON sincronizado:** `{json_name}`\n"
                f"- **Respaldo en texto plano:** `{txt_name}`\n"
            )

            try:
                with open(self.current_filepath, "a", encoding="utf-8") as f:
                    f.write(md_footer)
                    f.flush()
            except Exception as e:
                print(f"[ERROR] Al finalizar archivo Markdown: {e}")

            if self.current_txt_filepath and os.path.exists(self.current_txt_filepath):
                sep = "=" * 70
                txt_footer = (
                    f"\n{sep}\n"
                    f"   Fin de grabación: {end_str}\n"
                    f"   Duración de audio: {dur_str} | Fragmentos: {self._entry_count}\n"
                    f"   Audio: {wav_name}\n"
                    f"{sep}\n"
                )
                try:
                    with open(self.current_txt_filepath, "a", encoding="utf-8") as f:
                        f.write(txt_footer)
                        f.flush()
                except Exception as e:
                    print(f"[ERROR] Al finalizar archivo TXT de respaldo: {e}")

            return self.current_filepath

    def _find_latest_with_ext(self, extensions: tuple) -> Optional[str]:
        if not os.path.exists(self.base_dir):
            return None
        files = [
            os.path.join(self.base_dir, f)
            for f in os.listdir(self.base_dir)
            if f.lower().endswith(extensions)
        ]
        if not files:
            return None
        return max(files, key=os.path.getmtime)

    def _open_path_or_folder(self, target: Optional[str]):
        if target and os.path.exists(target):
            try:
                os.startfile(target)
                return
            except Exception as e:
                print(f"[ERROR] Al abrir archivo '{target}': {e}")
        self.open_folder()

    def open_current_file(self):
        """Abre el archivo Markdown (.md) de la sesión actual (o el más reciente)."""
        target = (
            self.current_filepath
            if (self.current_filepath and os.path.exists(self.current_filepath))
            else self._find_latest_with_ext((".md", ".txt"))
        )
        self._open_path_or_folder(target)

    def open_current_txt_backup(self):
        """Abre el archivo de respaldo .txt de la sesión actual (o el más reciente)."""
        target = (
            self.current_txt_filepath
            if (self.current_txt_filepath and os.path.exists(self.current_txt_filepath))
            else self._find_latest_with_ext((".txt",))
        )
        self._open_path_or_folder(target)

    def open_current_audio(self):
        """Reproduce el archivo de audio .wav de la sesión actual (o el más reciente)."""
        target = (
            self.current_wav_filepath
            if (self.current_wav_filepath and os.path.exists(self.current_wav_filepath))
            else self._find_latest_with_ext((".wav",))
        )
        self._open_path_or_folder(target)

    def open_current_json(self):
        """Abre el timeline .json sincronizado de la sesión actual (o el más reciente)."""
        target = (
            self.current_json_filepath
            if (self.current_json_filepath and os.path.exists(self.current_json_filepath))
            else self._find_latest_with_ext((".json",))
        )
        self._open_path_or_folder(target)

    def open_folder(self):
        """Abre la carpeta de transcripciones en el Explorador de Windows."""
        self._ensure_dir()
        try:
            os.startfile(self.base_dir)
        except Exception as e:
            print(f"[ERROR] Al abrir carpeta de transcripciones: {e}")
