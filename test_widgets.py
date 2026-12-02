"""开发期自检：自绘控件与设置窗保存逻辑（跑完即可删）。"""
import importlib.machinery
import importlib.util
import os
import sys
import tkinter as tk

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader("eg", os.path.join(HERE, "eye_guard.pyw"))
spec = importlib.util.spec_from_loader("eg", loader)
eg = importlib.util.module_from_spec(spec)
loader.exec_module(eg)          # 非 __main__，不会启动界面

fails = []


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + ("  " + detail if detail else ""))
    if not cond:
        fails.append(name)


eg.S = 1.0
root = tk.Tk()
root.withdraw()

# --- Stepper
st = eg.Stepper(root, 20, 1, 180, 5)
check("stepper init", st.get() == 20, str(st.get()))
st._bump(5)
check("stepper +5", st.get() == 25, str(st.get()))
st._bump(-10)
check("stepper -10", st.get() == 15, str(st.get()))
st._bump(-999)
check("stepper clamp low", st.get() == 1, str(st.get()))
st._bump(999)
check("stepper clamp high", st.get() == 180, str(st.get()))
st.set(45)
check("stepper set", st.get() == 45, str(st.get()))

# --- CheckRow
toggled = []
cb = eg.CheckRow(root, "测试", True, on_toggle=toggled.append)
check("check init", cb.get() is True)
cb._on_click(None)
check("check toggle off", cb.get() is False and toggled == [False], str(toggled))
cb._on_click(None)
check("check toggle on", cb.get() is True and toggled == [False, True], str(toggled))
cb.set(False)
check("check set", cb.get() is False)

# --- SettingsDialog._save
class StubApp:
    def __init__(self):
        self.root = root
        self.cfg = dict(eg.DEFAULT_CONFIG, interval_min=20, rest_sec=20,
                        sound=True, topmost=False, autostart=False)
        self.applied = 0
        self.auto_calls = []

    def apply_config(self):
        self.applied += 1

    def set_autostart(self, enable):
        self.auto_calls.append(enable)
        return True


app = StubApp()
dlg = eg.SettingsDialog(app)
dlg.step_int.set(35)
dlg.step_rest.set(45)
dlg.cb_sound.set(False)
dlg.cb_top.set(True)
dlg.cb_auto.set(True)
dlg._save()
check("save interval", app.cfg["interval_min"] == 35, str(app.cfg["interval_min"]))
check("save rest", app.cfg["rest_sec"] == 45, str(app.cfg["rest_sec"]))
check("save sound", app.cfg["sound"] is False)
check("save topmost", app.cfg["topmost"] is True)
check("save autostart", app.cfg["autostart"] is True and app.auto_calls == [True],
      str(app.auto_calls))
check("save applies", app.applied == 1, str(app.applied))
check("dialog destroyed", not dlg.winfo_exists())

root.destroy()
print("\nRESULT:", "ALL PASS" if not fails else ("FAILED -> " + ", ".join(fails)))
sys.exit(0 if not fails else 1)
