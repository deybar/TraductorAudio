"""
Utilidades de posicionamiento Multi-Pantalla y seguimiento entre Escritorios Virtuales
de Windows 10/11 (via COM IVirtualDesktopManager) para ventanas flotantes PyQt6.
"""

import os
import ctypes
import uuid
from ctypes import wintypes
from typing import Optional

from PyQt6.QtCore import Qt, QObject, QPoint, QRect, QTimer
from PyQt6.QtWidgets import QApplication, QWidget
from PyQt6.QtGui import QCursor, QGuiApplication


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


class VirtualDesktopHelper:
    """Interfaz segura con IVirtualDesktopManager de Windows 10/11 (100% ctypes)."""

    _CLSID_VDM = _GUID("{AA509086-5CA9-4C25-8F95-589D3C07B48A}")
    _IID_VDM = _GUID("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}")
    _CLSCTX_ALL = 23

    @classmethod
    def is_window_on_current_desktop(cls, hwnd: int) -> Optional[bool]:
        """Retorna True si el HWND está en el escritorio virtual activo, False si está en otro, o None si no aplica."""
        if os.name != "nt" or not hwnd:
            return None
        ole32 = ctypes.windll.ole32
        co_init = ole32.CoInitialize(None)
        vdm_ptr = ctypes.c_void_p()
        try:
            hr = ole32.CoCreateInstance(
                ctypes.byref(cls._CLSID_VDM),
                None,
                cls._CLSCTX_ALL,
                ctypes.byref(cls._IID_VDM),
                ctypes.byref(vdm_ptr),
            )
            if hr != 0 or not vdm_ptr.value:
                return None

            vtable = ctypes.cast(
                ctypes.cast(vdm_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                ctypes.POINTER(ctypes.c_void_p),
            )
            # IVirtualDesktopManager::IsWindowOnCurrentVirtualDesktop es el índice 3 del vtable
            is_on_curr = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                wintypes.HWND,
                ctypes.POINTER(wintypes.BOOL),
            )(vtable[3])

            on_current = wintypes.BOOL()
            hr2 = is_on_curr(vdm_ptr, wintypes.HWND(hwnd), ctypes.byref(on_current))
            if hr2 == 0:
                return bool(on_current.value)
            return None
        except Exception:
            return None
        finally:
            if vdm_ptr and vdm_ptr.value:
                try:
                    vt = ctypes.cast(
                        ctypes.cast(vdm_ptr, ctypes.POINTER(ctypes.c_void_p))[0],
                        ctypes.POINTER(ctypes.c_void_p),
                    )
                    release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])
                    release_fn(vdm_ptr)
                except Exception:
                    pass
            if co_init in (0, 1):
                try:
                    ole32.CoUninitialize()
                except Exception:
                    pass

    @classmethod
    def move_widget_to_current_desktop(cls, widget: QWidget, activate: bool = False) -> bool:
        """
        Si el widget visible quedó en otro escritorio virtual de Windows, lo traslada
        suavemente al escritorio virtual actual sin perder su posición ni robar foco innecesariamente.
        """
        if os.name != "nt" or widget is None:
            return False
        try:
            hwnd = int(widget.winId())
        except Exception:
            return False

        on_curr = cls.is_window_on_current_desktop(hwnd)
        if on_curr is False:
            pos = widget.pos()
            was_visible = widget.isVisible()
            if was_visible:
                widget.hide()
            if not activate:
                widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            widget.move(pos)
            widget.show()
            widget.raise_()
            if activate:
                widget.activateWindow()
            else:
                widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
            return True
        return False


def get_screen_for_point(point: Optional[QPoint] = None):
    """Obtiene la pantalla que contiene el punto dado (soporta coordenadas negativas multi-monitor)."""
    if point is not None:
        scr = QGuiApplication.screenAt(point)
        if scr is not None:
            return scr
    cursor_scr = QGuiApplication.screenAt(QCursor.pos())
    if cursor_scr is not None:
        return cursor_scr
    return QGuiApplication.primaryScreen()


def clamp_point_to_screen(pos: QPoint, width: int, height: int, screen=None, margin: int = 8) -> QPoint:
    """Ajusta una posición (x, y) para que el rectángulo quepa por completo dentro de la pantalla."""
    scr = screen or get_screen_for_point(pos)
    if scr is None:
        return pos
    avail = scr.availableGeometry()
    x = max(avail.left() + margin, min(avail.right() - width - margin, pos.x()))
    y = max(avail.top() + margin, min(avail.bottom() - height - margin, pos.y()))
    return QPoint(x, y)


def ensure_widget_on_screen(
    widget: QWidget,
    prefer_cursor_screen: bool = False,
    margin: int = 16,
    bottom_docked: bool = True,
) -> bool:
    """
    Garantiza que la barra superior del widget esté visible dentro de alguna pantalla conectada.
    Retorna True si tuvo que reubicar la ventana.
    """
    app = QApplication.instance()
    if app is None:
        return False
    screens = app.screens()
    if not screens:
        return False

    geo = widget.geometry()
    header_rect = QRect(geo.x() + 20, geo.y() + 4, max(40, geo.width() - 40), 28)
    for scr in screens:
        if scr.availableGeometry().intersects(header_rect):
            return False

    target_scr = None
    if prefer_cursor_screen:
        target_scr = QGuiApplication.screenAt(QCursor.pos())
    if target_scr is None:
        target_scr = app.primaryScreen() or screens[0]

    avail = target_scr.availableGeometry()
    w = min(max(widget.minimumWidth(), geo.width()), max(200, avail.width() - margin * 2))
    h = min(max(widget.minimumHeight(), geo.height()), max(44, avail.height() - margin * 2))
    nx = avail.left() + (avail.width() - w) // 2
    if bottom_docked:
        ny = avail.bottom() - h - margin
    else:
        ny = avail.top() + (avail.height() - h) // 2

    widget.setGeometry(nx, ny, w, h)
    return True


class DesktopFollowController(QObject):
    """
    Controlador ligero para ventanas flotantes multi-pantalla:
    - Rescata la ventana si se desconecta o cambia una pantalla (multi-monitor).
    - Las ventanas flotantes con Qt.WindowType.Tool (WS_EX_TOOLWINDOW) son gestionadas
      nativamente por Windows en todos los escritorios virtuales sin parpadeo en la barra de tareas.
    """

    def __init__(
        self,
        widget: QWidget,
        follow_virtual_desktops: bool = True,
        check_interval_ms: int = 900,
        on_screen_changed_cb=None,
    ):
        super().__init__(widget)
        self.widget = widget
        self.follow_virtual_desktops = follow_virtual_desktops
        self.on_screen_changed_cb = on_screen_changed_cb

        app = QApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._on_screens_changed)
            app.screenRemoved.connect(self._on_screens_changed)
            app.primaryScreenChanged.connect(self._on_screens_changed)

    def _on_screens_changed(self, *_args):
        if self.on_screen_changed_cb:
            try:
                self.on_screen_changed_cb()
                return
            except Exception:
                pass
        ensure_widget_on_screen(self.widget)

    def bring_to_current_desktop_and_screen(self, activate: bool = True, prefer_cursor_screen: bool = False):
        """Asegura visibilidad en pantalla y foco limpio al invocar la app."""
        ensure_widget_on_screen(self.widget, prefer_cursor_screen=prefer_cursor_screen)
        self.widget.show()
        self.widget.raise_()
        if activate:
            self.widget.activateWindow()
