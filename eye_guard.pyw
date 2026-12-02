#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
护眼提醒器 EyeGuard
每 20 分钟提醒你：抬头、望远、眨眼，缓解视疲劳。

纯 Python 标准库（tkinter），无第三方依赖。
双击运行后常驻后台小窗，到点全屏提醒，休息 20 秒自动结束。
"""

import ctypes
import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import winreg
from ctypes import wintypes

# ---------------------------------------------------------------- 基础常量

APP_NAME = "护眼提醒"
VERSION = "1.1"

HOME = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HOME, "config.json")
STATS_PATH = os.path.join(HOME, "stats.json")
ICON_PATH = os.path.join(HOME, "eye.ico")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "EyeGuardReminder"

DEFAULT_CONFIG = {
    "interval_min": 20,   # 提醒间隔（分钟）
    "rest_sec": 20,       # 休息时长（秒）
    "sound": True,        # 提示音
    "topmost": False,     # 主窗口置顶
    "autostart": False,   # 开机自启
    "pos_x": None,
    "pos_y": None,
}

DEFAULT_STATS = {"date": "", "count": 0, "seconds": 0}

# 配色：深色、低刺激、护眼
BG = "#0d1519"
CARD = "#17242b"
CARD_HI = "#1f323b"
LINE = "#25383f"
TEXT = "#e9f2f6"
MUTED = "#7d95a2"
ACCENT = "#46d2c0"
ACCENT_HOVER = "#63e3d2"
ACCENT_DEEP = "#04211e"
WARM = "#f2c46b"

# 全局 DPI 缩放与字体族
S = 1.0
FAMILY = "Microsoft YaHei UI"


def fnt(pt, bold=False):
    """字号按 DPI 缩放，返回 tkinter 字体元组（负值 = 像素）。"""
    px = max(9, round(pt * 4.0 / 3.0 * S))
    return (FAMILY, -px, "bold" if bold else "normal")


def px(v):
    return max(1, round(v * S))


def blend(c1, c2, t):
    """两个 #rrggbb 颜色按 t 混合。"""
    t = max(0.0, min(1.0, t))
    a = tuple(int(c1[i:i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(c2[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ---------------------------------------------------------------- 系统辅助


def setup_dpi():
    """开启 DPI 感知，返回缩放系数（96dpi = 1.0）。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    dpi = 96
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem() or 96
    except Exception:
        pass
    return max(1.0, min(3.0, dpi / 96.0))


def pick_family(root):
    try:
        fams = set(tkfont.families(root))
    except Exception:
        return "TkDefaultFont"
    for name in ("Microsoft YaHei UI", "微软雅黑", "Microsoft YaHei", "Segoe UI"):
        if name in fams:
            return name
    return "TkDefaultFont"


def dark_titlebar(win):
    """把窗口标题栏涂成深色，和整体配色统一。"""
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            ) == 0:
                break
    except Exception:
        pass


def single_instance():
    """避免重复启动，多开会产生多个计时器。"""
    try:
        ctypes.windll.kernel32.CreateMutexW(None, False, "EyeGuard_Reminder_Mutex_v1")
        return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True


def show_existing_instance():
    """已有实例在托盘里时，通知它把窗口显示出来（自动复位事件）。"""
    try:
        h = kernel32.CreateEventW(None, False, False, "EyeGuard_Show_Event_v1")
        if h:
            kernel32.SetEvent(h)
            kernel32.CloseHandle(h)
            return True
    except Exception:
        pass
    return False


def chime(kind="start"):
    """极短的两声提示音（后台线程，避免卡界面）。"""
    def _play():
        try:
            import winsound
            if kind == "start":
                winsound.Beep(880, 110)
                winsound.Beep(1175, 150)
            else:
                winsound.Beep(1046, 90)
                winsound.Beep(1318, 140)
        except Exception:
            pass
    threading.Thread(target=_play, daemon=True).start()


# ---------------------------------------------------------------- 文件读写


def load_json(path, default):
    data = dict(default)
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for k in default:
                if k in raw:
                    data[k] = raw[k]
    except Exception:
        pass
    return data


def save_json(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        pass


def today():
    return time.strftime("%Y-%m-%d")


# ---------------------------------------------------------------- 自绘控件


def rrect(cv, x1, y1, x2, y2, r, **kw):
    """圆角矩形（smooth 多边形近似）。"""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y1 + r,
           x2, y2 - r, x2, y2 - r, x2, y2, x2 - r, y2, x2 - r, y2,
           x1 + r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y2 - r,
           x1, y1 + r, x1, y1 + r, x1, y1, x1 + r, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


class Btn(tk.Canvas):
    """深色主题的胶囊按钮。"""

    def __init__(self, master, text, command, w, h, kind="primary", bg=None,
                 font=None, surface=None):
        self._bg = bg or BG
        super().__init__(master, width=w, height=h, bg=self._bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._cmd = command
        self._kind = kind
        self._bw, self._bh = w, h
        self._text = text
        self._font = font or fnt(11, True)
        self._surface = surface
        self._hover = False
        self._press = False
        self._paint()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _palette(self):
        if self._kind == "primary":
            return ACCENT, ACCENT_HOVER, ACCENT_DEEP
        if self._kind == "soft":
            return CARD, CARD_HI, TEXT
        if self._kind == "outline":
            base = self._surface or BLEND_OK(self._bg, "#0a1519")
            return base, "#20343c", MUTED
        return CARD, CARD_HI, TEXT

    def _paint(self):
        self.delete("all")
        base, hover, fg = self._palette()
        fill = hover if (self._hover or self._press) else base
        r = self._bh / 2 - 1
        if self._kind == "outline":
            rrect(self, 1, 1, self._bw - 1, self._bh - 1, r, fill=fill,
                  outline=(LINE if not self._hover else "#3a5560"))
            color = TEXT if self._hover else fg
        else:
            rrect(self, 0, 0, self._bw, self._bh, r, fill=fill, outline="")
            color = fg
        self.create_text(self._bw / 2, self._bh / 2 + (1 if self._press else 0),
                         text=self._text, fill=color, font=self._font)

    def set_text(self, text):
        self._text = text
        self._paint()

    def _on_enter(self, _e):
        self._hover = True
        self._paint()

    def _on_leave(self, _e):
        self._hover = False
        self._press = False
        self._paint()

    def _on_press(self, _e):
        self._press = True
        self._paint()

    def _on_release(self, e):
        inside = 0 <= e.x < self._bw and 0 <= e.y < self._bh
        self._press = False
        self._paint()
        if inside and self._cmd:
            self._cmd()


def BLEND_OK(c1, c2):
    return blend(c1, c2, 0.5)


class Stepper(tk.Canvas):
    """自绘数字步进器：[ − ][ 20 ][ + ]，样式与暗色主题一致。"""

    def __init__(self, master, value, lo, hi, step, on_change=None, bg=None,
                 w=None, h=None, font=None):
        self._bg = bg or BG
        self._cw = w or px(104)
        self._ch = h or px(34)
        super().__init__(master, width=self._cw, height=self._ch, bg=self._bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._lo, self._hi, self._step = lo, hi, step
        self._value = max(lo, min(hi, int(value)))
        self._on_change = on_change
        self._font = font or fnt(12)
        self._zone = ""
        self._paint()
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<MouseWheel>", self._on_wheel)

    # -- 布局
    def _parts(self):
        w, h = self._cw, self._ch
        bw = px(30)                       # 单侧按钮宽
        return bw, w - 2 * bw             # 按钮宽、中间数值区宽

    def _zone_at(self, x):
        bw, _ = self._parts()
        if x < bw:
            return "minus"
        if x > self._cw - bw:
            return "plus"
        return ""

    def _paint(self):
        self.delete("all")
        w, h = self._cw, self._ch
        bw, _ = self._parts()
        rrect(self, 1, 1, w - 1, h - 1, px(9), fill=CARD, outline=LINE)
        # 分隔线
        for x in (bw, w - bw):
            self.create_line(x, px(7), x, h - px(7), fill=LINE)
        # 左右按钮
        for zone, cx in (("minus", bw / 2.0), ("plus", w - bw / 2.0)):
            on = self._zone == zone
            col = ACCENT if on else MUTED
            sign = 1 if zone == "plus" else -1
            cy = h / 2.0
            half = px(6)
            self.create_line(cx - half, cy, cx + half, cy, fill=col, width=px(2),
                             capstyle="round")
            if sign > 0:
                self.create_line(cx, cy - half, cx, cy + half, fill=col,
                                 width=px(2), capstyle="round")
        # 数值
        self.create_text((bw + w - bw) / 2.0, h / 2.0, text=str(self._value),
                         fill=TEXT, font=self._font)

    # -- 交互
    def _on_motion(self, e):
        z = self._zone_at(e.x)
        if z != self._zone:
            self._zone = z
            self.configure(cursor="hand2" if z else "arrow")
            self._paint()

    def _on_leave(self, _e):
        if self._zone:
            self._zone = ""
            self.configure(cursor="arrow")
            self._paint()

    def _on_click(self, e):
        z = self._zone_at(e.x)
        if z == "plus":
            self._bump(self._step)
        elif z == "minus":
            self._bump(-self._step)

    def _on_wheel(self, e):
        self._bump(self._step if e.delta > 0 else -self._step)

    def _bump(self, d):
        v = max(self._lo, min(self._hi, self._value + d))
        if v != self._value:
            self._value = v
            self._paint()
            if self._on_change:
                self._on_change(v)

    def get(self):
        return self._value

    def set(self, v):
        self._value = max(self._lo, min(self._hi, int(v)))
        self._paint()


class CheckRow(tk.Canvas):
    """自绘勾选项：方块 + 勾 + 文字。"""

    def __init__(self, master, text, value, on_toggle=None, bg=None,
                 w=None, font=None):
        self._bg = bg or BG
        self._cw = w or px(230)
        self._ch = px(26)
        super().__init__(master, width=self._cw, height=self._ch, bg=self._bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._value = bool(value)
        self._on_toggle = on_toggle
        self._font = font or fnt(11)
        self._hover = False
        self._paint()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    def _paint(self):
        self.delete("all")
        h = self._ch
        s = px(15)                      # 方块边长
        y0 = (h - s) / 2.0
        x0 = px(1)
        if self._value:
            rrect(self, x0, y0, x0 + s, y0 + s, px(4), fill=ACCENT, outline="")
            # 勾
            self.create_line(x0 + s * 0.26, y0 + s * 0.53,
                             x0 + s * 0.44, y0 + s * 0.72,
                             x0 + s * 0.76, y0 + s * 0.30,
                             fill=ACCENT_DEEP, width=px(2),
                             capstyle="round", joinstyle="round")
        else:
            edge = "#3a5560" if self._hover else "#33474f"
            rrect(self, x0, y0, x0 + s, y0 + s, px(4), fill=CARD, outline=edge)
        col = TEXT if (self._value or self._hover) else blend(TEXT, MUTED, 0.35)
        self.create_text(x0 + s + px(10), h / 2.0, text=self._text,
                         fill=col, font=self._font, anchor="w")

    def _on_enter(self, _e):
        self._hover = True
        self._paint()

    def _on_leave(self, _e):
        self._hover = False
        self._paint()

    def _on_click(self, _e):
        self._value = not self._value
        self._paint()
        if self._on_toggle:
            self._on_toggle(self._value)

    def get(self):
        return self._value

    def set(self, v):
        self._value = bool(v)
        self._paint()


# ---------------------------------------------------------------- 休息浮层


HINTS = [
    "把视线放到 6 米以外的远处",
    "轻轻眨眼 3 下，让眼睛重新湿润",
    "肩膀放松，慢慢深呼吸",
    "视线沿着窗外的轮廓移动",
]


class RestOverlay:
    """全屏护眼浮层：倒数 20 秒，引导望远与眨眼。"""

    def __init__(self, app):
        self.app = app
        self.dur = max(5, int(app.cfg["rest_sec"]))
        self.t0 = time.monotonic()
        self.done = False

        self.sw = app.root.winfo_screenwidth()
        self.sh = app.root.winfo_screenheight()
        sw, sh = self.sw, self.sh
        self.cx, self.cy = sw // 2, int(sh * 0.44)
        self.R = int(min(sw, sh) * 0.145)

        self.win = tk.Toplevel(app.root)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("%dx%d+0+0" % (sw, sh))
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#050a0c")

        self.cv = tk.Canvas(self.win, width=sw, height=sh, bg="#050a0c",
                            highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)

        self._paint_backdrop()
        self._paint_stage()
        self._paint_actions()

        self.win.deiconify()
        self.win.lift()
        try:
            self.win.focus_force()
        except Exception:
            pass
        self.win.bind("<Escape>", lambda e: self.finish(skip=True))
        self.win.bind("<space>", lambda e: self.snooze())
        self._alpha = 0.0
        self.win.attributes("-alpha", 0.0)
        self._fade_in()

        if app.cfg["sound"]:
            chime("start")
        self._frame()

    # -- 绘制 ---------------------------------------------------------

    def _paint_backdrop(self):
        sw, sh = self.sw, self.sh
        strips = 84
        for i in range(strips):
            t = i / (strips - 1)
            col = blend("#0a1b21", "#04090b", t ** 0.85)
            y1 = int(sh * i / strips)
            y2 = int(sh * (i + 1) / strips) + 1
            self.cv.create_rectangle(0, y1, sw, y2, fill=col, outline="")

        # 环外的光晕（后面按呼吸节奏更新半径）
        self.glow = []
        for k in range(60):
            t = k / 59.0
            rad = self.R + px(46) - k * px(0.82)
            col = blend("#060e12", "#0d2b2d", (1 - t) ** 2.2)
            self.glow.append(
                (self.cv.create_oval(self.cx - rad, self.cy - rad, self.cx + rad,
                                     self.cy + rad, outline=col, width=px(1.7)), k)
            )

    def _paint_stage(self):
        cx, cy, R = self.cx, self.cy, self.R
        self.cv.create_text(cx, cy - R - px(118), text="护 眼 时 间",
                            fill=ACCENT, font=fnt(12, True))
        self.cv.create_text(cx, cy - R - px(74), text="抬头 · 望远 · 眨眼",
                            fill=TEXT, font=fnt(29, True))

        self.track = self.cv.create_oval(
            cx - R, cy - R, cx + R, cy + R, outline="#14343a", width=px(7))
        self.arc = self.cv.create_arc(
            cx - R, cy - R, cx + R, cy + R, start=90, extent=-0.01,
            style="arc", outline=ACCENT, width=px(7))

        self.txt_time = self.cv.create_text(
            cx, cy - px(6), text=str(self.dur), fill=TEXT, font=fnt(34, True))
        self.cv.create_text(cx, cy + px(30), text="秒", fill=MUTED, font=fnt(11))

        self.txt_hint = self.cv.create_text(
            cx, cy + R + px(60), text=HINTS[0], fill=blend(TEXT, MUTED, 0.35),
            font=fnt(13))

    def _paint_actions(self):
        cx, cy, R = self.cx, self.cy, self.R
        y = cy + R + px(132)
        w1, w2, gap = px(160), px(124), px(16)
        left = cx - (w1 + w2 + gap) // 2
        b1 = Btn(self.win, "稍后 10 分钟", self.snooze, w1, px(40),
                 kind="outline", bg="#050a0c", surface="#081114", font=fnt(11))
        b2 = Btn(self.win, "跳过本次", lambda: self.finish(skip=True), w2, px(40),
                 kind="outline", bg="#050a0c", surface="#081114", font=fnt(11))
        self.cv.create_window(left, y, window=b1, anchor="w")
        self.cv.create_window(left + w1 + gap, y, window=b2, anchor="w")
        self.cv.create_text(cx, self.sh - px(52), text="按 Esc 跳过本次",
                            fill=blend(MUTED, "#050a0c", 0.35), font=fnt(10))

        done = int(self.app.stats.get("count", 0))
        secs = int(self.app.stats.get("seconds", 0))
        if done:
            stat = "今天第 %d 次护眼 · 累计 %d 分钟" % (done + 1, max(1, round(secs / 60.0)))
        else:
            stat = "今天第 1 次护眼"
        self.cv.create_text(cx, self.sh - px(112), text=stat,
                            fill=blend("#123b3d", "#050a0c", 0.15), font=fnt(10))

    # -- 动画 ---------------------------------------------------------

    def _fade_in(self):
        try:
            self._alpha = min(1.0, self._alpha + 0.1)
            self.win.attributes("-alpha", self._alpha)
            if self._alpha < 0.999:
                self.win.after(16, self._fade_in)
        except tk.TclError:
            pass

    def _frame(self):
        if self.done or not self._alive():
            return
        now = time.monotonic()
        elapsed = now - self.t0
        left = max(0.0, self.dur - elapsed)
        frac = left / self.dur if self.dur else 0.0

        try:
            self.cv.itemconfigure(self.txt_time, text=str(int(math.ceil(left))))
            self.cv.itemconfigure(self.arc, extent=-359.8 * frac if frac > 0.002 else 0)
            self.cv.itemconfigure(
                self.txt_hint, text=HINTS[int(elapsed // 6) % len(HINTS)])
            # 呼吸光晕：8 秒一个周期
            pulse = math.sin(elapsed * 2 * math.pi / 8.0) * px(7)
            for item, k in self.glow:
                rad = self.R + px(40) - k * px(0.82) + pulse * (1 - k / 59.0)
                self.cv.coords(item, self.cx - rad, self.cy - rad,
                               self.cx + rad, self.cy + rad)
            if left <= 0.04:
                self.finish(skip=False)
                return
        except tk.TclError:
            return
        self.win.after(40, self._frame)

    def _alive(self):
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    # -- 结束 ---------------------------------------------------------

    def snooze(self):
        self.finish(skip=True, snooze_min=10)

    def finish(self, skip=False, snooze_min=0):
        if self.done:
            return
        self.done = True
        if not skip and self.app.cfg["sound"]:
            chime("end")
        try:
            self.win.destroy()
        except tk.TclError:
            pass
        self.app.on_rest_closed(skip=skip, snooze_min=snooze_min,
                                seconds=self.dur)


# ---------------------------------------------------------------- 设置


class SettingsDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("设置 - " + APP_NAME)
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(app.root)
        dark_titlebar(self)

        body = tk.Frame(self, bg=BG, padx=px(20), pady=px(16))
        body.pack(fill="both", expand=True)

        cfg = app.cfg
        self.var_sound = bool(cfg["sound"])
        self.var_top = bool(cfg["topmost"])
        self.var_auto = bool(cfg["autostart"])

        self.step_int = Stepper(body, cfg["interval_min"], 1, 180, 5,
                                bg=BG, w=px(116), h=px(34), font=fnt(12))
        tk.Label(body, text="提醒间隔", bg=BG, fg=TEXT, font=fnt(11)).grid(
            row=0, column=0, sticky="w", pady=px(7))
        self.step_int.grid(row=0, column=1, sticky="e", pady=px(7))
        tk.Label(body, text="分钟", bg=BG, fg=MUTED, font=fnt(10)).grid(
            row=0, column=2, sticky="w", padx=(px(8), 0))

        self.step_rest = Stepper(body, cfg["rest_sec"], 5, 300, 5,
                                 bg=BG, w=px(116), h=px(34), font=fnt(12))
        tk.Label(body, text="休息时长", bg=BG, fg=TEXT, font=fnt(11)).grid(
            row=1, column=0, sticky="w", pady=px(7))
        self.step_rest.grid(row=1, column=1, sticky="e", pady=px(7))
        tk.Label(body, text="秒", bg=BG, fg=MUTED, font=fnt(10)).grid(
            row=1, column=2, sticky="w", padx=(px(8), 0))

        cw = px(246)
        self.cb_sound = CheckRow(body, "提醒时播放提示音", self.var_sound,
                                 on_toggle=self._toggle_sound, bg=BG, w=cw)
        self.cb_sound.grid(row=2, column=0, columnspan=3, sticky="w",
                           pady=(px(14), 0))
        self.cb_top = CheckRow(body, "小窗口保持在最前", self.var_top, bg=BG, w=cw)
        self.cb_top.grid(row=3, column=0, columnspan=3, sticky="w",
                         pady=(px(4), 0))
        self.cb_auto = CheckRow(body, "开机自动启动", self.var_auto, bg=BG, w=cw)
        self.cb_auto.grid(row=4, column=0, columnspan=3, sticky="w",
                          pady=(px(4), 0))

        self.tip = tk.Label(body, text="", bg=BG, fg=MUTED, font=fnt(9))
        self.tip.grid(row=5, column=0, columnspan=3, sticky="w", pady=(px(8), 0))

        foot = tk.Frame(body, bg=BG)
        foot.grid(row=6, column=0, columnspan=3, sticky="e", pady=(px(14), 0))
        Btn(foot, "取消", self.destroy, px(84), px(34), kind="outline",
            bg=BG, surface=BG, font=fnt(11)).pack(side="left", padx=(0, px(8)))
        Btn(foot, "保存", self._save, px(96), px(34), kind="primary",
            bg=BG, font=fnt(11)).pack(side="left")

        self._center_on_parent()
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()
        try:
            self.lift()
            self.focus_force()          # 让 Esc / 方向键直接作用在对话框上
        except Exception:
            pass

    def _toggle_sound(self, on):
        if on:
            chime("start")

    def _center_on_parent(self):
        self.update_idletasks()
        r = self.app.root
        x = r.winfo_rootx() + (r.winfo_width() - self.winfo_reqwidth()) // 2
        y = r.winfo_rooty() + (r.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry("+%d+%d" % (max(0, x), max(0, y)))

    def _save(self):
        interval = max(1, min(180, self.step_int.get()))
        rest = max(5, min(300, self.step_rest.get()))

        old_auto = bool(self.app.cfg.get("autostart"))
        self.app.cfg["interval_min"] = interval
        self.app.cfg["rest_sec"] = rest
        self.app.cfg["sound"] = self.cb_sound.get()
        self.app.cfg["topmost"] = self.cb_top.get()
        self.app.cfg["autostart"] = self.cb_auto.get()

        auto_ok = True
        if self.app.cfg["autostart"] != old_auto:
            auto_ok = self.app.set_autostart(self.app.cfg["autostart"])
            if not auto_ok:
                self.app.cfg["autostart"] = old_auto
                self.cb_auto.set(old_auto)
                self.tip.configure(text="开机自启设置失败（可能被权限拦截）", fg=WARM)

        self.app.apply_config()
        self.destroy()


# ---------------------------------------------------------------- 系统托盘

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_NULL = 0x0000
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_CONTEXTMENU = 0x007B
WM_RBUTTONUP = 0x0205

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD), ("pt", POINT)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_ubyte * 16),
                ("hBalloonIcon", wintypes.HICON)]


user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                  wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND,
                               wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                wintypes.WPARAM, wintypes.LPARAM]
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR,
                              wintypes.UINT, ctypes.c_int, ctypes.c_int,
                              wintypes.UINT]
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
user32.LoadIconW.restype = wintypes.HICON
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT,
                               ctypes.c_size_t, wintypes.LPCWSTR]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                  wintypes.LPVOID]
user32.TrackPopupMenu.restype = ctypes.c_int
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
shell32.ExtractIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR,
                                 wintypes.UINT]
shell32.ExtractIconW.restype = wintypes.HICON
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                      ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetCurrentProcessId.restype = wintypes.DWORD
kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL,
                                  wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
MF_CHECKED = 0x0008
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
NIM_ADD = 0
NIM_DELETE = 2
NIF_MESSAGE = 0x1
NIF_ICON = 0x2
NIF_TIP = 0x4
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x10
LR_DEFAULTSIZE = 0x40
HWND_MESSAGE = wintypes.HWND(-3)


def tray_icon_path():
    """托盘/窗口图标：优先用普通用户目录里的那份，沙箱目录里的资源管理器不认。"""
    cand = os.path.join(os.environ.get("LOCALAPPDATA", ""), "EyeGuard", "eye.ico")
    if os.path.exists(cand):
        return cand
    return ICON_PATH


class TrayIcon:
    """最小化的 Win32 托盘图标：单独线程跑消息循环，动作通过队列回主线程。"""

    WM_TRAY = 0x0400 + 20

    def __init__(self, app, icon_path=None, tooltip=APP_NAME):
        self.app = app
        self.icon_path = icon_path or tray_icon_path()
        self.tooltip = tooltip
        self.hwnd = None
        self.hicon = None
        self.nid = None
        self.thread = None
        self.ready = threading.Event()
        self.ok = False
        self._proc = None
        self._cls = None
        self._taskbar_msg = 0

    # -- 生命周期 -----------------------------------------------------

    def start(self):
        try:
            self.thread = threading.Thread(target=self._run, name="EyeGuardTray",
                                           daemon=True)
            self.thread.start()
            self.ready.wait(4.0)
            self.ok = bool(self.hwnd)
        except Exception:
            self.ok = False
        return self.ok

    def stop(self):
        try:
            self._delete_icon()
        except Exception:
            pass
        try:
            if self.hwnd:
                user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        except Exception:
            pass

    def _run(self):
        try:
            hinst = kernel32.GetModuleHandleW(None)
            name = "EyeGuardTrayWin_%d" % kernel32.GetCurrentProcessId()
            self._proc = WNDPROC(self._on_message)
            self._cls = WNDCLASSW()
            self._cls.lpfnWndProc = self._proc
            self._cls.hInstance = hinst
            self._cls.lpszClassName = name
            if not user32.RegisterClassW(ctypes.byref(self._cls)):
                return
            self._taskbar_msg = user32.RegisterWindowMessageW("TaskbarCreated")
            self.hwnd = user32.CreateWindowExW(0, name, name, 0, 0, 0, 0, 0,
                                               HWND_MESSAGE, None, hinst, None)
            if not self.hwnd:
                return
            self._add_icon()
            self.ready.set()
            msg = MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass
        finally:
            self.ready.set()
            self.hwnd = None

    # -- 图标 ---------------------------------------------------------

    def _load_hicon(self):
        h = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, 0, 0,
                              LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if not h:
            h = shell32.ExtractIconW(None, self.icon_path, 0)
        if not h:
            h = user32.LoadIconW(None, wintypes.LPCWSTR(32512))
        return h

    def _add_icon(self):
        if not self.hicon:
            self.hicon = self._load_hicon()
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = self.WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = self.tooltip
        self.nid = nid
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def _delete_icon(self):
        if self.nid is not None:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.nid))
            self.nid = None

    def set_tooltip(self, text):
        self.tooltip = text[:127]
        if self.nid is not None:
            self.nid.szTip = self.tooltip
            shell32.Shell_NotifyIconW(1, ctypes.byref(self.nid))  # NIM_MODIFY

    # -- 消息 ---------------------------------------------------------

    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == self.WM_TRAY:
                ev = int(lparam) & 0xFFFF
                if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self.app._tray_post("show")
                elif ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._popup()
                return 0
            if self._taskbar_msg and msg == self._taskbar_msg:
                self.hwnd = hwnd
                self._add_icon()
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _popup(self):
        st = getattr(self.app, "menu_state", {}) or {}
        paused = bool(st.get("paused"))
        auto = bool(st.get("autostart"))
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        user32.AppendMenuW(menu, MF_STRING, 1, "打开护眼提醒")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, 2, "立即休息")
        user32.AppendMenuW(menu, MF_STRING, 3, "继续计时" if paused else "暂停计时")
        user32.AppendMenuW(menu, MF_STRING, 4, "设置…")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if auto else 0), 5,
                           "开机自动启动")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, 9, "退出")
        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        cmd = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON,
                                    pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(menu)
        act = {1: "show", 2: "rest", 3: "pause", 4: "settings",
               5: "autostart", 9: "quit"}.get(cmd)
        if act:
            self.app._tray_post(act)


# ---------------------------------------------------------------- 主程序


class EyeGuard:
    def __init__(self, root, demo=False, rest_now=False, force_top=False,
                 settings_demo=False, selftest=False, tray_only=False):
        self.root = root
        self.cfg = load_json(CONFIG_PATH, DEFAULT_CONFIG)
        self.cfg["autostart"] = self.autostart_enabled()
        self.stats = load_json(STATS_PATH, DEFAULT_STATS)
        if self.stats.get("date") != today():
            self.stats = dict(DEFAULT_STATS, date=today())

        self.selftest = selftest
        self._log = []
        self._t0 = time.monotonic()
        self.interval_s = max(60, int(self.cfg["interval_min"]) * 60)
        if selftest:                       # 自检：压缩成秒级周期，不落真实配置
            self.interval_s = 4
            self.cfg["rest_sec"] = 3
            self.cfg["sound"] = False
            self.cfg["autostart"] = False
        self.deadline = time.monotonic() + self.interval_s
        self.paused = False
        self.pause_left = 0.0
        self.resting = False
        self.overlay = None
        self._last_tick = time.monotonic()
        self._toast_job = None
        self._toasting = False
        self.tray = None
        self.hidden = False
        self._tray_q = queue.Queue()
        self._tip_last = ""
        self.menu_state = {"paused": False,
                           "autostart": bool(self.cfg.get("autostart"))}

        root.title(APP_NAME)
        root.configure(bg=BG)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.attributes("-topmost", bool(self.cfg["topmost"]) or force_top)
        try:
            if os.path.exists(ICON_PATH):
                root.iconbitmap(default=ICON_PATH)
        except Exception:
            pass

        self._build()
        self._place_window()
        dark_titlebar(root)

        if not selftest:                     # 托盘常驻：关闭窗口只隐藏
            self.tray = TrayIcon(self)
            if not self.tray.start():
                self.tray = None
            self.root.after(150, self._pump_tray)
            self._start_ipc_watch()

        self._set_view(1.0)
        self.tick()

        if rest_now:
            root.after(300, self.start_rest)
        elif demo:
            root.after(2500, self.start_rest)
        elif settings_demo:
            root.after(600, lambda: SettingsDialog(self))
        elif tray_only and self.tray:
            self.hide_to_tray()              # 开机自启：悄悄进托盘

    # -- 界面 ---------------------------------------------------------

    def _build(self):
        head = tk.Frame(self.root, bg=BG)
        head.pack(fill="x", padx=px(18), pady=(px(15), 0))

        dot = tk.Canvas(head, width=px(10), height=px(10), bg=BG,
                        highlightthickness=0)
        dot.create_oval(px(1), px(1), px(9), px(9), fill=ACCENT, outline="")
        dot.pack(side="left", pady=(px(4), 0), padx=(0, px(8)))

        tk.Label(head, text=APP_NAME, bg=BG, fg=TEXT, font=fnt(13, True)).pack(
            side="left")
        self.lbl_today = tk.Label(head, text="", bg=BG, fg=MUTED, font=fnt(9))
        self.lbl_today.pack(side="right", pady=(px(4), 0))

        self.ring = tk.Canvas(self.root, width=px(172), height=px(172), bg=BG,
                              highlightthickness=0)
        self.ring.pack(pady=(px(4), 0))

        row = tk.Frame(self.root, bg=BG)
        row.pack(pady=(px(10), 0))
        Btn(row, "立即休息", self.start_rest, px(116), px(38), kind="primary",
            bg=BG, font=fnt(12, True)).pack(side="left", padx=(0, px(10)))
        self.btn_pause = Btn(row, "暂停", self.toggle_pause, px(84), px(38),
                             kind="soft", bg=BG, font=fnt(11))
        self.btn_pause.pack(side="left")

        foot = tk.Frame(self.root, bg=BG)
        foot.pack(fill="x", padx=px(18), pady=(px(12), px(14)))
        self.lbl_foot = tk.Label(foot, text="", bg=BG, fg=MUTED, font=fnt(9))
        self.lbl_foot.pack(side="left")
        self.lbl_set = tk.Label(foot, text="设置", bg=BG, fg=MUTED,
                                font=fnt(9), cursor="hand2")
        self.lbl_set.pack(side="right")
        self.lbl_set.bind("<Button-1>", lambda e: SettingsDialog(self))
        self.lbl_set.bind("<Enter>", lambda e: self.lbl_set.configure(fg=ACCENT))
        self.lbl_set.bind("<Leave>", lambda e: self.lbl_set.configure(fg=MUTED))

    def _place_window(self):
        self.root.update_idletasks()
        w = px(372)
        h = max(px(336), self.root.winfo_reqheight())
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x, y = self.cfg.get("pos_x"), self.cfg.get("pos_y")
        if not isinstance(x, int) or not isinstance(y, int) \
                or not (0 <= x <= sw - px(120)) or not (0 <= y <= sh - px(120)):
            x = sw - w - px(48)
            y = sh - h - px(120)
        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))

    # -- 计时 ---------------------------------------------------------

    def tick(self):
        now = time.monotonic()
        if now - self._last_tick > 150:          # 系统休眠 / 长时间挂起
            self.deadline = now + self.interval_s
        self._last_tick = now

        if self.selftest and not self.resting \
                and int(self.stats.get("count", 0)) >= 2:
            self._finish_selftest()
            return

        if self.resting:
            self.ring.after(250, self.tick)
            return

        if self.paused:
            self._set_view(self.pause_left / self.interval_s, paused=True)
        else:
            left = self.deadline - now
            if left <= 0:
                self.start_rest()
                self.ring.after(250, self.tick)
                return
            self._set_view(left / self.interval_s, left=left)
        self.ring.after(250, self.tick)

    def _set_view(self, frac, left=None, paused=False):
        frac = max(0.0, min(1.0, frac))
        cv = self.ring
        w, h = cv.winfo_reqwidth(), cv.winfo_reqheight()
        cx, cy = w / 2, h / 2
        r = min(w, h) / 2 - px(11)
        cv.delete("all")
        cv.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#1b2f37",
                       width=px(6))
        color = WARM if (left is not None and left <= 60) else ACCENT
        if frac > 0.002:
            cv.create_arc(cx - r, cy - r, cx + r, cy + r, start=90,
                          extent=-359.8 * frac, style="arc", outline=color,
                          width=px(6))
        if paused:
            main, sub = "暂停", "已暂停计时"
        elif left is not None:
            sec = int(math.ceil(left))
            main = "%02d:%02d" % (sec // 60, sec % 60)
            sub = "距下次休息"
        else:
            main, sub = "--:--", "距下次休息"
        cv.create_text(cx, cy - px(7), text=main, fill=TEXT, font=fnt(21, True))
        cv.create_text(cx, cy + px(21), text=sub, fill=MUTED, font=fnt(9))

        self.lbl_today.configure(text="今日 %d 次" % self.stats.get("count", 0))
        if not self._toasting:
            self.lbl_foot.configure(text=self._foot_default(), fg=MUTED)
        if self.tray:
            tip = "护眼提醒 · " + ("已暂停" if paused else "%s 后休息" % main)
            if tip != self._tip_last:
                self._tip_last = tip
                self.tray.set_tooltip(tip)

    def _foot_default(self):
        return "每 %d 分钟 · 望远 %d 秒" % (self.cfg["interval_min"],
                                          self.cfg["rest_sec"])

    # -- 交互 ---------------------------------------------------------

    def start_rest(self):
        if self.resting or self.overlay:
            return
        self.resting = True
        self._note("rest-start")
        if not self.hidden:                  # 藏在托盘时不弹主窗口
            try:
                self.root.deiconify()
            except Exception:
                pass
        self.overlay = RestOverlay(self)

    def _note(self, what):
        if self.selftest:
            self._log.append("%6.2fs %s" % (time.monotonic() - self._t0, what))

    def _finish_selftest(self):
        for line in self._log:
            print(line, flush=True)
        print("RESULT count=%d seconds=%d" % (int(self.stats.get("count", 0)),
                                              int(self.stats.get("seconds", 0))),
              flush=True)
        print("SELFTEST OK" if int(self.stats.get("count", 0)) >= 2
              else "SELFTEST FAIL", flush=True)
        try:
            self.root.destroy()
        except Exception:
            pass

    def on_rest_closed(self, skip=False, snooze_min=0, seconds=0):
        self.overlay = None
        self.resting = False
        now = time.monotonic()
        if snooze_min:
            self.deadline = now + snooze_min * 60
            self.toast("好的，%d 分钟后再提醒" % snooze_min, WARM)
        elif skip:
            self.deadline = now + self.interval_s
            self._note("rest-skip")
            self.toast("已跳过本次", MUTED)
        else:
            self.stats["date"] = today()
            self.stats["count"] = int(self.stats.get("count", 0)) + 1
            self.stats["seconds"] = int(self.stats.get("seconds", 0)) + int(seconds)
            save_json(STATS_PATH, self.stats)
            self.deadline = now + self.interval_s
            self._note("rest-done count=%d sec=%d" % (self.stats["count"], seconds))
            self.toast("✓ 第 %d 次休息完成" % self.stats["count"], ACCENT)
        self._last_tick = now
        self._set_view(1.0, left=self.deadline - now)

    def toggle_pause(self):
        if self.paused:
            self.paused = False
            self.deadline = time.monotonic() + self.pause_left
            self.btn_pause.set_text("暂停")
            self.toast("已继续计时", ACCENT)
        else:
            self.paused = True
            self.pause_left = max(0.0, self.deadline - time.monotonic())
            self.btn_pause.set_text("继续")
            self.toast("已暂停计时", WARM)
        self.menu_state["paused"] = self.paused
        self._last_tick = time.monotonic()

    def toast(self, text, color=MUTED):
        if self._toast_job:
            try:
                self.root.after_cancel(self._toast_job)
            except Exception:
                pass
        self._toasting = True
        self.lbl_foot.configure(text="· " + text, fg=color)
        self._toast_job = self.root.after(3600, self._end_toast)

    def _end_toast(self):
        self._toast_job = None
        self._toasting = False
        self.lbl_foot.configure(text=self._foot_default(), fg=MUTED)

    def apply_config(self):
        old_interval = self.interval_s
        self.interval_s = max(60, int(self.cfg["interval_min"]) * 60)
        if self.interval_s != old_interval and not self.paused:
            left = max(0.0, self.deadline - time.monotonic())
            if left > self.interval_s:            # 缩短了间隔，立即按新值走
                self.deadline = time.monotonic() + self.interval_s
        try:
            self.root.attributes("-topmost", bool(self.cfg["topmost"]))
        except Exception:
            pass
        save_json(CONFIG_PATH, self._snapshot())
        self.menu_state["autostart"] = bool(self.cfg.get("autostart"))
        self.menu_state["paused"] = self.paused
        self._set_view(max(0.0, (self.deadline - time.monotonic()) / self.interval_s))

    # -- 托盘与窗口显隐 -----------------------------------------------

    def _tray_post(self, action):
        """托盘线程 → 主线程。Tk 不能跨线程操作。"""
        try:
            self._tray_q.put(action)
        except Exception:
            pass

    def _pump_tray(self):
        try:
            while True:
                self._handle_tray(self._tray_q.get_nowait())
        except queue.Empty:
            pass
        except Exception:
            pass
        try:
            self.root.after(150, self._pump_tray)
        except Exception:
            pass

    def _handle_tray(self, action):
        if action == "show":
            self.show_window()
        elif action == "rest":
            self.start_rest()
        elif action == "pause":
            self.toggle_pause()
        elif action == "settings":
            self.show_window()
            SettingsDialog(self)
        elif action == "autostart":
            new = not bool(self.cfg.get("autostart"))
            if self.set_autostart(new):
                self.cfg["autostart"] = new
                save_json(CONFIG_PATH, self._snapshot())
                self.menu_state["autostart"] = new
                self.toast("已开启开机自启" if new else "已关闭开机自启",
                           ACCENT if new else MUTED)
            else:
                self.toast("开机自启设置失败", WARM)
        elif action == "quit":
            self.quit_app()

    def show_window(self):
        self.hidden = False
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def hide_to_tray(self):
        if not self.tray:
            return
        save_json(CONFIG_PATH, self._snapshot())
        self.hidden = True
        try:
            self.root.withdraw()
        except Exception:
            pass

    def quit_app(self):
        save_json(CONFIG_PATH, self._snapshot())
        save_json(STATS_PATH, self.stats)
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
            self.tray = None
        try:
            self.root.destroy()
        except Exception:
            pass

    def _start_ipc_watch(self):
        """已运行时再双击启动 → 第二个实例发信号，这里把窗口调出来。"""
        try:
            self._ipc = kernel32.CreateEventW(None, False, False,
                                              "EyeGuard_Show_Event_v1")
        except Exception:
            self._ipc = None
        if not self._ipc:
            return

        def loop(handle):
            while True:
                try:
                    if kernel32.WaitForSingleObject(handle, 800) == 0:
                        self._tray_post("show")
                except Exception:
                    return
                time.sleep(0.05)

        threading.Thread(target=loop, args=(self._ipc,), name="EyeGuardIPC",
                         daemon=True).start()

    # -- 开机自启（HKCU Run，比启动文件夹脚本更省事）--------------------

    @staticmethod
    def autostart_command():
        exe = sys.executable or ""
        if exe.lower().endswith("python.exe"):
            cand = exe[:-10] + "pythonw.exe"
            if os.path.exists(cand):
                exe = cand
        if not exe.lower().endswith("pythonw.exe"):
            cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
            if os.path.exists(cand):
                exe = cand
        return '"%s" "%s" --tray' % (exe, os.path.abspath(__file__))

    @staticmethod
    def autostart_enabled():
        key = None
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY)
            winreg.QueryValueEx(key, RUN_VALUE)
            return True
        except OSError:
            return False
        finally:
            if key is not None:
                key.Close()

    def set_autostart(self, enable):
        startup = os.path.join(os.environ.get("APPDATA", ""),
                               r"Microsoft\Windows\Start Menu\Programs\Startup")
        legacy = os.path.join(startup, "护眼提醒.vbs")
        try:
            if os.path.exists(legacy):        # 旧版本留下的启动脚本
                os.remove(legacy)
        except Exception:
            pass
        key = None
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                 winreg.KEY_SET_VALUE)
            if enable:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ,
                                  self.autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
            return True
        except Exception:
            return False
        finally:
            if key is not None:
                key.Close()

    # -- 关闭 ---------------------------------------------------------

    def _snapshot(self):
        cfg = dict(self.cfg)
        try:
            cfg["pos_x"] = self.root.winfo_x()
            cfg["pos_y"] = self.root.winfo_y()
        except Exception:
            pass
        return cfg

    def on_close(self):
        if self.tray:                      # 有托盘：关闭只隐藏，继续计时
            self.hide_to_tray()
            return
        self.quit_app()


# ---------------------------------------------------------------- 入口


def message_box(text, title=APP_NAME):
    try:
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)
    except Exception:
        print(text)


def main():
    global S, FAMILY, CONFIG_PATH, STATS_PATH
    args = sys.argv[1:]
    S = setup_dpi()

    selftest = "--selftest" in args
    if selftest:                       # 自检用临时配置，绝不碰真实 config/stats
        import tempfile
        d = tempfile.mkdtemp(prefix="eyeguard-selftest-")
        CONFIG_PATH = os.path.join(d, "config.json")
        STATS_PATH = os.path.join(d, "stats.json")

    if not selftest and not single_instance():
        if not show_existing_instance():
            message_box("护眼提醒已经在运行啦，点右下角托盘图标就能打开。")
        return

    root = tk.Tk()
    FAMILY = pick_family(root)
    EyeGuard(root, demo=("--demo" in args), rest_now=("--rest" in args),
             force_top=("--top" in args), settings_demo=("--settings" in args),
             selftest=selftest, tray_only=("--tray" in args))
    root.mainloop()


if __name__ == "__main__":
    main()
