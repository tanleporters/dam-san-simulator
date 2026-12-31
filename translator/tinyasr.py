"""ctypes binding to vendor/tinyasr/tinyasr.dll and download of its model files."""

import ctypes
import gzip
import os
import shutil
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIBRARY = ROOT / "vendor" / "tinyasr" / "tinyasr.dll"
MODEL_DIR = ROOT / "models" / "tinyasr"
# The commit the DLL was built from: model files must match the library that reads them.
SOURCE = "https://raw.githubusercontent.com/dkaraush/tinyasr/c2e03f26442ab2e4b9e14c3919a85eede2f86d84/models/"
VAD = "silero_vad.onnx"


def ensure_model(name: str) -> Path:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    target = MODEL_DIR / name
    if not target.exists():
        partial = target.with_name(name + ".part")
        with urllib.request.urlopen(SOURCE + name + ".gz", timeout=60) as response, \
                gzip.GzipFile(fileobj=response) as packed, open(partial, "wb") as file:
            shutil.copyfileobj(packed, file)
        partial.replace(target)  # an interrupted download never looks complete
    return target


def load(language_model: str):
    """(library, models handle) for one `.tzf` file, using several CPU threads."""
    paths = [str(ensure_model(name)).encode() for name in (language_model, VAD)]
    library = ctypes.CDLL(str(LIBRARY))
    pointer, text, size, number = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint32
    signatures = {
        "tinyasr_load_file": (pointer, [text, text, text, size]),
        "tinyasr_set_threads": (None, [pointer, number]),
        "tinyasr_file_new": (pointer, [pointer, text, number, text, size]),
        "tinyasr_file_push": (None, [pointer, pointer, size]),
        "tinyasr_file_finish": (None, [pointer]),
        "tinyasr_file_next": (text, [pointer]),
        "tinyasr_file_free": (None, [pointer]),
        "tinyasr_session_new": (pointer, [pointer, text, pointer, number, ctypes.c_int, text, size]),
        "tinyasr_session_push": (text, [pointer, pointer, size]),
        "tinyasr_session_finish": (text, [pointer]),
        "tinyasr_session_set_context": (None, [pointer, text, text, text, ctypes.c_float]),
        "tinyasr_session_free": (None, [pointer]),
    }
    for name, (result, arguments) in signatures.items():
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    error = ctypes.create_string_buffer(512)
    models = library.tinyasr_load_file(*paths, error, len(error))
    if not models:
        raise RuntimeError("tinyasr: " + error.value.decode("utf-8", "replace"))
    library.tinyasr_set_threads(models, max(1, min(8, (os.cpu_count() or 2) // 2)))
    return library, models
