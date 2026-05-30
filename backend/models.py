from datetime import datetime

from pydantic import BaseModel, Field


class AudioChunkMessage(BaseModel):
    meeting_id: str = Field(..., min_length=1, max_length=255)
    audio_chunk: str = Field(..., min_length=1)


class TranscriptRecord(BaseModel):
    id: int
    meeting_id: str
    timestamp: datetime
    text: str


class TranscriptResult(BaseModel):
    meeting_id: str
    text: str
    transcript_id: int | None = None
    error: str | None = None
