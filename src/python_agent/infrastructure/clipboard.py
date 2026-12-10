"""The native clipboard boundary for chat image attachments."""

import sys


class ClipboardError(ValueError):
    """A clipboard failure suitable for the interactive interface."""


def read_clipboard_image():
    """Read the current Windows clipboard without opening copied file paths."""
    if sys.platform != "win32":
        raise ClipboardError("剪贴板截图仅支持本机 Windows。请把图片保存后用 /attach 添加。")
    try:
        from PIL import ImageGrab
    except ImportError:
        raise ClipboardError("当前环境缺少 Pillow。请同步项目依赖后重试。") from None
    return ImageGrab.grabclipboard()


def read_clipboard_text():
    """Read Windows Unicode text when the terminal forwards Ctrl+V."""
    if sys.platform != "win32":
        raise ClipboardError("读取剪贴板文本仅支持本机 Windows。")
    from ctypes import WinDLL, c_size_t, c_wchar, sizeof, wstring_at
    from ctypes.wintypes import BOOL, HANDLE, HWND, LPVOID, UINT

    user32 = WinDLL("user32")
    kernel32 = WinDLL("kernel32")
    user32.OpenClipboard.argtypes = (HWND,)
    user32.OpenClipboard.restype = BOOL
    user32.GetClipboardData.argtypes = (UINT,)
    user32.GetClipboardData.restype = HANDLE
    kernel32.GlobalLock.argtypes = (HANDLE,)
    kernel32.GlobalLock.restype = LPVOID
    kernel32.GlobalSize.argtypes = (HANDLE,)
    kernel32.GlobalSize.restype = c_size_t
    kernel32.GlobalUnlock.argtypes = (HANDLE,)
    kernel32.GlobalUnlock.restype = BOOL
    if not user32.OpenClipboard(None):
        raise ClipboardError("无法打开剪贴板，请稍后重试。")
    try:
        handle = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not handle:
            return None
        length = kernel32.GlobalSize(handle) // sizeof(c_wchar)
        if not length:
            return None
        address = kernel32.GlobalLock(handle)
        if not address:
            raise ClipboardError("无法读取剪贴板文本，请稍后重试。")
        try:
            return wstring_at(address, length).partition("\0")[0]
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
