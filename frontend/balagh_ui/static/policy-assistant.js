// Manage the side-panel conversation and asynchronously reload authorized run fragments as the Worker completes.
(() => {
  const storageKey = "balagh.policy-assistant.v1";
  const runPath = /^\/staff\/knowledge\/search\/runs\/\d+$/;
  const maxMessages = 8;
  const dialog = document.querySelector("#policy-assistant");
  const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel(storageKey) : null;

  function forget() {
    try { sessionStorage.removeItem(storageKey); } catch { /* Storage may be disabled. */ }
  }

  // Login and logout can also occur in another tab of the same browser.
  if (!dialog) {
    forget();
    if (document.querySelector('form[action="/staff/login"]')) channel?.postMessage({signedOut: true});
    return;
  }

  const context = dialog.dataset.context;
  const opener = document.querySelector("#policy-assistant-open");
  const form = document.querySelector("#policy-assistant-form");
  const input = document.querySelector("#policy-assistant-question");
  const send = form.querySelector("button[type='submit']");
  const conversation = document.querySelector("#policy-assistant-conversation");
  const welcome = conversation.querySelector(".policy-assistant-welcome");
  const lifetime = new AbortController();
  const active = new Set();
  let available = true;

  // Load only recent messages tied to this staff session's context.
  function readMessages() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(storageKey) || "null");
      if (saved?.context === context && Array.isArray(saved.messages)) {
        return saved.messages.filter(item => typeof item.question === "string" && item.question.length > 0 &&
          item.question.length <= 600 && (item.runUrl === null || (typeof item.runUrl === "string" && runPath.test(item.runUrl))))
          .slice(-maxMessages);
      }
    } catch { /* Invalid or unavailable browser storage. */ }
    forget();
    return [];
  }

  const messages = readMessages();

  function remember() {
    if (!available) return;
    try {
      sessionStorage.setItem(storageKey, JSON.stringify({context, messages: messages.map(({question, runUrl}) => ({question, runUrl}))}));
    } catch { /* The conversation still works on the current page. */ }
  }

  function syncControls() {
    send.disabled = !available || active.size > 0;
    input.readOnly = !available;
    form.setAttribute("aria-busy", String(active.size > 0));
  }

  // Clear the conversation when the account or its authorization context changes.
  function clearSession() {
    available = false;
    lifetime.abort();
    forget();
    messages.length = 0;
    active.clear();
    input.value = "";
    const notice = document.createElement("p");
    notice.className = "policy-assistant-welcome";
    notice.textContent = "Your staff session or policy access changed. Reload this page to continue.";
    conversation.replaceChildren(notice);
    opener.disabled = true;
    syncControls();
  }

  channel?.addEventListener("message", event => {
    if (event.data?.signedOut || (event.data?.context && event.data.context !== context)) clearSession();
  });
  channel?.postMessage({context});
  document.querySelector('form[action="/staff/logout"]')?.addEventListener("submit", () => {
    channel?.postMessage({signedOut: true});
    clearSession();
  });
  // A history-restored page may refer to an earlier session or retired source.
  window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });

  function reveal(entry) {
    if (dialog.open && entry === messages.at(-1)) conversation.scrollTop = entry.element.offsetTop;
  }

  // Build a safe question/answer pair using text nodes and a separate result container.
  function addTurn(entry) {
    const turn = document.createElement("article");
    turn.className = "policy-turn";
    const question = document.createElement("p");
    question.className = "policy-user-message";
    question.dir = "auto";
    question.textContent = entry.question;
    const reply = document.createElement("div");
    reply.className = "policy-assistant-reply";
    turn.append(question, reply);
    entry.element = turn;
    entry.reply = reply;
    conversation.append(turn);
  }

  function retryButton(label, action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary-button policy-retry";
    button.textContent = label;
    button.addEventListener("click", action);
    return button;
  }

  function notice(entry, title, detail, action = null, label = "Retry question") {
    const box = document.createElement("div");
    box.className = "policy-assistant-notice";
    const heading = document.createElement("strong");
    heading.textContent = title;
    const description = document.createElement("p");
    description.textContent = detail;
    box.append(heading, description);
    if (action) box.append(retryButton(label, action));
    entry.reply.replaceChildren(box);
  }

  // Fetch the same-origin result fragment and reject authorization or response-shape changes.
  async function requestResult(url, options = {}) {
    const response = await fetch(url, {
      cache: "no-store", credentials: "same-origin", ...options,
      signal: AbortSignal.any([lifetime.signal, AbortSignal.timeout(options.method === "POST" ? 60000 : 20000)]),
    });
    const destination = new URL(response.url);
    if (response.status === 401 || response.status === 403 || destination.pathname === "/staff/login") {
      clearSession();
      throw new Error("Policy access changed.");
    }
    if (!response.ok) {
      const error = new Error(response.status === 404 ? "This search is no longer available." : "The policy search service could not return a result.");
      error.retryable = response.status >= 500 || response.status === 429;
      throw error;
    }
    const parsed = new DOMParser().parseFromString(await response.text(), "text/html");
    const result = parsed.querySelector("#policy-search-result");
    if (destination.origin !== location.origin || !result || !runPath.test(result.dataset.runUrl || "") ||
        !["pending", "sending", "sent", "failed"].includes(result.dataset.state)) {
      throw new Error("The saved search result could not be read.");
    }
    const state = result.dataset.state;
    result.removeAttribute("id");
    result.removeAttribute("aria-live");
    result.querySelector("noscript")?.remove();
    for (const link of result.querySelectorAll("a[href]")) {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
    return {state, url: result.dataset.runUrl, element: document.importNode(result, true)};
  }

  // Attach the server-rendered result and retain its run reference for navigation.
  function display(entry, result) {
    if (!available) return;
    entry.runUrl = result.url;
    remember();
    entry.reply.replaceChildren(result.element);
    if (result.state === "failed") {
      result.element.append(retryButton("Retry question", () => submit(entry)));
    }
    if (result.state === "sent" || result.state === "failed") reveal(entry);
  }

  const isPending = result => result.state === "pending" || result.state === "sending";
  const retryable = error => error.retryable || error instanceof TypeError || error.name === "TimeoutError";

  // Wait for the existing durable job instead of submitting the same question again.
  async function poll(entry) {
    const deadline = Date.now() + 120000;
    while (available && Date.now() < deadline) {
      await new Promise(resolve => setTimeout(resolve, 1500));
      if (!available) return;
      try {
        const result = await requestResult(entry.runUrl + "?fragment=true");
        display(entry, result);
        if (!isPending(result)) return;
      } catch (error) {
        if (!retryable(error)) throw error;
      }
    }
    if (available) notice(entry, "Still waiting for the Worker", "Check this search again without submitting another question.",
      () => refresh(entry), "Check result again");
  }

  // Reload a remembered result after navigating to another staff page.
  async function refresh(entry) {
    if (!available || active.has(entry)) return;
    if (!entry.runUrl) {
      notice(entry, "Submission interrupted", "The search could not be confirmed. You can submit the question again.", () => submit(entry));
      return;
    }
    active.add(entry);
    syncControls();
    notice(entry, "Loading answer", "Checking the saved search and its sources.");
    try {
      const result = await requestResult(entry.runUrl + "?fragment=true");
      display(entry, result);
      if (isPending(result)) await poll(entry);
    } catch (error) {
      if (available) notice(entry, "Search unavailable", error.message, () => refresh(entry), "Check result again");
    } finally {
      active.delete(entry);
      syncControls();
    }
  }

  // Send the question once and continue tracking its returned background run.
  async function submit(entry) {
    if (!available || active.size > 0) return;
    entry.runUrl = null;
    remember();
    active.add(entry);
    syncControls();
    notice(entry, "Searching policies…", "Waiting for matching sources and a verified answer.");
    reveal(entry);
    try {
      const data = new URLSearchParams({question: entry.question, csrf_token: form.elements.csrf_token.value});
      const result = await requestResult(form.action, {method: "POST", body: data});
      display(entry, result);
      if (isPending(result)) await poll(entry);
    } catch (error) {
      if (available) {
        if (entry.runUrl) notice(entry, "Search unavailable", error.message, () => refresh(entry), "Check result again");
        else notice(entry, "Submission could not be confirmed", "Check your connection and retry if needed.", () => submit(entry));
      }
    } finally {
      active.delete(entry);
      syncControls();
    }
  }

  messages.forEach(addTurn);
  welcome.hidden = messages.length > 0;
  opener.addEventListener("click", () => {
    if (!available) return;
    dialog.showModal();
    opener.setAttribute("aria-expanded", "true");
    input.focus();
    messages.forEach(refresh);
    if (messages.length) reveal(messages.at(-1));
  });
  document.querySelector("#policy-assistant-close").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => {
    opener.setAttribute("aria-expanded", "false");
    if (available) opener.focus();
  });
  input.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!send.disabled) form.requestSubmit();
    }
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    const question = input.value.trim();
    if (send.disabled || !question) return;
    const entry = {question, runUrl: null};
    if (messages.length === maxMessages) messages.shift().element.remove();
    messages.push(entry);
    welcome.hidden = true;
    addTurn(entry);
    input.value = "";
    submit(entry);
    input.focus();
  });
})();
