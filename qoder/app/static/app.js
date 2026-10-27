const state = {
  learner: localStorage.getItem("recallcoach.learner") || "同学",
  stats: null,
  memory: null,
  questions: [],
  ratings: {},
  sessionCourse: "",
  busy: false,
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

function escapeHtml(text) {
  return String(text ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toast(message, isError = false) {
  const node = $("#toast");
  node.textContent = message;
  node.classList.toggle("error", isError);
  node.classList.add("show");
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => node.classList.remove("show"), 3200);
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  let data = {};
  try {
    data = await response.json();
  } catch (error) {
    data = {};
  }
  if (!response.ok) {
    const detail = data.detail || `请求失败（HTTP ${response.status}）`;
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return data;
}

function jsonPost(path, body) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/* ------------------------------------------------------------------ tabs */
const TAB_META = {
  library: ["资料库", "导入课程笔记，建立可检索、会记忆的知识库。"],
  ask: ["智能问答", "seekdb 混合检索找到原文段落，再组织带出处的回答。"],
  quiz: ["自测训练", "从资料库生成题目，自评结果会写入 PowerContext 记忆。"],
  plan: ["复习计划", "根据薄弱点、掌握情况和偏好，排出每天的复习任务。"],
  memory: ["记忆中心", "查看教练记住的薄弱点、进度与复习偏好。"],
};

function switchTab(name, updateHash = true) {
  $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.tab === name));
  $$(".tab").forEach((tab) => tab.classList.remove("active"));
  const section = document.getElementById(`tab-${name}`);
  if (section) section.classList.add("active");
  const meta = TAB_META[name] || TAB_META.library;
  $("#pageTitle").textContent = meta[0];
  $("#pageSub").textContent = meta[1];
  if (updateHash) {
    history.replaceState(null, "", `#${name}`);
  }
  if (name === "memory") loadMemory();
}

/* ----------------------------------------------------------------- status */
async function loadStatus() {
  try {
    const data = await api("/api/status");
    $("#techSeekdb").textContent = `${data.seekdb.chunks} 块`;
    $("#techMemory").textContent = data.powercontext.ready ? "已连接" : "未连接";
    $("#techEmbed").textContent = data.embedder.mode.includes("hash") ? "哈希向量" : "bge-zh";
    $("#statusDot").className = `dot ${data.powercontext.ready ? "ok" : "bad"}`;
    $("#statusText").textContent = data.powercontext.ready ? "服务就绪" : "记忆服务未连接";
    $("#statChunks").textContent = data.seekdb.chunks;
  } catch (error) {
    $("#statusDot").className = "dot bad";
    $("#statusText").textContent = "服务异常";
    toast(error.message, true);
  }
}

/* -------------------------------------------------------------- materials */
function renderStats(stats) {
  state.stats = stats;
  $("#statChunks").textContent = stats.total_chunks;
  $("#statCourses").textContent = stats.courses.length;
  $("#materialHint").textContent = `${stats.materials.length} 份资料 · ${stats.total_chunks} 个知识块`;
  const list = $("#materialList");
  if (!stats.materials.length) {
    list.innerHTML = '<div class="empty">还没有资料。导入自己的笔记，或先载入示例资料体验完整流程。</div>';
  } else {
    list.innerHTML = stats.materials
      .map(
        (item) => `
      <div class="material-item">
        <div>
          <div class="m-title">${escapeHtml(item.source)}</div>
          <div class="m-meta">${escapeHtml(item.course)} · ${item.chapters.length} 个章节</div>
        </div>
        <div class="m-count">${item.chunks}</div>
      </div>`
      )
      .join("");
  }
  const options = ['<option value="">全部课程</option>']
    .concat(stats.courses.map((course) => `<option value="${escapeHtml(course.course)}">${escapeHtml(course.course)}</option>`))
    .join("");
  ["#askCourse", "#quizCourse"].forEach((selector) => {
    const element = $(selector);
    const current = element.value;
    element.innerHTML = options;
    if (current) element.value = current;
  });
}

async function loadMaterials(silent = false) {
  try {
    const data = await api("/api/materials");
    renderStats(data.stats);
  } catch (error) {
    if (!silent) toast(error.message, true);
  }
}

/* ----------------------------------------------------------------- memory */
function kindLabel(kind) {
  return (
    {
      weak_point: "薄弱点",
      mastered: "已掌握",
      preference: "偏好",
      progress: "进度",
      plan: "计划",
      unresolved: "待解决",
    }[kind] || kind
  );
}

async function loadMemory() {
  try {
    const data = await api(`/api/memory/${encodeURIComponent(state.learner)}`);
    state.memory = data;
    $("#statMemory").textContent = data.count;
    $("#scopePill").textContent = `Scope · ${data.scope_id}`;
    const overview = $("#memoryOverview");
    if (!data.count) {
      overview.innerHTML =
        '<div class="empty">还没有记忆。完成一次自测或生成一次复习计划后，这里会出现你的学习画像。</div>';
    } else {
      const chips = [];
      if (data.weak.length) {
        chips.push(`<div class="mem-group"><h4>薄弱点（${data.weak.length}）</h4>${data.weak
          .slice(0, 12)
          .map((item) => `<span class="mem-chip weak">${escapeHtml(item.course)} · ${escapeHtml(item.chapter)} · ${escapeHtml(item.detail)}</span>`)
          .join("")}</div>`);
      }
      if (data.mastered.length) {
        chips.push(`<div class="mem-group"><h4>已掌握（${data.mastered.length}）</h4>${data.mastered
          .slice(0, 12)
          .map((item) => `<span class="mem-chip mastered">${escapeHtml(item.course)} · ${escapeHtml(item.chapter)} · ${escapeHtml(item.detail)}</span>`)
          .join("")}</div>`);
      }
      if (data.preferences && Object.keys(data.preferences).length) {
        chips.push(
          `<div class="mem-group"><h4>复习偏好</h4><span class="mem-chip">${
            data.preferences.days ? `冲刺 ${data.preferences.days} 天` : "冲刺天数待定"
          }</span><span class="mem-chip">${data.preferences.minutes ? `每天 ${data.preferences.minutes} 分钟` : "每日时长待定"}</span></div>`
        );
      }
      overview.innerHTML = chips.join("") || '<div class="empty">记忆已写入，暂时没有可展示的画像。</div>';
    }
    const list = $("#memoryList");
    if (!data.items.length) {
      list.innerHTML = '<div class="empty">暂无记忆记录。</div>';
    } else {
      list.innerHTML = data.items
        .map(
          (item) => `
        <div class="mem-row">
          <span class="mem-kind ${escapeHtml(item.kind)}">${escapeHtml(kindLabel(item.kind))}</span>
          <span class="mem-text">${escapeHtml(item.text)}</span>
        </div>`
        )
        .join("");
    }
    if (data.preferences) {
      if (data.preferences.days) $("#planDays").value = data.preferences.days;
      if (data.preferences.minutes) $("#planMinutes").value = data.preferences.minutes;
    }
  } catch (error) {
    toast(error.message, true);
  }
}

/* ------------------------------------------------------------------- seed */
async function seed() {
  const button = $("#seedBtn");
  button.disabled = true;
  button.textContent = "正在写入…";
  try {
    const data = await jsonPost("/api/seed", {});
    toast(`示例资料已写入 seekdb：${data.total_chunks} 个知识块`);
    renderStats(data.stats);
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "载入示例资料";
  }
}

/* --------------------------------------------------------------- material */
async function uploadFile() {
  const file = $("#fileInput").files[0];
  const course = $("#fileCourse").value.trim();
  if (!course) return toast("请先填写课程名称", true);
  if (!file) return toast("请选择要导入的文件", true);
  const form = new FormData();
  form.append("file", file);
  form.append("course", course);
  form.append("chapter", $("#fileChapter").value.trim());
  const button = $("#uploadBtn");
  button.disabled = true;
  button.textContent = "解析并写入中…";
  try {
    const data = await api("/api/materials/file", { method: "POST", body: form });
    toast(`导入完成：${data.chunks} 个知识块`);
    renderStats(data.stats);
    $("#fileInput").value = "";
    $(".drop-title").textContent = "点击选择或拖入文件";
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "开始导入";
  }
}

async function pasteText() {
  const course = $("#textCourse").value.trim();
  const text = $("#textBody").value.trim();
  if (!course) return toast("请先填写课程名称", true);
  if (text.length < 10) return toast("笔记内容太短", true);
  const button = $("#pasteBtn");
  button.disabled = true;
  button.textContent = "写入中…";
  try {
    const data = await jsonPost("/api/materials/text", {
      course,
      chapter: $("#textChapter").value.trim() || null,
      text,
      source: `${course}-粘贴内容`,
    });
    toast(`导入完成：${data.chunks} 个知识块`);
    renderStats(data.stats);
    $("#textBody").value = "";
    await loadStatus();
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "导入这段笔记";
  }
}

/* -------------------------------------------------------------------- ask */
function renderAnswer(data) {
  const container = $("#askResult");
  const answerHtml = escapeHtml(data.answer).replace(
    /\[(\d+)\]/g,
    '<span class="cite">[$1]</span>'
  );
  const citations = data.citations
    .map(
      (item) => `
    <div class="cite-card">
      <div class="c-head"><b>[${item.index}] ${escapeHtml(item.course)} · ${escapeHtml(item.chapter)}</b>
        <span>${item.distance == null ? "" : `融合距离 ${Number(item.distance).toFixed(4)}`}</span>
      </div>
      <p>${escapeHtml(item.snippet)}</p>
    </div>`
    )
    .join("");
  const trace = [
    `检索模式 ${data.retrieval.mode}`,
    `候选 ${data.retrieval.hits} 条`,
    data.retrieval.distances && data.retrieval.distances.length
      ? `Top 距离 ${data.retrieval.distances.map((value) => Number(value).toFixed(3)).join(" / ")}`
      : "无候选",
    `记忆状态 ${data.memory.status || "未返回"}`,
  ]
    .map((item) => `<span>${escapeHtml(item)}</span>`)
    .join("");
  const memoryItems = data.memory.items || [];
  const memoryContent = (data.memory.content || "").trim();
  const memoryHtml = memoryItems.length
    ? `<div class="memory-note"><b>教练记忆已参与本次回答</b><ul class="mem-inline">${memoryItems
        .map((item) => `<li>${escapeHtml(item)}</li>`)
        .join("")}</ul></div>`
    : memoryContent
      ? `<div class="memory-note"><b>教练记忆已参与本次回答</b><br />${escapeHtml(memoryContent.slice(0, 360))}</div>`
      : `<div class="memory-note"><b>教练记忆</b><br />这个 Scope 还没有相关记忆。完成自测后再来提问，回答会更贴合你的薄弱点。</div>`;
  container.innerHTML = `
    <div class="card answer-card">
      <div class="card-head"><h3>回答</h3><span class="pill">seekdb 混合检索 · 带出处</span></div>
      <div class="answer-text">${answerHtml}</div>
      ${memoryHtml}
      <div class="trace">${trace}</div>
    </div>
    <div class="card">
      <div class="card-head"><h3>引用出处</h3><span class="hint">点击出处可回到原始资料核对</span></div>
      <div class="cite-grid">${citations || '<div class="empty">没有引用段落。</div>'}</div>
    </div>`;
}

async function ask() {
  const query = $("#question").value.trim();
  if (!query) return toast("先输入一个问题", true);
  const button = $("#askBtn");
  button.disabled = true;
  button.textContent = "检索中…";
  try {
    const data = await jsonPost("/api/ask", {
      learner: state.learner,
      query,
      course: $("#askCourse").value || null,
    });
    renderAnswer(data);
    loadMemory();
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "提问";
  }
}

/* ------------------------------------------------------------------- quiz */
function renderQuiz(data) {
  state.questions = data.questions;
  state.ratings = {};
  state.sessionCourse = $("#quizCourse").value || "综合";
  const banner = $("#quizMemoryBanner");
  if (data.memory_used.count) {
    const topics = data.memory_used.weak_topics
      .slice(0, 4)
      .map((item) => `${item.course}·${item.chapter}`)
      .join("、");
    banner.innerHTML = `<b>PowerContext 记忆已参与出题</b>：共有 ${data.memory_used.count} 个薄弱点，优先覆盖 ${escapeHtml(topics)}${data.memory_used.count > 4 ? " 等" : ""}。`;
    banner.classList.remove("hidden");
  } else {
    banner.innerHTML = "<b>还没有薄弱点记忆</b>：这轮先随机覆盖各章节，标记“不会”后下一轮会优先出这些知识点。";
    banner.classList.remove("hidden");
  }
  const list = $("#quizList");
  if (!data.questions.length) {
    list.innerHTML = '<div class="card empty">资料库内容不足，先导入一些笔记再自测。</div>';
    return;
  }
  list.innerHTML = data.questions
    .map(
      (item) => `
    <div class="quiz-card ${item.weak ? "weak" : ""}" data-id="${escapeHtml(item.id)}">
      <div class="q-head">
        <span class="q-type ${item.type}">${item.type === "fill" ? "填空" : "回忆"}</span>
        <span>${escapeHtml(item.course)} · ${escapeHtml(item.chapter)}${item.weak ? " · 历史薄弱点" : ""}</span>
      </div>
      <div class="q-prompt">${escapeHtml(item.prompt)}</div>
      <div class="q-actions">
        <button class="reveal">显示参考答案</button>
        <button class="rate-mastered" data-rate="mastered">掌握了</button>
        <button class="rate-fuzzy" data-rate="fuzzy">有点模糊</button>
        <button class="rate-forgot" data-rate="forgot">不会</button>
      </div>
      <div class="q-answer"><b>参考答案：</b>${escapeHtml(item.reference)}</div>
      <div class="q-saved"></div>
    </div>`
    )
    .join("");
  bindQuizEvents();
}

function bindQuizEvents() {
  $$(".quiz-card").forEach((card) => {
    const question = state.questions.find((item) => item.id === card.dataset.id);
    if (!question) return;
    card.querySelector(".reveal").addEventListener("click", () => {
      card.querySelector(".q-answer").classList.toggle("show");
    });
    card.querySelectorAll("[data-rate]").forEach((button) => {
      button.addEventListener("click", () => rateQuestion(card, question, button.dataset.rate));
    });
  });
}

async function rateQuestion(card, question, rating) {
  if (state.ratings[question.id]) return;
  card.querySelectorAll("[data-rate]").forEach((button) => (button.disabled = true));
  try {
    const data = await jsonPost("/api/quiz/grade", {
      learner: state.learner,
      course: question.course,
      chapter: question.chapter,
      term: question.answer,
      rating,
      question_type: question.type,
    });
    state.ratings[question.id] = rating;
    card.querySelector(".q-answer").classList.add("show");
    const saved = card.querySelector(".q-saved");
    saved.textContent = `${data.advice} 下次复习：${data.next_review}。已写入记忆：${data.saved}`;
    saved.classList.add("show");
    if (Object.keys(state.ratings).length === state.questions.length) {
      finishSession();
    }
  } catch (error) {
    card.querySelectorAll("[data-rate]").forEach((button) => (button.disabled = false));
    toast(error.message, true);
  }
}

async function finishSession() {
  const counts = { mastered: 0, fuzzy: 0, forgot: 0 };
  Object.values(state.ratings).forEach((rating) => (counts[rating] += 1));
  const total = state.questions.length;
  try {
    await jsonPost("/api/session/summary", {
      learner: state.learner,
      course: state.sessionCourse,
      total,
      mastered: counts.mastered,
      fuzzy: counts.fuzzy,
      forgot: counts.forgot,
    });
  } catch (error) {
    /* summary is best-effort */
  }
  const summary = $("#quizSummary");
  summary.innerHTML = `
    <h3>本轮自测完成</h3>
    <p class="plan-summary">共 ${total} 题：掌握 <b>${counts.mastered}</b>，模糊 <b>${counts.fuzzy}</b>，不会 <b>${counts.forgot}</b>。
    薄弱点已经写入 PowerContext，下一次自测和复习计划会优先照顾它们。</p>
    <div class="q-actions">
      <button class="primary-btn" id="planFromQuiz">去看新的复习计划</button>
    </div>`;
  summary.classList.remove("hidden");
  $("#planFromQuiz").addEventListener("click", () => switchTab("plan"));
  loadMemory();
}

async function startQuiz() {
  const button = $("#quizBtn");
  button.disabled = true;
  button.textContent = "生成中…";
  $("#quizSummary").classList.add("hidden");
  try {
    const data = await jsonPost("/api/quiz", {
      learner: state.learner,
      course: $("#quizCourse").value || null,
      count: Number($("#quizCount").value),
    });
    renderQuiz(data);
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "生成自测题";
  }
}

/* ------------------------------------------------------------------- plan */
function renderPlan(data) {
  const container = $("#planResult");
  const plan = data.plan;
  if (!plan.days.length) {
    container.innerHTML = `<div class="card"><p class="plan-summary">${escapeHtml(plan.summary)}</p></div>`;
    return;
  }
  const memoryUsed = data.memory_used;
  const priorities = memoryUsed.weak.length
    ? memoryUsed.weak
        .slice(0, 6)
        .map((item) => `${item.course}·${item.chapter}（${item.detail}）`)
        .join("、")
    : "暂无薄弱点记忆";
  const daysHtml = plan.days
    .map(
      (day) => `
    <div class="plan-day">
      <div class="plan-day-head">
        <div><span class="d-date">${escapeHtml(day.date)}</span> <span class="hint">${escapeHtml(day.weekday)}</span></div>
        <div class="d-theme">${escapeHtml(day.theme)}</div>
      </div>
      <div class="plan-items">
        ${day.items
          .map(
            (item) => `
          <div class="plan-item">
            <div class="p-time">${item.minutes}′</div>
            <div class="p-body">
              <div class="p-title">${escapeHtml(item.course)} · ${escapeHtml(item.chapter)}${item.weak ? '<span class="weak-tag">薄弱点优先</span>' : ""}</div>
              <div class="p-actions">${item.actions.map(escapeHtml).join(" → ")}</div>
            </div>
          </div>`
          )
          .join("")}
      </div>
    </div>`
    )
    .join("");
  const evidenceItems = data.memory_evidence.items || [];
  const evidence = evidenceItems.length
    ? `<div class="evidence-box"><b>PowerContext 本次提供给计划的记忆：</b><ul class="mem-inline">${evidenceItems
        .map((item) => `<li>${escapeHtml(item)}</li>`)
        .join("")}</ul><details><summary>查看原始上下文封装</summary><pre>${escapeHtml(
        data.memory_evidence.content
      )}</pre></details></div>`
    : data.memory_evidence.content
      ? `<details class="evidence-box"><summary>查看 PowerContext 返回的记忆上下文</summary><pre>${escapeHtml(
          data.memory_evidence.content
        )}</pre></details>`
      : "";
  container.innerHTML = `
    <div class="card">
      <div class="card-head"><h3>${escapeHtml(plan.summary)}</h3><span class="pill">${data.inputs.days} 天 · 每天 ${data.inputs.minutes} 分钟</span></div>
      <p class="plan-summary"><b>优先安排（来自记忆）：</b>${escapeHtml(priorities)}</p>
      <div class="trace">
        <span>记忆上下文 ${data.memory_evidence.status === "ready" ? "已召回" : data.memory_evidence.status === "empty" ? "无匹配记忆" : data.memory_evidence.status || "未知"}</span>
        <span>薄弱点 ${data.memory_used.weak_topics} 个</span>
        <span>偏好复用 ${data.inputs.from_memory ? "是" : "本次输入"}</span>
      </div>
      ${evidence}
    </div>
    <div class="plan-result">${daysHtml}</div>`;
}

async function generatePlan() {
  const button = $("#planBtn");
  button.disabled = true;
  button.textContent = "排课中…";
  const prefs = (state.memory && state.memory.preferences) || {};
  const daysValue = Number($("#planDays").value) || 7;
  const minutesValue = Number($("#planMinutes").value) || 60;
  const reuseMemory = prefs.days === daysValue && prefs.minutes === minutesValue;
  try {
    const data = await jsonPost("/api/plan", {
      learner: state.learner,
      days: reuseMemory ? null : daysValue,
      minutes: reuseMemory ? null : minutesValue,
    });
    renderPlan(data);
    loadMemory();
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "生成复习计划";
  }
}

/* --------------------------------------------------------------- evidence */
async function openEvidence() {
  try {
    const data = await api("/api/evidence");
    const list = $("#evidenceList");
    list.innerHTML = data.events
      .map(
        (event) => `
      <div class="evidence-item">
        <div class="e-head"><span class="kind-${escapeHtml(event.kind)}">${escapeHtml(event.kind)}</span><span>${escapeHtml(event.time)}</span></div>
        <div class="e-sum">${escapeHtml(event.summary)}</div>
        ${Object.keys(event.detail || {}).length ? `<div class="e-detail">${escapeHtml(JSON.stringify(event.detail))}</div>` : ""}
      </div>`
      )
      .join("") || '<div class="empty">还没有技术事件。</div>';
  } catch (error) {
    toast(error.message, true);
  }
  $("#evidenceDrawer").classList.add("open");
  $("#drawerMask").classList.remove("hidden");
}

function closeEvidence() {
  $("#evidenceDrawer").classList.remove("open");
  $("#drawerMask").classList.add("hidden");
}

/* ------------------------------------------------------------------- init */
function bindEvents() {
  $$(".nav-item").forEach((item) =>
    item.addEventListener("click", () => switchTab(item.dataset.tab))
  );
  $$(".seg").forEach((button) =>
    button.addEventListener("click", () => {
      $$(".seg").forEach((item) => item.classList.toggle("active", item === button));
      $$(".import-pane").forEach((pane) => pane.classList.remove("active"));
      $(`#import${button.dataset.import === "file" ? "File" : "Text"}`).classList.add("active");
    })
  );
  $("#learner").addEventListener("change", (event) => {
    state.learner = event.target.value.trim() || "同学";
    localStorage.setItem("recallcoach.learner", state.learner);
    loadMemory();
    toast(`已切换到学习者：${state.learner}`);
  });
  $("#seedBtn").addEventListener("click", seed);
  $("#refreshBtn").addEventListener("click", async () => {
    await Promise.all([loadStatus(), loadMaterials(), loadMemory()]);
    toast("数据已刷新");
  });
  $("#uploadBtn").addEventListener("click", uploadFile);
  $("#pasteBtn").addEventListener("click", pasteText);
  $("#askBtn").addEventListener("click", ask);
  $("#question").addEventListener("keydown", (event) => {
    if (event.key === "Enter") ask();
  });
  $$(".quick-questions button").forEach((button) =>
    button.addEventListener("click", () => {
      $("#question").value = button.dataset.q;
      ask();
    })
  );
  $("#quizBtn").addEventListener("click", startQuiz);
  $("#planBtn").addEventListener("click", generatePlan);
  $("#memoryRefresh").addEventListener("click", loadMemory);
  $("#evidenceBtn").addEventListener("click", openEvidence);
  $("#closeDrawer").addEventListener("click", closeEvidence);
  $("#drawerMask").addEventListener("click", closeEvidence);

  const input = $("#fileInput");
  input.addEventListener("change", () => {
    const file = input.files[0];
    if (file) $(".drop-title").textContent = file.name;
  });
  const dropzone = $("#dropzone");
  ["dragenter", "dragover"].forEach((name) =>
    dropzone.addEventListener(name, (event) => {
      event.preventDefault();
      dropzone.classList.add("drag");
    })
  );
  ["dragleave", "drop"].forEach((name) =>
    dropzone.addEventListener(name, (event) => {
      event.preventDefault();
      dropzone.classList.remove("drag");
    })
  );
  dropzone.addEventListener("drop", (event) => {
    if (event.dataTransfer.files.length) {
      input.files = event.dataTransfer.files;
      $(".drop-title").textContent = event.dataTransfer.files[0].name;
    }
  });
}

async function init() {
  $("#learner").value = state.learner;
  bindEvents();
  await Promise.all([loadStatus(), loadMaterials(true), loadMemory()]);
  const initial = (location.hash || "").replace("#", "");
  switchTab(TAB_META[initial] ? initial : "library", false);
}

init();
