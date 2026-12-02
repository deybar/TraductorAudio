"""
Grabador de Audio en Streaming (100% Local / WAV PCM 16-bit 16kHz mono).
Escribe los bloques de audio en tiempo real directamente a disco sin consumir RAM
y sincronizado con la transcripción en Markdown (.md) y respaldo (.txt).
"""

import os
import wave
import time
import threading
import logging
from typing import Optional, Dict, Any
import numpy as np

logger = logging.getLogger(__name__)


class AudioStreamRecorder:
    def __init__(self, sample_rate: int = 16000, channels: int = 1):
        self.sample_rate = sample_rate
        self.channels = channels
        self.current_filepath: Optional[str] = None
        self._wave_file: Optional[wave.Wave_write] = None
        self._lock = threading.RLock()

        self.is_recording = False
        self.is_paused = False
        self.total_samples_written = 0
        self.start_timestamp: float = 0.0

    def start_recording(self, filepath: str, sample_rate: int = 16000, channels: int = 1) -> bool:
        """Crea un nuevo archivo .wav e inicia el streaming a disco."""
        with self._lock:
            if self.is_recording:
                self.stop_recording()

            self.sample_rate = sample_rate
            self.channels = channels

            folder = os.path.dirname(os.path.abspath(filepath))
            os.makedirs(folder, exist_ok=True)

            try:
                self._wave_file = wave.open(filepath, "wb")
                self._wave_file.setnchannels(self.channels)
                self._wave_file.setsampwidth(2)  # PCM 16-bit
                self._wave_file.setframerate(self.sample_rate)

                self.current_filepath = filepath
                self.is_recording = True
                self.is_paused = False
                self.total_samples_written = 0
                self.start_timestamp = time.time()
                return True
            except Exception as e:
                logger.warning("No se pudo crear archivo WAV '%s': %s", filepath, e)
                self._wave_file = None
                self.is_recording = False
                return False

    def write_chunk(self, audio_data: np.ndarray):
        """Escribe un bloque float32 [-1.0, 1.0] al archivo WAV en formato PCM 16-bit."""
        if not self.is_recording or self.is_paused or self._wave_file is None:
            return
        with self._lock:
            if not self.is_recording or self.is_paused or self._wave_file is None:
                return
            try:
                samples = np.asarray(audio_data, dtype=np.float32).ravel()
                if len(samples) == 0:
                    return
                int16_samples = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
                self._wave_file.writeframes(int16_samples.tobytes())
                self.total_samples_written += len(int16_samples)
            except Exception as e:
                logger.warning("Error escribiendo bloque WAV: %s", e)

    def set_paused(self, paused: bool):
        with self._lock:
            self.is_paused = bool(paused)

    def get_duration_sec(self) -> float:
        return self.total_samples_written / float(max(1, self.sample_rate))

    def stop_recording(self) -> Optional[Dict[str, Any]]:
        """Cierra el archivo WAV, elimina archivos vacíos y retorna metadatos."""
        with self._lock:
            if not self.is_recording or self._wave_file is None:
                return None

            filepath = self.current_filepath
            samples_written = self.total_samples_written
            duration_sec = self.get_duration_sec()

            try:
                self._wave_file.close()
            except Exception as e:
                logger.warning("Error al cerrar archivo WAV: %s", e)
            finally:
                self._wave_file = None
                self.is_recording = False
                self.is_paused = False

            if samples_written == 0 and filepath and os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass
                return {"filepath": None, "duration_sec": 0.0, "samples": 0}

            return {
                "filepath": filepath,
                "duration_sec": duration_sec,
                "samples": samples_written,
            }
