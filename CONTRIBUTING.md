# 📘 Guía de Colaboración y GitFlow en Producción — Suite IA Local

Esta guía define el estándar profesional de control de cambios, ramas, commits, Pull Requests y versiones para todos los repositorios de **Suite IA Local**.

---

## 1. Estrategia de Ramas (GitFlow)

Cada repositorio mantiene **dos ramas permanentes**:

| Rama | Propósito | Reglas |
| :--- | :--- | :--- |
| `main` | **Producción estable.** Todo commit en `main` debe ser funcional y desplegable. | Protegida: **solo recibe cambios vía Pull Request** (sin push directo ni force-push). |
| `develop` | **Integración.** Acumula funcionalidades y correcciones listas para la próxima versión. | Rama base para crear `feature/*` y `fix/*`. |

### Ramas temporales (ciclo de vida corto)
- `feature/<nombre-corto>` — Nuevas funcionalidades (nace de `develop`, se fusiona en `develop` vía PR).
  - Ejemplo: `feature/timeline-json`, `feature/global-hotkeys`
- `fix/<nombre-corto>` — Corrección de errores detectados en desarrollo (nace de `develop`, se fusiona en `develop` vía PR).
  - Ejemplo: `fix/wasapi-bluetooth-reconnect`
- `hotfix/<nombre-corto>` — Corrección urgente en producción (nace de `main`, se fusiona en `main` **y** `develop` vía PR).
- `release/vX.Y.Z` — Preparación de versión (actualización de `BITACORA.md`, pruebas finales, merge a `main` con tag `vX.Y.Z` y back-merge a `develop`).

---

## 2. Flujo Diario Paso a Paso

### Crear una nueva funcionalidad (`feature/*`)
```bash
git checkout develop
git pull origin develop
git checkout -b feature/mi-mejora
# ... desarrolla y prueba ...
git add -A
git commit -m "feat(ui): agregar atajo global para ocultar subtítulos"
git push -u origin feature/mi-mejora
```

### Abrir Pull Request hacia `develop` (desde CLI o GitHub)
```bash
gh pr create --base develop --fill
```

### Promover `develop` a producción (`main`)
Cuando las pruebas pasen y `BITACORA.md` esté actualizada:
```bash
gh pr create --base main --head develop --title "release: v1.4.0" --body "Resumen de cambios incluidos en la versión."
```
Al aprobar y fusionar el PR en `main`, crea el tag semántico:
```bash
git checkout main
git pull origin main
git tag -a v1.4.0 -m "Release v1.4.0"
git push origin v1.4.0
```

---

## 3. Convención de Commits (Conventional Commits)

Usa prefijos claros para generar historiales legibles:
- `feat:` Nueva funcionalidad (`feat(audio): agregar grabador streaming WAV`)
- `fix:` Corrección de error (`fix(ipc): evitar bloqueo de Named Pipe en hilos`)
- `docs:` Cambios en documentación o `BITACORA.md`
- `refactor:` Mejora interna sin cambiar comportamiento externo
- `perf:` Optimización de CPU, memoria o latencia
- `test:` Pruebas automatizadas
- `chore:` Configuración de repositorio, `.gitignore`, templates

---

## 4. Coordinación Multi-Repositorio

Cuando un cambio transversal afecta a varias apps (ej. `icons.py`, `window_utils.py`, protocolo IPC):
1. Crea un **Issue** en el repositorio correspondiente (o en `Suite-IA-Local` si es transversal) y vincúlalo al **GitHub Project**.
2. Usa el mismo nombre de rama en los repos afectados (ej. `feature/multi-monitor-v2`).
3. Referencia el issue en cada PR (`Closes deybar/Suite-IA-Local#1`) para cerrar tareas automáticamente al hacer merge.
