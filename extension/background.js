const BACKEND_WS_URL = "ws://localhost:8000/ws";
const OFFSCREEN_DOCUMENT_PATH = "offscreen.html";

let activeSession = null;

chrome.action.onClicked.addListener(async (tab) => {
  try {
    if (!tab?.id || !tab.url || !tab.url.includes("meet.google.com")) {
      await setBadge("", "");
      console.warn("Local Meeting Transcriber only works on meet.google.com tabs.");
      return;
    }

    if (activeSession?.tabId === tab.id) {
      await stopCapture();
      return;
    }

    await startCapture(tab);
  } catch (error) {
    console.error("Could not toggle transcription:", error);
    await setBadge("ERR", "#B00020");
  }
});

chrome.runtime.onMessage.addListener((message) => {
  if (message?.type === "offscreen-status") {
    console.log("Offscreen status:", message.status);
  }

  if (message?.type === "offscreen-error") {
    console.error("Offscreen error:", message.error);
    setBadge("ERR", "#B00020");
    activeSession = null;
  }
});

async function startCapture(tab) {
  await ensureOffscreenDocument();

  const streamId = await chrome.tabCapture.getMediaStreamId({
    targetTabId: tab.id
  });

  const meetingId = buildMeetingId(tab.url);
  activeSession = { tabId: tab.id, meetingId };

  await chrome.runtime.sendMessage({
    type: "start-recording",
    streamId,
    meetingId,
    wsUrl: BACKEND_WS_URL
  });

  await setBadge("ON", "#0B8043");
  console.log(`Started local transcription for meeting ${meetingId}`);
}

async function stopCapture() {
  await chrome.runtime.sendMessage({ type: "stop-recording" });
  activeSession = null;
  await setBadge("", "");
  console.log("Stopped local transcription");
}

async function ensureOffscreenDocument() {
  const hasDocument = await chrome.offscreen.hasDocument();
  if (hasDocument) {
    return;
  }

  await chrome.offscreen.createDocument({
    url: OFFSCREEN_DOCUMENT_PATH,
    reasons: ["USER_MEDIA"],
    justification: "Capture Google Meet tab audio and stream chunks to the local transcription backend."
  });
}

function buildMeetingId(tabUrl) {
  const url = new URL(tabUrl);
  const meetCode = url.pathname.replaceAll("/", "").trim() || "meeting";
  return `${meetCode}-${Date.now()}`;
}

async function setBadge(text, color) {
  await chrome.action.setBadgeText({ text });
  if (color) {
    await chrome.action.setBadgeBackgroundColor({ color });
  }
}
