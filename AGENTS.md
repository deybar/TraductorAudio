# Reglas de Ingeniería y Colaboración — Suite IA Local (`AGENTS.md`)

Este repositorio forma parte del macro-proyecto **Suite IA Local** ([Portal](https://deybar.github.io/Suite-IA-Local/) · [Hub](https://github.com/deybar/Suite-IA-Local) · [Tablero Project #8](https://github.com/users/deybar/projects/8)).

**Todo agente IA o colaborador debe cumplir obligatoriamente estas reglas en cada sesión:**

## 1. Control de Cambios (GitFlow Obligatorio)
- **NUNCA hacer push directo ni commit directo en `main`.** `main` está protegida y solo recibe cambios mediante **Pull Request**.
- **APROBACIÓN OBLIGATORIA PARA `main`:** Ningún agente IA puede ejecutar `gh pr merge` hacia `main` de forma automática. Todo cambio destinado a `main` debe quedar en un **Pull Request abierto** con CI en verde, solicitando revisión a `@deybar` (`CODEOWNERS`), notificar al usuario con el enlace del PR y **esperar su aprobación explícita** antes de fusionar.
- **Rama base de trabajo:** partir siempre desde `develop` actualizada (`git checkout develop && git pull origin develop`).
- **Ramas temporales por cambio:**
  - `feature/<nombre-corto>` para nuevas funcionalidades.
  - `fix/<nombre-corto>` para corrección de errores.
  - `docs/<nombre-corto>` para documentación / `BITACORA.md`.
  - `hotfix/<nombre-corto>` (desde `main`) solo para urgencias en producción.
- **Conventional Commits obligatorios:** `feat:`, `fix:`, `docs:`, `refactor:`, `perf:`, `test:`, `chore:`.
- **Pull Requests:**
  - Cambios diarios → PR hacia `develop` (`gh pr create --base develop`).
  - Publicación de versión → PR de `develop` hacia `main` (`gh pr create --base main --head develop`) + tag semántico `vX.Y.Z`.
- **Trazabilidad en GitHub Project #8:** cuando un cambio corresponda a una nueva tarea o bug relevante, crear/enlazar el Issue en el repo y vincularlo a `https://github.com/users/deybar/projects/8` (`gh project item-add 8 --owner deybar --url <issue_url>`).

## 2. Estándares Técnicos de la Suite IA Local
- **Entorno Python:** usar `C:\Users\%USERNAME%\.audio_translator_venv\Scripts\python.exe` para pruebas y compilación.
- **UI PyQt6:**
  - Usar iconos vectoriales minimalistas en trazos (`icons.py`) adaptados al tema activo; evitar emojis en botones de barra de herramientas.
  - Toda ventana flotante debe incluir `Qt.WindowType.Tool` (visibilidad nativa en todos los escritorios virtuales de Windows sin ensuciar la barra de tareas) y usar `window_utils.py` (`ensure_widget_on_screen` / `DesktopFollowController`) para soportar múltiples monitores con coordenadas negativas.
  - Evitar diálogos modales `QMessageBox` con padre en ventanas `Frameless + Tool`; usar popovers no bloqueantes (`Qt.WindowType.Popup`).
- **Audio y Traducción (si aplica):**
  - Callbacks de audio 100% no bloqueantes (`put_nowait`), `silent_stream` adaptado a canales reales (mono/estéreo) y watchdog de reconexión WASAPI/Bluetooth.
  - Traducción CTranslate2 siempre dividida por oraciones (`split_sentences`) para no truncar párrafos.

## 3. Calidad, Seguridad y Documentación
- Ejecutar `py_compile` y pruebas automatizadas antes de abrir cualquier PR.
- Actualizar `BITACORA.md` ante cambios funcionales o nuevas versiones.
- **Nunca subir archivos personales o sensibles:** `config.json`, `*.log`, `*.wav`, ni transcripciones reales (`transcripciones/`, `reuniones/`). Usar `config.example.json` para cambios de configuración por defecto.
- Referencia humana completa: ver [CONTRIBUTING.md](./CONTRIBUTING.md).
