#!/usr/bin/env python3
"""Camera picture-in-picture spike for Prism Desktop.

A standalone window showing a fake camera feed (no Home Assistant needed), used
to check the window behaviour on Windows, macOS, GNOME and KDE before the real
feature is built. Needs only PyQt6 (plus pyobjc on macOS, which Prism already
installs through pynput).

    python tests/spikes/pip_spike.py                 # defaults = proposed design
    python tests/spikes/pip_spike.py --image cam.jpg # use a real snapshot

Interaction:
    drag anywhere      move (snaps to screen edges)
    drag a corner      resize, aspect ratio kept
    double-click       toggle the diagnostics panel
    x (top right)      close
    Ctrl+C in terminal quit

Flags to compare behaviours:
    --allow-focus        drop Qt.WindowDoesNotAcceptFocus
    --keep-take-focus    Linux: keep Qt's WM_TAKE_FOCUS protocol
    --no-skip-taskbar    Linux: don't set _NET_WM_STATE_SKIP_TASKBAR/PAGER
    --no-mac-nonactivating   macOS: don't add NSWindowStyleMaskNonactivatingPanel
    --mac-private        macOS: also call the private _setPreventsActivation:
    --no-mac-accessory   macOS: keep the Dock icon when run from source
    --count N            open N windows
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import os
import platform
import signal
import sys
import time

# Same as Prism (main.py): Qt cannot position windows or keep them on top under
# native Wayland, so Prism runs through XWayland.
if sys.platform.startswith("linux") and os.environ.get("XDG_SESSION_TYPE") == "wayland":
    os.environ["QT_QPA_PLATFORM"] = "xcb"

from PyQt6.QtCore import (
    PYQT_VERSION_STR,
    QT_VERSION_STR,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import QApplication, QWidget


# --------------------------------------------------------------------------
# Native helpers
# --------------------------------------------------------------------------

# AppKit constants (numeric so the module imports even where names moved).
NS_CAN_JOIN_ALL_SPACES = 1 << 0
NS_MOVE_TO_ACTIVE_SPACE = 1 << 1
NS_FULLSCREEN_AUXILIARY = 1 << 8
NS_NONACTIVATING_PANEL = 1 << 7


def macos_set_accessory_policy() -> str:
    """Hide the Dock icon like the LSUIElement app bundle does.

    Floating over another app's fullscreen Space only works for apps without a
    Dock icon, so a run from source has to opt in to match the bundle.
    """
    try:
        from AppKit import NSApplication
    except ImportError:
        return "pyobjc missing: running with a Dock icon"
    try:
        NSApplication.sharedApplication().setActivationPolicy_(1)  # Accessory
    except Exception as e:  # spike: report, don't crash
        return f"could not set accessory policy: {e!r}"
    return "activation policy: accessory"


def macos_tweak_window(widget: QWidget, nonactivating: bool, private_prevent: bool) -> str:
    try:
        import objc
        from AppKit import NSPanel
    except ImportError:
        return "pyobjc missing: no native tweaks"

    view = objc.objc_object(c_void_p=ctypes.c_void_p(int(widget.winId())))
    win = view.window()
    if win is None:
        return "no NSWindow yet"

    behavior = int(win.collectionBehavior())
    # Qt gives panels MoveToActiveSpace; Apple allows one Spaces option only.
    behavior &= ~NS_MOVE_TO_ACTIVE_SPACE
    behavior |= NS_CAN_JOIN_ALL_SPACES | NS_FULLSCREEN_AUXILIARY
    win.setCollectionBehavior_(behavior)
    win.setHidesOnDeactivate_(False)

    is_panel = bool(win.isKindOfClass_(NSPanel))
    prevents = "n/a"
    if nonactivating and is_panel:
        win.setStyleMask_(int(win.styleMask()) | NS_NONACTIVATING_PANEL)
        if private_prevent:
            if win.respondsToSelector_(b"_setPreventsActivation:"):
                win._setPreventsActivation_(True)
                prevents = "set"
            else:
                prevents = "selector missing"

    return (
        f"NSPanel={is_panel} level={int(win.level())} "
        f"behavior=0x{int(win.collectionBehavior()):x} "
        f"styleMask=0x{int(win.styleMask()):x} "
        f"hidesOnDeactivate={bool(win.hidesOnDeactivate())} "
        f"preventsActivation={prevents}"
    )


def windows_describe(widget: QWidget) -> str:
    user32 = ctypes.windll.user32
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    ex = user32.GetWindowLongPtrW(ctypes.c_void_p(int(widget.winId())), -20)  # GWL_EXSTYLE
    bits = [("TOPMOST", 0x8), ("TOOLWINDOW", 0x80), ("NOACTIVATE", 0x08000000), ("LAYERED", 0x80000)]
    return "exstyle: " + " ".join(name for name, bit in bits if ex & bit)


class _X11:
    """Tiny libX11 binding for reading and changing WM_PROTOCOLS."""

    def __init__(self):
        # find_library is unreliable in frozen builds and on Nix; try the
        # soname first.
        try:
            x = ctypes.cdll.LoadLibrary("libX11.so.6")
        except OSError:
            path = ctypes.util.find_library("X11")
            if not path:
                raise OSError("libX11 not found") from None
            x = ctypes.cdll.LoadLibrary(path)
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XGetAtomName.restype = ctypes.c_void_p
        x.XGetAtomName.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XGetWMProtocols.restype = ctypes.c_int
        x.XGetWMProtocols.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
            ctypes.POINTER(ctypes.c_int),
        ]
        x.XSetWMProtocols.restype = ctypes.c_int
        x.XSetWMProtocols.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.c_int,
        ]
        x.XFree.argtypes = [ctypes.c_void_p]
        x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XChangeProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        self.x = x
        self.dpy = x.XOpenDisplay(None)
        if not self.dpy:
            raise OSError("cannot open X display")

    def protocols(self, wid: int) -> list[int]:
        ptr = ctypes.POINTER(ctypes.c_ulong)()
        count = ctypes.c_int()
        if not self.x.XGetWMProtocols(self.dpy, wid, ctypes.byref(ptr), ctypes.byref(count)):
            return []
        atoms = [ptr[i] for i in range(count.value)]
        self.x.XFree(ptr)
        return atoms

    def atom_name(self, atom: int) -> str:
        p = self.x.XGetAtomName(self.dpy, atom)
        name = ctypes.string_at(p).decode()
        self.x.XFree(p)
        return name

    def drop_take_focus(self, wid: int) -> bool:
        take_focus = self.x.XInternAtom(self.dpy, b"WM_TAKE_FOCUS", False)
        current = self.protocols(wid)
        if take_focus not in current:
            return False
        kept = [a for a in current if a != take_focus]
        arr = (ctypes.c_ulong * len(kept))(*kept)
        self.x.XSetWMProtocols(self.dpy, wid, arr, len(kept))
        self.x.XSync(self.dpy, False)
        return True

    def add_initial_states(self, wid: int, names: list[bytes]) -> None:
        """Append _NET_WM_STATE atoms on a not-yet-mapped window.

        Qt merges, rather than overwrites, existing states when it maps the
        window (QXcbWindow::setNetWmStateOnUnmappedWindow).
        """
        net_wm_state = self.x.XInternAtom(self.dpy, b"_NET_WM_STATE", False)
        atoms = [self.x.XInternAtom(self.dpy, n, False) for n in names]
        arr = (ctypes.c_ulong * len(atoms))(*atoms)
        XA_ATOM, PROP_MODE_APPEND = 4, 2
        self.x.XChangeProperty(
            self.dpy, wid, net_wm_state, XA_ATOM, 32, PROP_MODE_APPEND, ctypes.cast(arr, ctypes.c_void_p), len(atoms)
        )
        self.x.XSync(self.dpy, False)


_x11: _X11 | None = None


def x11() -> _X11 | None:
    global _x11
    if _x11 is None:
        try:
            _x11 = _X11()
        except OSError as e:
            print(f"[x11] {e}")
            return None
    return _x11


def x11_describe(widget: QWidget) -> str:
    xc = x11()
    if xc is None:
        return "libX11 unavailable"
    names = [xc.atom_name(a) for a in xc.protocols(int(widget.winId()))]
    return "WM_PROTOCOLS: " + ", ".join(names)


# --------------------------------------------------------------------------
# Fake feed
# --------------------------------------------------------------------------


class FakeFeed:
    """Test pattern at 2 fps, like a Home Assistant still stream."""

    W, H = 640, 360

    def __init__(self, image_path: str | None):
        self.frame_no = 0
        self.still = None
        if image_path:
            img = QImage(image_path)
            if img.isNull():
                sys.exit(f"cannot load image: {image_path}")
            self.still = img

    @property
    def aspect(self) -> float:
        src = self.still if self.still is not None else QImage(self.W, self.H, QImage.Format.Format_RGB32)
        return src.width() / max(1, src.height())

    def next_frame(self) -> QPixmap:
        self.frame_no += 1
        img = self.still.copy() if self.still is not None else QImage(self.W, self.H, QImage.Format.Format_RGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = img.width(), img.height()
        if self.still is None:
            g = QLinearGradient(0, 0, w, h)
            g.setColorAt(0, QColor("#1d3557"))
            g.setColorAt(1, QColor("#457b9d"))
            p.fillRect(0, 0, w, h, g)
            # Moving bar so a frozen feed is obvious.
            x = int((self.frame_no * 37) % w)
            p.fillRect(x, 0, max(6, w // 60), h, QColor(255, 255, 255, 90))
        font = QFont()
        font.setPixelSize(max(14, h // 8))
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor("white"))
        stamp = time.strftime("%H:%M:%S") + f"  #{self.frame_no}"
        p.drawText(QRect(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, stamp)
        p.end()
        return QPixmap.fromImage(img)


# --------------------------------------------------------------------------
# PiP window
# --------------------------------------------------------------------------


class PipWindow(QWidget):
    RADIUS = 12
    GRIP = 22  # corner hit area for resizing
    SNAP = 16  # snap distance to screen edges
    MIN_W = 200
    CLOSE = 26

    def __init__(self, opts, feed: FakeFeed, index: int):
        super().__init__(None)  # never parented: see design notes
        self.opts = opts
        self.feed = feed
        self.aspect = feed.aspect
        self.pixmap: QPixmap | None = None
        self.hover = False
        self.show_diag = True
        self.drag: tuple | None = None
        self.activations = 0
        self.native_info = ""
        self.x11_take_focus_removed = None

        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        if not opts.allow_focus:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        # macOS: Qt::Tool panels hide when the app is inactive without this.
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setMouseTracking(True)
        self.setWindowTitle(f"Prism PiP spike {index + 1}")

        w = 420
        self.resize(w, round(w / self.aspect))
        screen = QGuiApplication.primaryScreen().availableGeometry()
        off = index * 40
        self.move(screen.right() - self.width() - 24 - off, screen.bottom() - self.height() - 24 - off)

        # Create the native window now so native tweaks land before mapping.
        self.winId()
        self._apply_native_before_show()

    # --- native -----------------------------------------------------------

    def _apply_native_before_show(self):
        if sys.platform.startswith("linux") and QGuiApplication.platformName() == "xcb":
            xc = x11()
            if xc is None:
                return
            wid = int(self.winId())
            # GNOME hides utility windows from the taskbar by itself; KWin does
            # not, and Plasma's taskbar only looks at SKIP_TASKBAR.
            if not self.opts.no_skip_taskbar:
                xc.add_initial_states(wid, [b"_NET_WM_STATE_SKIP_TASKBAR", b"_NET_WM_STATE_SKIP_PAGER"])
            if not self.opts.allow_focus and not self.opts.keep_take_focus:
                self.x11_take_focus_removed = xc.drop_take_focus(wid)

    def _refresh_native_info(self):
        try:
            if sys.platform == "darwin":
                self.native_info = macos_tweak_window(self, not self.opts.no_mac_nonactivating, self.opts.mac_private)
            elif sys.platform == "win32":
                self.native_info = windows_describe(self)
            elif QGuiApplication.platformName() == "xcb":
                self.native_info = x11_describe(self)
            else:
                self.native_info = f"platform {QGuiApplication.platformName()}"
        except Exception as e:  # spike: show, don't crash
            self.native_info = f"native error: {e!r}"

    def showEvent(self, event):
        super().showEvent(event)
        # Qt can recreate the NSWindow on show, so (re)apply after it.
        QTimer.singleShot(0, self._refresh_native_info)

    # --- feed ---------------------------------------------------------------

    def set_frame(self, pix: QPixmap):
        self.pixmap = pix
        self.update()

    # --- events -------------------------------------------------------------

    def changeEvent(self, event):
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.activations += 1
            print(f"[{self.windowTitle()}] became the active window ({self.activations}x)")
        super().changeEvent(event)

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.unsetCursor()
        self.update()

    def _close_rect(self) -> QRect:
        return QRect(self.width() - self.CLOSE - 8, 8, self.CLOSE, self.CLOSE)

    def _corner_at(self, pos: QPoint) -> str | None:
        g, w, h = self.GRIP, self.width(), self.height()
        left, right = pos.x() < g, pos.x() > w - g
        top, bottom = pos.y() < g, pos.y() > h - g
        if top and left:
            return "tl"
        if top and right and not self._close_rect().contains(pos):
            return "tr"
        if bottom and left:
            return "bl"
        if bottom and right:
            return "br"
        return None

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        gpos = event.globalPosition().toPoint()
        if self._close_rect().contains(pos):
            self.close()
            return
        corner = self._corner_at(pos)
        geo = self.geometry()
        if corner:
            anchor = {
                "tl": geo.bottomRight() + QPoint(1, 1),
                "tr": QPoint(geo.left(), geo.bottom() + 1),
                "bl": QPoint(geo.right() + 1, geo.top()),
                "br": geo.topLeft(),
            }[corner]
            self.drag = ("resize", corner, anchor)
        else:
            self.drag = ("move", gpos - geo.topLeft())
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        gpos = event.globalPosition().toPoint()
        if self.drag is None:
            corner = self._corner_at(event.position().toPoint())
            if corner in ("tl", "br"):
                self.setCursor(Qt.CursorShape.SizeFDiagCursor)
            elif corner in ("tr", "bl"):
                self.setCursor(Qt.CursorShape.SizeBDiagCursor)
            else:
                self.unsetCursor()
            return
        if self.drag[0] == "move":
            self.move(self._snapped(gpos - self.drag[1], gpos))
        else:
            self._resize_to(gpos)

    def mouseReleaseEvent(self, event):
        if self.drag is not None:
            print(
                f"[{self.windowTitle()}] geometry {self.geometry().getRect()} "
                f"on screen '{self._screen_for(self.geometry().center()).name()}'"
            )
        self.drag = None
        self.unsetCursor()

    def mouseDoubleClickEvent(self, event):
        self.show_diag = not self.show_diag
        self.update()

    # --- geometry -------------------------------------------------------------

    @staticmethod
    def _screen_for(point: QPoint):
        return QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()

    def _snapped(self, top_left: QPoint, cursor: QPoint) -> QPoint:
        area = self._screen_for(cursor).availableGeometry()
        x, y = top_left.x(), top_left.y()
        w, h = self.width(), self.height()
        if abs(x - area.left()) < self.SNAP:
            x = area.left()
        elif abs(area.right() + 1 - (x + w)) < self.SNAP:
            x = area.right() + 1 - w
        if abs(y - area.top()) < self.SNAP:
            y = area.top()
        elif abs(area.bottom() + 1 - (y + h)) < self.SNAP:
            y = area.bottom() + 1 - h
        return QPoint(x, y)

    def _resize_to(self, cursor: QPoint):
        _, corner, anchor = self.drag
        area = self._screen_for(anchor).availableGeometry()
        dx = abs(cursor.x() - anchor.x())
        dy = abs(cursor.y() - anchor.y())
        w = max(dx, round(dy * self.aspect))
        w = max(self.MIN_W, min(w, int(area.width() * 0.9)))
        h = round(w / self.aspect)
        x = anchor.x() - w if corner in ("tl", "bl") else anchor.x()
        y = anchor.y() - h if corner in ("tl", "tr") else anchor.y()
        self.setGeometry(x, y, w, h)

    # --- painting ---------------------------------------------------------------

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(rect, self.RADIUS, self.RADIUS)
        p.setClipPath(path)
        p.fillRect(rect, QColor("#111"))

        if self.pixmap is not None:
            scaled = self.pixmap.scaled(
                self.size() * self.devicePixelRatioF(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(self.devicePixelRatioF())
            sw = scaled.width() / self.devicePixelRatioF()
            sh = scaled.height() / self.devicePixelRatioF()
            p.drawPixmap(QPointF((self.width() - sw) / 2, (self.height() - sh) / 2), scaled)

        if self.hover:
            top = QLinearGradient(0, 0, 0, 48)
            top.setColorAt(0, QColor(0, 0, 0, 150))
            top.setColorAt(1, QColor(0, 0, 0, 0))
            p.fillRect(QRectF(0, 0, self.width(), 48), top)
            font = QFont()
            font.setPixelSize(13)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("white"))
            p.drawText(QRect(14, 8, self.width() - 60, self.CLOSE), Qt.AlignmentFlag.AlignVCenter, "Front door (spike)")
            cr = self._close_rect()
            p.setBrush(QColor(0, 0, 0, 140))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(cr)
            p.setPen(QPen(QColor("white"), 2))
            m = 8
            p.drawLine(cr.left() + m, cr.top() + m, cr.right() - m, cr.bottom() - m)
            p.drawLine(cr.right() - m, cr.top() + m, cr.left() + m, cr.bottom() - m)
            # Corner grips.
            p.setPen(QPen(QColor(255, 255, 255, 160), 2))
            g = 10
            w, h = self.width() - 5, self.height() - 5
            p.drawLine(w - g, h, w, h)
            p.drawLine(w, h - g, w, h)
            p.drawLine(5, h - g, 5, h)
            p.drawLine(5, h, 5 + g, h)

        if self.show_diag:
            self._paint_diag(p)

        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)

    def _paint_diag(self, p: QPainter):
        app_state = QGuiApplication.applicationState()
        state = "ACTIVE" if app_state == Qt.ApplicationState.ApplicationActive else "inactive"
        lines = [
            f"{platform.system()} {platform.release()} | Qt {QT_VERSION_STR} PyQt {PYQT_VERSION_STR} "
            f"| {QGuiApplication.platformName()}",
            f"app {state} | window active={self.isActiveWindow()} | took focus {self.activations}x",
            f"{self.width()}x{self.height()} @ {self.devicePixelRatioF():g}x "
            f"'{self._screen_for(self.geometry().center()).name()}'",
        ]
        if sys.platform.startswith("linux"):
            lines.insert(
                1,
                f"desktop {os.environ.get('XDG_CURRENT_DESKTOP', '?')} "
                f"session {os.environ.get('XDG_SESSION_TYPE', '?')}"
                + (
                    f" | TAKE_FOCUS removed={self.x11_take_focus_removed}"
                    if self.x11_take_focus_removed is not None
                    else ""
                ),
            )
        if self.native_info:
            lines.append(self.native_info)

        font = QFont()
        font.setPixelSize(10)
        p.setFont(font)
        fm = p.fontMetrics()
        line_h = fm.height()
        box_h = line_h * len(lines) + 10
        box = QRectF(0, self.height() - box_h, self.width(), box_h)
        p.fillRect(box, QColor(0, 0, 0, 170))
        p.setPen(QColor("#e0e0e0"))
        y = box.top() + 5
        for line in lines:
            p.drawText(
                QRectF(8, y, self.width() - 16, line_h),
                Qt.AlignmentFlag.AlignVCenter,
                fm.elidedText(line, Qt.TextElideMode.ElideRight, self.width() - 16),
            )
            y += line_h


# --------------------------------------------------------------------------


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", help="use this image instead of the test pattern")
    ap.add_argument("--count", type=int, default=1, help="number of PiP windows")
    ap.add_argument("--allow-focus", action="store_true", help="drop WindowDoesNotAcceptFocus")
    ap.add_argument("--keep-take-focus", action="store_true", help="Linux: keep WM_TAKE_FOCUS")
    ap.add_argument("--no-skip-taskbar", action="store_true", help="Linux: don't set SKIP_TASKBAR/PAGER")
    ap.add_argument("--no-mac-nonactivating", action="store_true")
    ap.add_argument("--mac-private", action="store_true", help="macOS: call _setPreventsActivation:")
    ap.add_argument("--no-mac-accessory", action="store_true")
    ap.add_argument("--quit-after", type=float, default=0, help="seconds (for automated runs)")
    opts = ap.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("PrismPipSpike")
    app.setQuitOnLastWindowClosed(True)

    if sys.platform == "darwin" and not opts.no_mac_accessory and not getattr(sys, "frozen", False):
        print(f"[macos] {macos_set_accessory_policy()}")

    # Let Ctrl+C in the terminal quit (Qt blocks Python signal handling otherwise).
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    tick = QTimer()
    tick.start(250)
    tick.timeout.connect(lambda: None)

    feed = FakeFeed(opts.image)
    windows = [PipWindow(opts, feed, i) for i in range(max(1, opts.count))]
    for w in windows:
        w.show()

    def push_frame():
        pix = feed.next_frame()
        for w in windows:
            if w.isVisible():
                w.set_frame(pix)

    frames = QTimer()
    frames.timeout.connect(push_frame)
    frames.start(500)
    push_frame()

    app.applicationStateChanged.connect(lambda s: print(f"[app] state -> {s.name}"))

    if opts.quit_after:
        QTimer.singleShot(int(opts.quit_after * 1000), app.quit)

    print(
        f"Qt {QT_VERSION_STR} / PyQt {PYQT_VERSION_STR}, platform plugin "
        f"'{QGuiApplication.platformName()}', {len(windows)} window(s). Ctrl+C to quit."
    )
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
