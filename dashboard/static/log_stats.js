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
