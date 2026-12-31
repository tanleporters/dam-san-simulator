"""Threads that turn audio chunks into numbered Japanese lines and their translations.

Events put on `events`: ("source", n, japanese), ("draft", n, text), ("final", n, text),
("status", message).
"""

import json
import queue
import re
import threading
import time

from . import translate
from .audio import RATE, Segmenter

# Polite sentence endings, or punctuation. Recognition often omits "。" so endings matter.
SENTENCE_END = re.compile(
    r"([。？！?!]|(です|ます|ました|ません|でした|ください|でしょう|ましょう)[ねよか]?よ?ね?)$")
NEW_SENTENCE_GAP_S = 1.5
UNFINISHED_GAP_S = 4.0  # after "、" or "の" the sentence cannot be over, even across a longer pause
MAX_SENTENCE_CHARS = 150


def continues(previous: str, gap_s: float) -> bool:
    """Whether the next recognized fragment belongs to the same sentence as `previous`."""
    limit = UNFINISHED_GAP_S if previous.endswith(("、", "の")) else NEW_SENTENCE_GAP_S
    return gap_s < limit and len(previous) < MAX_SENTENCE_CHARS and not SENTENCE_END.search(previous)


class Pipeline:
    def __init__(self, audio_config: dict, asr, final_backend, draft_backend, history_lines: int,
                 events: queue.Queue, log_path=None):
        self.audio = queue.Queue()  # 16 kHz chunks; None ends the input
        self.events = events
        self.asr = asr
        self.history_lines = history_lines
        self.segmenter = Segmenter(audio_config["min_rms"], audio_config["silence_ms"],
                                   audio_config["max_segment_s"], audio_config["soft_segment_s"],
                                   audio_config["short_silence_ms"])
        self.lines: list = []  # [japanese, translation] per sentence, indexed by number - 1
        self.keys: dict = {}  # caller's key -> line number, for text submitted directly
        self.lock = threading.Lock()
        self.log = open(log_path, "a", encoding="utf-8") if log_path else None
        self.segments = queue.Queue()
        self.finals = queue.Queue()
        self.drafts = queue.Queue() if draft_backend else None
        self.requested: dict = {}  # number -> Japanese last sent, a grown sentence is queued again
        self.shown: dict = {}  # number -> length of the Japanese behind the translation shown
        # A streaming recognizer (it has `run`) finds the sentences itself; the other gets segments.
        workers = [(self._stream,)] if hasattr(asr, "run") else [(self._segment,), (self._recognize,)]
        workers += [(self._translate_final, final_backend)] * translate.PARALLEL
        if draft_backend:
            workers.append((self._translate_draft, draft_backend))
        self.threads = [threading.Thread(target=target, args=args, daemon=True)
                        for target, *args in workers]
        for thread in self.threads:
            thread.start()

    def submit(self, key, japanese: str, translate_now: bool = True):
        """Add or update a line whose text is already recognized; `translate_now=False` only shows it,
        for text that is still changing. Call before ending the input."""
        with self.lock:
            number = self.keys.get(key)
            if number is None:
                self.lines.append([japanese, ""])
                number = self.keys[key] = len(self.lines)
            changed = self.lines[number - 1][0] != japanese or not self.lines[number - 1][1]
            self.lines[number - 1][0] = japanese
        if changed:
            self.events.put(("source", number, japanese))
        if not translate_now:
            return
        self.finals.put(number)
        if self.drafts:
            self.drafts.put(number)

    def join(self):
        """Wait until everything queued before the None chunk has been processed."""
        for thread in self.threads:
            thread.join()
        if self.log:
            self.log.close()

    def _stream(self):
        try:
            self.asr.run(self.audio, self.submit, lambda message: self.events.put(("status", message)))
        except Exception as error:
            self.events.put(("status", f"Lỗi nhận dạng: {error}"))
        finally:
            self._end_translation()

    def _end_translation(self):
        for _ in range(translate.PARALLEL):
            self.finals.put(None)
        if self.drafts:
            self.drafts.put(None)

    def _segment(self):
        previous_end = 0.0

        def emit(segment):
            nonlocal previous_end
            end = time.monotonic() - self.segmenter.held_s()
            gap = end - len(segment) / RATE - previous_end
            previous_end = end
            self.segments.put((segment, gap))

        while True:
            try:
                chunk = self.audio.get(timeout=0.8)
            except queue.Empty:
                finished = self.segmenter.flush()  # loopback sends nothing during silence
            else:
                if chunk is None:
                    break
                finished = self.segmenter.feed(chunk)
            for segment in finished:
                emit(segment)
        for segment in self.segmenter.flush():
            emit(segment)
        self.segments.put(None)

    def _recognize(self):
        pause = 0.0  # accumulated across segments that yielded no text
        while (item := self.segments.get()) is not None:
            segment, gap = item
            pause = max(pause, gap)
            try:
                started = time.monotonic()
                japanese = self.asr(segment)
            except Exception as error:
                self.events.put(("status", f"Lỗi nhận dạng: {error}"))
                continue
            if not japanese:
                continue
            with self.lock:
                if self.lines and continues(self.lines[-1][0], pause):
                    self.lines[-1][0] += japanese
                else:
                    self.lines.append([japanese, ""])
                number = len(self.lines)
                japanese = self.lines[-1][0]
            pause = 0.0
            self.events.put(("source", number, japanese))
            behind = self.segments.qsize()
            self.events.put(("status", f"ASR {time.monotonic() - started:.1f}s"
                             + (f", còn {behind} đoạn chờ" if behind else "")))
            self.finals.put(number)
            if self.drafts:
                self.drafts.put(number)
        self._end_translation()

    def _request(self, number: int) -> str:
        with self.lock:
            first = max(0, number - 1 - self.history_lines)
            history = [(i + 1, ja, translated or "(chưa dịch)")
                       for i, (ja, translated) in enumerate(self.lines[first:number - 1], first)]
            return translate.user_message(history, self.lines[number - 1][0])

    def _translate_draft(self, backend):
        while (number := self.drafts.get()) is not None:
            with self.lock:
                stale = bool(self.lines[number - 1][1])
            if stale or not self.drafts.empty():
                continue  # drafts are only worth showing for the newest line
            try:
                reply = backend(self._request(number), lambda _: None)
            except Exception as error:
                self.events.put(("status", f"Lỗi bản nháp: {error}"))
                continue
            text = translate.parse_reply(reply)[0]
            with self.lock:
                if not self.lines[number - 1][1]:
                    self.events.put(("draft", number, text))

    def _translate_final(self, backend):
        while (number := self.finals.get()) is not None:
            with self.lock:
                japanese, previous = self.lines[number - 1]
                if self.requested.get(number) == japanese:
                    continue
                self.requested[number] = japanese

            # Stream only new lines: replacing a shown translation piece by piece would flicker.
            def on_text(partial, number=number, length=len(japanese), stream=not previous):
                text = translate.visible_part(partial)
                if stream and text and not "REVISE".startswith(text[:6]):
                    with self.lock:
                        # A request for the longer sentence may already have answered.
                        if self.shown.get(number, 0) <= length:
                            self.shown[number] = length
                            self.lines[number - 1][1] = text
                            self.events.put(("final", number, text))

            started = time.monotonic()
            try:
                reply = backend(self._request(number), on_text)
            except Exception as error:
                self.events.put(("status", f"Lỗi dịch câu {number}: {error}"))
                if not previous:
                    # In the line itself: the status bar is overwritten by the next segment.
                    reason = " ".join(str(error).split())[:300]
                    self.events.put(("final", number, f"[không dịch được: {reason}]"))
                self._record(number, error=str(error))
                continue
            text, revisions = translate.parse_reply(reply)
            with self.lock:
                if self.shown.get(number, 0) > len(japanese):
                    continue  # outdated: the whole sentence is already translated
                self.shown[number] = len(japanese)
                self.lines[number - 1][1] = text
                self.events.put(("final", number, text))
                applied = [(n, t) for n, t in revisions if 0 < n < number]
                for n, revised in applied:
                    self.lines[n - 1][1] = revised
                    self.events.put(("final", n, f"{revised}  (đã sửa)"))
            self.events.put(("status", f"Dịch {time.monotonic() - started:.1f}s"))
            self._record(number, revisions=applied)

    def _record(self, number: int, **extra):
        if not self.log:
            return
        japanese, text = self.lines[number - 1]
        entry = {"n": number, "time": time.strftime("%H:%M:%S"), "ja": japanese, "text": text, **extra}
        with self.lock:
            self.log.write(json.dumps(entry, ensure_ascii=False) + "\n")
            self.log.flush()
