(() => {
  "use strict";
  const parent = document.getElementById("moos-chat-viewer");
  if (!parent || document.getElementById("moos-fleet-status")) return;
  const panel = document.createElement("section");
  panel.id = "moos-fleet-status";
  const heading = document.createElement("h3");
  heading.textContent = "多船任務狀態";
  const summary = document.createElement("p");
  summary.className = "mcf-summary";
  const table = document.createElement("table");
  const error = document.createElement("p");
  error.className = "mcf-error";
  panel.append(heading, summary, table, error);
  parent.append(panel);
  const labels = {
    idle: "閒置", starting: "準備中", ready: "已就緒", running: "執行中",
    stopping: "停止處理中", cleaning_up: "清理程序中", stopped: "已停止",
    complete: "已完成", failed: "失敗", timeout: "逾時", interrupted: "控制器中斷",
    cleanup_incomplete: "仍需清理",
  };
  let busy = false;
  let timer;
  async function refresh() {
    clearTimeout(timer);
    if (busy || document.hidden) {
      timer = setTimeout(refresh, 5000);
      return;
    }
    busy = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await fetch("/api/action", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({action: "fleet_status", request_id: crypto.randomUUID().replaceAll("-", "")}),
        signal: controller.signal,
      });
      const packet = await response.json();
      const data = packet.data;
      if (!response.ok || !packet.ok || !data?.ok) throw new Error(packet.error || "多船狀態讀取失敗");
      table.replaceChildren();
      const job = data.job;
      if (!job) {
        summary.textContent = "目前沒有多船任務紀錄。可以在對話中規劃或啟動任務。";
        error.textContent = "";
        return;
      }
      const state = labels[data.status] || data.status;
      summary.textContent = `${job.fleet_id}｜${job.boat_count} 艘｜${state}` +
        (data.active ? "" : "（最近一輪紀錄）") +
        `｜倍率 ${job.warp}` + (data.active ? "｜日誌記錄中，結束後統計檔案" :
          `｜已保存 ${job.alog_files?.length || 0} 份船舶／岸端 ALOG`);
      const header = document.createElement("tr");
      for (const text of ["船舶", "狀態", "完成證據"]) {
        const cell = document.createElement("th"); cell.textContent = text; header.append(cell);
      }
      table.append(header);
      for (const [name, boat] of Object.entries(job.boats || {})) {
        const row = document.createElement("tr");
        for (const text of [name, labels[boat.status] || boat.status, boat.completion_evidence || "尚未確認完成"]) {
          const cell = document.createElement("td"); cell.textContent = text; row.append(cell);
        }
        table.append(row);
      }
      error.textContent = job.error || (data.cleanup_needed ? "仍需確認本輪程序清理狀態。" : "");
    } catch (reason) {
      table.replaceChildren();
      summary.textContent = "目前無法確認最新多船狀態。";
      error.textContent = reason.message;
    } finally {
      clearTimeout(timeout);
      busy = false;
      timer = setTimeout(refresh, 5000);
    }
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  refresh();
})();
