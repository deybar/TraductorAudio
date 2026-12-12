"""
Traductor de Audio en Tiempo Real (100% Local y Offline).
Captura el audio reproducido por el PC (Teams, Meet, YouTube, Zoom, reproductores)
o micrófono, reconoce voz en inglés con Faster-Whisper, traduce a español con CTranslate2
y proyecta los subtítulos flotantes de alta legibilidad sobre cualquier ventana.
Guarda automáticamente la conversación con identificación de interlocutores en un archivo .txt.
"""

import os
import sys
import json
import time
import queue
import threading
import logging
from typing import Dict, Any, Optional

_DLL_DIR_HANDLES = []


def _register_frozen_dll_dirs():
    """Registra _internal y carpetas *.libs en Windows frozen para cargar DLLs nativas sin error."""
    if not getattr(sys, "frozen", False) or not hasattr(os, "add_dll_directory"):
        return
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
    candidates = [base]
    try:
        for entry in os.listdir(base):
            full = os.path.join(base, entry)
            if os.path.isdir(full) and entry.endswith(".libs"):
                candidates.append(full)
    except OSError:
        pass
    for d in candidates:
        if os.path.isdir(d):
            try:
                _DLL_DIR_HANDLES.append(os.add_dll_directory(d))
            except OSError:
                pass


_register_frozen_dll_dirs()

if "--version" in sys.argv:
    print("TraductorAudio v2.0.1")
    sys.exit(0)

if "--check-imports" in sys.argv:
    try:
        from PyQt6 import QtWidgets  # noqa: F401
        import faster_whisper  # noqa: F401
        import ctranslate2  # noqa: F401
        import sentencepiece as _spm
        _spm.SentencePieceProcessor()
        import onnxruntime  # noqa: F401
        import sherpa_onnx  # noqa: F401
        import pyaudiowpatch  # noqa: F401
        import translator_engine  # noqa: F401
        import speaker_engine  # noqa: F401
        print("IMPORTS_OK", flush=True)
        sys.exit(0)
    except Exception as exc:
        print(f"IMPORT_CHECK_FAILED: {exc}", flush=True)
        sys.exit(1)

if "--prepare-models" in sys.argv:
    try:
        from faster_whisper import WhisperModel
        from theme_config import load_config as _load_cfg
        from translator_engine import LocalTranslator
        from speaker_engine import OfflineAudioDiarizer

        _cfg = _load_cfg()
        _model_size = _cfg.get("model_size", "base.en")
        print(f"Preparando Whisper ({_model_size})...", flush=True)
        WhisperModel(_model_size, device="cpu", compute_type="int8")
        print("Preparando traductor Argos EN->ES...", flush=True)
        LocalTranslator()._load_or_install_models()
        print("Preparando diarizador CAM++ ONNX...", flush=True)
        OfflineAudioDiarizer(auto_download=True)._get_extractor()
        print("Modelos listos.", flush=True)
        sys.exit(0)
    except Exception as exc:
        print(f"Error preparando modelos: {exc}", flush=True)
        sys.exit(1)

IS_FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if IS_FROZEN else __file__))
if IS_FROZEN:
    _local_app = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    USER_DATA_DIR = os.path.join(_local_app, "SuiteIALocal", "TraductorAudio")
    os.makedirs(USER_DATA_DIR, exist_ok=True)
else:
    USER_DATA_DIR = APP_DIR

os.chdir(USER_DATA_DIR if IS_FROZEN else APP_DIR)
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

class FlushingFileHandler(logging.FileHandler):
    def emit(self, record):
        super().emit(record)
        self.flush()

LOG_FILE = os.path.join(USER_DATA_DIR, "traductor_audio.log")
log_handlers = [FlushingFileHandler(LOG_FILE, encoding="utf-8", mode="a")]
if sys.stdout is not None:
    log_handlers.append(logging.StreamHandler(sys.stdout))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=log_handlers
)
logger = logging.getLogger("TraductorAudio.Main")

from PyQt6.QtCore import Qt, QObject, pyqtSignal, QTimer
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

from theme_config import load_config, save_config, get_theme_data, THEMES
from audio_capture import AudioCaptureManager, SystemMicController
from audio_recorder import AudioStreamRecorder
from transcriber_engine import LiveTranscriber
from transcript_logger import TranscriptLogger
from subtitle_window import SubtitleWindow
from glossary_manager import GlossaryManager

SOCKET_NAME = "TraductorAudio_SingleInstance_2026"

def ensure_single_instance(app, on_activate_cb, on_quit_cb=None) -> bool:
    """Evita ejecuciones duplicadas del programa en segundo plano."""
    test_socket = QLocalSocket()
    test_socket.connectToServer(SOCKET_NAME)
    if test_socket.waitForConnected(800):
        logger.info("Ya existe una instancia de Traductor de Audio activa. Activando ventana...")
        test_socket.write(b"ACTIVATE")
        test_socket.waitForBytesWritten(400)
        test_socket.disconnectFromServer()
        return False

    QLocalServer.removeServer(SOCKET_NAME)
    server = QLocalServer()
    if server.listen(SOCKET_NAME):
        def handle_connection():
            client = server.nextPendingConnection()
            if client:
                if client.bytesAvailable() > 0 or client.waitForReadyRead(300):
                    data = client.readAll().data().decode("utf-8", errors="ignore")
                    if "QUIT" in data:
                        logger.info("Recibida orden de cierre remoto (QUIT).")
                        if on_quit_cb:
                            on_quit_cb()
                        else:
                            app.quit()
                    elif "ACTIVATE" in data:
                        on_activate_cb()
                client.disconnectFromServer()
        server.newConnection.connect(handle_connection)
        app._instance_server = server
        return True
    return True

def create_audio_tray_icon(theme_key: str = "dark_carbon") -> QPixmap:
    """Dibuja un icono vectorial nítido para la bandeja del sistema."""
    t = get_theme_data(theme_key)
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Fondo redondeado
    painter.setBrush(QColor(t.get("card_bg", "#121214")))
    painter.setPen(QColor(t.get("border", "#27272a")))
    painter.drawRoundedRect(2, 2, 28, 28, 8, 8)

    # Símbolo de audio y subtítulo
    painter.setPen(QColor(t.get("text_accent", "#38bdf8")))
    painter.setFont(QFont("Segoe UI Emoji", 13, QFont.Weight.Bold))
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "💬")
    painter.end()
    return pixmap

class SignalBridge(QObject):
    subtitle_received = pyqtSignal(str, str, str)  # speaker, text_en, text_es
    draft_received = pyqtSignal(str, str, str)     # speaker, draft_en, draft_es
    audio_level_received = pyqtSignal(float)
    status_received = pyqtSignal(str)
    recording_stopped = pyqtSignal(str)  # saved_path or ""
    refine_finished = pyqtSignal(bool, str)  # ok, msg_or_path

class ApplicationManager:
    def __init__(self, app: QApplication):
        self.app = app
        self.config = load_config()
        self.bridge = SignalBridge()
        self.is_incognito: bool = False
        self._runtime_status_path = self._get_runtime_status_path()

        # Biblioteca externa compartida de Glosario (fuera del repositorio)
        self.glossary_manager = GlossaryManager(self.config.get("glossary_library_path") or None)
        self.glossary_manager.migrate_legacy_string(self.config.get("custom_glossary", ""))

        # Cola de transferencia entre hilos de audio e IA
        self.audio_queue = queue.Queue(maxsize=300)

        # 1. Registrador de transcripción (.md principal + .txt respaldo + .json + ruta .wav)
        t_dir = self.config.get("transcripts_dir", "transcripciones")
        if IS_FROZEN and t_dir == "transcripciones":
            t_dir = os.path.join(USER_DATA_DIR, "transcripciones")
        self.logger_txt = TranscriptLogger(
            base_dir=t_dir,
            auto_init=False
        )

        # 1b. Grabador de audio en streaming (.wav 16kHz PCM)
        self.recorder = AudioStreamRecorder(sample_rate=16000, channels=1)

        # 2. Captura de audio WASAPI Loopback / Micrófono
        self.audio_capture = AudioCaptureManager(
            audio_queue=self.audio_queue,
            sample_rate=16000,
            on_level_changed=lambda lvl: self.bridge.audio_level_received.emit(lvl),
            on_status=lambda msg: self.bridge.status_received.emit(msg),
            recorder=self.recorder,
        )

        # 3. Transcriptor y Traductor Local (2 etapas: borrador en vivo + consolidación de frase completa)
        self.transcriber = LiveTranscriber(
            audio_queue=self.audio_queue,
            model_size=self.config.get("model_size", "base.en"),
            sample_rate=16000,
            latency_mode=self.config.get("latency_mode", "sentence_complete"),
            custom_glossary=self.config.get("custom_glossary", ""),
            on_subtitle_ready=lambda spk, en, es: self.bridge.subtitle_received.emit(spk, en, es),
            on_draft_ready=lambda spk, en, es: self.bridge.draft_received.emit(spk, en, es),
            on_status=lambda msg: self.bridge.status_received.emit(msg),
            logger=self.logger_txt,
            glossary_manager=self.glossary_manager,
            offline_diarization_enabled=bool(self.config.get("offline_diarization_enabled", True)),
            diarization_threshold=float(self.config.get("diarization_threshold", 0.58)),
            audio_time_provider=self.recorder.get_duration_sec,
        )

        # 4. Ventana Flotante de Subtítulos
        self.subtitle_win = SubtitleWindow(self.config, glossary_manager=self.glossary_manager)

        # Sincronizar estado inicial de mute del micrófono con Windows
        initial_mic_muted = SystemMicController.get_mute()
        if initial_mic_muted is not None:
            self.subtitle_win.set_mic_muted_state(initial_mic_muted)
            self.audio_capture.set_mic_muted(initial_mic_muted)

        # Conectar señales seguras entre hilos y la interfaz gráfica Qt
        self.bridge.subtitle_received.connect(self.subtitle_win.add_subtitle)
        self.bridge.draft_received.connect(self.subtitle_win.set_draft_subtitle)
        self.bridge.audio_level_received.connect(self.subtitle_win.update_audio_activity)
        self.bridge.status_received.connect(self._handle_status_update)
        self.bridge.recording_stopped.connect(self._on_recording_stopped_ui)
        self.bridge.refine_finished.connect(self._on_refine_finished_ui)

        # Conectar controles de la interfaz
        self.subtitle_win.start_recording_requested.connect(self._handle_start_recording)
        self.subtitle_win.stop_recording_requested.connect(self._handle_stop_recording)
        self.subtitle_win.toggle_mic_mute_requested.connect(self._handle_mic_mute)
        self.subtitle_win.toggle_pause_requested.connect(self._toggle_pause)
        self.subtitle_win.toggle_source_requested.connect(self._toggle_source)
        self.subtitle_win.open_file_requested.connect(self.logger_txt.open_current_file)
        self.subtitle_win.open_audio_requested.connect(self.logger_txt.open_current_audio)
        self.subtitle_win.open_txt_backup_requested.connect(self.logger_txt.open_current_txt_backup)
        self.subtitle_win.open_folder_requested.connect(self.logger_txt.open_folder)
        self.subtitle_win.theme_changed.connect(self._on_theme_changed)
        self.subtitle_win.latency_mode_changed.connect(self._handle_latency_mode_changed)
        self.subtitle_win.model_changed.connect(self._handle_model_changed)
        self.subtitle_win.glossary_changed.connect(self._handle_glossary_changed)
        self.subtitle_win.refine_wav_requested.connect(self._handle_refine_wav)
        self.subtitle_win.incognito_requested.connect(self.enter_incognito_mode)
        self.subtitle_win.timer_ticked.connect(lambda _s: self._publish_runtime_status())

        self._setup_tray()
        self._publish_runtime_status()

    @staticmethod
    def _get_runtime_status_path() -> str:
        base_dir = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        status_dir = os.path.join(base_dir, "SuiteIALocal")
        try:
            os.makedirs(status_dir, exist_ok=True)
        except Exception:
            pass
        return os.path.join(status_dir, "status_traductor_audio.json")

    def _publish_runtime_status(self, state_override: Optional[str] = None):
        if not self._runtime_status_path:
            return
        if state_override:
            state_val = state_override
        elif self.subtitle_win.is_stopping:
            state_val = "stopping"
        elif self.subtitle_win.is_recording and self.subtitle_win.is_paused:
            state_val = "paused"
        elif self.subtitle_win.is_recording:
            state_val = "recording"
        else:
            state_val = "idle"
        payload = {
            "app_id": "traductor_audio",
            "state": state_val,
            "elapsed_seconds": int(getattr(self.subtitle_win, "elapsed_seconds", 0)),
            "is_paused": bool(self.subtitle_win.is_paused),
            "is_incognito": bool(self.is_incognito),
            "is_mic_muted": bool(self.subtitle_win.is_mic_muted),
            "bg_jobs": 0,
            "pid": os.getpid(),
            "updated_at": time.time(),
        }
        tmp_path = f"{self._runtime_status_path}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh)
            os.replace(tmp_path, self._runtime_status_path)
        except Exception:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except OSError:
                pass

    def _setup_tray(self):
        """Configura el menú y el icono en la bandeja del sistema de Windows."""
        self.tray = QSystemTrayIcon(self.app)
        self.tray.setIcon(QIcon(create_audio_tray_icon(self.config.get("theme", "dark_carbon"))))
        self.tray.setToolTip("Traductor de Audio en Tiempo Real (100% Local / Privado)")

        tray_menu = QMenu()
        tray_menu.setStyleSheet("""
            QMenu {
                background-color: #18181b;
                color: #f4f4f5;
                border: 1px solid #3f3f46;
                border-radius: 6px;
                padding: 4px;
            }
            QMenu::item:selected {
                background-color: #27272a;
                color: #38bdf8;
            }
        """)

        # Acción Mostrar/Ocultar
        self.act_show = tray_menu.addAction("👁️ Mostrar / Salir de Incógnito")
        self.act_show.triggered.connect(self._toggle_window_visibility)

        act_incog = tray_menu.addAction("🕶️ Modo Incógnito (Ocultar)")
        act_incog.triggered.connect(self.enter_incognito_mode)

        # Acción Iniciar / Detener Grabación
        self.act_record = tray_menu.addAction("⏺ Iniciar grabación")
        self.act_record.triggered.connect(self.subtitle_win._on_record_clicked)

        # Acción Silenciar / Activar Micrófono
        mic_label = "🔇 Activar micrófono" if self.subtitle_win.is_mic_muted else "🎤 Silenciar micrófono"
        self.act_mic_mute = tray_menu.addAction(mic_label)
        self.act_mic_mute.triggered.connect(self.subtitle_win._on_mic_mute_clicked)

        # Acción Pausar/Reanudar
        self.act_pause = tray_menu.addAction("⏸️ Pausar traducción")
        self.act_pause.triggered.connect(self.subtitle_win._on_pause_clicked)

        # Acción Cambiar Fuente
        self.act_source = tray_menu.addAction("🔊 Cambiar Fuente (PC / Mic)")
        self.act_source.triggered.connect(self.subtitle_win._on_source_clicked)

        tray_menu.addSeparator()

        # Abrir archivo .md actual
        act_open_md = tray_menu.addAction("📄 Abrir transcripción actual (.md)")
        act_open_md.triggered.connect(self.logger_txt.open_current_file)

        # Reproducir audio .wav actual
        act_open_wav = tray_menu.addAction("🎵 Reproducir audio actual (.wav)")
        act_open_wav.triggered.connect(self.logger_txt.open_current_audio)

        # Abrir timeline .json sincronizado
        act_open_json = tray_menu.addAction("📊 Abrir timeline sincronizado (.json)")
        act_open_json.triggered.connect(self.logger_txt.open_current_json)

        # Abrir respaldo .txt
        act_open_txt = tray_menu.addAction("📝 Abrir respaldo en texto (.txt)")
        act_open_txt.triggered.connect(self.logger_txt.open_current_txt_backup)

        # Abrir carpeta
        act_open_dir = tray_menu.addAction("📁 Abrir carpeta de transcripciones")
        act_open_dir.triggered.connect(self.logger_txt.open_folder)

        tray_menu.addSeparator()

        # Salir
        act_quit = tray_menu.addAction("✕ Salir")
        act_quit.triggered.connect(self._quit)

        self.tray.setContextMenu(tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._toggle_window_visibility()

    def _toggle_window_visibility(self):
        if self.subtitle_win.isVisible() and not self.is_incognito:
            self.subtitle_win.hide()
        else:
            self.activate_window()

    def enter_incognito_mode(self):
        self.is_incognito = True
        if hasattr(self.subtitle_win, "stop_confirm_popup"):
            self.subtitle_win.stop_confirm_popup.hide()
        self.subtitle_win.hide()
        if hasattr(self, "tray") and self.tray:
            self.tray.setToolTip("Traductor de Audio")
        self._publish_runtime_status()
        logger.info("Modo incógnito activado en Traductor de Audio.")

    def activate_window(self):
        if self.is_incognito:
            self.is_incognito = False
            if hasattr(self, "tray") and self.tray:
                self.tray.setToolTip("Traductor de Audio en Tiempo Real (100% Local / Privado)")
            self._publish_runtime_status()
        self.subtitle_win.desktop_controller.bring_to_current_desktop_and_screen(
            activate=True,
            prefer_cursor_screen=False,
        )

    def _toggle_pause(self):
        is_paused = self.subtitle_win.is_paused
        self.audio_capture.set_paused(is_paused)
        self.recorder.set_paused(is_paused)
        self.act_pause.setText("▶️ Reanudar traducción" if is_paused else "⏸️ Pausar traducción")
        self._publish_runtime_status()

    def _toggle_source(self):
        src = self.subtitle_win.current_source
        if self.subtitle_win.is_recording:
            self.audio_capture.start(source=src)

    def _handle_start_recording(self):
        src = self.subtitle_win.current_source
        meta = {
            "audio_source": src,
            "model_size": self.config.get("model_size", "base.en"),
            "latency_mode": self.config.get("latency_mode", "ultra_fast"),
        }
        new_md_file = self.transcriber.start_new_session(metadata=meta)
        wav_path = self.logger_txt.get_current_wav_filepath()
        if wav_path:
            self.recorder.start_recording(wav_path, sample_rate=16000, channels=1)
        self.audio_capture.set_paused(False)
        self.audio_capture.start(source=src)
        self.act_record.setText("⏹ Detener grabación")
        self.act_pause.setText("⏸️ Pausar traducción")
        self._publish_runtime_status()
        logger.info(f"Grabación iniciada. Markdown: {new_md_file} | Audio: {wav_path}")

    def _handle_stop_recording(self):
        def _do_stop():
            t0 = time.perf_counter()
            self.audio_capture.stop()
            self.transcriber.flush_pending_sentence()
            audio_meta = self.recorder.stop_recording() or {}
            duration_sec = audio_meta.get("duration_sec")
            audio_saved = bool(audio_meta.get("filepath"))
            saved_path = self.logger_txt.finalize_session(
                duration_sec=duration_sec,
                audio_saved=audio_saved,
            ) or ""
            # Pequeño tiempo mínimo para que el estado amarillo 'Deteniendo...' sea perceptible
            elapsed = time.perf_counter() - t0
            if elapsed < 0.30:
                time.sleep(0.30 - elapsed)
            self.bridge.recording_stopped.emit(saved_path)

        threading.Thread(target=_do_stop, daemon=True).start()

    def _on_recording_stopped_ui(self, saved_path: str):
        self.subtitle_win.clear_draft_subtitle()
        self.subtitle_win.finish_stopping_recording()
        self.act_record.setText("⏺ Iniciar grabación")
        self.act_pause.setText("⏸️ Pausar traducción")
        self._publish_runtime_status()
        if saved_path:
            filename = os.path.basename(saved_path)
            logger.info(f"Grabación detenida y guardada en: {saved_path} (+ .wav y respaldo .txt)")
            self.subtitle_win.add_subtitle(
                "Sistema",
                f"Recording stopped and saved to {filename} (+ .wav audio & .txt backup).",
                f"Grabación detenida y guardada en {filename} (+ audio .wav y respaldo .txt)."
            )
        else:
            logger.info("Grabación detenida.")

    def _handle_mic_mute(self, muted: bool):
        self.audio_capture.set_mic_muted(muted)
        SystemMicController.set_mute(muted)
        self.act_mic_mute.setText("🔇 Activar micrófono" if muted else "🎤 Silenciar micrófono")
        logger.info(f"Micrófono {'silenciado (mute)' if muted else 'activado'}.")

    def _on_theme_changed(self, theme_key: str):
        self.tray.setIcon(QIcon(create_audio_tray_icon(theme_key)))

    def _handle_latency_mode_changed(self, mode_key: str):
        self.transcriber.set_latency_mode(mode_key)
        logger.info(f"Modo de latencia actualizado a: {mode_key}")

    def _handle_model_changed(self, model_key: str):
        self.transcriber.change_model_size(model_key)
        logger.info(f"Modelo de voz actualizado a: {model_key}")

    def _handle_glossary_changed(self, glossary: str):
        self.glossary_manager.load()
        self.transcriber.set_glossary_manager(self.glossary_manager)
        self.transcriber.set_custom_glossary(glossary)
        _, count = self.glossary_manager.get_counts()
        logger.info(f"Biblioteca de glosario técnico actualizada ({count} términos activos).")
        self.subtitle_win.add_subtitle(
            "Sistema",
            f"Technical glossary library updated ({count} active terms).",
            f"Biblioteca de glosario actualizada ({count} términos activos)."
        )

    def _handle_refine_wav(self):
        wav_path = self.logger_txt.get_current_wav_filepath()
        if not wav_path or not os.path.exists(wav_path):
            wav_path = self.logger_txt._find_latest_with_ext((".wav",))
        if not wav_path:
            self.subtitle_win.add_subtitle(
                "Sistema",
                "No recorded .wav file found to refine.",
                "No se encontró ningún archivo .wav grabado para refinar."
            )
            return

        self.subtitle_win.add_subtitle(
            "Sistema",
            f"Refining transcription from {os.path.basename(wav_path)} (beam=5)...",
            f"Refinando transcripción desde {os.path.basename(wav_path)} (alta precisión)..."
        )
        self.transcriber.refine_from_wav(
            wav_path,
            on_progress=lambda msg: self.bridge.status_received.emit(msg),
            on_done=lambda ok, info, _pairs: self.bridge.refine_finished.emit(ok, info),
        )

    def _on_refine_finished_ui(self, ok: bool, info: str):
        if ok:
            filename = os.path.basename(info)
            logger.info(f"Transcripción refinada guardada en: {info}")
            self.subtitle_win.add_subtitle(
                "Sistema",
                f"Refined transcription saved to {filename}.",
                f"Transcripción refinada guardada en {filename}."
            )
            try:
                os.startfile(info)
            except Exception:
                pass
        else:
            logger.warning(f"No se pudo refinar audio: {info}")
            self.subtitle_win.add_subtitle("Sistema", info, info)

    def _handle_status_update(self, msg: str):
        logger.info(f"Estado: {msg}")
        self.subtitle_win.set_status_message(msg)

    def start(self):
        logger.info("Iniciando componentes del Traductor de Audio...")

        # 1. Cargar modelos de IA en segundo plano
        def on_models_ready(success, msg):
            if success:
                logger.info("Modelos de IA listos. Iniciando bucle de transcripción...")
                self.transcriber.start()
                if self.subtitle_win.is_recording and not self.audio_capture.is_running:
                    src = self.subtitle_win.current_source
                    self.audio_capture.start(source=src)
                # Mensaje de bienvenida en subtítulos
                QTimer.singleShot(500, lambda: self.subtitle_win.add_subtitle(
                    "Sistema",
                    "Audio translator ready. Click 'Iniciar grabación' to start.",
                    "Traductor de audio listo. Haz clic en 'Iniciar grabación' para comenzar."
                ))
            else:
                logger.error(f"Fallo al cargar modelos: {msg}")

        self.transcriber.initialize_models_async(callback=on_models_ready)

        # Mostrar ventana de subtítulos en pantalla
        self.activate_window()

        return self.app.exec()

    def _quit(self):
        logger.info("Cerrando Traductor de Audio...")
        self._publish_runtime_status(state_override="closed")
        self.audio_capture.stop()
        if self.subtitle_win.is_recording:
            audio_meta = self.recorder.stop_recording() or {}
            self.logger_txt.finalize_session(
                duration_sec=audio_meta.get("duration_sec"),
                audio_saved=bool(audio_meta.get("filepath")),
            )
        else:
            self.recorder.stop_recording()
        self.transcriber.stop()
        self.subtitle_win.save_current_geometry()
        self.app.quit()

if __name__ == "__main__":
    logger.info("=== INICIANDO TRADUCTOR DE AUDIO EN TIEMPO REAL ===")

    # Identificador explícito de proceso para la barra de tareas de Windows
    try:
        import ctypes
        myappid = "traductoraudio.offline.app.1"
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(QIcon(create_audio_tray_icon()))

    manager = None

    def on_activate():
        if manager:
            manager.activate_window()

    def on_quit():
        if manager:
            manager._quit()
        else:
            app.quit()

    # Protección de Instancia Única
    if not ensure_single_instance(app, on_activate, on_quit_cb=on_quit):
        logger.info("Ya había una instancia corriendo. Esta segunda instancia se cierra de inmediato.")
        sys.exit(0)

    manager = ApplicationManager(app)
    sys.exit(manager.start())
