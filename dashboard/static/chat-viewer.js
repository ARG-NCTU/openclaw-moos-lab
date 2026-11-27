(() => {
  "use strict";

  if (
    !document.body.classList.contains(
      "moos-chat-page"
    )
  ) return;

  const main = document.querySelector("main");

  if (
    !main ||
    document.getElementById("moos-chat-viewer")
  ) return;

  const viewerURL =
    "http://127.0.0.1:6080/vnc.html" +
    "?autoconnect=true&resize=scale" +
    "&view_only=true&reconnect=true";

  const panel = document.createElement("section");
  panel.id = "moos-chat-viewer";

  panel.innerHTML = `
    <h2>MOOS-IvP 任務畫面</h2>
    <p class="mcv-status" role="status">
      正在讀取 Viewer 狀態…
    </p>
    <p>
      <a class="mcv-link" target="_blank"
        rel="noopener noreferrer">
        另開畫面分頁
      </a>
    </p>
    <iframe
      title="原生 MOOS-IvP pMarineViewer 畫面"
      hidden allow="fullscreen"></iframe>
    <p class="mcv-hint">
      可以在左側直接請龍蝦開啟畫面；
      即時船位仍需有 MOOS 任務資料。
    </p>`;

  panel.querySelector("a").href = viewerURL;
  main.append(panel);
  main.classList.add("chat-with-viewer");

  const controls = document.querySelector(
    "#moos-chat-root .mc-controls"
  );

  if (controls) {
    const jump = document.createElement("a");
    jump.href = "#moos-chat-viewer";
    jump.textContent = "查看任務畫面";
    controls.append(jump);
  }

  const frame = panel.querySelector("iframe");
  const status = panel.querySelector(
    ".mcv-status"
  );

  let inFlight = false;
  let timer;

  async function refresh() {
    if (inFlight) return;

    clearTimeout(timer);

    if (document.hidden) {
      timer = setTimeout(refresh, 5000);
      return;
    }

    inFlight = true;

    const controller = new AbortController();

    const timeout = setTimeout(
      () => controller.abort(),
      9000
    );

    try {
      const response = await fetch(
        "/api/action",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            action: "viewer_status",
            request_id: crypto.randomUUID()
              .replaceAll("-", ""),
          }),
          signal: controller.signal,
        }
      );

      const packet = await response.json();
      const service = packet.result?.service;
      const data = service?.data;

      if (
        !response.ok ||
        !packet.ok ||
        !service?.ok ||
        !data ||
        data.ok === false
      ) {
        throw new Error(
          packet.error ||
          service?.error ||
          "Viewer 狀態讀取失敗"
        );
      }

      const active =
        data.active === true &&
        data.status === "running";

      if (active) {
        if (!frame.hasAttribute("src")) {
          frame.src = viewerURL;
        }

        frame.hidden = false;

        status.textContent =
          "Viewer 服務運作中；" +
          "畫面連線狀態請見下方。";
      } else {
        frame.hidden = true;
        frame.removeAttribute("src");

        status.textContent =
          "Viewer 尚未啟動或組件未全部就緒；" +
          "可在對話中請龍蝦開啟。";
      }
    } catch (error) {
      status.textContent =
        "暫時無法確認 Viewer 狀態：" +
        error.message;
    } finally {
      clearTimeout(timeout);
      inFlight = false;
      timer = setTimeout(refresh, 5000);
    }
  }

  document.addEventListener(
    "visibilitychange",
    () => {
      if (!document.hidden) refresh();
    }
  );

  refresh();
})();
