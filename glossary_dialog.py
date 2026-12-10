"""
Diálogo de Gestión de Biblioteca de Glosario Personal (PyQt6).
Permite agregar palabras o frases propias, definir alias fonéticos opcionales,
buscar/filtrar, activar/desactivar entradas e importar/exportar bibliotecas externas
(.json / .txt / .csv) almacenadas fuera del repositorio Git.
"""

import os
from typing import Optional, List
from PyQt6.QtCore import Qt, pyqtSignal, QSize
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QComboBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QAbstractItemView, QFileDialog, QFrame,
    QPlainTextEdit
)
from PyQt6.QtGui import QCursor

from theme_config import get_theme_data
from icons import make_stroke_icon
from window_utils import ensure_widget_on_screen
from glossary_manager import GlossaryManager, get_external_packs_dir


DEFAULT_CATEGORIES = [
    "propias",
    "ingles_tecnico",
    "reuniones_y_gestion",
    "software_y_desarrollo",
    "cloud_datos_e_ia",
    "electronica_y_hardware",
    "frases_ingles_reuniones",
]


class GlossaryDialog(QDialog):
    """Ventana modal independiente (sin padre Frameless+Tool) para administrar el glosario."""

    library_changed = pyqtSignal()

    def __init__(self, manager: GlossaryManager, theme_key: str = "dark_carbon"):
        super().__init__(None)
        self.manager = manager
        self.theme_data = get_theme_data(theme_key)
        self._suppress_item_changed = False

        self.setWindowTitle("Biblioteca Personal de Glosario Técnico")
        self.setMinimumSize(720, 540)
        self.resize(780, 580)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

        self._init_ui()
        self._apply_theme()
        self._reload_categories()
        self._refresh_table()
        ensure_widget_on_screen(self, prefer_cursor_screen=True, bottom_docked=False)

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # 1. Encabezado + contador + ruta local
        top_row = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)

        self.lbl_title = QLabel("📖 Biblioteca de Glosario y Frases Propias", self)
        self.lbl_title.setObjectName("dialog_title")
        title_col.addWidget(self.lbl_title)

        self.lbl_counts = QLabel("", self)
        self.lbl_counts.setObjectName("dialog_subtitle")
        title_col.addWidget(self.lbl_counts)

        top_row.addLayout(title_col)
        top_row.addStretch()

        self.btn_open_dir = QPushButton("Abrir carpeta local", self)
        self.btn_open_dir.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_open_dir.setToolTip(f"Ubicación externa: {os.path.dirname(self.manager.library_path)}")
        self.btn_open_dir.clicked.connect(self._open_data_folder)
        top_row.addWidget(self.btn_open_dir)
        root.addLayout(top_row)

        # 2. Panel de alta rápida (alimentar biblioteca)
        add_box = QFrame(self)
        add_box.setObjectName("section_box")
        add_layout = QVBoxLayout(add_box)
        add_layout.setContentsMargins(10, 10, 10, 10)
        add_layout.setSpacing(6)

        row_add = QHBoxLayout()
        row_add.setSpacing(6)

        self.txt_new_term = QLineEdit(add_box)
        self.txt_new_term.setPlaceholderText("Palabra o frase propia (o varias separadas por coma)...")
        self.txt_new_term.returnPressed.connect(self._on_add_clicked)
        row_add.addWidget(self.txt_new_term, stretch=3)

        self.cmb_category = QComboBox(add_box)
        self.cmb_category.setEditable(True)
        self.cmb_category.setMinimumWidth(150)
        self.cmb_category.setToolTip("Categoría para organizar tus términos")
        row_add.addWidget(self.cmb_category, stretch=1)

        self.txt_aliases = QLineEdit(add_box)
        self.txt_aliases.setPlaceholderText("Alias si suena mal (ej. sampol)")
        self.txt_aliases.setToolTip("Opcional: cómo suele transcribirlo mal Whisper para corregirlo automáticamente")
        self.txt_aliases.returnPressed.connect(self._on_add_clicked)
        row_add.addWidget(self.txt_aliases, stretch=2)

        self.btn_add = QPushButton("Agregar", add_box)
        self.btn_add.setObjectName("btn_primary")
        self.btn_add.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_add.clicked.connect(self._on_add_clicked)
        row_add.addWidget(self.btn_add)

        self.btn_bulk_toggle = QPushButton("Pegar varios...", add_box)
        self.btn_bulk_toggle.setCheckable(True)
        self.btn_bulk_toggle.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_bulk_toggle.toggled.connect(self._toggle_bulk_panel)
        row_add.addWidget(self.btn_bulk_toggle)

        add_layout.addLayout(row_add)

        # Subpanel colapsable para pegar listas largas
        self.bulk_panel = QFrame(add_box)
        bulk_layout = QVBoxLayout(self.bulk_panel)
        bulk_layout.setContentsMargins(0, 4, 0, 0)
        bulk_layout.setSpacing(6)

        self.txt_bulk = QPlainTextEdit(self.bulk_panel)
        self.txt_bulk.setPlaceholderText(
            "Pega múltiples palabras o frases (una por línea o separadas por coma).\n"
            "También puedes indicar alias: término = alias1, alias2"
        )
        self.txt_bulk.setFixedHeight(85)
        bulk_layout.addWidget(self.txt_bulk)

        bulk_btns = QHBoxLayout()
        bulk_btns.addStretch()
        self.btn_bulk_apply = QPushButton("Agregar lista a biblioteca", self.bulk_panel)
        self.btn_bulk_apply.setObjectName("btn_primary")
        self.btn_bulk_apply.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_bulk_apply.clicked.connect(self._on_bulk_add_clicked)
        bulk_btns.addWidget(self.btn_bulk_apply)
        bulk_layout.addLayout(bulk_btns)

        self.bulk_panel.hide()
        add_layout.addWidget(self.bulk_panel)
        root.addWidget(add_box)

        # 3. Buscador y filtro de tabla
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        self.txt_search = QLineEdit(self)
        self.txt_search.setPlaceholderText("Buscar término, frase, categoría o alias...")
        self.txt_search.textChanged.connect(self._refresh_table)
        filter_row.addWidget(self.txt_search, stretch=3)

        self.cmb_filter_cat = QComboBox(self)
        self.cmb_filter_cat.setMinimumWidth(170)
        self.cmb_filter_cat.currentTextChanged.connect(self._refresh_table)
        filter_row.addWidget(self.cmb_filter_cat, stretch=1)

        self.btn_toggle_all = QPushButton("Activar / Desactivar", self)
        self.btn_toggle_all.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_toggle_all.setToolTip("Alterna si todos los términos están activos")
        self.btn_toggle_all.clicked.connect(self._on_toggle_all_clicked)
        filter_row.addWidget(self.btn_toggle_all)

        self.btn_remove = QPushButton("Eliminar seleccionados", self)
        self.btn_remove.setObjectName("btn_danger")
        self.btn_remove.setIcon(make_stroke_icon("trash", "#fca5a5", 13))
        self.btn_remove.setIconSize(QSize(13, 13))
        self.btn_remove.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_remove.clicked.connect(self._on_remove_selected)
        filter_row.addWidget(self.btn_remove)

        root.addLayout(filter_row)

        # 4. Tabla de biblioteca
        self.table = QTableWidget(self)
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Activo", "Término / Frase", "Categoría", "Alias fonéticos", "Origen"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(False)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self._on_table_item_changed)
        root.addWidget(self.table, stretch=1)

        # 5. Barra inferior: Importar / Exportar + feedback + Cerrar
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        self.cmb_import_mode = QComboBox(self)
        self.cmb_import_mode.addItem("Fusionar al importar", "merge")
        self.cmb_import_mode.addItem("Reemplazar al importar", "replace")
        self.cmb_import_mode.setToolTip("Fusionar conserva tus palabras actuales; Reemplazar sustituye la biblioteca")
        bottom_row.addWidget(self.cmb_import_mode)

        self.btn_import = QPushButton("Importar biblioteca...", self)
        self.btn_import.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_import.setToolTip("Importa paquetes externos (.json, .txt, .csv), ej. paquete de inglés técnico")
        self.btn_import.clicked.connect(self._on_import_clicked)
        bottom_row.addWidget(self.btn_import)

        self.btn_export = QPushButton("Exportar biblioteca...", self)
        self.btn_export.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_export.setToolTip("Exporta tu biblioteca actual a un archivo .json o .txt")
        self.btn_export.clicked.connect(self._on_export_clicked)
        bottom_row.addWidget(self.btn_export)

        bottom_row.addStretch()

        self.btn_done = QPushButton("Listo", self)
        self.btn_done.setObjectName("btn_primary")
        self.btn_done.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.btn_done.clicked.connect(self.accept)
        bottom_row.addWidget(self.btn_done)

        root.addLayout(bottom_row)

        self.lbl_feedback = QLabel("", self)
        self.lbl_feedback.setObjectName("feedback_lbl")
        root.addWidget(self.lbl_feedback)

    def _apply_theme(self):
        t = self.theme_data
        bg = t.get("card_bg", "#121214")
        fg = t.get("text_main") or t.get("text_primary") or "#f4f4f5"
        muted = t.get("text_muted") or t.get("text_secondary") or "#a1a1aa"
        accent = t.get("text_accent") or t.get("badge_text") or "#38bdf8"
        border = t.get("border", "#27272a")
        btn_bg = t.get("btn_bg") or t.get("header_bg") or "#18181b"
        btn_hover = t.get("btn_bg_hover") or t.get("btn_hover") or "#27272a"
        btn_border = t.get("btn_border") or t.get("border") or "#3f3f46"

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {bg};
                color: {fg};
            }}
            QLabel#dialog_title {{
                color: {fg};
                font-size: 15px;
                font-weight: 700;
            }}
            QLabel#dialog_subtitle {{
                color: {muted};
                font-size: 11px;
            }}
            QLabel#feedback_lbl {{
                color: {accent};
                font-size: 11px;
                font-weight: 600;
            }}
            QFrame#section_box {{
                background-color: {btn_bg};
                border: 1px solid {border};
                border-radius: 8px;
            }}
            QLineEdit, QComboBox, QPlainTextEdit, QTableWidget {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {btn_border};
                border-radius: 5px;
                padding: 4px 8px;
                font-size: 12px;
            }}
            QHeaderView::section {{
                background-color: {btn_bg};
                color: {muted};
                border: none;
                border-bottom: 1px solid {border};
                padding: 5px 8px;
                font-size: 11px;
                font-weight: 700;
            }}
            QPushButton {{
                background-color: {btn_bg};
                color: {fg};
                border: 1px solid {btn_border};
                border-radius: 5px;
                padding: 5px 11px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {btn_hover};
            }}
            QPushButton#btn_primary {{
                background-color: #0284c7;
                color: #ffffff;
                border: 1px solid #0ea5e9;
            }}
            QPushButton#btn_primary:hover {{
                background-color: #0369a1;
            }}
            QPushButton#btn_danger {{
                background-color: rgba(220, 38, 38, 0.18);
                color: #fca5a5;
                border: 1px solid #dc2626;
            }}
            QPushButton#btn_danger:hover {{
                background-color: rgba(220, 38, 38, 0.34);
            }}
        """)

    def _set_feedback(self, msg: str):
        self.lbl_feedback.setText(msg)

    def _reload_categories(self):
        existing = self.manager.get_categories()
        all_cats: List[str] = []
        for c in DEFAULT_CATEGORIES + existing:
            if c not in all_cats:
                all_cats.append(c)

        curr_add = self.cmb_category.currentText()
        self.cmb_category.clear()
        self.cmb_category.addItems(all_cats)
        if curr_add and curr_add in all_cats:
            self.cmb_category.setCurrentText(curr_add)

        curr_filter = self.cmb_filter_cat.currentText() or "todas"
        self.cmb_filter_cat.blockSignals(True)
        self.cmb_filter_cat.clear()
        self.cmb_filter_cat.addItem("todas")
        self.cmb_filter_cat.addItems(all_cats)
        idx = self.cmb_filter_cat.findText(curr_filter)
        self.cmb_filter_cat.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_filter_cat.blockSignals(False)

    def _refresh_table(self):
        cat_filter = self.cmb_filter_cat.currentText()
        search = self.txt_search.text()
        entries = self.manager.list_entries(category=cat_filter, search=search, only_enabled=False)

        total, active = self.manager.get_counts()
        self.lbl_counts.setText(
            f"{total} términos en biblioteca ({active} activos) • Archivo externo: {self.manager.library_path}"
        )

        self._suppress_item_changed = True
        try:
            self.table.setRowCount(len(entries))
            for row, entry in enumerate(entries):
                chk_item = QTableWidgetItem("")
                chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                chk_item.setCheckState(Qt.CheckState.Checked if entry.get("enabled", True) else Qt.CheckState.Unchecked)
                chk_item.setData(Qt.ItemDataRole.UserRole, entry["term"])

                term_item = QTableWidgetItem(entry["term"])
                cat_item = QTableWidgetItem(entry.get("category", "propias"))
                alias_item = QTableWidgetItem(", ".join(entry.get("aliases", [])))
                src_label = "Propia" if entry.get("source") == "user" else "Importada"
                src_item = QTableWidgetItem(src_label)

                self.table.setItem(row, 0, chk_item)
                self.table.setItem(row, 1, term_item)
                self.table.setItem(row, 2, cat_item)
                self.table.setItem(row, 3, alias_item)
                self.table.setItem(row, 4, src_item)
        finally:
            self._suppress_item_changed = False

    def _toggle_bulk_panel(self, checked: bool):
        self.bulk_panel.setVisible(bool(checked))

    def _on_add_clicked(self):
        raw_term = self.txt_new_term.text().strip()
        if not raw_term:
            self._set_feedback("Escribe una palabra o frase antes de agregar.")
            return
        cat = self.cmb_category.currentText().strip() or "propias"
        raw_aliases = [a.strip() for a in self.txt_aliases.text().split(",") if a.strip()]
        res = self.manager.add_terms(raw_term, category=cat, aliases=raw_aliases or None, source="user")
        self.txt_new_term.clear()
        self.txt_aliases.clear()
        self._reload_categories()
        self._refresh_table()
        self._set_feedback(f"Agregados: {res['added']} • Actualizados: {res['updated']} • Total: {res['total']}")
        self.library_changed.emit()

    def _on_bulk_add_clicked(self):
        raw_text = self.txt_bulk.toPlainText().strip()
        if not raw_text:
            self._set_feedback("Pega al menos un término o frase en el cuadro de lista.")
            return
        cat = self.cmb_category.currentText().strip() or "propias"
        added_total = 0
        updated_total = 0
        for raw_line in raw_text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                left, right = line.split("=", 1)
                aliases = [a.strip() for a in right.split(",") if a.strip()]
                res = self.manager.add_terms(left.strip(), category=cat, aliases=aliases, source="user")
            else:
                res = self.manager.add_terms(line, category=cat, source="user")
            added_total += res["added"]
            updated_total += res["updated"]

        self.txt_bulk.clear()
        self._reload_categories()
        self._refresh_table()
        self._set_feedback(f"Lista procesada — Nuevos: {added_total} • Actualizados: {updated_total}")
        self.library_changed.emit()

    def _on_table_item_changed(self, item: QTableWidgetItem):
        if self._suppress_item_changed or item.column() != 0:
            return
        term = item.data(Qt.ItemDataRole.UserRole)
        if not term:
            return
        enabled = (item.checkState() == Qt.CheckState.Checked)
        self.manager.set_entry_enabled(term, enabled)
        total, active = self.manager.get_counts()
        self.lbl_counts.setText(
            f"{total} términos en biblioteca ({active} activos) • Archivo externo: {self.manager.library_path}"
        )
        self.library_changed.emit()

    def _on_toggle_all_clicked(self):
        total, active = self.manager.get_counts()
        target = (active < total)
        self.manager.set_all_enabled(target)
        self._refresh_table()
        self._set_feedback("Todos los términos activados." if target else "Todos los términos desactivados.")
        self.library_changed.emit()

    def _on_remove_selected(self):
        selected_rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        if not selected_rows:
            self._set_feedback("Selecciona una o más filas para eliminar.")
            return
        terms = []
        for row in selected_rows:
            it = self.table.item(row, 1)
            if it and it.text().strip():
                terms.append(it.text().strip())
        removed = self.manager.remove_terms(terms)
        self._reload_categories()
        self._refresh_table()
        self._set_feedback(f"Eliminados {removed} término(s) de tu biblioteca.")
        self.library_changed.emit()

    def _on_import_clicked(self):
        start_dir = get_external_packs_dir()
        filepath, _ = QFileDialog.getOpenFileName(
            self,
            "Importar biblioteca de glosario",
            start_dir,
            "Bibliotecas (*.json *.txt *.csv);;Todos los archivos (*.*)",
        )
        if not filepath:
            return
        mode = self.cmb_import_mode.currentData() or "merge"
        try:
            res = self.manager.import_library(filepath, mode=mode)
            self._reload_categories()
            self._refresh_table()
            self._set_feedback(
                f"Importado ({os.path.basename(filepath)}): +{res['added']} nuevos, "
                f"{res['updated']} fusionados, total {res['total']}."
            )
            self.library_changed.emit()
        except Exception as e:
            self._set_feedback(f"Error al importar: {e}")

    def _on_export_clicked(self):
        default_file = os.path.join(os.path.dirname(self.manager.library_path), "mi_biblioteca_glosario.json")
        filepath, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar biblioteca de glosario",
            default_file,
            "Biblioteca JSON (*.json);;Lista de texto (*.txt)",
        )
        if not filepath:
            return
        try:
            count = self.manager.export_library(filepath)
            self._set_feedback(f"Exportados {count} términos en {filepath}")
        except Exception as e:
            self._set_feedback(f"Error al exportar: {e}")

    def _open_data_folder(self):
        folder = os.path.dirname(self.manager.library_path)
        os.makedirs(folder, exist_ok=True)
        try:
            os.startfile(folder)
        except Exception as e:
            self._set_feedback(f"No se pudo abrir la carpeta: {e}")
