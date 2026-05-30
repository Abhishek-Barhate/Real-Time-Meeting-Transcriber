import asyncio
import logging
from dataclasses import dataclass

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState
from pydantic import ValidationError

from .db import insert_transcript
from .models import AudioChunkMessage
from .transcriber import TranscriptionError, WhisperTranscriber

logger = logging.getLogger(__name__)

router = APIRouter()
transcriber = WhisperTranscriber()
NO_SPEECH_PLACEHOLDER = "[no speech detected]"


@dataclass
class QueuedChunk:
    sequence: int
    payload: AudioChunkMessage


async def safe_send_json(websocket: WebSocket, payload: dict) -> bool:
    if websocket.client_state != WebSocketState.CONNECTED:
        return False

    try:
        await websocket.send_json(payload)
        return True
    except RuntimeError:
        logger.debug("Skipping WebSocket send because the client is no longer connected")
        return False


async def process_chunks(websocket: WebSocket, queue: asyncio.Queue[QueuedChunk | None]) -> None:
    while True:
        item = await queue.get()
        try:
            if item is None:
                return

            logger.info("Processing chunk %s for meeting %s", item.sequence, item.payload.meeting_id)
            try:
                text = await asyncio.to_thread(
                    transcriber.transcribe_base64_chunk,
                    item.payload.meeting_id,
                    item.payload.audio_chunk,
                )
                stored_text = text or NO_SPEECH_PLACEHOLDER
                transcript_id = await asyncio.to_thread(
                    insert_transcript,
                    item.payload.meeting_id,
                    stored_text,
                )

                await safe_send_json(
                    websocket,
                    {
                        "type": "transcript",
                        "sequence": item.sequence,
                        "meeting_id": item.payload.meeting_id,
                        "text": text,
                        "stored_text": stored_text,
                        "transcript_id": transcript_id,
                    }
                )
            except TranscriptionError as exc:
                logger.warning("Chunk %s could not be transcribed: %s", item.sequence, exc)
                await safe_send_json(
                    websocket,
                    {
                        "type": "error",
                        "sequence": item.sequence,
                        "message": str(exc),
                    }
                )
            except Exception:
                logger.exception("Unexpected failure while processing chunk %s", item.sequence)
                await safe_send_json(
                    websocket,
                    {
                        "type": "error",
                        "sequence": item.sequence,
                        "message": "Unexpected server error while processing audio chunk",
                    }
                )
        finally:
            queue.task_done()


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    logger.info("WebSocket client connected")

    queue: asyncio.Queue[QueuedChunk | None] = asyncio.Queue()
    worker = asyncio.create_task(process_chunks(websocket, queue))
    sequence = 0

    try:
        while True:
            message = await websocket.receive_json()
            sequence += 1

            try:
                payload = AudioChunkMessage.model_validate(message)
            except ValidationError as exc:
                logger.warning("Invalid WebSocket payload: %s", exc)
                await safe_send_json(
                    websocket,
                    {
                        "type": "error",
                        "sequence": sequence,
                        "message": "Payload must include meeting_id and audio_chunk",
                    }
                )
                continue

            await queue.put(QueuedChunk(sequence=sequence, payload=payload))
            await safe_send_json(websocket, {"type": "ack", "sequence": sequence})
    except WebSocketDisconnect:
        logger.info("WebSocket client disconnected")
    except Exception:
        logger.exception("WebSocket connection failed")
    finally:
        await queue.put(None)
        await queue.join()
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass
