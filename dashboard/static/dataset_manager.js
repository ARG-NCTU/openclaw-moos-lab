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
