"use strict";

const $ = (selector, root = document) => root.querySelector(selector);

const state = {
  sessions: [],
  activeId: null,
  messages: [],
  streaming: false,
  controller: null,
  streamToken: 0,
  model: "",
};

let stickToBottom = true;

const PENCIL_SVG =
  '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
  'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';

const TRASH_SVG =
  '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
  'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
  '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/>' +
  '<path d="M10 11v6M14 11v6"/></svg>';

/* ------------------------------------------------------------------ utils */

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const data = await response.json();
      if (data && data.error) message = data.error;
    } catch (error) {
      /* ignore non-JSON error bodies */
    }
    throw new Error(message);
  }
  if (response.status === 204) return null;
  return response.json();
}

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (char) => {
    return {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[char];
  });
}

function iconButton(action, label, svg) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-btn";
  button.dataset.action = action;
  button.setAttribute("aria-label", label);
  button.title = label;
  button.innerHTML = svg;
  return button;
}

/* -------------------------------------------------------------- rendering */

function renderSessions() {
  const list = $("#sessionList");
  list.innerHTML = "";
  $("#emptyHint").hidden = state.sessions.length > 0;

  for (const session of state.sessions) {
    const item = document.createElement("div");
    item.className =
      "session-item" + (session.id === state.activeId ? " active" : "");
    item.dataset.id = session.id;

    const title = document.createElement("button");
    title.type = "button";
    title.className = "session-title";
    title.textContent = session.title || "New chat";
    title.title = session.title || "New chat";
    title.addEventListener("click", () => openSession(session.id));

    const actions = document.createElement("div");
    actions.className = "session-actions";
    actions.append(
      iconButton("rename", "Rename chat", PENCIL_SVG),
      iconButton("delete", "Delete chat", TRASH_SVG),
    );

    item.append(title, actions);
    list.append(item);
  }
}

function renderMessages() {
  const wrap = $("#messages");
  const hasMessages = state.messages.length > 0;
  $("#welcome").hidden = hasMessages;
  wrap.hidden = !hasMessages;
  wrap.innerHTML = "";

  for (const message of state.messages) {
    const element = createMessageElement(message);
    message._el = element;
    wrap.append(element);
  }
  setStreamingUI(state.streaming);
}

function createMessageElement(message) {
  const outer = document.createElement("div");
  outer.className = `msg ${message.role}`;

  const inner = document.createElement("div");
  inner.className = "msg-inner";

  if (message.role === "user") {
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = message.content;
    inner.append(bubble);
  } else {
    const markdown = document.createElement("div");
    markdown.className = "markdown";
    markdown.innerHTML = renderMarkdown(message.content);
    inner.append(markdown);

    if (message.pending) inner.append(createTypingIndicator());
    if (message.error) inner.append(createErrorBox(message.error));
    if (!message.pending && !message.error && message.content) {
      inner.append(createCopyButton(message));
    }
  }

  outer.append(inner);
  return outer;
}

function createTypingIndicator() {
  const typing = document.createElement("div");
  typing.className = "typing";
  typing.setAttribute("aria-label", "Assistant is typing");
  typing.innerHTML = "<span></span><span></span><span></span>";
  return typing;
}

function createErrorBox(text) {
  const box = document.createElement("div");
  box.className = "msg-error";
  box.textContent = text;
  return box;
}

function createCopyButton(message) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "copy-btn";
  button.textContent = "Copy";
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(message.content);
      button.textContent = "Copied";
      setTimeout(() => {
        button.textContent = "Copy";
      }, 1200);
    } catch (error) {
      /* clipboard unavailable; ignore */
    }
  });
  return button;
}

function updateAssistantElement(message) {
  const el = message._el;
  if (!el || !el.isConnected) {
    renderMessages();
    return;
  }
  const inner = el.querySelector(".msg-inner");
  if (!inner) return;

  const markdown = inner.querySelector(".markdown");
  if (markdown) markdown.innerHTML = renderMarkdown(message.content);

  const typing = inner.querySelector(".typing");
  if (message.pending && !typing) inner.append(createTypingIndicator());
  if (!message.pending && typing) typing.remove();

  const errorBox = inner.querySelector(".msg-error");
  if (message.error) {
    if (errorBox) errorBox.textContent = message.error;
    else inner.append(createErrorBox(message.error));
  } else if (errorBox) {
    errorBox.remove();
  }

  const copy = inner.querySelector(".copy-btn");
  if (!message.pending && !message.error && message.content && !copy) {
    inner.append(createCopyButton(message));
  }
  if (message.pending && copy) copy.remove();

  if (stickToBottom) scrollToBottom();
}

function setStreamingUI(on) {
  $("#sendBtn").hidden = on;
  $("#stopBtn").hidden = !on;
  $("#connStatus").textContent = on ? "Generating…" : "";
  $("#sendBtn").disabled = on ? true : !$("#input").value.trim();
}

function updateTitle(title) {
  $("#chatTitle").textContent = title || "New chat";
}

/* ---------------------------------------------------------------- markdown */

function renderMarkdown(text) {
  if (!text) return "";
  const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let inCode = false;
  let codeLang = "";
  let codeLines = [];
  let listType = null;

  const closeList = () => {
    if (listType) {
      out.push(`</${listType}>`);
      listType = null;
    }
  };

  for (const line of lines) {
    if (inCode) {
      if (/^\s*```/.test(line)) {
        const langClass = codeLang ? ` class="lang-${escapeHtml(codeLang)}"` : "";
        out.push(
          `<pre><code${langClass}>${escapeHtml(codeLines.join("\n"))}</code></pre>`,
        );
        inCode = false;
        codeLang = "";
        codeLines = [];
      } else {
        codeLines.push(line);
      }
      continue;
    }

    const fence = line.match(/^\s*```(\w*)\s*$/);
    if (fence) {
      closeList();
      inCode = true;
      codeLang = fence[1] || "";
      continue;
    }

    if (!line.trim()) {
      closeList();
      continue;
    }

    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      closeList();
      const level = heading[1].length;
      out.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
      continue;
    }

    if (/^\s*(---|\*\*\*|___)\s*$/.test(line)) {
      closeList();
      out.push("<hr>");
      continue;
    }

    const quote = line.match(/^\s*>\s?(.*)$/);
    if (quote) {
      closeList();
      out.push(`<blockquote>${inlineMarkdown(quote[1])}</blockquote>`);
      continue;
    }

    const bullet = line.match(/^\s*[-*+]\s+(.*)$/);
    const numbered = line.match(/^\s*(\d+)[.)]\s+(.*)$/);
    if (bullet || numbered) {
      const type = bullet ? "ul" : "ol";
      if (listType !== type) {
        closeList();
        out.push(`<${type}>`);
        listType = type;
      }
      out.push(`<li>${inlineMarkdown(bullet ? bullet[1] : numbered[2])}</li>`);
      continue;
    }

    closeList();
    out.push(`<p>${inlineMarkdown(line)}</p>`);
  }

  if (inCode) {
    out.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
  }
  closeList();
  return out.join("\n");
}

function inlineMarkdown(raw) {
  let text = escapeHtml(raw);
  const codes = [];
  text = text.replace(/`([^`]+)`/g, (match, code) => {
    codes.push(code);
    return `\u0000${codes.length - 1}\u0000`;
  });

  text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/__([^_]+)__/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  text = text.replace(/(^|[^_])_([^_\n]+)_/g, "$1<em>$2</em>");
  text = text.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>',
  );

  text = text.replace(/\u0000(\d+)\u0000/g, (match, index) => {
    return `<code>${codes[Number(index)]}</code>`;
  });
  return text;
}

/* --------------------------------------------------------------- scrolling */

function isNearBottom() {
  const el = $("#transcript");
  return el.scrollHeight - el.scrollTop - el.clientHeight < 80;
}

function scrollToBottom(force = false) {
  if (!force && !stickToBottom) return;
  const el = $("#transcript");
  el.scrollTop = el.scrollHeight;
}

function handleScroll() {
  stickToBottom = isNearBottom();
}

/* ---------------------------------------------------------------- sessions */

async function refreshSessions() {
  try {
    const data = await api("/api/sessions");
    state.sessions = data.sessions || [];
    renderSessions();
  } catch (error) {
    /* keep the current sidebar if the refresh failed */
  }
}

async function openSession(id) {
  if (state.streaming) {
    showToast("Press stop before switching chats");
    return;
  }
  let data;
  try {
    data = await api(`/api/sessions/${id}/messages`);
  } catch (error) {
    await refreshSessions();
    return;
  }
  state.activeId = id;
  state.messages = (data.messages || []).map((message) => ({ ...message }));
  const session = state.sessions.find((item) => item.id === id);
  updateTitle(session ? session.title : "New chat");
  renderMessages();
  renderSessions();
  closeSidebar();
  scrollToBottom(true);
  $("#input").focus();
}

async function newChat() {
  if (state.streaming) cancelStream();
  if (state.activeId && state.messages.length === 0) {
    closeSidebar();
    $("#input").focus();
    return;
  }
  try {
    const data = await api("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ title: "New chat" }),
    });
    state.sessions = [data.session, ...state.sessions];
    state.activeId = data.session.id;
    state.messages = [];
    updateTitle(data.session.title);
    renderMessages();
    renderSessions();
    closeSidebar();
    scrollToBottom(true);
    $("#input").focus();
  } catch (error) {
    showToast(error.message);
  }
}

async function deleteSession(id) {
  if (state.streaming) {
    showToast("Press stop before deleting a chat");
    return;
  }
  const session = state.sessions.find((item) => item.id === id);
  const label = session && session.title ? `"${session.title}"` : "this chat";
  if (!window.confirm(`Delete ${label}?`)) return;

  try {
    await api(`/api/sessions/${id}`, { method: "DELETE" });
  } catch (error) {
    showToast(error.message);
    return;
  }

  state.sessions = state.sessions.filter((item) => item.id !== id);
  if (state.activeId === id) {
    state.activeId = null;
    state.messages = [];
    if (state.sessions.length) {
      await openSession(state.sessions[0].id);
    } else {
      updateTitle("New chat");
      renderMessages();
      renderSessions();
    }
  } else {
    renderSessions();
  }
}

function startRename(id) {
  const item = document.querySelector(`.session-item[data-id="${id}"]`);
  if (!item) return;
  const titleEl = item.querySelector(".session-title");
  const session = state.sessions.find((entry) => entry.id === id);
  if (!titleEl || !session) return;

  const input = document.createElement("input");
  input.className = "session-rename";
  input.value = session.title || "New chat";
  input.maxLength = 80;
  titleEl.replaceWith(input);
  input.focus();
  input.select();

  let finished = false;
  const finish = async (save) => {
    if (finished) return;
    finished = true;
    const value = input.value.trim();
    if (save && value && value !== session.title) {
      try {
        const data = await api(`/api/sessions/${id}`, {
          method: "PATCH",
          body: JSON.stringify({ title: value }),
        });
        session.title = data.session.title;
        if (state.activeId === id) updateTitle(session.title);
      } catch (error) {
        showToast(error.message);
      }
    }
    renderSessions();
  };

  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      finish(true);
    } else if (event.key === "Escape") {
      finish(false);
    }
  });
  input.addEventListener("blur", () => finish(true));
}

/* ------------------------------------------------------------------ stream */

function cancelStream() {
  if (!state.streaming) return;
  state.streamToken += 1;
  state.streaming = false;
  if (state.controller) state.controller.abort();
  state.controller = null;
  setStreamingUI(false);
}

function stopStreaming() {
  if (state.controller) state.controller.abort();
}

async function ensureSession() {
  if (state.activeId) return true;
  try {
    const data = await api("/api/sessions", {
      method: "POST",
      body: JSON.stringify({ title: "New chat" }),
    });
    state.sessions = [data.session, ...state.sessions];
    state.activeId = data.session.id;
    updateTitle(data.session.title);
    renderSessions();
    return true;
  } catch (error) {
    showToast(error.message);
    return false;
  }
}

async function sendMessage(textOverride) {
  if (state.streaming) return;
  const input = $("#input");
  const text = (textOverride != null ? textOverride : input.value).trim();
  if (!text) return;
  if (text.length > 8000) {
    showToast("Message is too long (limit 8000 characters)");
    return;
  }
  if (!(await ensureSession())) return;

  input.value = "";
  autoResize();
  $("#sendBtn").disabled = true;

  const userMessage = { role: "user", content: text };
  const assistantMessage = { role: "assistant", content: "", pending: true };
  state.messages.push(userMessage, assistantMessage);
  stickToBottom = true;
  renderMessages();
  scrollToBottom(true);

  const token = ++state.streamToken;
  const controller = new AbortController();
  state.streaming = true;
  state.controller = controller;
  setStreamingUI(true);

  let queuedRender = false;
  const scheduleRender = () => {
    if (queuedRender) return;
    queuedRender = true;
    requestAnimationFrame(() => {
      queuedRender = false;
      if (token !== state.streamToken) return;
      updateAssistantElement(assistantMessage);
    });
  };

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: state.activeId, message: text }),
      signal: controller.signal,
    });

    if (!response.ok || !response.body) {
      let message = `Request failed (${response.status})`;
      try {
        const data = await response.json();
        if (data && data.error) message = data.error;
      } catch (error) {
        /* ignore */
      }
      throw new Error(message);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let boundary;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const line = frame
          .split("\n")
          .find((entry) => entry.startsWith("data: "));
        if (!line) continue;
        let event;
        try {
          event = JSON.parse(line.slice(6));
        } catch (error) {
          continue;
        }
        handleStreamEvent(event, assistantMessage, token, scheduleRender);
      }
    }

    if (token === state.streamToken) {
      assistantMessage.pending = false;
      updateAssistantElement(assistantMessage);
      await refreshSessions();
    }
  } catch (error) {
    if (error.name === "AbortError") {
      if (token === state.streamToken) {
        assistantMessage.pending = false;
        if (!assistantMessage.content) {
          state.messages = state.messages.filter(
            (message) => message !== assistantMessage,
          );
          renderMessages();
        } else {
          updateAssistantElement(assistantMessage);
        }
      }
    } else if (token === state.streamToken) {
      assistantMessage.pending = false;
      assistantMessage.error = error.message;
      updateAssistantElement(assistantMessage);
      scrollToBottom();
    }
  } finally {
    if (token === state.streamToken) {
      state.streaming = false;
      state.controller = null;
      setStreamingUI(false);
      refreshSessions();
    }
  }
}

function handleStreamEvent(event, assistantMessage, token, scheduleRender) {
  if (token !== state.streamToken) return;

  if (event.type === "session" && event.session) {
    if (event.session.id !== state.activeId) {
      state.activeId = event.session.id;
    }
    mergeSession(event.session);
    updateTitle(event.session.title);
    renderSessions();
    return;
  }

  if (event.type === "delta") {
    assistantMessage.content += event.delta;
    scheduleRender();
    return;
  }

  if (event.type === "error") {
    assistantMessage.pending = false;
    assistantMessage.error = event.error || "Something went wrong.";
    if (event.session) {
      mergeSession(event.session);
      if (event.session.id === state.activeId) {
        updateTitle(event.session.title);
      }
      renderSessions();
    }
    updateAssistantElement(assistantMessage);
    return;
  }

  if (event.type === "done") {
    assistantMessage.pending = false;
    if (event.session) {
      mergeSession(event.session);
      if (event.session.id === state.activeId) {
        updateTitle(event.session.title);
      }
    }
    updateAssistantElement(assistantMessage);
  }
}

function mergeSession(session) {
  const existing = state.sessions.find((item) => item.id === session.id);
  if (existing) {
    Object.assign(existing, session);
  } else {
    state.sessions.unshift(session);
  }
}

/* --------------------------------------------------------------- UI helpers */

function autoResize() {
  const input = $("#input");
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 220)}px`;
}

function closeSidebar() {
  document.body.classList.remove("sidebar-open");
}

function showToast(message) {
  const status = $("#connStatus");
  const previous = status.textContent;
  status.textContent = message;
  status.classList.add("toast");
  setTimeout(() => {
    if (status.textContent === message) status.textContent = previous;
    status.classList.remove("toast");
  }, 4000);
}

/* ------------------------------------------------------------------ events */

function bindEvents() {
  $("#composer").addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage();
  });

  $("#input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!state.streaming) sendMessage();
    }
  });

  $("#input").addEventListener("input", () => {
    autoResize();
    $("#sendBtn").disabled = state.streaming || !$("#input").value.trim();
  });

  $("#newChatBtn").addEventListener("click", newChat);
  $("#stopBtn").addEventListener("click", stopStreaming);

  $("#menuBtn").addEventListener("click", () => {
    document.body.classList.toggle("sidebar-open");
  });
  $("#overlay").addEventListener("click", closeSidebar);

  $("#sessionList").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const item = button.closest(".session-item");
    if (!item) return;
    const id = item.dataset.id;
    if (button.dataset.action === "delete") deleteSession(id);
    if (button.dataset.action === "rename") startRename(id);
  });

  $("#suggestions").addEventListener("click", (event) => {
    const button = event.target.closest(".suggestion");
    if (!button) return;
    sendMessage(button.dataset.prompt || "");
  });

  $("#transcript").addEventListener("scroll", handleScroll, { passive: true });
  window.addEventListener("resize", autoResize);
}

/* -------------------------------------------------------------------- init */

async function init() {
  bindEvents();

  const [config, sessionsData] = await Promise.all([
    api("/api/config").catch(() => ({ model: "unknown" })),
    api("/api/sessions").catch(() => ({ sessions: [] })),
  ]);

  state.model = config.model || "unknown";
  $("#modelName").textContent = state.model;

  state.sessions = sessionsData.sessions || [];
  renderSessions();
  renderMessages();
  autoResize();

  if (state.sessions.length) {
    await openSession(state.sessions[0].id);
  } else {
    $("#input").focus();
  }
}

init();
