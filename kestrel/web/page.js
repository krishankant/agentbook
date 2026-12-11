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
  } else if (event.type === "confirm") {
    askToConfirm(event);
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
  if (response.status === 401) {
    add("Kestrel", "Your sign-in has expired. Please sign in again.", "error");
    refreshWho();
    return;
  }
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

document.getElementById("new").addEventListener("click", () => newConversation());

// --- Actions that wait for a yes (a return): the question comes from the server's code, not the model.

function askToConfirm(event) {
  const item = add("Kestrel", event.question, "confirm");
  const row = document.createElement("span");
  row.className = "actions";
  const yes = document.createElement("button");
  yes.type = "button";
  yes.textContent = "Confirm";
  const no = document.createElement("button");
  no.type = "button";
  no.className = "secondary";
  no.textContent = "Cancel";
  row.append(yes, no);
  item.append(row);
  const decide = async (verb) => {
    yes.disabled = no.disabled = true;
    const r = await fetch("/actions/" + encodeURIComponent(event.action_id) + "/" + verb, { method: "POST" });
    const body = await r.json().catch(() => ({}));
    add("Kestrel", r.ok ? body.text : (body.detail || "That didn't work."), r.ok ? "bot" : "error");
  };
  yes.addEventListener("click", () => decide("confirm"));
  no.addEventListener("click", () => decide("cancel"));
}

// --- Signing in: email, then the 6-digit code. The cookie is HttpOnly: this script never sees it.

const panel = document.getElementById("signin");
const emailForm = document.getElementById("email-form");
const codeForm = document.getElementById("code-form");
const note = document.getElementById("signin-note");
const whoText = document.getElementById("who-text");
const signInButton = document.getElementById("sign-in");
const signOutButton = document.getElementById("sign-out");

async function post(path, body) {
  const r = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  return { ok: r.ok, body: await r.json().catch(() => ({})) };
}

async function refreshWho() {
  const r = await fetch("/me");
  const me = await r.json().catch(() => ({ email: null }));
  whoText.textContent = me.email ? "Signed in as " + me.email : "Not signed in";
  signInButton.hidden = Boolean(me.email);
  signOutButton.hidden = !me.email;
}

function newConversation() {
  sessionStorage.removeItem("kestrel-session");
  log.replaceChildren();
}

signInButton.addEventListener("click", () => {
  panel.hidden = !panel.hidden;
  codeForm.hidden = true;
  emailForm.hidden = false;
  note.textContent = "";
});

emailForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const { body } = await post("/auth/start", { email: document.getElementById("email").value });
  note.textContent = body.message || "";
  emailForm.hidden = true;
  codeForm.hidden = false;
  document.getElementById("code").focus();
});

codeForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const { ok, body } = await post("/auth/verify", {
    email: document.getElementById("email").value,
    code: document.getElementById("code").value,
  });
  if (!ok) {
    note.textContent = body.detail || "That didn't work.";
    return;
  }
  panel.hidden = true;
  newConversation(); // a different person now: start a fresh conversation
  refreshWho();
});

signOutButton.addEventListener("click", async () => {
  await post("/auth/logout");
  newConversation();
  refreshWho();
});

// On load: who am I, and redraw this tab's conversation if there is one.
(async () => {
  await refreshWho();
  const id = sessionStorage.getItem("kestrel-session");
  if (!id) return;
  const r = await fetch("/history?session_id=" + encodeURIComponent(id));
  if (!r.ok) return;
  for (const m of (await r.json()).messages) add(m.role === "user" ? "You" : "Kestrel", m.text, m.role === "user" ? "you" : "bot");
})();
