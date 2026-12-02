"use strict";

const state = {
  refreshing: false,
};

function element(id) {
  const value = document.getElementById(id);

  if (!value) {
    throw new Error(`找不到畫面元件：${id}`);
  }

  return value;
}

function requestId(action) {
  let randomPart;

  if (
    globalThis.crypto
    && typeof globalThis.crypto.randomUUID === "function"
  ) {
    randomPart = globalThis.crypto
      .randomUUID()
      .slice(0, 8);
  } else {
    randomPart = Math.random()
      .toString(16)
      .slice(2, 10);
  }

  return `${action}-${Date.now()}-${randomPart}`;
}

function findError(document) {
  return (
    document.error
    || document.result?.error
    || document.result?.service?.error
    || document.result?.service?.data?.error
    || "動作執行失敗"
  );
}

async function apiAction(action, values = {}) {
  const response = await fetch(
    "/api/action",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        request_id: requestId(action),
        action,
        ...values,
      }),
    },
  );

  let document;

  try {
    document = await response.json();
  } catch {
    throw new Error(
      "Server 沒有回傳有效 JSON"
    );
  }

  if (!response.ok || !document.ok) {
    throw new Error(findError(document));
  }

  return document;
}

function writeLog(message, type = "") {
  const line = document.createElement("div");

  line.className = `log-entry ${type}`;
  line.textContent =
    `[${new Date().toLocaleTimeString("zh-TW")}] `
    + message;

  element("activity-log").prepend(line);
}

function setApiStatus(online) {
  const status = element("api-status");

  status.classList.remove(
    "online",
    "offline",
  );

  status.classList.add(
    online ? "online" : "offline",
  );

  status.textContent = online
    ? "API 已連線"
    : "API 離線";
}

function setText(id, value) {
  element(id).textContent =
    value === undefined || value === null
      ? "—"
      : String(value);
}

function numberValue(id) {
  const value = Number(element(id).value);

  if (!Number.isFinite(value)) {
    throw new Error(`${id} 必須是數字`);
  }

  return value;
}

function integerValue(id) {
  const value = numberValue(id);

  if (!Number.isInteger(value)) {
    throw new Error(`${id} 必須是整數`);
  }

  return value;
}

function readParameters() {
  return {
    survey_speed_alt:
      numberValue("survey_speed_alt"),

    survey_lead:
      numberValue("survey_lead"),

    survey_lead_damper:
      numberValue("survey_lead_damper"),

    survey_capture_radius:
      numberValue("survey_capture_radius"),

    survey_slip_radius:
      numberValue("survey_slip_radius"),

    return_speed:
      numberValue("return_speed"),
  };
}

function renderParameters(responseDocument) {
  const data = responseDocument.data;
  const parameters = data.parameters;

  for (
    const [name, value]
    of Object.entries(parameters)
  ) {
    const input = document
      .getElementById(name);

    if (input) {
      input.value = value;
    }
  }

  setText(
    "parameter-source",
    `參數來源：${data.source}`,
  );
}

function renderSystemStatus(document) {
  const data = document.result.data;

  setText(
    "system-status",
    data.status,
  );

  setText(
    "optimizer-status",
    data.optimizer?.status
      || "unavailable",
  );

  const best = data.best || {};

  setText(
    "best-objective",
    best.objective_mean,
  );

  setText(
    "best-duration",
    best.mission_duration_mean,
  );

  setText(
    "best-runs",
    best.successful_runs,
  );

  setText(
    "best-signature",
    best.parameter_signature,
  );
}

function renderExperimentStatus(document) {
  const service =
    document.result.service.data;

  setText(
    "experiment-status",
    service.status,
  );

  const active =
    service.active === true;

  element("single-start").disabled =
    active;

  element("repeat-start").disabled =
    active;

  element("experiment-stop").disabled =
    !active;
}

function renderAutopilotStatus(document) {
  const data =
    document.result?.data || {};

  setText(
    "autopilot-status",
    data.status || "unknown",
  );
}

async function refreshDashboard() {
  if (state.refreshing) {
    return;
  }

  state.refreshing = true;

  try {
    const [
      system,
      experiment,
      current,
    ] = await Promise.all([
      apiAction("get_status"),
      apiAction("experiment_status"),
      apiAction("get_current_parameters"),
    ]);

    renderSystemStatus(system);
    renderExperimentStatus(experiment);
    renderParameters(current);

    try {
      const autopilot =
        await apiAction(
          "autopilot_status"
        );

      renderAutopilotStatus(
        autopilot
      );
    } catch (error) {
      setText(
        "autopilot-status",
        "unavailable",
      );

      writeLog(
        `Autopilot 狀態：${error.message}`,
        "error",
      );
    }

    setApiStatus(true);

    writeLog(
      "Dashboard 狀態已更新",
      "success",
    );
  } catch (error) {
    setApiStatus(false);

    writeLog(
      error.message,
      "error",
    );
  } finally {
    state.refreshing = false;
  }
}

async function runAction(
  action,
  values,
  successMessage,
) {
  try {
    writeLog(`執行：${action}`);

    const result =
      await apiAction(action, values);

    writeLog(
      successMessage,
      "success",
    );

    await refreshDashboard();

    return result;
  } catch (error) {
    writeLog(
      `${action}：${error.message}`,
      "error",
    );

    window.alert(error.message);

    return null;
  }
}

function experimentSettings() {
  return {
    parameters: readParameters(),
    warp: integerValue("warp"),
    timeout: integerValue("timeout"),
  };
}

function drawMissionPlaceholder() {
  const canvas =
    element("mission-view");

  const context =
    canvas.getContext("2d");

  const width = canvas.width;
  const height = canvas.height;

  context.clearRect(
    0,
    0,
    width,
    height,
  );

  context.fillStyle = "#050d14";

  context.fillRect(
    0,
    0,
    width,
    height,
  );

  context.strokeStyle = "#162c3a";
  context.lineWidth = 1;

  for (
    let x = 0;
    x <= width;
    x += 50
  ) {
    context.beginPath();
    context.moveTo(x, 0);
    context.lineTo(x, height);
    context.stroke();
  }

  for (
    let y = 0;
    y <= height;
    y += 50
  ) {
    context.beginPath();
    context.moveTo(0, y);
    context.lineTo(width, y);
    context.stroke();
  }

  context.fillStyle = "#8da5b6";
  context.font =
    "20px system-ui";

  context.textAlign = "center";

  context.fillText(
    "等待 MOOS 即時位置與 waypoint 資料",
    width / 2,
    height / 2,
  );
}

element(
  "refresh-button"
).addEventListener(
  "click",
  refreshDashboard,
);

element(
  "prepare-button"
).addEventListener(
  "click",
  async () => {
    const result =
      await runAction(
        "prepare_parameters",
        {
          parameters:
            readParameters(),
        },
        "參數驗證成功，candidate 已建立",
      );

    if (result) {
      writeLog(
        result.data.candidate_path,
        "success",
      );
    }
  },
);

element(
  "single-start"
).addEventListener(
  "click",
  () => {
    runAction(
      "experiment_start",
      experimentSettings(),
      "單次實驗已開始",
    );
  },
);

element(
  "repeat-start"
).addEventListener(
  "click",
  () => {
    const repeats =
      integerValue("repeats");

    runAction(
      "repeat_start",
      {
        ...experimentSettings(),

        repeats,

        max_failures:
          integerValue(
            "max-failures"
          ),

        min_repeats: repeats,
      },
      "重複實驗已開始",
    );
  },
);

element(
  "experiment-stop"
).addEventListener(
  "click",
  () => {
    if (
      window.confirm(
        "確定停止目前實驗？"
      )
    ) {
      runAction(
        "experiment_stop",
        {},
        "目前實驗已停止",
      );
    }
  },
);

element(
  "recover-button"
).addEventListener(
  "click",
  () => {
    if (
      window.confirm(
        "確定執行安全復原與程序清理？"
      )
    ) {
      runAction(
        "recover",
        {},
        "安全復原完成",
      );
    }
  },
);

element(
  "optimizer-start"
).addEventListener(
  "click",
  () => {
    runAction(
      "optimizer_start",
      {
        max_candidates:
          integerValue(
            "max-candidates"
          ),

        warp:
          integerValue("warp"),

        timeout:
          integerValue("timeout"),
      },
      "Optimizer 已啟動",
    );
  },
);

element(
  "optimizer-pause"
).addEventListener(
  "click",
  () => {
    runAction(
      "optimizer_pause",
      {},
      "Optimizer 暫停請求已送出",
    );
  },
);

element(
  "optimizer-resume"
).addEventListener(
  "click",
  () => {
    runAction(
      "optimizer_resume",
      {
        max_candidates:
          integerValue(
            "max-candidates"
          ),

        warp:
          integerValue("warp"),

        timeout:
          integerValue("timeout"),
      },
      "Optimizer 已繼續",
    );
  },
);

element(
  "optimizer-stop"
).addEventListener(
  "click",
  () => {
    if (
      window.confirm(
        "確定停止 Optimizer？"
      )
    ) {
      runAction(
        "optimizer_stop",
        {},
        "Optimizer 停止請求已送出",
      );
    }
  },
);

element(
  "autopilot-start"
).addEventListener(
  "click",
  () => {
    runAction(
      "autopilot_start",
      {
        max_cycles:
          integerValue(
            "max-cycles"
          ),
      },
      "Autopilot 已啟動",
    );
  },
);

element(
  "autopilot-pause"
).addEventListener(
  "click",
  () => {
    runAction(
      "autopilot_pause",
      {},
      "Autopilot 已暫停",
    );
  },
);

element(
  "autopilot-resume"
).addEventListener(
  "click",
  () => {
    runAction(
      "autopilot_resume",
      {},
      "Autopilot 已繼續",
    );
  },
);

element(
  "autopilot-stop"
).addEventListener(
  "click",
  () => {
    if (
      window.confirm(
        "確定停止 Autopilot？"
      )
    ) {
      runAction(
        "autopilot_stop",
        {},
        "Autopilot 已停止",
      );
    }
  },
);

element(
  "emergency-stop"
).addEventListener(
  "click",
  () => {
    const confirmation =
      window.prompt(
        "緊急停止所有受控程序。\n"
        + "請輸入 EMERGENCY_STOP 確認："
      );

    if (
      confirmation
      === "EMERGENCY_STOP"
    ) {
      runAction(
        "emergency_stop",
        {
          confirmation:
            "EMERGENCY_STOP",
        },
        "Emergency Stop 已執行",
      );
    } else if (
      confirmation !== null
    ) {
      window.alert(
        "確認文字不正確，已取消"
      );
    }
  },
);

async function parseNaturalCommand(command) {
  const response = await fetch(
    "/api/natural-language",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        command,
      }),
    },
  );

  let parsed;

  try {
    parsed = await response.json();
  } catch {
    throw new Error(
      "自然語言 API 沒有回傳有效 JSON"
    );
  }

  if (!response.ok || !parsed.ok) {
    throw new Error(
      parsed.error
      || "自然語言解析失敗"
    );
  }

  return parsed;
}

function naturalResultSummary(
  action,
  result,
) {
  if (
    action
    === "get_current_parameters"
  ) {
    return (
      "目前參數："
      + JSON.stringify(
        result.data.parameters
      )
    );
  }

  if (action === "get_status") {
    return (
      "目前系統狀態："
      + result.result.data.status
    );
  }

  if (action === "get_best") {
    const best =
      result.result.data;

    return (
      "目前最佳 objective："
      + (
        best.objective_mean
        ?? "NR"
      )
    );
  }

  if (
    action
    === "experiment_status"
  ) {
    return (
      "目前實驗狀態："
      + result.result.service.data.status
    );
  }

  if (
    action
    === "autopilot_status"
  ) {
    return (
      "Autopilot 狀態："
      + (
        result.result.data.status
        ?? "unknown"
      )
    );
  }

  if (
    action
    === "prepare_parameters"
  ) {
    return (
      "Candidate："
      + result.data.candidate_path
    );
  }

  return "";
}

async function handleNaturalCommand() {
  const input =
    element("natural-command");

  const command =
    input.value.trim();

  if (!command) {
    window.alert(
      "請先輸入自然語言指令"
    );

    return;
  }

  writeLog(
    `自然語言輸入：${command}`
  );

  let parsed;

  try {
    parsed =
      await parseNaturalCommand(
        command
      );
  } catch (error) {
    writeLog(
      `自然語言解析失敗：${error.message}`,
      "error",
    );

    window.alert(error.message);
    return;
  }

  writeLog(
    `解析結果：${parsed.message}`,
    parsed.needs_clarification
      ? "error"
      : "success",
  );

  if (parsed.needs_clarification) {
    window.alert(parsed.message);
    return;
  }

  if (!parsed.action_request) {
    window.alert(
      "解析結果沒有可執行的 Action"
    );

    return;
  }

  const {
    action,
    ...values
  } = parsed.action_request;

  if (
    parsed.risk === "critical"
  ) {
    const token =
      window.prompt(
        "這是高風險動作。\n"
        + "請輸入 EMERGENCY_STOP 確認："
      );

    if (
      token !== "EMERGENCY_STOP"
    ) {
      writeLog(
        "Emergency Stop 已取消"
      );

      return;
    }

    values.confirmation =
      "EMERGENCY_STOP";
  } else if (
    parsed.requires_confirmation
  ) {
    const preview =
      JSON.stringify(
        parsed.action_request,
        null,
        2,
      );

    const accepted =
      window.confirm(
        `${parsed.message}\n\n`
        + "即將執行：\n"
        + preview
        + "\n\n確定執行？"
      );

    if (!accepted) {
      writeLog(
        "使用者取消執行"
      );

      return;
    }
  }

  const result =
    await runAction(
      action,
      values,
      `${parsed.message}，執行完成`,
    );

  if (!result) {
    return;
  }

  if (values.parameters) {
    for (
      const [name, value]
      of Object.entries(
        values.parameters
      )
    ) {
      const field =
        document.getElementById(name);

      if (field) {
        field.value = value;
      }
    }
  }

  if (
    action
    === "prepare_parameters"
  ) {
    setText(
      "parameter-source",
      "參數來源：自然語言準備的 candidate",
    );
  }

  if (
    action
    === "experiment_start"
    && values.parameters
  ) {
    setText(
      "parameter-source",
      "參數來源：本次自然語言實驗",
    );
  }

  const summary =
    naturalResultSummary(
      action,
      result,
    );

  if (summary) {
    writeLog(
      summary,
      "success",
    );
  }

  input.value = "";
}

element(
  "natural-send"
).addEventListener(
  "click",
  handleNaturalCommand,
);

element(
  "natural-command"
).addEventListener(
  "keydown",
  (event) => {
    if (event.key === "Enter") {
      element(
        "natural-send"
      ).click();
    }
  },
);

drawMissionPlaceholder();
refreshDashboard();


// NATIVE_VIEWER_UI_V1

function viewerRequestId() {
  const randomPart = Math.random()
    .toString(16)
    .slice(2, 10);

  return (
    "viewer-" +
    Date.now().toString() +
    "-" +
    randomPart
  );
}


async function sendViewerAction(action) {
  const response = await fetch(
    "/api/action",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        request_id: viewerRequestId(),
        action,
      }),
    }
  );

  const responseDocument = await response.json();

  if (!response.ok || !responseDocument.ok) {
    throw new Error(
      responseDocument.error ||
      responseDocument.result?.service?.error ||
      responseDocument.result?.service?.data?.error ||
      "Viewer 動作失敗"
    );
  }

  return responseDocument;
}


function viewerServiceData(responseDocument) {
  return (
    responseDocument?.result?.service?.data ||
    null
  );
}


function renderViewer(responseDocument) {
  const data = viewerServiceData(responseDocument);

  const statusElement =
    document.getElementById("viewer-status");

  const frame =
    document.getElementById("moos-viewer-frame");

  const placeholder =
    document.getElementById("viewer-placeholder");

  if (!statusElement || !frame || !placeholder) {
    return;
  }

  if (window.MoosViewerControls) {
    const shell = document.getElementById("viewer-shell");
    window.MoosViewerControls.attach(frame, shell).update(data);
    statusElement.textContent = data?.status || "unknown";
    placeholder.hidden = data?.active === true;
    return;
  }

  const status = data?.status || "unknown";
  const active = data?.active === true;

  statusElement.textContent = status;

  if (active) {
    placeholder.hidden = true;

    const viewerUrl =
      data.url || frame.dataset.src;

    if (
      viewerUrl &&
      frame.getAttribute("src") !== viewerUrl
    ) {
      frame.setAttribute("src", viewerUrl);
    }
  } else {
    frame.removeAttribute("src");
    placeholder.hidden = false;

    placeholder.textContent =
      "Viewer 尚未啟動。請先啟動單次實驗，" +
      "再按「開啟 Viewer」。";
  }
}


async function handleViewerAction(action) {
  const statusElement =
    document.getElementById("viewer-status");

  if (statusElement) {
    statusElement.textContent = "處理中";
  }

  try {
    const responseDocument =
      await sendViewerAction(action);

    renderViewer(responseDocument);
  } catch (error) {
    if (statusElement) {
      statusElement.textContent = "error";
    }

    window.alert(error.message);
  }
}


function setupNativeViewer() {
  const startButton =
    document.getElementById("viewer-start");

  const restartButton =
    document.getElementById("viewer-restart");

  const stopButton =
    document.getElementById("viewer-stop");

  const fullscreenButton =
    document.getElementById("viewer-fullscreen");

  const viewerShell =
    document.getElementById("viewer-shell");

  if (
    !startButton ||
    !restartButton ||
    !stopButton ||
    !fullscreenButton ||
    !viewerShell
  ) {
    return;
  }

  startButton.addEventListener(
    "click",
    () => handleViewerAction("viewer_start")
  );

  restartButton.addEventListener(
    "click",
    () => handleViewerAction("viewer_restart")
  );

  stopButton.addEventListener(
    "click",
    () => handleViewerAction("viewer_stop")
  );

  fullscreenButton.addEventListener(
    "click",
    async () => {
      try {
        await viewerShell.requestFullscreen();
      } catch (error) {
        window.alert(
          "無法進入全螢幕：" + error.message
        );
      }
    }
  );

  handleViewerAction("viewer_status");
}


if (document.readyState === "loading") {
  document.addEventListener(
    "DOMContentLoaded",
    setupNativeViewer,
  );
} else {
  setupNativeViewer();
}
/* MOOS_LOG_STATS_V1_BEGIN */
;
(() => {
  "use strict";
  if (window.__moosLogStatsV1) return;
  window.__moosLogStatsV1 = true;

  const originalFetch = window.fetch.bind(window);
  const names = {
    get_log_datasets: "日誌資料集",
    get_log_summary: "航行與旗標統計",
    get_log_quality: "日誌品質",
    get_log_contacts: "目標船模式事件",
  };
  const issues = {
    position_speed_above_screening_reference: "座標推算速度超過篩查門檻",
    navigation_gaps: "導航資料有長間隔",
    navigation_coverage_below_screening_reference: "導航觀測涵蓋率低於參考值",
    coordinates_outside_configured_screening_square: "座標超過設定的篩查方框",
    quality_report_missing: "缺少品質報告",
    activity_interval_right_censored: "旗標有效區間缺少結束回報",
  };

  let panel, reply, heading, cards, tableBox, notes, raw;
  let selector, ownInput, groupInput, contactInput;
  let summaryData = null;

  function node(tag, text, className) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = String(text);
    if (className) n.className = className;
    return n;
  }

  function value(v) {
    if (v === null || v === undefined || v === "") return "NR";
    if (typeof v === "number") {
      return Number.isFinite(v)
        ? new Intl.NumberFormat("zh-TW", {
            maximumFractionDigits: 3,
          }).format(v)
        : "NR";
    }
    if (Array.isArray(v)) {
      return v.length
        ? v.map(x => issues[x] || x).join("；")
        : "未列出問題";
    }
    if (typeof v === "boolean") return v ? "是" : "否";
    return ({
      review_required: "需核對",
      screening_passed: "篩查未觸發，仍待定位驗證",
    })[v] || String(v);
  }

  function total(data, field) {
    const rows = data.rows || [];
    if (
      data.truncated || !rows.length ||
      !rows.every(r =>
        typeof r[field] === "number" &&
        Number.isFinite(r[field])
      )
    ) return null;
    return rows.reduce((s, r) => s + r[field], 0);
  }

  function card(title, content, note) {
    const c = node("article", undefined, "log-stat-card");
    c.append(
      node("h3", title),
      node("p", content, "log-stat-value"),
      node("p", note, "log-stat-note")
    );
    return c;
  }

  function renderCards(data) {
    cards.replaceChildren();
    const rows = data.rows || [];
    const one =
      rows.length === 1 && !data.truncated ? rows[0] : {};
    const flag =
      data.analysis_settings?.activity_label || "指定作業旗標";

    cards.append(
      card(
        "座標折線合計（待驗證）",
        value(total(data, "raw_gap_limited_track_km")) + " km",
        "原始座標計算值；真實航程尚未確認。"
      ),
      card(
        "旗標時間加總",
        value(total(data, "activity_observed_minutes")) + " 船·min",
        flag + "；各紀錄／各船時間之和，未去除跨紀錄重疊。"
      ),
      card(
        "旗標期間矩形範圍",
        value(one.activity_bbox_rectangle_km2) + " km²",
        rows.length === 1
          ? "外接矩形範圍；實際覆蓋面積尚未確認。"
          : "多筆範圍保留於表格，重疊面積未直接相加。"
      ),
      card(
        "已確認 encounter／避碰動作",
        value(one.encounter_count) + " / " +
          value(one.actual_avoidance_maneuver_count),
        "依序為遭遇／實際動作；模式區間另列於表格。"
      )
    );
  }

  function makeTable(columns, rows) {
    const t = node("table");
    const head = node("thead");
    const tr = node("tr");
    const body = node("tbody");

    columns.forEach(([field, title]) =>
      tr.append(node("th", title))
    );
    head.append(tr);

    rows.forEach(r => {
      const row = node("tr");
      columns.forEach(([field]) => {
        let v = r[field];
        if (
          field === "navigation_coverage_fraction" &&
          typeof v === "number"
        ) v *= 100;
        row.append(node("td", value(v)));
      });
      body.append(row);
    });

    t.append(head, body);
    return t;
  }

  function receive(result) {
    if (!result || !names[result.action]) return;
    ensureUI();

    if (!result.ok) {
      reply.textContent =
        "日誌查詢失敗：" + (result.error || "未回傳結果");
      return;
    }

    const data = result.data || {};
    const rows = data.rows || [];
    if (
      data.dataset_id &&
      [...selector.options].some(o => o.value === data.dataset_id)
    ) selector.value = data.dataset_id;

    const first = rows[0] || {};

    if (
      rows.length && !data.truncated &&
      result.action !== "get_log_datasets"
    ) {
      const ships = [
        ...new Set(rows.map(r => r.community).filter(Boolean))
      ];
      const groups = [
        ...new Set(rows.map(r => r.recording_group).filter(Boolean))
      ];
      ownInput.value = ships.length === 1 ? ships[0] : "";
      groupInput.value = groups.length === 1 ? groups[0] : "";

      if (result.action === "get_log_contacts") {
        const contacts = [
          ...new Set(rows.map(r => r.contact).filter(Boolean))
        ];
        contactInput.value =
          contacts.length === 1 ? contacts[0] : "";
      }
    }

    let explanation = names[result.action] + "：";

    if (result.action === "get_log_datasets") {
      const selected = selector.value;
      selector.replaceChildren(node("option", "請選擇資料集"));
      selector.options[0].value = "";

      (data.datasets || []).forEach(d => {
        const o = node(
          "option",
          (d.label || d.dataset_id) + "（" + d.dataset_id + "）"
        );
        o.value = d.dataset_id;
        selector.append(o);
      });

      selector.value = selected || (
        data.datasets?.length === 1
          ? data.datasets[0].dataset_id
          : ""
      );
      explanation += (
        (data.datasets || []).map(d => d.dataset_id).join("、")
        || "未登錄資料集"
      );

    } else if (
      rows.length === 1 &&
      result.action === "get_log_summary"
    ) {
      explanation +=
        first.community + "／" + first.recording_group +
        "；座標折線 " + value(first.raw_gap_limited_track_km) +
        " km（待驗證），旗標時間 " +
        value(first.activity_observed_minutes) +
        " min，矩形範圍 " +
        value(first.activity_bbox_rectangle_km2) +
        " km²，模式區間 " +
        value(first.merged_mode_interval_count) + "。";

    } else if (
      rows.length === 1 &&
      result.action === "get_log_contacts"
    ) {
      explanation +=
        first.community + " → " + first.contact +
        "／" + first.recording_group +
        "；原始模式事件 " +
        value(first.raw_mode_episode_count) +
        "，重疊合併後 " +
        value(first.overlap_merged_mode_interval_count) +
        "；實際遭遇 " + value(first.encounter_count) +
        "，實際避碰動作 " +
        value(first.actual_avoidance_maneuver_count) + "。";

    } else {
      explanation +=
        "已顯示 " + rows.length +
        " 筆；完整資料見下方統計表。";
    }

    reply.textContent = explanation;
    heading.textContent =
      names[result.action] + "｜" +
      (data.label || "已登錄資料集") +
      "｜更新 " + new Date().toLocaleTimeString("zh-TW") +
      (
        data.total_rows !== undefined
          ? "｜顯示 " + rows.length + " / " +
            data.total_rows + " 筆"
          : ""
      );

    if (result.action === "get_log_summary") {
      summaryData = data;
      renderCards(data);
    } else if (
      summaryData &&
      (
        (data.dataset_id &&
          data.dataset_id !== summaryData.dataset_id) ||
        (data.summary_path &&
          data.summary_path !== summaryData.summary_path)
      )
    ) {
      summaryData = null;
      cards.replaceChildren();
    }

    const common = [
      ["recording_group", "紀錄組"],
      ["community", "船隻"],
    ];
    const columns = {
      get_log_datasets: [
        ["dataset_id", "資料集"],
        ["label", "說明"],
        ["report_available", "報告可用"],
      ],
      get_log_summary: [
        ...common,
        ["raw_gap_limited_track_km", "座標折線 km（待驗證）"],
        ["activity_observed_minutes", "旗標時間 min"],
        ["activity_bbox_rectangle_km2", "矩形範圍 km²"],
        ["merged_mode_interval_count", "模式區間"],
        ["encounter_count", "已確認遭遇"],
        ["actual_avoidance_maneuver_count", "已確認避碰動作"],
        ["review_status", "品質"],
      ],
      get_log_quality: [
        ...common,
        ["review_status", "品質"],
        ["navigation_coverage_fraction", "導航觀測涵蓋率 %"],
        ["quality_issues", "品質註記"],
        ["warnings", "其他註記"],
      ],
      get_log_contacts: [
        ...common,
        ["contact", "目標船"],
        ["raw_mode_episode_count", "原始模式事件"],
        ["overlap_merged_mode_interval_count", "重疊合併後區間"],
        ["sensitivity_gap_1s_interval_count", "1秒間隔參考"],
        ["sensitivity_gap_3s_interval_count", "3秒間隔參考"],
        ["encounter_count", "已確認遭遇"],
        ["actual_avoidance_maneuver_count", "已確認避碰動作"],
      ],
    };

    tableBox.replaceChildren(makeTable(
      columns[result.action],
      result.action === "get_log_datasets"
        ? data.datasets || []
        : rows
    ));

    notes.replaceChildren();

    if (summaryData) {
      const groups = [
        ...new Set(
          (summaryData.rows || []).map(r => r.recording_group)
        )
      ].join("、");
      const ships = [
        ...new Set(
          (summaryData.rows || []).map(r => r.community)
        )
      ].join("、");

      notes.append(node(
        "p",
        "上方統計卡範圍：" + summaryData.dataset_id +
        "；" + groups + "；船隻 " + ships +
        (
          summaryData.truncated
            ? "（資料未全部回傳，加總顯示 NR）"
            : ""
        )
      ));
    }

    Object.values(data.definitions || {}).forEach(v =>
      notes.append(node("p", v))
    );
    if (data.empty_result_meaning && !rows.length) {
      notes.append(node("p", data.empty_result_meaning));
    }
    if (data.summary_path) {
      notes.append(node("p", "報告來源：" + data.summary_path));
    }

    raw.textContent = JSON.stringify(result, null, 2);
  }

  async function requestRead(action) {
    const request = {action};

    if (action !== "get_log_datasets") {
      if (!selector.value) {
        reply.textContent = "請先選擇資料集。";
        return;
      }
      request.dataset = selector.value;
      if (ownInput.value.trim()) {
        request.community = ownInput.value.trim();
      }
      if (groupInput.value.trim()) {
        request.recording_group = groupInput.value.trim();
      }
      if (
        action === "get_log_contacts" &&
        contactInput.value.trim()
      ) {
        request.contact = contactInput.value.trim();
      }
    }

    reply.textContent = "正在查詢日誌資料…";

    try {
      const response = await originalFetch("/api/action", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(request),
      });
      receive(await response.json());
    } catch (e) {
      reply.textContent = "查詢失敗：" + e.message;
    }
  }

  function ensureUI() {
    if (panel) return;

    const natural = [
      ...document.querySelectorAll("h2")
    ].find(h =>
      h.textContent.includes("自然語言控制")
    )?.closest("section,article");

    const chat = node("div", undefined, "log-chat-answer");
    chat.id = "log-chat-answer";
    chat.append(node("strong", "日誌查詢回覆"));

    reply = node(
      "p",
      "日誌指令執行後，中文摘要會顯示在這裡。"
    );

    const jump = node("button", "查看日誌統計區");
    jump.type = "button";
    jump.addEventListener("click", () =>
      panel.scrollIntoView({
        behavior: "smooth",
        block: "start",
      })
    );
    chat.append(reply, jump);

    panel = node(
      "section", undefined, "panel log-stats-panel"
    );
    panel.id = "log-stats-panel";
    panel.append(node("h2", "日誌統計與分析"));

    const controls = node(
      "div", undefined, "log-stats-controls"
    );
    const label = node("label", "資料集 ");
    selector = node("select");
    selector.setAttribute("aria-label", "日誌資料集");
    label.append(selector);
    controls.append(label);

    function filter(title, placeholder) {
      const l = node("label", title + " ");
      const input = node("input");
      input.type = "text";
      input.value = "";
      input.placeholder = placeholder;
      input.setAttribute("aria-label", title);
      l.append(input);
      controls.append(l);
      return input;
    }

    ownInput = filter("船隻", "js1；留空全部");
    groupInput = filter(
      "紀錄組", "exp_20260416_0322；留空全部"
    );
    contactInput = filter(
      "目標船", "js2；僅用於模式事件查詢"
    );

    selector.addEventListener("change", () => {
      ownInput.value = "";
      groupInput.value = "";
      contactInput.value = "";
    });

    [
      ["查看統計", "get_log_summary"],
      ["品質問題", "get_log_quality"],
      ["模式事件", "get_log_contacts"],
      ["更新資料集", "get_log_datasets"],
    ].forEach(([title, action]) => {
      const b = node("button", title);
      b.type = "button";
      b.addEventListener("click", () => requestRead(action));
      controls.append(b);
    });

    panel.append(
      controls,
      node(
        "p",
        "按鈕使用上方篩選條件；船隻與紀錄組留空表示全部。" +
        "自然語言查詢也會更新這個面板。"
      )
    );

    heading = node("p", "尚未查詢", "log-stats-heading");
    cards = node("div", undefined, "log-stat-cards");
    tableBox = node("div", undefined, "log-stats-table");
    notes = node("div", undefined, "log-stats-notes");

    const details = node("details");
    raw = node("pre");
    details.append(
      node("summary", "查看原始回應與來源"),
      raw
    );

    panel.append(
      heading, cards, tableBox, notes, details
    );

    if (natural) {
      natural.append(chat);
      natural.insertAdjacentElement("afterend", panel);
    } else {
      const target =
        document.querySelector("main") || document.body;
      target.append(chat, panel);
    }
  }

  window.fetch = async function (...args) {
    const response = await originalFetch(...args);
    try {
      const input = args[0];
      const url = new URL(
        typeof input === "string"
          ? input
          : input.url || String(input),
        location.href
      );
      if (
        url.origin === location.origin &&
        url.pathname === "/api/action"
      ) {
        response.clone().json()
          .then(receive)
          .catch(error =>
            console.error("日誌結果顯示失敗", error)
          );
      }
    } catch (_) {}
    return response;
  };

  // DATASET_MANAGER_STATS_BRIDGE_V1
  window.addEventListener(
    "moos-dataset-ready",
    async event => {
      try {
        ensureUI();
        await requestRead("get_log_datasets");

        if (
          ![...selector.options].some(
            option => option.value === event.detail
          )
        ) return;

        selector.value = event.detail;
        ownInput.value = "";
        groupInput.value = "";
        contactInput.value = "";

        await requestRead("get_log_summary");

      } catch (error) {
        console.error(error);
      }
    }
  );

  async function boot() {
    ensureUI();
    await requestRead("get_log_datasets");
    if (selector.value) {
      await requestRead("get_log_summary");
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener(
      "DOMContentLoaded", boot, {once: true}
    );
  } else {
    boot();
  }
})();
/* MOOS_LOG_STATS_V1_END */
/* DATASET_MANAGER_UI_V1_BEGIN */
;
(() => {
  "use strict";

  if (window.__moosDatasetManagerV1) return;
  window.__moosDatasetManagerV1 = true;

  const suffix =
    /\.(alog|_moos|_bhv|moos|bhv|blog|xlog|ylog)$/i;

  function el(tag, text) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    return n;
  }

  let panel, message, entries, locationText;
  let selectedText, identifier, label, flag, flagValue;
  let picked = [];
  let localSource = "";
  let busy = false;
  let timer;
  let completed = "";

  async function api(action, extra = {}) {
    const response = await fetch("/api/workspace", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Moos-Workspace": "1",
      },
      body: JSON.stringify({action, ...extra}),
    });

    const result = await response.json();

    if (!result.ok) {
      throw new Error(result.error || "操作失敗");
    }

    return result.data;
  }

  function remember(id) {
    localStorage.setItem("moos.dataset.import.v1", id);
  }

  async function poll(id) {
    clearTimeout(timer);

    try {
      const data = await api("status", {dataset: id});

      message.textContent =
        `${id}｜${data.status}｜${data.stage}` +
        (
          data.error
            ? `｜${data.error}；程序紀錄：` +
              `dashboard/logs/dataset_imports/${id}/worker.log`
            : ""
        );

      if (["queued", "running"].includes(data.status)) {
        timer = setTimeout(() => poll(id), 3000);

      } else if (
        data.status === "complete" &&
        completed !== id
      ) {
        completed = id;

        window.dispatchEvent(
          new CustomEvent("moos-dataset-ready", {
            detail: id,
          })
        );
      }

    } catch (error) {
      message.textContent = error.message;
    }
  }

  async function browse(path = "") {
    const data = await api("browse", {path});

    locationText.textContent =
      data.path || "這台 Dashboard 主機上的可選位置";

    entries.replaceChildren();

    if (data.path) {
      button(
        entries,
        "上一層",
        () => browse(data.parent)
      );

      button(
        entries,
        "選擇這個資料夾",
        () => selectLocal(data.path)
      );
    }

    for (const item of data.entries) {
      const row = el("div");

      button(
        row,
        (item.directory ? "📁 " : "📄 ") + item.name,
        () => (
          item.directory
            ? browse(item.path)
            : selectLocal(item.path)
        )
      );

      entries.append(row);
    }

    if (data.truncated) {
      entries.append(el(
        "p",
        "此層超過 500 筆，請改用下方完整路徑選擇。"
      ));
    }
  }

  function selectLocal(path) {
    if (busy) return;

    localSource = path;
    picked = [];

    selectedText.textContent =
      "已選擇主機來源：" + path +
      "；開始後會複製並保留來源。";
  }

  function button(parent, title, callback) {
    const b = el("button", title);
    b.type = "button";

    b.addEventListener("click", async () => {
      try {
        await callback();
      } catch (error) {
        message.textContent = error.message;
      }
    });

    parent.append(b);
    return b;
  }

  function input(parent, title, initial) {
    const l = el("label", title + " ");
    const n = el("input");
    n.value = initial;

    l.append(n);
    parent.append(l);

    return n;
  }

  async function start() {
    if (busy) return;

    if (!localSource && !picked.length) {
      throw new Error("請先選擇日誌檔案或資料夾");
    }

    const id = identifier.value.trim();
    const title = label.value.trim();
    const variable = flag.value.trim();
    const value = flagValue.value.trim();

    if (!/^[a-z][a-z0-9_-]{2,63}$/.test(id)) {
      throw new Error(
        "請填寫有效資料集 ID：" +
        "小寫字母開頭，長度 3～64"
      );
    }

    if (
      picked.length &&
      !picked.some(f => f.name.endsWith(".alog"))
    ) {
      throw new Error(
        "請選擇至少一份小寫副檔名 .alog 日誌"
      );
    }

    busy = true;
    let created = false;

    try {
      const files = [...picked];

      await api("create", {
        dataset: id,
        label: title,
        source: localSource || undefined,
        file_count: files.length,
      });

      created = true;
      remember(id);

      if (files.length) {
        const total = files.reduce(
          (sum, file) => sum + file.size,
          0
        );
        let sent = 0;

        for (const file of files) {
          let offset = 0;

          do {
            const length = Math.min(
              4 * 1024 * 1024,
              file.size - offset
            );

            const response = await fetch(
              "/api/log-chunk",
              {
                method: "POST",
                headers: {
                  "Content-Type":
                    "application/octet-stream",
                  "X-Moos-Workspace": "1",
                  "X-Dataset-ID": id,
                  "X-Log-Path": encodeURIComponent(
                    file.webkitRelativePath || file.name
                  ),
                  "X-File-Size": String(file.size),
                  "X-File-Offset": String(offset),
                },
                body: file.slice(
                  offset,
                  offset + length
                ),
              }
            );

            const result = await response.json();

            if (!result.ok) {
              throw new Error(
                result.error || "檔案傳送失敗"
              );
            }

            offset += length;
            sent += length;

            const percentage = total
              ? (sent / total * 100).toFixed(1)
              : 100;

            message.textContent =
              `傳送 ${file.name}｜${percentage}%`;

          } while (offset < file.size);
        }
      }

      await api("start", {
        dataset: id,
        active_var: variable,
        active_value: value,
      });

      identifier.value = "logs_" + Date.now();

      await poll(id);

    } catch (error) {
      message.textContent =
        error.message +
        (
          created
            ? "。資料已保留；若分析啟動失敗，" +
              "可按「重新分析已匯入資料」。"
            : ""
        );

    } finally {
      busy = false;
    }
  }

  function boot() {
    panel = el("section");
    panel.className = "panel";
    panel.id = "dataset-manager";

    panel.append(
      el("h2", "本機日誌匯入與分析"),
      el(
        "p",
        "來源不會被刪除。選取 .alog 與同名 ._moos、" +
        "行為設定檔可保留較完整的分析資訊。" +
        "資料夾名稱僅作紀錄分組；不自動判定實驗邊界。"
      )
    );

    const controls = el("div");
    controls.className = "log-stats-controls";

    identifier = input(
      controls,
      "新資料集 ID",
      "logs_" + Date.now()
    );
    label = input(
      controls,
      "顯示名稱",
      "新匯入日誌"
    );
    flag = input(
      controls,
      "作業旗標",
      "DEPLOY"
    );
    flagValue = input(
      controls,
      "有效值",
      "true"
    );

    panel.append(controls);

    const sourceBox = el("details");

    sourceBox.append(el(
      "summary",
      "方式一：瀏覽 Dashboard 主機上的檔案" +
      "（大型資料建議使用）"
    ));

    const pathBox = el("div");
    const pathInput = input(
      pathBox,
      "完整路徑",
      ""
    );

    button(
      pathBox,
      "瀏覽可選位置",
      () => browse("")
    );

    button(
      pathBox,
      "選擇輸入的路徑",
      () => selectLocal(pathInput.value.trim())
    );

    locationText = el("p");
    entries = el("div");
    entries.className = "dataset-browser";

    sourceBox.append(
      pathBox,
      locationText,
      entries
    );

    panel.append(sourceBox);

    const pickBox = el("div");
    pickBox.className = "log-stats-controls";

    for (const directory of [false, true]) {
      const picker = el("input");
      picker.type = "file";
      picker.multiple = true;
      picker.hidden = true;

      if (directory) {
        picker.setAttribute("webkitdirectory", "");
      } else {
        picker.accept =
          ".alog,._moos,._bhv,.moos,.bhv," +
          ".blog,.xlog,.ylog";
      }

      picker.addEventListener("change", () => {
        if (busy) return;

        picked = [...picker.files].filter(file => (
          suffix.test(file.name) &&
          !(file.webkitRelativePath || file.name)
            .split("/")
            .some(part => part.startsWith("."))
        ));

        localSource = "";

        const mib = (
          picked.reduce(
            (sum, file) => sum + file.size,
            0
          ) / 1024**2
        ).toFixed(1);

        selectedText.textContent =
          `已選擇 ${picked.length} 份 MOOS 檔案，` +
          `合計 ${mib} MiB；` +
          "檔案會傳送到 Dashboard 主機。";

        picker.value = "";
      });

      panel.append(picker);

      button(
        pickBox,
        directory
          ? "方式二：選擇電腦資料夾"
          : "方式二：選擇電腦檔案",
        () => {
          if (!busy) picker.click();
        }
      );
    }

    selectedText = el("p", "尚未選擇來源");
    message = el("p", "尚未開始");
    message.setAttribute("role", "status");

    panel.append(pickBox, selectedText);

    button(
      panel,
      "匯入並開始分析",
      start
    );

    button(
      panel,
      "重新分析已匯入資料",
      async () => {
        if (busy) return;

        const id = localStorage.getItem(
          "moos.dataset.import.v1"
        );

        if (!id) {
          throw new Error("沒有上一筆匯入工作");
        }

        await api("start", {
          dataset: id,
          active_var: flag.value.trim(),
          active_value: flagValue.value.trim(),
        });

        await poll(id);
      }
    );

    button(
      panel,
      "更新上一筆分析進度",
      () => {
        const id = localStorage.getItem(
          "moos.dataset.import.v1"
        );

        if (!id) {
          throw new Error("沒有上一筆匯入工作");
        }

        return poll(id);
      }
    );

    panel.append(
      message,
      el(
        "p",
        "分析結果會加入下方「日誌統計與分析」。" +
        "作業旗標時間不等於已確認的有效作業時間；" +
        "模式區間不等於實際遭遇／避碰次數。"
      )
    );

    const stats = document.getElementById(
      "log-stats-panel"
    );

    if (stats) {
      stats.before(panel);
    } else {
      (
        document.querySelector("main") ||
        document.body
      ).append(panel);
    }

    const previous = localStorage.getItem(
      "moos.dataset.import.v1"
    );

    if (previous) poll(previous);
  }

  if (document.readyState === "loading") {
    document.addEventListener(
      "DOMContentLoaded",
      boot,
      {once: true}
    );
  } else {
    boot();
  }
})();

/* DATASET_MANAGER_UI_V1_END */
/* MISSION_MANAGER_UI_V1_BEGIN */
;
(() => {
  "use strict";

  if (window.__missionManagerV1) return;
  window.__missionManagerV1 = true;

  function node(tag, text) {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    return n;
  }

  let selector, message, active;
  let id, label, points, home, timer;

  function button(parent, title, task) {
    const b = node("button", title);
    b.type = "button";

    b.addEventListener("click", async () => {
      b.disabled = true;

      try {
        await task();
      } catch (error) {
        message.textContent = error.message;
      } finally {
        b.disabled = false;
      }
    });

    parent.append(b);
  }

  function input(parent, title, initial) {
    const l = node("label", title + " ");
    const n = node("input");
    n.value = initial;

    l.append(n);
    parent.append(l);

    return n;
  }

  function setScope(identifier) {
    active.textContent =
      "目前執行任務：" + identifier;

    const custom =
      identifier !== "s1_alpha_headless";

    document.querySelectorAll(
      'button[id^="optimizer-"],' +
      'button[id^="autopilot-"]'
    ).forEach(button => {
      button.disabled = custom;
    });
  }

  async function preview() {
    const response = await apiAction(
      "get_mission",
      {mission_id: selector.value}
    );

    points.value = response.data.waypoints;
    home.value = response.data.return_point;
  }

  async function list() {
    const response = await apiAction(
      "list_missions"
    );

    selector.replaceChildren();

    for (const item of response.data.missions) {
      const option = node(
        "option",
        item.label + "（" + item.mission_id + "）"
      );
      option.value = item.mission_id;
      selector.append(option);
    }

    selector.value = response.data.selected;
    setScope(response.data.selected);

    await preview();
  }

  async function analysisProgress(dataset) {
    clearTimeout(timer);

    try {
      const response = await fetch(
        "/api/workspace",
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Moos-Workspace": "1",
          },
          body: JSON.stringify({
            action: "status",
            dataset,
          }),
        }
      );

      const result = await response.json();

      if (!result.ok) {
        throw new Error(result.error);
      }

      const data = result.data;

      message.textContent =
        "模擬結果統計｜" + data.stage +
        (data.error ? "｜" + data.error : "");

      if (data.status === "complete") {
        window.dispatchEvent(
          new CustomEvent(
            "moos-dataset-ready",
            {detail: dataset}
          )
        );

      } else if (
        ["queued", "running"].includes(data.status)
      ) {
        timer = setTimeout(
          () => analysisProgress(dataset),
          3000
        );
      }

    } catch (error) {
      message.textContent = error.message;
    }
  }

  const previousFetch =
    window.fetch.bind(window);

  window.fetch = async function (...args) {
    const response = await previousFetch(...args);

    try {
      const input = args[0];
      const url = new URL(
        typeof input === "string"
          ? input
          : input.url || String(input),
        location.href
      );

      if (
        url.origin === location.origin &&
        url.pathname === "/api/action"
      ) {
        response.clone().json().then(doc => {
          if (!doc.ok || !selector) return;

          if (
            ["create_mission", "select_mission"]
              .includes(doc.action)
          ) {
            const item = doc.data;

            if (
              ![...selector.options].some(
                option =>
                  option.value === item.mission_id
              )
            ) {
              const option = node(
                "option",
                item.label +
                "（" + item.mission_id + "）"
              );
              option.value = item.mission_id;
              selector.append(option);
            }

            if (doc.action === "select_mission") {
              selector.value = item.mission_id;
              setScope(item.mission_id);
              preview().catch(console.error);
              refreshDashboard().catch(console.error);
            }

            message.textContent =
              doc.action === "create_mission"
                ? "已建立任務：" + item.mission_id +
                  "；請切換後再執行。"
                : "已切換任務：" + item.mission_id;
          }

          if (
            doc.action === "analyze_experiment_logs"
          ) {
            analysisProgress(doc.data.dataset_id);
          }

        }).catch(console.error);
      }

    } catch (_) {}

    return response;
  };

  function boot() {
    const panel = node("section");
    panel.className = "panel";
    panel.id = "mission-manager";

    panel.append(node(
      "h2",
      "任務選擇與自訂航線"
    ));

    active = node(
      "p",
      "正在讀取目前任務"
    );
    panel.append(active);

    panel.append(node(
      "p",
      "目前介接器支援同一模擬場景下的航點任務與返航。" +
      "建立後保留為獨立版本；變更航線時另建任務 ID。"
    ));

    const controls = node("div");
    controls.className = "log-stats-controls";

    selector = node("select");
    selector.setAttribute(
      "aria-label",
      "模擬任務"
    );
    controls.append(selector);

    selector.addEventListener(
      "change",
      async () => {
        try {
          await preview();
          message.textContent =
            "目前僅預覽；按「切換任務」才會套用。";
        } catch (error) {
          message.textContent = error.message;
        }
      }
    );

    button(
      controls,
      "更新任務列表",
      list
    );

    button(
      controls,
      "切換任務",
      async () => {
        await apiAction(
          "select_mission",
          {mission_id: selector.value}
        );

        await list();
        await refreshDashboard();

        message.textContent =
          "已切換。請用原有「開始單次實驗」" +
          "或「開始重複實驗」操作。";
      }
    );

    panel.append(controls);

    const editor = node("div");
    editor.className = "log-stats-controls";

    id = input(
      editor,
      "新任務 ID",
      "survey_demo"
    );

    label = input(
      editor,
      "新任務名稱",
      "自訂航點展示"
    );

    points = input(
      editor,
      "航點 x,y:x,y",
      "0,-20:80,-20:80,-80:0,-80"
    );
    points.style.minWidth = "300px";

    home = input(
      editor,
      "返航點 x,y",
      "0,-20"
    );

    panel.append(editor);

    button(
      panel,
      "另存為新任務",
      async () => {
        const response = await apiAction(
          "create_mission",
          {
            mission_id: id.value.trim(),
            label: label.value.trim(),
            waypoints: points.value.trim(),
            return_point: home.value.trim(),
          }
        );

        await list();
        selector.value = response.data.mission_id;
        await preview();

        message.textContent =
          "已建立 " + response.data.mission_id +
          "，尚未切換；請按「切換任務」。";
      }
    );

    button(
      panel,
      "分析本次完成實驗",
      async () => {
        await apiAction(
          "analyze_experiment_logs"
        );
      }
    );

    message = node(
      "p",
      "任務切換須等待目前實驗結束。"
    );
    message.setAttribute("role", "status");

    panel.append(message);

    panel.append(node(
      "p",
      "自訂任務目前支援單次與重複實驗，結果排名分開儲存。" +
      "原始任務保留既有最佳化與 Autopilot；" +
      "自訂任務的這兩項功能尚未接入。"
    ));

    (
      document.querySelector("main") ||
      document.body
    ).prepend(panel);

    list().catch(error => {
      message.textContent = error.message;
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener(
      "DOMContentLoaded",
      boot,
      {once: true}
    );
  } else {
    boot();
  }
})();

/* MISSION_MANAGER_UI_V1_END */
