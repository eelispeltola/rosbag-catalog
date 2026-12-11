"""Decoding camera images. Needs only QtGui and no running application, so worker processes can use it."""
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QImageReader

RAW_FORMATS = {"rgb8": QImage.Format_RGB888, "bgr8": QImage.Format_BGR888, "mono8": QImage.Format_Grayscale8,
               "rgba8": QImage.Format_RGBA8888, "bgra8": QImage.Format_ARGB32}


def decode(img, max_width):
    """QImage, at most `max_width` wide, of an image from extract.image_fields; a null one if it can't be decoded."""
    if img["kind"] == "compressed":
        data = QByteArray(img["data"])
        buf = QBuffer(data)
        buf.open(QIODevice.ReadOnly)
        reader = QImageReader(buf)
        size = reader.size()
        if size.width() > max_width:  # scaling while decoding is much faster for JPEG
            size.setHeight(max(1, round(size.height() * max_width / size.width())))
            size.setWidth(max_width)
            reader.setScaledSize(size)
        return reader.read()
    fmt = RAW_FORMATS.get(img["encoding"])
    if fmt is None:
        return QImage()
    out = QImage(img["data"], img["w"], img["h"], img["step"], fmt)
    return out.scaledToWidth(max_width, Qt.SmoothTransformation) if out.width() > max_width else out.copy()


def to_jpeg(image, quality):
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    image.save(buf, "JPG", quality)
    return bytes(buf.data())
