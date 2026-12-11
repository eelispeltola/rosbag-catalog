"""The camera frame on the Camera card, which can be scrolled through."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from .. import theme
from ..filmstrip import read_strip
from ..fmt import fmt_dur
from .common import scaled_font

RADIUS = 8


class ThumbView(QWidget):
    """Image fitted into the widget with rounded corners and a caption pill. Scrolling, or dragging
    across the image, steps through the bag's film strip; scrolling back past its start returns to the image."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path, self.pm, self.text, self.caption = None, None, "", ""
        self.strip_file = ""  # "" = none, None = still being extracted
        self._reset()
        self.setMinimumSize(240, 170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def _reset(self):
        self.strip = None  # read from strip_file on first use
        self.pos, self.frame = -1, None  # frame in the strip; -1 shows the image
        self.turned = 0  # wheel movement not yet amounting to a step
        self.waiting = False  # scrolled before the strip was ready

    def show_image(self, path, text, caption="", tip="", strip=""):
        """The same image again (e.g. once its strip is ready) keeps the place scrolled to."""
        if path != self.path:
            pm = QPixmap(path) if path else None
            self.path, self.pm = path, pm if pm and not pm.isNull() else None
            self._reset()
        self.text, self.caption, self.strip_file = text, caption, strip
        self.setToolTip(tip if self.pm else "")
        self.update()

    def _load_strip(self):
        if self.strip is None and self.strip_file:
            self.strip = read_strip(self.strip_file)
            if self.strip is None:
                self.strip_file = ""  # unreadable
        self.waiting = self.strip_file is None
        return self.strip

    def go(self, pos):
        """Show frame `pos` of the strip, or the image for -1."""
        strip = self._load_strip()
        if strip:
            pos = max(-1, min(pos, len(strip.images) - 1))
            if pos != self.pos:
                self.pos, self.frame = pos, None
                if pos >= 0:
                    self.frame = QPixmap()
                    self.frame.loadFromData(strip.images[pos])
        self.update()

    def _scrub(self, x):
        strip, target = self._load_strip(), self._target(self.pm)
        if strip:
            self.go(strip.frame_at(max(0.0, min(1.0, (x - target.left()) / max(1.0, target.width())))))
        self.update()

    def wheelEvent(self, e):
        if not self.pm:
            e.ignore()
            return
        d = e.angleDelta()
        self.turned -= d.y() if abs(d.y()) >= abs(d.x()) else d.x()
        steps = int(self.turned / 120)  # touchpads send many small movements
        if steps:
            self.turned -= steps * 120
            self.go(self.pos + steps)
        e.accept()

    def mousePressEvent(self, e):
        if self.pm and e.button() == Qt.LeftButton:
            self._scrub(e.position().x())

    def mouseMoveEvent(self, e):
        if self.pm and e.buttons() & Qt.LeftButton:
            self._scrub(e.position().x())

    def _target(self, pm):
        size = pm.size().scaled(self.size(), Qt.KeepAspectRatio)
        target = QRectF(0, 0, size.width(), size.height())
        target.moveCenter(QRectF(self.rect()).center())
        return target

    def _caption(self):
        if self.pos >= 0:
            return f"{self.caption}  ·  {fmt_dur(self.strip.times[self.pos])} / {fmt_dur(self.strip.duration_ns)}"
        return self.caption + ("  ·  extracting frames…" if self.waiting and self.strip_file is None else "")

    def paintEvent(self, _):
        t = theme.current
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if not self.pm:
            frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            p.setPen(QPen(t.c("border"), 1))
            p.setBrush(t.c("surface_alt"))
            p.drawRoundedRect(frame, RADIUS, RADIUS)
            p.setPen(t.c("muted"))
            p.drawText(self.rect().adjusted(16, 16, -16, -16), Qt.AlignCenter | Qt.TextWordWrap, self.text)
            return
        pm = self.frame or self.pm
        target = self._target(pm)
        clip = QPainterPath()
        clip.addRoundedRect(target, RADIUS, RADIUS)
        p.setClipPath(clip)
        p.drawPixmap(target, pm, QRectF(pm.rect()))
        if self.pos >= 0:  # how far into the bag
            bar = QRectF(target.left(), target.bottom() - 3, target.width(), 3)
            p.fillRect(bar, QColor(0, 0, 0, 140))
            bar.setWidth(bar.width() * min(1.0, self.strip.times[self.pos] / self.strip.duration_ns))
            p.fillRect(bar, QColor(255, 255, 255, 235))
        p.setClipping(False)
        caption = self._caption()
        if caption:
            font = scaled_font(self.font(), 0.8)
            fm = QFontMetrics(font)
            r = QRectF(0, 0, fm.horizontalAdvance(caption) + 14, fm.height() + 6)
            r.moveBottomLeft(target.bottomLeft() + QPointF(8, -8))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 140))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            p.setFont(font)
            p.setPen(QColor(255, 255, 255, 235))
            p.drawText(r, Qt.AlignCenter, caption)
