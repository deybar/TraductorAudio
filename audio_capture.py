"""
Capturador de Audio en Tiempo Real (WASAPI Loopback para Audio de PC y Micrófono).
Permite capturar el sonido interno de la computadora (Teams, Meet, YouTube, Zoom, reproductores)
o el micrófono físico, remuestreando en vivo a 16kHz mono para los motores de IA.
"""

import threading
import queue
import time
import ctypes
import uuid
import logging
from ctypes import wintypes
from typing import Optional, Callable, List, Dict, Any
import numpy as np
import pyaudiowpatch as pyaudio
from scipy import signal

logger = logging.getLogger("TraductorAudio.AudioCapture")


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(self, guid_str: str):
        u = uuid.UUID(guid_str)
        super().__init__(
            u.time_low,
            u.time_mid,
            u.time_hi_version,
            (ctypes.c_ubyte * 8)(*u.bytes[8:]),
        )


class SystemMicController:
    """Controla el estado de silencio (mute) del micrófono predeterminado de Windows via Core Audio."""

    _CLSID_MMDeviceEnumerator = _GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    _IID_IMMDeviceEnumerator = _GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _IID_IAudioEndpointVolume = _GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _CLSCTX_ALL = 23
    _E_CAPTURE = 1

    @classmethod
    def _release(cls, ptr: ctypes.c_void_p):
        if ptr and ptr.value:
            try:
                vtable = ctypes.cast(
                    ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                    ctypes.POINTER(ctypes.c_void_p),
                )
                release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
                release_fn(ptr)
            except Exception:
                pass

    @classmethod
    def _with_endpoint_volume(cls, role: int, action: Callable[[ctypes.c_void_p, Any], Any]):
        ole32 = ctypes.windll.ole32
        co_init = ole32.CoInitialize(None)
        enum_ptr = ctypes.c_void_p()
        dev_ptr = ctypes.c_void_p()
        vol_ptr = ctypes.c_void_p()
        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(cls._CLSID_MMDeviceEnumerator),
                None,
                cls._CLSCTX_ALL,
                ctypes.byref(cls._IID_IMMDeviceEnumerator),
                ctypes.byref(enum_ptr),
            )
            if hr != 0 or not enum_ptr.value:
                return None

            enum_vt = ctypes.cast(
                ctypes.cast(enum_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            get_default = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)
            )(enum_vt[4])
            if get_default(enum_ptr, cls._E_CAPTURE, role, ctypes.byref(dev_ptr)) != 0 or not dev_ptr.value:
                return None

            dev_vt = ctypes.cast(
                ctypes.cast(dev_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            activate = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                ctypes.POINTER(_GUID),
                wintypes.DWORD,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            )(dev_vt[3])
            if (
                activate(dev_ptr, ctypes.byref(cls._IID_IAudioEndpointVolume), cls._CLSCTX_ALL, None, ctypes.byref(vol_ptr))
                != 0
                or not vol_ptr.value
            ):
                return None

            vol_vt = ctypes.cast(
                ctypes.cast(vol_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            return action(vol_ptr, vol_vt)
        except Exception:
            return None
        finally:
            cls._release(vol_ptr)
            cls._release(dev_ptr)
            cls._release(enum_ptr)
            if co_init in (0, 1):
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass

    @classmethod
    def get_mute(cls) -> Optional[bool]:
        """Retorna True si el micrófono predeterminado está silenciado, False si está activo, o None si falla."""
        def _query(vol_ptr, vol_vt):
            get_mute_fn = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL)
            )(vol_vt[15])
            muted = wintypes.BOOL()
            if get_mute_fn(vol_ptr, ctypes.byref(muted)) == 0:
                return bool(muted.value)
            return None

        res = cls._with_endpoint_volume(0, _query)  # eConsole
        if res is None:
            res = cls._with_endpoint_volume(2, _query)  # eCommunications
        return res

    @classmethod
    def set_mute(cls, muted: bool) -> bool:
        """Silencia o activa el micrófono predeterminado de Windows (consola y comunicaciones)."""
        def _apply(vol_ptr, vol_vt):
            set_mute_fn = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.BOOL, ctypes.c_void_p
            )(vol_vt[14])
            return set_mute_fn(vol_ptr, wintypes.BOOL(1 if muted else 0), None) == 0

        ok_console = bool(cls._with_endpoint_volume(0, _apply))
        ok_comm = bool(cls._with_endpoint_volume(2, _apply))
        return ok_console or ok_comm

class AudioCaptureManager:
    def __init__(
        self,
        audio_queue: queue.Queue,
        sample_rate: int = 16000,
        on_level_changed: Optional[Callable[[float], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        recorder: Optional[Any] = None,
    ):
        self.audio_queue = audio_queue
        self.target_rate = sample_rate
        self.on_level_changed = on_level_changed
        self.on_status = on_status
        self.recorder = recorder

        self.is_running = False
        self.is_paused = False
        self.is_mic_muted = False

        self.current_source = "loopback"  # "loopback" o "microphone"
        self.device_index: Optional[int] = None
        self.native_rate = 48000
        self.channels = 2

        self._lock = threading.Lock()
        self._capture_id = 0
        self._last_callback_time: float = 0.0

    def update_status(self, msg: str):
        if self.on_status:
            self.on_status(msg)

    def get_available_devices(self) -> Dict[str, List[Dict]]:
        """Lista los dispositivos loopback y micrófonos disponibles en Windows."""
        p = pyaudio.PyAudio()
        devices = {"loopback": [], "microphone": []}
        try:
            # Loopbacks
            for dev in p.get_loopback_device_info_generator():
                devices["loopback"].append({
                    "index": dev["index"],
                    "name": dev["name"],
                    "rate": int(dev["defaultSampleRate"]),
                    "channels": dev["maxInputChannels"]
                })
            # Micrófonos / Entradas estándar
            for i in range(p.get_device_count()):
                dev = p.get_device_info_by_index(i)
                if dev["maxInputChannels"] > 0 and not dev.get("isLoopbackDevice", False):
                    devices["microphone"].append({
                        "index": dev["index"],
                        "name": dev["name"],
                        "rate": int(dev["defaultSampleRate"]),
                        "channels": dev["maxInputChannels"]
                    })
        finally:
            p.terminate()
        return devices

    def _find_default_loopback_device(self, p: pyaudio.PyAudio) -> Optional[Dict]:
        """Busca el dispositivo loopback asociado a los altavoces predeterminados de Windows."""
        try:
            wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_speakers = p.get_device_info_by_index(wasapi_info["defaultOutputDevice"])
            
            # Buscar coincidencia exacta por nombre
            for dev in p.get_loopback_device_info_generator():
                if default_speakers["name"] in dev["name"]:
                    return dev

            # Si no coincide por nombre exacto, tomar el primer loopback disponible
            for dev in p.get_loopback_device_info_generator():
                return dev
        except Exception as e:
            self.update_status(f"Error al detectar loopback WASAPI: {e}")
        return None

    def start(self, source: str = "loopback", device_index: Optional[int] = None):
        """Inicia la captura de audio en un hilo de fondo."""
        with self._lock:
            self._capture_id += 1
            my_id = self._capture_id
            self.current_source = source
            self.device_index = device_index
            self.is_running = True
            self.is_paused = False

            thread = threading.Thread(
                target=self._run_capture,
                args=(my_id, source, device_index),
                daemon=True
            )
            thread.start()

    def stop(self):
        """Detiene la captura de audio de forma inmediata y sin bloquear el hilo de interfaz."""
        with self._lock:
            self._capture_id += 1
            self.is_running = False
            self.is_paused = True

        if self.on_level_changed:
            try:
                self.on_level_changed(0.0)
            except Exception:
                pass

    def set_paused(self, paused: bool):
        self.is_paused = paused

    def set_mic_muted(self, muted: bool):
        self.is_mic_muted = muted

    def _audio_callback(self, in_data, frame_count, time_info, status):
        """Callback invocado por PyAudio con cada paquete de audio entrante (nunca bloqueante)."""
        self._last_callback_time = time.monotonic()
        if not self.is_running or self.is_paused or not in_data:
            return (None, pyaudio.paContinue)
        if self.current_source == "microphone" and self.is_mic_muted:
            if self.on_level_changed:
                self.on_level_changed(0.0)
            return (None, pyaudio.paContinue)

        try:
            # Convertir bytes int16 a numpy array float32 (-1.0 a 1.0)
            audio_data = np.frombuffer(in_data, dtype=np.int16).astype(np.float32) / 32768.0

            # Si es estéreo o multicanal, promediar a mono
            if self.channels > 1:
                audio_data = audio_data.reshape(-1, self.channels)
                audio_data = np.mean(audio_data, axis=1)

            # Nivel de volumen RMS para la interfaz
            rms = float(np.sqrt(np.mean(audio_data ** 2)))
            if self.on_level_changed:
                self.on_level_changed(min(1.0, rms * 5.0))

            # Remuestrear a 16000 Hz si la tasa nativa es distinta
            if self.native_rate != self.target_rate:
                gcd = np.gcd(self.native_rate, self.target_rate)
                up = self.target_rate // gcd
                down = self.native_rate // gcd
                resampled = signal.resample_poly(audio_data, up, down).astype(np.float32)
            else:
                resampled = audio_data

            # Grabar en streaming al archivo WAV sincronizado si hay grabador activo
            if self.recorder is not None:
                self.recorder.write_chunk(resampled)

            # Encolar sin bloquear jamás el hilo de audio en tiempo real
            try:
                self.audio_queue.put_nowait(resampled)
            except queue.Full:
                try:
                    self.audio_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self.audio_queue.put_nowait(resampled)
                except queue.Full:
                    pass

        except Exception as e:
            logger.debug("Error en callback de audio: %s", e)

        return (None, pyaudio.paContinue)

    def _run_capture(self, capture_id: int, source: str, device_index: Optional[int]):
        """Bucle de captura con watchdog y reconexión automática ante cambios de dispositivo/Bluetooth."""
        while self.is_running and self._capture_id == capture_id:
            p = None
            stream = None
            silent_stream = None
            try:
                p = pyaudio.PyAudio()
                target_device = None
                silent_buf = b"\x00" * 1024 * 4

                if source == "loopback":
                    if device_index is not None:
                        target_device = p.get_device_info_by_index(device_index)
                    else:
                        target_device = self._find_default_loopback_device(p)

                    if not target_device:
                        self.update_status("No se encontró dispositivo de audio de altavoces (Loopback). Reintentando...")
                        time.sleep(1.5)
                        continue

                    self.native_rate = int(target_device["defaultSampleRate"])
                    self.channels = max(1, int(target_device["maxInputChannels"]))
                    self.update_status(f"Capturando audio del PC: {target_device['name']}")

                    # Stream silencioso adaptado a canales reales (evita fallos en Bluetooth Hands-Free mono)
                    try:
                        wasapi_info = p.get_host_api_info_by_type(pyaudio.paWASAPI)
                        out_idx = wasapi_info["defaultOutputDevice"]
                        out_info = p.get_device_info_by_index(out_idx)
                        out_ch = min(2, max(1, int(out_info.get("maxOutputChannels", 2))))
                        silent_buf = b"\x00" * (1024 * 2 * out_ch)
                        silent_stream = p.open(
                            format=pyaudio.paInt16,
                            channels=out_ch,
                            rate=self.native_rate,
                            output=True,
                            output_device_index=out_idx,
                            frames_per_buffer=1024
                        )
                    except Exception as se:
                        logger.debug("Silent keepalive stream no disponible: %s", se)
                        silent_stream = None
                else:
                    if device_index is not None:
                        target_device = p.get_device_info_by_index(device_index)
                    else:
                        target_device = p.get_default_input_device_info()

                    self.native_rate = int(target_device["defaultSampleRate"])
                    self.channels = max(1, int(target_device["maxInputChannels"]))
                    self.update_status(f"Capturando micrófono: {target_device['name']}")

                if not self.is_running or self._capture_id != capture_id:
                    return

                frames_per_buffer = int(self.native_rate * 0.1)  # Bloques de 100 ms
                self._last_callback_time = time.monotonic()

                stream = p.open(
                    format=pyaudio.paInt16,
                    channels=self.channels,
                    rate=self.native_rate,
                    input=True,
                    input_device_index=target_device["index"],
                    frames_per_buffer=frames_per_buffer,
                    stream_callback=self._audio_callback
                )

                stream.start_stream()

                # Bucle de mantenimiento con watchdog contra desconexiones/cortes de Bluetooth o WASAPI
                while self.is_running and self._capture_id == capture_id:
                    if silent_stream and not self.is_paused:
                        try:
                            silent_stream.write(silent_buf, exception_on_underflow=False)
                        except Exception:
                            silent_stream = None

                    if not self.is_paused:
                        idle_sec = time.monotonic() - self._last_callback_time
                        if (not stream.is_active()) or idle_sec > 4.5:
                            logger.warning(
                                "Stream WASAPI sin callbacks (%.1fs, active=%s). Reconectando dispositivo...",
                                idle_sec,
                                stream.is_active(),
                            )
                            self.update_status("Reconectando dispositivo de audio automáticamente...")
                            break

                    time.sleep(0.06)

            except Exception as e:
                logger.warning("Error en captura de audio: %s", e)
                self.update_status(f"Error en captura de audio: {e}")
                time.sleep(1.2)
            finally:
                if stream:
                    try:
                        stream.stop_stream()
                        stream.close()
                    except Exception:
                        pass
                if silent_stream:
                    try:
                        silent_stream.stop_stream()
                        silent_stream.close()
                    except Exception:
                        pass
                if p:
                    try:
                        p.terminate()
                    except Exception:
                        pass

            if self.is_running and self._capture_id == capture_id:
                time.sleep(0.5)
