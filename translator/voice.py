"""Push-to-talk Vietnamese dictation: microphone capture and tinyasr (CPU, offline)."""

import ctypes
import json
import sys

import numpy as np

from . import tinyasr
from .audio import RATE, Resampler

MIN_SECONDS = 0.3  # a shorter press is a mistake, not a sentence


class Recognizer:
    """Loads once; `transcribe` takes 16 kHz mono float32. Use from one thread at a time."""

    def __init__(self):
        self.library, self.models = tinyasr.load("vi.tzf")

    def transcribe(self, samples: np.ndarray) -> str:
        samples = np.ascontiguousarray(samples, np.float32)
        error = ctypes.create_string_buffer(512)
        file = self.library.tinyasr_file_new(self.models, b"vi", 0, error, len(error))
        if not file:
            raise RuntimeError("tinyasr: " + error.value.decode("utf-8", "replace"))
        try:
            pieces = []
            self.library.tinyasr_file_push(file, samples.ctypes.data, len(samples))
            self.library.tinyasr_file_finish(file)
            while (events := self.library.tinyasr_file_next(file)) is not None:
                pieces += [piece["text"].strip() for piece in json.loads(events)]
            return " ".join(piece for piece in pieces if piece)
        finally:
            self.library.tinyasr_file_free(file)


class Microphone:
    """Records the default Windows microphone from construction until `stop`."""

    def __init__(self):
        import pyaudiowpatch as pyaudio

        self.pa = pyaudio.PyAudio()
        try:
            api = self.pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            if api["defaultInputDevice"] < 0:
                raise RuntimeError("Windows không có micro mặc định.")
            device = self.pa.get_device_info_by_index(api["defaultInputDevice"])
            channels, rate = device["maxInputChannels"], int(device["defaultSampleRate"])
            resample = Resampler(rate)
            self.chunks: list = []

            def callback(data, frame_count, time_info, status):
                samples = np.frombuffer(data, np.float32).reshape(-1, channels).mean(axis=1)
                self.chunks.append(resample(samples))
                return None, pyaudio.paContinue

            self.stream = self.pa.open(format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                                       input_device_index=device["index"],
                                       frames_per_buffer=rate // 20, stream_callback=callback)
        except BaseException:
            self.pa.terminate()
            raise

    def stop(self) -> np.ndarray:
        self.stream.stop_stream()
        self.stream.close()
        self.pa.terminate()
        return np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)


def long_enough(samples: np.ndarray) -> bool:
    return len(samples) >= MIN_SECONDS * RATE


if __name__ == "__main__":  # used by Setup: download the models and prove the library loads
    Recognizer()
    tinyasr.load("ja.tzf")
    sys.stdout.write("tinyasr OK\n")
