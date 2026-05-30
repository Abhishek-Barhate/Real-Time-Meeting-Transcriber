import audioop
import contextlib
import base64
import io
import logging
import re
import subprocess
import uuid
import wave
from collections import defaultdict, deque
from pathlib import Path
from threading import Lock

import whisper

from .config import get_settings

logger = logging.getLogger(__name__)


class TranscriptionError(RuntimeError):
    pass


class WhisperTranscriber:
    def __init__(self) -> None:
        self.settings = get_settings()
        self._model = None
        self._model_lock = Lock()
        self._transcribe_lock = Lock()
        self._buffer_lock = Lock()
        self._meeting_buffers: dict[str, deque[bytes]] = defaultdict(
            lambda: deque(maxlen=self.settings.whisper_rolling_window_chunks)
        )
        self.settings.temp_audio_dir.mkdir(parents=True, exist_ok=True)

    def _load_model(self):
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    logger.info("Loading local Whisper model: %s", self.settings.whisper_model)
                    self._model = whisper.load_model(self.settings.whisper_model)
        return self._model

    def transcribe_base64_chunk(self, meeting_id: str, audio_chunk: str) -> str:
        raw_audio = self._decode_chunk(audio_chunk)

        chunk_id = uuid.uuid4().hex
        webm_path = self.settings.temp_audio_dir / f"{chunk_id}.webm"
        wav_path = self.settings.temp_audio_dir / f"{chunk_id}.wav"
        combined_wav_path = self.settings.temp_audio_dir / f"{chunk_id}.combined.wav"

        try:
            webm_path.write_bytes(raw_audio)
            self._convert_to_wav(webm_path, wav_path)
            audio_stats = self._log_audio_details(webm_path, wav_path)
            if audio_stats["rms"] < self.settings.min_audio_rms:
                logger.info(
                    "Skipping transcription for meeting %s because chunk RMS %d is below threshold %d",
                    meeting_id,
                    audio_stats["rms"],
                    self.settings.min_audio_rms,
                )
                return ""

            self._append_meeting_chunk(meeting_id, wav_path)
            self._write_combined_wav(meeting_id, combined_wav_path)
            return self._transcribe_wav(combined_wav_path)
        finally:
            self._safe_unlink(webm_path)
            self._safe_unlink(wav_path)
            self._safe_unlink(combined_wav_path)

    def _decode_chunk(self, audio_chunk: str) -> bytes:
        try:
            return base64.b64decode(audio_chunk, validate=True)
        except Exception as exc:
            raise TranscriptionError("Invalid base64 audio chunk") from exc

    def _convert_to_wav(self, source_path: Path, output_path: Path) -> None:
        command = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source_path),
            "-af",
            "volume=4.0",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            str(output_path),
        ]

        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
        except FileNotFoundError as exc:
            raise TranscriptionError("FFmpeg is not installed or not on PATH") from exc
        except subprocess.CalledProcessError as exc:
            logger.warning("FFmpeg conversion failed: %s", exc.stderr.strip())
            raise TranscriptionError("Could not convert audio chunk to WAV") from exc

    def _transcribe_wav(self, wav_path: Path) -> str:
        model = self._load_model()

        try:
            with self._transcribe_lock:
                with contextlib.redirect_stdout(io.StringIO()):
                    result = model.transcribe(
                        str(wav_path),
                        fp16=False,
                        task="transcribe",
                        verbose=False,
                        temperature=(0.0, 0.2, 0.4),
                        best_of=5,
                        beam_size=5,
                        patience=1.0,
                        compression_ratio_threshold=2.0,
                        logprob_threshold=-1.0,
                        no_speech_threshold=0.6,
                        condition_on_previous_text=True,
                    )
        except Exception as exc:
            raise TranscriptionError("Whisper failed to transcribe audio chunk") from exc

        text = self._clean_transcript(str(result.get("text", "")).strip())
        logger.info("Transcribed chunk with %d characters", len(text))
        return text

    def _log_audio_details(self, webm_path: Path, wav_path: Path) -> dict[str, float | int]:
        try:
            with wave.open(str(wav_path), "rb") as wav_file:
                frame_count = wav_file.getnframes()
                sample_rate = wav_file.getframerate()
                channels = wav_file.getnchannels()
                sample_width = wav_file.getsampwidth()
                frames = wav_file.readframes(frame_count)
                duration_seconds = frame_count / float(sample_rate) if sample_rate else 0.0
                rms = audioop.rms(frames, sample_width) if frames else 0

            logger.info(
                "Prepared audio chunk webm=%d bytes wav=%d bytes duration=%.2fs sample_rate=%d channels=%d rms=%d",
                webm_path.stat().st_size,
                wav_path.stat().st_size,
                duration_seconds,
                sample_rate,
                channels,
                rms,
            )
            return {
                "duration_seconds": duration_seconds,
                "sample_rate": sample_rate,
                "channels": channels,
                "sample_width": sample_width,
                "rms": rms,
            }
        except Exception:
            logger.debug("Could not inspect converted WAV audio", exc_info=True)
            return {
                "duration_seconds": 0.0,
                "sample_rate": 16000,
                "channels": 1,
                "sample_width": 2,
                "rms": 0,
            }

    def _append_meeting_chunk(self, meeting_id: str, wav_path: Path) -> None:
        with wave.open(str(wav_path), "rb") as wav_file:
            frames = wav_file.readframes(wav_file.getnframes())

        with self._buffer_lock:
            self._meeting_buffers[meeting_id].append(frames)

    def _write_combined_wav(self, meeting_id: str, output_path: Path) -> None:
        with self._buffer_lock:
            chunks = list(self._meeting_buffers[meeting_id])

        if not chunks:
            raise TranscriptionError("No audio available for transcription")

        with wave.open(str(output_path), "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(16000)
            wav_file.writeframes(b"".join(chunks))

    def _clean_transcript(self, text: str) -> str:
        normalized = re.sub(r"\s+", " ", text).strip()
        if not normalized:
            return ""

        if self._looks_like_repetition(normalized):
            logger.info("Discarding repetitive low-confidence transcript: %s", normalized[:120])
            return ""

        return normalized

    @staticmethod
    def _looks_like_repetition(text: str) -> bool:
        words = re.findall(r"[^\W_]+", text.lower())
        if len(words) >= 6 and len(set(words)) <= 2:
            return True

        if words:
            max_count = max(words.count(word) for word in set(words))
            if max_count >= 6 and max_count / len(words) > 0.6:
                return True

        if re.fullmatch(r"(?:\d+[.\s,-]*){8,}", text):
            return True

        if re.search(r"\b(\w+)(?:\s+\1){5,}\b", text.lower()):
            return True

        return False

    @staticmethod
    def _safe_unlink(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.debug("Could not remove temp file %s", path, exc_info=True)
