"""
Motor de Identificación de Interlocutores (Speaker Diarization / Clustering) 100% Local.
Analiza huellas acústicas espectrales (pitch, centroide espectral, cruces por cero y bancos de frecuencia)
para diferenciar a los participantes de la conversación (Hablante 1, Hablante 2, etc.) en tiempo real en CPU.
"""

import os
import logging
import threading
import urllib.request
import numpy as np
from typing import List, Dict, Optional, Any
from scipy import signal as scipy_signal
from scipy.cluster.hierarchy import linkage, fcluster
from scipy.spatial.distance import pdist

_log = logging.getLogger("TraductorAudio.Speaker")
_CAMPP_MODEL_NAME = "wespeaker_en_voxceleb_CAM++_LM.onnx"
_CAMPP_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/wespeaker_en_voxceleb_CAM++_LM.onnx"
)

class SpeakerIdentifier:
    def __init__(self, max_speakers: int = 8, similarity_threshold: float = 0.70):
        self.max_speakers = max_speakers
        self.similarity_threshold = similarity_threshold
        # Perfiles de hablantes: {speaker_id: {"name": str, "centroid": np.ndarray, "count": int}}
        self.speakers: Dict[int, Dict] = {}
        self.last_speaker_id: int = 1
        self.next_speaker_id: int = 1
        self._divergent_streak: int = 0

    def reset(self):
        """Reinicia la lista de interlocutores para una nueva sesión."""
        self.speakers.clear()
        self.last_speaker_id = 1
        self.next_speaker_id = 1
        self._divergent_streak = 0

    def extract_voiceprint(self, audio: np.ndarray, sample_rate: int = 16000) -> Optional[np.ndarray]:
        """
        Extrae un vector de características acústicas (huella vocal normalizada).
        """
        if len(audio) < sample_rate * 0.4:
            # Segmento demasiado corto para extraer huella fiable
            return None

        # Asegurar float32 y eliminar offset DC
        samples = audio.astype(np.float32)
        samples = samples - np.mean(samples)
        rms = np.sqrt(np.mean(samples ** 2))
        if rms < 1e-4:
            return None  # Silencio

        # Limitar análisis a un segmento representativo si el audio es extenso
        if len(samples) > 24000:
            analysis_samples = samples[:24000]
        else:
            analysis_samples = samples

        # 1. Tasa de cruces por cero (Zero-crossing rate)
        zero_crossings = np.sum(np.abs(np.diff(np.sign(analysis_samples)))) / (2 * len(analysis_samples))

        # 2. Espectro de Fourier (FFT)
        fft_vals = np.abs(np.fft.rfft(analysis_samples * np.hamming(len(analysis_samples))))
        freqs = np.fft.rfftfreq(len(analysis_samples), 1.0 / sample_rate)
        
        sum_fft = np.sum(fft_vals) + 1e-8
        
        # 3. Centroide espectral (brillo de la voz)
        spectral_centroid = np.sum(freqs * fft_vals) / sum_fft
        
        # 4. Dispersión espectral (ancho de banda)
        spectral_spread = np.sqrt(np.sum(((freqs - spectral_centroid) ** 2) * fft_vals) / sum_fft)
        
        # 5. Rolloff espectral (frecuencia bajo la cual está el 85% de la energía)
        cumulative_energy = np.cumsum(fft_vals)
        rolloff_idx = np.searchsorted(cumulative_energy, 0.85 * cumulative_energy[-1])
        spectral_rolloff = freqs[min(rolloff_idx, len(freqs) - 1)]

        # 6. Estimación optimizada de F0 (Pitch) por autocorrelación de ventana rápida
        # Ventana de 2048 muestras (~128 ms): reduce tiempo de correlación de 1500ms a 1ms
        if len(samples) > 2048:
            mid = len(samples) // 2
            pitch_samples = samples[mid - 1024 : mid + 1024]
        else:
            pitch_samples = samples

        corr = np.correlate(pitch_samples, pitch_samples, mode='full')
        corr = corr[len(corr)//2:]
        # Rango vocal humano: 60 Hz a 400 Hz
        min_lag = int(sample_rate / 400)
        max_lag = int(sample_rate / 60)
        if len(corr) > max_lag:
            pitch_lag = min_lag + np.argmax(corr[min_lag:max_lag])
            f0_estimate = sample_rate / max(1, pitch_lag)
        else:
            f0_estimate = 150.0

        # 7. Energías por bandas de frecuencia (8 bandas críticas de voz humana: 100Hz - 4000Hz)
        band_edges = [100, 300, 600, 1000, 1500, 2200, 3000, 4500, 7000]
        band_energies = []
        for i in range(len(band_edges) - 1):
            mask = (freqs >= band_edges[i]) & (freqs < band_edges[i+1])
            energy = np.sum(fft_vals[mask]) / sum_fft if np.any(mask) else 0.0
            band_energies.append(energy)

        # Construir vector de características
        features = np.array([
            zero_crossings * 10.0,
            spectral_centroid / 2000.0,
            spectral_spread / 1500.0,
            spectral_rolloff / 3000.0,
            f0_estimate / 200.0
        ] + [e * 5.0 for e in band_energies], dtype=np.float32)

        # Normalizar vector a norma unitaria (L2)
        norm = np.linalg.norm(features)
        if norm > 1e-6:
            features = features / norm
        return features

    def identify_speaker(self, audio: np.ndarray, sample_rate: int = 16000, pause_duration: float = 0.0) -> str:
        """
        Determina a qué interlocutor corresponde el segmento de audio.
        Retorna la etiqueta del hablante (ej: "Hablante 1", "Hablante 2").
        """
        voiceprint = self.extract_voiceprint(audio, sample_rate)

        # Si el audio es muy corto y no hubo una pausa larga, asumir el hablante anterior
        if voiceprint is None:
            if pause_duration < 1.2 and self.speakers:
                return self.speakers[self.last_speaker_id]["name"]
            return f"Hablante {self.last_speaker_id}"

        # Si no hay hablantes registrados aún, registrar el primero
        if not self.speakers:
            self.speakers[1] = {
                "name": "Hablante 1",
                "centroid": voiceprint,
                "count": 1
            }
            self.last_speaker_id = 1
            self.next_speaker_id = 2
            return "Hablante 1"

        # Comparar con los hablantes registrados usando similitud coseno
        best_speaker_id = None
        best_similarity = -1.0

        for spk_id, spk_data in self.speakers.items():
            sim = float(np.dot(voiceprint, spk_data["centroid"]))
            if sim > best_similarity:
                best_similarity = sim
                best_speaker_id = spk_id

        # Si coincide suficientemente con un hablante conocido
        if best_similarity >= self.similarity_threshold and best_speaker_id is not None:
            # Actualizar centroide del hablante de forma adaptativa (promedio móvil)
            spk = self.speakers[best_speaker_id]
            alpha = min(0.2, 1.0 / (spk["count"] + 1))
            new_centroid = (1.0 - alpha) * spk["centroid"] + alpha * voiceprint
            new_norm = np.linalg.norm(new_centroid)
            if new_norm > 1e-6:
                spk["centroid"] = new_centroid / new_norm
            spk["count"] += 1
            self.last_speaker_id = best_speaker_id
            self._divergent_streak = 0
            return spk["name"]

        # Histeresis para evitar fragmentar a un mismo hablante en variaciones tonales leves
        self._divergent_streak += 1
        clear_change = (best_similarity < 0.55) or (
            len(audio) >= sample_rate * 1.2 and pause_duration >= 0.8 and self._divergent_streak >= 2
        )
        if not clear_change:
            return self.speakers[self.last_speaker_id]["name"]

        self._divergent_streak = 0

        # Si no coincide y aún podemos crear un nuevo hablante
        if len(self.speakers) < self.max_speakers:
            new_id = self.next_speaker_id
            self.next_speaker_id += 1
            name = f"Hablante {new_id}"
            self.speakers[new_id] = {
                "name": name,
                "centroid": voiceprint,
                "count": 1
            }
            self.last_speaker_id = new_id
            return name
        else:
            # Si se alcanzó el máximo, asignar al más parecido
            self.last_speaker_id = best_speaker_id if best_speaker_id else 1
            return self.speakers[self.last_speaker_id]["name"]


class OfflineAudioDiarizer:
    """
    Diarización neuronal offline para refinamiento post-sesión (`refine_from_wav`):
    - Extrae embeddings de 512 dims con `wespeaker_en_voxceleb_CAM++_LM.onnx` (sherpa-onnx).
    - Aplica clustering jerárquico aglomerativo por distancia coseno + absorción de micro-clusters.
    - Fallback limpio a `SpeakerIdentifier.extract_voiceprint()` si ONNX no está disponible.
    """

    def __init__(
        self,
        distance_threshold: float = 0.58,
        min_anchor_sec: float = 1.6,
        num_threads: int = 4,
        auto_download: bool = True,
    ):
        self.distance_threshold = float(distance_threshold)
        self.min_anchor_sec = float(min_anchor_sec)
        self.num_threads = max(1, int(num_threads))
        self.auto_download = bool(auto_download)
        cache_dir = os.path.join(os.path.expanduser("~"), ".cache", "asistente_reunion", "diarization")
        os.makedirs(cache_dir, exist_ok=True)
        self.model_path = os.path.join(cache_dir, _CAMPP_MODEL_NAME)
        self._extractor: Any = None
        self._lock = threading.Lock()
        self._failed = False
        self._fallback: Optional[SpeakerIdentifier] = None

    def _get_extractor(self) -> Any:
        if self._extractor is not None:
            return self._extractor
        if self._failed:
            return None
        with self._lock:
            if self._extractor is not None:
                return self._extractor
            if self._failed:
                return None
            try:
                import sherpa_onnx  # type: ignore

                if not (os.path.exists(self.model_path) and os.path.getsize(self.model_path) >= 1_000_000):
                    if not self.auto_download:
                        self._failed = True
                        return None
                    tmp = f"{self.model_path}.tmp"
                    try:
                        urllib.request.urlretrieve(_CAMPP_MODEL_URL, tmp)
                        os.replace(tmp, self.model_path)
                    except Exception:
                        if os.path.exists(tmp):
                            os.remove(tmp)
                        self._failed = True
                        return None

                cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=self.model_path,
                    num_threads=self.num_threads,
                    debug=False,
                    provider="cpu",
                )
                self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
                return self._extractor
            except Exception as e:
                _log.debug("OfflineAudioDiarizer fallback acústico (%s)", e)
                self._failed = True
                return None

    def extract_embedding(self, audio: np.ndarray, sample_rate: int = 16000) -> Optional[np.ndarray]:
        if audio is None or len(audio) < int(0.25 * sample_rate):
            return None
        samples = np.asarray(audio, dtype=np.float32)
        if samples.ndim > 1:
            samples = np.mean(samples, axis=1)
        if float(np.sqrt(np.mean(samples ** 2))) < 1e-4:
            return None
        if sample_rate != 16000:
            gcd = int(np.gcd(sample_rate, 16000))
            samples = scipy_signal.resample_poly(samples, 16000 // gcd, sample_rate // gcd).astype(np.float32)
            sample_rate = 16000
        if len(samples) > int(8.0 * sample_rate):
            samples = samples[: int(8.0 * sample_rate)]
        samples = np.ascontiguousarray(samples, dtype=np.float32)

        ext = self._get_extractor()
        if ext is not None:
            try:
                with self._lock:
                    stream = ext.create_stream()
                    stream.accept_waveform(sample_rate=sample_rate, waveform=samples)
                    stream.input_finished()
                    if ext.is_ready(stream):
                        vec = np.asarray(ext.compute(stream), dtype=np.float32)
                        n = float(np.linalg.norm(vec))
                        if n > 1e-6:
                            return (vec / n).astype(np.float32)
            except Exception:
                pass

        if self._fallback is None:
            self._fallback = SpeakerIdentifier()
        return self._fallback.extract_voiceprint(samples, sample_rate=sample_rate)

    def assign_speakers(
        self,
        segments: List[Dict[str, Any]],
        audio: np.ndarray,
        sample_rate: int = 16000,
        label_prefix: str = "Hablante",
    ) -> List[Dict[str, Any]]:
        """Asigna hablantes por clustering jerárquico sobre segmentos con `start_sec` y `end_sec`."""
        out = [dict(s) for s in (segments or [])]
        if len(out) <= 1 or audio is None or len(audio) == 0:
            for item in out:
                item["speaker"] = f"{label_prefix} 1"
            return out

        total_sec = len(audio) / float(sample_rate)
        embs: List[Optional[np.ndarray]] = []
        durs: List[float] = []
        gaps: List[float] = []
        prev_e = 0.0

        for idx, s in enumerate(out):
            st = max(0.0, float(s.get("start_sec", 0.0)))
            en = max(st, float(s.get("end_sec", st)))
            durs.append(en - st)
            gaps.append(max(0.0, st - prev_e) if idx > 0 else 0.0)
            prev_e = max(prev_e, en)
            clip = audio[int(min(total_sec, st) * sample_rate) : int(min(total_sec, en) * sample_rate)]
            embs.append(self.extract_embedding(clip, sample_rate=sample_rate))

        valid = [i for i, e in enumerate(embs) if e is not None]
        if len(valid) < 2:
            for item in out:
                item["speaker"] = f"{label_prefix} 1"
            return out

        anchors = [i for i in valid if durs[i] >= self.min_anchor_sec]
        if len(anchors) < 2:
            anchors = valid

        E = np.stack([embs[i] for i in anchors]).astype(np.float32)
        E = E / np.maximum(np.linalg.norm(E, axis=1, keepdims=True), 1e-6)
        dists = np.clip(np.nan_to_num(pdist(E, metric="cosine"), nan=1.0), 0.0, 2.0)
        raw_labels = fcluster(linkage(dists, method="average"), t=self.distance_threshold, criterion="distance")

        clusters: Dict[int, Dict[str, Any]] = {}
        for pos, seg_i in enumerate(anchors):
            cid = int(raw_labels[pos])
            c = clusters.setdefault(cid, {"indices": [], "dur": 0.0, "vecs": []})
            c["indices"].append(seg_i)
            c["dur"] += durs[seg_i]
            c["vecs"].append(embs[seg_i])

        for c in clusters.values():
            cent = np.mean(np.stack(c["vecs"]), axis=0).astype(np.float32)
            cn = float(np.linalg.norm(cent))
            c["centroid"] = (cent / cn) if cn > 1e-6 else cent

        majors = [cid for cid, c in clusters.items() if len(c["indices"]) >= 2 or c["dur"] >= 5.0]
        if len(majors) >= 2:
            for cid in [k for k, c in list(clusters.items()) if len(c["indices"]) == 1 and c["dur"] < 4.5]:
                mc = clusters[cid]["centroid"]
                best_maj = max(majors, key=lambda m: float(np.dot(mc, clusters[m]["centroid"])))
                if float(np.dot(mc, clusters[best_maj]["centroid"])) >= 0.28:
                    clusters[best_maj]["indices"].extend(clusters[cid]["indices"])
                    clusters[best_maj]["dur"] += clusters[cid]["dur"]
                    del clusters[cid]

        assigned: List[Optional[int]] = [None] * len(out)
        for cid, c in clusters.items():
            for seg_i in c["indices"]:
                assigned[seg_i] = cid

        prev_cid: Optional[int] = None
        for i in range(len(out)):
            if assigned[i] is not None:
                prev_cid = assigned[i]
                continue
            v = embs[i]
            if v is not None:
                best_c = max(
                    clusters.keys(),
                    key=lambda cid: float(np.dot(v, clusters[cid]["centroid"])) + (0.10 if prev_cid == cid and gaps[i] <= 1.0 else 0.0),
                )
                assigned[i] = best_c
                prev_cid = best_c
            elif prev_cid is not None:
                assigned[i] = prev_cid

        first_cid = next((c for c in assigned if c is not None), 1)
        cids = [c if c is not None else first_cid for c in assigned]
        for i in range(1, len(cids) - 1):
            if durs[i] < 1.8 and cids[i - 1] == cids[i + 1] and cids[i] != cids[i - 1] and gaps[i] <= 1.0 and gaps[i + 1] <= 1.0:
                cids[i] = cids[i - 1]

        remap: Dict[int, int] = {}
        for idx, cid in enumerate(cids):
            if cid not in remap:
                remap[cid] = len(remap) + 1
            out[idx]["speaker"] = f"{label_prefix} {remap[cid]}"
        return out
