"""WASAPI loopback capture, resampling to 16 kHz mono, and energy-based segmentation."""

from collections import deque

import numpy as np

RATE = 16000
FRAME = RATE * 30 // 1000  # 30 ms


class Resampler:
    """Stateful mono resampler to 16 kHz: windowed-sinc low-pass, then linear interpolation."""

    def __init__(self, source_rate: int):
        self.step = source_rate / RATE
        if source_rate > RATE:
            n = np.arange(-48, 49)
            cutoff = 0.45 * RATE / source_rate
            taps = 2 * cutoff * np.sinc(2 * cutoff * n) * np.hamming(len(n))
            self.taps = (taps / taps.sum()).astype(np.float32)
        else:
            self.taps = np.ones(1, np.float32)
        self.tail = np.zeros(len(self.taps) - 1, np.float32)
        self.buffer = np.zeros(0, np.float32)
        self.position = 0.0

    def __call__(self, samples: np.ndarray) -> np.ndarray:
        if len(samples) == 0:
            return samples
        joined = np.concatenate((self.tail, samples))
        self.tail = joined[len(joined) - len(self.tail):]
        self.buffer = np.concatenate((self.buffer, np.convolve(joined, self.taps, "valid")))
        count = max(0, int(np.ceil((len(self.buffer) - 1 - self.position) / self.step)))
        points = self.position + self.step * np.arange(count)
        output = np.interp(points, np.arange(len(self.buffer)), self.buffer).astype(np.float32)
        self.position += self.step * count
        consumed = min(int(self.position), len(self.buffer))
        self.buffer = self.buffer[consumed:]
        self.position -= consumed
        return output


class Segmenter:
    """Cuts a 16 kHz stream into utterances at silences; `feed` and `flush` return finished ones."""

    def __init__(self, min_rms: float, silence_ms: int, max_segment_s: float,
                 soft_segment_s: float, short_silence_ms: int):
        self.min_rms = min_rms
        self.silence_frames = max(1, silence_ms // 30)
        self.max_frames = int(max_segment_s * 1000 / 30)
        # Past the soft length, a breath-sized pause is enough to end the utterance.
        self.soft_frames = int(soft_segment_s * 1000 / 30)
        self.short_frames = max(1, short_silence_ms // 30)
        self.pending = np.zeros(0, np.float32)
        self.pre_roll: deque = deque(maxlen=10)
        self.noise = min_rms / 3
        self._reset()

    def _reset(self):
        self.frames: list = []
        self.levels: list = []
        self.voiced = 0
        self.quiet = 0

    def feed(self, samples: np.ndarray) -> list:
        self.pending = np.concatenate((self.pending, samples))
        finished = []
        offset = 0
        while offset + FRAME <= len(self.pending):
            frame = self.pending[offset:offset + FRAME]
            offset += FRAME
            level = float(np.sqrt(np.mean(frame * frame)))
            speech = level > max(self.min_rms, self.noise * 3)
            if not speech:
                self.noise = 0.95 * self.noise + 0.05 * level
            if not self.frames:
                if speech:
                    self.frames = list(self.pre_roll)
                    self.levels = [0.0] * len(self.frames)
                    self.pre_roll.clear()
                else:
                    self.pre_roll.append(frame)
                    continue
            self.frames.append(frame)
            self.levels.append(level)
            self.voiced += speech
            self.quiet = 0 if speech else self.quiet + 1
            needed = self.short_frames if len(self.frames) >= self.soft_frames else self.silence_frames
            if self.quiet >= needed:
                finished += self.flush()
            elif len(self.frames) >= self.max_frames:
                finished.append(self._split())
        self.pending = self.pending[offset:]
        return finished

    def _split(self) -> np.ndarray:
        """Cut a too-long utterance at its quietest frame in the last three seconds."""
        start = max(1, len(self.levels) - 100)
        cut = start + int(np.argmin(self.levels[start:]))
        head = np.concatenate(self.frames[:cut])
        self.frames, self.levels = self.frames[cut:], self.levels[cut:]
        self.voiced = sum(level > self.min_rms for level in self.levels)
        return head

    def held_s(self) -> float:
        """Seconds received but not yet returned: what follows a cut at the maximum length."""
        return (len(self.frames) * FRAME + len(self.pending)) / RATE

    def flush(self) -> list:
        """End the current utterance. Also call when loopback stops delivering data."""
        finished = [np.concatenate(self.frames)] if self.voiced >= 8 else []
        self._reset()
        return finished


def list_loopback_devices() -> list:
    import pyaudiowpatch as pyaudio

    with pyaudio.PyAudio() as pa:
        return [device["name"] for device in pa.get_loopback_device_info_generator()]


class Loopback:
    """Puts 16 kHz mono float32 chunks of what the chosen output device plays on `sink`."""

    def __init__(self, name: str, sink):
        import pyaudiowpatch as pyaudio

        self.pa = pyaudio.PyAudio()
        try:
            if name:
                matches = [d for d in self.pa.get_loopback_device_info_generator()
                           if name.lower() in d["name"].lower()]
                if not matches:
                    raise RuntimeError(f"Không tìm thấy thiết bị loopback chứa '{name}'")
                device = matches[0]
            else:
                device = self.pa.get_default_wasapi_loopback()
            channels = device["maxInputChannels"]
            rate = int(device["defaultSampleRate"])
            resample = Resampler(rate)

            def callback(data, frame_count, time_info, status):
                block = np.frombuffer(data, np.float32).reshape(-1, channels).mean(axis=1)
                sink.put(resample(block.astype(np.float32)))
                return None, pyaudio.paContinue

            self.name = device["name"]
            self.stream = self.pa.open(
                format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                input_device_index=device["index"], frames_per_buffer=rate // 20,
                stream_callback=callback)
        except BaseException:
            self.pa.terminate()
            raise

    def close(self):
        self.stream.stop_stream()
        self.stream.close()
        self.pa.terminate()
