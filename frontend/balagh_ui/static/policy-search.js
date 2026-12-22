// Legacy standalone policy form uses the same durable search jobs and automatic result polling.
const form = document.querySelector("#policy-search-form");
const questionField = document.querySelector("#policy-question");
const searchButton = form.querySelector("button[type='submit']");
let result = document.querySelector("#policy-search-result");
let activeRequest = 0;
const pollInterval = 1500;
const waitLimit = 120000;

function pending(state) {
  return state === "pending" || state === "sending";
}

function setBusy(busy) {
  searchButton.disabled = busy;
  questionField.readOnly = busy;
  searchButton.textContent = busy ? "Searching…" : "Search";
  form.setAttribute("aria-busy", String(busy));
}

function message(heading, body, runUrl = null) {
  result.hidden = false;
  result.dataset.state = "notice";
  const title = document.createElement("h2");
  title.textContent = heading;
  const description = document.createElement("p");
  description.textContent = body;
  result.replaceChildren(title, description);
  if (runUrl) {
    const runQuestion = questionField.value;
    const check = document.createElement("button");
    check.type = "button";
    check.className = "secondary-button policy-check-again";
    check.textContent = "Check result again";
    check.addEventListener("click", () => {
      questionField.value = runQuestion;
      setBusy(true);
      message("Checking policy search", "Waiting for the existing search to finish.");
      poll(runUrl, ++activeRequest);
    });
    result.append(check);
  }
}

// Accept and insert a same-origin result fragment for the current authenticated request.
function renderResponse(response, html) {
  if (!response.ok) {
    const error = new Error(response.status === 401 || response.status === 403 || response.status === 404
      ? "The search is unavailable to your current staff session. Sign in again or contact your administrator."
      : "The policy search service could not return a result.");
    error.retryable = response.status >= 500 || response.status === 429;
    throw error;
  }
  const parsed = new DOMParser().parseFromString(html, "text/html");
  const nextResult = parsed.querySelector("#policy-search-result");
  if (!nextResult || nextResult.dataset.state === "idle" || new URL(response.url).origin !== location.origin) {
    throw new Error("The search result is unavailable. Your staff session may have expired.");
  }
  if (result.dataset.state === nextResult.dataset.state && result.innerHTML === nextResult.innerHTML) {
    return result.dataset.state;
  }
  const updated = document.importNode(nextResult, true);
  result.replaceWith(updated);
  result = updated;
  return result.dataset.state;
}

// Check the existing run until completion or the time limit, ignoring superseded browser requests.
async function poll(runUrl, requestId) {
  const deadline = Date.now() + waitLimit;
  while (requestId === activeRequest && Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, pollInterval));
    if (requestId !== activeRequest) return;
    try {
      const response = await fetch(runUrl, {cache: "no-store", signal: AbortSignal.timeout(20000)});
      const html = await response.text();
      if (requestId !== activeRequest) return;
      const state = renderResponse(response, html);
      if (!pending(state)) {
        setBusy(false);
        return;
      }
    } catch (error) {
      if (requestId !== activeRequest) return;
      if (!error.retryable && !(error instanceof TypeError) && error.name !== "TimeoutError") {
        message("Search unavailable", error.message);
        setBusy(false);
        return;
      }
    }
  }
  if (requestId === activeRequest) {
    message("Search is taking longer than expected", "The request may still be queued or running. Check the existing result without submitting another question.", runUrl);
    setBusy(false);
  }
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (searchButton.disabled) return;
  const requestId = ++activeRequest;
  const question = questionField.value;
  const data = new URLSearchParams(new FormData(form));
  setBusy(true);
  message("Submitting policy search", "Your question is being sent to Balagh.");
  try {
    const response = await fetch(form.action, {method: "POST", body: data, cache: "no-store", signal: AbortSignal.timeout(60000)});
    const html = await response.text();
    if (requestId !== activeRequest) return;
    const state = renderResponse(response, html);
    // Remember the visible question only in this browser history entry. The
    // worker still removes raw job input from PostgreSQL after completion.
    history.replaceState({policyQuestion: question}, "", response.url);
    if (pending(state)) {
      await poll(result.dataset.runUrl, requestId);
    } else {
      setBusy(false);
    }
  } catch (error) {
    if (requestId !== activeRequest) return;
    message("Search could not be confirmed", error instanceof TypeError || error.name === "TimeoutError"
      ? "The connection was interrupted. Your question has been kept. Check connectivity before searching again."
      : error.message);
    setBusy(false);
  }
});

if (!questionField.value && typeof history.state?.policyQuestion === "string") {
  questionField.value = history.state.policyQuestion;
}
if (pending(result.dataset.state)) {
  if (questionField.value) history.replaceState({policyQuestion: questionField.value}, "");
  setBusy(true);
  poll(result.dataset.runUrl, ++activeRequest);
}
