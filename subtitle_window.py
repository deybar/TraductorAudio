"""
Ventana Flotante de Subtítulos de Película en Tiempo Real (PyQt6).
Estilo cinematográfico de alta legibilidad sobre cualquier fondo (vídeos, Teams, presentaciones).
Totalmente arrastrable, redimensionable, con barra de herramientas colapsable en icono contenedor,
indicador de estado luminoso minimalista (sin textos que estorben) y soporte para nueva sesión (.txt).
"""

import sys
import os
import time
from typing import Dict, Any, Optional, List
from PyQt6.QtCore import Qt, QPoint, pyqtSignal, QRect, QSize, QTimer
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextBrowser,
    QPushButton, QGraphicsDropShadowEffect, QFrame, QSlider,
    QMenu, QSizeGrip, QSizePolicy, QInputDialog
)
from PyQt6.QtGui import QColor, QFont, QCursor, QAction, QIcon, QTextCursor

from theme_config import THEMES, get_theme_data, save_config
from icons import make_stroke_icon
from window_utils import (
    DesktopFollowController,
    ensure_widget_on_screen,
    get_screen_for_point,
)

class SubtitleTurn:
    """Representa una intervención continua de un interlocutor con pares frase a frase (EN, ES)."""
    def __init__(self, speaker: str, text_en: str, text_es: str):
        self.speaker = speaker
        self.pairs: List[tuple] = []
        if text_en or text_es:
            self.pairs.append((text_en, text_es))
        self.last_update_time = time.time()

    @property
    def full_text_en(self) -> str:
        return " ".join(p[0] for p in self.pairs if p[0]).strip()

    @property
    def full_text_es(self) -> str:
        return " ".join(p[1] for p in self.pairs if p[1]).strip()

    def add_chunk(self, text_en: str, text_es: str):
        if text_en or text_es:
            self.pairs.append((text_en, text_es))
        self.last_update_time = time.time()

class DraggableHeader(QFrame):
    """Barra superior que permite arrastrar la ventana de subtítulos con el ratón."""
    def __init__(self, parent_window):
        super().__init__()
        self.window = parent_window
        self.setCursor(QCursor(Qt.CursorShape.SizeAllCursor))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window.start_drag(event.globalPosition().toPoint())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.window.do_drag(event.globalPosition().toPoint())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window.end_drag()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class StopConfirmPopup(QWidget):
    """Popover flotante sutil y no bloqueante junto al botón de grabación para confirmar detención."""
    confirmed = pyqtSignal()
    cancelled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Popup |
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self.box = QFrame(self)
        self.box.setObjectName("confirm_popup_box")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(18)
        shadow.setColor(QColor(0, 0, 0, 175))
        shadow.setOffset(0, 4)
        self.box.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self.box)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        self.lbl_title = QLabel("¿Detener la grabación?", self.box)
        self.lbl_title.setObjectName("confirm_popup_title")
        layout.addWidget(self.lbl_title)

        self.lbl_desc = QLabel("Se guardará el audio (.wav), la transcripción (.md) y el respaldo (.txt).", self.box)
        self.lbl_desc.setObjectName("confirm_popup_desc")
        self.lbl_desc.setWordWrap(True)
        layout.addWidget(self.lbl_desc)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 2, 0, 0)
        btn_row.setSpacing(6)
        btn_row.addStretch()

        self.btn_no = QPushButton("Cancelar", self.box)
        self.btn_no.setObjectName("btn_confirm_stop_no")
        self.btn_no.setFixedHeight(24)
        self.btn_no.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_no.clicked.connect(self._on_cancel)
        btn_row.addWidget(self.btn_no)

        self.btn_yes = QPushButton("Sí, detener", self.box)
        self.btn_yes.setObjectName("btn_confirm_stop_yes")
        self.btn_yes.setFixedHeight(24)
        self.btn_yes.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_yes.clicked.connect(self._on_confirm)
        btn_row.addWidget(self.btn_yes)

        layout.addLayout(btn_row)
        outer.addWidget(self.box)
        self.setFixedWidth(285)

    def apply_theme(self, theme_data: Dict[str, str]):
        # Fondo sutilmente más resaltado para distinguir el popover de la tarjeta principal
        card_q = QColor(theme_data["card_bg"])
        if card_q.lightness() < 128:
            popup_bg = card_q.lighter(145).name()
            border_col = "#ef4444"
        else:
            popup_bg = "#ffffff"
            border_col = "#dc2626"

        self.box.setStyleSheet(f"""
            QFrame#confirm_popup_box {{
                background-color: {popup_bg};
                border: 1px solid {border_col};
                border-radius: 8px;
            }}
            QLabel#confirm_popup_title {{
                color: {theme_data['text_primary']};
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 12px;
                font-weight: 700;
            }}
            QLabel#confirm_popup_desc {{
                color: {theme_data['text_secondary']};
                font-family: 'Segoe UI', Arial, sans-serif;
                font-size: 11px;
            }}
            QPushButton#btn_confirm_stop_no {{
                background-color: {theme_data['header_bg']};
                color: {theme_data['text_primary']};
                border: 1px solid {theme_data['border']};
                border-radius: 4px;
                padding: 2px 10px;
                font-size: 11px;
                font-weight: 600;
            }}
            QPushButton#btn_confirm_stop_no:hover {{
                background-color: {theme_data['btn_hover']};
                border-color: {theme_data['text_accent']};
            }}
            QPushButton#btn_confirm_stop_yes {{
                background-color: #dc2626;
                color: #ffffff;
                border: 1px solid #ef4444;
                border-radius: 4px;
                padding: 2px 10px;
                font-size: 11px;
                font-weight: 700;
            }}
            QPushButton#btn_confirm_stop_yes:hover {{
                background-color: #ef4444;
            }}
        """)

    def popup_near(self, anchor_widget: QWidget):
        """Muestra el popover justo debajo (o encima si no hay espacio) del botón que lo invocó."""
        self.adjustSize()
        anchor_top_left = anchor_widget.mapToGlobal(QPoint(0, 0))
        pos = QPoint(anchor_top_left.x(), anchor_top_left.y() + anchor_widget.height() + 4)
        screen = get_screen_for_point(anchor_top_left)
        if screen is not None:
            avail = screen.availableGeometry()
            if pos.y() + self.height() > avail.bottom():
                pos.setY(anchor_top_left.y() - self.height() - 4)
            if pos.x() + self.width() > avail.right():
                pos.setX(avail.right() - self.width() - 6)
            if pos.x() < avail.left():
                pos.setX(avail.left() + 6)
            if pos.y() < avail.top():
                pos.setY(avail.top() + 6)
        self.move(pos)
        self.show()
        self.raise_()

    def _on_confirm(self):
        self.hide()
        self.confirmed.emit()

    def _on_cancel(self):
        self.hide()
        self.cancelled.emit()


class SubtitleWindow(QWidget):
    # Señales para comunicar cambios con el orquestador principal
    start_recording_requested = pyqtSignal()
    stop_recording_requested = pyqtSignal()
    toggle_mic_mute_requested = pyqtSignal(bool)
    toggle_pause_requested = pyqtSignal()
    toggle_source_requested = pyqtSignal()
    clear_subtitles_requested = pyqtSignal()
    open_file_requested = pyqtSignal()
    open_audio_requested = pyqtSignal()
    open_txt_backup_requested = pyqtSignal()
    open_folder_requested = pyqtSignal()
    theme_changed = pyqtSignal(str)
    latency_mode_changed = pyqtSignal(str)
    model_changed = pyqtSignal(str)
    glossary_changed = pyqtSignal(str)
    refine_wav_requested = pyqtSignal()

    def __init__(self, config: Dict[str, Any]):
        super().__init__()
        self.config = config
        self.theme_data = get_theme_data(self.config.get("theme", "dark_carbon"))

        self._is_dragging = False
        self._drag_start_offset = QPoint(0, 0)
        self.is_recording = False
        self.is_stopping = False
        self.is_paused = False
        self.is_mic_muted = False
        self.current_source = self.config.get("audio_source", "loopback")
        self.display_mode = self.config.get("display_mode", "bilingual")
        self.font_size = self.config.get("font_size", 16)
        self.tools_expanded = self.config.get("tools_expanded", False)

        # Historial de turnos continuos para lectura fluida sin filas duplicadas
        self.turns: List[SubtitleTurn] = []
        self.max_saved_turns = 60
        self._active_draft: Optional[tuple] = None  # (speaker, text_en, text_es) provisional en vivo

        self._init_ui()

        # Restaurar posición y tamaño guardados ANTES de aplicar tema
        x = self.config.get("window_pos_x", 240)
        y = self.config.get("window_pos_y", 520)
        w = self.config.get("window_width", 820)
        h = self.config.get("window_height", 160)
        if x == 0 and y == 0:
            x, y, w, h = 240, 520, 820, 160
        self.setGeometry(x, y, w, h)
        self.ensure_on_screen()

        self.apply_theme(self.config.get("theme", "dark_carbon"))
        self.set_window_opacity_percent(self.config.get("opacity", 92))

        # Seguimiento automático multi-pantalla y multi-escritorio virtual de Windows
        self.desktop_controller = DesktopFollowController(
            self,
            follow_virtual_desktops=True,
            on_screen_changed_cb=self.ensure_on_screen,
        )

    def _init_ui(self):
        self.setWindowTitle("Subtítulos en Vivo (100% Local)")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(6, 6, 6, 6)

        # Contenedor estilo tarjeta de cine
        self.card = QFrame(self)
        self.card.setObjectName("card")
        self.card_layout = QVBoxLayout(self.card)
        self.card_layout.setContentsMargins(10, 6, 10, 8)
        self.card_layout.setSpacing(4)

        # Sombra suave exterior
        self.shadow = QGraphicsDropShadowEffect(self)
        self.shadow.setBlurRadius(20)
        self.shadow.setColor(QColor(0, 0, 0, 160))
        self.shadow.setOffset(0, 4)
        self.card.setGraphicsEffect(self.shadow)

        # --- BARRA SUPERIOR (HEADER MINIMALISTA) ---
        self.header = DraggableHeader(self)
        self.header.setObjectName("header")
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(6)

        # Tirador de arrastre
        self.drag_icon = QLabel("⠿", self.header)
        self.drag_icon.setToolTip("Arrastra desde aquí para mover los subtítulos")
        self.drag_icon.setStyleSheet("font-size: 13px; font-weight: bold; color: #71717a;")
        header_layout.addWidget(self.drag_icon)

        # Indicador de estado y actividad (Solo punto luminoso, sin títulos que ocupen espacio)
        self.status_dot = QLabel("●", self.header)
        self.status_dot.setStyleSheet("color: #ef4444; font-size: 14px;")
        self._update_status_tooltip()
        header_layout.addWidget(self.status_dot)

        # Botón principal de Grabación (siempre visible en el header)
        self.btn_record = QPushButton("Iniciar grabación", self.header)
        self.btn_record.setObjectName("btn_record")
        self.btn_record.setFixedHeight(22)
        self.btn_record.setIconSize(QSize(13, 13))
        self.btn_record.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_record.clicked.connect(self._on_record_clicked)
        header_layout.addWidget(self.btn_record)
        self._update_record_button_visual()

        header_layout.addStretch()

        # =========================================================
        # CONTENEDOR COLAPSABLE DE BOTONES DE HERRAMIENTAS
        # =========================================================
        self.tools_container = QWidget(self.header)
        self.tools_container.setObjectName("tools_container")
        self.tools_layout = QHBoxLayout(self.tools_container)
        self.tools_layout.setContentsMargins(0, 0, 0, 0)
        self.tools_layout.setSpacing(5)

        # 1. Botón Mutear / Activar Micrófono
        self.btn_mic_mute = QPushButton("", self.tools_container)
        self.btn_mic_mute.setObjectName("btn_mic_mute")
        self.btn_mic_mute.setFixedSize(26, 22)
        self.btn_mic_mute.setIconSize(QSize(14, 14))
        self.btn_mic_mute.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_mic_mute.clicked.connect(self._on_mic_mute_clicked)
        self.tools_layout.addWidget(self.btn_mic_mute)
        self._update_mic_mute_visual()

        # 2. Botón Play/Pausa
        self.btn_pause = QPushButton("", self.tools_container)
        self.btn_pause.setToolTip("Pausar / Reanudar traducción")
        self.btn_pause.setFixedSize(26, 22)
        self.btn_pause.setIconSize(QSize(13, 13))
        self.btn_pause.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_pause.clicked.connect(self._on_pause_clicked)
        self.tools_layout.addWidget(self.btn_pause)

        # 3. Botón Fuente de Audio (PC vs Mic)
        src_label = "Mic" if self.current_source == "microphone" else "PC"
        self.btn_source = QPushButton(src_label, self.tools_container)
        self.btn_source.setToolTip("Cambiar entre Audio del PC (Loopback) y Micrófono")
        self.btn_source.setFixedHeight(22)
        self.btn_source.setIconSize(QSize(13, 13))
        self.btn_source.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_source.setStyleSheet("padding: 2px 6px; font-size: 11px; font-weight: 600;")
        self.btn_source.clicked.connect(self._on_source_clicked)
        self.tools_layout.addWidget(self.btn_source)

        # 4. Botón Modo de Subtítulos (Bilingüe / Solo ES / Solo EN)
        mode_labels = {
            "bilingual": "Bilingüe",
            "spanish_only": "Solo Español",
            "english_only": "Solo Inglés"
        }
        self.btn_mode = QPushButton(mode_labels.get(self.display_mode, "Bilingüe"), self.tools_container)
        self.btn_mode.setToolTip("Modo: Bilingüe, Solo Español o Solo Inglés")
        self.btn_mode.setFixedHeight(22)
        self.btn_mode.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_mode.setStyleSheet("padding: 2px 6px; font-size: 11px; font-weight: 600;")
        self.btn_mode.clicked.connect(self._on_mode_clicked)
        self.tools_layout.addWidget(self.btn_mode)

        # 5. Botones de tamaño de fuente
        self.btn_font_minus = QPushButton("A-", self.tools_container)
        self.btn_font_minus.setToolTip("Reducir tamaño del texto")
        self.btn_font_minus.setFixedSize(24, 22)
        self.btn_font_minus.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_font_minus.clicked.connect(self._decrease_font)
        self.tools_layout.addWidget(self.btn_font_minus)

        self.btn_font_plus = QPushButton("A+", self.tools_container)
        self.btn_font_plus.setToolTip("Aumentar tamaño del texto")
        self.btn_font_plus.setFixedSize(24, 22)
        self.btn_font_plus.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_font_plus.clicked.connect(self._increase_font)
        self.tools_layout.addWidget(self.btn_font_plus)

        # 6. Botón abrir archivo .md principal
        self.btn_txt = QPushButton(".md", self.tools_container)
        self.btn_txt.setToolTip("Abrir la transcripción Markdown (.md) de esta sesión")
        self.btn_txt.setFixedHeight(22)
        self.btn_txt.setIconSize(QSize(13, 13))
        self.btn_txt.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_txt.setStyleSheet("padding: 2px 6px; font-size: 11px; font-weight: 600;")
        self.btn_txt.clicked.connect(lambda: self.open_file_requested.emit())
        self.tools_layout.addWidget(self.btn_txt)

        # 7. Botón Limpiar
        self.btn_clear = QPushButton("", self.tools_container)
        self.btn_clear.setToolTip("Limpiar texto en pantalla")
        self.btn_clear.setFixedSize(24, 22)
        self.btn_clear.setIconSize(QSize(13, 13))
        self.btn_clear.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_clear.clicked.connect(self.clear_subtitles)
        self.tools_layout.addWidget(self.btn_clear)

        # 8. Menú de Configuración (Temas, Transparencia, Latencia, Modelo IA)
        self.btn_settings = QPushButton("", self.tools_container)
        self.btn_settings.setToolTip("Configuración (temas, opacidad, latencia, modelo IA...)")
        self.btn_settings.setFixedSize(24, 22)
        self.btn_settings.setIconSize(QSize(14, 14))
        self.btn_settings.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_settings.clicked.connect(self._show_settings_menu)
        self.tools_layout.addWidget(self.btn_settings)

        # 9. Botón Minimizar a Bandeja
        self.btn_min = QPushButton("", self.tools_container)
        self.btn_min.setToolTip("Minimizar a la bandeja del sistema")
        self.btn_min.setFixedSize(24, 22)
        self.btn_min.setIconSize(QSize(13, 13))
        self.btn_min.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_min.clicked.connect(self.hide)
        self.tools_layout.addWidget(self.btn_min)

        header_layout.addWidget(self.tools_container)

        # =========================================================
        # BOTÓN PLEGABLE / DESPLEGABLE DE HERRAMIENTAS (4 CUADRITOS / >>)
        # =========================================================
        self.btn_toggle_tools = QPushButton("", self.header)
        self.btn_toggle_tools.setObjectName("btn_toggle_tools")
        self.btn_toggle_tools.setToolTip("Mostrar barra de herramientas")
        self.btn_toggle_tools.setFixedSize(26, 22)
        self.btn_toggle_tools.setIconSize(QSize(14, 14))
        self.btn_toggle_tools.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_toggle_tools.clicked.connect(self.toggle_tools)
        header_layout.addWidget(self.btn_toggle_tools)

        # Botón Cerrar discreto
        self.btn_close = QPushButton("", self.header)
        self.btn_close.setToolTip("Cerrar traductor de audio")
        self.btn_close.setFixedSize(24, 22)
        self.btn_close.setIconSize(QSize(13, 13))
        self.btn_close.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_close.clicked.connect(self.close)
        header_layout.addWidget(self.btn_close)

        # Aplicar estado colapsado inicial
        self.tools_container.setVisible(self.tools_expanded)
        self._update_toggle_button_visual()

        self.card_layout.addWidget(self.header)

        # Popover flotante de confirmación junto al botón de grabación
        self.stop_confirm_popup = StopConfirmPopup(self)
        self.stop_confirm_popup.confirmed.connect(self._confirm_stop_recording)
        self.stop_confirm_popup.cancelled.connect(self._cancel_stop_recording)

        # --- ÁREA DE SUBTÍTULOS CINEMATOGRÁFICOS ---
        self.subtitles_view = QTextBrowser(self.card)
        self.subtitles_view.setOpenExternalLinks(False)
        self.subtitles_view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.subtitles_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.subtitles_view.setFrameShape(QFrame.Shape.NoFrame)
        self.subtitles_view.setPlaceholderText("Haz clic en 'Iniciar grabación' para comenzar a transcribir y traducir...")
        self.card_layout.addWidget(self.subtitles_view)

        # Barra inferior con tirador de tamaño
        bottom_frame = QFrame(self.card)
        bottom_layout = QHBoxLayout(bottom_frame)
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.addStretch()
        
        self.size_grip = QSizeGrip(bottom_frame)
        self.size_grip.setToolTip("Arrastra desde la esquina para cambiar el tamaño")
        bottom_layout.addWidget(self.size_grip)
        self.card_layout.addWidget(bottom_frame)

        main_layout.addWidget(self.card)

    def toggle_tools(self):
        """Muestra u oculta los botones dentro del icono contenedor."""
        self.tools_expanded = self.tools_container.isHidden()
        self.tools_container.setVisible(self.tools_expanded)
        self.config["tools_expanded"] = self.tools_expanded
        save_config(self.config)
        self._update_toggle_button_visual()

    def _refresh_static_icons(self):
        """Renderiza los iconos minimalistas de trazos adaptados al color del tema activo."""
        fg = self.theme_data["text_primary"]
        self.btn_pause.setIcon(make_stroke_icon("play" if self.is_paused else "pause", fg, 13))
        self.btn_source.setIcon(make_stroke_icon("mic" if self.current_source == "microphone" else "speaker", fg, 13))
        self.btn_txt.setIcon(make_stroke_icon("file_txt", fg, 13))
        self.btn_clear.setIcon(make_stroke_icon("trash", fg, 13))
        self.btn_settings.setIcon(make_stroke_icon("settings", fg, 14))
        self.btn_min.setIcon(make_stroke_icon("minimize", fg, 13))
        self.btn_close.setIcon(make_stroke_icon("close", fg, 13))

    def _update_toggle_button_visual(self):
        t = self.theme_data
        is_open = not self.tools_container.isHidden()
        if is_open:
            self.btn_toggle_tools.setIcon(make_stroke_icon("collapse_right", "#000000", 14, stroke_width=1.8))
            self.btn_toggle_tools.setStyleSheet(f"""
                QPushButton#btn_toggle_tools {{
                    background: {t['text_accent']};
                    border: 1px solid {t['text_accent']};
                }}
            """)
            self.btn_toggle_tools.setToolTip("Ocultar barra de herramientas")
        else:
            self.btn_toggle_tools.setIcon(make_stroke_icon("grid", t["text_primary"], 14))
            self.btn_toggle_tools.setStyleSheet("")
            self.btn_toggle_tools.setToolTip("Mostrar barra de herramientas (Micrófono, Pausa, Modos, Configuración...)")

    def _update_record_button_visual(self):
        if self.is_stopping:
            self.btn_record.setEnabled(False)
            self.btn_record.setText("Deteniendo...")
            self.btn_record.setIcon(make_stroke_icon("hourglass", "#111827", 13, stroke_width=1.7))
            self.btn_record.setToolTip("Deteniendo la grabación y guardando .md, .wav y .txt...")
            self.btn_record.setStyleSheet("""
                QPushButton#btn_record {
                    background-color: #f59e0b;
                    color: #111827;
                    border: 1px solid #fbbf24;
                    border-radius: 4px;
                    padding: 2px 9px;
                    font-size: 11px;
                    font-weight: 700;
                }
            """)
        elif self.is_recording:
            self.btn_record.setEnabled(True)
            self.btn_record.setText("Grabando")
            self.btn_record.setIcon(make_stroke_icon("stop_square", "#ffffff", 13, stroke_width=1.7))
            self.btn_record.setToolTip("Haz clic para detener y guardar la grabación")
            self.btn_record.setStyleSheet("""
                QPushButton#btn_record {
                    background-color: #16a34a;
                    color: #ffffff;
                    border: 1px solid #22c55e;
                    border-radius: 4px;
                    padding: 2px 9px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton#btn_record:hover {
                    background-color: #22c55e;
                    border-color: #4ade80;
                }
                QPushButton#btn_record:pressed {
                    background-color: #15803d;
                    color: #ffffff;
                }
            """)
        else:
            self.btn_record.setEnabled(True)
            self.btn_record.setText("Iniciar grabación")
            self.btn_record.setIcon(make_stroke_icon("record_circle", "#ffffff", 13, stroke_width=1.7))
            self.btn_record.setToolTip("Haz clic para iniciar una nueva grabación y guardar la transcripción")
            self.btn_record.setStyleSheet("""
                QPushButton#btn_record {
                    background-color: #dc2626;
                    color: #ffffff;
                    border: 1px solid #ef4444;
                    border-radius: 4px;
                    padding: 2px 9px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton#btn_record:hover {
                    background-color: #ef4444;
                    border-color: #f87171;
                }
                QPushButton#btn_record:pressed {
                    background-color: #b91c1c;
                    color: #ffffff;
                }
            """)

    def _update_mic_mute_visual(self):
        if self.is_mic_muted:
            self.btn_mic_mute.setIcon(make_stroke_icon("mic_off", "#ffffff", 14, stroke_width=1.7))
            self.btn_mic_mute.setToolTip("Micrófono silenciado — Haz clic para activar tu micrófono")
            self.btn_mic_mute.setStyleSheet("""
                QPushButton#btn_mic_mute {
                    background-color: #dc2626;
                    color: #ffffff;
                    border: 1px solid #ef4444;
                    border-radius: 4px;
                }
                QPushButton#btn_mic_mute:hover {
                    background-color: #ef4444;
                }
            """)
        else:
            self.btn_mic_mute.setIcon(make_stroke_icon("mic", self.theme_data["text_primary"], 14))
            self.btn_mic_mute.setToolTip("Haz clic para silenciar (mutear) tu micrófono")
            self.btn_mic_mute.setStyleSheet("")

    def set_mic_muted_state(self, muted: bool):
        """Actualiza el estado visual del botón de micrófono sin emitir señal."""
        self.is_mic_muted = bool(muted)
        self._update_mic_mute_visual()

    def _update_status_tooltip(self):
        """Actualiza el tooltip del punto de estado sin ensuciar la ventana con texto."""
        if self.is_stopping:
            tip = "🟡 Deteniendo grabación y guardando archivo .txt..."
        elif not self.is_recording:
            tip = "🔴 En espera: Haz clic en 'Iniciar grabación' para comenzar"
        elif self.is_paused:
            tip = "🟡 Grabación en pausa (Clic en ▶ para reanudar)"
        else:
            src_str = "Audio del PC (Loopback)" if self.current_source == "loopback" else "Micrófono"
            tip = f"🟢 Grabando: Escuchando {src_str} (EN ➔ ES) - 100% Local"
        self.status_dot.setToolTip(tip)

    def apply_theme(self, theme_key: str):
        """Aplica la paleta de colores y estilos CSS al popup."""
        self.theme_data = get_theme_data(theme_key)
        self.config["theme"] = theme_key
        t = self.theme_data

        card_style = f"""
            QFrame#card {{
                background-color: {t['card_bg']};
                border: 1px solid {t['border']};
                border-radius: 8px;
            }}
            QPushButton {{
                background: {t['header_bg']};
                color: {t['text_primary']};
                border: 1px solid {t['border']};
                border-radius: 4px;
                font-family: 'Segoe UI', Arial, sans-serif;
            }}
            QPushButton:hover {{
                background: {t['btn_hover']};
                border-color: {t['text_accent']};
            }}
            QPushButton:pressed {{
                background: {t['text_accent']};
                color: #000000;
            }}
            QLabel {{
                color: {t['text_primary']};
                font-family: 'Segoe UI', Arial, sans-serif;
            }}
            QTextBrowser {{
                background: transparent;
                border: none;
                color: {t['text_primary']};
                font-family: 'Segoe UI', 'Helvetica Neue', Arial, sans-serif;
                selection-background-color: {t['text_accent']};
                selection-color: #000000;
            }}
        """
        self.card.setStyleSheet(card_style)
        self.stop_confirm_popup.apply_theme(t)
        self._refresh_static_icons()
        self._update_toggle_button_visual()
        self._update_record_button_visual()
        self._update_mic_mute_visual()
        if hasattr(self, "turns") and self.turns:
            self._render_all_subtitles()

    def set_window_opacity_percent(self, opacity_percent: int):
        val = max(50, min(100, opacity_percent))
        self.config["opacity"] = val
        self.setWindowOpacity(val / 100.0)

    def update_audio_activity(self, level: float):
        """Hace parpadear el punto luminoso cuando hay audio presente sin agregar texto."""
        if self.is_stopping:
            self.status_dot.setStyleSheet("color: #f59e0b; font-size: 14px;")
            return

        if not self.is_recording:
            self.status_dot.setStyleSheet("color: #ef4444; font-size: 14px;")
            return

        if self.is_paused:
            self.status_dot.setStyleSheet("color: #f59e0b; font-size: 14px;")
            return

        if level > 0.05:
            # Verde vibrante cuando se detecta voz/audio
            self.status_dot.setStyleSheet("color: #22c55e; font-size: 14px; font-weight: bold;")
        else:
            # Verde normal en reposo
            self.status_dot.setStyleSheet("color: #10b981; font-size: 14px;")

    def set_status_message(self, msg: str):
        """Actualiza el tooltip del punto de estado."""
        self.status_dot.setToolTip(msg)

    def set_draft_subtitle(self, speaker: str, text_en: str, text_es: str):
        """Muestra o actualiza el borrador provisional en vivo antes de cerrar la frase completa."""
        if not text_en and not text_es:
            return
        self._active_draft = (speaker, text_en, text_es)
        self._render_all_subtitles()

    def clear_draft_subtitle(self):
        if self._active_draft is not None:
            self._active_draft = None
            self._render_all_subtitles()

    def add_subtitle(self, speaker: str, text_en: str, text_es: str):
        """
        Inserta un nuevo fragmento consolidado (reemplazando el borrador provisional)
        o lo concatena al turno activo si es el mismo interlocutor.
        """
        if not text_en and not text_es:
            return

        now = time.time()
        is_system = (speaker.lower() == "sistema")
        if not is_system:
            self._active_draft = None

        # Comprobar si continúa el mismo interlocutor:
        # Mismo hablante, turno reciente (< 7.5s) y longitud moderada (< 450 caracteres)
        can_continue = False
        if self.turns and not is_system:
            last_turn = self.turns[-1]
            if (
                last_turn.speaker == speaker and
                last_turn.speaker != "---SESSION_SEPARATOR---" and
                (now - last_turn.last_update_time < 7.5) and
                (len(last_turn.full_text_es) < 450)
            ):
                can_continue = True

        if can_continue:
            self.turns[-1].add_chunk(text_en, text_es)
        else:
            new_turn = SubtitleTurn(speaker, text_en, text_es)
            self.turns.append(new_turn)
            if len(self.turns) > self.max_saved_turns:
                self.turns.pop(0)

        self._render_all_subtitles()

    def _render_all_subtitles(self):
        """
        Renderiza los subtítulos continuos en HTML con estilo cinematográfico de alta legibilidad.
        Muestra la insignia del hablante solo una vez al iniciar su intervención.
        """
        t = self.theme_data
        es_size = self.font_size
        en_size = max(11, self.font_size - 3)

        html_blocks = []

        for turn in self.turns:
            if turn.speaker == "---SESSION_SEPARATOR---":
                html_blocks.append(
                    f"<div style='margin: 14px 0 10px 0; border-top: 1px dashed {t['border']}; "
                    f"text-align: center; color: {t['text_accent']}; font-size: 11px; font-weight: bold;'>"
                    f"✨ NUEVA SESIÓN DE TRANSCRIPCIÓN INICIADA"
                    f"</div>"
                )
                continue

            speaker = turn.speaker
            is_system = (speaker.lower() == "sistema")

            spk_lower = speaker.lower()
            if "1" in spk_lower:
                spk_color = t.get("speaker_1", "#38bdf8")
            elif "2" in spk_lower:
                spk_color = t.get("speaker_2", "#fbbf24")
            elif "3" in spk_lower:
                spk_color = t.get("speaker_3", "#34d399")
            elif "4" in spk_lower:
                spk_color = t.get("speaker_4", "#f472b6")
            else:
                spk_color = t.get("text_accent", "#38bdf8")

            block = ["<div style='margin-bottom: 12px; line-height: 1.35;'>"]

            # Insignia del Interlocutor (solo UNA vez al comenzar su intervención)
            badge_text = "ℹ Sistema" if is_system else f"● {speaker}"
            block.append(
                f"<div style='margin-bottom: 3px;'>"
                f"<span style='background-color: {t['badge_bg']}; color: {spk_color}; "
                f"border-radius: 3px; padding: 1px 6px; font-size: {en_size}px; font-weight: bold;'>"
                f"{badge_text}</span>"
                f"</div>"
            )

            # Modo Bilingüe (Pedagógico para aprendizaje de inglés):
            # Muestra cada frase en Español con su Inglés correspondiente justo debajo y bien pegado
            if self.display_mode == "bilingual" and not is_system:
                for en_chunk, es_chunk in turn.pairs:
                    block.append(
                        f"<div style='margin-bottom: 6px; line-height: 1.25;'>"
                        f"<div style='color: {t['text_primary']}; font-size: {es_size}px; "
                        f"font-weight: 600; letter-spacing: 0.2px; line-height: 1.25;'>"
                        f"{es_chunk}</div>"
                        f"<div style='color: {t['text_secondary']}; font-size: {en_size}px; "
                        f"font-style: italic; margin-top: 1px; line-height: 1.2;'>"
                        f"&ldquo;{en_chunk}&rdquo;</div>"
                        f"</div>"
                    )

            # Modo Solo Español (o mensaje de Sistema)
            elif self.display_mode == "spanish_only" or is_system:
                block.append(
                    f"<div style='color: {t['text_primary']}; font-size: {es_size}px; "
                    f"font-weight: 600; letter-spacing: 0.2px; line-height: 1.32; margin-top: 2px;'>"
                    f"{turn.full_text_es}</div>"
                )

            # Modo Solo Inglés
            elif self.display_mode == "english_only":
                block.append(
                    f"<div style='color: {t['text_secondary']}; font-size: {en_size}px; "
                    f"font-style: italic; margin-top: 2px; line-height: 1.3;'>"
                    f"&ldquo;{turn.full_text_en}&rdquo;</div>"
                )

            block.append("</div>")
            html_blocks.append("".join(block))

        # Bloque provisional en vivo (se reemplaza al consolidar la frase completa)
        if self._active_draft is not None:
            d_spk, d_en, d_es = self._active_draft
            draft_block = [
                f"<div style='margin-top: 6px; margin-bottom: 6px; padding-left: 8px; "
                f"border-left: 2px solid {t['text_accent']}; opacity: 0.78;'>"
                f"<div style='color: {t['text_accent']}; font-size: 10px; font-weight: 600;'>"
                f"⋯ {d_spk} (completando frase...)</div>"
            ]
            if self.display_mode in ("bilingual", "spanish_only") and d_es:
                draft_block.append(
                    f"<div style='color: {t['text_secondary']}; font-size: {es_size}px; "
                    f"font-style: italic; line-height: 1.25;'>{d_es}</div>"
                )
            if self.display_mode in ("bilingual", "english_only") and d_en:
                draft_block.append(
                    f"<div style='color: {t['text_secondary']}; font-size: {en_size}px; "
                    f"font-style: italic; line-height: 1.2;'>&ldquo;{d_en}&rdquo;</div>"
                )
            draft_block.append("</div>")
            html_blocks.append("".join(draft_block))

        full_html = "".join(html_blocks)

        # Respetar la posición del scroll del usuario
        scroll_bar = self.subtitles_view.verticalScrollBar()
        was_at_bottom = (scroll_bar.value() >= scroll_bar.maximum() - 40) or (scroll_bar.maximum() == 0)

        self.subtitles_view.setHtml(full_html)

        if was_at_bottom:
            self.subtitles_view.moveCursor(QTextCursor.MoveOperation.End)

    def clear_subtitles(self):
        self.turns.clear()
        self._active_draft = None
        self.subtitles_view.clear()
        self.clear_subtitles_requested.emit()

    def _on_record_clicked(self):
        """Inicia la grabación o muestra el popover de confirmación junto al botón."""
        if self.is_stopping:
            return
        if not self.is_recording:
            self.stop_confirm_popup.hide()
            self.is_recording = True
            self.is_paused = False
            self.btn_pause.setIcon(make_stroke_icon("pause", self.theme_data["text_primary"], 13))
            self.btn_pause.setToolTip("Pausar traducción")
            self.status_dot.setStyleSheet("color: #10b981; font-size: 14px;")
            self._update_record_button_visual()
            self._update_status_tooltip()

            if self.turns:
                sep_turn = SubtitleTurn("---SESSION_SEPARATOR---", "", "")
                self.turns.append(sep_turn)
                self._render_all_subtitles()

            self.start_recording_requested.emit()
        else:
            if self.stop_confirm_popup.isVisible():
                self.stop_confirm_popup.hide()
            else:
                self.stop_confirm_popup.popup_near(self.btn_record)

    def _confirm_stop_recording(self):
        """Pasa inmediatamente al estado intermedio amarillo 'Deteniendo...' y dispara el guardado."""
        if not self.is_recording or self.is_stopping:
            return
        self.is_stopping = True
        self.status_dot.setStyleSheet("color: #f59e0b; font-size: 14px;")
        self._update_record_button_visual()
        self._update_status_tooltip()
        # Permitir que Qt pinte el estado amarillo antes de ejecutar la detención
        QTimer.singleShot(30, self.stop_recording_requested.emit)

    def finish_stopping_recording(self):
        """Completa la transición al estado detenido (rojo: 'Iniciar grabación') una vez guardado."""
        self.is_stopping = False
        self.is_recording = False
        self.is_paused = False
        self.btn_pause.setIcon(make_stroke_icon("pause", self.theme_data["text_primary"], 13))
        self.btn_pause.setToolTip("Pausar traducción")
        self.status_dot.setStyleSheet("color: #ef4444; font-size: 14px;")
        self._update_record_button_visual()
        self._update_status_tooltip()

    def _cancel_stop_recording(self):
        """Cancela la solicitud de detener grabación y continúa grabando normalmente."""
        self.stop_confirm_popup.hide()

    def _on_mic_mute_clicked(self):
        self.is_mic_muted = not self.is_mic_muted
        self._update_mic_mute_visual()
        self.toggle_mic_mute_requested.emit(self.is_mic_muted)

    def _on_pause_clicked(self):
        if not self.is_recording:
            return
        self.is_paused = not self.is_paused
        fg = self.theme_data["text_primary"]
        if self.is_paused:
            self.btn_pause.setIcon(make_stroke_icon("play", fg, 13))
            self.btn_pause.setToolTip("Reanudar traducción")
            self.status_dot.setStyleSheet("color: #f59e0b; font-size: 14px;")
        else:
            self.btn_pause.setIcon(make_stroke_icon("pause", fg, 13))
            self.btn_pause.setToolTip("Pausar traducción")
            self.status_dot.setStyleSheet("color: #10b981; font-size: 14px;")

        self._update_status_tooltip()
        self.toggle_pause_requested.emit()

    def _on_source_clicked(self):
        fg = self.theme_data["text_primary"]
        if self.current_source == "loopback":
            self.current_source = "microphone"
            self.btn_source.setText("Mic")
            self.btn_source.setIcon(make_stroke_icon("mic", fg, 13))
        else:
            self.current_source = "loopback"
            self.btn_source.setText("PC")
            self.btn_source.setIcon(make_stroke_icon("speaker", fg, 13))

        self.config["audio_source"] = self.current_source
        self._update_status_tooltip()
        save_config(self.config)
        self.toggle_source_requested.emit()

    def _on_mode_clicked(self):
        modes = ["bilingual", "spanish_only", "english_only"]
        curr_idx = modes.index(self.display_mode) if self.display_mode in modes else 0
        next_mode = modes[(curr_idx + 1) % len(modes)]
        self.display_mode = next_mode
        self.config["display_mode"] = next_mode

        labels = {
            "bilingual": "Bilingüe",
            "spanish_only": "Solo Español",
            "english_only": "Solo Inglés"
        }
        self.btn_mode.setText(labels[next_mode])
        save_config(self.config)
        self._render_all_subtitles()

    def _increase_font(self):
        if self.font_size < 28:
            self.font_size += 2
            self.config["font_size"] = self.font_size
            save_config(self.config)
            self._render_all_subtitles()

    def _decrease_font(self):
        if self.font_size > 12:
            self.font_size -= 2
            self.config["font_size"] = self.font_size
            save_config(self.config)
            self._render_all_subtitles()

    def _show_settings_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(f"""
            QMenu {{
                background-color: {self.theme_data['card_bg']};
                color: {self.theme_data['text_primary']};
                border: 1px solid {self.theme_data['border']};
                border-radius: 6px;
                padding: 4px;
            }}
            QMenu::item:selected {{
                background-color: {self.theme_data['btn_hover']};
                color: {self.theme_data['text_accent']};
            }}
        """)

        # Submenú de Temas
        theme_menu = menu.addMenu("🎨 Cambiar Tema")
        for key, data in THEMES.items():
            act = theme_menu.addAction(data["name"])
            act.triggered.connect(lambda checked, k=key: self._set_theme(k))

        # Submenú de Transparencia
        opac_menu = menu.addMenu("🎚️ Opacidad / Transparencia")
        for pct in [100, 92, 85, 75]:
            act = opac_menu.addAction(f"{pct}%")
            act.triggered.connect(lambda checked, p=pct: self.set_window_opacity_percent(p))

        # Submenú de Latencia / Velocidad de Respuesta
        latency_menu = menu.addMenu("⚡ Modo de Traducción / Latencia")
        latency_options = [
            ("sentence_complete", "🎯 Frase Completa (Borrador + Cierre Fiel) [Recomendado]"),
            ("balanced", "⚖️ Equilibrado (~2.5s)"),
            ("extended", "📖 Párrafos Largos (~4s)"),
            ("ultra_fast", "⚡ Ultra-Rápido (~1.5s, cortes frecuentes)")
        ]
        curr_lat = self.config.get("latency_mode", "sentence_complete")
        for key, label in latency_options:
            prefix = "✓ " if key == curr_lat else "   "
            act = latency_menu.addAction(f"{prefix}{label}")
            act.triggered.connect(lambda checked, k=key: self._set_latency_mode(k))

        # Glosario técnico personalizado (inyectado al prompt de Whisper)
        act_glossary = menu.addAction("📖 Glosario Técnico (Términos / Nombres)...")
        act_glossary.triggered.connect(self._open_glossary_dialog)

        # Refinar última grabación desde .wav (beam=5 + contexto completo)
        act_refine = menu.addAction("🔬 Refinar última grabación desde audio (.wav)")
        act_refine.setEnabled(not self.is_recording and not self.is_stopping)
        act_refine.triggered.connect(lambda: self.refine_wav_requested.emit())

        # Submenú de Modelo Whisper IA
        model_menu = menu.addMenu("🧠 Modelo de Voz IA")
        model_options = [
            ("base.en", "🎯 Base EN (Recomendado - Alta Precisión)"),
            ("small.en", "🧠 Small EN (Máxima Fidelidad Técnica)"),
            ("tiny.en", "⚡ Tiny EN (Ultra-Ligero)")
        ]
        curr_model = self.config.get("model_size", "base.en")
        for m_key, m_label in model_options:
            prefix = "✓ " if m_key == curr_model else "   "
            act = model_menu.addAction(f"{prefix}{m_label}")
            act.triggered.connect(lambda checked, k=m_key: self._set_model_size(k))

        menu.addSeparator()

        # Abrir carpeta y archivos de la sesión (.md, .wav, .txt)
        act_file = menu.addAction("📄 Abrir transcripción Markdown (.md)")
        act_file.triggered.connect(lambda: self.open_file_requested.emit())

        act_audio = menu.addAction("🎵 Reproducir audio grabado (.wav)")
        act_audio.triggered.connect(lambda: self.open_audio_requested.emit())

        act_txt_bak = menu.addAction("📝 Abrir respaldo en texto (.txt)")
        act_txt_bak.triggered.connect(lambda: self.open_txt_backup_requested.emit())

        act_folder = menu.addAction("📁 Ver carpeta de transcripciones")
        act_folder.triggered.connect(lambda: self.open_folder_requested.emit())

        menu.exec(QCursor.pos())

    def _set_theme(self, theme_key: str):
        self.apply_theme(theme_key)
        self.theme_changed.emit(theme_key)

    def _set_latency_mode(self, mode_key: str):
        self.config["latency_mode"] = mode_key
        save_config(self.config)
        self.latency_mode_changed.emit(mode_key)

    def _set_model_size(self, model_key: str):
        self.config["model_size"] = model_key
        save_config(self.config)
        self.model_changed.emit(model_key)

    def _open_glossary_dialog(self):
        current = self.config.get("custom_glossary", "")
        prompt = (
            "Ingresa términos técnicos, acrónimos o nombres propios separados por coma\n"
            "(ej. RF, dBm, mWh, PMIC, 47k, resistor, capacitor, charge beacon, TXRX, PCB):"
        )
        text, ok = QInputDialog.getMultiLineText(
            self,
            "Glosario Técnico Personalizado",
            prompt,
            current
        )
        if ok:
            cleaned = text.strip()
            self.config["custom_glossary"] = cleaned
            save_config(self.config)
            self.glossary_changed.emit(cleaned)

    def ensure_on_screen(self):
        """Garantiza que la ventana sea visible dentro de alguna pantalla conectada."""
        if ensure_widget_on_screen(self, prefer_cursor_screen=False, bottom_docked=True):
            self.save_current_geometry()

    def save_current_geometry(self):
        geo = self.geometry()
        self.config["window_pos_x"] = geo.x()
        self.config["window_pos_y"] = geo.y()
        self.config["window_width"] = geo.width()
        self.config["window_height"] = geo.height()
        save_config(self.config)

    # --- LÓGICA DE ARRASTRE DE VENTANA ---
    def start_drag(self, global_pos: QPoint):
        self._is_dragging = True
        self._drag_start_offset = global_pos - self.pos()

    def do_drag(self, global_pos: QPoint):
        if self._is_dragging:
            self.move(global_pos - self._drag_start_offset)

    def end_drag(self):
        self._is_dragging = False
        self.save_current_geometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.save_current_geometry()
