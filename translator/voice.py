"""Push-to-talk Vietnamese dictation: microphone capture and tinyasr (CPU, offline)."""

import ctypes
import gzip
import json
import shutil
import sys
import urllib.request
from pathlib import Path

import numpy as np

from .audio import RATE, Resampler

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "vendor" / "tinyasr" / "tinyasr.dll"
MODEL_DIR = ROOT / "models" / "tinyasr"
# The commit the DLL was built from: model files must match the library that reads them.
SOURCE = "https://raw.githubusercontent.com/dkaraush/tinyasr/c2e03f26442ab2e4b9e14c3919a85eede2f86d84/models/"
FILES = ("vi.tzf", "silero_vad.onnx")
MIN_SECONDS = 0.3  # a shorter press is a mistake, not a sentence


def ensure_models():
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        target = MODEL_DIR / name
        if target.exists():
            continue
        partial = target.with_name(name + ".part")
        with urllib.request.urlopen(SOURCE + name + ".gz", timeout=60) as response, \
                gzip.GzipFile(fileobj=response) as packed, open(partial, "wb") as file:
            shutil.copyfileobj(packed, file)
        partial.replace(target)  # an interrupted download never looks complete


class Recognizer:
    """Loads once; `transcribe` takes 16 kHz mono float32. Use from one thread at a time."""

    def __init__(self):
        ensure_models()
        library = ctypes.CDLL(str(LIBRARY))
        pointer, text, size = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t
        signatures = {
            "tinyasr_load_file": (pointer, [text, text, text, size]),
            "tinyasr_file_new": (pointer, [pointer, text, ctypes.c_uint32, text, size]),
            "tinyasr_file_push": (None, [pointer, pointer, size]),
            "tinyasr_file_finish": (None, [pointer]),
            "tinyasr_file_next": (text, [pointer]),
            "tinyasr_file_free": (None, [pointer]),
        }
        for name, (result, arguments) in signatures.items():
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments
        self.library = library
        error = ctypes.create_string_buffer(512)
        self.models = library.tinyasr_load_file(*(str(MODEL_DIR / name).encode() for name in FILES),
                                                error, len(error))
        if not self.models:
            raise RuntimeError("tinyasr: " + error.value.decode("utf-8", "replace"))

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
    sys.stdout.write("tinyasr OK\n")
