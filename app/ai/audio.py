"""Conversion audio pour l'API Live de Gemini (tout format -> PCM 16 bits, PCM -> WAV)."""
import io
import wave

import av

# Sortie de gemini-3.8-live : PCM 16 bits little-endian, mono, 24 kHz.
OUTPUT_SAMPLE_RATE = 24000

_MIN_RATE, _MAX_RATE = 8000, 48000

# Tout audio entrant est converti en PCM 16 bits mono à cette fréquence.
INPUT_SAMPLE_RATE = 16000


class AudioError(ValueError):
    """Audio d'entrée invalide (message affichable à l'utilisateur)."""


def wav_to_pcm(data: bytes, max_seconds: float) -> tuple[bytes, int]:
    """
    Extrait le PCM brut d'un fichier WAV et retourne (pcm, sample_rate).
    Exige du PCM 16 bits mono : Gemini rééchantillonne si la fréquence est
    déclarée correctement, mais ne convertit pas les autres formats.
    """
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
            frames = wav.getnframes()
            if wav.getcomptype() != "NONE":
                raise AudioError("WAV compressé non supporté (PCM attendu).")
            if width != 2 or channels != 1:
                raise AudioError("Audio attendu : WAV PCM 16 bits mono.")
            if not _MIN_RATE <= rate <= _MAX_RATE:
                raise AudioError("Fréquence d'échantillonnage non supportée.")
            if frames == 0:
                raise AudioError("Audio vide.")
            if frames / rate > max_seconds:
                raise AudioError(f"Message vocal trop long (maximum {int(max_seconds)} s).")
            return wav.readframes(frames), rate
    except (wave.Error, EOFError):
        raise AudioError("Fichier audio invalide : un WAV est attendu.") from None


def pcm_to_wav(pcm: bytes, sample_rate: int = OUTPUT_SAMPLE_RATE) -> bytes:
    """Encapsule du PCM 16 bits mono dans un WAV lisible par les clients."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    return buf.getvalue()


def to_pcm(data: bytes, max_seconds: float) -> tuple[bytes, int]:
    """
    Convertit n'importe quel audio courant (wav, mp3, m4a/aac, ogg, webm/opus,
    flac, caf...) en PCM 16 bits mono 16 kHz, via PyAV (FFmpeg embarqué, pas
    d'installation système). Retourne (pcm, sample_rate).
    Un WAV déjà au bon format est lu directement, sans conversion.
    """
    try:
        return wav_to_pcm(data, max_seconds)
    except AudioError:
        pass  # pas un WAV PCM 16 bits mono : on passe par FFmpeg

    limit = int(max_seconds * INPUT_SAMPLE_RATE) * 2
    pcm = bytearray()
    try:
        with av.open(io.BytesIO(data)) as container:
            if not container.streams.audio:
                raise AudioError("Aucune piste audio dans ce fichier.")
            resampler = av.AudioResampler(
                format="s16", layout="mono", rate=INPUT_SAMPLE_RATE
            )
            for frame in container.decode(audio=0):
                for out in resampler.resample(frame):
                    pcm.extend(out.to_ndarray().tobytes())
                if len(pcm) > limit:
                    raise AudioError(f"Message vocal trop long (maximum {int(max_seconds)} s).")
            for out in resampler.resample(None):  # vide le tampon du rééchantillonneur
                pcm.extend(out.to_ndarray().tobytes())
    except AudioError:
        raise
    except Exception:  # noqa: BLE001 - FFmpeg lève des erreurs de types variés
        raise AudioError("Format audio non reconnu ou fichier corrompu.") from None

    if len(pcm) > limit:
        raise AudioError(f"Message vocal trop long (maximum {int(max_seconds)} s).")
    if not pcm:
        raise AudioError("Audio vide.")
    return bytes(pcm), INPUT_SAMPLE_RATE
