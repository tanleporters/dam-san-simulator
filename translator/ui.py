"""Desktop window: controls, live subtitles, meeting profile editor."""

import ctypes
import json
import queue
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np

from . import translate
from .asr import Whisper, glossary_terms
from .audio import Loopback, list_loopback_devices
from .pipeline import Pipeline
from .reply import ReplyWindow
from .teams import TeamsCaptions

BG, PANEL, FIELD, FG, DIM = "#121212", "#1f1f1f", "#2c2c2c", "#f0f0f0", "#9a9a9a"
ACCENT, STOP, ERROR = "#2f7d4f", "#a33b3b", "#ff7b72"
TARGETS = {"Tiếng Việt": "vi", "English": "en"}
DEFAULT_DEVICE = "Mặc định của Windows"
TEAMS_SOURCE = "Phụ đề Teams (có tên người nói)"


class LevelSink:
    """Forwards audio chunks to the pipeline and remembers their loudness for the meter."""

    def __init__(self, target: queue.Queue):
        self.target = target
        self.level = 0.0

    def put(self, chunk: np.ndarray):
        if len(chunk):
            self.level = max(self.level, float(np.sqrt(np.mean(chunk * chunk))))
        self.target.put(chunk)


def claude_logged_in() -> bool:
    try:
        reply = subprocess.run(["claude", "auth", "status"], capture_output=True, encoding="utf-8",
                               timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return bool(json.loads(reply.stdout)["loggedIn"])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return False


class App:
    def __init__(self, root_dir: Path, config: dict):
        self.root_dir = root_dir
        self.config = config
        self.profile_path = root_dir / config["meeting"]["profile"]
        self.state_path = root_dir / "ui_state.json"
        state = self._load_state()

        self.asr = None
        self.pipeline = None
        self.lines: list = []  # the latest session's sentences, kept after stopping
        self.reply = None
        self.loopback = None
        self.sink = None
        self.backends: list = []
        self.events: queue.Queue = queue.Queue()
        self.calls: queue.Queue = queue.Queue()  # work handed from background threads to Tk
        self.session = 0
        self.busy = True  # loading, starting or stopping
        self.compact = False
        self.meter = 0.0

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
        self.root = tk.Tk()
        self.root.title("Dam-san simulator")
        self.root.configure(bg=BG)
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        width, height = int(screen_w * 0.62), int(screen_h * 0.4)
        self.root.geometry(state.get("geometry")
                           or f"{width}x{height}+{(screen_w - width) // 2}+{screen_h - height - 90}")
        self.root.minsize(560, 220)

        target = state.get("target", config["translate"]["target"])
        self.target = tk.StringVar(value=next((k for k, v in TARGETS.items() if v == target), "Tiếng Việt"))
        self.device = tk.StringVar(value=state.get("device") or config["audio"]["device"] or DEFAULT_DEVICE)
        self.font_size = state.get("font_size", 15)
        self.opacity = tk.DoubleVar(value=state.get("opacity", 0.95))
        self.show_source = tk.BooleanVar(value=state.get("show_source", True))
        self.topmost = tk.BooleanVar(value=state.get("topmost", True))
        self.draft = tk.BooleanVar(value=state.get("fast_draft", bool(config["translate"]["draft_model"])))

        self._style()
        self._build()
        self._apply_view()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        for keys, action in (("<F2>", self._open_reply), ("<F5>", self.toggle), ("<F8>", self._toggle_source), ("<F9>", self._toggle_compact),
                             ("<Control-equal>", lambda: self._zoom(1)), ("<Control-plus>", lambda: self._zoom(1)),
                             ("<Control-minus>", lambda: self._zoom(-1))):
            self.root.bind(keys, lambda _event, run=action: run())
        self._set_status("Đang nạp Whisper… (lần đầu có thể mất vài phút)")
        self._hint()
        self.background(self._load_asr, self._asr_loaded)
        self.root.after(50, self._poll)

    # ---- layout

    def _style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=PANEL, foreground=FG, fieldbackground=FIELD, font=("Segoe UI", 10))
        style.configure("TButton", background=FIELD, borderwidth=0, padding=(10, 5))
        style.map("TButton", background=[("active", "#3d3d3d"), ("disabled", PANEL)],
                  foreground=[("disabled", "#666666")])
        for name, color in (("Start.TButton", ACCENT), ("Stop.TButton", STOP)):
            style.configure(name, background=color, font=("Segoe UI", 10, "bold"), padding=(18, 5))
            style.map(name, background=[("disabled", FIELD), ("active", color)])
        style.configure("TCheckbutton", background=PANEL)
        style.map("TCheckbutton", background=[("active", PANEL)])
        style.configure("TCombobox", arrowcolor=FG, borderwidth=0, bordercolor=FIELD, lightcolor=FIELD,
                        darkcolor=FIELD, background=FIELD)
        style.configure("Vertical.TScrollbar", background=FIELD, troughcolor=BG, bordercolor=BG,
                        lightcolor=FIELD, darkcolor=FIELD, arrowcolor=DIM)
        style.configure("Horizontal.TScale", background=DIM, troughcolor=FIELD, bordercolor=PANEL,
                        lightcolor=DIM, darkcolor=DIM)
        style.configure("Level.Horizontal.TProgressbar", bordercolor=FIELD, lightcolor=ACCENT,
                        darkcolor=ACCENT)
        style.map("TCombobox", fieldbackground=[("readonly", FIELD), ("disabled", PANEL)],
                  foreground=[("disabled", "#666666")], selectbackground=[("readonly", FIELD)],
                  selectforeground=[("readonly", FG)])
        style.configure("Level.Horizontal.TProgressbar", background=ACCENT, troughcolor=FIELD, borderwidth=0)

    def _build(self):
        self.toolbar = tk.Frame(self.root, bg=PANEL)
        first = tk.Frame(self.toolbar, bg=PANEL)
        second = tk.Frame(self.toolbar, bg=PANEL)
        first.pack(fill="x", padx=8, pady=(8, 4))
        second.pack(fill="x", padx=8, pady=(0, 8))

        self.start_button = ttk.Button(first, text="▶  Bắt đầu (F5)", style="Start.TButton",
                                       command=self.toggle, state="disabled", width=17)
        self.start_button.pack(side="left")
        ttk.Button(first, text="Trả lời… (F2)", command=self._open_reply).pack(side="left", padx=(6, 0))
        ttk.Label(first, text="Dịch sang").pack(side="left", padx=(14, 4))
        self.target_box = ttk.Combobox(first, textvariable=self.target, values=list(TARGETS),
                                       state="readonly", width=11)
        self.target_box.pack(side="left")
        ttk.Label(first, text="Nguồn").pack(side="left", padx=(14, 4))
        self.device_box = ttk.Combobox(first, textvariable=self.device, state="readonly", width=30,
                                       postcommand=self._refresh_devices)
        self.device_box.pack(side="left", fill="x", expand=True)

        self.profile_button = ttk.Button(second, text="Hồ sơ họp…", command=self._edit_profile)
        self.profile_button.pack(side="left")
        ttk.Button(second, text="Lưu biên bản…", command=self._export).pack(side="left", padx=4)
        ttk.Button(second, text="Xóa màn hình", command=self._clear).pack(side="left")
        if self.config["translate"]["backend"] == "cli":
            ttk.Button(second, text="Đăng nhập Claude", command=self._login).pack(side="left", padx=4)
        ttk.Button(second, text="A−", width=3, command=lambda: self._zoom(-1)).pack(side="left", padx=(10, 2))
        ttk.Button(second, text="A+", width=3, command=lambda: self._zoom(1)).pack(side="left")
        ttk.Checkbutton(second, text="Tiếng Nhật", variable=self.show_source,
                        command=self._apply_view).pack(side="left", padx=(12, 0))
        self.draft_check = ttk.Checkbutton(second, text="Bản nháp nhanh", variable=self.draft)
        self.draft_check.pack(side="left", padx=(10, 0))
        ttk.Checkbutton(second, text="Luôn ở trên", variable=self.topmost,
                        command=self._apply_view).pack(side="left", padx=(10, 0))
        ttk.Label(second, text="Độ mờ").pack(side="left", padx=(12, 4))
        ttk.Scale(second, from_=0.4, to=1.0, variable=self.opacity, length=80,
                  command=lambda _: self._apply_view()).pack(side="left")
        self.toolbar.pack(side="top", fill="x")

        footer = tk.Frame(self.root, bg=PANEL)
        footer.pack(side="bottom", fill="x")
        self.level = ttk.Progressbar(footer, style="Level.Horizontal.TProgressbar", length=110, maximum=100)
        self.level.pack(side="right", padx=8, pady=4)
        tk.Label(footer, text="Âm thanh", bg=PANEL, fg=DIM, font=("Segoe UI", 9)).pack(side="right")
        ttk.Button(footer, text="Gọn (F9)", command=self._toggle_compact).pack(side="right", padx=8)
        self.status = tk.Label(footer, anchor="w", bg=PANEL, fg=DIM, font=("Segoe UI", 9))
        self.status.pack(side="left", fill="x", expand=True, padx=8)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(body)
        scrollbar.pack(side="right", fill="y")
        self.text = tk.Text(body, bg=BG, fg=FG, wrap="word", borderwidth=0, highlightthickness=0,
                            padx=16, pady=10, state="disabled", yscrollcommand=scrollbar.set,
                            selectbackground="#3a5a80")
        self.text.pack(fill="both", expand=True)
        scrollbar.config(command=self.text.yview)

    def _apply_view(self):
        self.root.attributes("-topmost", self.topmost.get())
        self.root.attributes("-alpha", self.opacity.get())
        size = self.font_size
        self.text.tag_configure("source", foreground=DIM, font=("Yu Gothic UI", max(9, size - 4)),
                                elide=not self.show_source.get(), spacing1=8)
        self.text.tag_configure("draft", foreground="#b5b5b5", font=("Segoe UI", size, "italic"))
        self.text.tag_configure("final", foreground=FG, font=("Segoe UI", size))
        self.text.tag_configure("hint", foreground=DIM, font=("Segoe UI", 11), spacing3=4)

    def _zoom(self, step: int):
        self.font_size = min(32, max(10, self.font_size + step))
        self._apply_view()
        self.text.see("end")

    def _toggle_source(self):
        self.show_source.set(not self.show_source.get())
        self._apply_view()

    def _toggle_compact(self):
        self.compact = not self.compact
        if self.compact:
            self.toolbar.pack_forget()
        else:
            self.toolbar.pack(side="top", fill="x", before=self.root.pack_slaves()[0])

    def _set_status(self, message: str, error: bool = False):
        self.status.config(text=message, fg=ERROR if error else DIM)

    def _hint(self):
        self._write(
            "Cách dùng\n"
            "1. Bấm “Hồ sơ họp…” để nhập chủ đề, người tham dự và thuật ngữ (dịch chính xác hơn).\n"
            "2. Chọn ngôn ngữ và thiết bị đang phát tiếng cuộc họp.\n"
            "3. Bấm “Bắt đầu”. Thanh “Âm thanh” phải nhảy khi người khác nói.\n"
            "Phím tắt: F5 bắt đầu/dừng · F8 ẩn chữ Nhật · F9 thu gọn · Ctrl +/− cỡ chữ\n", "hint")

    def _write(self, content: str, tag: str):
        self.text.config(state="normal")
        self.text.insert("end", content, tag)
        self.text.config(state="disabled")

    # ---- background work

    def profile(self) -> str:
        return self.profile_path.read_text(encoding="utf-8") if self.profile_path.is_file() else ""

    def conversation(self) -> list:
        return [(japanese, translated) for japanese, translated in self.lines if translated]

    def _open_reply(self):
        if self.reply is None:
            self.reply = ReplyWindow(self)
        self.reply.show_window()

    def background(self, work, done):
        def run():
            try:
                result, error = work(), None
            except Exception as failure:
                result, error = None, failure
            self.calls.put(lambda: done(result, error))

        threading.Thread(target=run, daemon=True).start()

    def _load_asr(self):
        settings = self.config["asr"]
        return Whisper(self.root_dir / settings["model_dir"], settings["device"], [])

    def _asr_loaded(self, asr, error):
        if error:
            self._set_status(f"Không nạp được Whisper: {error}", error=True)
            return
        self.asr = asr
        self._set_idle("Sẵn sàng. Bấm Bắt đầu.")

    def _set_idle(self, message: str, error: bool = False):
        self.busy = False
        self.start_button.config(text="▶  Bắt đầu (F5)", style="Start.TButton", state="normal")
        for widget in (self.target_box, self.device_box):
            widget.config(state="readonly")
        for widget in (self.draft_check, self.profile_button):
            widget.state(["!disabled"])
        self._set_status(message, error)

    # ---- session

    def toggle(self):
        if self.busy:
            return
        if self.pipeline:
            self.stop()
        else:
            self.start()

    def start(self):
        self.busy = True
        self.start_button.config(state="disabled")
        for widget in (self.target_box, self.device_box):
            widget.config(state="disabled")
        for widget in (self.draft_check, self.profile_button):
            widget.state(["disabled"])
        self._set_status("Đang khởi động…")
        # Read every Tk variable here: the worker thread must not touch Tk.
        target = TARGETS[self.target.get()]
        draft = self.draft.get()
        self.background(lambda: self._make_backends(target, draft), self._started)

    def _make_backends(self, target: str, draft: bool) -> list:
        settings = self.config["translate"]
        if settings["backend"] == "cli" and not claude_logged_in():
            raise RuntimeError("Chưa đăng nhập Claude. Bấm “Đăng nhập Claude”, xong thì bấm Bắt đầu lại.")
        profile = self.profile()
        self.asr.set_terms(glossary_terms(profile))
        models = [(settings["final_model"], True)]
        if draft:
            models.append((settings["draft_model"] or "claude-haiku-5-5", False))
        backends = []
        try:
            for model, revise in models:
                backends.append(translate.make_backend(
                    settings["backend"], model, translate.system_prompt(target, profile, revise)))
        except BaseException:
            for backend in backends:
                backend.close()
            raise
        return backends

    def _started(self, backends, error):
        if error:
            self._set_idle(str(error), error=True)
            return
        self.backends = backends
        try:
            (self.root_dir / "logs").mkdir(exist_ok=True)
            self.session += 1
            self.events = queue.Queue()
            self.pipeline = Pipeline(
                self.config["audio"], self.asr, backends[0], backends[1] if len(backends) > 1 else None,
                self.config["translate"]["history_lines"], self.events,
                self.root_dir / "logs" / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl")
            device = self.device.get()
            if device == TEAMS_SOURCE:
                events = self.events
                self.loopback = TeamsCaptions(self.pipeline.submit,
                                              lambda message: events.put(("status", message)))
            else:
                self.sink = LevelSink(self.pipeline.audio)
                self.loopback = Loopback("" if device == DEFAULT_DEVICE else device, self.sink)
        except Exception as failure:
            self.busy = False
            self.stop(f"Không mở được nguồn: {failure}")
            return
        self.lines = self.pipeline.lines
        self.busy = False
        self.start_button.config(text="■  Dừng (F5)", style="Stop.TButton", state="normal")
        self._set_status(f"Đang nghe: {self.loopback.name}")

    def stop(self, failure: str = ""):
        self.busy = True
        self.start_button.config(state="disabled")
        self._set_status("Đang dừng, chờ dịch nốt các câu còn lại…")
        if self.loopback:
            self.loopback.close()
        self.loopback = self.sink = None
        pipeline, backends = self.pipeline, self.backends

        def finish():
            if pipeline:
                pipeline.audio.put(None)
                pipeline.join()
            for backend in backends:
                backend.close()

        def done(_result, error):
            self._drain()
            self.pipeline, self.backends = None, []
            message = failure or (f"Lỗi khi dừng: {error}" if error else "Đã dừng.")
            self._set_idle(message, error=bool(failure or error))

        self.background(finish, done)

    # ---- events

    def _drain(self):
        follow = self.text.yview()[1] > 0.999  # do not yank the view while the user scrolls back
        changed = False
        while not self.events.empty():
            event = self.events.get()
            if event[0] == "status":
                self._set_status(event[1], error=event[1].startswith("Lỗi"))
                continue
            kind, number, content = event
            mark = f"line{self.session}_{number}"
            source_mark = f"{mark}_source"
            changed = True
            self.text.config(state="normal")
            if kind == "source" and mark in self.text.mark_names():
                # The sentence grew: rewrite its Japanese row, keep the translation until redone.
                self.text.delete(source_mark, f"{source_mark} lineend")
                self.text.insert(source_mark, content, "source")
            elif kind == "source":
                if self.text.tag_ranges("hint"):
                    self.text.delete("hint.first", "hint.last")
                # Japanese row, then a translation row marked for later replacement.
                self.text.mark_set(source_mark, "end-1c")
                self.text.mark_gravity(source_mark, "left")
                self.text.insert("end", content + "\n", "source")
                self.text.mark_set(mark, "end-1c")
                self.text.mark_gravity(mark, "left")
                self.text.insert("end", "…\n", "draft")
            elif mark in self.text.mark_names():
                self.text.delete(mark, f"{mark} lineend")
                self.text.insert(mark, content, kind)
            self.text.config(state="disabled")
        if changed and follow:
            self.text.see("end")

    def _poll(self):
        while not self.calls.empty():
            self.calls.get()()
        self._drain()
        if self.sink:
            level, self.sink.level = self.sink.level, 0.0
        else:
            level = 0.0
        # Square root so that quiet speech is still visible; decay between audio blocks.
        self.meter = max(min(100.0, (level ** 0.5) * 200), self.meter * 0.7)
        self.level["value"] = self.meter
        self.root.after(50, self._poll)

    # ---- tools

    def _refresh_devices(self):
        try:
            self.device_box["values"] = [DEFAULT_DEVICE, TEAMS_SOURCE, *list_loopback_devices()]
        except Exception as error:
            self.device_box["values"] = [DEFAULT_DEVICE, TEAMS_SOURCE]
            self._set_status(f"Không liệt kê được thiết bị: {error}", error=True)

    def _edit_profile(self):
        path = self.profile_path
        source = path if path.is_file() else self.root_dir / "meeting.example.md"
        window = tk.Toplevel(self.root, bg=PANEL)
        window.title("Hồ sơ cuộc họp")
        window.geometry("720x520")
        window.transient(self.root)
        window.attributes("-topmost", True)
        ttk.Label(window, text="Thuật ngữ: mỗi dòng “- tiếng Nhật = cách dịch”. Áp dụng khi bấm Bắt đầu."
                  ).pack(anchor="w", padx=10, pady=8)
        buttons = tk.Frame(window, bg=PANEL)
        buttons.pack(side="bottom", fill="x", padx=10, pady=8)
        editor = tk.Text(window, bg=BG, fg=FG, insertbackground=FG, wrap="word", undo=True,
                         font=("Yu Gothic UI", 11), padx=10, pady=8, borderwidth=0)
        editor.pack(fill="both", expand=True, padx=10)
        editor.insert("1.0", source.read_text(encoding="utf-8") if source.is_file() else "")
        editor.edit_reset()

        def save():
            try:
                path.write_text(editor.get("1.0", "end-1c"), encoding="utf-8")
            except OSError as error:
                messagebox.showerror("Không lưu được", str(error), parent=window)
                return
            window.destroy()
            self._set_status("Đã lưu hồ sơ họp.")

        ttk.Button(buttons, text="Lưu", style="Start.TButton", command=save).pack(side="right")
        ttk.Button(buttons, text="Hủy", command=window.destroy).pack(side="right", padx=6)
        window.grab_set()
        editor.focus_set()

    def _export(self):
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=".txt", filetypes=[("Văn bản", "*.txt")],
            initialfile=f"bien-ban-{time.strftime('%Y%m%d-%H%M')}.txt")
        if not path:
            return
        try:
            # "1.0".."end" includes hidden Japanese rows.
            Path(path).write_text(self.text.get("1.0", "end-1c"), encoding="utf-8-sig")
        except OSError as error:
            messagebox.showerror("Không lưu được", str(error), parent=self.root)
            return
        self._set_status(f"Đã lưu: {path}")

    def _clear(self):
        if not messagebox.askyesno("Xóa màn hình", "Xóa phụ đề đang hiển thị? Log trong logs/ vẫn giữ.",
                                   parent=self.root):
            return
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.config(state="disabled")
        for mark in self.text.mark_names():
            if mark.startswith("line"):
                self.text.mark_unset(mark)

    def _login(self):
        try:
            subprocess.Popen(["claude", "auth", "login"],
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except OSError as error:
            self._set_status(f"Không chạy được claude: {error}", error=True)
            return
        self._set_status("Làm theo hướng dẫn trong cửa sổ đăng nhập, rồi bấm Bắt đầu.")

    # ---- lifetime

    def _load_state(self) -> dict:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def close(self):
        state = {
            "geometry": self.root.geometry(), "target": TARGETS[self.target.get()],
            "device": "" if self.device.get() == DEFAULT_DEVICE else self.device.get(),
            "font_size": self.font_size, "opacity": round(self.opacity.get(), 2),
            "show_source": self.show_source.get(), "topmost": self.topmost.get(), "fast_draft": self.draft.get(),
        }
        try:
            self.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass  # preferences only; closing must still release the audio device
        if self.loopback:
            self.loopback.close()
            self.loopback = None
        for backend in self.backends:
            backend.close()
        if self.reply:
            self.reply.close()
        self.root.destroy()

    def run(self):
        self.root.mainloop()
