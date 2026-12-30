import sys
import threading
import time

from .input import get_screen_bounds

IS_WINDOWS = sys.platform.startswith('win')
IS_LINUX = sys.platform.startswith('linux')

try:
    import tkinter as tk
    HAS_TKINTER = True
except ImportError:
    HAS_TKINTER = False


SCREEN_X, SCREEN_Y, _max_x, _max_y = get_screen_bounds()
SCREEN_W, SCREEN_H = _max_x - SCREEN_X + 1, _max_y - SCREEN_Y + 1


def _position_windows_overlay(root):
    """Place the overlay over the virtual desktop, including monitors left of primary."""
    root.geometry(f"{SCREEN_W}x{SCREEN_H}+0+0")
    root.update_idletasks()
    import win32con
    import win32gui

    hwnd = win32gui.GetParent(root.winfo_id()) or root.winfo_id()
    style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
    win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE,
                           style | win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT | 0x08000000)
    win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, SCREEN_X, SCREEN_Y, SCREEN_W, SCREEN_H,
                          win32con.SWP_NOACTIVATE)


class LaserOverlay:
    def __init__(self):
        self.root = None
        self.dot = None
        self.canvas = None
        self.visible = False
        self.blackout = False
        self.last_activity = time.time()
        self._ready = threading.Event()   # signals that root is fully initialized
        # True only once a real overlay window exists. On platforms/compositors
        # that cannot provide a transparent, click-through overlay (e.g. Linux
        # under Wayland) this stays False so callers don't fake it by hijacking
        # the real cursor.
        self.available = False
        self._x11_backend = None
        self._watchdog_started = False

    def _ensure_watchdog(self):
        if not self._watchdog_started:
            self._watchdog_started = True
            threading.Thread(target=self._watchdog_loop, daemon=True).start()

    def init_with_parent(self, parent_root):
        if not (HAS_TKINTER and IS_WINDOWS and parent_root):
            return
        try:
            self.root = tk.Toplevel(parent_root)
            self.root.attributes('-alpha', 1.0)
            self.root.attributes('-topmost', True)
            self.root.attributes('-transparentcolor', 'black')
            self.root.overrideredirect(True)
            _position_windows_overlay(self.root)
            self.canvas = tk.Canvas(self.root, bg='black', highlightthickness=0)
            self.canvas.pack(fill='both', expand=True)
            self.dot = self.canvas.create_oval(-50, -50, -30, -30, fill='red', outline='')
            self.root.withdraw()
            self.available = True
            self._ready.set()
            self._ensure_watchdog()
        except Exception as e:
            print(f"⚠️ Failed to attach laser overlay to parent: {e}")
            self.root = None

    def start(self):
        """Start the overlay Tk window in a background thread and wait until it's ready."""
        if IS_LINUX:
            # Use a native X11 window rather than Tk, whose transparent-color
            # attribute is Windows-only. Wayland works only through an XWayland
            # DISPLAY with a suitable SHAPE extension.
            from .overlay_x11 import X11LaserOverlay

            backend = X11LaserOverlay()
            if backend.start():
                self._x11_backend = backend
                self.available = True
                self._ensure_watchdog()
                return

        if not (HAS_TKINTER and IS_WINDOWS):
            # macOS and unsupported Linux display servers remain unavailable.
            return
        self._ready.clear()
        threading.Thread(target=self._run, daemon=True).start()
        # Wait up to 5 seconds for the Tk root to be ready before returning.
        # This ensures pointer/blackout calls from Flask threads always work.
        ready = self._ready.wait(timeout=5.0)
        if not ready:
            print("⚠️ Laser overlay took too long to initialize — pointer may be unavailable.")
        self._ensure_watchdog()

    def _watchdog_loop(self):
        while True:
            time.sleep(0.5)
            if self.visible and not self.blackout and (time.time() - self.last_activity > 2.0):
                self.hide()

    def _run(self):
        try:
            self.root = tk.Tk()
            self.root.attributes('-alpha', 1.0)
            self.root.attributes('-topmost', True)
            self.root.attributes('-transparentcolor', 'black')
            self.root.overrideredirect(True)
            _position_windows_overlay(self.root)
            self.canvas = tk.Canvas(self.root, bg='black', highlightthickness=0)
            self.canvas.pack(fill='both', expand=True)
            self.dot = self.canvas.create_oval(-50, -50, -30, -30, fill='red', outline='')
            self.root.withdraw()
            self.available = True
            self._ready.set()   # signal: root is ready, Flask can now serve pointer requests
            self.root.mainloop()
        except Exception as e:
            print(f"⚠️ Failed to initialize laser overlay: {e}")
            if self.root:
                self.root.destroy()
            self.root = None
            self.available = False
            self._ready.set()   # unblock start() even on failure


    def show(self):
        self.last_activity = time.time()
        if self.blackout:
            return
        if self._x11_backend:
            self._x11_backend.show()
            self.visible = self._x11_backend.visible
            return
        if self.root:
            try:
                self.root.after(0, self.root.deiconify)
            except Exception:
                pass
        self.visible = True

    def hide(self):
        if self.blackout:
            return
        if self._x11_backend:
            self._x11_backend.hide()
            self.visible = self._x11_backend.visible
            return
        if self.root:
            try:
                self.root.after(0, self.root.withdraw)
            except Exception:
                pass
        self.visible = False

    def set_blackout(self, on):
        on = bool(on)
        self.blackout = on
        self.last_activity = time.time()
        if self._x11_backend:
            self._x11_backend.set_blackout(on)
            self.visible = self._x11_backend.visible
            return
        if not self.root:
            return
        def _apply():
            if on:
                self.canvas.config(bg='#000001')
                self.canvas.coords(self.dot, -50, -50, -30, -30)
                self.root.deiconify()
            else:
                self.canvas.config(bg='black')
                self.root.withdraw()
        self.root.after(0, _apply)
        self.visible = on

    def move(self, x, y):
        self.last_activity = time.time()
        if self._x11_backend:
            self._x11_backend.move(x, y)
            return
        if self.root:
            try:
                self.root.after(0, lambda: self.canvas.coords(self.dot, x-12, y-12, x+12, y+12))
            except Exception:
                pass
