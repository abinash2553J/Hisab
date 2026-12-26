import base64
import binascii
import io
import struct
import wave


class AudioValidationError(ValueError):
    pass


def decode_and_validate_wav(b64_audio: str) -> tuple[tuple[int, int, int], bytes]:
    if not isinstance(b64_audio, str) or not b64_audio.strip():
        raise AudioValidationError("Absent audio payload.")
    try:
        raw = base64.b64decode(b64_audio.strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AudioValidationError("Invalid Base64 audio data.") from exc

    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise AudioValidationError("Invalid WAV header.")

    try:
        with wave.open(io.BytesIO(raw), "rb") as clip:
            nchannels = clip.getnchannels()
            sampwidth = clip.getsampwidth()
            framerate = clip.getframerate()
            comptype = clip.getcomptype()
            nframes = clip.getnframes()
            frames = clip.readframes(nframes)
    except (wave.Error, EOFError) as exc:
        raise AudioValidationError("Malformed WAV stream.") from exc

    if comptype != "NONE":
        raise AudioValidationError(f"Unsupported compressed WAV format: {comptype}")
    if nchannels not in (1, 2):
        raise AudioValidationError(f"Unsupported channel count: {nchannels}")
    if sampwidth not in (1, 2, 4):
        raise AudioValidationError(f"Unsupported sample width: {sampwidth}")
    if not (8000 <= framerate <= 48000):
        raise AudioValidationError(f"Unsupported sample rate: {framerate}")
    expected_bytes = nframes * nchannels * sampwidth
    if nframes <= 0 or len(frames) != expected_bytes:
        raise AudioValidationError("Empty or truncated WAV audio frames.")

    return (nchannels, sampwidth, framerate), frames


def _pcm_to_i16(frames: bytes, sampwidth: int) -> list[int]:
    if sampwidth == 1:
        # 8-bit WAV PCM is unsigned 0..255
        return [(b - 128) << 8 for b in frames]
    if sampwidth == 2:
        count = len(frames) // 2
        return list(struct.unpack(f"<{count}h", frames))
    if sampwidth == 4:
        count = len(frames) // 4
        return [max(-32768, min(32767, s >> 16)) for s in struct.unpack(f"<{count}i", frames)]
    raise AudioValidationError(f"Unsupported sample width: {sampwidth}")


def _i16_to_pcm(samples: list[int], sampwidth: int) -> bytes:
    clamped = [max(-32768, min(32767, int(round(s)))) for s in samples]
    if sampwidth == 1:
        return bytes(((s >> 8) + 128) & 0xFF for s in clamped)
    if sampwidth == 2:
        return struct.pack(f"<{len(clamped)}h", *clamped)
    if sampwidth == 4:
        return struct.pack(f"<{len(clamped)}i", *(s << 16 for s in clamped))
    raise AudioValidationError(f"Unsupported sample width: {sampwidth}")


def normalize_pcm_frames(
    frames: bytes,
    src_params: tuple[int, int, int],
    dst_params: tuple[int, int, int],
) -> bytes:
    if src_params == dst_params:
        return frames
    src_ch, src_sw, src_rate = src_params
    dst_ch, dst_sw, dst_rate = dst_params

    samples = _pcm_to_i16(frames, src_sw)
    # Group into frames of channels
    frame_list = [samples[i : i + src_ch] for i in range(0, len(samples), src_ch)]

    if src_ch != dst_ch:
        if dst_ch == 1:
            frame_list = [[int(round((f[0] + f[1]) / 2))] for f in frame_list]
        else:
            frame_list = [[f[0], f[0]] for f in frame_list]

    if src_rate != dst_rate and frame_list:
        n_in = len(frame_list)
        n_out = max(1, int(round(n_in * dst_rate / src_rate)))
        resampled = []
        for i in range(n_out):
            pos = i * (n_in - 1) / max(1, n_out - 1) if n_out > 1 else 0.0
            lo = int(pos)
            hi = min(n_in - 1, lo + 1)
            frac = pos - lo
            frame = [
                frame_list[lo][c] * (1.0 - frac) + frame_list[hi][c] * frac
                for c in range(dst_ch)
            ]
            resampled.append(frame)
        frame_list = resampled

    flat = [s for f in frame_list for s in f]
    return _i16_to_pcm(flat, dst_sw)


def combine_wav_chunks(b64_chunks: list[str]) -> str:
    if not b64_chunks:
        raise AudioValidationError("No audio chunks received.")

    target_params = None
    out = io.BytesIO()
    with wave.open(out, "wb") as joined:
        for idx, b64 in enumerate(b64_chunks):
            params, frames = decode_and_validate_wav(b64)
            if idx == 0:
                target_params = params
                joined.setnchannels(params[0])
                joined.setsampwidth(params[1])
                joined.setframerate(params[2])
                joined.writeframes(frames)
            else:
                norm_frames = normalize_pcm_frames(frames, params, target_params)
                joined.writeframes(norm_frames)

    final_b64 = base64.b64encode(out.getvalue()).decode()
    decode_and_validate_wav(final_b64)
    return final_b64
