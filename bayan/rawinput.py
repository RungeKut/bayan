"""Сырой ввод Windows (Raw Input): различаем физические клавиатуры.

Обычные события клавиш не говорят, с какой клавиатуры они пришли.
Raw Input отдаёт WM_INPUT с дескриптором устройства — это и позволяет
сделать «левую» и «правую» клавиатуры независимыми.

Работает и в фоне (RIDEV_INPUTSINK), не перехватывая ввод у других окон:
клавиши просто продолжают печататься там, куда они и так шли. Для игры
окно инструмента должно быть активно — иначе система раздаёт те же
нажатия другим программам.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import queue
import re
import threading
from dataclasses import dataclass

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x02FE
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_QUIT = 0x0012

RIDEV_INPUTSINK = 0x00000100
RIDEV_DEVNOTIFY = 0x00002000
RID_INPUT = 0x10000003
RIDI_DEVICENAME = 0x20000007
RIM_TYPEKEYBOARD = 1
RIM_TYPEHID = 2
RI_KEY_BREAK = 0x01
RI_KEY_E0 = 0x02
HWND_MESSAGE = -3

WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM
)


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wt.USHORT),
        ("usUsage", wt.USHORT),
        ("dwFlags", wt.DWORD),
        ("hwndTarget", wt.HWND),
    ]


class RAWINPUTDEVICELIST(ctypes.Structure):
    _fields_ = [("hDevice", wt.HANDLE), ("dwType", wt.DWORD)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wt.DWORD),
        ("dwSize", wt.DWORD),
        ("hDevice", wt.HANDLE),
        ("wParam", wt.WPARAM),
    ]


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [
        ("MakeCode", wt.USHORT),
        ("Flags", wt.USHORT),
        ("Reserved", wt.USHORT),
        ("VKey", wt.USHORT),
        ("Message", wt.UINT),
        ("ExtraInformation", wt.ULONG),
    ]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("keyboard", RAWKEYBOARD)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
user32.DestroyWindow.argtypes = [wt.HWND]
user32.GetRawInputData.argtypes = [
    wt.HANDLE, wt.UINT, ctypes.c_void_p, ctypes.POINTER(wt.UINT), wt.UINT
]
user32.GetRawInputData.restype = wt.UINT
user32.GetRawInputDeviceList.argtypes = [
    ctypes.POINTER(RAWINPUTDEVICELIST), ctypes.POINTER(wt.UINT), wt.UINT
]
user32.GetRawInputDeviceList.restype = wt.UINT
user32.GetRawInputDeviceInfoW.argtypes = [
    wt.HANDLE, wt.UINT, ctypes.c_void_p, ctypes.POINTER(wt.UINT)
]
user32.GetRawInputDeviceInfoW.restype = wt.UINT
user32.RegisterRawInputDevices.argtypes = [
    ctypes.POINTER(RAWINPUTDEVICE), wt.UINT, wt.UINT
]
user32.RegisterRawInputDevices.restype = wt.BOOL
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p,
]
user32.CreateWindowExW.restype = wt.HWND
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.WORD
user32.GetRawInputDeviceInfoW.restype = wt.UINT


@dataclass(frozen=True)
class KeyboardDevice:
    path: str
    label: str
    vid: str = ""
    pid: str = ""
    instance: str = ""

    @property
    def short(self) -> str:
        return self.label


_VID_PID = re.compile(r"VID_([0-9A-Fa-f]{4}).*?PID_([0-9A-Fa-f]{4})")
_INSTANCE = re.compile(r"#([0-9A-Fa-f&]{6,})#")

# Синтетический ввод (SendInput) — для возврата переключателя Caps Lock.
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CAPITAL = 0x14
SC_CAPITAL = 0x3A
SYNTHETIC_TAG = 0xBA9A     # метка в dwExtraInfo — «это наше»


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    # 32 байта — размер MOUSEINPUT на x64, чтобы INPUT занял положенные 40 байт.
    _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_ubyte * 32)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUT_UNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = ctypes.c_int


def neutralize_capslock() -> None:
    """Вернуть переключатель Caps Lock в прежнее состояние после игрового нажатия.

    Клавишу нельзя блокировать перехватом — тогда Raw Input не увидит, с какой
    клавиатуры она нажата. Поэтому сразу посылаем второе, синтетическое нажатие:
    два переключения подряд оставляют регистр как был. Синтетика приходит в Raw
    Input без устройства, и хаб её отбрасывает.
    """
    press = _INPUT(INPUT_KEYBOARD, _INPUT_UNION(ki=_KEYBDINPUT(
        VK_CAPITAL, SC_CAPITAL, 0, 0, SYNTHETIC_TAG)))
    release = _INPUT(INPUT_KEYBOARD, _INPUT_UNION(ki=_KEYBDINPUT(
        VK_CAPITAL, SC_CAPITAL, KEYEVENTF_KEYUP, 0, SYNTHETIC_TAG)))
    user32.SendInput(2, (_INPUT * 2)(press, release), ctypes.sizeof(_INPUT))


def describe_path(path: str) -> KeyboardDevice:
    m = _VID_PID.search(path)
    vid = m.group(1).upper() if m else ""
    pid = m.group(2).upper() if m else ""
    parts = path.split("#")
    instance = parts[2] if len(parts) > 2 else ""
    port = instance.split("&")[1] if "&" in instance else instance
    if vid and pid:
        label = f"USB {vid}:{pid}"
        if port:
            label += f" · {port[:6]}"
    elif "RDP" in path.upper():
        label = "Удалённая сессия"
    else:
        label = path.split("\\")[-1][:28] or "Клавиатура"
    return KeyboardDevice(path=path, label=label, vid=vid, pid=pid, instance=instance)


class RawKeyboardHub:
    """Фоновый поток с окном-приёмником WM_INPUT."""

    def __init__(self) -> None:
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._wndproc = WNDPROC(self._on_message)
        self._class_name = "BayanRawInputWindow"
        self._paths: dict[int, KeyboardDevice] = {}
        self._running = False
        self.error = ""

    def start(self) -> bool:
        self._thread = threading.Thread(target=self._run, name="raw-input", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._running = False
        hwnd = self._hwnd
        if hwnd:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        if self._thread is not None:
            self._thread.join(timeout=0.6)
            self._thread = None

    # ------------------------------------------------------------ поток/окно

    def _run(self) -> None:
        try:
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
            wc.lpfnWndProc = self._wndproc
            wc.hInstance = hinst
            wc.lpszClassName = self._class_name
            user32.RegisterClassExW(ctypes.byref(wc))

            hwnd = user32.CreateWindowExW(
                0, self._class_name, "bayan-raw", 0x80000000, 0, 0, 1, 1,
                None, None, hinst, None,
            )
            if not hwnd:
                raise OSError(f"CreateWindowExW failed: {ctypes.get_last_error()}")
            self._hwnd = hwnd

            rid = RAWINPUTDEVICE()
            rid.usUsagePage = 0x01
            rid.usUsage = 0x06  # keyboard
            rid.dwFlags = RIDEV_INPUTSINK | RIDEV_DEVNOTIFY
            rid.hwndTarget = hwnd
            if not user32.RegisterRawInputDevices(
                ctypes.byref(rid), 1, ctypes.sizeof(RAWINPUTDEVICE)
            ):
                raise OSError(f"RegisterRawInputDevices failed: {ctypes.get_last_error()}")

            self._running = True
            self._publish_devices()

            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)
            self.events.put(("error", str(exc)))

    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_INPUT:
                self._handle_input(lparam)
            elif msg == WM_INPUT_DEVICE_CHANGE:
                self._paths.pop(int(lparam or 0), None)
                self._publish_devices()
            elif msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
        except Exception as exc:  # noqa: BLE001
            self.error = str(exc)
            self.events.put(("error", str(exc)))
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ------------------------------------------------------------ разбор ввода

    def _handle_input(self, lparam) -> None:
        size = wt.UINT(0)
        header_size = ctypes.sizeof(RAWINPUTHEADER)
        user32.GetRawInputData(
            wt.HANDLE(lparam), RID_INPUT, None, ctypes.byref(size), header_size
        )
        if size.value == 0:
            return
        buf = ctypes.create_string_buffer(size.value)
        got = user32.GetRawInputData(
            wt.HANDLE(lparam), RID_INPUT, buf, ctypes.byref(size), header_size
        )
        if got in (0, 0xFFFFFFFF):
            return
        raw = ctypes.cast(buf, ctypes.POINTER(RAWINPUT)).contents
        if raw.header.dwType != RIM_TYPEKEYBOARD:
            return
        kb = raw.keyboard
        if kb.VKey == 0xFF:
            return  # автоповтор — не новое нажатие
        if kb.ExtraInformation == SYNTHETIC_TAG:
            return  # наш собственный синтетический ввод (Caps Lock)
        device = self._device_for(raw.header.hDevice)
        if device is None:
            return
        down = not (kb.Flags & RI_KEY_BREAK)
        extended = bool(kb.Flags & RI_KEY_E0)
        self.events.put(("key", device.path, extended, kb.MakeCode, kb.VKey, down))

    def _device_for(self, handle) -> KeyboardDevice | None:
        key = int(handle or 0)
        dev = self._paths.get(key)
        if dev is not None:
            return dev
        path = self._device_path(handle)
        if not path:
            return None
        dev = describe_path(path)
        self._paths[key] = dev
        self.events.put(("new_device", dev))
        return dev

    def _device_path(self, handle) -> str:
        size = wt.UINT(0)
        user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, None, ctypes.byref(size))
        if size.value == 0:
            return ""
        buf = ctypes.create_unicode_buffer(size.value + 1)
        user32.GetRawInputDeviceInfoW(handle, RIDI_DEVICENAME, buf, ctypes.byref(size))
        return buf.value

    # ------------------------------------------------------------ список

    def _publish_devices(self) -> None:
        try:
            count = wt.UINT(0)
            size = ctypes.sizeof(RAWINPUTDEVICELIST)
            user32.GetRawInputDeviceList(None, ctypes.byref(count), size)
            if count.value == 0:
                self.events.put(("devices", []))
                return
            arr = (RAWINPUTDEVICELIST * count.value)()
            user32.GetRawInputDeviceList(arr, ctypes.byref(count), size)
            seen: list[KeyboardDevice] = []
            for i in range(count.value):
                item = arr[i]
                if item.dwType != RIM_TYPEKEYBOARD:
                    continue
                path = self._device_path(item.hDevice)
                if not path:
                    continue
                dev = describe_path(path)
                self._paths[int(item.hDevice or 0)] = dev
                if dev not in seen:
                    seen.append(dev)
            self.events.put(("devices", seen))
        except Exception as exc:  # noqa: BLE001
            self.events.put(("error", str(exc)))
