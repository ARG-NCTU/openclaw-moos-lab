/* viewer_interactive_v1: shared controls for Dashboard and chat. */
(() => {
  "use strict";
  const instances = new WeakMap();
  class ViewerControls {
    constructor(frame, shell) {
      this.frame = frame; this.shell = shell;
      this.active = false; this.supported = false; this.connected = false; this.interactive = false;
      this.expectedOrigin = "http://127.0.0.1:6080";
      this.inFlight = false; this.timer = null;
      this.toolbar = document.createElement("div");
      this.toolbar.className = "moos-viewer-controls";
      this.toolbar.innerHTML = `
        <div class="mvc-actions">
          <button type="button" data-action="mode" aria-pressed="false">切換操作模式</button>
          <button type="button" data-key="zoom_in">地圖放大 i</button>
          <button type="button" data-key="zoom_out">地圖縮小 o</button>
          <button type="button" data-key="left" aria-label="地圖向左">←</button>
          <button type="button" data-key="up" aria-label="地圖向上">↑</button>
          <button type="button" data-key="down" aria-label="地圖向下">↓</button>
          <button type="button" data-key="right" aria-label="地圖向右">→</button>
          <button type="button" data-action="focus">鍵盤交給 Viewer</button>
          <button type="button" data-action="reconnect">重新連線畫面</button>
          <button type="button" data-action="fullscreen">全螢幕</button>
          <label>畫面尺寸 <select data-action="scale"><option value="fit">符合視窗</option><option value="actual">原始大小</option></select></label>
        </div>
        <p class="mvc-state" role="status">正在確認 Viewer…</p>
        <p class="mvc-hint">操作時先點一下原生畫面。觀看模式只限制這個連線的輸入；原生 Deploy／Return 等按鈕會直接影響 MOOS，不經聊天 Action Router。</p>`;
      shell.prepend(this.toolbar);
      shell.classList.add("moos-interactive-shell");
      frame.setAttribute("allow", "fullscreen"); frame.setAttribute("tabindex", "0");
      this.state = this.toolbar.querySelector(".mvc-state");
      this.mode = this.toolbar.querySelector('[data-action="mode"]');
      this.toolbar.addEventListener("click", (event) => this.click(event));
      this.toolbar.querySelector("select").addEventListener("change", (event) => {
        this.send("scale", {scale: event.target.value === "fit"});
      });
      frame.addEventListener("load", () => this.send("state"));
      window.addEventListener("message", (event) => {
        if (event.source !== frame.contentWindow || event.origin !== this.expectedOrigin) return;
        const packet = event.data;
        if (!packet || packet.type !== "moos-viewer-state" || packet.revision !== "viewer_interactive_v1") return;
        this.connected = packet.connected === true;
        this.interactive = this.connected && packet.interactive === true;
        this.clientError = typeof packet.error === "string" ? packet.error : null;
        this.toolbar.querySelector("select").value = packet.scale === false ? "actual" : "fit";
        this.render();
      });
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) { this.send("mode", {interactive: false}); }
        else this.refresh();
      });
      this.render(); this.refresh();
    }
    send(command, values = {}) {
      if (!this.frame.hasAttribute("src")) return;
      this.frame.contentWindow?.postMessage({type: "moos-viewer-command", command, ...values}, this.expectedOrigin);
    }
    async click(event) {
      const button = event.target.closest("button");
      if (!button || button.disabled) return;
      if (button.dataset.key) {
        if (this.connected && this.interactive && this.supported) this.send("key", {key: button.dataset.key});
        return;
      }
      const action = button.dataset.action;
      if (action === "mode" && this.supported && this.connected) this.send("mode", {interactive: !this.interactive});
      else if (action === "focus") { this.frame.focus(); this.send("focus"); }
      else if (action === "reconnect") {
        this.interactive = false; this.connected = false; this.clientError = null; this.render();
        // Reload only the iframe: no viewer_restart, task start, stop, or camera reset.
        if (this.frame.hasAttribute("src")) this.frame.src = this.frame.getAttribute("src");
        this.refresh();
      } else if (action === "fullscreen") {
        try {
          if (document.fullscreenElement === this.shell) await document.exitFullscreen();
          else await this.shell.requestFullscreen();
        } catch (error) { this.state.textContent = "無法切換全螢幕：" + error.message; }
      }
    }
    update(data) {
      this.active = data?.active === true;
      this.supported = this.active && data.interactive_supported === true;
      this.restartRequired = data?.viewer_restart_required === true;
      this.backendError = null;
      this.serviceState = data?.status || "unknown";
      if (this.active && typeof data.url === "string") {
        const url = new URL(data.url);
        if (url.origin !== this.expectedOrigin || !["/moos-viewer.html", "/vnc.html"].includes(url.pathname)) {
          throw new Error("Viewer 回傳非預期的本機網址");
        }
        if (this.frame.getAttribute("src") !== url.href) {
          this.connected = false; this.interactive = false; this.clientError = null;
          this.frame.src = url.href;
        }
        this.frame.hidden = false;
      } else {
        this.send("mode", {interactive: false});
        this.connected = false; this.interactive = false;
        this.frame.removeAttribute("src"); this.frame.hidden = true;
      }
      if (!this.supported) this.send("mode", {interactive: false});
      const placeholder = document.getElementById("viewer-placeholder");
      if (placeholder && this.shell.contains(placeholder)) placeholder.hidden = this.active;
      this.render();
    }
    render() {
      this.mode.disabled = !this.supported || !this.connected;
      this.mode.textContent = this.interactive ? "切換觀看模式" : "切換操作模式";
      this.mode.setAttribute("aria-pressed", String(this.interactive));
      this.shell.dataset.mode = this.interactive ? "interactive" : "readonly";
      for (const button of this.toolbar.querySelectorAll("[data-key], [data-action=focus]")) {
        button.disabled = !this.supported || !this.connected || !this.interactive;
      }
      this.toolbar.querySelector("[data-action=reconnect]").disabled = !this.active;
      this.toolbar.querySelector("select").disabled = !this.connected;
      let text;
      if (this.backendError) text = "無法確認 Viewer 後端狀態：" + this.backendError;
      else if (!this.active) text = "Viewer 尚未就緒；可從控制面板或聊天室開啟 Viewer。";
      else if (this.restartRequired || !this.supported) text = "目前仍是舊版唯讀 Viewer；請先重新啟動 Viewer 服務，再重新整理。";
      else if (this.clientError) text = "畫面連線錯誤：" + this.clientError;
      else if (!this.connected) text = "Viewer 服務運作中；正在連接原生畫面…";
      else text = this.interactive ? "已連線｜操作模式：滑鼠與鍵盤會送到原生 pMarineViewer。" : "已連線｜觀看模式：切換操作模式後可縮放、平移及操作原生按鈕。";
      this.state.textContent = text;
    }
    async refresh() {
      if (this.inFlight) return;
      clearTimeout(this.timer);
      if (document.hidden) { this.timer = setTimeout(() => this.refresh(), 5000); return; }
      this.inFlight = true;
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 9000);
      try {
        const response = await fetch("/api/action", {method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({action: "viewer_status", request_id: crypto.randomUUID().replaceAll("-", "")}),
          signal: controller.signal});
        const packet = await response.json();
        const service = packet.result?.service;
        if (!response.ok || !packet.ok || !service?.ok || !service.data || service.data.ok === false) {
          throw new Error(packet.error || service?.data?.error || service?.error || "Viewer 狀態讀取失敗");
        }
        this.update(service.data);
      } catch (error) {
        this.backendError = error.message; this.supported = false;
        this.send("mode", {interactive: false}); this.interactive = false; this.render();
      } finally {
        clearTimeout(timeout); this.inFlight = false;
        this.timer = setTimeout(() => this.refresh(), 5000);
      }
    }
  }
  window.MoosViewerControls = {attach(frame, shell) {
    if (!instances.has(frame)) instances.set(frame, new ViewerControls(frame, shell));
    return instances.get(frame);
  }};
})();
