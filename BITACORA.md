# 📋 Bitácora de Desarrollo y Hoja de Ruta (Roadmap)
## Proyecto: Traductor de Audio en Tiempo Real (Subtítulos Bilingües y Captura WASAPI)

Esta bitácora documenta el diagnóstico técnico, la arquitectura, las deudas detectadas, el plan de evolución y el registro histórico de versiones del **Traductor de Audio en Tiempo Real**, componente del **Macro-Sistema de IA Local**.

---

## 🧭 1. Visión y Diagnóstico de Arquitectura (v1.0.0)

El proyecto captura el audio reproducido por el ordenador en Windows (reuniones de Microsoft Teams, Zoom, Google Meet, vídeos de YouTube, cursos técnicos o llamadas) mediante **WASAPI Loopback**, reconoce el habla en inglés en tiempo real con **Faster-Whisper (INT8)**, traduce a español con **CTranslate2**, e inyecta **subtítulos cinematográficos flotantes y bilingües** de alta legibilidad sobre cualquier ventana activa.

### Fortalezas Clave
- **100% Local y Confidencial:** No requiere tokens, APIs ni servicios en la nube.
- **Captura Directa de Hardware (WASAPI Loopback):** Escucha lo que sale por los auriculares o altavoces sin requerir Virtual Audio Cable ni cables físicos.
- **Diarización Acústica Integrada (`speaker_engine.py`):** Diferencia a los distintos participantes de la llamada por tono y características espectrales.
- **Subtítulos Bilingües Cinematográficos:** Diseño traslúcido tipo cine con alineación par a par (Español destacado arriba, Inglés de referencia pegado abajo) para aprendizaje y comprensión inmediata.
- **Control de Instancia Única:** Named Pipe `TraductorAudio_SingleInstance_2026`.

---

## 🔍 2. Deudas Técnicas y Oportunidades de Mejora

| ID | Área | Descripción de la Oportunidad / Deuda | Prioridad |
|---|---|---|---|
| **DT-TA01** | **Ecosistema Tri-Formato** | Incorporado formato principal Markdown (`.md`) con Frontmatter YAML, grabación streaming `.wav` (16 kHz mono), timeline `.json` sincronizado y respaldo `.txt`. | **Resuelto (v1.5.0 / Issue #1)** |
| **DT-TA02** | **Modo Cápsula Zen** | En momentos donde solo se desea registrar la sesión sin ver subtítulos en pantalla, implementar un modo colapsable mínimo similar al Asistente de Reunión. | **Media** |
| **DT-TA03** | **Captura Dual de Micrófono** | Extender opcionalmente la captura al micrófono del usuario (modo bidireccional) como lo hace `10_Asistente-de-reunion`. | **Media** |
| **DT-TA04** | **Aceleración GPU Opcional** | Permitir conmutación a CUDA/DirectML si el usuario dispone de GPU NVIDIA dedicada para modelos más grandes (`small.en` o `base.en`). | **Baja** |

---

## 🗺️ 3. Plan de Trabajo y Fases de Evolución

```mermaid
flowchart LR
    Fase1["Fase 1: Estandarización y Macro-Ecosistema"] --> Fase2["Fase 2: Tri-Formato WAV + MD + JSON"]
    Fase2 --> Fase3["Fase 3: Modo Zen y Atajos"]
    Fase3 --> Fase4["Fase 4: Frontend / Intérprete Unificado"]
```

### 🔹 Fase 1: Estandarización y Macro-Ecosistema (En Progreso)
- [x] Migración de rama principal a `main` y control de versiones profesional.
- [x] Documentación exhaustiva técnica y de flujo en `doc/`.
- [x] Bitácora técnica y registro de arquitectura macro.
- [x] Verificación de pruebas automatizadas del pipeline de audio y traducción.

### 🔹 Fase 2: Protocolo Tri-Formato Sincronizado (En Progreso - v1.3.0)
- [x] Integración del módulo de grabación continua `AudioStreamRecorder` a `.wav` (16 kHz mono PCM).
- [x] Generación simultánea de transcripción en **Markdown (`.md`)** bilingüe con Frontmatter YAML, tabla de sesión, resumen de cierre y respaldo `.txt`.
- [x] Generación de **Timeline JSON (`.json`)** con timestamps relativos al audio `{start_sec, end_sec, text_en, text_es, speaker}` para el frontend interactivo.

### 🔹 Fase 3: Modo Zen y Atajos de Teclado
- [ ] Incorporación del widget de onda de audio reactiva para supervisión silenciosa.
- [ ] Atajo de teclado global para ocultar/mostrar subtítulos rápidamente (`Ctrl+Shift+S`).
- [ ] Selector rápido de dispositivo de audio de entrada directo desde el menú.

### 🔹 Fase 4: Integración en el Dashboard / Intérprete Unificado
- [ ] Conexión de sesiones de subtítulos con el frontend común de la suite para reproducir el audio con *click-to-seek* bilingüe.

---

## 📝 4. Registro Histórico de Cambios (Changelog)

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.0.0/) y versionado semántico.

### [2.0.1] - 2026-12-11
#### Corregido y Mejorado
- **Blindaje de DLLs congeladas (`*.libs`):** Registro explícito de `_internal` y `*.libs` con `os.add_dll_directory` al arranque de `main.py`.
- **Empaquetado Windows endurecido:** Añadidos metadatos `VERSIONINFO`, bandera `--noupx`, smoke test `--check-imports` en GitHub Actions y archivo `LICENSE` (MIT).

### [2.0.0-dev] - 2026-12-10
#### Añadido (Empaquetado Windows y Producción)
- **Soporte Modo Congelado `.exe` (`theme_config.py`, `main.py`):** Persistencia segura de `config.json`, `traductor_audio.log` y `transcripciones/` bajo `%LOCALAPPDATA%\SuiteIALocal\TraductorAudio` cuando corre compilado con PyInstaller, más bandera CLI `--version`.
- **Pipeline de Compilación y GitHub Releases (`build/build_windows.py`, `build/installer.iss`, `.github/workflows/release-windows.yml`):** Generación reproducible de `TraductorAudio-win64-portable.zip`, instalador individual `TraductorAudio-Setup-<ver>.exe` sin permisos de Admin y `SHA256SUMS.txt` en `windows-latest`.

### [1.5.0] - 2026-12-10
#### Añadido (Issue #1 — Tri-Formato Completo)
- **Exportación de Timeline `.json` Sincronizado (`transcript_logger.py`, `transcriber_engine.py`, `main.py`):** Generación atómica y en tiempo real de `transcripcion_<fecha>.json` (y `*_refinado.json` en refinamiento offline) sincronizado con `.wav` y `.md`, incluyendo `start_sec`, `end_sec`, `time_range`, `text_en`, `text_es`, `speakers` y metadatos de sesión, más acceso rápido desde bandeja (`test_timeline_json.py`).

### [1.4.0] - 2026-12-10
#### Añadido / Mejorado
- **Biblioteca Personal de Glosario Externa (`glossary_manager.py`, `glossary_dialog.py`, `transcriber_engine.py`):** Gestión visual de términos/frases propias y alias fonéticos compartida en `%LOCALAPPDATA%\SuiteIALocal\glosario\biblioteca_glosario.json` (fuera del repositorio), exportable e importable (`.json`, `.txt`, `.csv`), inyectada como `initial_prompt` + `hotwords` de Faster-Whisper.
- **Vista Miniatura y Modo Incógnito (`subtitle_window.py`, `icons.py`, `main.py`):** Botón flecha (`collapse_left`) que contrae los subtítulos a una cápsula de `36 px` con punto verde reactivo y tiempo transcurrido (sin reloj), botón e icono `"incognito"` (`Ctrl+Shift+H`) y publicación atómica de estado en `%LOCALAPPDATA%\SuiteIALocal\status_traductor_audio.json` hacia el Widget Lanzador.
- **Diarización Neuronal Offline en Refinamiento (`speaker_engine.py`, `transcriber_engine.py`):** Nuevo `OfflineAudioDiarizer` (`wespeaker_en_voxceleb_CAM++_LM.onnx` + clustering jerárquico) y consolidación por hablante e idea completa en `*_refinado.md`.

#### Corregido / Seguridad
- **Privacidad y Limpieza de Prompts (`transcriber_engine.py`, `subtitle_window.py`, `scripts/security_precommit_check.py`):** Eliminados términos de hardware específicos del prompt base por defecto y ejemplos, sustituido por prompt neutro + guardián pre-commit de privacidad.
- **Frases Cortas en VAD (`transcriber_engine.py`):** Separación de `min_valid_speech` (`0.45 s`) con `short_flush_pause` (`1.25 s`) para no descartar frases breves válidas.

### [1.3.0] - 2026-12-02
#### Añadido
- **Botón de Grabación de 3 Estados (`subtitle_window.py`, `main.py`):** Botón principal siempre visible en la barra superior con transición visual clara: rojo (`Iniciar grabación`) → verde (`Grabando`) → amarillo con icono de reloj de arena (`Deteniendo...`) → rojo al confirmar guardado, acompañado de popover flotante no bloqueante (`StopConfirmPopup`) junto al botón. Se retiró el botón redundante `➕ Sesión`.
- **Iconos Vectoriales Minimalistas en Trazos (`icons.py`):** Generador 2× DPI estilo Lucide/Feather adaptado automáticamente al tema activo (oscuro/claro). Botón de barra de herramientas cambiado a 4 cuadritos agrupados (`grid`) / doble chevron fino (`>>`) y botón de ajustes cambiado a engranaje (`settings`).
- **Control de Silencio de Micrófono (`SystemMicController` en `audio_capture.py`):** Botón `mic`/`mic_off` en la barra y bandeja que silencia tanto el micrófono predeterminado de Windows (vía Core Audio COM `IAudioEndpointVolume`) como la captura interna.
- **Almacenamiento Sincronizado `.md` + `.wav` + `.txt` (`audio_recorder.py`, `transcript_logger.py`):** Cada grabación genera Markdown principal con Frontmatter YAML y resumen de sesión, audio PCM 16 kHz mono en streaming directo a disco y respaldo `.txt` sincronizado.
- **Traducción en Tiempo Pseudo-Real de 2 Etapas (`transcriber_engine.py`):** Nuevo modo por defecto `sentence_complete` con detector ligero de cierre de frase en inglés (`is_sentence_complete()`), borrador provisional en vivo en pantalla (`⋯ completando frase...`) y consolidación final desde el audio acumulado sin cortes prematuros.
- **Glosario Técnico Personalizado y Refinamiento desde `.wav`:** Edición de términos técnicos desde el menú de configuración (inyectados al prompt de Whisper) y opción de re-transcripción/re-traducción de alta precisión (`beam_size=5` + VAD) generando `*_refinado.md`.
- **Soporte Multi-Pantalla y Escritorios Virtuales (`window_utils.py`):** Rescate automático `ensure_on_screen()` ante cambios/desconexión de monitores (soportando coordenadas negativas) y compatibilidad nativa con escritorios virtuales de Windows (`Qt.WindowType.Tool`).

#### Corregido
- **Truncamiento de Oraciones en Traductor (`translator_engine.py`):** Añadido `split_sentences_en()` para dividir bloques multi-oración antes de `translate_batch(..., beam_size=3)`, eliminando la pérdida de segundas/terceras oraciones.
- **Bloqueo al Detener Grabación:** Eliminado el diálogo modal `QMessageBox` sobre ventana `Tool` (reemplazado por `StopConfirmPopup` no bloqueante) y cierre de captura 100% asíncrono/no bloqueante en `audio_capture.py`.
- **Caída de Captura WASAPI/Bluetooth tras Sesiones Largas:** Callback de audio blindado con `put_nowait`, `silent_stream` adaptado a canales reales (corrige perfil Bluetooth Hands-Free mono) y watchdog con reconexión automática si el stream queda sin callbacks > 4.5 s.
- **Saturación de CPU en Monólogos Largos:** Tope de retención de cláusula y `max_speech` ajustados a `8.5 s` con salto de borradores > `7.0 s`.

### [1.2.0] - 2026-11-20
#### Diagnóstico de Sesiones Reales (19–20 Nov)
- **Corrupción en traducción (`compute_type="int8"`):** Detectado en CTranslate2 sobre el paquete `en_es` en CPU; provocaba distorsiones en frases largas. Corregido migrando a `compute_type="default"`.
- **Pérdida de geometría al reiniciar:** La ventana de subtítulos restablecía coordenadas tras cambios rápidos. Corregido inicializando posición persistida antes de `apply_theme()`.
- **Palabras partidas al límite de `max_speech` (ej. `"for part... | type in"` por `"for prototyping"`):** El corte rígido por tiempo fragmentaba palabras inglesas entre bloques y descartaba cola de audio.
- **Doble filtrado Silero VAD:** Ejecutar `vad_filter=True` dentro de `WhisperModel.transcribe` tras segmentar con Silero VAD v6 consumía CPU innecesariamente y recortaba inicios/finales de palabra.

#### Optimizaciones y Experimentos Implementados
- **Modelo por defecto actualizado a `base.en` (`theme_config.py`, `config.json`):** Mejor equilibrio entre precisión léxica en inglés técnico y velocidad en CPU (`Intel Core i7-6500U`, `cpu_threads=4`, `beam_size=2`).
- **Multi-Scale Word-Valley Splitting (130ms + 240ms):** Nuevo algoritmo `_find_best_valley_cut()` que localiza el valle de mínima energía en los últimos `2.0s` al alcanzar `max_speech`, conservando íntegramente `carry_over = raw_buffer[cut_idx:]` para el siguiente bloque sin perder sílabas ni muestras.
- **Calibración Silero VAD v6 + Acondicionador Acústico:** Reducción de ganancia máxima VAD de `10x` a `3.5x` (umbral `0.42`) para no elevar música o ruido sobre el detector, manteniendo filtro pasa-altos 80Hz + AGC adaptativo en inferencia y desactivando `vad_filter` redundante en Whisper.
- **Contexto Técnico Continuo y Cierre Ordenado:** `initial_prompt` enriquecido con terminología técnica + ventana móvil de contexto (`140` caracteres), cola `_transcribe_queue` ampliada a `16` y método `flush_and_stop()` sin pérdida del último fragmento.
- **Histeresis en Diarización (`speaker_engine.py`) e IPC (`QUIT`):** Estabilización de etiquetas (`Hablante 1`) y soporte de cierre remoto desde el widget lanzador.

#### Validación Funcional y Pruebas (`test_real_audio_translation.py` + `test_full_pipeline.py`)
- **Síntesis SAPI5 Real (`Microsoft Zira Desktop`, 17.18s audio técnico EN):** Procesada en `11.18s` (**`RTF = 0.65x`**, más rápido que tiempo real), **5/5** palabras clave técnicas reconocidas (`engineering`, `prototyping`, `raspberry`, `hardware`, `software`), traducción española precisa y registro `.txt` verificado.
- **Captura en Vivo WASAPI Loopback:** Verificada captura real desde altavoces del sistema con fallback automático en entorno silencioso.

### [1.1.0] - 2026-11-19
#### Añadido
- **Alineación con la Macro Suite de IA:** Renombramiento de rama principal a `main`.
- **Suite de Documentación Técnica:** Incorporación de la carpeta `doc/` con arquitectura, flujo de audio, protocolo IPC y manual de usuario.
- **Bitácora Formal:** Creación de `BITACORA.md` con mapa de dependencias y roadmap para el protocolo tri-formato.
- **Estandarización de .gitignore:** Reglas actualizadas para futuros archivos `.wav`, `.md` y `.json`.

### [1.0.0] - 2026-11-13
#### Añadido
- Captura WASAPI Loopback en tiempo real para sonido del PC.
- Motor de transcripción Whisper `tiny.en` cuantizado INT8 con Silero VAD.
- Motor de traducción neuronal CTranslate2 (Inglés a Español).
- Diarización acústica en CPU para diferenciar interlocutores.
- Ventana de subtítulos flotantes de alta legibilidad con auto-ajuste y arrastre.
- Modos de visualización: Bilingüe (Español arriba, Inglés abajo), Solo Español, Solo Inglés.
- Registro automático de sesiones en `transcripciones/*.txt`.
- Sockets locales `TraductorAudio_SingleInstance_2026` y ejecutor silencioso `iniciar.vbs`.
