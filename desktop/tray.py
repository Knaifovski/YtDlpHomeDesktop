"""Native system tray integration for the desktop launcher.

macOS uses ``NSStatusBar`` through PyObjC (already installed with pywebview);
Windows uses ``Shell_NotifyIconW`` through ``ctypes`` in a dedicated thread.
No third-party tray library is required.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Callable

MENU_OPEN = "Открыть"
MENU_QUIT = "Выход"


def run_on_main(callback: Callable[[], None]) -> None:
    """Run ``callback`` on the macOS main thread when needed."""

    if sys.platform != "darwin" or threading.current_thread() is threading.main_thread():
        callback()
        return
    try:
        from PyObjCTools import AppHelper

        AppHelper.callAfter(callback)
    except Exception:
        callback()


class _MacTray:
    def __init__(
        self,
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
        icon_path: Path | None,
    ) -> None:
        self._on_open = on_open
        self._on_quit = on_quit
        self._icon_path = icon_path
        self._status_item = None
        self._target = None

    def start(self) -> None:
        import AppKit

        AppKit.NSApplication.sharedApplication()
        target = _make_mac_target(self._on_open, self._on_quit)

        status_bar = AppKit.NSStatusBar.systemStatusBar()
        status_item = status_bar.statusItemWithLength_(AppKit.NSVariableStatusItemLength)
        button = status_item.button()
        if button is not None:
            image = None
            if self._icon_path is not None and self._icon_path.is_file():
                image = AppKit.NSImage.alloc().initWithContentsOfFile_(str(self._icon_path))
            if image is not None:
                image.setSize_((18.0, 18.0))
                image.setTemplate_(False)
                button.setImage_(image)
            else:
                button.setTitle_("⬇")

        menu = AppKit.NSMenu.alloc().init()
        open_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            MENU_OPEN, "open:", ""
        )
        open_item.setTarget_(target)
        menu.addItem_(open_item)
        menu.addItem_(AppKit.NSMenuItem.separatorItem())
        quit_item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            MENU_QUIT, "quit:", ""
        )
        quit_item.setTarget_(target)
        menu.addItem_(quit_item)
        status_item.setMenu_(menu)

        self._target = target
        self._status_item = status_item

    def stop(self) -> None:
        import AppKit

        status_item = self._status_item
        self._status_item = None
        self._target = None
        if status_item is not None:
            AppKit.NSStatusBar.systemStatusBar().removeStatusItem_(status_item)


_MAC_TARGET_CLASS = None


def _mac_target_class():
    global _MAC_TARGET_CLASS
    if _MAC_TARGET_CLASS is None:
        from AppKit import NSObject

        class _TrayTarget(NSObject):
            def open_(self, _sender) -> None:
                callback = getattr(self, "_on_open", None)
                if callback is not None:
                    callback()

            def quit_(self, _sender) -> None:
                callback = getattr(self, "_on_quit", None)
                if callback is not None:
                    callback()

        _MAC_TARGET_CLASS = _TrayTarget
    return _MAC_TARGET_CLASS


def _make_mac_target(
    on_open: Callable[[], None], on_quit: Callable[[], None]
) -> object:
    target = _mac_target_class().alloc().init()
    target._on_open = on_open
    target._on_quit = on_quit
    return target


class _WindowsTray:
    WM_CLOSE = 0x0010
    WM_DESTROY = 0x0002
    WM_COMMAND = 0x0111
    WM_NULL = 0x0000
    WM_APP = 0x8000
    WM_TRAYICON = WM_APP + 1
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_CONTEXTMENU = 0x007B
    NIM_ADD = 0
    NIM_DELETE = 2
    NIF_MESSAGE = 0x0001
    NIF_ICON = 0x0002
    NIF_TIP = 0x0004
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800
    TPM_RIGHTBUTTON = 0x0002
    TPM_BOTTOMALIGN = 0x0020
    ID_OPEN = 1
    ID_QUIT = 2
    SM_CXSMICON = 49
    SM_CYSMICON = 50
    ERROR_CLASS_ALREADY_EXISTS = 1410
    TRAY_ICON_ID = 1

    def __init__(
        self,
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
        icon_path: Path | None,
    ) -> None:
        self._on_open = on_open
        self._on_quit = on_quit
        self._icon_path = icon_path
        self._thread: threading.Thread | None = None
        self._hwnd = None
        self._lock = threading.Lock()
        self._wndproc_ref = None
        self._nid = None
        self._user32 = None
        self._shell32 = None
        self._wt = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run, name="ytdlp-home-tray", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        with self._lock:
            hwnd = self._hwnd
        if hwnd is not None and self._user32 is not None:
            self._user32.PostMessageW(hwnd, self.WM_CLOSE, 0, 0)
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)

    def _invoke(self, callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception:
            pass

    def _run(self) -> None:
        import ctypes
        import ctypes.wintypes as wt

        self._wt = wt
        if sys.platform.startswith("win"):
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        else:  # pragma: no cover - only reachable on Windows
            return
        self._user32 = user32
        self._shell32 = shell32

        LRESULT = ctypes.c_ssize_t
        WPARAM = ctypes.c_size_t
        LPARAM = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [
                ("style", wt.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE),
                ("hIcon", wt.HANDLE),
                ("hCursor", wt.HANDLE),
                ("hbrBackground", wt.HANDLE),
                ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR),
            ]

        class GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wt.DWORD),
                ("Data2", wt.WORD),
                ("Data3", wt.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wt.DWORD),
                ("hWnd", wt.HWND),
                ("uID", wt.UINT),
                ("uFlags", wt.UINT),
                ("uCallbackMessage", wt.UINT),
                ("hIcon", wt.HANDLE),
                ("szTip", wt.WCHAR * 128),
                ("dwState", wt.DWORD),
                ("dwStateMask", wt.DWORD),
                ("szInfo", wt.WCHAR * 256),
                ("uVersion", wt.UINT),
                ("szInfoTitle", wt.WCHAR * 64),
                ("dwInfoFlags", wt.DWORD),
                ("guidItem", GUID),
                ("hBalloonIcon", wt.HANDLE),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.argtypes = [
            wt.DWORD,
            wt.LPCWSTR,
            wt.LPCWSTR,
            wt.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wt.HWND,
            wt.HANDLE,
            wt.HINSTANCE,
            ctypes.c_void_p,
        ]
        user32.CreateWindowExW.restype = wt.HWND
        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        user32.RegisterClassW.restype = wt.ATOM
        user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        user32.GetMessageW.restype = ctypes.c_int
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        user32.DispatchMessageW.restype = LRESULT
        user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
        user32.PostMessageW.restype = wt.BOOL
        user32.DestroyWindow.argtypes = [wt.HWND]
        user32.DestroyWindow.restype = wt.BOOL
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.LoadImageW.argtypes = [
            wt.HINSTANCE,
            wt.LPCWSTR,
            wt.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wt.UINT,
        ]
        user32.LoadImageW.restype = wt.HANDLE
        user32.LoadIconW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
        user32.LoadIconW.restype = wt.HANDLE
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.CreatePopupMenu.argtypes = []
        user32.CreatePopupMenu.restype = wt.HMENU
        user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
        user32.AppendMenuW.restype = wt.BOOL
        user32.TrackPopupMenu.argtypes = [
            wt.HMENU,
            wt.UINT,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wt.HWND,
            ctypes.c_void_p,
        ]
        user32.TrackPopupMenu.restype = wt.BOOL
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
        user32.GetCursorPos.restype = wt.BOOL
        user32.SetForegroundWindow.argtypes = [wt.HWND]
        user32.SetForegroundWindow.restype = wt.BOOL
        user32.DestroyMenu.argtypes = [wt.HMENU]
        user32.DestroyMenu.restype = wt.BOOL
        shell32.Shell_NotifyIconW.argtypes = [
            wt.DWORD,
            ctypes.POINTER(NOTIFYICONDATAW),
        ]
        shell32.Shell_NotifyIconW.restype = wt.BOOL
        kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wt.HMODULE

        hinstance = kernel32.GetModuleHandleW(None)
        class_name = "YtDlpHomeDesktopTrayWindow"

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.uID = self.TRAY_ICON_ID
        nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
        nid.uCallbackMessage = self.WM_TRAYICON
        nid.szTip = "YtDlpHomeDesktop"
        self._nid = nid

        def show_menu(hwnd) -> None:
            menu = user32.CreatePopupMenu()
            user32.AppendMenuW(menu, self.MF_STRING, self.ID_OPEN, MENU_OPEN)
            user32.AppendMenuW(menu, self.MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, self.MF_STRING, self.ID_QUIT, MENU_QUIT)
            point = wt.POINT()
            user32.GetCursorPos(ctypes.byref(point))
            user32.SetForegroundWindow(hwnd)
            user32.TrackPopupMenu(
                menu,
                self.TPM_RIGHTBUTTON | self.TPM_BOTTOMALIGN,
                point.x,
                point.y,
                0,
                hwnd,
                None,
            )
            user32.PostMessageW(hwnd, self.WM_NULL, 0, 0)
            user32.DestroyMenu(menu)

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == self.WM_TRAYICON:
                if lparam in (self.WM_LBUTTONUP, self.WM_LBUTTONDBLCLK):
                    self._invoke(self._on_open)
                    return 0
                if lparam in (self.WM_RBUTTONUP, self.WM_CONTEXTMENU):
                    show_menu(hwnd)
                    return 0
            elif msg == self.WM_COMMAND:
                command_id = wparam & 0xFFFF
                if command_id == self.ID_OPEN:
                    self._invoke(self._on_open)
                    return 0
                if command_id == self.ID_QUIT:
                    self._invoke(self._on_quit)
                    return 0
            elif msg == self.WM_CLOSE:
                shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(nid))
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == self.WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        wndproc_ref = WNDPROC(wndproc)
        self._wndproc_ref = wndproc_ref
        window_class = WNDCLASSW()
        window_class.lpfnWndProc = wndproc_ref
        window_class.hInstance = hinstance
        window_class.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(window_class))

        hwnd = user32.CreateWindowExW(
            0,
            class_name,
            "YtDlpHomeDesktop",
            0,
            0,
            0,
            0,
            0,
            None,
            None,
            hinstance,
            None,
        )
        if not hwnd:
            return
        with self._lock:
            self._hwnd = hwnd

        hicon = None
        if self._icon_path is not None and self._icon_path.is_file():
            size = user32.GetSystemMetrics(self.SM_CXSMICON) or 16
            hicon = user32.LoadImageW(
                None,
                str(self._icon_path),
                self.IMAGE_ICON,
                size,
                user32.GetSystemMetrics(self.SM_CYSMICON) or size,
                self.LR_LOADFROMFILE,
            )
        if not hicon:
            hicon = user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(32512), wt.LPCWSTR))

        nid.hWnd = hwnd
        nid.hIcon = hicon
        shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid))

        message = wt.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

        with self._lock:
            self._hwnd = None


class SystemTray:
    """Controls the tray icon; disabled until :meth:`set_enabled` is called."""

    def __init__(
        self,
        on_open: Callable[[], None],
        on_quit: Callable[[], None],
        assets_dir: Path,
        platform_name: str | None = None,
    ) -> None:
        self._on_open = on_open
        self._on_quit = on_quit
        self._assets_dir = Path(assets_dir)
        self._platform = platform_name if platform_name is not None else sys.platform
        self._impl = None
        self._enabled = False

    @property
    def supported(self) -> bool:
        return self._platform == "darwin" or self._platform.startswith("win")

    @property
    def enabled(self) -> bool:
        return self._enabled

    def _create_impl(self):
        if self._platform == "darwin":
            return _MacTray(
                self._on_open,
                self._on_quit,
                self._assets_dir / "icon.png",
            )
        if self._platform.startswith("win"):
            return _WindowsTray(
                self._on_open,
                self._on_quit,
                self._assets_dir / "icon.ico",
            )
        return None

    def _apply(self, enabled: bool) -> None:
        if enabled:
            if self._impl is None:
                self._impl = self._create_impl()
            if self._impl is not None:
                self._impl.start()
            self._enabled = self._impl is not None
            return
        impl = self._impl
        self._impl = None
        self._enabled = False
        if impl is not None:
            impl.stop()

    def set_enabled(self, enabled: bool) -> None:
        if not self.supported:
            return
        if bool(enabled) == self._enabled:
            return
        if self._platform == "darwin":
            run_on_main(lambda: self._apply(bool(enabled)))
        else:
            self._apply(bool(enabled))
