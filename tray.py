# -*- coding: utf-8 -*-
"""肯度助手系统托盘：双击唤出窗口，右键显示/退出，随主进程自动清理。"""
import os
import threading

try:
    import win32api
    import win32con
    import win32gui
    HAS_WIN32 = True
except Exception:
    HAS_WIN32 = False

WM_TRAY = win32con.WM_USER + 101 if HAS_WIN32 else 0
CLASS_NAME = "KenduAssistantTrayWindow"


def _find_window(pid):
    found = []

    def cb(hwnd, _):
        try:
            p = win32api.GetWindowThreadProcessId(hwnd)[1]
            if p == pid and win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd)
                if title:
                    found.append(hwnd)
        except Exception:
            pass
        return True

    win32gui.EnumWindows(cb, None)
    return found[0] if found else None


def _show_window(hwnd):
    try:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        else:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass


def start_tray(proc, ico_path, stop_event=None, on_exit=None, on_show=None):
    """在后台线程启动托盘图标；不可用时静默跳过，不影响主程序。"""
    if not HAS_WIN32 or not os.path.isfile(ico_path):
        return
    threading.Thread(target=_tray_loop, args=(proc, ico_path, stop_event, on_exit, on_show),
                     name="kendu-tray", daemon=True).start()


def _tray_loop(proc, ico_path, stop_event, on_exit, on_show):
    def show():
        if callable(on_show):
            on_show()
            return
        if proc is not None:
            wh = _find_window(proc.pid)
            if wh:
                _show_window(wh)
    hwnd = None
    nid = None
    wait = threading.Event()
    try:
        try:
            win32gui.UnregisterClass(CLASS_NAME, None)
        except Exception:
            pass
        nid_box = []

        def on_tray(h, msg, wparam, lparam):
            if not nid_box:
                return 0
            if lparam == win32con.WM_LBUTTONDBLCLK:
                show()
            elif lparam == win32con.WM_RBUTTONUP:
                menu = win32gui.CreatePopupMenu()
                win32gui.AppendMenu(menu, win32con.MF_STRING, 1, "显示窗口")
                win32gui.AppendMenu(menu, win32con.MF_STRING, 2, "退出肯度助手")
                try:
                    win32gui.SetForegroundWindow(h)
                except Exception:
                    pass
                x, y = win32api.GetCursorPos()
                cmd = win32gui.TrackPopupMenu(menu, win32con.TPM_RETURNCMD, x, y, 0, h, None)
                win32gui.DestroyMenu(menu)
                if cmd == 1:
                    show()
                elif cmd == 2:
                    try:
                        win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, nid_box[0])
                    except Exception:
                        pass
                    if callable(on_exit):
                        on_exit()
                    else:
                        try:
                            if proc is not None:
                                proc.terminate()
                        except Exception:
                            pass
                    os._exit(0)
            return 0

        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = CLASS_NAME
        wc.lpfnWndProc = {WM_TRAY: on_tray}
        win32gui.RegisterClass(wc)
        hwnd = win32gui.CreateWindow(CLASS_NAME, "KenduAssistantTray", 0, 0, 0, 0, 0, 0, 0,
                                     wc.hInstance, None)
        hicon = win32gui.LoadImage(0, ico_path, win32con.IMAGE_ICON, 16, 16,
                                   win32con.LR_LOADFROMFILE)
        nid = (hwnd, 0, win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP,
               WM_TRAY, hicon, "肯度助手")
        nid_box.append(nid)
        win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)
        while not (stop_event and stop_event.is_set()):
            win32gui.PumpWaitingMessages()
            wait.wait(0.05)
    except Exception as e:
        try:
            import v76_service
            v76_service.get_service()._log("托盘启动失败：%s" % str(e)[:160], "err")
        except Exception:
            pass
    finally:
        if nid is not None:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, nid)
            except Exception:
                pass
        if hwnd is not None:
            try:
                win32gui.DestroyWindow(hwnd)
            except Exception:
                pass
