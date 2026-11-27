(() => {
  'use strict';
  const root = document.getElementById('moos-chat-root');
  if (!root) return;
  const storageKey = 'moos-openclaw-chat-v1';
  const draftsKey = 'moos-chat-question-drafts-v1';
  const panel = document.createElement('section');
  panel.className = 'mc-questions';
  panel.setAttribute('aria-label', '龍蝦待回答問題');
  root.insertBefore(panel, root.querySelector('.mc-form'));
  let conversation = null, signature = '', sending = false, rows = [], timer = null;
  let drafts = {};
  try { drafts = JSON.parse(localStorage.getItem(draftsKey)) || {}; } catch (_) {}
  const saveDrafts = () => {
    try { localStorage.setItem(draftsKey, JSON.stringify(drafts)); } catch (_) {}
  };
  function element(tag, text, className) {
    const el = document.createElement(tag);
    if (text !== undefined) el.textContent = text;
    if (className) el.className = className;
    return el;
  }
  function currentConversation() {
    try {
      const state = JSON.parse(localStorage.getItem(storageKey));
      return /^[a-f0-9]{32}$/.test(state?.conversation_id) ? state.conversation_id : null;
    } catch (_) { return null; }
  }
  async function post(body) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 30000);
    try {
      const response = await fetch('/api/chat', {method:'POST',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify(body), signal:controller.signal});
      const result = await response.json();
      if (!response.ok || !result.ok) throw new Error(result.error || '問題同步失敗');
      return result;
    } finally { clearTimeout(timeout); }
  }
  function note(text) {
    let el = panel.querySelector('.mc-question-transport');
    if (!el) { el = element('p', '', 'mc-question-transport'); panel.prepend(el); }
    el.textContent = text;
  }
  function pendingFlag() {
    window.moosChatQuestionPending = rows.some(r => r.status === 'pending');
  }
  function render() {
    panel.replaceChildren();
    pendingFlag();
    if (!rows.length) return;
    panel.append(element('h3', '龍蝦的問題與你的回答'));
    for (const record of rows.slice(-12)) {
      const card = element('article', undefined, 'mc-question-card');
      card.append(element('strong', record.status === 'pending' ? '等待你回答' :
        ({answered:'已回答',cancelled:'已略過',expired:'已過期',unavailable:'原問題已不可用'}[record.status] || record.status)));
      if (!record.supported) {
        card.append(element('p', record.notice || '此問題需要原生安全介面。'));
        panel.append(card);
        continue;
      }
      const draftId = record.id + ':' + record.createdAtMs;
      if (!drafts[draftId]) drafts[draftId] = {};
      const editors = [];
      for (const question of record.questions) {
        const field = element('fieldset');
        field.append(element('legend', question.question));
        const qid = question.questionId;
        const draft = drafts[draftId][qid] || {values:[], other:''};
        drafts[draftId][qid] = draft;
        const labels = (question.options || []).map(o => o.label);
        const inputs = [];
        for (const option of question.options || []) {
          const label = element('label', undefined, 'mc-question-option');
          const input = element('input');
          input.type = question.multiSelect ? 'checkbox' : 'radio';
          input.name = record.id + ':' + qid;
          input.value = option.label;
          input.checked = draft.values.includes(option.label);
          input.addEventListener('change', () => {
            draft.values = inputs.filter(i => i.checked).map(i => i.value);
            saveDrafts();
          });
          inputs.push(input);
          const copy = element('span');
          copy.append(element('span', option.label));
          if (option.description) copy.append(element('small', option.description));
          label.append(input, copy);
          field.append(label);
        }
        let other = null;
        if (!labels.length || question.isOther) {
          const label = element('label', labels.length ? '或直接輸入你的回答' : '你的回答');
          other = element('textarea');
          other.rows = 2; other.maxLength = 4096; other.value = draft.other;
          other.addEventListener('input', () => {draft.other = other.value; saveDrafts();});
          label.append(other); field.append(label);
        }
        if (record.status !== 'pending') {
          for (const input of inputs) input.disabled = true;
          if (other) other.disabled = true;
          const values = record.answers?.answers?.[qid];
          if (Array.isArray(values)) field.append(element('p', '回答：' + values.join('、')));
        }
        editors.push({question, inputs, other});
        card.append(field);
      }
      if (record.status === 'pending') {
        const expires = element('p', undefined, 'mc-question-expiry');
        expires.dataset.expires = record.expiresAtMs;
        card.append(expires);
        if (record.answer_state === 'unknown' || record.answer_state === 'submitting') {
          card.append(element('p', '上一份答案送達狀態尚未確認；正在重新查詢，不會自動再送。'));
        } else {
          const send = element('button', '送出答案，繼續原對話'); send.type = 'button';
          const skip = element('button', '略過此問題'); skip.type = 'button';
          skip.title = '不等於停止任務；龍蝦會依既有需求處理略過結果。';
          send.addEventListener('click', async () => {
            const answers = {};
            for (const {question, inputs, other} of editors) {
              let selected = inputs.filter(i => i.checked).map(i => i.value);
              const custom = other?.value.trim();
              if (custom) selected = question.multiSelect ? [...selected, custom] : [custom];
              if (!selected.length) { note('請回答每一題後再送出。'); return; }
              answers[question.questionId] = selected;
            }
            await submit(record, 'answer', answers);
          });
          skip.addEventListener('click', () => submit(record, 'skip'));
          card.append(send, skip);
        }
      }
      panel.append(card);
    }
    updateExpiry();
  }
  function updateExpiry() {
    for (const el of panel.querySelectorAll('[data-expires]')) {
      const seconds = Math.max(0, Math.ceil((Number(el.dataset.expires)-Date.now())/1000));
      el.textContent = seconds ? `原問題剩餘約 ${seconds} 秒；選擇後仍需按「送出答案」。` : '原問題已到期，正在重新確認。';
      if (!seconds) for (const button of el.parentNode.querySelectorAll('button')) button.disabled = true;
    }
  }
  async function submit(record, action, answers) {
    if (sending) return;
    sending = true;
    for (const button of panel.querySelectorAll('button')) button.disabled = true;
    note('正在把回答送回原問題…');
    try {
      const result = await post({op:'question_answer', conversation_id:conversation,
        question_id:record.id, created_at_ms:record.createdAtMs, action, answers});
      if (result.status === 'confirmed') {
        delete drafts[record.id + ':' + record.createdAtMs]; saveDrafts();
        note('Gateway 已接受回答；等待原本那一輪繼續，未重送任務。');
      } else note('回答送達狀態待確認，請重新查詢；未自動重送。');
    } catch (error) {
      note('回答未確認：' + error.message + '。不會自動重送，請用下方重新查詢。');
    } finally {
      sending = false;
      signature = '';
      await refresh(true);
    }
  }
  async function refresh(force=false) {
    const conv = currentConversation();
    if (!conv) return;
    if (conv !== conversation) {conversation=conv; signature=''; rows=[];render();}
    const expected = conversation;
    try {
      const result = await post({op:'questions', conversation_id:expected, refresh:force});
      if (expected !== currentConversation()) return;
      const next = JSON.stringify(result.questions);
      if (next !== signature && !sending) {signature=next;rows=result.questions;render();}
      if (rows.some(r => r.answer_state === 'confirmed')) {
        const sync = await post({op:'question_sync', conversation_id:expected});
        if (expected === currentConversation() && sync.reply && window.moosChatApplyReply) {
          window.moosChatApplyReply(sync);
        }
      }
    } catch (error) {
      // A brand new conversation has no backend turn yet; do not show a false failure.
      let hasMessages=false;
      try {hasMessages=JSON.parse(localStorage.getItem(storageKey))?.messages?.length>0;} catch (_) {}
      if (hasMessages) note('提問同步暫時不可用：' + error.message);
    }
  }
  const refreshButton=element('button','重新查詢提問'); refreshButton.type='button';
  refreshButton.addEventListener('click',()=>refresh(true));
  const controls=element('div',undefined,'mc-question-tools');controls.append(refreshButton);
  root.insertBefore(controls,panel);
  root.querySelector('.mc-form').addEventListener('submit',event=>{
    if (window.moosChatQuestionPending) {
      event.preventDefault();event.stopImmediatePropagation();
      note('請先在問題卡片回答；一般訊息不會代替答案，也不會重送啟動指令。');
    }
  },true);
  root.querySelector('.mc-new').addEventListener('click',event=>{
    if (window.moosChatQuestionPending) {
      event.preventDefault();event.stopImmediatePropagation();
      note('此對話仍有待回答問題，請先回答或略過，避免遺失原對話。');
    }
  },true);
  async function tick() {
    await refresh();
    timer=setTimeout(tick,5000);
  }
  setInterval(updateExpiry,1000);
  tick();
})();
