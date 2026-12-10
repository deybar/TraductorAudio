"""
Motor de Transcripción Neuronal en Vivo con Faster-Whisper (100% Local).
Impulsado por Silero VAD v6 (ONNX) neuronal para filtrar música/ruido de fondo,
acondicionamiento acústico (filtro pasa-altos 80Hz + AGC adaptativo),
pre-roll acústico y guardas anti-alucinación.
"""

import re
import os
import wave
import time
import logging
import threading
import queue
from collections import deque
from typing import Optional, Callable, Dict, Any, List
import numpy as np
from scipy import signal as scipy_signal
from faster_whisper import WhisperModel
from faster_whisper.vad import get_vad_model

from speaker_engine import SpeakerIdentifier, OfflineAudioDiarizer
from translator_engine import LocalTranslator
from transcript_logger import TranscriptLogger

logger = logging.getLogger("TraductorAudio.Transcriber")

LATENCY_PRESETS: Dict[str, Dict[str, Any]] = {
    "sentence_complete": {
        "name": "🎯 Frase Completa (Borrador + Cierre Fiel)",
        "min_speech": 0.85,      # 850 ms mínimo de habla
        "max_speech": 8.5,       # Ventana controlada para frases completas sin saturar CPU
        "pause_trigger": 0.72,   # Espera pausa real de frase (~720 ms)
        "draft_interval": 2.00,  # Muestra borrador provisional en pantalla cada ~2.0s
        "beam_size": 3,          # Alta fidelidad al consolidar frase completa
        "silence_rms": 0.007
    },
    "ultra_fast": {
        "name": "⚡ Ultra-Rápido (~1.5s)",
        "min_speech": 0.55,
        "max_speech": 5.2,
        "pause_trigger": 0.35,
        "draft_interval": 0.0,
        "beam_size": 2,
        "silence_rms": 0.007
    },
    "balanced": {
        "name": "⚖️ Equilibrado (~2.5s)",
        "min_speech": 0.75,
        "max_speech": 7.0,
        "pause_trigger": 0.50,
        "draft_interval": 1.80,
        "beam_size": 2,
        "silence_rms": 0.008
    },
    "extended": {
        "name": "📖 Párrafos Largos (~4s)",
        "min_speech": 1.00,
        "max_speech": 10.5,
        "pause_trigger": 0.75,
        "draft_interval": 2.00,
        "beam_size": 3,
        "silence_rms": 0.009
    }
}

_TECH_PROMPT_EN = "Accurate transcription of a professional technical discussion in English."

# Palabras finales que indican que la frase en inglés aún NO terminó (cola sintáctica colgada)
_INCOMPLETE_TAILS = {
    # Preposiciones
    "to", "with", "of", "in", "on", "for", "at", "about", "into", "from", "by", "as",
    "than", "through", "over", "under", "between", "against", "without", "around",
    # Conjunciones y subordinadores
    "and", "but", "or", "so", "because", "that", "which", "who", "where", "when",
    "while", "if", "unless", "although", "since", "until", "whether",
    # Artículos y determinantes
    "the", "a", "an", "this", "these", "those", "my", "your", "our", "their", "its",
    "his", "her", "some", "any", "every", "each", "another",
    # Auxiliares y verbos colgados
    "is", "are", "was", "were", "be", "been", "being", "have", "has", "had", "will",
    "would", "can", "could", "should", "shall", "may", "might", "must", "do", "does",
    "did", "going", "gonna", "wanna", "gotta", "i'm", "we're", "you're", "they're",
    "it's", "that's", "there's", "we've", "i've", "don't", "doesn't", "didn't",
    "won't", "can't", "couldn't", "wouldn't", "shouldn't",
    # Muletillas
    "um", "uh", "uhh", "umm", "like", "well",
}


def is_sentence_complete(text_en: str) -> bool:
    """
    Detector ligero de cierre de frase en inglés (< 0.2 ms en CPU):
    Evalúa puntuación terminal y descarta frases con cola sintáctica colgada
    (preposiciones, artículos, conjunciones, auxiliares o puntos suspensivos).
    """
    if not text_en:
        return True
    s = text_en.strip()
    if not s:
        return True
    if s.endswith("...") or s.endswith(",") or s.endswith("-") or s.endswith(":") or s.endswith(";"):
        return False

    has_terminal_punct = s[-1] in ".?!"
    tokens = re.findall(r"[A-Za-z0-9']+", s.lower())
    if not tokens:
        return True

    last_word = tokens[-1]
    if last_word in _INCOMPLETE_TAILS:
        return False

    # Frase muy corta (1-2 palabras) sin puntuación final clara suele ser inicio interrumpido
    if len(tokens) <= 2 and not has_terminal_punct:
        return False

    return has_terminal_punct or len(tokens) >= 6

_HALLUCINATIONS = {
    ".", "..", "...", "you", "thank you.", "thank you", "bye.",
    "thanks for watching.", "subscribe", "subtitles by the amara.org community"
}


def _is_repetitive_hallucination(text: str) -> bool:
    """Detecta alucinaciones repetitivas (n-gramas repetidos >=3 veces) o cadenas vacías."""
    if not text:
        return True
    stripped = text.strip()
    if len(stripped) <= 1:
        return True
    lower = stripped.lower()
    if lower in _HALLUCINATIONS:
        return True

    words = re.findall(r"\w+", lower)
    if len(words) >= 6:
        for n in range(1, 6):
            for i in range(len(words) - 3 * n + 1):
                ngram = words[i : i + n]
                if words[i + n : i + 2 * n] == ngram and words[i + 2 * n : i + 3 * n] == ngram:
                    return True
    return False


class LiveTranscriber:
    def __init__(
        self,
        audio_queue: queue.Queue,
        model_size: str = "base.en",
        sample_rate: int = 16000,
        latency_mode: str = "sentence_complete",
        custom_glossary: str = "",
        on_subtitle_ready: Optional[Callable[[str, str, str], None]] = None,
        on_draft_ready: Optional[Callable[[str, str, str], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        logger: Optional[TranscriptLogger] = None,
        glossary_manager: Optional[Any] = None,
        offline_diarization_enabled: bool = True,
        diarization_threshold: float = 0.58,
        audio_time_provider: Optional[Callable[[], float]] = None,
    ):
        self.audio_queue = audio_queue
        self.model_size = model_size
        self.sample_rate = sample_rate
        self.latency_mode = latency_mode if latency_mode in LATENCY_PRESETS else "sentence_complete"
        self.custom_glossary = (custom_glossary or "").strip()
        self.glossary_manager = glossary_manager
        self.offline_diarization_enabled = bool(offline_diarization_enabled)
        self.diarization_threshold = float(diarization_threshold)
        self.audio_time_provider = audio_time_provider
        self.on_subtitle_ready = on_subtitle_ready
        self.on_draft_ready = on_draft_ready
        self.on_status = on_status
        self.logger = logger

        self.whisper_model: Optional[WhisperModel] = None
        self.speaker_identifier = SpeakerIdentifier()
        self.translator = LocalTranslator()

        try:
            self.vad_model = get_vad_model()
        except Exception:
            self.vad_model = None

        nyq = max(4000.0, self.sample_rate / 2.0)
        self._hp_b, self._hp_a = scipy_signal.butter(2, 80.0 / nyq, btype="highpass")

        self._transcribe_queue: queue.Queue = queue.Queue(maxsize=16)

        self.is_running = False
        self.is_model_loaded = False
        self._drain_on_stop = False
        self._last_context_en = ""
        self._last_emitted_en = ""
        self._pending_audio: Optional[np.ndarray] = None
        self._pending_started_at: float = 0.0
        self._audio_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._model_lock = threading.Lock()

    def set_custom_glossary(self, glossary: str):
        self.custom_glossary = (glossary or "").strip()

    def set_glossary_manager(self, manager: Optional[Any]):
        self.glossary_manager = manager

    def _get_effective_prompt_glossary(self) -> str:
        if self.glossary_manager is not None:
            terms = self.glossary_manager.build_asr_prompt_terms(max_chars=520, max_terms=55)
            if terms:
                return terms
        return self.custom_glossary

    def _get_hotwords(self) -> Optional[str]:
        if self.glossary_manager is not None:
            return self.glossary_manager.build_hotwords_string(max_chars=400, max_terms=45)
        return None

    def _apply_glossary_postprocess(self, text: str) -> str:
        if self.glossary_manager is not None and text:
            return self.glossary_manager.apply_alias_corrections(text)
        return text

    def _build_initial_prompt(self) -> str:
        parts = [_TECH_PROMPT_EN]
        effective_glossary = self._get_effective_prompt_glossary()
        if effective_glossary:
            parts.append(f"Glossary: {effective_glossary}")
        if self._last_context_en:
            parts.append(self._last_context_en[-140:])
        return " ".join(parts).strip()

    def update_status(self, msg: str):
        if self.on_status:
            self.on_status(msg)

    def set_latency_mode(self, mode_key: str):
        """Permite cambiar dinámicamente entre 'ultra_fast', 'balanced' o 'extended'."""
        if mode_key in LATENCY_PRESETS:
            self.latency_mode = mode_key
            self.update_status(f"Modo de latencia cambiado a: {LATENCY_PRESETS[mode_key]['name']}")

    def _condition_and_normalize_audio(
        self,
        audio: np.ndarray,
        target_peak: float = 0.65,
        max_gain: float = 12.0
    ) -> np.ndarray:
        """Elimina offset DC, ruido sub-80Hz y normaliza ganancia (AGC)."""
        if len(audio) == 0:
            return audio.astype(np.float32)

        clean = audio.astype(np.float32) - float(np.mean(audio))
        if len(clean) > 16:
            clean = scipy_signal.lfilter(self._hp_b, self._hp_a, clean).astype(np.float32)

        peak = float(np.max(np.abs(clean)))
        if peak > 0.0015:
            p95 = float(np.percentile(np.abs(clean), 95))
            ref_level = max(p95 * 1.5, peak * 0.70, 1e-5)
            gain = min(max_gain, target_peak / ref_level)
            clean = np.clip(clean * gain, -0.95, 0.95).astype(np.float32)
        return clean

    def _get_neural_speech_prob(self, chunk: np.ndarray, peak_est: float) -> float:
        """Evalúa presencia de voz humana con Silero VAD v6 (ONNX)."""
        if self.vad_model is None or len(chunk) == 0:
            return 0.0

        rms = float(np.sqrt(np.mean(chunk ** 2)))
        if rms < 0.0008:
            return 0.0

        chunk_peak = float(np.max(np.abs(chunk)))
        # Ganancia moderada (<= 3.5x) para evitar amplificar ruido de fondo o música sobre el VAD
        gain = min(3.5, 0.25 / max(peak_est, chunk_peak, 0.02))
        amplified = np.clip((chunk.astype(np.float32) - float(np.mean(chunk))) * gain, -0.95, 0.95).astype(np.float32)

        target_len = 1536
        if len(amplified) >= target_len:
            vad_in = amplified[:target_len]
        else:
            vad_in = np.pad(amplified, (0, target_len - len(amplified))).astype(np.float32)

        try:
            probs = self.vad_model(vad_in)
            return float(np.max(probs))
        except Exception:
            return 0.0

    @staticmethod
    def _find_best_valley_cut(
        audio: np.ndarray,
        sample_rate: int = 16000,
        search_back_sec: float = 2.0
    ) -> int:
        """
        Busca el valle acústico de menor energía (130ms + 240ms) en la cola del segmento
        para dividir exactamente entre palabras sin cortar vocablos en inglés.
        """
        n = len(audio)
        margin_end = int(0.14 * sample_rate)
        max_idx = max(1, n - margin_end)
        min_idx = max(int(1.6 * sample_rate), n - int(search_back_sec * sample_rate))
        if min_idx >= max_idx - int(0.1 * sample_rate):
            return n

        w_short = max(1, int(0.13 * sample_rate))
        w_long = max(1, int(0.24 * sample_rate))
        step = max(1, int(0.02 * sample_rate))

        sq = audio[:n].astype(np.float64) ** 2
        cs = np.concatenate(([0.0], np.cumsum(sq)))

        best_cut = n
        min_score = float("inf")
        for center in range(min_idx, max_idx, step):
            s1 = max(0, center - w_short // 2)
            e1 = min(n, center + w_short // 2)
            s2 = max(0, center - w_long // 2)
            e2 = min(n, center + w_long // 2)
            rms_short = (cs[e1] - cs[s1]) / max(1, e1 - s1)
            rms_long = (cs[e2] - cs[s2]) / max(1, e2 - s2)
            score = 0.65 * rms_short + 0.35 * rms_long
            if score < min_score:
                min_score = score
                best_cut = center
        return best_cut

    def initialize_models_async(self, callback: Optional[Callable[[bool, str], None]] = None):
        """Carga los modelos en segundo plano (100% offline si ya están en caché)."""
        def _load():
            try:
                self.update_status(f"Cargando modelo de reconocimiento local '{self.model_size}'...")
                if self.vad_model is None:
                    try:
                        self.vad_model = get_vad_model()
                    except Exception:
                        pass

                try:
                    self.whisper_model = WhisperModel(
                        self.model_size,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=4,
                        num_workers=1,
                        local_files_only=True
                    )
                except Exception:
                    self.whisper_model = WhisperModel(
                        self.model_size,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=4,
                        num_workers=1,
                        local_files_only=False
                    )

                self.update_status("Inicializando traductor local EN -> ES...")
                self.translator._load_or_install_models()
                self.is_model_loaded = True
                self.update_status(f"Sistemas de IA listos [{self.model_size}] (100% Offline)")
                if callback:
                    callback(True, "Modelos cargados con éxito")
            except Exception as e:
                self.update_status(f"Error al cargar modelos: {e}")
                if callback:
                    callback(False, str(e))

        thread = threading.Thread(target=_load, daemon=True)
        thread.start()

    def start(self):
        """Inicia el bucle de procesamiento de audio en tiempo real y el worker de IA."""
        with self._lock:
            if self.is_running:
                return
            self._drain_on_stop = False
            self.is_running = True

            self._audio_thread = threading.Thread(target=self._process_audio_loop, daemon=True)
            self._audio_thread.start()

            self._worker_thread = threading.Thread(target=self._transcription_worker_loop, daemon=True)
            self._worker_thread.start()

    def stop(self):
        """Detiene el sistema de transcripción."""
        with self._lock:
            self._drain_on_stop = False
            self.is_running = False

    def flush_and_stop(self, timeout: float = 60.0):
        """Vacía el audio en cola, espera la inferencia pendiente y detiene los hilos."""
        with self._lock:
            self._drain_on_stop = True
            self.is_running = False
            audio_t = self._audio_thread
            worker_t = self._worker_thread
        if audio_t is not None and audio_t.is_alive():
            audio_t.join(timeout=min(5.0, timeout))
        if worker_t is not None and worker_t.is_alive():
            worker_t.join(timeout=timeout)

    def start_new_session(self, metadata: Optional[Dict[str, Any]] = None) -> Optional[str]:
        """Reinicia el identificador de interlocutores y abre una nueva sesión (.md + .txt + .wav)."""
        self.speaker_identifier.reset()
        self._last_context_en = ""
        self._last_emitted_en = ""
        self._pending_audio = None
        self._pending_started_at = 0.0
        if self.logger:
            return self.logger.new_session(metadata=metadata)
        return None

    def flush_pending_sentence(self):
        """Consolida de inmediato cualquier frase incompleta retenida en buffer al detener grabación."""
        pending = self._pending_audio
        self._pending_audio = None
        self._pending_started_at = 0.0
        if pending is not None and len(pending) >= int(0.45 * self.target_rate_safe()):
            self._transcribe_and_emit(pending, pause_duration=2.0, is_draft=False, force_commit=True)

    def change_model_size(self, new_model_size: str):
        """Permite cambiar entre 'tiny.en', 'base.en' o 'small.en'."""
        if new_model_size != self.model_size:
            self.model_size = new_model_size
            self.is_model_loaded = False
            self.initialize_models_async()

    def target_rate_safe(self) -> int:
        return self.sample_rate if self.sample_rate > 0 else 16000

    def _process_audio_loop(self):
        """
        Bucle de escucha continua y segmentación neuronal Silero VAD:
        Recolecta paquetes de 100 ms con pre-roll de 200ms sin bloquearse por la inferencia.
        """
        buffer_chunks = []
        pre_roll = deque(maxlen=2)
        silence_duration = 0.0
        speech_duration = 0.0
        since_last_draft = 0.0
        peak_est = 0.05

        while self.is_running or (self._drain_on_stop and not self.audio_queue.empty()):
            preset = LATENCY_PRESETS.get(self.latency_mode, LATENCY_PRESETS["sentence_complete"])
            silence_threshold = preset["silence_rms"]
            min_speech = preset["min_speech"]
            min_valid_speech = float(preset.get("min_valid_speech", min(0.45, min_speech)))
            short_flush_pause = float(preset.get("short_flush_pause", max(preset["pause_trigger"], 1.25)))
            max_speech = preset["max_speech"]
            pause_trigger = preset["pause_trigger"]
            draft_interval = float(preset.get("draft_interval", 0.0))

            try:
                chunk = self.audio_queue.get(timeout=0.08)
            except queue.Empty:
                if not self.is_running:
                    break
                continue

            chunk_peak = float(np.max(np.abs(chunk))) if len(chunk) > 0 else 0.0
            peak_est = max(chunk_peak, peak_est * 0.96)
            rms = float(np.sqrt(np.mean(chunk ** 2))) if len(chunk) > 0 else 0.0

            speech_prob = self._get_neural_speech_prob(chunk, peak_est)
            if self.whisper_model is not None and self.is_model_loaded:
                is_speech = (speech_prob >= 0.42)
            else:
                is_speech = (speech_prob >= 0.42) or (rms >= silence_threshold)

            chunk_duration = len(chunk) / self.target_rate_safe()

            if is_speech:
                if not buffer_chunks:
                    buffer_chunks.extend(list(pre_roll))
                    pre_roll.clear()
                    since_last_draft = 0.0
                buffer_chunks.append(chunk)
                speech_duration += chunk_duration
                since_last_draft += chunk_duration
                silence_duration = 0.0
            else:
                if buffer_chunks:
                    buffer_chunks.append(chunk)
                    silence_duration += chunk_duration
                    if speech_duration < min_valid_speech and silence_duration >= pause_trigger:
                        buffer_chunks.clear()
                        speech_duration = 0.0
                        silence_duration = 0.0
                        since_last_draft = 0.0
                else:
                    pre_roll.append(chunk)

            # Etapa 1 (Borrador provisional en pantalla mientras el hablante sigue hablando)
            if (
                draft_interval > 0.0
                and self.on_draft_ready is not None
                and buffer_chunks
                and speech_duration >= 1.25
                and since_last_draft >= draft_interval
                and silence_duration < pause_trigger
                and self._transcribe_queue.empty()
            ):
                since_last_draft = 0.0
                draft_audio = np.concatenate(buffer_chunks)
                self._transcribe_queue.put((draft_audio, silence_duration, True))

            should_transcribe = False
            cut_by_max = False
            if speech_duration >= min_speech:
                if silence_duration >= pause_trigger:
                    should_transcribe = True
                elif speech_duration >= max_speech:
                    should_transcribe = True
                    cut_by_max = True
            elif speech_duration >= min_valid_speech and silence_duration >= short_flush_pause:
                should_transcribe = True

            if should_transcribe:
                raw_buffer = np.concatenate(buffer_chunks)
                pause_time = silence_duration
                sr = self.target_rate_safe()

                if cut_by_max and len(raw_buffer) > int(2.0 * sr):
                    cut_idx = self._find_best_valley_cut(raw_buffer, sr, search_back_sec=2.0)
                    if 0 < cut_idx < len(raw_buffer) - int(0.10 * sr):
                        full_audio = raw_buffer[:cut_idx]
                        carry_over = raw_buffer[cut_idx:].astype(np.float32)
                        buffer_chunks = [carry_over]
                        speech_duration = len(carry_over) / sr
                        silence_duration = 0.0
                        since_last_draft = 0.0
                    else:
                        full_audio = raw_buffer
                        buffer_chunks = []
                        speech_duration = 0.0
                        silence_duration = 0.0
                        since_last_draft = 0.0
                else:
                    full_audio = raw_buffer
                    buffer_chunks = []
                    speech_duration = 0.0
                    silence_duration = 0.0
                    since_last_draft = 0.0

                if self._transcribe_queue.full():
                    try:
                        self._transcribe_queue.get_nowait()
                    except queue.Empty:
                        pass

                self._transcribe_queue.put((full_audio, pause_time, False))

        if buffer_chunks and speech_duration >= 0.45:
            full_audio = np.concatenate(buffer_chunks)
            if not self._transcribe_queue.full():
                self._transcribe_queue.put((full_audio, silence_duration, False))

    def _transcription_worker_loop(self):
        """Hilo consumidor de inferencia neuronal Whisper + Diarización + Traducción."""
        while True:
            try:
                item = self._transcribe_queue.get(timeout=0.1)
            except queue.Empty:
                audio_alive = self._audio_thread is not None and self._audio_thread.is_alive()
                if not self.is_running and not audio_alive:
                    break
                continue

            if not self.whisper_model or not self.is_model_loaded:
                continue

            if len(item) == 3:
                audio, pause_time, is_draft = item
            else:
                audio, pause_time = item
                is_draft = False

            self._transcribe_and_emit(audio, pause_time, is_draft=is_draft)

    def _run_whisper_on_audio(self, conditioned_audio: np.ndarray, beam_size: int = 2, vad_filter: bool = False):
        prompt_ctx = self._build_initial_prompt()
        hotwords = self._get_hotwords()
        with self._model_lock:
            segments, _info = self.whisper_model.transcribe(
                conditioned_audio,
                beam_size=beam_size,
                best_of=max(1, beam_size),
                language="en",
                initial_prompt=prompt_ctx,
                hotwords=hotwords,
                condition_on_previous_text=False,
                without_timestamps=True,
                temperature=0.0,
                repetition_penalty=1.16,
                no_repeat_ngram_size=3,
                log_prob_threshold=-1.0,
                compression_ratio_threshold=2.0,
                no_speech_threshold=0.6,
                vad_filter=vad_filter
            )
            text_en_list = []
            logprobs = []
            no_speech_probs = []
            for seg in segments:
                text_clean = self._apply_glossary_postprocess(seg.text.strip())
                if not text_clean:
                    continue
                if getattr(seg, "compression_ratio", 1.0) > 2.0:
                    continue
                if getattr(seg, "no_speech_prob", 0.0) > 0.75:
                    continue
                if _is_repetitive_hallucination(text_clean):
                    continue
                text_en_list.append(text_clean)
                logprobs.append(getattr(seg, "avg_logprob", -0.5))
                no_speech_probs.append(getattr(seg, "no_speech_prob", 0.1))
        return " ".join(text_en_list).strip(), logprobs, no_speech_probs

    def _transcribe_and_emit(
        self,
        audio: np.ndarray,
        pause_duration: float,
        is_draft: bool = False,
        force_commit: bool = False
    ):
        """
        Pipeline en 2 etapas:
        - Borrador provisional (is_draft=True): respuesta rápida en pantalla sin escribir a disco.
        - Consolidación de frase completa (is_draft=False): combina audio pendiente si la cláusula
          estaba incompleta, traduce oración por oración y reemplaza el borrador en vivo.
        """
        try:
            preset = LATENCY_PRESETS.get(self.latency_mode, LATENCY_PRESETS["sentence_complete"])
            sr = self.target_rate_safe()

            if is_draft:
                combined = np.concatenate([self._pending_audio, audio]) if self._pending_audio is not None else audio
                # Evitar saturar la CPU re-transcribiendo borradores largos (> 7s): esperar al cierre final
                if len(combined) / float(sr) > 7.0:
                    return
                conditioned = self._condition_and_normalize_audio(combined)
                full_text_en, _, _ = self._run_whisper_on_audio(conditioned, beam_size=1)
                if not full_text_en or _is_repetitive_hallucination(full_text_en):
                    return
                speaker = self.speaker_identifier.identify_speaker(
                    conditioned, sample_rate=self.sample_rate, pause_duration=pause_duration
                )
                draft_es = self.translator.translate_en_to_es(full_text_en, beam_size=1)
                if self.on_draft_ready:
                    self.on_draft_ready(speaker, full_text_en, draft_es)
                return

            # Consolidación: si había audio de cláusula incompleta, re-transcribir juntos
            if self._pending_audio is not None:
                combined_audio = np.concatenate([self._pending_audio, audio])
            else:
                combined_audio = audio

            conditioned_audio = self._condition_and_normalize_audio(combined_audio)
            speaker = self.speaker_identifier.identify_speaker(
                conditioned_audio,
                sample_rate=self.sample_rate,
                pause_duration=pause_duration
            )

            commit_beam = int(preset.get("beam_size", 3))
            full_text_en, logprobs, no_speech_probs = self._run_whisper_on_audio(
                conditioned_audio, beam_size=commit_beam
            )

            if not full_text_en or _is_repetitive_hallucination(full_text_en):
                self._pending_audio = None
                return

            combined_sec = len(combined_audio) / float(sr)
            use_semantic_hold = (self.latency_mode in ("sentence_complete", "balanced", "extended"))

            # Si la frase en inglés aún está incompleta, retener audio (tope 8.5s) y mostrar como borrador en vivo
            if (
                use_semantic_hold
                and not force_commit
                and not is_sentence_complete(full_text_en)
                and combined_sec < 8.5
                and pause_duration < 1.5
            ):
                self._pending_audio = combined_audio.astype(np.float32)
                if self._pending_started_at == 0.0:
                    self._pending_started_at = time.time()
                draft_es = self.translator.translate_en_to_es(full_text_en, beam_size=1)
                if self.on_draft_ready:
                    self.on_draft_ready(speaker, full_text_en, draft_es)
                return

            # Frase completa lista -> consolidar y limpiar buffer pendiente
            self._pending_audio = None
            self._pending_started_at = 0.0

            if full_text_en.lower() == self._last_emitted_en.lower():
                return

            self._last_emitted_en = full_text_en
            mean_logprob = sum(logprobs) / len(logprobs) if logprobs else -1.0
            max_no_speech = max(no_speech_probs) if no_speech_probs else 1.0
            if mean_logprob > -0.85 and max_no_speech < 0.45:
                self._last_context_en = (self._last_context_en + " " + full_text_en).strip()[-240:]

            full_text_es = self.translator.translate_en_to_es(full_text_en, beam_size=commit_beam)

            if self.logger:
                start_sec = None
                end_sec = None
                if callable(self.audio_time_provider):
                    try:
                        seg_dur = len(combined_audio) / float(sr)
                        end_sec = max(0.0, float(self.audio_time_provider()))
                        start_sec = max(0.0, end_sec - seg_dur)
                    except Exception:
                        start_sec = None
                        end_sec = None
                self.logger.log_entry(
                    speaker,
                    full_text_en,
                    full_text_es,
                    start_sec=start_sec,
                    end_sec=end_sec,
                )

            if self.on_subtitle_ready:
                self.on_subtitle_ready(speaker, full_text_en, full_text_es)

        except Exception as e:
            logger.warning("Error en _transcribe_and_emit: %s", e)

    def refine_from_wav(
        self,
        wav_path: str,
        on_progress: Optional[Callable[[str], None]] = None,
        on_done: Optional[Callable[[bool, str, List[tuple]], None]] = None,
    ):
        """
        Re-transcribe y re-traduce un archivo .wav grabado completo usando beam_size=5,
        VAD integrado y contexto completo para generar una versión refinada de máxima fidelidad.
        """
        def _worker():
            try:
                if not wav_path or not os.path.exists(wav_path):
                    if on_done:
                        on_done(False, "No se encontró archivo .wav para refinar.", [])
                    return
                if not self.whisper_model or not self.is_model_loaded:
                    if on_done:
                        on_done(False, "El modelo Whisper aún no está cargado.", [])
                    return

                if on_progress:
                    on_progress("Refinando transcripción desde audio .wav...")

                with wave.open(wav_path, "rb") as wf:
                    sr = wf.getframerate()
                    n_ch = wf.getnchannels()
                    raw = wf.readframes(wf.getnframes())
                audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                if n_ch > 1:
                    audio = audio.reshape(-1, n_ch).mean(axis=1)
                if sr != 16000 and len(audio) > 0:
                    gcd = np.gcd(sr, 16000)
                    audio = scipy_signal.resample_poly(audio, 16000 // gcd, sr // gcd).astype(np.float32)

                conditioned = self._condition_and_normalize_audio(audio)
                prompt_ctx = self._build_initial_prompt()
                hotwords = self._get_hotwords()

                with self._model_lock:
                    segments, _info = self.whisper_model.transcribe(
                        conditioned,
                        beam_size=5,
                        best_of=5,
                        language="en",
                        initial_prompt=prompt_ctx,
                        hotwords=hotwords,
                        condition_on_previous_text=True,
                        temperature=0.0,
                        repetition_penalty=1.12,
                        no_repeat_ngram_size=3,
                        vad_filter=True,
                    )
                    raw_segs = []
                    for s in segments:
                        txt = self._apply_glossary_postprocess(s.text.strip()) if s.text else ""
                        if not txt or _is_repetitive_hallucination(txt):
                            continue
                        s_sec = max(0.0, float(getattr(s, "start", 0.0)))
                        e_sec = max(s_sec, float(getattr(s, "end", s_sec)))
                        raw_segs.append({"start_sec": s_sec, "end_sec": e_sec, "text": txt, "speaker": "Hablante 1"})

                if not raw_segs:
                    if on_done:
                        on_done(False, "No se detectó habla utilizable en el archivo .wav.", [])
                    return

                if self.offline_diarization_enabled and len(raw_segs) > 1:
                    if on_progress:
                        on_progress("Identificando hablantes con diarización neuronal offline...")
                    try:
                        diarizer = OfflineAudioDiarizer(distance_threshold=self.diarization_threshold)
                        raw_segs = diarizer.assign_speakers(raw_segs, conditioned, sample_rate=16000, label_prefix="Hablante")
                    except Exception:
                        pass

                # Consolidar por hablante e idea/oración completa antes de traducir
                blocks: List[Dict[str, Any]] = []
                cur: Optional[Dict[str, Any]] = None
                for seg in raw_segs:
                    txt = seg["text"]
                    spk = seg["speaker"]
                    if cur is None:
                        cur = {"speaker": spk, "start_sec": seg["start_sec"], "end_sec": seg["end_sec"], "text": txt}
                        continue
                    gap = max(0.0, seg["start_sec"] - cur["end_sec"])
                    cur_dur = cur["end_sec"] - cur["start_sec"]
                    if cur["speaker"] == spk and gap <= 4.0 and not (is_sentence_complete(cur["text"]) and (cur_dur >= 25.0 or len(cur["text"]) >= 220)):
                        cur["end_sec"] = max(cur["end_sec"], seg["end_sec"])
                        cur["text"] = f"{cur['text']} {txt}".strip()
                    else:
                        blocks.append(cur)
                        cur = {"speaker": spk, "start_sec": seg["start_sec"], "end_sec": seg["end_sec"], "text": txt}
                if cur is not None:
                    blocks.append(cur)

                pairs: List[tuple] = []
                enriched_blocks: List[Dict[str, Any]] = []
                for blk in blocks:
                    es = self.translator.translate_en_to_es(blk["text"], beam_size=3)
                    pairs.append((blk["text"], es))
                    enriched_blocks.append({**blk, "es": es})

                def _fmt(sec: float) -> str:
                    si = max(0, int(sec))
                    return f"{si // 60:02d}:{si % 60:02d}"

                # Guardar versión refinada .md junto al .wav
                base, _ = os.path.splitext(wav_path)
                refined_md = f"{base}_refinado.md"
                lines = [
                    "---",
                    'titulo: "Transcripción y Traducción Refinada (Desde Audio .wav)"',
                    f'modelo_ia: "{self.model_size}"',
                    f'archivo_audio: "{os.path.basename(wav_path)}"',
                    "beam_size: 5",
                    "---",
                    "",
                    "# Transcripción y Traducción Refinada",
                    "",
                ]
                for blk in enriched_blocks:
                    ts_range = f"{_fmt(blk['start_sec'])} ➔ {_fmt(blk['end_sec'])}"
                    lines.append(f"### `[{ts_range}]` — {blk['speaker']}")
                    lines.append("")
                    lines.append(f"**ES:** {blk['es']}")
                    lines.append(f"> *EN:* {blk['text']}")
                    lines.append("")

                with open(refined_md, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))

                # Guardar también timeline JSON refinado sincronizado con el .wav
                refined_json = f"{base}_refinado.json"
                total_dur = max((float(blk["end_sec"]) for blk in enriched_blocks), default=0.0)
                distinct_speakers = sorted(list(set(blk["speaker"] for blk in enriched_blocks if blk.get("speaker"))))
                json_segments = [
                    {
                        "id": idx,
                        "start": round(float(blk["start_sec"]), 2),
                        "end": round(float(blk["end_sec"]), 2),
                        "start_sec": round(float(blk["start_sec"]), 2),
                        "end_sec": round(float(blk["end_sec"]), 2),
                        "time_range": f"{_fmt(blk['start_sec'])} ➔ {_fmt(blk['end_sec'])}",
                        "speaker": blk["speaker"],
                        "source": "pc",
                        "text_en": blk["text"],
                        "text_es": blk["es"],
                        "text": blk["es"],
                    }
                    for idx, blk in enumerate(enriched_blocks, start=1)
                ]
                refined_payload = {
                    "session_id": f"{os.path.basename(base)}_refinado",
                    "app": "traductor_audio",
                    "title": "Transcripción y Traducción Refinada",
                    "date": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "audio_file": os.path.basename(wav_path),
                    "markdown_file": os.path.basename(refined_md),
                    "duration_seconds": round(total_dur, 2),
                    "duration_formatted": _fmt(total_dur),
                    "speakers": distinct_speakers,
                    "total_segments": len(json_segments),
                    "segments": json_segments,
                }
                with open(refined_json, "w", encoding="utf-8") as jf:
                    json.dump(refined_payload, jf, ensure_ascii=False, indent=2)

                if on_done:
                    on_done(True, refined_md, pairs)
            except Exception as e:
                if on_done:
                    on_done(False, f"Error al refinar audio: {e}", [])

        threading.Thread(target=_worker, daemon=True).start()
