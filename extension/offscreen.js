const CHUNK_DURATION_MS = 8000;
const RECORDER_AUDIO_BITS_PER_SECOND = 128000;
const CAPTURE_GAIN = 8.0;

let mediaRecorder = null;
let mediaStream = null;
let processedStream = null;
let websocket = null;
let meetingId = null;
let playbackContext = null;
let chunkTimer = null;
let shouldKeepRecording = false;
let audioSourceNode = null;
let gainNode = null;
let compressorNode = null;
let playbackDestinationNode = null;
let recorderDestinationNode = null;

chrome.runtime.onMessage.addListener((message) => {
  if (message?.type === "start-recording") {
    startRecording(message).catch((error) => {
      reportError(error);
    });
  }

  if (message?.type === "stop-recording") {
    stopRecording();
  }
});

async function startRecording({ streamId, meetingId: nextMeetingId, wsUrl }) {
  stopRecording();
  shouldKeepRecording = true;

  meetingId = nextMeetingId;
  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: streamId
      }
    },
    video: false
  });

  playbackContext = new AudioContext();
  await playbackContext.resume();

  audioSourceNode = playbackContext.createMediaStreamSource(mediaStream);
  gainNode = playbackContext.createGain();
  gainNode.gain.value = CAPTURE_GAIN;

  compressorNode = playbackContext.createDynamicsCompressor();
  compressorNode.threshold.value = -24;
  compressorNode.knee.value = 30;
  compressorNode.ratio.value = 12;
  compressorNode.attack.value = 0.003;
  compressorNode.release.value = 0.25;

  playbackDestinationNode = playbackContext.destination;
  recorderDestinationNode = playbackContext.createMediaStreamDestination();

  audioSourceNode.connect(gainNode);
  gainNode.connect(compressorNode);
  compressorNode.connect(playbackDestinationNode);
  compressorNode.connect(recorderDestinationNode);

  processedStream = recorderDestinationNode.stream;

  websocket = new WebSocket(wsUrl);

  await new Promise((resolve, reject) => {
    websocket.onopen = resolve;
    websocket.onerror = () => reject(new Error("Could not connect to backend WebSocket"));
  });

  websocket.onmessage = (event) => {
    try {
      const message = JSON.parse(event.data);
      if (message.type === "transcript" && message.text) {
        console.log(`[${message.meeting_id}] ${message.text}`);
      } else if (message.type === "error") {
        console.warn("Backend error:", message.message);
      }
    } catch {
      console.log("Backend message:", event.data);
    }
  };

  websocket.onclose = () => {
    chrome.runtime.sendMessage({
      type: "offscreen-status",
      status: "WebSocket closed"
    });
  };

  startChunkRecorder();

  chrome.runtime.sendMessage({
    type: "offscreen-status",
    status: "Recording started"
  });
}

function stopRecording() {
  shouldKeepRecording = false;

  if (chunkTimer) {
    clearTimeout(chunkTimer);
    chunkTimer = null;
  }

  if (mediaRecorder && mediaRecorder.state !== "inactive") {
    mediaRecorder.stop();
  }

  if (mediaStream) {
    for (const track of mediaStream.getTracks()) {
      track.stop();
    }
  }

  if (processedStream) {
    for (const track of processedStream.getTracks()) {
      track.stop();
    }
  }

  if (websocket && websocket.readyState === WebSocket.OPEN) {
    websocket.close(1000, "Recording stopped");
  }

  if (playbackContext) {
    playbackContext.close();
  }

  mediaRecorder = null;
  mediaStream = null;
  processedStream = null;
  websocket = null;
  meetingId = null;
  playbackContext = null;
  audioSourceNode = null;
  gainNode = null;
  compressorNode = null;
  playbackDestinationNode = null;
  recorderDestinationNode = null;
}

function startChunkRecorder() {
  if (!shouldKeepRecording || !processedStream) {
    return;
  }

  mediaRecorder = new MediaRecorder(processedStream, {
    mimeType: getSupportedMimeType(),
    audioBitsPerSecond: RECORDER_AUDIO_BITS_PER_SECOND
  });

  mediaRecorder.ondataavailable = async (event) => {
    if (!event.data || event.data.size === 0) {
      return;
    }

    if (!websocket || websocket.readyState !== WebSocket.OPEN) {
      console.warn("Skipping audio chunk because WebSocket is not open");
      return;
    }

    try {
      const audioChunk = await blobToBase64(event.data);
      websocket.send(JSON.stringify({
        meeting_id: meetingId,
        audio_chunk: audioChunk
      }));
    } catch (error) {
      reportError(error);
    }
  };

  mediaRecorder.onstop = () => {
    mediaRecorder = null;

    if (!shouldKeepRecording || !mediaStream?.active) {
      return;
    }

    startChunkRecorder();
  };

  mediaRecorder.onerror = (event) => {
    reportError(event.error || new Error("MediaRecorder failed"));
  };

  mediaRecorder.start();
  chunkTimer = setTimeout(() => {
    chunkTimer = null;
    if (mediaRecorder && mediaRecorder.state === "recording") {
      mediaRecorder.stop();
    }
  }, CHUNK_DURATION_MS);
}

function getSupportedMimeType() {
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/ogg;codecs=opus"
  ];

  for (const candidate of candidates) {
    if (MediaRecorder.isTypeSupported(candidate)) {
      return candidate;
    }
  }

  return "";
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const result = String(reader.result || "");
      resolve(result.includes(",") ? result.split(",")[1] : result);
    };
    reader.onerror = reject;
    reader.readAsDataURL(blob);
  });
}

function reportError(error) {
  console.error(error);
  chrome.runtime.sendMessage({
    type: "offscreen-error",
    error: error?.message || String(error)
  });
  stopRecording();
}
