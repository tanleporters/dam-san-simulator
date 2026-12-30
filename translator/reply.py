"""Answering in the meeting for someone who does not read Japanese: phrases with readings."""

import json
import threading
import tkinter as tk
from tkinter import ttk

from . import speech, translate, voice

BG, PANEL, FG, DIM, READ = "#121212", "#1f1f1f", "#f0f0f0", "#9a9a9a", "#ffd479"
# Named after how deep one would bow; the first is the default. The Japanese itself stays serious.
STYLES = {
    "Gập 30° · Dân công sở ngoan hiền": "polite (desu/masu)",
    "Gật 5° · Anh em cây khế": "casual, between close colleagues",
    "Gập 90° · Khách là thượng đế": "business honorific (keigo) for a client",
    "Dogeza · Lỡ tay xóa database": "the deepest formal apology in keigo, fit for a serious mistake; "
                                    "apologize even if the request does not, but admit no facts it does not state",
}
SPEEDS = {"Chậm": 0.7, "Vừa": 0.85, "Bình thường": 1.0}
DEFAULT_OUTPUT = "Loa mặc định"
VOICES = {"Giọng nữ": "female", "Giọng nam": "male"}


def phrase(ja: str, romaji: str, viet: str, meaning: str) -> dict:
    return {"meaning": meaning, "parts": [{"ja": ja, "romaji": romaji, "viet": viet}]}


# Fixed phrases: no request needed, usable the moment they are wanted.
QUICK = {
    "Xin nói lại": phrase("もう一度お願いします。", "Mō ichido onegai shimasu.",
                          "mô i-chi-đô ô-nê-gai si-ma-xư", "Xin anh/chị nói lại một lần nữa."),
    "Nói chậm hơn": phrase("もう少しゆっくりお願いします。", "Mō sukoshi yukkuri onegai shimasu.",
                           "mô xư-cô-si iúc-cư-ri ô-nê-gai si-ma-xư", "Xin nói chậm hơn một chút."),
    "Xác nhận sau": phrase("確認して、後ほどご連絡します。", "Kakunin shite, nochihodo gorenraku shimasu.",
                           "ca-cư-nin si-tê, nô-chi-hô-đô gô-ren-ra-cư si-ma-xư",
                           "Tôi sẽ kiểm tra rồi liên lạc lại sau."),
    "Đã hiểu": phrase("承知しました。", "Shōchi shimashita.", "sô-ô-chi si-ma-si-ta", "Tôi đã hiểu."),
    "Xin chờ": phrase("少々お待ちください。", "Shōshō omachi kudasai.", "sô-ô-sô-ô ô-ma-chi cư-đa-xai",
                      "Xin chờ một chút."),
    "Cảm ơn": phrase("ありがとうございます。", "Arigatō gozaimasu.", "a-ri-ga-tô-ô gô-dai-ma-xư", "Xin cảm ơn."),
}


def system_prompt(profile: str) -> str:
    prompt = """You help a Vietnamese participant who cannot read or speak Japanese take part in a Japanese business meeting. They will read your Japanese aloud from a phonetic transcription.

Write Japanese that is natural and easy for a beginner to pronounce: short sentences, common words, no long compounds. Keep every fact, number and condition of the request; add nothing the user did not say.
Split each option into breath-sized parts. For each part give:
- "ja": Japanese as normally written
- "romaji": Hepburn romaji with macrons
- "viet": the pronunciation spelled for a Vietnamese reader with Vietnamese letters, syllables joined by hyphens (su = xư, shi = si, sa = xa, tsu = chư, long vowels written twice)
"meaning" is a faithful Vietnamese translation of the Japanese you wrote (not of the request), so the user can check it.

Reply with JSON only: {"options": [{"meaning": "...", "parts": [{"ja": "...", "romaji": "...", "viet": "..."}]}]}"""
    if profile:
        prompt += f"\n\n<meeting_profile>\n{profile}\n</meeting_profile>"
    return prompt


def request(kind: str, text: str, style: str, history: list) -> str:
    """kind: "say" turns `text` into Japanese; "suggest" proposes answers to the conversation."""
    lines = "\n".join(f"{ja} => {vi}" for ja, vi in history[-20:]) or "(none)"
    task = (f"Say this in Japanese (one option):\n{text}" if kind == "say" else
            "Propose 3 different short replies the user could give to the latest point of the conversation: "
            "for example agreeing, asking to confirm, asking for more time. Do not commit to facts you "
            "do not know." + (f"\nWhat the user has in mind: {text}" if text else ""))
    return f"CONVERSATION SO FAR:\n{lines}\n\nSTYLE: {STYLES[style]}\n\n{task}"


def parse(reply: str) -> list:
    """The options in a model reply; raises ValueError if it is not the requested JSON."""
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Claude không trả về đúng định dạng, hãy thử lại.")
    try:
        options = json.loads(reply[start:end + 1])["options"]
        return [{"meaning": str(option["meaning"]),
                 "parts": [{key: str(part[key]) for key in ("ja", "romaji", "viet")}
                           for part in option["parts"]]}
                for option in options]
    except (KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError(f"Claude không trả về đúng định dạng, hãy thử lại. ({error})") from error


class ReplyWindow:
    def __init__(self, app):
        """app: the main window; supplies root, config, profile(), conversation() and background()."""
        self.app = app
        self.backend = None
        self.lock = threading.Lock()
        self.microphone = None
        self.recognizer = None
        self.recognizer_lock = threading.Lock()
        self.window = window = tk.Toplevel(app.root, bg=PANEL)
        window.title("Dam-san simulator — Trả lời")
        window.geometry("760x620")
        window.attributes("-topmost", True)
        window.protocol("WM_DELETE_WINDOW", self.hide)
        window.bind("<KeyPress-F4>", lambda _event: self.start_talking())
        window.bind("<KeyRelease-F4>", lambda _event: self.stop_talking())

        self.input = tk.Text(window, height=3, bg=BG, fg=FG, insertbackground=FG, wrap="word",
                             borderwidth=0, padx=10, pady=8, font=("Segoe UI", 12))
        self.input.pack(fill="x", padx=10, pady=(10, 4))
        self.input.bind("<Control-Return>", lambda _event: (self.ask("say"), "break")[1])

        row = tk.Frame(window, bg=PANEL)
        row.pack(fill="x", padx=10)
        self.style = tk.StringVar(value=next(iter(STYLES)))
        ttk.Button(row, text="Tạo câu (Ctrl+Enter)", style="Start.TButton",
                   command=lambda: self.ask("say")).pack(side="left")
        ttk.Button(row, text="Gợi ý trả lời", command=lambda: self.ask("suggest")).pack(side="left", padx=6)
        ttk.Combobox(row, textvariable=self.style, values=list(STYLES), state="readonly",
                     width=34).pack(side="left")
        talk = ttk.Button(row, text="🎤 Giữ để nói (F4)")
        talk.pack(side="left", padx=6)
        talk.bind("<ButtonPress-1>", lambda _event: self.start_talking())
        talk.bind("<ButtonRelease-1>", lambda _event: self.stop_talking())

        quick = tk.Frame(window, bg=PANEL)
        quick.pack(fill="x", padx=10, pady=6)
        for label, ready in QUICK.items():
            ttk.Button(quick, text=label, command=lambda item=ready: self.show([item])).pack(side="left", padx=(0, 4))

        sound = tk.Frame(window, bg=PANEL)
        sound.pack(fill="x", padx=10)
        ttk.Label(sound, text="Nghe mẫu qua").pack(side="left")
        self.output = tk.StringVar(value=DEFAULT_OUTPUT)
        self.output_box = ttk.Combobox(sound, textvariable=self.output, state="readonly", width=34,
                                       postcommand=self._list_outputs)
        self.output_box.pack(side="left", padx=6)
        self.voice = tk.StringVar(value=next(iter(VOICES)))
        ttk.Combobox(sound, textvariable=self.voice, values=list(VOICES), state="readonly",
                     width=10).pack(side="left", padx=(0, 6))
        self.speed = tk.StringVar(value="Vừa")
        ttk.Combobox(sound, textvariable=self.speed, values=list(SPEEDS), state="readonly",
                     width=11).pack(side="left")

        self.status = tk.Label(window, anchor="w", bg=PANEL, fg=DIM, font=("Segoe UI", 9))
        self.status.pack(side="bottom", fill="x", padx=10, pady=4)
        self.result = tk.Text(window, bg=BG, fg=FG, wrap="word", borderwidth=0, padx=14, pady=10,
                              state="disabled", font=("Segoe UI", 11))
        self.result.pack(fill="both", expand=True, padx=10, pady=(8, 0))
        self.result.tag_configure("meaning", foreground=FG, spacing1=12, spacing3=6)
        self.result.tag_configure("viet", foreground=READ, font=("Segoe UI", 17, "bold"), spacing1=8)
        self.result.tag_configure("romaji", foreground="#c9c9c9", font=("Segoe UI", 12))
        self.result.tag_configure("ja", foreground=DIM, font=("Yu Gothic UI", 11))
        self.input.focus_set()

    def hide(self):
        self._release_microphone()
        self.window.withdraw()

    def start_talking(self):
        if self.microphone:  # key auto-repeat
            return
        try:
            self.microphone = voice.Microphone()
        except Exception as error:
            self._say_status(f"Không mở được micro: {error}", error=True)
            return
        self._say_status("Đang nghe bạn nói tiếng Việt… thả ra khi xong. Nhớ tắt mic Teams.")

    def _release_microphone(self):
        microphone, self.microphone = self.microphone, None
        return microphone.stop() if microphone else None

    def stop_talking(self):
        samples = self._release_microphone()
        if samples is None:
            return
        if not voice.long_enough(samples):
            self._say_status("Giữ nút trong lúc nói, thả ra khi nói xong.", error=True)
            return
        self._say_status("Đang nhận dạng… (lần đầu phải tải model khoảng 37 MB)")

        def work():
            with self.recognizer_lock:
                if self.recognizer is None:
                    self.recognizer = voice.Recognizer()
                return self.recognizer.transcribe(samples)

        def done(text, error):
            if error:
                self._say_status(f"Không nhận dạng được: {error}", error=True)
            elif not text:
                self._say_status("Không nghe thấy gì, kiểm tra micro mặc định của Windows.", error=True)
            else:
                self.input.delete("1.0", "end")
                self.input.insert("1.0", text)
                self.ask("say")

        self.app.background(work, done)

    def show_window(self):
        self.window.deiconify()
        self.window.lift()
        self.input.focus_set()

    def _say_status(self, message: str, error: bool = False):
        self.status.config(text=message, fg="#ff7b72" if error else DIM)

    def _list_outputs(self):
        try:
            self.output_box["values"] = [DEFAULT_OUTPUT, *speech.output_devices()]
        except Exception as error:
            self._say_status(f"Không liệt kê được thiết bị: {error}", error=True)

    def ask(self, kind: str):
        text = self.input.get("1.0", "end").strip()
        if kind == "say" and not text:
            self._say_status("Gõ ý bạn muốn nói vào ô trên trước.", error=True)
            return
        self._say_status("Đang soạn…")
        # Read Tk state here; the worker thread must not touch Tk.
        message = request(kind, text, self.style.get(), self.app.conversation())
        system = system_prompt(self.app.profile())

        def work():
            with self.lock:
                if self.backend is None or self.backend[0] != system:
                    self._close_backend()
                    settings = self.app.config["translate"]
                    self.backend = (system, translate.make_backend(
                        settings["backend"], settings["final_model"], system))
                return parse(self.backend[1](message, lambda _partial: None))

        def done(options, error):
            if error:
                self._say_status(str(error), error=True)
                return
            self.show(options)
            self._say_status("Kiểm tra dòng nghĩa trước khi đọc.")

        self.app.background(work, done)

    def show(self, options: list):
        text = self.result
        text.config(state="normal")
        text.delete("1.0", "end")
        for tag in text.tag_names():
            if tag.startswith("button"):
                text.tag_delete(tag)
        for number, option in enumerate(options):
            japanese = "".join(part["ja"] for part in option["parts"])
            text.insert("end", f"Nghĩa: {option['meaning']}\n", "meaning")
            listen = ttk.Button(text, text="🔊 Nghe mẫu", command=lambda ja=japanese: self.listen(ja))
            copy = ttk.Button(text, text="Sao chép tiếng Nhật", command=lambda ja=japanese: self.copy(ja))
            text.window_create("end", window=listen)
            text.window_create("end", window=copy, padx=6)
            text.insert("end", "\n")
            for part in option["parts"]:
                text.insert("end", part["viet"] + "\n", "viet")
                text.insert("end", part["romaji"] + "\n", "romaji")
                text.insert("end", part["ja"] + "\n", "ja")
            if number < len(options) - 1:
                text.insert("end", "─" * 30 + "\n", "ja")
        text.config(state="disabled")

    def copy(self, japanese: str):
        self.window.clipboard_clear()
        self.window.clipboard_append(japanese)
        self._say_status("Đã sao chép, dán vào chat Teams được.")

    def listen(self, japanese: str):
        output = "" if self.output.get() == DEFAULT_OUTPUT else self.output.get()
        rate, gender = SPEEDS[self.speed.get()], VOICES[self.voice.get()]
        self._say_status("Đang phát…")
        self.app.background(lambda: speech.play(speech.synthesize(japanese, rate, gender), output),
                            lambda _result, error: self._say_status(str(error) if error else "", bool(error)))

    def close(self):
        self._release_microphone()
        self._close_backend()

    def _close_backend(self):
        if self.backend:
            self.backend[1].close()
            self.backend = None
