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
