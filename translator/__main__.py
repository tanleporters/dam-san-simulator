import argparse
import queue
import shutil
import subprocess
import sys
import time
import tomllib
import wave
from pathlib import Path

# Opening the window (no arguments) updates first, before any package is loaded and can be replaced.
if __name__ == "__main__" and len(sys.argv) == 1:
    from . import updater

    if updater.startup(Path(__file__).resolve().parent.parent):
        sys.exit()

import numpy as np

from . import translate
from .asr import glossary_terms, load_recognizer
from .audio import RATE, Resampler, list_loopback_devices
from .pipeline import Pipeline

ROOT = Path(__file__).resolve().parent.parent


def read_wav(path: str) -> np.ndarray:
    with wave.open(path, "rb") as file:
        if file.getsampwidth() != 2:
            sys.exit("Chỉ đọc WAV PCM 16-bit. Chuyển bằng: ffmpeg -i vào.mp4 -c:a pcm_s16le ra.wav")
        data = np.frombuffer(file.readframes(file.getnframes()), np.int16)
        mono = data.reshape(-1, file.getnchannels()).mean(axis=1) / 32768
        return Resampler(file.getframerate())(mono.astype(np.float32))


def print_events(events: queue.Queue):
    final = {}
    while not events.empty():
        event = events.get()
        if event[0] == "status":
            print(f"   [{event[1]}]")
        elif event[0] == "source":
            print(f"{event[1]}. {event[2]}")
        elif event[0] == "draft":
            print(f"   {event[1]} (nháp) {event[2]}")
        else:
            final[event[1]] = event[2]
    for number, text in final.items():
        print(f"{number} => {text}")


def check_translation(settings: dict) -> int:
    """Translate one sentence the way the app does, and print why if it cannot."""
    print(f"backend = {settings['backend']}, model = {settings['final_model']}")
    if settings["backend"] == "cli":
        claude = shutil.which("claude")
        print(f"claude: {claude or 'KHÔNG TÌM THẤY'}")
        if claude:
            for arguments in (["--version"], ["auth", "status"]):
                subprocess.run([claude, *arguments])
    try:
        backend = translate.make_backend(settings["backend"], settings["final_model"],
                                         translate.system_prompt(settings["target"], "", False))
        try:
            reply = backend(translate.user_message([], "お世話になっております。"), lambda _: None)
        finally:
            backend.close()
    except Exception as error:
        print(f"\nDỊCH LỖI: {error}")
        return 1
    print(f"\nDịch được: {reply}")
    return 0


def main():
    parser = argparse.ArgumentParser(prog="translator")
    parser.add_argument("--config", default=ROOT / "config.toml", type=Path)
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--check", action="store_true", help="dịch thử một câu, in lý do nếu lỗi")
    parser.add_argument("--wav", help="chạy trên file WAV, in kết quả ra console")
    parser.add_argument("--asr-only", action="store_true", help="chỉ nhận dạng, không gọi Claude")
    args = parser.parse_args()
    if sys.stdout:  # None under pythonw
        sys.stdout.reconfigure(encoding="utf-8")

    if args.list_devices:
        print("\n".join(list_loopback_devices()))
        return

    config = tomllib.loads(args.config.read_text(encoding="utf-8"))
    if args.check:
        sys.exit(check_translation(config["translate"]))
    if not args.wav:
        if args.asr_only:
            sys.exit("--asr-only cần --wav")
        from .ui import App

        App(ROOT, config).run()
        return

    profile_path = ROOT / config["meeting"]["profile"]
    profile = profile_path.read_text(encoding="utf-8") if profile_path.is_file() else ""
    samples = read_wav(args.wav)

    print("Đang nạp model nhận dạng (lần đầu có thể mất vài phút)...")
    asr = load_recognizer(ROOT, config["asr"], glossary_terms(profile))

    if args.asr_only:
        started = time.monotonic()
        if hasattr(asr, "run"):
            chunks, lines = queue.Queue(), {}
            chunks.put(samples)
            chunks.put(None)
            asr.run(chunks, lambda key, japanese, _translate: lines.__setitem__(key, japanese), print)
            text = "\n".join(lines.values())
        else:
            text = asr(samples)
        print(f"{len(samples) / RATE:.1f}s âm thanh, ASR {time.monotonic() - started:.2f}s\n{text}")
        return

    settings = config["translate"]
    backends = []
    try:
        backends.append(translate.make_backend(
            settings["backend"], settings["final_model"],
            translate.system_prompt(settings["target"], profile, revise=True)))
        if settings["draft_model"]:
            backends.append(translate.make_backend(
                settings["backend"], settings["draft_model"],
                translate.system_prompt(settings["target"], profile, revise=False)))
        events = queue.Queue()
        (ROOT / "logs").mkdir(exist_ok=True)
        pipeline = Pipeline(
            config["audio"], asr, backends[0], backends[1] if len(backends) > 1 else None,
            settings["history_lines"], events,
            ROOT / "logs" / f"{time.strftime('%Y%m%d-%H%M%S')}.jsonl")

        for start in range(0, len(samples), RATE // 10):
            pipeline.audio.put(samples[start:start + RATE // 10])
        pipeline.audio.put(None)
        pipeline.join()
        print_events(events)
    finally:
        for backend in backends:
            backend.close()


if __name__ == "__main__":
    main()
