// viewer_interactive_v1: noVNC handles real mouse/keyboard coordinates and key events.
const screen = document.getElementById("screen");
const connection = document.getElementById("connection");
const modeButton = document.getElementById("mode");
const modeState = document.getElementById("mode-state");
const parents = new Set(["http://127.0.0.1:8080", "http://localhost:8080"]);
const keys = {zoom_in: [0x69, "KeyI"], zoom_out: [0x6f, "KeyO"],
  left: [0xff51, "ArrowLeft"], up: [0xff52, "ArrowUp"],
  right: [0xff53, "ArrowRight"], down: [0xff54, "ArrowDown"]};
let RFB, rfb = null, connected = false, interactive = false, retry = null, scale = true;
let firstMode = window.parent === window && new URLSearchParams(location.search).get("view_only") === "false";
let parentOrigin = null;

function report(error = null) {
  const packet = {type: "moos-viewer-state", revision: "viewer_interactive_v1", connected,
    interactive, scale, error};
  if (parentOrigin) window.parent.postMessage(packet, parentOrigin);
  else if (window.parent !== window) for (const origin of parents) window.parent.postMessage(packet, origin);
}
function setMode(value) {
  interactive = Boolean(value && connected);
  // Let noVNC release focused/held keys before disabling event transmission.
  if (rfb) { if (!interactive) rfb.blur(); rfb.viewOnly = !interactive; }
  document.body.dataset.mode = interactive ? "interactive" : "readonly";
  modeState.textContent = interactive ? "操作模式：輸入會送至 MOOS 畫面" : "觀看模式";
  modeButton.textContent = interactive ? "切換觀看模式" : "切換操作模式";
  modeButton.disabled = !connected;
  report();
}
function connect() {
  clearTimeout(retry); retry = null;
  const previous = rfb;
  rfb = null; connected = false; setMode(false);
  if (previous) previous.disconnect();
  connection.textContent = "正在連線…";
  if (!RFB) return;
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  try {
    const client = new RFB(screen, `${protocol}//${location.host}/websockify`, {shared: true});
    rfb = client;
    client.viewOnly = true;
    client.scaleViewport = scale;
    client.resizeSession = false;
    client.focusOnClick = true;
    client.addEventListener("connect", () => {
      if (client !== rfb) return;
      connected = true; connection.textContent = "已連線";
      setMode(firstMode); firstMode = false;
    });
    client.addEventListener("disconnect", () => {
      if (client !== rfb) return;
      connected = false; firstMode = false; setMode(false);
      connection.textContent = "連線中斷，將以觀看模式重連";
      retry = setTimeout(connect, 3000);
    });
    client.addEventListener("securityfailure", () => {
      if (client !== rfb) return;
      connection.textContent = "VNC 驗證失敗"; report("VNC 驗證失敗");
    });
  } catch (error) {
    connection.textContent = "無法連線：" + error.message; report(error.message);
  }
}
window.addEventListener("message", (event) => {
  if (event.source !== window.parent || !parents.has(event.origin)) return;
  const message = event.data;
  if (!message || message.type !== "moos-viewer-command") return;
  parentOrigin = event.origin;
  if (message.command === "state") report();
  else if (message.command === "mode" && typeof message.interactive === "boolean") setMode(message.interactive);
  else if (message.command === "reconnect") { firstMode = false; connect(); }
  else if (message.command === "scale" && typeof message.scale === "boolean") {
    scale = message.scale; if (rfb) rfb.scaleViewport = scale; report();
  } else if (message.command === "focus" && connected && interactive) rfb.focus();
  else if (message.command === "key" && connected && interactive && Object.hasOwn(keys, message.key)) {
    const [keysym, code] = keys[message.key];
    // Omitting the third argument sends both key-down and key-up, never a held key.
    rfb.focus(); rfb.sendKey(keysym, code);
  }
});
modeButton.addEventListener("click", () => setMode(!interactive));
document.getElementById("reconnect").addEventListener("click", () => { firstMode = false; connect(); });
document.addEventListener("visibilitychange", () => { if (document.hidden) { firstMode = false; setMode(false); } });
window.addEventListener("pagehide", () => { clearTimeout(retry); if (rfb) rfb.disconnect(); });
try {
  ({default: RFB} = await import("./core/rfb.js"));
  connect();
} catch (error) {
  connection.textContent = "noVNC 載入失敗：" + error.message;
  report(error.message);
}
