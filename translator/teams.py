"""Japanese text from the live captions of a Microsoft Teams meeting window (UI Automation).

Teams recognizes the speech and names the speaker; nothing is captured from the sound card.
The captions panel must be open, with the spoken language set to Japanese.
"""

import re
import threading
import time

PANEL_NAMES = ("Live Captions", "Live captions", "ライブ キャプション", "Phụ đề trực tiếp")
ENTRY_CLASS = "ChatMessageCompact__body"
JAPANESE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
POLL_S = 0.3
STABLE_S = 1.0  # text unchanged this long is worth translating
GROWTH_CHARS = 30  # someone who never pauses is translated every this many characters


class CaptionTracker:
    """Decides when a caption entry, which Teams keeps rewriting, is ready to translate."""

    def __init__(self):
        self.entries: dict = {}  # key -> [text, changed_at, sent_text]
        self.primed = False

    def update(self, captions: list, now: float) -> list:
        """captions: (key, speaker, text) oldest first. Returns (key, line) to (re)translate."""
        ready = []
        for position, (key, speaker, text) in enumerate(captions):
            state = self.entries.get(key)
            if state is None:
                # What was already on screen before starting is not translated.
                state = self.entries[key] = [text, now, "" if self.primed else text]
            elif state[0] != text:
                state[0], state[1] = text, now
            sent = state[2]
            if text == sent or not JAPANESE.search(text):
                continue
            finished = position < len(captions) - 1 or text.endswith(("。", "？", "！", "?", "!"))
            if finished or now - state[1] >= STABLE_S or len(text) - len(sent) >= GROWTH_CHARS:
                state[2] = text
                ready.append((key, f"【{speaker}】{text}" if speaker else text))
        self.primed = True
        return ready


def find_panel():
    """The captions panel of an open meeting window, or None."""
    import uiautomation as auto

    def search(control, depth):
        for child in control.GetChildren():
            if child.ControlTypeName == "GroupControl" and child.Name in PANEL_NAMES:
                return child
            if depth < 30 and (found := search(child, depth + 1)):
                return found
        return None

    for window in auto.GetRootControl().GetChildren():
        if window.ClassName == "TeamsWebView" and (panel := search(window, 0)):
            return panel
    return None


def read_captions(panel) -> list:
    """(key, speaker, text) of the entries shown in the panel, oldest first."""
    captions = []

    def walk(control, depth):
        for child in control.GetChildren():
            if ENTRY_CLASS in child.ClassName:
                texts = [item.Name for item in child.GetChildren() if item.ControlTypeName == "TextControl"]
                if len(texts) >= 2:
                    key = tuple(child.GetRuntimeId())
                    captions.append((key, texts[0], "".join(texts[1:]).strip()))
            elif depth < 15:
                walk(child, depth + 1)

    walk(panel, 0)
    return captions


class TeamsCaptions:
    """Feeds `submit(key, line)` from the meeting window until closed."""

    name = "phụ đề Teams"

    def __init__(self, submit, status):
        self.submit = submit
        self.status = status
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        import uiautomation as auto

        with auto.UIAutomationInitializerInThread():
            tracker = CaptionTracker()
            panel, message = None, ""

            def report(text):
                nonlocal message
                if text != message:
                    message = text
                    self.status(text)

            while not self.stopping.wait(POLL_S):
                try:
                    if panel is None or not panel.Exists(0, 0):
                        panel = find_panel()
                    if panel is None:
                        report("Lỗi: không thấy phụ đề Teams. Trong cuộc họp, bấm Captions để bật.")
                        self.stopping.wait(1.5)
                        continue
                    captions = read_captions(panel)
                    if captions and not JAPANESE.search(captions[-1][2]):
                        report("Lỗi: phụ đề Teams không phải tiếng Nhật. Đổi Spoken language sang Japanese.")
                    else:
                        report("Đang đọc phụ đề Teams")
                    for key, line in tracker.update(captions, time.monotonic()):
                        self.submit(key, line)
                except Exception as error:  # the window can change or close while being read
                    panel = None
                    report(f"Lỗi đọc phụ đề Teams: {error}")

    def close(self):
        self.stopping.set()
        self.thread.join(timeout=5)
