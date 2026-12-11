import os
from concurrent.futures import Future

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no display needed

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QImage, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from rosbag_catalog.filmstrip import Strip, read_strip, sample_times, write_strip  # noqa: E402
from rosbag_catalog.images import decode, to_jpeg  # noqa: E402

S = 1_000_000_000


def reader(times):
    asked = []

    def read_at(t):
        asked.append(t)
        return next(((x, b"img") for x in times if x >= t), None)
    return read_at, asked


def test_one_frame_per_period():
    read_at, asked = reader([int(i * S / 10) for i in range(100)])  # 10 Hz for 10 s
    assert [t for t, _ in sample_times(0, int(9.9 * S), 2 * S, read_at)] == [0, 2 * S, 4 * S, 6 * S, 8 * S]
    assert len(asked) == 5


def test_periods_without_images_are_skipped():
    read_at, asked = reader([S, 9 * S, 10 * S])
    assert [t for t, _ in sample_times(0, 20 * S, 2 * S, read_at)] == [S, 9 * S, 10 * S]
    assert asked == [0, 2 * S, 10 * S, 12 * S]  # one try past the last image, then it stops


def test_a_message_from_before_the_asked_time_does_not_loop_forever():
    assert len(list(sample_times(0, 10 * S, 2 * S, lambda t: (0, b"img")))) == 6


def test_strip_file_round_trip(tmp_path):
    f = tmp_path / "strips" / "a.strip"  # the folder is made too
    write_strip(str(f), Strip(6 * S, [0, 2 * S], [b"one\n", b"\xff\xd8two"]))
    strip = read_strip(str(f))
    assert strip == Strip(6 * S, [0, 2 * S], [b"one\n", b"\xff\xd8two"])
    assert [strip.frame_at(x) for x in (0, 0.2, 0.5, 1)] == [0, 0, 1, 1]


@pytest.mark.parametrize("content", [b"", b"junk\n", b"[]\n", b'{"duration_ns": 1, "times": [], "sizes": []}\n',
                                     b'{"duration_ns": 1, "times": [0], "sizes": [9]}\nshort'])
def test_unreadable_strip_files(tmp_path, content):
    f = tmp_path / "a.strip"
    f.write_bytes(content)
    assert read_strip(str(f)) is None and read_strip(str(tmp_path / "missing")) is None


def image(w=64, h=32, color=Qt.red):
    img = QImage(w, h, QImage.Format_RGB888)
    img.fill(color)
    return img


def test_decode_scales_down_but_never_up():
    jpeg = {"kind": "compressed", "data": to_jpeg(image(640, 320), 80)}
    assert (decode(jpeg, 320).width(), decode(jpeg, 320).height()) == (320, 160)
    assert decode(jpeg, 1000).width() == 640
    raw = {"kind": "raw", "data": bytes(64 * 32 * 3), "w": 64, "h": 32, "step": 64 * 3, "encoding": "rgb8"}
    assert decode(raw, 320).width() == 64 and decode(raw, 16).height() == 8
    assert decode({**raw, "encoding": "16UC1"}, 320).isNull()
    assert decode({"kind": "compressed", "data": b"junk"}, 320).isNull()


@pytest.fixture
def view(tmp_path):
    app = QApplication.instance() or QApplication([])
    from rosbag_catalog.ui.media import ThumbView
    for name in "ab":
        image().save(str(tmp_path / f"{name}.jpg"))
    write_strip(str(tmp_path / "a.strip"), Strip(6 * S, [0, 2 * S, 4 * S], [to_jpeg(image(32, 16), 75)] * 3))
    w = ThumbView()
    w.resize(320, 180)
    yield w
    w.deleteLater()
    app.processEvents()


def wheel(view, dy):
    view.wheelEvent(QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(), QPoint(0, dy), Qt.NoButton,
                                Qt.NoModifier, Qt.NoScrollPhase, False))


def test_scrolling_starts_from_the_thumbnail_and_returns_to_it(view, tmp_path):
    view.show_image(str(tmp_path / "a.jpg"), "", "cam", strip=str(tmp_path / "a.strip"))
    assert view.pos == -1 and view._caption() == "cam"
    wheel(view, -120)
    assert view.pos == 0 and view.frame.width() == 32
    for _ in range(4):
        wheel(view, -120)
    assert view.pos == 2 and "0:00:04 / 0:00:06" in view._caption()  # stops at the last frame
    view.grab()  # paints without errors
    wheel(view, 120 * 9)
    assert view.pos == -1 and view.frame is None


def test_small_touchpad_movements_add_up(view, tmp_path):
    view.show_image(str(tmp_path / "a.jpg"), "", strip=str(tmp_path / "a.strip"))
    for _ in range(3):
        wheel(view, -30)
    assert view.pos == -1
    wheel(view, -30)
    assert view.pos == 0


def test_refreshing_keeps_the_place_and_another_bag_resets_it(view, tmp_path):
    a = str(tmp_path / "a.jpg")
    view.show_image(a, "", "cam", strip=None)
    wheel(view, -120)
    assert view.pos == -1 and "extracting" in view._caption()
    view.show_image(a, "", "cam", strip=str(tmp_path / "a.strip"))  # now it is ready
    assert view._caption() == "cam"
    view._scrub(250)
    assert view.pos == 2
    view.show_image(a, "", "cam", strip=str(tmp_path / "a.strip"))
    assert view.pos == 2
    view.show_image(str(tmp_path / "b.jpg"), "", "cam", strip="")
    wheel(view, -120)
    assert view.pos == -1 and view._caption() == "cam"


def test_strips_are_built_only_when_video_previews_are_on(tmp_path, monkeypatch):
    from rosbag_catalog import profile
    from rosbag_catalog.model import Bag, Recording, Topic
    from rosbag_catalog.ui import jobs
    submitted = []

    class Executor:
        def __init__(self, **_):
            pass

        def submit(self, fn, *args):
            submitted.append((fn, args))
            return Future()

        def shutdown(self, **_):
            pass

    monkeypatch.setattr(jobs, "ProcessPoolExecutor", Executor)
    monkeypatch.setattr(jobs, "CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(jobs, "HAVE_ROS", True)
    topic = Topic("/front_camera", "sensor_msgs/msg/CompressedImage", 5, ("camera", "front_camera"))
    rec = Recording("/r", "r", [Bag(path="/r/a", name="a", start_ns=1, duration_ns=S, topics=[topic])])

    def strips(**settings):
        submitted.clear()
        jobs.JobRunner().start([rec], profile.overlay(profile.DEFAULTS, {"thumbnails": settings}))
        return [args for fn, args in submitted if fn is jobs.job_strip]

    assert strips() == []  # off by default
    (a,), (b,) = strips(video_preview=True), strips(video_preview=True, preview_width=320, preview_fps=2.0)
    assert a[6:8] == (480, 2.0) and b[6:8] == (320, 0.5)  # width, seconds between frames
    assert a[8] != b[8]  # cached separately
