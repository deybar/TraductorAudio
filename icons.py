"""
Generador de iconos vectoriales minimalistas en formato de trazos (estilo Lucide/Feather)
renderizados con QPainter a alta densidad (HiDPI 2x) sin dependencias externas.
"""

import math
from PyQt6.QtCore import Qt, QRectF, QPointF
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor, QPainterPath


def make_stroke_icon(name: str, color: str = "#f4f4f5", size: int = 14, stroke_width: float = 1.55) -> QIcon:
    """Crea un QIcon minimalista de trazos nítidos en 2x DPI."""
    dpr = 2
    px = size * dpr
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(dpr)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    pen = QPen(QColor(color))
    pen.setWidthF(stroke_width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    # Normalizar coordenadas sobre una cuadrícula virtual de 24x24
    scale = size / 24.0
    painter.scale(scale, scale)

    if name == "mic":
        # Cápsula del micrófono
        painter.drawRoundedRect(QRectF(9.0, 2.5, 6.0, 11.0), 3.0, 3.0)
        # Arco receptor
        path = QPainterPath()
        path.moveTo(5.5, 10.5)
        path.arcTo(QRectF(5.5, 4.5, 13.0, 12.5), 180, 180)
        painter.drawPath(path)
        # Base
        painter.drawLine(QPointF(12.0, 17.0), QPointF(12.0, 21.0))
        painter.drawLine(QPointF(8.5, 21.0), QPointF(15.5, 21.0))

    elif name == "mic_off":
        # Cápsula y arco
        painter.drawRoundedRect(QRectF(9.0, 2.5, 6.0, 11.0), 3.0, 3.0)
        path = QPainterPath()
        path.moveTo(5.5, 10.5)
        path.arcTo(QRectF(5.5, 4.5, 13.0, 12.5), 180, 180)
        painter.drawPath(path)
        painter.drawLine(QPointF(12.0, 17.0), QPointF(12.0, 21.0))
        painter.drawLine(QPointF(8.5, 21.0), QPointF(15.5, 21.0))
        # Trazo diagonal de silenciado
        painter.drawLine(QPointF(3.5, 3.5), QPointF(20.5, 20.5))

    elif name == "pause":
        painter.drawLine(QPointF(8.5, 5.0), QPointF(8.5, 19.0))
        painter.drawLine(QPointF(15.5, 5.0), QPointF(15.5, 19.0))

    elif name == "play":
        path = QPainterPath()
        path.moveTo(7.0, 4.5)
        path.lineTo(19.0, 12.0)
        path.lineTo(7.0, 19.5)
        path.closeSubpath()
        painter.drawPath(path)

    elif name == "speaker":
        path = QPainterPath()
        path.moveTo(4.0, 9.5)
        path.lineTo(8.0, 9.5)
        path.lineTo(13.0, 5.5)
        path.lineTo(13.0, 18.5)
        path.lineTo(8.0, 14.5)
        path.lineTo(4.0, 14.5)
        path.closeSubpath()
        painter.drawPath(path)
        # Ondas de sonido
        arc1 = QPainterPath()
        arc1.arcMoveTo(QRectF(14.5, 8.5, 4.0, 7.0), -55)
        arc1.arcTo(QRectF(14.5, 8.5, 4.0, 7.0), -55, 110)
        painter.drawPath(arc1)
        arc2 = QPainterPath()
        arc2.arcMoveTo(QRectF(16.5, 6.0, 5.0, 12.0), -55)
        arc2.arcTo(QRectF(16.5, 6.0, 5.0, 12.0), -55, 110)
        painter.drawPath(arc2)

    elif name == "file_txt":
        path = QPainterPath()
        path.moveTo(6.0, 3.0)
        path.lineTo(14.0, 3.0)
        path.lineTo(19.0, 8.0)
        path.lineTo(19.0, 21.0)
        path.lineTo(6.0, 21.0)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(14.0, 3.0), QPointF(14.0, 8.0))
        painter.drawLine(QPointF(14.0, 8.0), QPointF(19.0, 8.0))
        painter.drawLine(QPointF(9.0, 13.0), QPointF(16.0, 13.0))
        painter.drawLine(QPointF(9.0, 16.5), QPointF(14.0, 16.5))

    elif name == "trash":
        painter.drawLine(QPointF(4.5, 6.5), QPointF(19.5, 6.5))
        painter.drawLine(QPointF(9.5, 4.0), QPointF(14.5, 4.0))
        path = QPainterPath()
        path.moveTo(6.5, 6.5)
        path.lineTo(7.5, 20.0)
        path.lineTo(16.5, 20.0)
        path.lineTo(17.5, 6.5)
        painter.drawPath(path)
        painter.drawLine(QPointF(10.2, 10.5), QPointF(10.2, 16.5))
        painter.drawLine(QPointF(13.8, 10.5), QPointF(13.8, 16.5))

    elif name == "settings":
        # Engranaje minimalista de trazos
        cx, cy = 12.0, 12.0
        painter.drawEllipse(QPointF(cx, cy), 3.2, 3.2)
        painter.drawEllipse(QPointF(cx, cy), 6.8, 6.8)
        for i in range(8):
            angle = math.radians(i * 45)
            x1 = cx + math.cos(angle) * 6.8
            y1 = cy + math.sin(angle) * 6.8
            x2 = cx + math.cos(angle) * 9.5
            y2 = cy + math.sin(angle) * 9.5
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    elif name == "minimize":
        painter.drawLine(QPointF(5.5, 13.0), QPointF(18.5, 13.0))

    elif name == "close":
        painter.drawLine(QPointF(6.5, 6.5), QPointF(17.5, 17.5))
        painter.drawLine(QPointF(17.5, 6.5), QPointF(6.5, 17.5))

    elif name == "grid":
        # 4 cuadritos agrupados minimalistas (más opciones / herramientas)
        painter.drawRoundedRect(QRectF(4.0, 4.0, 6.5, 6.5), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(13.5, 4.0, 6.5, 6.5), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(4.0, 13.5, 6.5, 6.5), 1.5, 1.5)
        painter.drawRoundedRect(QRectF(13.5, 13.5, 6.5, 6.5), 1.5, 1.5)

    elif name == "collapse_right":
        # Doble chevron delgado (>>) hacia la derecha para plegar la barra sin parecer Play
        p1 = QPainterPath()
        p1.moveTo(6.0, 6.0)
        p1.lineTo(12.0, 12.0)
        p1.lineTo(6.0, 18.0)
        painter.drawPath(p1)

        p2 = QPainterPath()
        p2.moveTo(13.0, 6.0)
        p2.lineTo(19.0, 12.0)
        p2.lineTo(13.0, 18.0)
        painter.drawPath(p2)

    elif name == "collapse_left":
        # Doble chevron delgado (<<) hacia la izquierda
        p1 = QPainterPath()
        p1.moveTo(18.0, 6.0)
        p1.lineTo(12.0, 12.0)
        p1.lineTo(18.0, 18.0)
        painter.drawPath(p1)

        p2 = QPainterPath()
        p2.moveTo(11.0, 6.0)
        p2.lineTo(5.0, 12.0)
        p2.lineTo(11.0, 18.0)
        painter.drawPath(p2)

    elif name == "record_circle":
        # Aro minimalista + punto central para Iniciar grabación
        painter.drawEllipse(QPointF(12.0, 12.0), 7.5, 7.5)
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(12.0, 12.0), 3.0, 3.0)

    elif name == "stop_square":
        # Cuadrado redondeado minimalista para indicar detener/grabando
        painter.drawRoundedRect(QRectF(6.0, 6.0, 12.0, 12.0), 2.5, 2.5)

    elif name == "hourglass":
        # Reloj de arena minimalista en trazos para estado intermedio 'Deteniendo...'
        painter.drawLine(QPointF(6.0, 3.5), QPointF(18.0, 3.5))
        painter.drawLine(QPointF(6.0, 20.5), QPointF(18.0, 20.5))
        path = QPainterPath()
        path.moveTo(7.5, 3.5)
        path.lineTo(7.5, 7.2)
        path.lineTo(12.0, 12.0)
        path.lineTo(16.5, 7.2)
        path.lineTo(16.5, 3.5)
        painter.drawPath(path)
        path2 = QPainterPath()
        path2.moveTo(7.5, 20.5)
        path2.lineTo(7.5, 16.8)
        path2.lineTo(12.0, 12.0)
        path2.lineTo(16.5, 16.8)
        path2.lineTo(16.5, 20.5)
        painter.drawPath(path2)

    elif name == "sparkles":
        # Destello minimalista para Minuta / IA
        p = QPainterPath()
        p.moveTo(12.0, 3.5)
        p.quadTo(12.5, 11.5, 20.5, 12.0)
        p.quadTo(12.5, 12.5, 12.0, 20.5)
        p.quadTo(11.5, 12.5, 3.5, 12.0)
        p.quadTo(11.5, 11.5, 12.0, 3.5)
        painter.drawPath(p)

    elif name == "swap":
        # Flechas opuestas horizontales minimalistas
        painter.drawLine(QPointF(4.5, 8.5), QPointF(19.5, 8.5))
        painter.drawLine(QPointF(15.5, 5.0), QPointF(19.5, 8.5))
        painter.drawLine(QPointF(15.5, 12.0), QPointF(19.5, 8.5))
        painter.drawLine(QPointF(19.5, 15.5), QPointF(4.5, 15.5))
        painter.drawLine(QPointF(8.5, 12.0), QPointF(4.5, 15.5))
        painter.drawLine(QPointF(8.5, 19.0), QPointF(4.5, 15.5))

    elif name == "copy":
        # Dos hojas superpuestas minimalistas
        painter.drawRoundedRect(QRectF(9.0, 9.0, 11.0, 11.0), 2.0, 2.0)
        p = QPainterPath()
        p.moveTo(6.0, 15.0)
        p.lineTo(5.0, 15.0)
        p.quadTo(4.0, 15.0, 4.0, 14.0)
        p.lineTo(4.0, 5.0)
        p.quadTo(4.0, 4.0, 5.0, 4.0)
        p.lineTo(14.0, 4.0)
        p.quadTo(15.0, 4.0, 15.0, 5.0)
        p.lineTo(15.0, 6.0)
        painter.drawPath(p)

    elif name == "check":
        p = QPainterPath()
        p.moveTo(5.0, 12.5)
        p.lineTo(10.0, 17.5)
        p.lineTo(19.5, 6.5)
        painter.drawPath(p)

    elif name == "pin":
        # Chincheta minimalista
        painter.drawLine(QPointF(12.0, 15.0), QPointF(12.0, 21.0))
        p = QPainterPath()
        p.moveTo(8.5, 4.0)
        p.lineTo(15.5, 4.0)
        p.lineTo(14.5, 10.5)
        p.lineTo(17.5, 14.5)
        p.lineTo(6.5, 14.5)
        p.lineTo(9.5, 10.5)
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "lock":
        painter.drawRoundedRect(QRectF(5.5, 11.0, 13.0, 9.5), 2.0, 2.0)
        p = QPainterPath()
        p.moveTo(8.5, 11.0)
        p.lineTo(8.5, 7.8)
        p.arcTo(QRectF(8.5, 4.2, 7.0, 7.0), 180, -180)
        p.lineTo(15.5, 11.0)
        painter.drawPath(p)

    elif name == "zap":
        # Rayo minimalista en trazos para el lanzador rápido
        p = QPainterPath()
        p.moveTo(13.5, 2.5)
        p.lineTo(5.5, 13.5)
        p.lineTo(12.0, 13.5)
        p.lineTo(10.5, 21.5)
        p.lineTo(18.5, 10.5)
        p.lineTo(12.0, 10.5)
        p.closeSubpath()
        painter.drawPath(p)

    elif name == "subtitles":
        # Tarjeta de subtítulos minimalista
        painter.drawRoundedRect(QRectF(3.5, 5.0, 17.0, 14.0), 2.5, 2.5)
        painter.drawLine(QPointF(7.0, 12.5), QPointF(13.0, 12.5))
        painter.drawLine(QPointF(15.5, 12.5), QPointF(17.0, 12.5))
        painter.drawLine(QPointF(7.0, 15.8), QPointF(9.5, 15.8))
        painter.drawLine(QPointF(12.0, 15.8), QPointF(17.0, 15.8))

    elif name == "translate":
        # Icono minimalista de idiomas / traducción
        painter.drawLine(QPointF(4.0, 7.0), QPointF(13.0, 7.0))
        painter.drawLine(QPointF(8.5, 4.5), QPointF(8.5, 7.0))
        p = QPainterPath()
        p.moveTo(11.5, 7.0)
        p.quadTo(10.5, 12.5, 5.0, 15.5)
        painter.drawPath(p)
        p2 = QPainterPath()
        p2.moveTo(6.5, 9.5)
        p2.quadTo(8.5, 13.0, 12.0, 15.0)
        painter.drawPath(p2)
        # Letra A a la derecha
        painter.drawLine(QPointF(13.5, 19.5), QPointF(16.8, 10.5))
        painter.drawLine(QPointF(16.8, 10.5), QPointF(20.0, 19.5))
        painter.drawLine(QPointF(14.7, 16.5), QPointF(18.8, 16.5))

    elif name == "incognito":
        # Sombrero minimalista + gafas discretas en trazos
        # Ala del sombrero
        painter.drawLine(QPointF(3.5, 11.5), QPointF(20.5, 11.5))
        # Copa del sombrero
        hat = QPainterPath()
        hat.moveTo(6.5, 11.5)
        hat.lineTo(8.0, 5.0)
        hat.lineTo(12.0, 6.0)
        hat.lineTo(16.0, 5.0)
        hat.lineTo(17.5, 11.5)
        painter.drawPath(hat)
        # Gafas
        painter.drawEllipse(QPointF(7.8, 16.2), 2.8, 2.8)
        painter.drawEllipse(QPointF(16.2, 16.2), 2.8, 2.8)
        painter.drawLine(QPointF(10.6, 16.0), QPointF(13.4, 16.0))

    painter.end()
    return QIcon(pixmap)
