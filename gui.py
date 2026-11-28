#!/usr/bin/env python3
"""Minimal GUI for the CN VPN lab.

Run from a normal terminal, inside the project folder:  python3 gui.py
The buttons run the existing scripts. It asks for your sudo password once
(kept in memory only). Needs tkinter (Arch: tk, Debian/Ubuntu: python3-tk,
Fedora: python3-tkinter).
"""
import os
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

ROOT = os.path.dirname(os.path.abspath(__file__))

BLACK, DARK, GREY, LINE = "#0d0e0d", "#1b1d1b", "#2b2e2b", "#474b45"
TEXT, MUTED, DIM = "#d6d8cf", "#868b80", "#575b53"
MOSS, MOSS_DK, RUST = "#8a9a5b", "#4f5e33", "#b0613f"

NODES = {"ha": ("Host A", "10.1.0.10"), "gwa": ("GW-A", ""), "rinet": ("Internet", ""),
         "gwb": ("GW-B", ""), "hb": ("Host B", "10.2.0.10"), "ra": ("RA client", "")}
ROW = ["ha", "gwa", "rinet", "gwb", "hb"]

PROBE = r'''
echo "NS $(ip netns list | awk '{print $1}' | tr '\n' ' ')"
for n in gwa gwb ra; do ip netns exec $n ip link show wg0 >/dev/null 2>&1 && echo "WG $n"; done
p() { echo "PING $1 $(ip netns exec $2 ping -c1 -W1 10.2.0.10 2>/dev/null | grep -o 'time=[0-9.]*' | cut -d= -f2)"; }
p ab ha & p rab ra & wait
'''


def parse_probe(text):
    st = {"ok": False, "ns": set(), "wg": set(), "ping": {}}
    for line in text.splitlines():
        p = line.split()
        if line.startswith("NS "):
            st["ok"], st["ns"] = True, set(p[1:])
        elif line.startswith("WG ") and len(p) == 2:
            st["wg"].add(p[1])
        elif line.startswith("PING ") and len(p) >= 2:
            st["ping"][p[1]] = float(p[2]) if len(p) > 2 else None
    return st


class Root:
    """Runs commands as root: directly, or through sudo."""

    def __init__(self, prefix, password):
        self.prefix, self.password = prefix, password

    def popen(self, argv):
        p = subprocess.Popen(self.prefix + argv, cwd=ROOT, text=True, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            if self.password is not None:
                p.stdin.write(self.password + "\n")
            p.stdin.close()
        except BrokenPipeError:
            pass
        p.stdin = None
        return p


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CN Project: VPN Lab")
        self.geometry("760x520")
        self.minsize(660, 460)
        self.configure(bg=DARK)
        self.q = queue.Queue()
        self.rc = None
        self.state = None
        self.busy = self.closing = False
        self.poke = threading.Event()
        self.look()
        self.build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(100, self.login)
        self.after(100, self.pump)

    def look(self):
        self.f = tkfont.nametofont("TkDefaultFont")
        self.f.configure(size=10)
        self.fixed = tkfont.nametofont("TkFixedFont")
        self.fixed.configure(size=10)
        self.small = self.f.copy()
        self.small.configure(size=9)
        self.bold = self.f.copy()
        self.bold.configure(weight="bold")
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=DARK, foreground=TEXT, bordercolor=LINE, lightcolor=DARK,
                    darkcolor=DARK, troughcolor=BLACK, focuscolor=DARK, focusthickness=0)
        s.configure("T.TButton", background=GREY, foreground=TEXT, bordercolor=GREY, lightcolor=GREY,
                    darkcolor=GREY, padding=(12, 6), relief="flat", width=0)
        s.map("T.TButton", background=[("disabled", DARK), ("pressed", MOSS_DK), ("active", MOSS_DK)],
              foreground=[("disabled", DIM)])

    def build(self):
        bar = tk.Frame(self, bg=DARK)
        bar.pack(fill="x", padx=10, pady=8)
        self.btn = {}
        for i, (key, text, cmd) in enumerate([
                ("build", "Build", ("./topo.sh", ["bash", "topo.sh"])),
                ("teardown", "Tear down", ("wg/down.sh; ./teardown.sh",
                                           ["bash", "-c", "bash wg/down.sh; bash ./teardown.sh"])),
                ("up", "VPN up", ("wg/up.sh", ["bash", "wg/up.sh"])),
                ("down", "VPN down", ("wg/down.sh", ["bash", "wg/down.sh"])),
                ("ping", "Ping A to B", ("ping Host A to Host B",
                                         ["ip", "netns", "exec", "ha", "ping", "-c", "3", "-W", "1", "10.2.0.10"]))]):
            if key in ("up", "ping"):
                tk.Frame(bar, bg=LINE, width=1).pack(side="left", fill="y", padx=8, pady=4)
            b = ttk.Button(bar, text=text, style="T.TButton", command=lambda c=cmd: self.run(*c))
            b.pack(side="left", padx=(0, 2))
            self.btn[key] = b
        tk.Frame(self, bg=LINE, height=1).pack(fill="x")
        self.canvas = tk.Canvas(self, bg=BLACK, highlightthickness=0, height=210)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda e: self.draw())
        tk.Frame(self, bg=LINE, height=1).pack(fill="x")
        self.out = tk.Text(self, wrap="word", bg=BLACK, fg=TEXT, font=self.fixed, relief="flat", bd=0,
                           padx=12, pady=8, highlightthickness=0, selectbackground=MOSS_DK,
                           state="disabled")
        self.out.pack(fill="both", expand=True)
        self.out.tag_configure("cmd", foreground=MOSS)
        self.out.tag_configure("err", foreground=RUST)

    def draw(self):
        c = self.canvas
        c.delete("all")
        W, H = c.winfo_width(), c.winfo_height()
        if W < 300:
            return
        st = self.state
        have = st["ns"] if st else set()
        wg = st["wg"] if st else set()
        nw, nh, margin = 100, 46, 20
        step = (W - 2 * margin - nw) / 4
        rowy, ray = 92, 176
        X = {k: int(margin + nw / 2 + i * step) for i, k in enumerate(ROW)}
        X["ra"] = X["rinet"]
        Y = {k: rowy for k in ROW}
        Y["ra"] = ray
        box = lambda k: (X[k] - nw // 2, Y[k] - nh // 2, X[k] + nw // 2, Y[k] + nh // 2)

        for a, b in zip(ROW, ROW[1:]):
            live = a in have and b in have
            kw = {"fill": "#5f6459" if live else "#34372f", "dash": None if live else (3, 3)}
            c.create_line(box(a)[2], rowy, box(b)[0], rowy, **kw)
        kw = {"fill": "#5f6459" if "ra" in have else "#34372f", "dash": None if "ra" in have else (3, 3)}
        c.create_line(X["rinet"], box("rinet")[3], X["rinet"], box("ra")[1], **kw)

        for k, (name, sub) in NODES.items():
            x0, y0, x1, y1 = box(k)
            here = k in have
            c.create_rectangle(x0, y0, x1, y1, fill=DARK if here else BLACK,
                               outline="#6b705f" if here else "#34372f", dash=None if here else (3, 3))
            c.create_text((x0 + x1) // 2, y0 + (14 if sub else 23), text=name, font=self.bold,
                          fill=TEXT if here else MUTED)
            if sub:
                c.create_text((x0 + x1) // 2, y0 + 33, text=sub, font=self.small, fill=MUTED)

        top, y1 = box("gwa")[1], rowy - nh // 2 - 26
        if "gwa" in wg and "gwb" in wg:
            c.create_line(X["gwa"], top, X["gwa"], y1, X["gwb"], y1, X["gwb"], top, fill=MOSS, width=2)
            c.create_text(X["rinet"], y1 - 4, text="VPN tunnel", anchor="s", fill=MOSS, font=self.small)
        if "ra" in wg and "gwa" in wg:
            c.create_line(box("ra")[0], ray, X["gwa"], ray, X["gwa"], box("gwa")[3], fill=MOSS, width=2)

        if len(have & set(NODES)) == len(NODES) and st["ping"]:
            for i, (text, key) in enumerate((("Host A to Host B", "ab"), ("RA to Host B", "rab"))):
                v = st["ping"].get(key)
                y = H - 52 + i * 20
                c.create_text(16, y, anchor="nw", text=text, fill=TEXT, font=self.small)
                c.create_text(130, y, anchor="nw", font=self.small, fill=RUST if v is None else MOSS,
                              text="unreachable" if v is None else f"{v:.1f} ms")

    def refresh_buttons(self):
        st = self.state
        for key, b in self.btn.items():
            on = not self.busy and self.rc is not None
            if on and st:
                have = st["ns"] & set(NODES)
                built, wg = len(have) == len(NODES), st["wg"]
                on = {"build": not built, "teardown": bool(have), "up": built and len(wg) < 3,
                      "down": bool(wg), "ping": built}[key]
            b.configure(state="normal" if on else "disabled")

    def pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "log":
                    self.log(m[1], m[2])
                elif m[0] == "state":
                    self.state = m[1] if m[1] and m[1]["ok"] else None
                    self.draw()
                    self.refresh_buttons()
                elif m[0] == "done":
                    self.busy = False
                    self.refresh_buttons()
                    self.poke.set()
        except queue.Empty:
            pass
        if not self.closing:
            self.after(100, self.pump)

    def log(self, text, tag=None):
        self.out.configure(state="normal")
        self.out.insert("end", text, tag or "")
        self.out.see("end")
        self.out.configure(state="disabled")

    def run(self, title, argv):
        if self.busy or not self.rc:
            return
        self.busy = True
        self.refresh_buttons()
        self.log("$ " + title + "\n", "cmd")
        threading.Thread(target=self.worker, args=(argv,), daemon=True).start()

    def worker(self, argv):
        rc = 1
        try:
            p = self.rc.popen(argv)
            for line in p.stdout:
                self.q.put(("log", line, None))
            rc = p.wait()
        except Exception as e:
            self.q.put(("log", f"{e}\n", "err"))
        if rc:
            self.q.put(("log", f"exit {rc}\n", "err"))
        self.q.put(("done",))

    def ask_password(self, err):
        d = tk.Toplevel(self, bg=DARK)
        d.title("sudo")
        d.resizable(False, False)
        d.transient(self)
        got = []
        tk.Label(d, text="sudo password", bg=DARK, fg=TEXT).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(14, 6))
        e = tk.Entry(d, show="*", width=30, bg=BLACK, fg=TEXT, insertbackground=TEXT, relief="flat",
                     highlightthickness=1, highlightbackground=LINE, highlightcolor=MOSS)
        e.grid(row=1, column=0, columnspan=2, padx=16, sticky="ew", ipady=3)
        tk.Label(d, text=err, bg=DARK, fg=RUST, font=self.small).grid(row=2, column=0, columnspan=2, sticky="w", padx=16, pady=(4, 0))

        def ok(_=None):
            got.append(e.get())
            d.destroy()

        def cancel(_=None):
            d.destroy()

        ttk.Button(d, text="Cancel", style="T.TButton", command=cancel).grid(row=3, column=0, sticky="e", padx=(16, 2), pady=12)
        ttk.Button(d, text="OK", style="T.TButton", command=ok).grid(row=3, column=1, sticky="e", padx=(0, 16), pady=12)
        d.columnconfigure(0, weight=1)
        d.bind("<Return>", ok)
        d.bind("<Escape>", cancel)
        d.protocol("WM_DELETE_WINDOW", cancel)
        d.update_idletasks()
        d.geometry("+%d+%d" % (self.winfo_rootx() + (self.winfo_width() - d.winfo_reqwidth()) // 2,
                               self.winfo_rooty() + 100))
        d.wait_visibility()
        d.grab_set()
        e.focus_set()
        self.wait_window(d)
        return got[0] if got else None

    def login(self):
        if os.geteuid() == 0:
            self.rc = Root([], None)
        else:
            try:
                free = subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode == 0
            except FileNotFoundError:
                self.log("sudo was not found\n", "err")
                return
            if free:
                self.rc = Root(["sudo", "-n"], None)
            else:
                err = ""
                while True:
                    pw = self.ask_password(err)
                    if pw is None:
                        self.destroy()
                        return
                    r = subprocess.run(["sudo", "-S", "-p", "", "-v"], input=pw + "\n", text=True,
                                       capture_output=True)
                    if r.returncode == 0:
                        self.rc = Root(["sudo", "-S", "-p", ""], pw)
                        break
                    err = "not allowed to use sudo" if "sudoers" in r.stderr else "wrong password"
        self.refresh_buttons()
        threading.Thread(target=self.poll, daemon=True).start()

    def poll(self):
        while not self.closing:
            try:
                out, _ = self.rc.popen(["bash", "-c", PROBE]).communicate()
                self.q.put(("state", parse_probe(out)))
            except Exception:
                self.q.put(("state", None))
            self.poke.wait(3)
            self.poke.clear()

    def close(self):
        self.closing = True
        self.destroy()


if __name__ == "__main__":
    App().mainloop()