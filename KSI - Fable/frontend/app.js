(() => {
  const idleView = document.getElementById("idleView");
  const chatView = document.getElementById("chatView");
  const transcriptScroll = document.getElementById("transcriptScroll");
  const greetingText = document.getElementById("greetingText");
  const connStatus = document.getElementById("connStatus");

  const idleComposerForm = document.getElementById("idleComposerForm");
  const idleMessageInput = document.getElementById("idleMessageInput");
  const idleSendBtn = document.getElementById("idleSendBtn");

  const chatComposerForm = document.getElementById("chatComposerForm");
  const chatMessageInput = document.getElementById("chatMessageInput");
  const chatSendBtn = document.getElementById("chatSendBtn");

  const settingsToggle = document.getElementById("settingsToggle");
  const settingsPanel = document.getElementById("settingsPanel");
  const apiKeyInput = document.getElementById("apiKeyInput");
  const modelInput = document.getElementById("modelInput");
  const saveSettingsBtn = document.getElementById("saveSettingsBtn");
  const settingsStatus = document.getElementById("settingsStatus");

  const newChatBtn = document.getElementById("newChatBtn");
  const chatList = document.getElementById("chatList");

  const sidebar = document.getElementById("sidebar");
  const sidebarToggle = document.getElementById("sidebarToggle");
  const sidebarClose = document.getElementById("sidebarClose");
  const sidebarOverlay = document.getElementById("sidebarOverlay");

  // Custom select elements
  const providerSelectHidden = document.getElementById("providerSelect");
  const providerTrigger = document.getElementById("providerTrigger");
  const providerValue = document.getElementById("providerValue");
  const providerDropdown = document.getElementById("providerDropdown");
  const providerWrapper = document.getElementById("providerSelectWrapper");
  const providerOptions = providerDropdown.querySelectorAll(".custom-select-option");

  const MODEL_PLACEHOLDERS = {
    gemini: "gemini-2.5-flash",
    groq: "llama-3.3-70b-versatile",
  };

  const GREETINGS = [
    "What's the target?",
    "What's the next exploit?",
    "Let's crack it.",
    "What are we hacking today?",
    "What are we breaking today?"
  ];

  let ws = null;
  let configured = false;
  let currentAssistantTextEl = null;
  let currentAssistantToolsContainer = null;
  let toolCards = {};
  let chatHistory = [];
  let savedChats = [];
  let isThinking = false;
  let conversationStarted = false;
  let sidebarOpen = true;

  // ---------- init ----------
  function init() {
    greetingText.textContent = GREETINGS[Math.floor(Math.random() * GREETINGS.length)];
    // Sidebar starts open - class already set in HTML
    sidebarOpen = true;
    sidebarToggle.classList.add("hidden");
  }
  init();

  // ---------- Custom Provider Select ----------
  providerTrigger.addEventListener("click", (e) => {
    e.stopPropagation();
    providerWrapper.classList.toggle("open");
  });

  providerOptions.forEach(option => {
    option.addEventListener("click", () => {
      const value = option.dataset.value;
      providerSelectHidden.value = value;

      const label = option.querySelector(".option-label").textContent;
      const sub = option.querySelector(".option-sub").textContent;
      providerValue.textContent = `${label} (${sub})`;

      providerOptions.forEach(o => o.classList.remove("selected"));
      option.classList.add("selected");

      providerWrapper.classList.remove("open");

      modelInput.placeholder = `e.g. ${MODEL_PLACEHOLDERS[value]}`;
    });
  });

  document.addEventListener("click", (e) => {
    if (!providerWrapper.contains(e.target)) {
      providerWrapper.classList.remove("open");
    }
  });

  // ---------- sidebar ----------
  function openSidebar() {
    sidebarOpen = true;
    sidebar.classList.add("open");
    sidebarToggle.classList.add("hidden");
    if (window.innerWidth <= 760) {
      sidebarOverlay.classList.add("visible");
    }
  }

  function closeSidebar() {
    sidebarOpen = false;
    sidebar.classList.remove("open");
    sidebarOverlay.classList.remove("visible");
    // Show toggle button after sidebar close animation
    setTimeout(() => {
      if (!sidebarOpen) {
        sidebarToggle.classList.remove("hidden");
      }
    }, 350);
  }

  sidebarToggle.addEventListener("click", openSidebar);
  sidebarClose.addEventListener("click", closeSidebar);
  sidebarOverlay.addEventListener("click", closeSidebar);

  window.addEventListener("resize", () => {
    if (sidebarOpen && window.innerWidth > 760) {
      sidebarOverlay.classList.remove("visible");
    }
  });

  // ---------- helpers ----------
  function escapeHtml(s) {
    const div = document.createElement("div");
    div.textContent = s;
    return div.innerHTML;
  }

  function scrollToBottom() {
    transcriptScroll.scrollTop = transcriptScroll.scrollHeight;
  }

  function switchToChatView() {
    if (conversationStarted) return;
    conversationStarted = true;

    idleView.classList.add("fade-out");
    setTimeout(() => {
      idleView.classList.add("removed");
      chatView.classList.add("active");
      chatMessageInput.focus();
    }, 450);
  }

  function switchToIdleView() {
    conversationStarted = false;

    transcriptScroll.innerHTML = "";

    chatView.classList.remove("active");
    idleView.classList.remove("fade-out", "removed");

    greetingText.textContent = GREETINGS[Math.floor(Math.random() * GREETINGS.length)];
    idleMessageInput.focus();
  }

  function setStatus(connected, label) {
    connStatus.textContent = label;
    connStatus.classList.toggle("connected", connected);
  }

  function wsUrl() {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${location.host}/ws`;
  }

  function ensureSocket() {
    if (ws && ws.readyState === WebSocket.OPEN) return;
    ws = new WebSocket(wsUrl());
    ws.addEventListener("message", (ev) => {
      let data;
      try { data = JSON.parse(ev.data); } catch { return; }
      handleEvent(data);
    });
    ws.addEventListener("close", () => setStatus(false, "Disconnected"));
    ws.addEventListener("error", () => setStatus(false, "Error"));
  }

  function sendWs(obj) {
    ensureSocket();
    const payload = JSON.stringify(obj);
    if (ws.readyState === WebSocket.OPEN) {
      ws.send(payload);
    } else {
      ws.addEventListener("open", () => ws.send(payload), { once: true });
    }
  }

  // ---------- settings ----------
  settingsToggle.addEventListener("click", () => settingsPanel.classList.toggle("open"));

  modelInput.placeholder = `e.g. ${MODEL_PLACEHOLDERS[providerSelectHidden.value]}`;

  saveSettingsBtn.addEventListener("click", () => {
    const provider = providerSelectHidden.value;
    const apiKey = apiKeyInput.value.trim();
    const model = modelInput.value.trim() || MODEL_PLACEHOLDERS[provider];
    if (!apiKey) {
      settingsStatus.textContent = "Please enter an API key.";
      settingsStatus.className = "settings-status error";
      return;
    }
    settingsStatus.textContent = "Connecting...";
    settingsStatus.className = "settings-status";
    sendWs({ type: "config", provider, api_key: apiKey, model });
  });

  // ---------- new chat ----------
  newChatBtn.addEventListener("click", () => {
    if (chatHistory.length) {
      savedChats.unshift(chatHistory[0].text.slice(0, 40));
      renderChatList();
    }
    chatHistory = [];
    currentAssistantTextEl = null;
    currentAssistantToolsContainer = null;
    toolCards = {};
    switchToIdleView();
    sendWs({ type: "reset" });
  });

  function renderChatList() {
    chatList.innerHTML = "";
    if (!savedChats.length) {
      chatList.innerHTML = '<div class="chat-list-empty">No conversations yet</div>';
      return;
    }
    savedChats.forEach((title) => {
      const item = document.createElement("div");
      item.className = "chat-list-item";
      item.textContent = title || "(New chat)";
      chatList.appendChild(item);
    });
  }

  // ---------- composer ----------
  function autosizeInput(input) {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 160) + "px";
  }

  function handleSubmit(input) {
    const text = input.value.trim();
    if (!text) return;
    if (!configured) {
      openSidebar();
      settingsPanel.classList.add("open");
      settingsStatus.textContent = "Please configure an API provider first.";
      settingsStatus.className = "settings-status error";
      return;
    }
    appendUserMessage(text);
    setBusy(true);
    sendWs({ type: "user_message", content: text });
    input.value = "";
    autosizeInput(input);
  }

  idleMessageInput.addEventListener("input", () => autosizeInput(idleMessageInput));
  idleMessageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); idleComposerForm.requestSubmit(); }
  });
  idleComposerForm.addEventListener("submit", (e) => {
    e.preventDefault();
    handleSubmit(idleMessageInput);
  });

  chatMessageInput.addEventListener("input", () => autosizeInput(chatMessageInput));
  chatMessageInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); chatComposerForm.requestSubmit(); }
  });
  chatComposerForm.addEventListener("submit", (e) => {
    e.preventDefault();
    handleSubmit(chatMessageInput);
  });

  // ---------- rendering ----------
  function appendUserMessage(text) {
    switchToChatView();

    const doAppend = () => {
      chatHistory.push({ role: "user", text });
      const row = document.createElement("div");
      row.className = "msg-row user";
      row.innerHTML = `<div class="bubble-user">${escapeHtml(text)}</div>`;
      transcriptScroll.appendChild(row);
      scrollToBottom();

      currentAssistantTextEl = null;
      currentAssistantToolsContainer = null;
      toolCards = {};
    };

    if (!conversationStarted) {
      setTimeout(doAppend, 500);
    } else {
      doAppend();
    }
  }

  function ensureAssistantBlock() {
    if (currentAssistantTextEl) return currentAssistantTextEl;
    const row = document.createElement("div");
    row.className = "msg-row assistant";
    row.innerHTML = `
      <div class="assistant-block">
        <div class="assistant-label"><span class="dot"></span>KSI</div>
        <div class="assistant-tools"></div>
        <div class="assistant-text"></div>
      </div>`;
    transcriptScroll.appendChild(row);
    currentAssistantTextEl = row.querySelector(".assistant-text");
    currentAssistantToolsContainer = row.querySelector(".assistant-tools");
    scrollToBottom();
    return currentAssistantTextEl;
  }

  function showThinkingIndicator() {
    if (isThinking) return;
    isThinking = true;
    const el = ensureAssistantBlock();
    const block = el.closest(".assistant-block");
    if (!block) return;
    let thinking = block.querySelector("#thinking-indicator");
    if (!thinking) {
      thinking = document.createElement("div");
      thinking.className = "thinking-indicator";
      thinking.id = "thinking-indicator";
      thinking.innerHTML = `Reasoning<span class="thinking-dots"><span class="thinking-dot"></span><span class="thinking-dot"></span><span class="thinking-dot"></span></span>`;
      block.appendChild(thinking);
    }
    scrollToBottom();
  }

  function hideThinkingIndicator() {
    const thinking = document.getElementById("thinking-indicator");
    if (thinking) thinking.remove();
    isThinking = false;
  }

  function renderToolCard(id, name, args) {
    hideThinkingIndicator();
    ensureAssistantBlock();
    const container = currentAssistantToolsContainer;

    const card = document.createElement("div");
    card.className = "tool-card running";
    const argsStr = JSON.stringify(args);
    const truncatedArgs = argsStr.length > 60 ? argsStr.slice(0, 57) + "..." : argsStr;

    card.innerHTML = `
      <div class="tool-card-head">
        <span class="tool-status-icon">
          <span class="tool-spinner"></span>
          <svg class="tool-check" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6L9 17l-5-5"/></svg>
          <svg class="tool-error-icon" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M18 6L6 18M6 6l12 12"/></svg>
        </span>
        <span class="tool-name">${escapeHtml(name)}</span>
        <span class="tool-args">${escapeHtml(truncatedArgs)}</span>
        <span class="tool-card-state-label">Running...</span>
      </div>
      <div class="tool-card-body"></div>`;

    card.querySelector(".tool-card-head").addEventListener("click", () => {
      card.classList.toggle("expanded");
    });

    container.appendChild(card);
    toolCards[id] = card;
    scrollToBottom();
  }

  function renderToolResult(id, name, result) {
    const card = toolCards[id];
    if (!card) return;
    const ok = result && result.ok !== false;
    card.classList.remove("running");
    card.classList.add(ok ? "done" : "error");
    card.querySelector(".tool-card-state-label").textContent = ok ? "Done" : "Error";
    card.querySelector(".tool-card-body").textContent = JSON.stringify(result, null, 2);
    scrollToBottom();
  }

  function appendAssistantText(text) {
    hideThinkingIndicator();
    const el = ensureAssistantBlock();
    if (el.textContent) {
      el.textContent += "\n\n" + text;
    } else {
      el.textContent = text;
    }
    chatHistory.push({ role: "assistant", text });
    scrollToBottom();
  }

  function appendErrorBanner(message) {
    const div = document.createElement("div");
    div.className = "error-banner";
    div.innerHTML = `<div class="error-banner-inner"><strong>⚠ Error:</strong> ${escapeHtml(message)}</div>`;
    transcriptScroll.appendChild(div);
    scrollToBottom();
  }

  function setBusy(busy) {
    idleSendBtn.disabled = busy;
    chatSendBtn.disabled = busy;
    if (busy) showThinkingIndicator();
  }

  // ---------- event handling ----------
  function handleEvent(data) {
    switch (data.type) {
      case "config_ok":
        configured = true;
        setStatus(true, `Connected · ${data.provider}`);
        settingsStatus.textContent = "✓ Connected.";
        settingsStatus.className = "settings-status ok";
        settingsPanel.classList.remove("open");
        break;

      case "error":
        setBusy(false);
        if (!configured) {
          settingsStatus.textContent = data.message;
          settingsStatus.className = "settings-status error";
        } else {
          appendErrorBanner(data.message);
        }
        break;

      case "thinking":
        setBusy(true);
        showThinkingIndicator();
        break;

      case "thought":
        hideThinkingIndicator();
        appendAssistantText(data.content);
        break;

      case "tool_call":
        setBusy(true);
        renderToolCard(data.id, data.name, data.args);
        break;

      case "tool_result":
        renderToolResult(data.id, data.name, data.result);
        break;

      case "final_answer":
        setBusy(false);
        hideThinkingIndicator();
        appendAssistantText(data.content);
        currentAssistantTextEl = null;
        currentAssistantToolsContainer = null;
        break;

      case "reset_ok":
        configured = false;
        setStatus(false, "Disconnected");
        break;

      default:
        break;
    }
  }

  renderChatList();
})();