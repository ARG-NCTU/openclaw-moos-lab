(() => {
  "use strict";
  if (!document.body.classList.contains("moos-chat-page")) return;
  const main = document.querySelector("main");
  if (!main || document.getElementById("moos-chat-viewer")) return;
  const panel = document.createElement("section");
  panel.id = "moos-chat-viewer";
  panel.innerHTML = `
    <h2>MOOS-IvP 任務畫面</h2>
    <div class="mcv-screen">
      <iframe title="原生 MOOS-IvP pMarineViewer 互動畫面" hidden allow="fullscreen"></iframe>
    </div>
    <p class="mcv-hint">可在左側請龍蝦開啟 Viewer；即時船位需有 MOOS 任務資料。地圖縮放使用 i／o，方向鍵平移。鍵盤輸入前先點一下原生畫面。</p>`;
  main.append(panel); main.classList.add("chat-with-viewer");
  const controls = document.querySelector("#moos-chat-root .mc-controls");
  if (controls) {
    const jump = document.createElement("a"); jump.href = "#moos-chat-viewer";
    jump.textContent = "查看任務畫面"; controls.append(jump);
  }
  const frame = panel.querySelector("iframe");
  if (!window.MoosViewerControls) {
    const error = document.createElement("p"); error.textContent = "互動 Viewer 控制元件未載入，請強制重新整理頁面。";
    panel.append(error); return;
  }
  window.MoosViewerControls.attach(frame, panel.querySelector(".mcv-screen"));
})();
