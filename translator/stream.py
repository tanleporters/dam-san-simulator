"""Streaming Japanese recognition with tinyasr: text appears while the speaker is still talking."""

import ctypes
import json
import queue
import re

import numpy as np

from . import tinyasr
from .audio import RATE

STEP = RATE // 10
PUNCTUATION = "。？！?!"
# A sentence, or the unfinished rest. The recognizer punctuates the end of what it has heard so far
# ("神戸市大学。") and takes it back when more arrives, so a mark splits only once text follows it.
SENTENCE = re.compile(rf".+?(?:[{PUNCTUATION}](?=.{{6}})|$)")
STABLE_S = 1.0  # the last sentence: unchanged this long, and punctuated, is worth translating
STALLED_S = 2.0  # ... or unchanged this long without punctuation
GROWTH_CHARS = 40  # someone who never pauses is translated every this many characters


def join(words: list) -> str:
    text = "".join(word["text"] for word in words).replace("\n", "")
    return re.sub(rf"(?<=[{PUNCTUATION}])\.+", "", text)


def split(text: str) -> list:
    return [part for part in SENTENCE.findall(text) if part.strip(PUNCTUATION + " .")]


class Transcript:
    """Turns recognizer events into lines: `feed` returns (key, text, translate) changes."""

    def __init__(self):
        self.paragraph = 0
        self.words: list = []  # the open, not yet committed words
        self.dropped = 0  # sentences of this paragraph that left the open words without a commit
        self.sentences: dict = {}  # index among the open words -> [text, changed_at, sent_text]

    def feed(self, events: list, now: float) -> list:
        """now: seconds of audio fed so far."""
        changes: list = []
        for event in events:
            if event["type"] == "commit":
                self._close(event["words"], now, changes)
            elif event["type"] == "partial":
                words = event["open"] + event["tail"]
                if words and self.words and words[0]["start"] > self.words[0]["start"] + 0.5:
                    self._drop(join(words), now, changes)
                self.words = words
        self._update(join(self.words), now, changes, final=False)
        return changes

    def _close(self, words: list, now: float, changes: list):
        self._update(join(words), now, changes, final=True)
        if self.sentences or self.dropped:
            self.paragraph += 1
        self.sentences, self.words, self.dropped = {}, [], 0

    def _drop(self, text: str, now: float, changes: list):
        """The library sometimes removes finished sentences after a pause without committing them.
        `text` is what is left open: finish the sentences that came before it."""
        parts = split(join(self.words))
        gone = next((i for i, part in enumerate(parts) if text.startswith(part[:4])), len(parts))
        if not gone or parts[gone - 1][-1] not in PUNCTUATION:
            return
        self._update("".join(parts[:gone]), now, changes, final=True)
        self.sentences = {index - gone: state for index, state in self.sentences.items() if index >= gone}
        self.dropped += gone

    def _update(self, text: str, now: float, changes: list, final: bool):
        parts = split(text)
        for index, part in enumerate(parts):
            state = self.sentences.get(index)
            changed = state is None or state[0] != part
            if state is None:
                state = self.sentences[index] = [part, now, ""]
            elif changed:
                state[0], state[1] = part, now
            quiet = now - state[1]
            ready = part != state[2] and (
                final or len(part) - len(state[2]) >= GROWTH_CHARS
                # Followed by another sentence: translate once, later revisions wait for the commit.
                or (index < len(parts) - 1 and not state[2])
                or (quiet >= STABLE_S and part[-1] in PUNCTUATION) or quiet >= STALLED_S)
            if ready:
                state[2] = part
            if changed or ready:
                changes.append(((self.paragraph, self.dropped + index), part, ready))


class StreamingRecognizer:
    def __init__(self, terms: list):
        self.library, self.models = tinyasr.load("ja.tzf")
        self.set_terms(terms)

    def set_terms(self, terms: list):
        self.terms = "、".join(terms)

    def run(self, audio: queue.Queue, submit, status):
        """Recognize 16 kHz chunks from `audio` until None; `submit(key, text, translate)` per change."""
        error = ctypes.create_string_buffer(512)
        session = self.library.tinyasr_session_new(self.models, b"ja", None, 1, 0, error, len(error))
        if not session:
            status("Lỗi tinyasr: " + error.value.decode("utf-8", "replace"))
            while audio.get() is not None:
                pass
            return
        transcript, fed = Transcript(), 0

        def apply(reply):
            events = json.loads(reply) if reply else []
            for key, text, translate in transcript.feed(events, fed / RATE):
                submit(key, text, translate)

        try:
            if self.terms:
                self.library.tinyasr_session_set_context(session, self.terms.encode(), None, None, 0)
            ended = False
            while not ended:
                try:
                    chunks = [audio.get(timeout=0.2)]
                except queue.Empty:
                    # Loopback delivers nothing during silence, but the recognizer needs to hear it.
                    chunks = [np.zeros(RATE // 5, np.float32)]
                while chunks[-1] is not None and not audio.empty():
                    chunks.append(audio.get())
                if chunks[-1] is None:
                    ended = True
                    chunks.pop()
                if chunks:
                    samples = np.ascontiguousarray(np.concatenate(chunks), np.float32)
                    for start in range(0, len(samples), STEP):
                        piece = samples[start:start + STEP]
                        fed += len(piece)
                        apply(self.library.tinyasr_session_push(session, piece.ctypes.data, len(piece)))
                behind = sum(len(chunk) for chunk in list(audio.queue) if chunk is not None) / RATE
                if behind > 3:
                    status(f"Nhận dạng đang chậm {behind:.0f} giây")
            apply(self.library.tinyasr_session_finish(session))
        finally:
            self.library.tinyasr_session_free(session)
