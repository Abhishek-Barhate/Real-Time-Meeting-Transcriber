# Local Meeting Transcriber

A local MVP that captures Google Meet tab audio from a Chrome extension, streams it to a FastAPI backend over WebSocket, transcribes it with a local Whisper model, and stores transcript entries in MySQL.

## Features

- Chrome extension for Google Meet tab audio capture
- FastAPI backend with a WebSocket ingest endpoint
- Local transcription with `openai-whisper`
- MySQL transcript storage
- Rolling audio window to improve chunk-level transcription context
- Health check endpoint for quick backend verification

## Project Structure

```text
backend/
  config.py
  db.py
  main.py
  models.py
  transcriber.py
  websocket.py
extension/
  background.js
  manifest.json
  offscreen.html
  offscreen.js
scripts/
  start-backend.sh
  start-mysql.sh
```

## Requirements

- Python 3.10+
- Google Chrome 116+
- FFmpeg installed and available on `PATH`
- MySQL 8+

Install FFmpeg:

```bash
# macOS
brew install ffmpeg

# Ubuntu / Debian
sudo apt-get update
sudo apt-get install ffmpeg
```

## Setup

1. Create a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

2. Install backend dependencies:

```bash
python -m pip install --upgrade "pip<26" "setuptools<81" wheel
pip install -r backend/requirements.txt
```

3. Create a `.env` file in the project root:

```env
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_password
MYSQL_DATABASE=meeting_transcriber
WHISPER_MODEL=small
WHISPER_ROLLING_WINDOW_CHUNKS=3
MIN_AUDIO_RMS=150
LOG_LEVEL=INFO
```

## Running the App

Start MySQL first if you are using the included local data directory:

```bash
./scripts/start-mysql.sh
```

Then start the backend:

```bash
./scripts/start-backend.sh
```

Verify the API is up:

```bash
curl http://localhost:8000/health
```

Expected response:

```json
{"status":"ok"}
```

## Chrome Extension Setup

1. Open `chrome://extensions`.
2. Enable **Developer mode**.
3. Click **Load unpacked**.
4. Select the `extension/` folder.
5. Open a Google Meet tab.
6. Click the extension icon to start streaming audio.
7. Click it again to stop.

The extension only activates on `meet.google.com` tabs and streams audio to `ws://localhost:8000/ws`.

## How It Works

1. The extension requests a Google Meet tab audio stream.
2. An offscreen document records the stream in short chunks.
3. Chunks are base64-encoded and sent to the backend over WebSocket.
4. The backend converts each chunk from WebM to WAV using FFmpeg.
5. Whisper transcribes the rolling audio window locally.
6. Transcript rows are stored in MySQL.

## API Notes

- Health check: `GET /health`
- WebSocket endpoint: `ws://localhost:8000/ws`

WebSocket payload shape:

```json
{
  "meeting_id": "abc-defg-hij-1710000000000",
  "audio_chunk": "base64-webm-audio"
}
```

Possible backend message types:

- `ack`
- `transcript`
- `error`

## Database

The backend creates the database and `transcripts` table automatically on startup if the configured MySQL user has permission.

Example query:

```sql
SELECT id, meeting_id, timestamp, text
FROM transcripts
ORDER BY timestamp DESC
LIMIT 20;
```

## Notes

- Whisper runs locally; no OpenAI API key is required.
- The first transcription can take longer because the Whisper model loads on first use.
- The repository contains local runtime directories such as `venv/`, `mysql-data/`, and `tmp/`; these should not be committed to GitHub.
