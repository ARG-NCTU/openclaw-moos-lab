(() => {
  "use strict";

  const root = document.getElementById("moos-chat-root");
  if (!root) return;

  const key = "moos-openclaw-chat-v1";
  const uid = () => crypto.randomUUID().replaceAll("-", "");
  const valid = value =>
    typeof value === "string" &&
    /^[a-f0-9]{32}$/.test(value);

  let state = {
    conversation_id: uid(),
    messages: [],
    pending: null,
  };

  try {
    const stored = JSON.parse(localStorage.getItem(key));

    if (
      stored &&
      valid(stored.conversation_id) &&
      Array.isArray(stored.messages)
    ) {
      state = stored;
      state.messages = stored.messages.filter(
        m => m &&
        ["user", "assistant"].includes(m.role) &&
        typeof m.text === "string" &&
        valid(m.id)
      ).slice(-80);

      if (!valid(state.pending)) {
        state.pending = null;
      }
    }
  } catch (_) {}

  root.innerHTML = `
    <div class="mc-header">
      <div>
        <h2>龍蝦聊天室</h2>
        <p>可以聊天、討論任務，也可以接續前文請龍蝦協助操作。</p>
      </div>
      <div class="mc-controls">
        <a href="/chat.html">放大聊天室</a>
        <button type="button" class="mc-new">新對話</button>
      </div>
    </div>
    <div class="mc-messages"
      role="log" aria-live="polite"></div>
    <div class="mc-state" role="status"></div>
    <form class="mc-form">
      <label class="mc-label" for="moos-chat-input">
        傳訊息給龍蝦
      </label>
      <textarea id="moos-chat-input"
        maxlength="6000" rows="3"
        placeholder="例如：我想試試慢一點的速度，你建議怎麼安排？"></textarea>
      <div class="mc-bottom">
        <span>Enter 送出 · Shift+Enter 換行</span>
        <button type="submit" class="mc-send">送出</button>
      </div>
    </form>`;

  const q = selector => root.querySelector(selector);
  const feed = q(".mc-messages");
  const input = q("textarea");
  const status = q(".mc-state");
  let busy = false;
  let liveCard = null;
  function showLiveTools(text) {
    if (!text) return;
    if (!liveCard) {
      liveCard = document.createElement("div");
      liveCard.className = "mc-message mc-assistant mc-tool-summary";
      feed.append(liveCard);
    }
    liveCard.textContent = "本輪工具結果（等待龍蝦回覆）\n" + text;
    feed.scrollTop = feed.scrollHeight;
  }

  function persist() {
    state.messages = state.messages.slice(-80);

    try {
      localStorage.setItem(key, JSON.stringify(state));
    } catch (_) {}
  }

  function render() {
    feed.replaceChildren();
    liveCard = null;

    const items = state.messages.length
      ? state.messages
      : [{
          role: "assistant",
          text: "你好！可以先跟我聊聊你想完成的任務。",
        }];

    for (const item of items) {
      const bubble = document.createElement("div");
      bubble.className = "mc-message mc-" + item.role;

      const name = document.createElement("strong");
      name.textContent =
        item.role === "user" ? "你" : "龍蝦";

      const text = document.createElement("div");
      text.textContent = item.text;

      bubble.append(name, text);
      if (typeof item.tool_summary === "string" && item.tool_summary) {
        const facts = document.createElement("div");
        facts.className = "mc-tool-summary";
        facts.textContent = "本輪工具結果（系統回執）\n" + item.tool_summary;
        bubble.append(facts);
      }
      if (typeof item.notice === "string" && item.notice) {
        const note = document.createElement("div");
        note.className = "mc-reply-notice";
        note.textContent = item.notice;
        bubble.append(note);
      }
      feed.append(bubble);
    }

    feed.scrollTop = feed.scrollHeight;
  }

  function setBusy(value) {
    busy = value;
    q(".mc-send").disabled = value;
    q(".mc-new").disabled = value;

    q(".mc-send").textContent = value
      ? "處理中…"
      : (state.pending ? "查詢回覆" : "送出");
  }

  async function post(body) {
    const controller = new AbortController();
    const timer = setTimeout(
      () => controller.abort(),
      12000
    );

    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(body),
        signal: controller.signal,
      });

      const result = await response.json();

      if (!response.ok || !result.ok) {
        const error = new Error(
          result.error || "聊天室 API 回傳錯誤"
        );

        error.rejected =
          response.status >= 400 &&
          response.status < 500;

        throw error;
      }

      return result;
    } finally {
      clearTimeout(timer);
    }
  }

  async function follow(id, first) {
    let result = first;
    setBusy(true);

    try {
      for (let count = 0; count < 1200; count++) {
        if (!result) {
          result = await post({
            op: "status",
            job_id: id,
          });
        }

        showLiveTools(result.tool_summary);
        if (
          !["queued", "running"].includes(
            result.status
          )
        ) {
          state.messages.push({
            id: uid(),
            role: "assistant",
            backend_job_id: id,
            text:
              result.reply ||
              result.error ||
              "這輪沒有文字回覆。",
            tool_summary: result.tool_summary || null,
            notice: result.notice || null,
          });

          state.pending = null;
          persist();
          render();

          status.textContent =
            result.status === "complete" ? "回覆完成" :
            result.status === "needs_reply" ? "請直接在這個聊天室繼續回覆" :
            "請先確認操作狀態與診斷日誌";

          return;
        }

        status.textContent =
          "OpenClaw 正在處理訊息；" +
          "首次載入模型可能需要較久時間。";

        await new Promise(
          resolve => setTimeout(resolve, 1500)
        );

        result = null;
      }

      throw new Error("等候時間較久");
    } catch (error) {
      status.textContent =
        "目前無法確認回覆：" +
        error.message +
        "。請重新整理以查詢同一則訊息，" +
        "勿重複送出操作。";
    } finally {
      setBusy(false);
    }
  }

  q("form").addEventListener(
    "submit",
    async event => {
      event.preventDefault();

      if (busy) return;

      if (state.pending) {
        await follow(state.pending);
        return;
      }

      const message = input.value.trim();
      if (!message) return;

      const id = uid();

      state.messages.push({
        id: uid(),
        role: "user",
        text: message,
      });

      state.pending = id;
      persist();
      render();

      input.value = "";
      setBusy(true);
      status.textContent = "正在送出訊息…";

      try {
        const first = await post({
          op: "send",
          request_id: id,
          conversation_id:
            state.conversation_id,
          message,
        });

        await follow(id, first);
      } catch (error) {
        if (error.rejected) {
          state.pending = null;
          persist();
          input.value = message;

          status.textContent =
            "訊息尚未受理：" + error.message;
        } else {
          status.textContent =
            "送出狀態未確認：" +
            error.message +
            "。請重新整理查詢，" +
            "勿直接重送操作。";
        }
      } finally {
        setBusy(false);
      }
    }
  );

  input.addEventListener("keydown", event => {
    if (
      event.key === "Enter" &&
      !event.shiftKey &&
      !event.isComposing &&
      event.keyCode !== 229
    ) {
      event.preventDefault();
      q("form").requestSubmit();
    }
  });

  q(".mc-new").addEventListener("click", () => {
    if (busy) return;

    state = {
      conversation_id: uid(),
      messages: [],
      pending: null,
    };

    persist();
    render();
    status.textContent = "已開啟新對話";
    input.focus();
  });

  window.moosChatApplyReply = result => {
    if (!result || !valid(result.job_id) || !result.reply) return;
    let item = state.messages.find(m => m.role === "assistant" && m.backend_job_id === result.job_id);
    if (item && item.text === result.reply && item.tool_summary === result.tool_summary) return;
    if (!item) {
      item = { id: uid(), role: "assistant", backend_job_id: result.job_id };
      state.messages.push(item);
    }
    Object.assign(item, {text: result.reply, tool_summary: result.tool_summary || null,
                         notice: result.notice || null});
    if (state.pending === result.job_id && result.status === "complete") state.pending = null;
    persist(); render();
  };

  // Rehydrate recent completed replies from the read-only chat status API.
  // This never sends a message, resumes an agent, or starts a mission.
  async function refreshStoredModelReplies() {
    if (busy || state.pending) return;
    const conversation = state.conversation_id;
    const ids = [...new Set(state.messages
      .filter(item => item.role === "assistant" && valid(item.backend_job_id))
      .map(item => item.backend_job_id))].slice(-8);
    let changed = false;
    for (const id of ids) {
      if (busy || state.pending || state.conversation_id !== conversation) return;
      try {
        const result = await post({ op: "status", job_id: id });
        if (busy || state.pending || state.conversation_id !== conversation) return;
        if (result.job_id !== id || result.conversation_id !== conversation ||
            result.status !== "complete" || result.reply_source !== "model" ||
            typeof result.reply !== "string" || !result.reply.trim()) continue;
        const item = state.messages.find(message =>
          message.role === "assistant" && message.backend_job_id === id);
        if (!item) continue;
        if (item.text !== result.reply || item.tool_summary !== (result.tool_summary || null) ||
            item.notice !== (result.notice || null)) {
          Object.assign(item, {text: result.reply, tool_summary: result.tool_summary || null,
                               notice: result.notice || null});
          changed = true;
        }
      } catch (_) {
        // Keep cached history intact when the server/job is unavailable.
      }
    }
    if (changed && !busy && !state.pending && state.conversation_id === conversation) {
      persist(); render();
    }
  }

  render();

  if (state.pending) {
    follow(state.pending);
  } else {
    refreshStoredModelReplies();
  }
})();
