"use strict";

const byId = (id) => document.getElementById(id);
const token = document.querySelector('meta[name="gamecast-token"]').content;
const form = byId("config-form");
const commentForm = byId("comment-form");
const fields = form.elements;
const states = {
  idle: "待机", starting: "正在启动", running: "进行中",
  stopping: "正在结束", failed: "会话失败", finished: "已结束",
};
let games = { desktop: "桌面游戏" };
let catalogSignature = "";

let state = null;
let online = false;
let busy = false;
let requestVersion = 0;
let localEdit = 0;
let syncedEdit = 0;
let loadedConfig = "";
let clearKey = false;
let renderedLogs = "";
let shownFrame = 0;
let frameUrl = "";
let noticeTimer;

function gameName(config) {
  if (!config) return "";
  if (config.game === "desktop" && config.app) {
    return config.app.split(/[\\/]/).pop().replace(/\.(app|exe)$/i, "");
  }
  return games[config.game] ?? "";
}

function platformName(platform) {
  if (/^(win|nt)/i.test(platform)) return "Windows";
  if (/^(darwin|mac)/i.test(platform)) return "macOS";
  if (/^linux/i.test(platform)) return "Linux";
  return "";
}

function notice(message, isError = false) {
  window.clearTimeout(noticeTimer);
  const element = byId("notice");
  element.hidden = !message;
  element.classList.toggle("error", isError);
  element.textContent = message;
  if (message && !isError) noticeTimer = window.setTimeout(() => notice(""), 4200);
}

function setStatus(element, message, kind) {
  if (element.textContent !== message) element.textContent = message;
  if (element.dataset.kind !== kind) element.dataset.kind = kind;
}

function renderCatalog(catalog, groups = {}) {
  if (!catalog) return;
  const signature = JSON.stringify([catalog, groups]);
  if (signature === catalogSignature) return;
  catalogSignature = signature;
  const selected = fields.game.value;
  games = {...catalog, desktop: "桌面游戏"};
  const assigned = new Set();
  const categories = [];
  for (const [name, ids] of Object.entries(groups)) {
    const category = document.createElement("optgroup");
    category.label = name;
    for (const id of ids) {
      if (!(id in catalog) || assigned.has(id)) continue;
      category.append(new Option(catalog[id], id));
      assigned.add(id);
    }
    if (category.children.length) categories.push(category);
  }
  const other = Object.entries(games)
    .filter(([id]) => !assigned.has(id))
    .map(([id, name]) => new Option(name, id));
  fields.game.replaceChildren(...categories, ...other);
  if (selected in games) fields.game.value = selected;
}

function desktopFields() {
  const guide = state?.game_goals?.[fields.game.value];
  byId("game-guide").textContent = guide || "";
  byId("game-guide").hidden = !guide;
  byId("snake-input-fields").hidden = fields.game.value !== "snake";
  const desktop = fields.game.value === "desktop";
  byId("desktop-fields").hidden = !desktop;
  fields.app.required = desktop;
  fields.app.disabled = !desktop;
  fields.window.disabled = !desktop;
  const platform = platformName(state?.platform || "");
  fields.app.placeholder = {
    Windows: "C:\\Games\\Example.exe", macOS: "/Applications/Example.app",
  }[platform] || "输入游戏的绝对路径";
  const openAI = fields.backend.value === "openai";
  fields.model.placeholder = openAI ? "视觉模型名称或接入点 ID" : "qwen2.5vl:3b";
  fields.model_url.placeholder = openAI ? "http://127.0.0.1:8080/v1" : "http://127.0.0.1:11434";
}

function keyFields() {
  const hasKey = Boolean(state?.config?.has_api_key);
  byId("clear-key").hidden = !hasKey && !clearKey;
  byId("clear-key").textContent = clearKey ? "保留当前密钥" : "清除控制台密钥";
  fields.api_key.placeholder = clearKey ? "保存时将清除现有密钥" : hasKey ? "已配置，留空则保留" : "留空使用本机设置";
}

function readConfig() {
  const data = new FormData(form);
  const text = (name) => (data.get(name) || "").trim();
  const config = {
    backend: text("backend"),
    model: text("model"),
    model_url: text("model_url"),
    game: text("game"),
    snake_input: text("snake_input"),
    app: text("app"),
    window: text("window"),
    goal: text("goal"),
    persona: text("persona"),
    chat: data.getAll("chat"),
    stream_env: text("stream_env").split(/[\s,，]+/).filter(Boolean),
    speak: fields.speak.checked,
    record: fields.record.checked,
    reply: fields.reply.checked,
  };
  if (text("api_key") || clearKey) config.api_key = text("api_key");
  return config;
}

function loadConfig(config, force) {
  const signature = JSON.stringify(config);
  if (!force && loadedConfig === signature) return;
  for (const name of ["backend", "model", "model_url", "game", "snake_input", "app", "window", "goal", "persona"]) {
    if (typeof config[name] === "string") fields[name].value = config[name];
  }
  for (const name of ["record", "speak", "reply"]) {
    fields[name].checked = Boolean(config[name]);
  }
  for (const choice of form.querySelectorAll('input[name="chat"]')) {
    choice.checked = (config.chat || ["local"]).includes(choice.value);
  }
  fields.stream_env.value = (config.stream_env || []).join(", ");
  fields.api_key.value = "";
  clearKey = false;
  loadedConfig = signature;
  desktopFields();
  keyFields();
}

function renderLogs(values) {
  const latest = Array.isArray(values) ? values.slice(-100) : [];
  const signature = JSON.stringify(latest);
  if (signature === renderedLogs) return;
  const list = byId("logs");
  const atEnd = list.scrollHeight - list.clientHeight - list.scrollTop < 24;
  const currentTop = list.scrollTop;
  const nodes = latest.map(({text}) => {
    const item = document.createElement("li");
    item.textContent = text;
    if (/^\[(解说|回复)/.test(text)) item.dataset.kind = "voice";
    if (/^\[操作\]/.test(text)) item.dataset.kind = "operation";
    if (/失败|超时|停止动作/.test(text)) item.dataset.kind = "problem";
    return item;
  });
  list.replaceChildren(...nodes);
  list.scrollTop = atEnd ? list.scrollHeight : currentTop;
  renderedLogs = signature;
  byId("empty-log").hidden = latest.length > 0;
}

function updateControls() {
  const status = state?.status;
  const transitional = status === "starting" || status === "stopping";
  const running = status === "running";
  const unavailable = busy || !online;
  byId("start").disabled = unavailable || running || transitional;
  byId("stop").disabled = unavailable || !(running || status === "starting" || state?.pending_switch);
  byId("switch").disabled = unavailable || !running;
  byId("save").disabled = unavailable || transitional;
  const desktopOption = fields.game.querySelector('option[value="desktop"]');
  if (desktopOption) desktopOption.disabled = platformName(state?.platform || "") === "Linux";
  byId("comment").disabled = unavailable || !running;
  byId("send-comment").disabled = unavailable || !running;
  byId("draft-state").textContent = localEdit === syncedEdit ? "" : "配置未保存";
}

async function renderFrame(frame) {
  if (frame && shownFrame === frame) return;
  shownFrame = frame;
  const image = byId("game-frame");
  if (!frame) {
    image.removeAttribute("src");
    image.hidden = true;
    byId("preview-placeholder").hidden = false;
    URL.revokeObjectURL(frameUrl);
    frameUrl = "";
    return;
  }
  try {
    const response = await fetch("/api/frame", {cache: "no-store"});
    if (!response.ok) throw new Error("暂无游戏画面");
    const snapshot = await response.blob();
    if (shownFrame !== frame) return;
    URL.revokeObjectURL(frameUrl);
    frameUrl = URL.createObjectURL(snapshot);
    image.src = frameUrl;
  } catch {
    // A frame can disappear during a switch before the next state poll.
    if (shownFrame === frame) shownFrame = 0;
  }
}

function render(newState, forceConfig = false) {
  state = newState;
  renderCatalog(state.games, state.game_groups);
  const status = states[state.status] ? state.status : "idle";
  setStatus(byId("connection"), "本机已连接", "running");
  byId("platform").textContent = platformName(state.platform || "");

  if (state.config && (forceConfig || localEdit === syncedEdit)) loadConfig(state.config, forceConfig);
  desktopFields();
  keyFields();
  setStatus(byId("session-status"), states[status], status);
  const active = gameName(state.active);
  const next = gameName(state.config);
  const ongoing = ["starting", "running", "stopping"].includes(status);
  document.body.dataset.session = ongoing ? "active" : "inactive";
  byId("session-description").textContent =
    active && ongoing ? `当前会话：${active}${next && next !== active ? ` · 下个游戏：${next}` : ""}`
           : next ? `已选游戏：${next}` : "在会话配置中选择游戏和视觉模型";
  byId("source-label").textContent = active && ongoing
    ? [active, state.active.model].filter(Boolean).join(" · ")
    : state.frame ? `上次会话画面${active ? " · " + active : ""}` : "当前没有游戏";
  byId("preview-message").textContent = status === "starting" ? "正在获取游戏画面" : "等待游戏画面";
  byId("preview-hint").textContent = status === "starting"
    ? "桌面游戏启动和窗口准备可能需要几秒。"
    : "开始游戏后，这里会显示模型看到的画面。";
  const error = byId("session-error");
  if (error.textContent !== (state.error || "")) error.textContent = state.error || "";
  error.hidden = !state.error;

  renderFrame(Number(state.frame) || 0);

  const recording = byId("recording-link");
  recording.hidden = !state.recording;
  if (state.recording) recording.download = String(state.recording);
  renderLogs(state.logs);
  updateControls();
}

async function poll() {
  const version = requestVersion;
  try {
    const response = await fetch("/api/state", {cache: "no-store"});
    if (!response.ok) throw new Error("无法读取会话状态");
    const next = await response.json();
    if (version === requestVersion && !busy) {
      online = true;
      render(next.state || next);
    }
  } catch {
    if (version === requestVersion && !busy) {
      online = false;
      setStatus(byId("connection"), "本机服务未连接", "failed");
      updateControls();
    }
  } finally {
    window.setTimeout(poll, 850);
  }
}

async function action(endpoint, body, {usesConfig = false, success = ""} = {}) {
  if (busy || !online) return false;
  busy = true;
  requestVersion += 1;
  const editedAtRequest = localEdit;
  updateControls();
  notice("");
  try {
    const response = await fetch(`/api/${endpoint}`, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-GameCast-Token": token},
      body: JSON.stringify(body),
    });
    const result = await response.json();
    if (!response.ok || result.error) {
      throw new Error(result.error || "操作失败");
    }
    const saved = usesConfig && localEdit === editedAtRequest;
    if (saved) syncedEdit = localEdit;
    if (result.state) render(result.state, saved);
    notice(success);
    return true;
  } catch (error) {
    notice(error.message || "无法连接本机服务", true);
    return false;
  } finally {
    busy = false;
    updateControls();
  }
}

function save(endpoint, success) {
  if (!form.reportValidity()) return;
  return action(endpoint, readConfig(), {usesConfig: true, success});
}

form.addEventListener("input", (event) => {
  if (event.target === fields.api_key && fields.api_key.value) clearKey = false;
  localEdit += 1;
  desktopFields();
  keyFields();
  updateControls();
});
form.addEventListener("submit", (event) => {
  event.preventDefault();
  save("config", "配置已保存，将在下次开始或切换游戏时生效。");
});
byId("clear-key").addEventListener("click", () => {
  clearKey = !clearKey;
  fields.api_key.value = "";
  localEdit += 1;
  keyFields();
  updateControls();
});

byId("start").addEventListener("click", () => save("start", "正在启动所选游戏。"));
byId("switch").addEventListener("click", () => save("switch", "正在结束当前会话并启动所选游戏。"));
byId("stop").addEventListener("click", () => action("stop", {}, {success: "已请求结束会话。"}));
commentForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const comment = byId("comment");
  const initial = comment.value;
  const value = initial.trim();
  if (value && await action("comment", {text: value}) && comment.value === initial) comment.value = "";
});

const frameImage = byId("game-frame");
frameImage.addEventListener("load", () => {
  if (shownFrame) {
    frameImage.hidden = false;
    byId("preview-placeholder").hidden = true;
  }
});
frameImage.addEventListener("error", () => {
  // A frame can disappear during a switch before the next state poll.
  frameImage.hidden = true;
  byId("preview-placeholder").hidden = false;
  shownFrame = 0;
});

desktopFields();
poll();
