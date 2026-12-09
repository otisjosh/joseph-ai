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
  voice: {
    enabled: false,
    voiceURI: "",
    rate: 1,
    listening: false,
    speaking: false,
  },
};

let recognition = null;

const el = {
  rail: document.getElementById("rail"),
  scrim: document.getElementById("scrim"),
  menu: document.getElementById("menu"),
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
  statusDot: document.getElementById("status-dot"),
  statusText: document.getElementById("status-text"),
  retentionNote: document.getElementById("retention-note"),
  modelChip: document.getElementById("model-chip"),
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
};

init();

async function init() {
  bindEvents();
  setupVoice();
  try {
    state.meta = await api("/api/meta");
  } catch {
    state.meta = null;
  }
  if (!["local", "cloud"].includes(state.provider)) state.provider = "local";
  updateProviderUI();
  updateModeUI();
  await loadDocuments();
  await loadConversations();
  if (state.conversations.length > 0) {
    await openConversation(state.conversations[0].id, { scroll: false });
  } else {
    showEmpty();
  }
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
    closeRail();
    renderConversations();
    el.input.focus();
  });

  el.clearAll.addEventListener("click", async () => {
    if (state.conversations.length === 0) return;
    if (!window.confirm("Delete every saved conversation? This cannot be undone.")) return;
    try {
      await api("/api/conversations", { method: "DELETE" });
      state.currentId = null;
      el.messages.replaceChildren();
      showEmpty();
      await loadConversations();
    } catch (error) {
      addErrorMessage(error.message);
    }
  });

  el.menu.addEventListener("click", () => {
    const open = el.rail.classList.toggle("open");
    el.scrim.hidden = !open;
    el.menu.setAttribute("aria-expanded", String(open));
  });

  el.scrim.addEventListener("click", closeRail);

  el.prompts.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.research === "true") setResearch(true);
    if (button.dataset.agent === "true") setAgent(true);
    el.input.value = button.textContent;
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

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeRail();
  });
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || `Request failed (${response.status}).`);
  }
  if (response.status === 204) return null;
  return response.json();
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
  el.knowledgeCount.textContent = state.documents.length;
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
      el.knowledgeNote.textContent = `${file.name} is larger than the ${Math.round(
        state.uploadMaxBytes / 1024,
      )} KB limit.`;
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
  } else if (failed > 0) {
    el.knowledgeNote.textContent = "No documents were added.";
  }
}

async function uploadFile(file) {
  const form = new FormData();
  form.append("file", file);
  form.append("provider", state.provider);
  const response = await fetch("/api/documents/upload", {
    method: "POST",
    body: form,
  });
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
    el.statusText.textContent = "Archive unavailable";
    el.statusDot.className = "status-dot off";
    console.error(error);
  }
}

function updateRetentionNote(days) {
  if (days === 0) {
    el.retentionNote.textContent = "Kept on this machine until you delete them.";
  } else {
    el.retentionNote.textContent = `Expires after ${days} day${days === 1 ? "" : "s"} of inactivity.`;
  }
}

function renderConversations() {
  el.conversations.replaceChildren();
  for (const conversation of state.conversations) {
    const node = el.conversationTemplate.content.firstElementChild.cloneNode(true);
    node.dataset.id = conversation.id;
    node.querySelector(".conversation-title").textContent = conversation.title;
    const count = conversation.message_count;
    node.querySelector(".conversation-meta").textContent =
      `${count} message${count === 1 ? "" : "s"} · ${relativeDate(conversation.updated_at)}`;
    node.classList.toggle("active", conversation.id === state.currentId);
    node.addEventListener("click", () => openConversation(conversation.id));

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
    closeRail();
    if (options.scroll !== false) scrollToBottom();
  } catch (error) {
    addErrorMessage(error.message);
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
  scrollToBottom();
}

function showEmpty() {
  el.empty.hidden = false;
  el.messages.replaceChildren();
  el.input.focus();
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
  el.input.placeholder = state.agent
    ? "Give JOSEPH a task…"
    : state.research
      ? "Ask for a research brief…"
      : "Ask JOSEPH anything…";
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
      button.title = state.meta.cloud_configured
        ? "Use the OpenAI API"
        : "Add OPENAI_API_KEY to the server .env file to enable cloud mode";
    }
  });

  const models = state.meta?.models || {};
  const model = models[state.provider] || "—";
  el.modelChip.textContent = `${state.provider === "local" ? "Ollama" : "OpenAI"} · ${model}`;

  if (state.meta) {
    el.statusDot.className = "status-dot ok";
    el.statusText.textContent = providerStatusText();
  }
}

function setBusy(busy) {
  state.busy = busy;
  el.send.classList.toggle("stop", busy);
  el.send.setAttribute("aria-label", busy ? "Stop generating" : "Send message");
  el.input.disabled = busy;
  if (!busy) el.input.focus();
}

function abortStream() {
  stopSpeaking();
  if (state.controller) state.controller.abort();
}

async function send(rawText) {
  const text = rawText.trim();
  if (!text || state.busy) return;

  stopSpeaking();
  const useAgent = state.agent;
  const useResearch = !useAgent && state.research;
  let conversationId = state.currentId;
  let userElement = null;
  let assistantElement = null;

  setBusy(true);
  el.input.value = "";
  autosize();
  el.charCount.textContent = "";

  try {
    if (!conversationId) {
      const conversation = await api("/api/conversations", {
        method: "POST",
        body: JSON.stringify({ provider: state.provider }),
      });
      conversationId = conversation.id;
      state.currentId = conversation.id;
    }

    el.empty.hidden = true;
    userElement = addMessageElement("user", text);
    assistantElement = addMessageElement("assistant", "", { streaming: true });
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
        scrollToBottom();
      },
      onError: (detail) => {
        streamError = detail;
      },
      onDone: (info) => {
        doneInfo = info;
      },
      onSources: (info) => {
        sources = info.sources || [];
        warning = info.warning || null;
      },
      onTool: (tool) => addToolNote(assistantElement, tool),
      onStep: (step) => addResearchStep(assistantElement, step),
    });

    assistantElement.classList.remove("streaming");
    if (streamError) throw new Error(streamError);
    if (!content) throw new Error("The AI provider returned an empty response.");

    addMessageFooter(assistantElement, content, doneInfo?.model, sources, warning);
    speak(content);
    await loadConversations();
    el.statusDot.className = "status-dot ok";
    el.statusText.textContent = providerStatusText();
  } catch (error) {
    if (error.name === "AbortError") {
      userElement?.remove();
      assistantElement?.remove();
      el.input.value = text;
      autosize();
      el.input.focus();
    } else {
      userElement?.remove();
      assistantElement?.remove();
      addErrorMessage(error.message);
      el.input.value = text;
      autosize();
      el.input.focus();
    }
  } finally {
    state.controller = null;
    setBusy(false);
  }
}

async function consumeStream(conversationId, text, handlers) {
  const {
    onDelta,
    onError,
    onDone,
    onSources,
    onTool,
    onStep,
    path = "messages/stream",
    agent = false,
  } = handlers;
  const controller = new AbortController();
  state.controller = controller;

  const response = await fetch(
    `/api/conversations/${conversationId}/${path}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: text,
        provider: state.provider,
        ...(agent ? { agent: true } : {}),
      }),
      signal: controller.signal,
    },
  );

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
      if (event.event === "delta" || event.event === "message") {
        onDelta(String(event.data.delta || ""));
      } else if (event.event === "error") {
        onError(event.data.detail || "The AI provider could not complete the request.");
      } else if (event.event === "done") {
        onDone(event.data);
      } else if (event.event === "sources") {
        onSources(event.data);
      } else if (event.event === "tool") {
        onTool(event.data);
      } else if (event.event === "step") {
        onStep?.(event.data);
      }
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
  if (role === "assistant") {
    body.innerHTML = renderMarkdown(content);
  } else {
    body.textContent = content;
  }

  article.append(label, body);
  if (
    role === "assistant" &&
    !options.streaming &&
    (options.model || (options.sources && options.sources.length > 0))
  ) {
    addMessageFooter(article, content, options.model, options.sources || []);
  }
  el.messages.append(article);
  if (options.animate !== false) scrollToBottom();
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
  scrollToBottom();
}

function addToolNote(article, info) {
  if (!article) return;
  const note = document.createElement("div");
  note.className = "tool-note";
  note.textContent = `Tool · ${info.name}`;
  if (info.arguments) {
    const detail =
      typeof info.arguments === "string"
        ? info.arguments
        : JSON.stringify(info.arguments);
    note.title = detail.length > 500 ? `${detail.slice(0, 500)}…` : detail;
  }
  const content = article.querySelector(".content");
  article.insertBefore(note, content);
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
    badge.title = sources
      .map((source) => {
        const parts = [sourceLabel(source)];
        if (source.url) parts.push(source.url);
        if (typeof source.score === "number") {
          parts.push(`${Math.round(source.score * 100)}% match`);
        }
        return parts.join(" · ");
      })
      .join("\n");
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

  const links = sources
    .map((source, index) => ({
      label: sourceLabel(source),
      href: safeHttpUrl(source.url),
      index,
    }))
    .filter((link) => link.href);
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

function addErrorMessage(detail) {
  const article = document.createElement("article");
  article.className = "msg assistant error";
  const label = document.createElement("div");
  label.className = "msg-label";
  label.textContent = "Notice";
  const body = document.createElement("div");
  body.className = "content";
  body.textContent = detail;
  article.append(label, body);
  el.messages.append(article);
  scrollToBottom();
}

function autosize() {
  el.input.style.height = "auto";
  el.input.style.height = `${Math.min(el.input.scrollHeight, 180)}px`;
}

function scrollToBottom() {
  el.thread.scrollTop = el.thread.scrollHeight;
}

function closeRail() {
  el.rail.classList.remove("open");
  el.scrim.hidden = true;
  el.menu.setAttribute("aria-expanded", "false");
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
    .replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>',
    );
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
  updateRateLabel();

  const synthesis =
    "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;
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
  }

  el.voiceEnabled.addEventListener("change", () =>
    setVoiceEnabled(el.voiceEnabled.checked),
  );
  el.speakToggle.addEventListener("click", () =>
    setVoiceEnabled(!state.voice.enabled),
  );
  el.voiceSelect.addEventListener("change", () => {
    state.voice.voiceURI = el.voiceSelect.value;
    saveVoiceSettings();
  });
  el.voiceRate.addEventListener("input", () => {
    state.voice.rate = Number(el.voiceRate.value);
    updateRateLabel();
    saveVoiceSettings();
  });
  el.voiceTest.addEventListener("click", () =>
    speak("Hello, I am JOSEPH. This is how I sound."),
  );
  el.mic.addEventListener("click", toggleListening);
  updateVoiceUI();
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
  if (saved) {
    el.voiceSelect.value = saved.voiceURI;
  } else {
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
  if (state.voice.listening) {
    recognition?.stop();
    return;
  }
  if (state.busy) {
    el.voiceNote.textContent = "Wait for the current reply to finish.";
    return;
  }
  const Recognition =
    window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) return;

  stopSpeaking();
  recognition = new Recognition();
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
    el.voiceNote.textContent =
      messages[event.error] || `Voice input failed (${event.error}).`;
  };

  recognition.onend = () => {
    state.voice.listening = false;
    el.mic.classList.remove("listening");
    el.mic.setAttribute("aria-pressed", "false");
    el.mic.setAttribute("aria-label", "Start voice input");
    if (!failed && el.voiceNote.textContent === "Listening…") {
      el.voiceNote.textContent = "Voice input ready.";
    }
    el.input.focus();
  };

  try {
    recognition.start();
  } catch {
    el.voiceNote.textContent = "Voice input could not start.";
  }
}

function speak(text) {
  if (!state.voice.enabled || !("speechSynthesis" in window)) return;
  const clean = speechText(text);
  if (!clean) return;

  stopSpeaking();
  const utterance = new SpeechSynthesisUtterance(clean);
  const voice = window.speechSynthesis
    .getVoices()
    .find((item) => item.voiceURI === state.voice.voiceURI);
  if (voice) utterance.voice = voice;
  utterance.lang = voice?.lang || navigator.language || "en-US";
  utterance.rate = state.voice.rate;
  utterance.onstart = () => {
    state.voice.speaking = true;
    el.speakToggle.classList.add("speaking");
  };
  utterance.onend = () => {
    state.voice.speaking = false;
    el.speakToggle.classList.remove("speaking");
  };
  utterance.onerror = () => {
    state.voice.speaking = false;
    el.speakToggle.classList.remove("speaking");
  };
  window.speechSynthesis.speak(utterance);
}

function stopSpeaking() {
  if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  state.voice.speaking = false;
  el.speakToggle.classList.remove("speaking");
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
  localStorage.setItem(
    "joseph.voice",
    JSON.stringify({
      enabled: state.voice.enabled,
      rate: state.voice.rate,
      voiceURI: state.voice.voiceURI,
    }),
  );
}
