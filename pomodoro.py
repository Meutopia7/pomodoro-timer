#!/usr/bin/env python3
"""
Pomodoro Timer - 桌面番茄钟
Built with Python tkinter, zero external dependencies.
"""

import tkinter as tk
from tkinter import ttk, messagebox
import json
import os
from datetime import date
import ctypes
import ctypes.wintypes

# --- Windows API types ---

UINT = ctypes.wintypes.UINT
WPARAM = ctypes.wintypes.WPARAM
LPARAM = ctypes.wintypes.LPARAM
HWND = ctypes.wintypes.HWND
DWORD = ctypes.wintypes.DWORD
HANDLE = ctypes.wintypes.HANDLE

class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", DWORD),
        ("hWnd", HWND),
        ("uID", UINT),
        ("uFlags", UINT),
        ("uCallbackMessage", UINT),
        ("hIcon", HANDLE),
        ("szTip", ctypes.wintypes.WCHAR * 128),
        ("dwState", DWORD),
        ("dwStateMask", DWORD),
        ("szInfo", ctypes.wintypes.WCHAR * 256),
        ("uVersion", UINT),
        ("szInfoTitle", ctypes.wintypes.WCHAR * 64),
        ("dwInfoFlags", DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", HANDLE),
    ]

NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 1
NIF_ICON = 2
NIF_TIP = 4
NIF_INFO = 0x10
NIS_HIDDEN = 1

WM_USER = 0x0400
WM_TRAYICON = WM_USER + 100

GWL_WNDPROC = -4

# Declare argtypes for windows functions
ctypes.windll.user32.DefWindowProcW.argtypes = [HWND, UINT, WPARAM, LPARAM]
ctypes.windll.user32.DefWindowProcW.restype = ctypes.c_long

ctypes.windll.user32.CallWindowProcW.argtypes = [ctypes.c_void_p, HWND, UINT, WPARAM, LPARAM]
ctypes.windll.user32.CallWindowProcW.restype = ctypes.c_long

ctypes.windll.user32.SetWindowLongPtrW.argtypes = [HWND, ctypes.c_int, ctypes.c_void_p]
ctypes.windll.user32.SetWindowLongPtrW.restype = ctypes.c_void_p

shell32 = ctypes.windll.shell32
shell32.Shell_NotifyIconW.argtypes = [DWORD, ctypes.c_void_p]
shell32.Shell_NotifyIconW.restype = ctypes.c_int

# --- Data persistence ---

DATA_DIR = os.path.join(os.path.expanduser("~"), ".pomodoro")
DATA_FILE = os.path.join(DATA_DIR, "data.json")

def load_data():
    os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"total_pomodoros": 0, "daily": {}}

def save_data(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

def get_today_count(data):
    today = str(date.today())
    return data["daily"].get(today, 0)

def increment_today(data):
    today = str(date.today())
    data["daily"][today] = data["daily"].get(today, 0) + 1
    data["total_pomodoros"] += 1
    save_data(data)

# --- Pomodoro Timer App ---

class PomodoroTimer:
    COLORS = {
        "work": ("#e74c3c", "#c0392b"),
        "short_break": ("#2ecc71", "#27ae60"),
        "long_break": ("#3498db", "#2980b9"),
        "bg": "#2c3e50",
        "fg": "#ecf0f1",
        "accent": "#f39c12",
    }

    def __init__(self):
        self.data = load_data()

        self.root = tk.Tk()
        self.root.title("番茄钟")
        self.root.geometry("480x520")
        self.root.configure(bg=self.COLORS["bg"])
        self.root.resizable(False, False)

        # Center window
        self.root.update_idletasks()
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - w) // 2
        y = (sh - h) // 2
        self.root.geometry(f"{w}x{h}+{x}+{y}")

        # Timer settings
        self.work_min = 25
        self.short_break_min = 5
        self.long_break_min = 15
        self.pomodoros_before_long = 4

        # State
        self.phase = "work"
        self.remaining = self.work_min * 60
        self.running = False
        self.paused = False
        self.pomodoro_count_in_cycle = 0
        self.timer_job = None
        self.minimized_to_tray = False
        self._original_wndproc = None

        # Build UI
        self._build_ui()
        self._setup_tray()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._update_display()

    def _setup_tray(self):
        """Subclass the root window to intercept tray icon messages."""
        hwnd = ctypes.wintypes.HWND(int(self.root.winfo_id()))

        @ctypes.WINFUNCTYPE(ctypes.c_long, HWND, UINT, WPARAM, LPARAM)
        def new_wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                LOWORD = lparam & 0xFFFF
                if LOWORD == 0x202:  # WM_LBUTTONDBLCLK
                    self._restore_from_tray()
                elif LOWORD == 0x205:  # WM_RBUTTONUP
                    self._show_tray_menu()
                return 0
            return ctypes.windll.user32.CallWindowProcW(
                self._original_wndproc, hwnd, msg, wparam, lparam)

        self._tray_wndproc = new_wndproc
        original = ctypes.windll.user32.SetWindowLongPtrW(
            hwnd, GWL_WNDPROC, ctypes.cast(new_wndproc, ctypes.c_void_p).value)
        self._original_wndproc = ctypes.c_void_p(original).value

    def _add_tray_icon(self):
        hwnd = ctypes.wintypes.HWND(int(self.root.winfo_id()))
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = ctypes.windll.user32.LoadIconW(0, 32512)
        nid.szTip = "番茄钟"
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

    def _remove_tray_icon(self):
        hwnd = ctypes.wintypes.HWND(int(self.root.winfo_id()))
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))

    def _show_tray_notification(self, title, msg):
        hwnd = ctypes.wintypes.HWND(int(self.root.winfo_id()))
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_INFO
        nid.szInfoTitle = title
        nid.szInfo = msg
        nid.dwInfoFlags = 0
        nid.uTimeout = 5000
        try:
            shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            pass

    def _show_tray_menu(self):
        menu = tk.Menu(self.root, tearoff=0, bg=self.COLORS["bg"], fg=self.COLORS["fg"])
        menu.add_command(label="显示主窗口", command=self._restore_from_tray)
        menu.add_separator()
        menu.add_command(label="退出", command=self._quit_app)
        try:
            menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        finally:
            menu.grab_release()

    def _on_close(self):
        if self.running and not self.paused:
            if not messagebox.askokcancel("确认", "正在计时中，确定要退出吗？"):
                return
        self._quit_app()

    def _on_minimize(self, event=None):
        self.root.withdraw()
        self._add_tray_icon()
        self.minimized_to_tray = True

    def _restore_from_tray(self):
        self._remove_tray_icon()
        self.root.deiconify()
        self.root.lift()
        self.minimized_to_tray = False

    def _quit_app(self):
        if self.minimized_to_tray:
            self._remove_tray_icon()
        if self.timer_job:
            self.root.after_cancel(self.timer_job)
        self.root.destroy()

    def _build_ui(self):
        title_frame = tk.Frame(self.root, bg=self.COLORS["bg"])
        title_frame.pack(fill="x", pady=(15, 0))
        tk.Label(title_frame, text=" 番茄钟", font=("Microsoft YaHei", 16, "bold"),
                 bg=self.COLORS["bg"], fg=self.COLORS["fg"]).pack()

        self.phase_label = tk.Label(self.root, text="", font=("Microsoft YaHei", 11),
                                    bg=self.COLORS["bg"])
        self.phase_label.pack(pady=(5, 0))

        self.timer_label = tk.Label(self.root, text="25:00",
                                    font=("Consolas", 64, "bold"),
                                    bg=self.COLORS["bg"], fg=self.COLORS["work"][0])
        self.timer_label.pack(pady=(10, 5))

        self.count_label = tk.Label(self.root,
            text=f"今日番茄: {get_today_count(self.data)}",
            font=("Microsoft YaHei", 10), bg=self.COLORS["bg"], fg=self.COLORS["accent"])
        self.count_label.pack(pady=(5, 15))

        # Minimize-to-tray hint
        hint = tk.Label(self.root, text="最小化窗口到系统托盘",
                        font=("Microsoft YaHei", 9),
                        bg=self.COLORS["bg"], fg="#95a5a6", cursor="hand2")
        hint.pack(pady=(0, 5))
        hint.bind("<Button-1>", lambda e: self._on_minimize())

        btn_frame = tk.Frame(self.root, bg=self.COLORS["bg"])
        btn_frame.pack(pady=(0, 15))

        self.start_btn = self._make_button(btn_frame, "开始", self._start, "#27ae60")
        self.start_btn.pack(side="left", padx=5)

        self.pause_btn = self._make_button(btn_frame, "暂停", self._pause, "#f39c12")
        self.pause_btn.pack(side="left", padx=5)
        self.pause_btn.config(state="disabled")

        self.reset_btn = self._make_button(btn_frame, "重置", self._reset, "#c0392b")
        self.reset_btn.pack(side="left", padx=5)

        sep = ttk.Separator(self.root, orient="horizontal")
        sep.pack(fill="x", padx=30, pady=(0, 15))

        settings_frame = tk.Frame(self.root, bg=self.COLORS["bg"])
        settings_frame.pack()

        tk.Label(settings_frame, text="设置", font=("Microsoft YaHei", 10, "bold"),
                 bg=self.COLORS["bg"], fg=self.COLORS["fg"]).grid(row=0, column=0, columnspan=6, pady=(0, 8))

        tk.Label(settings_frame, text="工作时间:", bg=self.COLORS["bg"],
                 fg=self.COLORS["fg"]).grid(row=1, column=0, padx=5, sticky="e")
        self.work_spin = tk.Spinbox(settings_frame, from_=1, to=120, width=4,
                                     font=("Consolas", 10), justify="center")
        self.work_spin.delete(0, "end")
        self.work_spin.insert(0, "25")
        self.work_spin.grid(row=1, column=1, padx=2)
        tk.Label(settings_frame, text="分", bg=self.COLORS["bg"],
                 fg=self.COLORS["fg"]).grid(row=1, column=2, padx=(0, 10))

        tk.Label(settings_frame, text="短休息:", bg=self.COLORS["bg"],
                 fg=self.COLORS["fg"]).grid(row=1, column=3, padx=5, sticky="e")
        self.short_spin = tk.Spinbox(settings_frame, from_=1, to=30, width=4,
                                      font=("Consolas", 10), justify="center")
        self.short_spin.delete(0, "end")
        self.short_spin.insert(0, "5")
        self.short_spin.grid(row=1, column=4, padx=2)
        tk.Label(settings_frame, text="分", bg=self.COLORS["bg"],
                 fg=self.COLORS["fg"]).grid(row=1, column=5)

        tk.Label(settings_frame, text="长休息:", bg=self.COLORS["bg"],
                 fg=self.COLORS["fg"]).grid(row=2, column=0, padx=5, sticky="e", pady=(5, 0))
        self.long_spin = tk.Spinbox(settings_frame, from_=1, to=60, width=4,
                                     font=("Consolas", 10), justify="center")
        self.long_spin.delete(0, "end")
        self.long_spin.insert(0, "15")
        self.long_spin.grid(row=2, column=1, padx=2, pady=(5, 0))
        tk.Label(settings_frame, text="分", bg=self.COLORS["bg"],
                 fg=self.COLORS["fg"]).grid(row=2, column=2, pady=(5, 0))

        self.apply_btn = self._make_button(settings_frame, "应用", self._apply_settings, "#7f8c8d")
        self.apply_btn.grid(row=2, column=3, columnspan=3, padx=5, pady=(5, 0))

    def _make_button(self, parent, text, command, color):
        return tk.Button(parent, text=text, command=command,
                        font=("Microsoft YaHei", 10),
                        bg=color, fg="white", activebackground=color,
                        activeforeground="white", relief="flat",
                        padx=12, pady=4, cursor="hand2", borderwidth=0)

    def _apply_settings(self):
        try:
            w = int(self.work_spin.get())
            s = int(self.short_spin.get())
            l = int(self.long_spin.get())
            if w < 1 or s < 1 or l < 1:
                raise ValueError
            self.work_min = w
            self.short_break_min = s
            self.long_break_min = l
            if not self.running:
                self.phase = "work"
                self.remaining = self.work_min * 60
                self._update_display()
        except ValueError:
            messagebox.showerror("输入错误", "请填入有效数字 (>=1)")

    def _update_display(self):
        mins = self.remaining // 60
        secs = self.remaining % 60
        self.timer_label.config(text=f"{mins:02d}:{secs:02d}")

        phase_names = {
            "work": "工作中",
            "short_break": "短休息",
            "long_break": "长休息"
        }
        phase_colors = {
            "work": self.COLORS["work"][0],
            "short_break": self.COLORS["short_break"][0],
            "long_break": self.COLORS["long_break"][0]
        }
        self.phase_label.config(text=phase_names[self.phase])
        self.timer_label.config(fg=phase_colors[self.phase])

    def _start(self):
        if self.paused:
            self.paused = False
            self.start_btn.config(state="disabled")
            self.pause_btn.config(state="normal", text="暂停")
            self._tick()
            return

        if self.running:
            return

        self.running = True
        self.start_btn.config(state="disabled")
        self.pause_btn.config(state="normal")
        self._tick()

    def _pause(self):
        if not self.running or self.paused:
            return
        self.paused = True
        if self.timer_job:
            self.root.after_cancel(self.timer_job)
            self.timer_job = None
        self.start_btn.config(state="normal", text="继续")
        self.pause_btn.config(state="disabled")

    def _reset(self):
        if self.timer_job:
            self.root.after_cancel(self.timer_job)
            self.timer_job = None
        self.running = False
        self.paused = False
        self.phase = "work"
        self.remaining = self.work_min * 60
        self.pomodoro_count_in_cycle = 0
        self.start_btn.config(state="normal", text="开始")
        self.pause_btn.config(state="disabled", text="暂停")
        self._update_display()

    def _tick(self):
        if not self.running or self.paused:
            return

        if self.remaining > 0:
            self.remaining -= 1
            self._update_display()
            self.timer_job = self.root.after(1000, self._tick)
        else:
            self._on_phase_complete()

    def _on_phase_complete(self):
        self.running = False
        self.paused = False

        if self.phase == "work":
            increment_today(self.data)
            self.count_label.config(text=f"今日番茄: {get_today_count(self.data)}")
            self.pomodoro_count_in_cycle += 1

            if self.pomodoro_count_in_cycle >= self.pomodoros_before_long:
                self.phase = "long_break"
                self.remaining = self.long_break_min * 60
                self.pomodoro_count_in_cycle = 0
                msg = "工作完成！开始长休息"
            else:
                self.phase = "short_break"
                self.remaining = self.short_break_min * 60
                msg = "工作完成！开始短休息"

            self._notify("番茄完成！", msg)

        else:
            self.phase = "work"
            self.remaining = self.work_min * 60
            self._notify("休息结束", "休息结束，开始新的工作！")

        self._flash_taskbar()

        self.start_btn.config(state="normal", text="开始")
        self.pause_btn.config(state="disabled")
        self._update_display()

    def _notify(self, title, msg):
        self._show_tray_notification(title, msg)
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        messagebox.showinfo(title, msg)

    def _flash_taskbar(self):
        try:
            class FLASHWINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", UINT),
                    ("hwnd", HWND),
                    ("dwFlags", DWORD),
                    ("uCount", UINT),
                    ("dwTimeout", DWORD),
                ]

            info = FLASHWINFO()
            info.cbSize = ctypes.sizeof(FLASHWINFO)
            info.hwnd = HWND(int(self.root.winfo_id()))
            info.dwFlags = 0x00000003 | 0x0000000C
            info.uCount = 5
            info.dwTimeout = 0
            ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))
        except Exception:
            pass

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = PomodoroTimer()
    app.run()
