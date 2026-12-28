"""Offline Japanese speech with the voices installed in Windows, played on a chosen output device."""

import asyncio
import io
import wave

import numpy as np


class NoJapaneseVoice(RuntimeError):
    def __init__(self):
        super().__init__("Máy chưa có giọng tiếng Nhật: Settings > Time & language > Speech > "
                         "Add voices > Japanese, rồi mở lại app.")


def synthesize(text: str, rate: float, gender: str) -> bytes:
    """WAV bytes of `text`; rate 1.0 is normal speed, gender is "female" or "male"."""
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

    japanese = [v for v in SpeechSynthesizer.all_voices if v.language.startswith("ja")]
    if not japanese:
        raise NoJapaneseVoice()
    voice = next((v for v in japanese if v.gender.name.lower() == gender), None)
    if voice is None:
        raise RuntimeError("Windows chưa có giọng tiếng Nhật " + ("nữ." if gender == "female" else "nam."))

    async def run():
        synthesizer = SpeechSynthesizer()
        synthesizer.voice = voice
        synthesizer.options.speaking_rate = rate
        stream = await synthesizer.synthesize_text_to_stream_async(text)
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(stream.size)
        data = bytearray(stream.size)
        reader.read_bytes(data)
        return bytes(data)

    return asyncio.run(run())


def output_devices() -> list:
    import pyaudiowpatch as pyaudio

    with pyaudio.PyAudio() as pa:
        api = pa.get_host_api_info_by_type(pyaudio.paWASAPI)["index"]
        devices = (pa.get_device_info_by_index(i) for i in range(pa.get_device_count()))
        return [d["name"] for d in devices
                if d["hostApi"] == api and d["maxOutputChannels"] and not d.get("isLoopbackDevice")]


def play(wav: bytes, device_name: str = ""):
    """Play and block until done. "" plays on the default output."""
    import pyaudiowpatch as pyaudio

    with wave.open(io.BytesIO(wav)) as file:
        source_rate, channels = file.getframerate(), file.getnchannels()
        samples = np.frombuffer(file.readframes(file.getnframes()), np.int16)
    samples = samples.reshape(-1, channels).mean(axis=1)
    with pyaudio.PyAudio() as pa:
        api = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        if device_name:
            devices = (pa.get_device_info_by_index(i) for i in range(pa.get_device_count()))
            device = next((d for d in devices if d["hostApi"] == api["index"] and d["maxOutputChannels"]
                           and d["name"] == device_name), None)
            if device is None:
                raise RuntimeError(f"Không tìm thấy thiết bị phát '{device_name}'")
        else:
            device = pa.get_device_info_by_index(api["defaultOutputDevice"])
        # WASAPI shared mode only accepts the device's own format.
        rate, outputs = int(device["defaultSampleRate"]), min(2, device["maxOutputChannels"])
        positions = np.arange(int(len(samples) * rate / source_rate)) * source_rate / rate
        resampled = np.interp(positions, np.arange(len(samples)), samples).astype(np.int16)
        stream = pa.open(format=pyaudio.paInt16, channels=outputs, rate=rate, output=True,
                         output_device_index=device["index"])
        try:
            stream.write(np.repeat(resampled, outputs).tobytes())
        finally:
            stream.stop_stream()
            stream.close()
