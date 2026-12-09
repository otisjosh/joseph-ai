const state = {
  conversations: [],
  documents: [],
  currentId: null,
  provider: localStorage.getItem("joseph.provider") || "local",
  research: localStorage.getItem("joseph.research") === "true",
  agent: localStorage.getItem("joseph.agent") === "true",
  meta: null,
  busy: false,
  uploading: false,
  documentMaxBytes: 262144,
  uploadMaxBytes: 2097152,
  controller: null,
  view: "chat",
  installPrompt: null,
  adminToken: sessionStorage.getItem("joseph.adminToken") || "",
  toastTimer: null,
  voice: {
    enabled: false,
    voiceURI: "",
    rate: 1,
    listening: false,
    speaking: false,
    handsFree: localStorage.getItem("joseph.handsFree") === "true",
    draft: "",
    interim: "",
    recognition: null,
    chatRecognition: null,
    autoTimer: null,
  },
};

const el = {
  rail: document.getElementById("rail"),
  scrim: document.getElementById("scrim"),
  menu: document.getElementById("menu"),
  sidebarClose: document.getElementById("sidebar-close"),
  conversations: document.getElementById("conversations"),
  conversationTemplate: document.getElementById("conversation-template"),
  count: document.getElementById("count"),
  knowledgeCount: document.getElementById("knowledge-count"),
  documents: document.getElementById("documents"),
  addDocument: document.getElementById("add-document"),
  documentInput: document.getElementById("document-input"),
  knowledgeNote: document.getElementById("knowledge-note"),
  newChat: document.getElementById("new-chat"),
  clearAll: document.getElementById("clear-all"),
  logout: document.getElementById("logout"),
  statusDot: document.getElementById("status-dot"),
  statusText: document.getElementById("status-text"),
  retentionNote: document.getElementById("retention-note"),
  modelChip: document.getElementById("model-chip"),
  versionNote: document.getElementById("version-note"),
  pageEyebrow: document.getElementById("page-eyebrow"),
  pageTitle: document.getElementById("page-title"),
  thread: document.getElementById("thread"),
  empty: document.getElementById("empty"),
  prompts: document.getElementById("prompts"),
  messages: document.getElementById("messages"),
  composer: document.getElementById("composer"),
  input: document.getElementById("input"),
  send: document.getElementById("send"),
  charCount: document.getElementById("char-count"),
  providerButtons: Array.from(document.querySelectorAll("[data-provider]")),
  researchToggle: document.getElementById("research-toggle"),
  agentToggle: document.getElementById("agent-toggle"),
  mic: document.getElementById("mic"),
  speakToggle: document.getElementById("speak-toggle"),
  voiceEnabled: document.getElementById("voice-enabled"),
  voiceSelect: document.getElementById("voice-select"),
  voiceRate: document.getElementById("voice-rate"),
  voiceRateValue: document.getElementById("voice-rate-value"),
  voiceTest: document.getElementById("voice-test"),
  voiceNote: document.getElementById("voice-note"),
  voiceStatus: document.getElementById("voice-status"),
  voiceOrb: document.getElementById("voice-orb"),
  voiceOrbLabel: document.getElementById("voice-orb-label"),
  voiceLive: document.getElementById("voice-live"),
  voiceSend: document.getElementById("voice-send"),
  voiceHandsFree: document.getElementById("voice-handsfree"),
  voiceClear: document.getElementById("voice-clear"),
  voiceMessages: document.getElementById("voice-messages"),
  memoryRefresh: document.getElementById("memory-refresh"),
  memoryStats: document.getElementById("memory-stats"),
  memoryForm: document.getElementById("memory-form"),
  memoryHistory: document.getElementById("memory-history"),
  memoryHistoryValue: document.getElementById("memory-history-value"),
  memoryRetention: document.getElementById("memory-retention"),
  memorySave: document.getElementById("memory-save"),
  memoryClear: document.getElementById("memory-clear"),
  memoryNote: document.getElementById("memory-note"),
  adminRefresh: document.getElementById("admin-refresh"),
  adminGate: document.getElementById("admin-gate"),
  adminTokenForm: document.getElementById("admin-token-form"),
  adminToken: document.getElementById("admin-token"),
  adminNote: document.getElementById("admin-note"),
  adminContent: document.getElementById("admin-content"),
  adminStats: document.getElementById("admin-stats"),
  adminSystem: document.getElementById("admin-system"),
  adminCapabilities: document.getElementById("admin-capabilities"),
  adminRecent: document.getElementById("admin-recent"),
  adminDocs: document.getElementById("admin-docs"),
  adminClear: document.getElementById("admin-clear"),
  adminLogout: document.getElementById("admin-logout"),
  installApp: document.getElementById("install-app"),
  installAppTop: document.getElementById("install-app-top"),
  shareApp: document.getElementById("share-app"),
  shareAppTop: document.getElementById("share-app-top"),
  toast: document.getElementById("toast"),
};

const views = ["chat", "voice", "memory", "admin"];
const pageMeta = {
  chat: ["Workspace", "Conversation"],
  voice: ["Voice", "Voice conversation"],
  memory: ["Memory", "Memory & knowledge"],
  admin: ["Operations", "Administration"],
};

init();

async function init() {
  bindEvents();
  setupVoice();
  setupPwa();
  try {
    state.meta = await api("/api/meta");
  } catch {
    state.meta = null;
  }
  if (!["local", "cloud"].includes(state.provider)) state.provider = "local";
  updateProviderUI();
  updateModeUI();
  updateAccessUI();
  await loadDocuments();
  await loadConversations();
  const initial = viewFromHash();
  showView(initial, { replace: true, focus: false });
  if (state.conversations.length > 0) {
    await openConversation(state.conversations[0].id, { scroll: false, view: false });
  } else {
    showEmpty();
  }
  if (initial === "memory") await loadMemory();
  if (initial === "admin") await initAdmin();
  el.input.focus();
}

function bindEvents() {
  el.composer.addEventListener("submit", (event) => {
    event.preventDefault();
    if (state.busy) {
      abortStream();
      return;
    }
    send(el.input.value);
  });
  el.input.addEventListener("input", () => {
    autosize();
    const length = el.input.value.length;
    el.charCount.textContent = length > 0 ? `${length.toLocaleString()} / 12,000` : "";
  });
  el.input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      el.composer.requestSubmit();
    }
  });
  el.newChat.addEventListener("click", () => {
    state.currentId = null;
    el.messages.replaceChildren();
    showEmpty();
    showView("chat");
    closeRail();
    renderConversations();
    el.input.focus();
  });
  el.clearAll.addEventListener("click", clearAllConversations);
  el.logout.addEventListener("click", logout);
  el.menu.addEventListener("click", toggleRail);
  el.sidebarClose.addEventListener("click", closeRail);
  el.scrim.addEventListener("click", closeRail);
  el.prompts.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.research === "true") setResearch(true);
    if (button.dataset.agent === "true") setAgent(true);
    el.input.value = button.querySelector("span:last-child")?.textContent || button.textContent;
    autosize();
    el.input.focus();
  });
  el.providerButtons.forEach((button) => {
    button.addEventListener("click", () => setProvider(button.dataset.provider));
  });
  el.researchToggle.addEventListener("click", () => setResearch(!state.research));
  el.agentToggle.addEventListener("click", () => setAgent(!state.agent));
  el.addDocument.addEventListener("click", () => el.documentInput.click());
  el.documentInput.addEventListener("change", async () => {
    const files = Array.from(el.documentInput.files || []);
    el.documentInput.value = "";
    await uploadDocuments(files);
  });
  el.documents.addEventListener("click", (event) => {
    const button = event.target.closest("[data-document-id]");
    if (!button) return;
    deleteDocument(Number(button.dataset.documentId), button.dataset.documentName);
  });
  document.querySelectorAll(".nav-item[data-view], .mobile-nav [data-view]").forEach((button) => {
    button.addEventListener("click", () => showView(button.dataset.view));
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeRail();
    if (event.altKey && ["1", "2", "3", "4"].includes(event.key)) {
      event.preventDefault();
      showView(views[Number(event.key) - 1]);
    }
  });
  el.memoryRefresh.addEventListener("click", loadMemory);
  el.memoryForm.addEventListener("submit", saveMemory);
  el.memoryHistory.addEventListener("input", () => {
    el.memoryHistoryValue.textContent = `${el.memoryHistory.value} messages`;
  });
  el.memoryClear.addEventListener("click", clearAllConversations);
  el.adminRefresh.addEventListener("click", loadAdmin);
  el.adminTokenForm.addEventListener("submit", unlockAdmin);
  el.adminClear.addEventListener("click", clearAllConversationsFromAdmin);
  el.adminLogout.addEventListener("click", forgetAdminToken);
  el.voiceOrb.addEventListener("click", toggleVoiceListening);
  el.voiceSend.addEventListener("click", sendVoiceDraft);
  el.voiceClear.addEventListener("click", clearVoiceTranscript);
  el.voiceHandsFree.addEventListener("change", () => {
    state.voice.handsFree = el.voiceHandsFree.checked;
    localStorage.setItem("joseph.handsFree", String(state.voice.handsFree));
  });
  el.installApp.addEventListener("click", installApp);
  el.installAppTop.addEventListener("click", installApp);
  el.shareApp.addEventListener("click", shareApp);
  el.shareAppTop.addEventListener("click", shareApp);
  window.addEventListener("hashchange", () => showView(viewFromHash(), { replace: true }));
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 401 && !options.admin && path !== "/api/login") window.location.href = "/login";
    const error = new Error(data.detail || `Request failed (${response.status}).`);
    error.status = response.status;
    throw error;
  }
  if (response.status === 204) return null;
  return response.json();
}

function showView(view, options = {}) {
  if (!views.includes(view)) view = "chat";
  state.view = view;
  document.querySelectorAll(".view").forEach((node) => { node.hidden = node.dataset.view !== view; });
  document.querySelectorAll(".nav-item[data-view], .mobile-nav [data-view]").forEach((button) => {
    const active = button.dataset.view === view;
    button.classList.toggle("active", active);
    if (active) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const [eyebrow, title] = pageMeta[view];
  el.pageEyebrow.textContent = eyebrow;
  el.pageTitle.textContent = title;
  if (!options.replace) history.replaceState(null, "", `#${view}`);
  closeRail();
  if (view === "memory") loadMemory();
  if (view === "admin") initAdmin();
  if (view === "voice" && !state.busy) setVoiceOrb(state.voice.draft ? "ready" : "idle");
  if (view === "chat" && options.focus !== false) window.setTimeout(() => el.input.focus(), 30);
}

function viewFromHash() {
  const value = window.location.hash.replace(/^#/, "");
  return views.includes(value) ? value : "chat";
}

function toggleRail() {
  const open = el.rail.classList.toggle("open");
  el.scrim.hidden = !open;
  el.menu.setAttribute("aria-expanded", String(open));
}

function closeRail() {
  el.rail.classList.remove("open");
  el.scrim.hidden = true;
  el.menu.setAttribute("aria-expanded", "false");
}

async function loadDocuments() {
  try {
    const data = await api("/api/documents");
    state.documents = data.documents;
    if (data.max_bytes) state.documentMaxBytes = data.max_bytes;
    if (data.upload_max_bytes) state.uploadMaxBytes = data.upload_max_bytes;
  } catch {
    state.documents = [];
  }
  renderDocuments();
}

function renderDocuments() {
  el.knowledgeCount.textContent = String(state.documents.length);
  el.documents.replaceChildren();
  if (state.documents.length === 0) {
    const empty = document.createElement("li");
    empty.className = "document-empty";
    empty.textContent = "No documents yet.";
    el.documents.append(empty);
    return;
  }
  for (const doc of state.documents) {
    const item = document.createElement("li");
    item.className = "document";
    const body = document.createElement("div");
    body.className = "document-body";
    const name = document.createElement("span");
    name.className = "document-name";
    name.textContent = doc.name;
    name.title = doc.name;
    const meta = document.createElement("span");
    meta.className = "document-meta";
    meta.textContent = `${doc.chunk_count} chunk${doc.chunk_count === 1 ? "" : "s"} · ${doc.provider}`;
    body.append(name, meta);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "document-delete";
    remove.textContent = "×";
    remove.dataset.documentId = String(doc.id);
    remove.dataset.documentName = doc.name;
    remove.setAttribute("aria-label", `Delete ${doc.name}`);
    item.append(body, remove);
    el.documents.append(item);
  }
}

async function uploadDocuments(files) {
  if (files.length === 0 || state.uploading) return;
  state.uploading = true;
  el.addDocument.disabled = true;
  let added = 0;
  let failed = 0;
  for (const file of files) {
    if (file.size > state.uploadMaxBytes) {
      failed += 1;
      el.knowledgeNote.textContent = `${file.name} is larger than the ${Math.round(state.uploadMaxBytes / 1024)} KB limit.`;
      continue;
    }
    try {
      await uploadFile(file);
      added += 1;
    } catch (error) {
      failed += 1;
      el.knowledgeNote.textContent = `${file.name}: ${error.message}`;
    }
  }
  await loadDocuments();
  state.uploading = false;
  el.addDocument.disabled = false;
  if (added > 0) {
    el.knowledgeNote.textContent = `Added ${added} document${added === 1 ? "" : "s"} to your knowledge base.`;
    toast(`Added ${added} document${added === 1 ? "" : "s"}.`);
  } else if (failed > 0) {
    el.knowledgeNote.textContent = "No documents were added.";
  }
}

async function uploadFile(file) {
  const form = new FormData();
  form.append("file", file);
  form.append("provider", state.provider);
  const response = await fetch("/api/documents/upload", { method: "POST", body: form });
  if (response.status === 401) {
    window.location.href = "/login";
    throw new Error("Access code required.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || `Upload failed (${response.status}).`);
  }
  return response.json();
}

async function deleteDocument(documentId, name) {
  if (!window.confirm(`Remove "${name}" from the knowledge base?`)) return;
  try {
    await api(`/api/documents/${documentId}`, { method: "DELETE" });
    await loadDocuments();
    el.knowledgeNote.textContent = `Removed ${name}.`;
    toast(`Removed ${name}.`);
  } catch (error) {
    el.knowledgeNote.textContent = error.message;
  }
}

async function loadConversations() {
  try {
    const data = await api("/api/conversations");
    state.conversations = data.conversations;
    el.count.textContent = String(state.conversations.length);
    updateRetentionNote(data.retention_days);
    renderConversations();
  } catch (error) {
    if (error.status !== 401) {
      el.statusText.textContent = "Archive unavailable";
      el.statusDot.className = "status-dot off";
    }
  }
}

function updateRetentionNote(days) {
  if (days === 0) el.retentionNote.textContent = "Kept until you delete them.";
  else el.retentionNote.textContent = `Expires after ${days} day${days === 1 ? "" : "s"} of inactivity.`;
}

function renderConversations() {
  el.conversations.replaceChildren();
  for (const conversation of state.conversations) {
    const node = el.conversationTemplate.content.firstElementChild.cloneNode(true);
    node.dataset.id = conversation.id;
    node.querySelector(".conversation-title").textContent = conversation.title;
    const count = conversation.message_count;
    node.querySelector(".conversation-meta").textContent = `${count} message${count === 1 ? "" : "s"} · ${relativeDate(conversation.updated_at)}`;
    node.classList.toggle("active", conversation.id === state.currentId);
    node.addEventListener("click", () => {
      showView("chat");
      openConversation(conversation.id);
    });
    const remove = node.querySelector(".conversation-delete");
    const deleteConversation = async (event) => {
      event.stopPropagation();
      if (!window.confirm(`Delete “${conversation.title}”?`)) return;
      try {
        await api(`/api/conversations/${conversation.id}`, { method: "DELETE" });
        if (state.currentId === conversation.id) {
          state.currentId = null;
          el.messages.replaceChildren();
          showEmpty();
        }
        await loadConversations();
      } catch (error) {
        addErrorMessage(error.message);
      }
    };
    remove.addEventListener("click", deleteConversation);
    remove.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") deleteConversation(event);
    });
    el.conversations.append(node);
  }
}

async function openConversation(conversationId, options = {}) {
  try {
    const conversation = await api(`/api/conversations/${conversationId}`);
    state.currentId = conversation.id;
    renderConversation(conversation);
    renderConversations();
    if (options.view !== false) showView("chat", { focus: false });
    if (options.scroll !== false) scrollToBottom(el.thread);
  } catch (error) {
    if (error.status !== 401) addErrorMessage(error.message);
  }
}

function renderConversation(conversation) {
  el.messages.replaceChildren();
  if (conversation.messages.length === 0) {
    showEmpty();
    return;
  }
  el.empty.hidden = true;
  for (const message of conversation.messages) {
    addMessageElement(message.role, message.content, {
      model: message.model,
      sources: message.sources || [],
      animate: false,
    });
  }
  scrollToBottom(el.thread);
}

function showEmpty() {
  el.empty.hidden = false;
  el.messages.replaceChildren();
  if (state.view === "chat") el.input.focus();
}

function setResearch(enabled) {
  if (enabled && state.meta?.research && !state.meta.research.enabled) return;
  state.research = Boolean(enabled);
  if (state.research) state.agent = false;
  localStorage.setItem("joseph.research", String(state.research));
  localStorage.setItem("joseph.agent", String(state.agent));
  updateModeUI();
}

function setAgent(enabled) {
  if (enabled && state.meta?.agent && state.meta.agent.enabled === false) return;
  state.agent = Boolean(enabled);
  if (state.agent) state.research = false;
  localStorage.setItem("joseph.agent", String(state.agent));
  localStorage.setItem("joseph.research", String(state.research));
  updateModeUI();
}

function updateModeUI() {
  const researchConfigured = !state.meta?.research || state.meta.research.enabled !== false;
  const agentConfigured = !state.meta?.agent || state.meta.agent.enabled !== false;
  if (!researchConfigured) state.research = false;
  if (!agentConfigured) state.agent = false;
  if (state.agent && state.research) state.research = false;
  localStorage.setItem("joseph.research", String(state.research));
  localStorage.setItem("joseph.agent", String(state.agent));
  el.researchToggle.disabled = !researchConfigured;
  el.agentToggle.disabled = !agentConfigured;
  el.researchToggle.classList.toggle("active", state.research);
  el.agentToggle.classList.toggle("active", state.agent);
  el.researchToggle.setAttribute("aria-pressed", String(state.research));
  el.agentToggle.setAttribute("aria-pressed", String(state.agent));
  const workspace = state.meta?.agent?.workspace || "workspace";
  const sandbox = state.meta?.agent?.sandbox || "unavailable";
  el.agentToggle.title = `Agent mode · workspace: ${workspace} · Python: ${sandbox}`;
  el.input.placeholder = state.agent ? "Give JOSEPH a task…" : state.research ? "Ask for a research brief…" : "Ask JOSEPH anything…";
  if (state.meta) el.statusText.textContent = providerStatusText();
}

function providerStatusText() {
  const mode = state.agent ? "Agent · " : state.research ? "Research · " : "";
  const provider = state.provider === "local" ? "Local inference" : "Cloud inference";
  return `${mode}${provider} ready`;
}

function setProvider(provider) {
  if (provider === "cloud" && state.meta && !state.meta.cloud_configured) return;
  state.provider = provider;
  localStorage.setItem("joseph.provider", provider);
  updateProviderUI();
}

function updateProviderUI() {
  el.providerButtons.forEach((button) => {
    button.classList.toggle("active", button.dataset.provider === state.provider);
    if (button.dataset.provider === "cloud" && state.meta) {
      button.disabled = !state.meta.cloud_configured;
      button.title = state.meta.cloud_configured ? "Use the OpenAI API" : "Add OPENAI_API_KEY to the server .env file to enable cloud mode";
    }
  });
  const models = state.meta?.models || {};
  const model = models[state.provider] || "—";
  el.modelChip.textContent = `${state.provider === "local" ? "Ollama" : "OpenAI"} · ${model}`;
  if (state.meta) {
    el.statusDot.className = "status-dot ok";
    el.statusText.textContent = providerStatusText();
    el.versionNote.textContent = `JOSEPH ${state.meta.app_version || "0.14"}`;
  }
}

function updateAccessUI() {
  if (state.meta?.access?.required) el.logout.hidden = false;
  if (state.meta?.admin?.local_only) el.adminNote.textContent = "Local-only admin access is active. Set JOSEPH_ADMIN_TOKEN before hosting this instance publicly.";
}

function setBusy(busy) {
  state.busy = busy;
  el.send.classList.toggle("stop", busy);
  el.send.setAttribute("aria-label", busy ? "Stop generating" : "Send message");
  el.input.disabled = busy;
  if (busy) setVoiceOrb("thinking");
  else if (state.view === "voice") setVoiceOrb("idle");
  if (!busy && state.view === "chat") el.input.focus();
}

function abortStream() {
  stopSpeaking();
  if (state.controller) state.controller.abort();
}

async function send(rawText, options = {}) {
  const text = rawText.trim();
  if (!text || state.busy) return;
  const container = options.container || el.messages;
  const scrollTarget = options.scrollTarget || el.thread;
  const clearInput = options.clearInput !== false;

  stopSpeaking();
  const useAgent = state.agent;
  const useResearch = !useAgent && state.research;
  let conversationId = state.currentId;
  let userElement = null;
  let assistantElement = null;

  setBusy(true);
  if (clearInput) {
    el.input.value = "";
    autosize();
    el.charCount.textContent = "";
  }
  if (options.voice) {
    el.voiceLive.textContent = "Thinking…";
    el.voiceLive.classList.remove("interim");
  }

  try {
    if (!conversationId) {
      const conversation = await api("/api/conversations", {
        method: "POST",
        body: JSON.stringify({ provider: state.provider }),
      });
      conversationId = conversation.id;
      state.currentId = conversation.id;
    }
    if (container === el.messages) el.empty.hidden = true;
    userElement = addMessageElement("user", text, { container });
    assistantElement = addMessageElement("assistant", "", { streaming: true, container });
    const contentElement = assistantElement.querySelector(".content");
    let content = "";
    let streamError = null;
    let doneInfo = null;
    let sources = [];
    let warning = null;

    await consumeStream(conversationId, text, {
      path: useResearch ? "research" : "messages/stream",
      agent: useAgent,
      onDelta: (delta) => {
        content += delta;
        contentElement.innerHTML = renderMarkdown(content);
        scrollToBottom(scrollTarget);
      },
      onError: (detail) => { streamError = detail; },
      onDone: (info) => { doneInfo = info; },
      onSources: (info) => { sources = info.sources || []; warning = info.warning || null; },
      onTool: (tool) => addToolNote(assistantElement, tool),
      onStep: (step) => addResearchStep(assistantElement, step),
    });

    assistantElement.classList.remove("streaming");
    if (streamError) throw new Error(streamError);
    if (!content) throw new Error("The AI provider returned an empty response.");
    addMessageFooter(assistantElement, content, doneInfo?.model, sources, warning);
    await loadConversations();
    if (container !== el.messages) await openConversation(conversationId, { scroll: false, view: false });
    if (options.voice) {
      el.voiceLive.textContent = "";
      el.voiceLive.classList.remove("interim");
    }
    el.statusDot.className = "status-dot ok";
    el.statusText.textContent = providerStatusText();
    speak(content, options.onSpoken);
  } catch (error) {
    if (error.name === "AbortError") {
      userElement?.remove();
      assistantElement?.remove();
      if (clearInput) {
        el.input.value = text;
        autosize();
        el.input.focus();
      }
      if (options.voice) state.voice.draft = text;
    } else {
      userElement?.remove();
      assistantElement?.remove();
      addErrorMessage(error.message, container);
      if (clearInput) {
        el.input.value = text;
        autosize();
        el.input.focus();
      }
      if (options.voice) {
        state.voice.draft = text;
        el.voiceLive.textContent = "That turn did not complete. Try again.";
        el.voiceLive.classList.remove("interim");
      }
    }
  } finally {
    state.controller = null;
    setBusy(false);
    updateVoiceSendState();
    if (options.voice) setVoiceOrb("idle");
  }
}

async function consumeStream(conversationId, text, handlers) {
  const { onDelta, onError, onDone, onSources, onTool, onStep, path = "messages/stream", agent = false } = handlers;
  const controller = new AbortController();
  state.controller = controller;
  const response = await fetch(`/api/conversations/${conversationId}/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: text, provider: state.provider, ...(agent ? { agent: true } : {}) }),
    signal: controller.signal,
  });
  if (response.status === 401) {
    window.location.href = "/login";
    throw new Error("Access code required.");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || `Request failed (${response.status}).`);
  }
  if (!response.body) throw new Error("Streaming is not supported by this browser.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let boundary;
    while ((boundary = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseEvent(block);
      if (!event) continue;
      if (event.event === "delta" || event.event === "message") onDelta(String(event.data.delta || ""));
      else if (event.event === "error") onError(event.data.detail || "The AI provider could not complete the request.");
      else if (event.event === "done") onDone(event.data);
      else if (event.event === "sources") onSources(event.data);
      else if (event.event === "tool") onTool(event.data);
      else if (event.event === "step") onStep?.(event.data);
    }
  }
}

function parseEvent(block) {
  let event = "message";
  const dataLines = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
  }
  if (dataLines.length === 0) return null;
  try {
    return { event, data: JSON.parse(dataLines.join("\n")) };
  } catch {
    return null;
  }
}

function addMessageElement(role, content, options = {}) {
  const article = document.createElement("article");
  article.className = `msg ${role}`;
  if (options.streaming) article.classList.add("streaming");
  const label = document.createElement("div");
  label.className = "msg-label";
  label.textContent = role === "user" ? "You" : "JOSEPH";
  const body = document.createElement("div");
  body.className = "content";
  if (role === "assistant") body.innerHTML = renderMarkdown(content);
  else body.textContent = content;
  article.append(label, body);
  if (role === "assistant" && !options.streaming && (options.model || (options.sources && options.sources.length > 0))) {
    addMessageFooter(article, content, options.model, options.sources || []);
  }
  const container = options.container || el.messages;
  container.append(article);
  if (options.animate !== false) scrollToBottom(messageScrollTarget(container));
  return article;
}

function addResearchStep(article, info) {
  if (!article || !info) return;
  let trace = article.querySelector(".research-steps");
  if (!trace) {
    trace = document.createElement("div");
    trace.className = "research-steps";
    article.insertBefore(trace, article.querySelector(".content"));
  }
  const line = document.createElement("div");
  line.className = `research-step ${info.step || ""}`.trim();
  line.textContent = info.label || "Working";
  if (info.detail) {
    const detail = document.createElement("span");
    detail.className = "research-detail";
    detail.textContent = ` · ${info.detail}`;
    line.append(detail);
  }
  trace.append(line);
  scrollToBottom(messageScrollTarget(article.parentElement || el.messages));
}

function addToolNote(article, info) {
  if (!article) return;
  const note = document.createElement("div");
  note.className = "tool-note";
  note.textContent = `Tool · ${info.name}`;
  if (info.arguments) {
    const detail = typeof info.arguments === "string" ? info.arguments : JSON.stringify(info.arguments);
    note.title = detail.length > 500 ? `${detail.slice(0, 500)}…` : detail;
  }
  article.insertBefore(note, article.querySelector(".content"));
}

function addMessageFooter(article, content, model, sources = [], warning = null) {
  if (article.querySelector(".msg-foot")) return;
  const foot = document.createElement("div");
  foot.className = "msg-foot";
  if (model) {
    const badge = document.createElement("span");
    badge.textContent = model;
    foot.append(badge);
  }
  const sourceLabel = (source) => source.name || source.title || "Source";
  if (sources.length > 0) {
    const names = [...new Set(sources.map(sourceLabel))];
    const badge = document.createElement("span");
    badge.className = "sources";
    badge.textContent = `Sources · ${names.join(", ")}`;
    badge.title = sources.map((source) => {
      const parts = [sourceLabel(source)];
      if (source.url) parts.push(source.url);
      if (typeof source.score === "number") parts.push(`${Math.round(source.score * 100)}% match`);
      return parts.join(" · ");
    }).join("\n");
    foot.append(badge);
  }
  if (warning) {
    const badge = document.createElement("span");
    badge.className = "knowledge-warning";
    badge.textContent = "Knowledge unavailable";
    badge.title = warning;
    foot.append(badge);
  }
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "copy-btn";
  copy.textContent = "Copy";
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(content);
      copy.textContent = "Copied";
    } catch {
      copy.textContent = "Copy failed";
    }
    window.setTimeout(() => (copy.textContent = "Copy"), 1600);
  });
  foot.append(copy);
  article.append(foot);
  const links = sources.map((source, index) => ({ label: sourceLabel(source), href: safeHttpUrl(source.url), index })).filter((link) => link.href);
  if (links.length > 0) {
    const list = document.createElement("div");
    list.className = "source-links";
    for (const link of links) {
      const anchor = document.createElement("a");
      anchor.href = link.href;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      anchor.textContent = `${link.index + 1}. ${link.label}`;
      list.append(anchor);
    }
    article.append(list);
  }
}

function safeHttpUrl(value) {
  if (!value) return "";
  try {
    const url = new URL(value, window.location.origin);
    return ["http:", "https:"].includes(url.protocol) ? url.href : "";
  } catch {
    return "";
  }
}

function addErrorMessage(detail, container = el.messages) {
  const article = document.createElement("article");
  article.className = "msg assistant error";
  const label = document.createElement("div");
  label.className = "msg-label";
  label.textContent = "Notice";
  const body = document.createElement("div");
  body.className = "content";
  body.textContent = detail;
  article.append(label, body);
  container.append(article);
  scrollToBottom(messageScrollTarget(container));
}

function autosize() {
  el.input.style.height = "auto";
  el.input.style.height = `${Math.min(el.input.scrollHeight, 180)}px`;
}

function messageScrollTarget(container) {
  return container === el.messages ? el.thread : container;
}

function scrollToBottom(container = el.thread) {
  if (container) container.scrollTop = container.scrollHeight;
}

function relativeDate(iso) {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return "";
  const seconds = Math.max(0, (Date.now() - then.getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  if (seconds < 604800) return `${Math.floor(seconds / 86400)}d ago`;
  return then.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(value >= 10 || index === 0 ? 0 : 1)} ${units[index]}`;
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) return "—";
  const total = Math.floor(seconds);
  if (total < 60) return `${total}s`;
  if (total < 3600) return `${Math.floor(total / 60)}m`;
  if (total < 86400) return `${Math.floor(total / 3600)}h ${Math.floor((total % 3600) / 60)}m`;
  return `${Math.floor(total / 86400)}d ${Math.floor((total % 86400) / 3600)}h`;
}

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (character) => {
    switch (character) {
      case "&": return "&amp;";
      case "<": return "&lt;";
      case ">": return "&gt;";
      case '"': return "&quot;";
      default: return "&#39;";
    }
  });
}

function renderInline(value) {
  return value
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\n]+)\*(?=[\s).,;:!?]|$)/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
}

function renderMarkdown(source) {
  const escaped = escapeHtml(source);
  const segments = escaped.split(/```/);
  let html = "";
  segments.forEach((segment, index) => {
    if (index % 2 === 1) {
      const newline = segment.indexOf("\n");
      const language = newline === -1 ? "" : segment.slice(0, newline).trim();
      const code = newline === -1 ? segment : segment.slice(newline + 1);
      const attribute = language ? ` data-lang="${escapeHtml(language)}"` : "";
      html += `<pre><code${attribute}>${code.replace(/\n$/, "")}</code></pre>`;
    } else {
      html += renderProse(segment);
    }
  });
  return html;
}

function renderProse(text) {
  const lines = text.split("\n");
  let html = "";
  let listType = null;
  let paragraph = [];
  const flushParagraph = () => {
    if (paragraph.length === 0) return;
    html += `<p>${renderInline(paragraph.join(" "))}</p>`;
    paragraph = [];
  };
  const closeList = () => {
    if (listType) {
      html += `</${listType}>`;
      listType = null;
    }
  };
  for (const rawLine of lines) {
    const line = rawLine.replace(/\s+$/, "");
    if (!line.trim()) {
      flushParagraph();
      closeList();
      continue;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      flushParagraph();
      closeList();
      const level = heading[1].length;
      html += `<h${level}>${renderInline(heading[2])}</h${level}>`;
      continue;
    }
    if (/^\s*([-*_])\1{2,}\s*$/.test(line)) {
      flushParagraph();
      closeList();
      html += "<hr>";
      continue;
    }
    const unordered = line.match(/^\s*[-*]\s+(.*)$/);
    const ordered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (unordered || ordered) {
      flushParagraph();
      const type = unordered ? "ul" : "ol";
      if (listType !== type) {
        closeList();
        html += `<${type}>`;
        listType = type;
      }
      html += `<li>${renderInline((unordered || ordered)[1])}</li>`;
      continue;
    }
    const quote = line.match(/^\s*&gt;\s?(.*)$/);
    if (quote) {
      flushParagraph();
      closeList();
      html += `<blockquote>${renderInline(quote[1])}</blockquote>`;
      continue;
    }
    closeList();
    paragraph.push(line.trim());
  }
  flushParagraph();
  closeList();
  return html;
}

function setupVoice() {
  const saved = loadVoiceSettings();
  state.voice.enabled = saved.enabled;
  state.voice.rate = saved.rate;
  state.voice.voiceURI = saved.voiceURI;
  el.voiceEnabled.checked = saved.enabled;
  el.voiceRate.value = String(saved.rate);
  el.voiceHandsFree.checked = state.voice.handsFree;
  updateRateLabel();
  const synthesis = "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
  if (!synthesis) {
    state.voice.enabled = false;
    el.voiceEnabled.checked = false;
    el.voiceEnabled.disabled = true;
    el.voiceSelect.disabled = true;
    el.voiceRate.disabled = true;
    el.voiceTest.disabled = true;
    el.speakToggle.disabled = true;
    el.voiceNote.textContent = "Spoken replies are not supported in this browser.";
  } else {
    loadVoices();
    if (typeof window.speechSynthesis.addEventListener === "function") {
      window.speechSynthesis.addEventListener("voiceschanged", loadVoices);
    }
  }
  if (!("SpeechRecognition" in window || "webkitSpeechRecognition" in window)) {
    el.mic.disabled = true;
    el.mic.title = "Voice input is not supported in this browser.";
    el.mic.setAttribute("aria-label", "Voice input is not supported in this browser");
    el.voiceOrb.disabled = true;
    el.voiceOrbLabel.textContent = "Voice unavailable";
    el.voiceNote.textContent = "Voice input is not supported in this browser.";
  }
  el.voiceEnabled.addEventListener("change", () => setVoiceEnabled(el.voiceEnabled.checked));
  el.speakToggle.addEventListener("click", () => setVoiceEnabled(!state.voice.enabled));
  el.voiceSelect.addEventListener("change", () => {
    state.voice.voiceURI = el.voiceSelect.value;
    saveVoiceSettings();
  });
  el.voiceRate.addEventListener("input", () => {
    state.voice.rate = Number(el.voiceRate.value);
    updateRateLabel();
    saveVoiceSettings();
  });
  el.voiceTest.addEventListener("click", () => speak("Hello, I am JOSEPH. This is how I sound."));
  el.mic.addEventListener("click", toggleListening);
  updateVoiceUI();
  updateVoiceSendState();
}

function loadVoices() {
  if (!("speechSynthesis" in window)) return;
  const voices = window.speechSynthesis.getVoices();
  el.voiceSelect.replaceChildren();
  if (voices.length === 0) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "System default";
    el.voiceSelect.append(option);
    return;
  }
  for (const voice of voices) {
    const option = document.createElement("option");
    option.value = voice.voiceURI;
    option.textContent = `${voice.name} — ${voice.lang}`;
    el.voiceSelect.append(option);
  }
  const saved = voices.find((voice) => voice.voiceURI === state.voice.voiceURI);
  if (saved) el.voiceSelect.value = saved.voiceURI;
  else {
    state.voice.voiceURI = "";
    el.voiceSelect.value = "";
  }
}

function setVoiceEnabled(enabled) {
  if (enabled && !("speechSynthesis" in window)) return;
  state.voice.enabled = enabled;
  el.voiceEnabled.checked = enabled;
  if (!enabled) stopSpeaking();
  updateVoiceUI();
  saveVoiceSettings();
}

function updateVoiceUI() {
  el.speakToggle.setAttribute("aria-pressed", String(state.voice.enabled));
  el.speakToggle.classList.toggle("active", state.voice.enabled);
  el.voiceStatus.textContent = state.voice.enabled ? "on" : "off";
}

function updateRateLabel() {
  el.voiceRateValue.textContent = `${state.voice.rate.toFixed(2).replace(/0$/, "")}×`;
}

function toggleListening() {
  if (state.voice.listening && state.voice.chatRecognition) {
    state.voice.chatRecognition.stop();
    return;
  }
  if (state.busy) {
    el.voiceNote.textContent = "Wait for the current reply to finish.";
    return;
  }
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) return;
  stopSpeaking();
  stopVoiceRecognition();
  const recognition = new Recognition();
  state.voice.chatRecognition = recognition;
  recognition.lang = navigator.language || "en-US";
  recognition.interimResults = true;
  recognition.continuous = false;
  recognition.maxAlternatives = 1;
  const base = el.input.value.trim();
  let finalText = "";
  let failed = false;
  recognition.onstart = () => {
    state.voice.listening = true;
    el.mic.classList.add("listening");
    el.mic.setAttribute("aria-pressed", "true");
    el.mic.setAttribute("aria-label", "Stop voice input");
    el.voiceNote.textContent = "Listening…";
  };
  recognition.onresult = (event) => {
    let interim = "";
    for (let index = event.resultIndex; index < event.results.length; index += 1) {
      const transcript = event.results[index][0].transcript;
      if (event.results[index].isFinal) finalText += transcript;
      else interim += transcript;
    }
    const combined = `${base}${base ? " " : ""}${finalText}${interim}`.trim();
    el.input.value = combined;
    autosize();
    el.charCount.textContent = `${combined.length.toLocaleString()} / 12,000`;
  };
  recognition.onerror = (event) => {
    if (event.error === "aborted") return;
    failed = true;
    const messages = {
      "not-allowed": "Microphone permission was denied.",
      "service-not-allowed": "Speech recognition is blocked by the browser.",
      "no-speech": "No speech was detected.",
      network: "The speech service could not be reached.",
    };
    el.voiceNote.textContent = messages[event.error] || `Voice input failed (${event.error}).`;
  };
  recognition.onend = () => {
    state.voice.listening = false;
    state.voice.chatRecognition = null;
    el.mic.classList.remove("listening");
    el.mic.setAttribute("aria-pressed", "false");
    el.mic.setAttribute("aria-label", "Start voice input");
    if (!failed && el.voiceNote.textContent === "Listening…") el.voiceNote.textContent = "Voice input ready.";
    el.input.focus();
  };
  try {
    recognition.start();
  } catch {
    el.voiceNote.textContent = "Voice input could not start.";
  }
}

function toggleVoiceListening() {
  if (state.voice.listening && state.voice.recognition) {
    state.voice.recognition.stop();
    return;
  }
  if (state.busy) {
    toast("Wait for JOSEPH to finish this turn.");
    return;
  }
  startVoiceListening();
}

function startVoiceListening() {
  if (state.busy || state.voice.listening) return;
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) {
    toast("Voice input is not supported in this browser.");
    return;
  }
  stopSpeaking();
  stopVoiceRecognition();
  const recognition = new Recognition();
  state.voice.recognition = recognition;
  recognition.lang = navigator.language || "en-US";
  recognition.interimResults = true;
  recognition.continuous = false;
  recognition.maxAlternatives = 1;
  state.voice.interim = "";
  let finalText = state.voice.draft;
  let failed = false;
  recognition.onstart = () => {
    state.voice.listening = true;
    setVoiceOrb("listening");
    el.voiceLive.textContent = "Listening…";
    el.voiceLive.classList.add("interim");
  };
  recognition.onresult = (event) => {
    let interim = "";
    for (let index = event.resultIndex; index < event.results.length; index += 1) {
      const transcript = event.results[index][0].transcript;
      if (event.results[index].isFinal) finalText += transcript;
      else interim += transcript;
    }
    state.voice.draft = finalText.trim();
    state.voice.interim = interim.trim();
    el.voiceLive.textContent = `${state.voice.draft}${state.voice.interim ? ` ${state.voice.interim}` : ""}`.trim() || "Listening…";
    el.voiceLive.classList.toggle("interim", Boolean(state.voice.interim));
    updateVoiceSendState();
  };
  recognition.onerror = (event) => {
    if (event.error === "aborted") return;
    failed = true;
    const messages = {
      "not-allowed": "Microphone permission was denied.",
      "service-not-allowed": "Speech recognition is blocked by the browser.",
      "no-speech": "No speech was detected.",
      network: "The speech service could not be reached.",
    };
    el.voiceLive.textContent = messages[event.error] || `Voice input failed (${event.error}).`;
    el.voiceLive.classList.remove("interim");
  };
  recognition.onend = () => {
    state.voice.listening = false;
    state.voice.recognition = null;
    updateVoiceSendState();
    if (failed) {
      setVoiceOrb("idle");
      return;
    }
    if (state.voice.draft) {
      el.voiceLive.textContent = state.voice.draft;
      el.voiceLive.classList.remove("interim");
      setVoiceOrb("ready");
      if (state.voice.handsFree) state.voice.autoTimer = window.setTimeout(sendVoiceDraft, 450);
    } else {
      el.voiceLive.textContent = "Tap the orb and speak.";
      el.voiceLive.classList.remove("interim");
      setVoiceOrb("idle");
    }
  };
  try {
    recognition.start();
  } catch {
    el.voiceLive.textContent = "Voice input could not start.";
    setVoiceOrb("idle");
  }
}

function stopVoiceRecognition() {
  if (state.voice.recognition) {
    state.voice.recognition.stop();
    state.voice.recognition = null;
  }
  if (state.voice.autoTimer) {
    window.clearTimeout(state.voice.autoTimer);
    state.voice.autoTimer = null;
  }
}

function setVoiceOrb(mode) {
  el.voiceOrb.classList.toggle("listening", mode === "listening");
  el.voiceOrb.classList.toggle("thinking", mode === "thinking");
  el.voiceOrb.classList.toggle("speaking", mode === "speaking");
  const labels = {
    idle: "Tap to speak",
    listening: "Listening…",
    thinking: "Thinking…",
    ready: "Send when ready",
    speaking: "Speaking…",
  };
  el.voiceOrbLabel.textContent = labels[mode] || labels.idle;
}

function updateVoiceSendState() {
  el.voiceSend.disabled = state.busy || !state.voice.draft.trim();
}

function sendVoiceDraft() {
  if (state.voice.autoTimer) {
    window.clearTimeout(state.voice.autoTimer);
    state.voice.autoTimer = null;
  }
  const text = state.voice.draft.trim();
  if (!text || state.busy) return;
  state.voice.draft = "";
  state.voice.interim = "";
  updateVoiceSendState();
  el.voiceLive.textContent = "Thinking…";
  el.voiceLive.classList.remove("interim");
  send(text, {
    container: el.voiceMessages,
    scrollTarget: el.voiceMessages,
    clearInput: false,
    voice: true,
    onSpoken: () => {
      if (state.voice.handsFree && state.view === "voice") window.setTimeout(startVoiceListening, 350);
      else setVoiceOrb("idle");
    },
  });
}

function clearVoiceTranscript() {
  stopVoiceRecognition();
  stopSpeaking();
  state.voice.draft = "";
  state.voice.interim = "";
  el.voiceMessages.replaceChildren();
  el.voiceLive.textContent = "Your words will appear here as you speak.";
  el.voiceLive.classList.remove("interim");
  updateVoiceSendState();
  setVoiceOrb("idle");
}

function speak(text, onDone) {
  if (!state.voice.enabled || !("speechSynthesis" in window)) {
    window.setTimeout(() => onDone?.(), 0);
    return;
  }
  const clean = speechText(text);
  if (!clean) {
    window.setTimeout(() => onDone?.(), 0);
    return;
  }
  stopSpeaking();
  const utterance = new SpeechSynthesisUtterance(clean);
  const voice = window.speechSynthesis.getVoices().find((item) => item.voiceURI === state.voice.voiceURI);
  if (voice) utterance.voice = voice;
  utterance.lang = voice?.lang || navigator.language || "en-US";
  utterance.rate = state.voice.rate;
  utterance.onstart = () => {
    state.voice.speaking = true;
    el.speakToggle.classList.add("speaking");
    if (state.view === "voice") setVoiceOrb("speaking");
  };
  utterance.onend = () => {
    state.voice.speaking = false;
    el.speakToggle.classList.remove("speaking");
    onDone?.();
  };
  utterance.onerror = () => {
    state.voice.speaking = false;
    el.speakToggle.classList.remove("speaking");
    onDone?.();
  };
  window.speechSynthesis.speak(utterance);
}

function stopSpeaking() {
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  state.voice.speaking = false;
  el.speakToggle.classList.remove("speaking");
  if (state.view === "voice" && !state.busy) setVoiceOrb("idle");
}

function speechText(text) {
  return text
    .replace(/```[\s\S]*?```/g, " Code block omitted. ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/\[\d+\]/g, "")
    .replace(/[#>*_|]/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 6000);
}

function loadVoiceSettings() {
  try {
    const saved = JSON.parse(localStorage.getItem("joseph.voice") || "{}");
    const rate = Number(saved.rate);
    return {
      enabled: Boolean(saved.enabled),
      rate: rate >= 0.7 && rate <= 1.5 ? rate : 1,
      voiceURI: typeof saved.voiceURI === "string" ? saved.voiceURI : "",
    };
  } catch {
    return { enabled: false, rate: 1, voiceURI: "" };
  }
}

function saveVoiceSettings() {
  localStorage.setItem("joseph.voice", JSON.stringify({
    enabled: state.voice.enabled,
    rate: state.voice.rate,
    voiceURI: state.voice.voiceURI,
  }));
}

async function loadMemory() {
  try {
    const data = await api("/api/memory");
    renderMemoryStats(data);
    const settings = data.settings || {};
    const history = Number(settings.history_limit) || 20;
    el.memoryHistory.value = String(history);
    el.memoryHistoryValue.textContent = `${history} messages`;
    const retention = String(settings.retention_days ?? 30);
    if (!Array.from(el.memoryRetention.options).some((option) => option.value === retention)) {
      const option = document.createElement("option");
      option.value = retention;
      option.textContent = `${retention} days`;
      el.memoryRetention.append(option);
    }
    el.memoryRetention.value = retention;
    el.memoryNote.textContent = "Settings are stored on the server and apply to this workspace.";
  } catch (error) {
    if (error.status !== 401) el.memoryNote.textContent = error.message;
  }
}

function renderMemoryStats(data) {
  const stats = data.stats || {};
  const knowledge = data.knowledge || {};
  const cards = [
    ["Conversations", stats.conversations ?? 0, "in your archive"],
    ["Messages", stats.messages ?? 0, `${formatBytes(stats.message_chars || 0)} of text`],
    ["Documents", knowledge.documents ?? 0, `${knowledge.chunks ?? 0} searchable chunks`],
    ["Storage", formatBytes(stats.database_bytes || 0), stats.storage || "sqlite"],
  ];
  el.memoryStats.replaceChildren();
  for (const [label, value, note] of cards) {
    const card = document.createElement("div");
    card.className = "stat-card";
    const labelNode = document.createElement("span");
    labelNode.className = "stat-label";
    labelNode.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = String(value);
    const small = document.createElement("small");
    small.textContent = note;
    card.append(labelNode, strong, small);
    el.memoryStats.append(card);
  }
}

async function saveMemory(event) {
  event.preventDefault();
  el.memorySave.disabled = true;
  el.memoryNote.textContent = "Saving…";
  try {
    const data = await api("/api/memory", {
      method: "PATCH",
      body: JSON.stringify({
        history_limit: Number(el.memoryHistory.value),
        retention_days: Number(el.memoryRetention.value),
      }),
    });
    renderMemoryStats(data);
    if (state.meta) {
      state.meta.history_limit = data.settings.history_limit;
      state.meta.retention_days = data.settings.retention_days;
    }
    updateRetentionNote(data.settings.retention_days);
    el.memoryNote.textContent = "Memory settings saved.";
    toast("Memory settings saved.");
  } catch (error) {
    el.memoryNote.textContent = error.message;
  } finally {
    el.memorySave.disabled = false;
  }
}

async function clearAllConversations() {
  if (state.conversations.length === 0) {
    toast("There are no conversations to delete.");
    return;
  }
  if (!window.confirm("Delete every saved conversation? This cannot be undone.")) return;
  try {
    await api("/api/conversations", { method: "DELETE" });
    state.currentId = null;
    el.messages.replaceChildren();
    el.voiceMessages.replaceChildren();
    showEmpty();
    await loadConversations();
    await loadMemory();
    toast("Conversation memory cleared.");
  } catch (error) {
    addErrorMessage(error.message);
  }
}

async function initAdmin() {
  const configured = Boolean(state.meta?.admin?.configured);
  if (configured && !state.adminToken) {
    el.adminGate.hidden = false;
    el.adminContent.hidden = true;
    el.adminRefresh.hidden = true;
    el.adminNote.textContent = "Enter the admin token configured on the server.";
    return;
  }
  await loadAdmin();
}

async function loadAdmin() {
  el.adminNote.textContent = "Loading dashboard…";
  try {
    const data = await api("/api/admin/overview", {
      admin: true,
      headers: state.adminToken ? { "X-Admin-Token": state.adminToken } : {},
    });
    renderAdmin(data);
    el.adminGate.hidden = true;
    el.adminContent.hidden = false;
    el.adminRefresh.hidden = false;
    el.adminNote.textContent = "";
  } catch (error) {
    el.adminContent.hidden = true;
    el.adminGate.hidden = false;
    el.adminRefresh.hidden = true;
    if (error.status === 401) {
      state.adminToken = "";
      sessionStorage.removeItem("joseph.adminToken");
      el.adminNote.textContent = "That token was not accepted.";
    } else {
      el.adminNote.textContent = error.message;
    }
  }
}

async function unlockAdmin(event) {
  event.preventDefault();
  const token = el.adminToken.value.trim();
  if (!token) return;
  state.adminToken = token;
  sessionStorage.setItem("joseph.adminToken", token);
  await loadAdmin();
  if (!el.adminContent.hidden) el.adminToken.value = "";
}

function forgetAdminToken() {
  state.adminToken = "";
  sessionStorage.removeItem("joseph.adminToken");
  el.adminContent.hidden = true;
  el.adminGate.hidden = false;
  el.adminRefresh.hidden = true;
  el.adminNote.textContent = "Token forgotten for this tab.";
}

function renderAdmin(data) {
  const storage = data.storage || {};
  const knowledge = data.knowledge || {};
  const app = data.app || {};
  const cards = [
    ["Conversations", storage.conversations ?? 0, `${storage.messages ?? 0} messages`],
    ["Documents", knowledge.documents ?? 0, `${knowledge.chunks ?? 0} chunks`],
    ["Database", formatBytes(storage.database_bytes || 0), storage.backend || "sqlite"],
    ["Uptime", formatDuration(app.uptime_seconds), app.version ? `v${app.version}` : "this instance"],
  ];
  el.adminStats.replaceChildren();
  for (const [label, value, note] of cards) {
    const card = document.createElement("div");
    card.className = "stat-card";
    const labelNode = document.createElement("span");
    labelNode.className = "stat-label";
    labelNode.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = String(value);
    const small = document.createElement("small");
    small.textContent = note;
    card.append(labelNode, strong, small);
    el.adminStats.append(card);
  }
  const system = data.system || {};
  const workspace = data.workspace || {};
  const providers = data.providers || {};
  const systemRows = [
    ["Python", system.python || "—"],
    ["Platform", system.platform || "—"],
    ["Storage", storage.backend || "—"],
    ["Database size", formatBytes(storage.database_bytes || 0)],
    ["Disk free", formatBytes(system.disk_free_bytes || 0)],
    ["Load (1m)", Number(system.load_1m || 0).toFixed(2)],
    ["Workspace", `${workspace.files ?? 0} files · ${formatBytes(workspace.bytes || 0)}`],
    ["Workspace path", workspace.path || "—"],
    ["Default provider", providers.default || "—"],
    ["Local model", providers.local_model || "—"],
    ["Cloud model", providers.cloud_model || (providers.cloud_configured ? "configured" : "not configured")],
  ];
  renderDetailList(el.adminSystem, systemRows);
  const capabilities = data.capabilities || {};
  const capabilityRows = [
    ["Tools", capabilities.tools ? "enabled" : "disabled"],
    ["Agent mode", capabilities.agent ? "enabled" : "disabled"],
    ["Sandbox", capabilities.sandbox || "unavailable"],
    ["Integrations", (capabilities.integrations || []).join(", ") || "none"],
    ["Web search", capabilities.web_search ? capabilities.search : "not configured"],
    ["Academic search", capabilities.academic_search ? "enabled" : "disabled"],
    ["Research", capabilities.research ? "enabled" : "disabled"],
    ["Knowledge", capabilities.knowledge ? "enabled" : "disabled"],
    ["Voice", capabilities.voice || "browser"],
  ];
  renderDetailList(el.adminCapabilities, capabilityRows);
  renderRecent(el.adminRecent, data.recent_conversations || [], (item) => [
    item.title,
    `${item.message_count} msg · ${relativeDate(item.updated_at)}`,
  ]);
  renderRecent(el.adminDocs, data.recent_documents || [], (item) => [
    item.name,
    `${item.chunk_count} chunks · ${formatBytes(item.size)}`,
  ]);
}

function renderDetailList(container, rows) {
  container.replaceChildren();
  for (const [label, value] of rows) {
    const row = document.createElement("div");
    row.className = "detail-row";
    const dt = document.createElement("span");
    dt.textContent = label;
    const dd = document.createElement("span");
    dd.textContent = String(value);
    row.append(dt, dd);
    container.append(row);
  }
}

function renderRecent(container, items, mapper) {
  container.replaceChildren();
  if (items.length === 0) {
    const empty = document.createElement("p");
    empty.className = "recent-empty";
    empty.textContent = "Nothing here yet.";
    container.append(empty);
    return;
  }
  for (const item of items) {
    const [title, meta] = mapper(item);
    const row = document.createElement("div");
    row.className = "recent-item";
    const titleNode = document.createElement("span");
    titleNode.className = "recent-title";
    titleNode.textContent = title;
    const metaNode = document.createElement("span");
    metaNode.className = "recent-meta";
    metaNode.textContent = meta;
    row.append(titleNode, metaNode);
    container.append(row);
  }
}

async function clearAllConversationsFromAdmin() {
  if (!window.confirm("Delete every conversation for every browser session? This cannot be undone.")) return;
  try {
    const result = await api("/api/admin/conversations", {
      method: "DELETE",
      admin: true,
      headers: state.adminToken ? { "X-Admin-Token": state.adminToken } : {},
    });
    state.currentId = null;
    el.messages.replaceChildren();
    el.voiceMessages.replaceChildren();
    showEmpty();
    await loadConversations();
    await loadAdmin();
    toast(`Deleted ${result.deleted} conversation${result.deleted === 1 ? "" : "s"}.`);
  } catch (error) {
    el.adminNote.textContent = error.message;
  }
}

function setupPwa() {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    state.installPrompt = event;
    updateInstallUI();
  });
  window.addEventListener("appinstalled", () => {
    state.installPrompt = null;
    updateInstallUI();
    toast("JOSEPH is installed.");
  });
  if (/iphone|ipad|ipod/i.test(navigator.userAgent)) updateInstallUI();
  updateInstallUI();
}

function updateInstallUI() {
  const canInstall = Boolean(state.installPrompt) || /iphone|ipad|ipod/i.test(navigator.userAgent);
  el.installApp.hidden = !canInstall;
  el.installAppTop.hidden = !canInstall;
}

async function installApp() {
  if (state.installPrompt) {
    state.installPrompt.prompt();
    const choice = await state.installPrompt.userChoice;
    if (choice.outcome === "accepted") toast("Installing JOSEPH…");
    state.installPrompt = null;
    updateInstallUI();
    return;
  }
  toast("Open your browser menu and choose “Install app” or “Add to Home Screen”.");
}

async function shareApp() {
  const url = state.meta?.public_url || window.location.href.split("#")[0];
  const payload = {
    title: "JOSEPH — Universal AI Assistant",
    text: "A private AI workspace for thinking, research, and getting work done.",
    url,
  };
  try {
    if (navigator.share) {
      await navigator.share(payload);
      return;
    }
    await navigator.clipboard.writeText(url);
    toast("Link copied.");
  } catch {
    toast(url);
  }
}

async function logout() {
  try {
    await api("/api/logout", { method: "POST" });
  } catch {
    // The cookie may already be gone; still leave the app.
  }
  window.location.href = "/login";
}

function toast(message) {
  if (!message) return;
  el.toast.textContent = message;
  el.toast.classList.add("show");
  if (state.toastTimer) window.clearTimeout(state.toastTimer);
  state.toastTimer = window.setTimeout(() => {
    el.toast.classList.remove("show");
    state.toastTimer = null;
  }, 3200);
}
