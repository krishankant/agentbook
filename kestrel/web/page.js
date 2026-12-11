// The chat page. Everything the server sends is shown with textContent, never
// parsed as HTML: a reply containing <img onerror=...> is displayed as those
// characters, not run. (Chapter 23.)
"use strict";

const log = document.getElementById("log");
const status = document.getElementById("status");
const form = document.getElementById("ask");
const box = document.getElementById("message");
const send = form.querySelector("button");

const STEP_WORDS = {
  lookup_order: "Looking up the order",
  check_stock: "Checking stock",
  search_docs: "Searching our policies",
  start_return: "Starting the return",
  handoff: "Passing you to a person",
};

function add(who, text, kind) {
  const item = document.createElement("li");
  item.className = kind;
  const label = document.createElement("span");
  label.className = "who";
  label.textContent = who;
  const body = document.createElement("span");
  body.textContent = text;
  item.append(label, body);
  log.append(item);
  item.scrollIntoView({ block: "end" });
  return item;
}

function showStatus(text) {
  status.hidden = !text;
  status.textContent = text || "";
}

function handle(event) {
  if (event.type === "session") {
    sessionStorage.setItem("kestrel-session", event.id);
  } else if (event.type === "step" && event.kind === "call") {
    showStatus((STEP_WORDS[event.tool] || "Working") + "…");
  } else if (event.type === "answer") {
    const item = add("Kestrel", event.text, "bot");
    if (event.citations && event.citations.length) {
      const cites = document.createElement("span");
      cites.className = "cites";
      cites.textContent = "Sources: " + event.citations.join(", ");
      item.append(cites);
    }
  } else if (event.type === "error") {
    add("Kestrel", event.text, "error");
  } else if (event.type === "done") {
    showStatus("");
  }
}

async function ask(message) {
  const response = await fetch("/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionStorage.getItem("kestrel-session"), message }),
  });
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    add("Kestrel", problem.detail || "Sorry — that didn't work (" + response.status + ").", "error");
    return;
  }
  // Server-sent events over a POST: read the stream and split it into "data:" lines.
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const line = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      if (line.startsWith("data: ")) handle(JSON.parse(line.slice(6)));
    }
  }
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const message = box.value.trim();
  if (!message) return;
  add("You", message, "you");
  box.value = "";
  send.disabled = true;
  try {
    await ask(message);
  } catch (err) {
    add("Kestrel", "Sorry — the connection dropped. Please try again.", "error");
  } finally {
    send.disabled = false;
    showStatus("");
    box.focus();
  }
});

box.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    form.requestSubmit();
  }
});

document.getElementById("new").addEventListener("click", () => {
  sessionStorage.removeItem("kestrel-session");
  log.replaceChildren();
});
