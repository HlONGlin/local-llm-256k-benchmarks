"""Sample a visible GDI animation and the time between DWM flush completions."""

import argparse
import csv
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import time

user = C.WinDLL("user32", use_last_error=True)
gdi = C.WinDLL("gdi32", use_last_error=True)
dwm = C.WinDLL("dwmapi")
kernel = C.WinDLL("kernel32", use_last_error=True)


def bind(dll, name, result, *args):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = args
    return function


instance = bind(kernel, "GetModuleHandleW", W.HMODULE, W.LPCWSTR)(None)
create = bind(user, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
              C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
show = bind(user, "ShowWindow", W.BOOL, W.HWND, C.c_int)
destroy = bind(user, "DestroyWindow", W.BOOL, W.HWND)
get_rect = bind(user, "GetClientRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
metrics = bind(user, "GetSystemMetrics", C.c_int, C.c_int)
get_dc = bind(user, "GetDC", W.HDC, W.HWND)
release_dc = bind(user, "ReleaseDC", C.c_int, W.HWND, W.HDC)
peek = bind(user, "PeekMessageW", W.BOOL, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT)
dispatch = bind(user, "DispatchMessageW", C.c_ssize_t, C.POINTER(W.MSG))
brush = bind(gdi, "CreateSolidBrush", W.HBRUSH, W.DWORD)
delete = bind(gdi, "DeleteObject", W.BOOL, W.HANDLE)
fill = bind(user, "FillRect", C.c_int, W.HDC, C.POINTER(W.RECT), W.HBRUSH)
flush_gdi = bind(gdi, "GdiFlush", W.BOOL)
flush_dwm = bind(dwm, "DwmFlush", C.c_long)
visible = bind(user, "IsWindowVisible", W.BOOL, W.HWND)
composition = bind(dwm, "DwmIsCompositionEnabled", C.c_long, C.POINTER(W.BOOL))


def check(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


def sample(output, seconds, stop_file):
    enabled = W.BOOL()
    if composition(C.byref(enabled)) != 0 or not enabled:
        raise RuntimeError("DWM composition is unavailable")
    # DPI-aware coordinates and a nonactivating, topmost placement on the primary display.
    user.SetProcessDPIAware()
    window = check(create(0x08000088, "Static", "256K desktop probe", 0x80800000,
                          metrics(0) - 285, 36, 246, 84, None, None, instance, None))
    background = brush(0x282323)
    accent = brush(0xDAB35F)
    show(window, 4)
    check(visible(window))
    dc = check(get_dc(window))
    rect = W.RECT()
    check(get_rect(window, C.byref(rect)))
    message = W.MSG()
    try:
        with output.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(("started_ns", "ended_ns", "frame_ms", "gdi_ms", "dwm_wait_ms"))
            stream.flush()
            started = previous = time.monotonic_ns()
            next_flush = started + 1_000_000_000
            frame = 0
            while True:
                while peek(C.byref(message), None, 0, 0, 1):
                    dispatch(C.byref(message))
                x = frame * 4 % (rect.right - 22)
                bar = W.RECT(x, 9, x + 22, rect.bottom - 9)
                before_draw = time.monotonic_ns()
                check(fill(dc, C.byref(rect), background))
                check(fill(dc, C.byref(bar), accent))
                check(flush_gdi())
                before_dwm = time.monotonic_ns()
                status = flush_dwm()
                now = time.monotonic_ns()
                if status:
                    raise RuntimeError(f"DwmFlush returned 0x{status & 0xffffffff:08x}")
                writer.writerow((previous, now, round((now - previous) / 1e6, 3),
                                 round((before_dwm - before_draw) / 1e6, 3),
                                 round((now - before_dwm) / 1e6, 3)))
                previous = now
                frame += 1
                if now >= next_flush:
                    stream.flush()
                    if stop_file and stop_file.exists():
                        break
                    next_flush = now + 1_000_000_000
                if now - started >= seconds * 1e9:
                    break
            print(f"{frame} frames in {(now - started) / 1e9:.2f} s", flush=True)
    finally:
        release_dc(window, dc)
        delete(background)
        delete(accent)
        destroy(window)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--stop-file", type=Path)
    args = parser.parse_args()
    sample(args.output, args.seconds, args.stop_file)
