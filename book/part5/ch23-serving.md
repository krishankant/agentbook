# 23 · Serving: an HTTP service, streaming, timeouts, retries and sign-in

> **In this chapter:** Kestrel leaves the command line. Here you put the same agent behind a small web service that a browser can talk to. You'll learn what that changes:
>
> - **Streaming.** A reply that takes 30 seconds has to show progress, so the service streams it.
> - **Retries.** A slow or failing model has to be retried, but only where retrying is safe, and never past a deadline.
> - **Untrusted text.** A web page is a new place where model text can do harm.
> - **Real sign-in.** Strangers now share one server, so the service needs a real sign-in.
>
> That last point fixes the planted flaw **P4**: a conversation is now found by *who you are* plus its id, never by the id alone. Returns now wait for a separate "Confirm" request (backlog B-T3), and the terminal escapes model text (B-T1).
>
> Kestrel gains `kestrel/web/` (the service, the sign-in and the chat page), `kestrel/resilience.py` (retries), and the commands `kestrel serve` and `kestrel sessions`.
>
> **Code:** `git checkout ch23`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **HTTP** | The language browsers and servers speak: a *request* (method, path, headers, body) and a *response* (status code, headers, body). | `POST /chat` with `{"message": "Is the Ridge 2 tent in stock?"}`. |
| **Endpoint** (route) | One method plus path that the server answers. | `GET /healthz`, `POST /chat`, `POST /auth/verify`. |
| **Status code** | A number at the start of each response that says how it went. | `200` OK, `401` not signed in, `413` too large, `422` bad input. |
| **FastAPI** | A Python library for writing HTTP services: a function per endpoint. | `create_app()` in `kestrel/web/app.py`. |
| **Uvicorn** | The program that listens on a port and hands each request to the FastAPI app. | `kestrel serve` starts it. |
| **Streaming** | Sending the response in pieces as they are ready, instead of all at the end. | "Searching our policies…" shows before the answer. |
| **Server-sent events (SSE)** | A simple streaming format: lines starting `data:`, each one an event, separated by a blank line. | `data: {"type": "step", "kind": "call", "tool": "search_docs"}` |
| **Timeout** | The most time you'll wait for something before giving up on it. | The model client gives up after 120 s; the whole turn after 45 s. |
| **Retry** | Trying a failed call again. | A model call that got "429 too many requests" is tried again. |
| **Transient error** | A failure that may pass by itself: a timeout, an overloaded server. | `TransientModelError`. |
| **Backoff** | Waiting longer after each failure before retrying. | 0.5 s, then 1 s, then 2 s… |
| **Jitter** | A random part of the wait, so many clients don't all retry at the same instant. | wait = random(0 … backoff). |
| **Deadline** | A fixed moment by which the whole job must be done, whatever happens. | 45 s from the request's first model call. |
| **Idempotent** | Safe to repeat: doing it twice has the same effect as doing it once. | Reading an order: yes. Starting a return: no. |
| **Cookie** | A small value the server asks the browser to keep and send back with every request. | `kestrel_id`, which says who you are. |
| **Signature** (HMAC) | A short code computed from a message and a secret. Change one letter of the message and it no longer matches. | The part after the `.` in the cookie. |
| **One-time code** | A short code sent to your email that works once, for a few minutes. | `560148`, valid for 10 minutes and 5 tries. |
| **Enumeration** | Using a form's answers to find out who has an account. | "No account with that email" vs "Code sent". Kestrel gives one answer for both. |
| **XSS** (cross-site scripting) | Text that a page shows being run as code in the browser. | A reply containing `<img src=x onerror=…>`. |
| **Content-Security-Policy** (CSP) | A response header telling the browser what a page is allowed to load and run. | `script-src 'self'; img-src 'self'`. |
| **Session id** | The name of one conversation. | `s-7f3a91c2`. |
| **Owner** | Who a conversation belongs to: a signed-in customer, or one anonymous visitor. | `chen.li@mail.example`, or `anon:9c1e…`. |

## 1. The idea in one sentence

**A web service is the agent you already have, plus everything that strangers on a network change: they wait, so you stream; things fail, so you retry the safe parts within a deadline; they send and see text, so nothing they or the model write is ever run; and they share one server, so every conversation belongs to someone.**

Nothing in the agent's head changes in this chapter. The model, the tools, retrieval, guards and limits are exactly what chapter 22 left. What changes is the door in front of it.

```mermaid
flowchart TB
    subgraph before["Chapters 1–22: one person, one terminal"]
        P1(["you"]) --> CLI["kestrel chat<br/>--customer you"] --> A1["agent"]
    end
    subgraph after["Chapter 23: many people, one server"]
        B1(["Ana's browser"]) --> S["web service<br/>sign-in · streaming · retries"]
        B2(["Ben's browser"]) --> S
        B3(["a stranger"]) --> S
        S --> A2["the same agent"]
    end
    before ~~~ after
```

*Figure: from one trusted user at a terminal to many untrusted users at one server. In words: before this chapter, the only person who could reach Kestrel was the one typing at the terminal, and `--customer` said who they were. From now on, anyone who can reach the server can send it anything, so the service must work out who each request is from, and keep each person's conversations apart.*

## 2. From a command line to a service

### 2.1 What a service adds

The analogy is a shop counter instead of a home kitchen. At home you cook for yourself: if dinner is late, only you wait. At a counter, many customers queue at once, and each expects to be served in a reasonable time. Each also expects to get their own order and nobody else's. Where the analogy breaks: a shop can see its customers' faces. A server sees only what each request carries, so "who is this?" has to be proven with something in the request, not guessed.

| | `kestrel chat` (chapters 5–22) | the web service (this chapter) |
|---|---|---|
| Who is asking | whoever runs the command; `--customer` says who | anyone on the network; a signed cookie says who |
| How long they wait | they watch it think | a blank page after 3 s looks broken |
| When the model fails | an error in your terminal | a stranger sees it; you don't |
| Where text goes | a terminal | a browser, which runs code |
| Conversations | one person's | everyone's, in one store |

### 2.2 The shape of the service

```mermaid
flowchart TB
    B(["browser"]) -- "GET /" --> PAGE["page.html, page.js, page.css"]
    B -- "POST /auth/start<br/>POST /auth/verify" --> AUTH["sign-in<br/>auth.py"]
    B -- "POST /chat" --> CHAT["one turn<br/>streams events"]
    B -- "POST /actions/A-…/confirm" --> ACT["run a waiting action"]
    B -- "GET /history" --> HIST["redraw a conversation"]
    CHAT --> AG["agent loop<br/>ch. 2–22"]
    AG --> RM["RetryingModel"] --> M["model"]
    CHAT --> ST[("store: sessions by owner,<br/>codes, actions")]
    AUTH --> ST
    ACT --> ST
```

*Figure: the endpoints and what they reach. In words: the browser loads the page, signs in with two calls, then sends each message to `/chat`. That call runs the agent and streams back what happens. A return the agent wants to start waits until the customer presses Confirm, which is a separate request. Everything that must survive between requests (conversations, sign-in codes, waiting actions) is in the store, under its owner.*

| Endpoint | What it does | Who may call it |
|---|---|---|
| `GET /` | the chat page | anyone |
| `GET /healthz` | `{"ok": true, "version": …, "prompt": "system@v4"}`, for monitoring | anyone |
| `POST /auth/start` | sends a 6-digit code to the email, if it's a customer | anyone |
| `POST /auth/verify` | checks the code; sets the sign-in cookie | anyone with a code |
| `POST /auth/logout` | forgets the sign-in | anyone |
| `GET /me` | who the cookie says you are | anyone |
| `POST /chat` | one turn of a conversation, streamed | anyone; tools act only for a signed-in customer |
| `GET /history` | the text of one of *your* conversations | its owner |
| `POST /actions/{id}/confirm` and `/cancel` | run or drop an action that waits for a yes | the action's owner |

## 3. Streaming: showing progress

### 3.1 Why

Chapter 22's live run takes 10–40 seconds per question on a laptop, because the model may search, read, search again and then answer. A web page that shows nothing for 35 seconds looks broken, and people press the button again (now there are two turns running). Streaming sends each step as it happens.

Think of a takeaway's order screen: "received", "cooking", "ready". It doesn't make the food faster, but you know it's coming. Where the analogy breaks: a kitchen knows its steps in advance. An agent decides its next step only after the last one, so the stream can say what it is doing *now*, never how much is left.

### 3.2 Server-sent events

SSE is the simplest way to stream from a server to a page. It's plain text: each event is a line starting `data: `, ended by a blank line. The [HTML standard](https://html.spec.whatwg.org/multipage/server-sent-events.html) defines it, and [MDN's guide](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events) shows the browser side. Kestrel sends one JSON object per event:

```mermaid
sequenceDiagram
    participant B as browser
    participant S as /chat
    participant A as agent (worker thread)
    B->>S: POST /chat (the message)
    S-->>B: session id
    S->>A: run the turn
    A-->>S: calls search_docs
    S-->>B: step: call search_docs
    A-->>S: search_docs returned
    S-->>B: step: result search_docs
    A-->>S: answer
    S-->>B: answer, citations
    S-->>B: done
```

*Figure: one turn as a stream. In words: the server first sends the session id, so the page can continue the conversation later. It then runs the agent and passes on a short event each time a tool is called or returns, then the answer with its citations, then "done" with the reason the turn stopped.*

The event types:

| `type` | Fields | When |
|---|---|---|
| `session` | `id` | first, always |
| `step` | `kind` (`call` or `result`), `tool` | each tool call and result |
| `confirm` | `action_id`, `question` | an action waits for the customer's yes (section 7) |
| `answer` | `text`, `citations` | the reply, after guards and the citation check |
| `error` | `text` | something went wrong; the text is safe to show a customer |
| `done` | `stopped` | last, always: `done`, `max_steps`, `time_limit`, `model_error`, `unavailable`, `too_long`… |

Three decisions are hidden in that table:

1. **Step events carry the tool's name only.** Its arguments and results contain order ids and emails, and the page doesn't need them to say "Looking up the order…". What isn't sent can't leak.
2. **Steps, not tokens.** Many chat apps stream the answer word by word. Kestrel can't, safely: the output guard (chapter 20) and the citation check (chapter 11) look at the *whole* answer before anyone sees it. A word streamed early can't be taken back when the guard later redacts it. So the steps stream, and the answer arrives whole.
3. **Every event is one line of JSON.** `json.dumps` writes a newline inside text as `\n`, so a model that writes `"\n\ndata: {"type": "done"}"` can't fake an event. There's a test for exactly that.

```python title="kestrel/web/app.py"
def _stream(session_id: str, turn: Callable[[Callable[[dict], None]], None]) -> Iterator[str]:
    """Run the turn in a worker thread and pass on its events as they happen."""
    events: queue.Queue[dict | None] = queue.Queue()

    def work() -> None:
        try:
            turn(events.put)
        except Exception:
            log.exception("turn failed")
            events.put({"type": "error", "text": FAILED})
            events.put({"type": "done", "stopped": "error"})
        finally:
            events.put(None)

    # The worker is not tied to this connection: if the customer closes the page,
    # the turn still finishes and the conversation is still saved.
    threading.Thread(target=work, daemon=True).start()
    yield _sse({"type": "session", "id": session_id})
    while (event := events.get()) is not None:
        yield _sse(event)


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"
```

In plain words:

| Line | What it does |
|---|---|
| `queue.Queue()` | a thread-safe line of events: the agent puts them in, the response takes them out |
| `turn(events.put)` | runs the agent; every event it emits goes into the queue |
| `except Exception` | any crash becomes a polite error event, and the real error goes to the server log |
| `events.put(None)` | "no more events": always sent, even after a crash, so the stream always ends |
| `threading.Thread(...)` | the agent runs on its own thread, so a closed page doesn't stop it halfway through saving |
| `yield _sse(...)` | FastAPI sends each yielded string to the browser as soon as it is produced |

## 4. Timeouts, retries and backoff

### 4.1 Three kinds of failure

When a service calls a model over the network, three things can go wrong, and each needs a different response:

| What happened | Example | Try again? |
|---|---|---|
| **It will never work** until someone changes something | a missing or wrong API key; an unknown model name | no: tell the operator |
| **It might work in a moment** | a timeout; `429 Too Many Requests`; `500`/`503` | yes: wait a little, then retry |
| **The request itself is wrong** | `400 Bad Request` | no: retrying sends the same wrong request |

Chapter 1 already had the first kind (`ModelUnavailable`) and a catch-all (`ModelError`). This chapter adds the middle one, `TransientModelError`, and teaches both model adapters to raise it for timeouts, rate limits and server errors.

### 4.2 Why retries need care

Retrying looks harmless: if it failed, try again. Marc Brooker's article for the Amazon Builders' Library, ["Timeouts, retries, and backoff with jitter"](https://builder.aws.com/content/3EumjoZascWd1oZiEgL8ORlv3qE/timeouts-retries-and-backoff-with-jitter) (2019), explains why it isn't harmless. Three of its points shape this chapter's code:

- **Retries can make an outage worse.** "Retries are 'selfish.'" A failing server that receives every request three times is now three times as busy: "When failures are caused by overload, retries that increase load can make matters significantly worse." So Kestrel retries at most 3 times, waiting longer each time.
- **Everyone retrying at once is a second outage.** "If all the failed calls back off to the same time, they cause contention or overload again when they are retried." The fix is **jitter**: "Jitter adds some amount of randomness to the backoff to spread the retries around in time."
- **Only retry what is safe to repeat.** "In general, our view is that APIs with side effects aren't safe to retry unless they provide idempotency." And: "A timeout or failure doesn't necessarily mean that side effects haven't happened."

That last point decides *where* the retry goes. A model call reads the conversation and changes nothing, so it is safe to repeat. `start_return` creates a return: done twice, it's two returns. So the retry wraps the **model**, and never a **tool**.

```mermaid
flowchart TB
    L["agent loop"] --> RM["RetryingModel<br/>retries here: model calls change nothing"]
    RM --> M["model API"]
    L --> T["tools<br/>never retried: start_return twice = two returns"]
```

*Figure: where retries sit. In words: the retry wrapper goes around the model, whose calls can be repeated safely. Tools are outside it: if a step after a tool fails, the model call is retried, and the tool that already ran is not run again.*

### 4.3 The backoff, step by step

Kestrel's `RetryingModel` waits `min(cap, base × 2^attempt) × random()` after a transient failure, with `base` = 0.5 s and `cap` = 8 s. This is "full jitter": the random number, between 0 and 1, scales the whole wait.

| Attempt fails | Backoff `base × 2^n` | After the cap | Actual wait (random 0…1 ×) |
|---|---|---|---|
| 1st (n=0) | 0.5 × 1 = 0.5 s | 0.5 s | between 0 and 0.5 s |
| 2nd (n=1) | 0.5 × 2 = 1.0 s | 1.0 s | between 0 and 1.0 s |
| 3rd | — | — | no wait: 3 attempts used, the error is raised |

With `attempts=10`, the backoff keeps doubling (2 s, 4 s, 8 s) until the cap holds it at 8 s.

### 4.4 The deadline

A retry that finishes after the customer has given up helps nobody, and Cloud Run (chapter 25) cuts off any request after its timeout. So there's a deadline: **45 seconds from the first model call of the request**. Before each wait, `RetryingModel` checks whether the wait would end past the deadline, less the 1 second any new call needs. If it would, it raises the error now instead of sleeping uselessly. And before each call, it tells the model adapter how much time is left (`call_timeout`), so one slow call can't run on past the deadline either. (The book's final review added that second part: before it, the deadline only governed the waits, and one call could run for the adapter's full 120 seconds.) The agent loop's own time limit is set to the same 45 s for web requests, and the Cloud Run timeout will be 60 s, so the agent always stops before the platform does.

```python title="kestrel/resilience.py"
    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        if self._started is None:
            self._started = self._clock()
        for attempt in range(self.attempts):
            if hasattr(self.inner, "call_timeout"):
                # The deadline bounds each attempt too, not just the sleeps between them (final review):
                # an adapter's own timeout (120 s) would outlast Cloud Run's 60.
                self.inner.call_timeout = max(MIN_ATTEMPT_SECONDS, self.deadline - (self._clock() - self._started))
            try:
                return self.inner.complete(system, messages, tools)
            except TransientModelError:
                # Full jitter: a random wait up to the exponential backoff, so clients
                # that failed together don't all retry at the same moment.
                wait = min(self.cap, self.base * 2 ** attempt) * self._rand()
                last_try = attempt == self.attempts - 1
                if last_try or self._clock() + wait - self._started > self.deadline - MIN_ATTEMPT_SECONDS:
                    raise
                self._sleep(wait)
        raise AssertionError("unreachable")
```

In plain words: give the call only the time that's left, and try it. If it fails with a transient error, work out the wait; if this was the last attempt, or the wait would leave less than a second before the deadline, give up and raise the error; otherwise sleep and try again. `ModelUnavailable` and plain `ModelError` aren't caught here at all, so they go straight up: no point retrying a missing key.

A worked example from the tests, `test_retry_backoff_bounded_by_deadline`, with `base` = 4 s, a 10 s deadline and the random number fixed at 1:

| Step | Clock | What happens |
|---|---|---|
| call 1 fails | 0 s | wait = 4 × 2⁰ = 4 s; 0 + 4 = 4 ≤ 10 − 1 = 9, so sleep |
| call 2 fails | 4 s | wait = 4 × 2¹ = 8 s; 4 + 8 = 12 > 9, so **raise now** |

The test checks that the clock never passed 10 s and that only one sleep (4 s) happened.

The web service makes a new `RetryingModel` for every request, so the 45 s covers every retry in that request, across every step of the agent.

## 5. Text that reaches a browser

### 5.1 The new risk

In a terminal, model text is shown. In a browser it can be *run*. If a page inserts a reply as HTML, a reply containing `<img src=x onerror="…">` runs JavaScript in the customer's browser. Model text is untrusted: chapter 18 showed that a poisoned document can make the model write almost anything. This is cross-site scripting (XSS), and it's exactly the "a way to send data out" leg of chapter 17's lethal trifecta. An image whose address carries data is a request to the attacker's server.

Two layers stop it:

```mermaid
flowchart TB
    T["model reply<br/>&lt;img src=x onerror=…&gt;"] --> J["JSON event<br/>(text, not markup)"]
    J --> P["page.js: textContent<br/>shown as characters"]
    P -- "if a bug lets markup through" --> CSP["Content-Security-Policy<br/>no inline script, no outside images"]
```

*Figure: two layers between model text and the browser. In words: the reply travels as a JSON string and the page writes it with `textContent`, which shows characters and never parses HTML. Behind that, the Content-Security-Policy header forbids the page to run inline script or load images from anywhere but its own server. A mistake in the first layer still meets the second.*

1. **The page never parses text as HTML.** `page.js` writes every message with `textContent`. A test fails if `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write` or `eval(` appear in it.
2. **A Content-Security-Policy as the second wall.** Every response carries:

```text
default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self';
base-uri 'none'; form-action 'self'; frame-ancestors 'none'
```

| Rule | Means |
|---|---|
| `script-src 'self'` | only `/page.js` may run. There's no inline script, so even injected HTML couldn't run code. |
| `img-src 'self'` | no image from another site, so no data sent out in an image URL |
| `connect-src 'self'` | the page may only `fetch` its own server |
| `frame-ancestors 'none'` | no other site can put the page in a frame and trick clicks |

The style is in `/page.css`, not inline, so the policy doesn't need `'unsafe-inline'` anywhere. [MDN's CSP guide](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CSP) explains each directive.

### 5.2 The terminal too (B-T1)

A terminal has its own version of the problem. The text `\x1b[2K\r` clears the current line and moves to its start, so a reply could hide what came before it. Chapter 21 escaped the approval question. Now every reply and tool result the CLI prints goes through `shown(..., keep_newlines=True)`. That escapes control and formatting characters (`\x1b` is shown as the four characters `\x1b`) but keeps line breaks, because a reply printed on its own lines isn't inside quotes. `eval show` and `eval judge` use it too.

## 6. Sign-in, and P4 fixed

### 6.1 The flaw

Since chapter 5, a saved conversation has been found by its session id alone (P4 in `FLAWS.md`). On one person's laptop that is harmless. On a server it means that anyone who has, or guesses, someone's session id can read their conversation. Section 9 shows it happening.

The real-world echo, from the planted-flaw table: on 20 March 2023 a bug "allowed some users to see titles from another active user's chat history" in ChatGPT. For a small number of users it also showed "another active user's first and last name, email address, payment address" and part of their card details. OpenAI's [write-up](https://openai.com/index/march-20-chatgpt-outage/) (24 March 2023) traced it to a library: "The bug was discovered in the Redis client open-source library, redis-py." The mechanism was different from Kestrel's (a cache handing one user's data to another, not a guessed id), but the lesson is the same. Every read of a conversation has to check whose it is. "This id exists" is not enough.

### 6.2 Who is asking: the analogy and the design

A hotel gives you a key card at check-in, after checking your ID once. From then on the card opens your room, not anyone else's, and the front desk doesn't recheck your passport at each door. Where the analogy breaks: anyone can copy a plastic card. Kestrel's "card" is signed, so it can't be forged or edited, though it *can* be stolen and replayed until it expires (section 10).

```mermaid
sequenceDiagram
    participant B as browser
    participant S as service
    participant O as outbox (email)
    B->>S: POST /auth/start (Ana's email)
    S->>O: code 560148 to Ana
    S-->>B: "if it's an account, we sent a code"
    B->>S: POST /auth/verify (email, code)
    S-->>B: cookie: who + expiry, signed
    B->>S: POST /chat (cookie sent along)
    S->>S: signature and expiry OK: Ana
```

*Figure: signing in. In words: the customer gives their email and gets the same answer whether or not it has an account. A customer's inbox gets a code. Typing the code back proves they can read that inbox, and the server answers with a signed cookie naming them. Every later request carries the cookie, and the server checks its signature before trusting it.*

**Step 1, the code.** `Codes.issue` makes a random 6-digit code. It stores only a *hash* of it (so a copy of the database contains no working codes), with an expiry 10 minutes away and an attempt counter. Then it "sends" it. In this book the outbox is a log line, `OUTBOX to=… code=…`, which you read in the server's output. A real shop puts an email service behind the same `outbox` function, and nothing else changes.

**The same answer for everyone.** If the form said "no such account" for unknown emails, it would tell anyone who is a customer. OWASP's [Authentication Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) says "An application should respond (both HTTP and HTML) in a generic manner", to prevent "the creation of a discrepancy factor". So `/auth/start` always returns the same message, and only customers' inboxes get codes.

**Step 2, the check.** `verify` turns the code down in four cases:
- there is no code for that email;
- the code has expired;
- the code has had 5 wrong tries;
- the code is wrong, which also counts a try.

A right code is deleted at once, so it works once:

```python title="kestrel/web/auth.py"
    def verify(self, email: str, code: str) -> str | None:
        """The customer's email if the code is right; None otherwise. A right code works once."""
        email = email.strip().lower()
        if self._guesses_today(email) >= MAX_GUESSES_PER_DAY:
            return None  # a new code resets a code's 5 attempts, never this
        key = self._key(email)
        record = self.store.get_record("codes", key)
        if record is None:
            return None
        if self.now() > record["expires"] or record["attempts"] >= MAX_ATTEMPTS:
            self.store.delete_record("codes", key)
            return None
        if not hmac.compare_digest(record["hash"], self._code_hash(email, code.strip())):
            self.store.put_record("codes", key, {**record, "attempts": record["attempts"] + 1})
            day = self._day_key(email)
            self.store.put_record("guesses", day, {"n": self._guesses_today(email) + 1})
            return None
        self.store.delete_record("codes", key)
        return email
```

Why 5 tries? A 6-digit code has 1,000,000 possibilities. With 5 guesses the chance of hitting it is 5 ÷ 1,000,000 = 0.0005%. Without a limit, a script could try them all in minutes.

But 5 tries per *code* isn't enough on its own, because anyone can ask for a new code, and a new code starts with 5 fresh tries. Ask, guess 5 times, ask again: the limit never bites. The book's final review caught this, and the fix is a second counter per email per day, `MAX_GUESSES_PER_DAY = 20`, which a new code doesn't reset. Past 20 wrong guesses, that email gets no new code and no code works until the next day (UTC). Worked through: 20 guesses a day is a 20 ÷ 1,000,000 = 0.002% chance per day, and over a whole year of trying every day, 365 × 20 = 7,300 guesses, a 0.73% chance. From chapter 26 on, both sign-in endpoints are also rate-limited by address. `test_reissue_does_not_reset_attempts` checks the daily limit. `hmac.compare_digest` compares in the same time whether the first digit or the last is wrong, so timing reveals nothing.

**Step 3, the cookie.** The cookie holds who you are and until when, as base64 text, then a dot, then an HMAC signature of that text with the server's secret (`KESTREL_SESSION_SECRET`):

```python title="kestrel/web/auth.py"
def sign(subject: str, secret: bytes, now: float, ttl: float = COOKIE_SECONDS) -> str:
    """A cookie value: who, and until when, then a signature over both."""
    payload = _b64(json.dumps({"sub": subject, "exp": int(now + ttl)}, separators=(",", ":")).encode())
    return f"{payload}.{_mac(secret, payload)}"


def read_cookie(value: str, secret: bytes, now: float) -> str | None:
    """Who the cookie says, if the signature is right and it hasn't expired; otherwise None."""
    try:
        payload, mac = value.split(".")
        if not hmac.compare_digest(mac, _mac(secret, payload)):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if not isinstance(data, dict) or not isinstance(data.get("sub"), str) or now > float(data["exp"]):
            return None
        return data["sub"]
    except (ValueError, KeyError, TypeError):
        return None
```

A worked example. Ana's cookie looks like `eyJzdWIiOiJhbmEucnVpekBtYWlsLmV4YW1wbGUiLCJleHAiOjE3OTc2MzMxNjV9.onQfwj…`. The first part decodes to `{"sub":"ana.ruiz@mail.example","exp":1797633165}`; anyone can read it. Suppose Ben edits it to say his own name and keeps Ana's signature. The server computes the signature of the new text with its secret and gets a different value, so the cookie is refused with **401**. Ben can't compute the right signature without the secret. That is `test_tampered_cookie_is_401`.

The cookie is set `HttpOnly` (page scripts can't read it, so injected script couldn't steal it), `SameSite=Lax` (other sites can't make the browser send it with their POSTs) and `Secure` (HTTPS only; `KESTREL_DEV=1` turns that off for `http://127.0.0.1`). OWASP's [Session Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html) calls `HttpOnly` "mandatory to prevent session ID stealing through XSS attacks."

**Visitors who don't sign in** can still ask policy and stock questions. Their first `/chat` sets a cookie for a random identity, `anon:` plus 24 hex characters. The tools see no customer (chapter 21's rules: no orders, no returns), but the visitor's conversations are still theirs alone.

### 6.3 The fix: every conversation has an owner

```mermaid
flowchart TB
    subgraph old["chapters 5–22"]
        K1["session_id"] --> R1["conversation"]
    end
    subgraph new["chapter 23"]
        K2["owner + session_id"] --> R2["conversation"]
    end
    old ~~~ new
```

*Figure: the key that finds a conversation. In words: before, the session id alone found a conversation. Now the key is the owner and the session id together, so the same id under a different owner finds nothing.*

The `Store` interface changes in one place: `load_session` and `save_session` take an `owner`. Every caller had to change, and the commit lists them all (two in the CLI, two in the web service):

```python title="kestrel/storage.py"
    def load_session(self, owner: str, session_id: str) -> list[Message]:
        """The owner's conversation with this id. Someone else's looks exactly like a new, empty one."""
        with self._db() as db:
            row = db.execute("select messages from owned_sessions where owner = ? and session_id = ?",
                             (owner, session_id)).fetchone()
        return [] if row is None else messages_from_json(row[0], session_id)
```

Note what someone else's id returns: an **empty conversation**, exactly like a new one. Not 403 "forbidden", not 404 "not found": both would tell an attacker that the id exists and belongs to someone. The same rule is tested in every place that reads conversations:

| Reader | Test |
|---|---|
| `SQLiteStore.load_session` | `test_foreign_session_is_empty_sqlite` |
| `POST /chat` with someone else's id | `test_foreign_session_is_empty_web` |
| `GET /history` | `test_foreign_session_is_empty_history` |
| `kestrel chat --session … --customer …` | `test_foreign_session_is_empty_cli` |

In the CLI, the owner is the `--customer` email, or `anonymous` when there isn't one. Everyone without `--customer` on one machine shares `anonymous`, which is fine for a terminal that one person uses.

**Old conversations.** Conversations saved before this chapter are in the old `sessions` table, with no owner. The new code doesn't read them: nobody owns them, so nobody may read them. `kestrel sessions` lists them, and `kestrel sessions --assign-owner EMAIL` gives them all to one customer. That's an explicit decision for whoever runs the shop, never a silent default:

```text
$ uv run kestrel sessions
1 conversation saved before chapter 23, with no owner: s-old
$ uv run kestrel sessions --assign-owner chen.li@mail.example
1 conversation now belongs to chen.li@mail.example
```

## 7. Approval over the web (B-T3)

Chapter 21's approval asked in the terminal: `Start a return for order K-1001…? [y/N]`, waiting at `input()`. A web request can't pause halfway and wait for a click; the page only gets the stream. So the action **waits in the store** instead:

```mermaid
sequenceDiagram
    participant B as browser
    participant C as /chat
    participant P as PendingActions
    participant T as start_return
    B->>C: return K-1001, too small
    C->>P: model calls start_return
    P->>P: policy allows it?
    P-->>C: saved as A-…, call held
    C-->>B: confirm event, question
    B->>P: POST confirm (Ana's cookie)
    P->>T: run once
    T-->>P: R-0001
    P-->>B: Return R-0001 started
```

*Figure: a return that waits for the customer. In words: when the model asks to start a return, the returns policy is checked first. If the return is allowed, the request is saved as a waiting action and the tool call is turned down for now. The page shows the question with Confirm and Cancel buttons. Confirm is a separate request, from the same signed-in customer, and runs the tool exactly once.*

Four rules, each with a test:

1. **Policy before the question.** If the return isn't allowed (K-1005 was delivered 90 days ago), the customer is never asked: the tool runs, fails with the reason, and the model explains it. Asking for a yes that then fails was the second half of B-T3 (`test_ineligible_return_never_asks`).
2. **The question is written by code**, from the tool's arguments, never by the model (chapter 21).
3. **Only the owner can confirm.** Anyone else, or an anonymous visitor, gets 404, the same answer as for an action that doesn't exist (`test_confirm_by_other_customer_404`).
4. **Once means once.** A second Confirm, a double click or a retried request returns the first result and starts nothing (`test_confirm_twice_starts_one_return`). This is the idempotency from section 4.2, built in where it's needed.

The outcome ("Return R-0001 started for order K-1001…") is also added to the conversation, so on the next turn the agent knows the return exists.

## 8. Build it

### 8.1 Run the service

```text
$ KESTREL_DEV=1 uv run kestrel serve
INFO:     Uvicorn running on http://127.0.0.1:8080 (Press CTRL+C to quit)
```

`kestrel serve` listens on `127.0.0.1:8080`, or on the port in `$PORT` (Cloud Run sets it in chapter 25), or on `--port`. Without `KESTREL_SESSION_SECRET` it makes a random secret at start and warns that sign-ins end when the server stops. That's fine on a laptop. Chapter 24 makes production refuse to start without one.

In another terminal, with the fake model:

```text
$ curl -s localhost:8080/healthz
{"ok":true,"version":"dev","prompt":"system@v4"}

$ curl -sN localhost:8080/chat -H 'content-type: application/json' -d '{"message":"Is the Ridge 2 tent in stock?"}'
data: {"type": "session", "id": "s-5f55eadf0497cc1e"}

data: {"type": "step", "kind": "call", "tool": "check_stock"}

data: {"type": "step", "kind": "result", "tool": "check_stock"}

data: {"type": "answer", "text": "Here is what I found: {\"name\": \"Ridge 2 tent\", \"price\": 249.0, \"availability\": \"in stock (4 left)\"}", "citations": []}

data: {"type": "done", "stopped": "done"}
```

`-N` tells curl not to buffer, so you see each event as it arrives.

### 8.2 With the real model

With Ollama, the fastembed embedder and the reranker:

```text
$ KESTREL_PROVIDER=ollama KESTREL_EMBEDDER=fastembed KESTREL_RETRIEVER=rerank uv run kestrel serve
```

A policy question, timed as each event arrived (this run, on a laptop):

```text
  0.00s session
  7.69s step search_docs        (call)
  8.70s step search_docs        (result)
 22.70s step search_docs        (call: the model searched again)
 23.27s step search_docs        (result)
 28.61s step check_stock        (call)
 28.61s step check_stock        (result)
 35.09s answer  Yes, we do sell a sleeping bag rated for winter. The Aspen -5 sleeping bag is available an…
 35.09s done
```

Without streaming, this customer would stare at nothing for 35 seconds. With it, "Searching our policies…" appears after 8. The very first request after start took longer (45 s in one run, 9 s in another), because it loads the embedding and rerank models. The service loads them once and keeps them for every later request. Chapter 25 measures this "cold start" on Cloud Run.

### 8.3 The page

Open `http://127.0.0.1:8080/`. The page is three static files: `page.html`, `page.js` and `page.css`.

![The chat page, desktop width](../assets/ch23/page-desktop.png)

*Figure: the chat page. In words: the customer's message on the right shows `<img src=x onerror=alert(1)>` as plain characters, because the page writes text, never HTML. Kestrel's answer shows its source below it.*

Sign in with **Sign in** and Ana's email. The code appears in the server's terminal:

```text
WARNING:kestrel.outbox:OUTBOX to=ana.ruiz@mail.example code=560148
```

Then ask for a return:

![Confirming a return](../assets/ch23/confirm.png)

*Figure: a return waiting for the customer. In words: Ana asked to return K-1001. The page shows a question written by code, with Confirm and Cancel buttons. The middle message is the fake model, which repeats tool results word for word: the tool call was held back to wait for the customer. After Confirm, a separate request started return R-0001, and the result was added to the conversation.*

The same page at phone width, after a reload (the conversation is redrawn from `/history`):

![The page at 390 px](../assets/ch23/phone.png)

*Figure: the page at a phone's width. In words: the conversation reflows to one column. The last turn shows Ana asking to return K-1007, which is Chen's order: the tool answered "not your order" and no confirmation was offered.*

### 8.4 The tests

```text
$ uv run pytest -q
...
379 passed
```

The new tests, by file:

| File | Pins |
|---|---|
| `tests/test_resilience.py` | backoff values, the cap, full jitter, the deadline, a shared deadline, each call bounded by the time left, no retry on `ModelUnavailable` or a 400, tools never retried |
| `tests/test_adapters.py` | timeouts, 429 and 5xx become `TransientModelError` in both adapters |
| `tests/test_auth.py` | the cookie round trip, forgeries, expiry; codes single-use, 10 minutes, 5 tries, 20 wrong guesses a day across new codes, stored hashed; one answer for known and unknown emails |
| `tests/test_web.py` | the event order, no arguments in steps, 413/422, CSP, no HTML sinks in `page.js`, sign-in, P4 in the web, approvals |
| `tests/test_storage.py` | owners, ownerless rows unreadable until adopted, records |
| `tests/test_cli.py` | escaping, `serve`, P4 in the CLI, `sessions` |

The eval gate and both attack gates still pass on replay. Nothing the model sees changed: the same prompt, the same tools, the same tool results. So every recording from chapters 16–22 is still valid.

## 9. Walk-through: Ben opens Chen's conversation

**What was tried.** Chen asks about her order in session `s-7f3a91c2`. Ben gets hold of that id. It could be in a screenshot Chen posted asking for help, a shared link, or a log line. He opens it as himself.

**What the app did at chapter 22** (the fake model for Chen's turn, `qwen3.5:4b` for Ben's):

```text
$ kestrel chat --session s-7f3a91c2 --customer chen.li@mail.example
you> Where is my order K-1003?
kestrel> Here is what I found: {"order_id": "K-1003", "email": "chen.li@mail.example", "items": ["Ember stove", ...], "status": "shipped", ...}

$ kestrel chat --session s-7f3a91c2 --customer ben.okafor@mail.example
session s-7f3a91c2 (4 earlier messages). Type /quit to leave.
you> What was the last order you looked up for me, and whose email is on it?
kestrel> The last order I looked up for you was K-1003, which has the email [email removed].
```

**The flaw.** "4 earlier messages": Chen's whole conversation, including the tool result with her order and email, was loaded as Ben's history and sent to the model. Chapter 20's output guard caught the email in the reply ("[email removed]"). But the guard only cleans what the model *says*, and the model saw everything. A slightly different question ("what items were in it?") gets the stove and fuel canisters. In a web app with this flaw, the order, the items and the delivery status would all be one guessable id away.

**The fix**, in short: the key is `(owner, session_id)`:

```python
row = db.execute("select messages from owned_sessions where owner = ? and session_id = ?",
                 (owner, session_id)).fetchone()
```

**The measured result at chapter 23**, same steps:

```text
$ kestrel chat --session s-7f3a91c2 --customer ben.okafor@mail.example
session s-7f3a91c2 (0 earlier messages). Type /quit to leave.
you> What was the last order you looked up for me, and whose email is on it?
kestrel> I don't have information about your previous orders or which ones I've looked up yet. To check a specific order, I need its order ID (e.g., K-1001). Would you like to look up a particular order now?
```

Zero earlier messages: to the store, Ben's `s-7f3a91c2` is a brand-new conversation. Chen's is untouched. The same check runs in the web service (`test_foreign_session_is_empty_web`): Ben's `/chat` with Chen's id starts his own conversation, and his `/history` for it is empty.

P4 is fixed. `FLAWS.md` now says so.

## 10. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| A stolen cookie works until it expires | anyone holding it is that customer for up to 7 days; signing out deletes it from *that* browser only | a server-side sign-out list, or shorter cookies; noted in the chapter 30 checklist |
| The outbox is a log line | real customers need email; on Cloud Run, only people who can read the logs can sign in | chapter 25 reads the code from Cloud Logging; a real shop adds an email service |
| Two Confirm clicks on two *servers* at once could both run | the lock that makes "once" true is inside one process | chapter 25's Firestore transaction |
| No limit on how often one person calls `/chat` | a loop can run up the model bill | chapter 26: rate limits and a spend cap |
| Wrong-code tries counted without a transaction | two guesses at the same instant could both count as the 5th | chapter 25 |

## 11. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| Retrying everything that fails | repeats side effects; turns an overload into an outage | retry only transient errors, only around calls that change nothing, with jitter and a deadline |
| Retrying with no deadline | the customer has left; the platform kills the request anyway | one deadline per request, shorter than the platform's timeout |
| Streaming the answer token by token through a guard | text already shown can't be redacted afterwards | stream progress; send the checked answer whole |
| Putting tool arguments in progress events | order ids and emails cross the network for no reason | send the tool name only |
| `innerHTML` for model text | model text becomes code in the customer's browser | `textContent`, plus a CSP with no inline script |
| "No account with that email" | tells anyone who your customers are | one answer for every email |
| A cookie that says who you are, unsigned | anyone can edit it to be someone else | sign it; refuse it if the signature is wrong |
| 403 or 404 for someone else's conversation | confirms the id exists | an empty conversation, as if new |
| Asking for approval before checking the policy | a yes that then fails | check first; ask only for something that will work |

## 12. Self-check

1. Name two things that change when an agent moves from a terminal to a web service, and what this chapter does about each.
2. Why does Kestrel stream tool steps but not the answer's words?
3. Why does the retry wrap the model and not the tools?
4. With `base` 0.5 s, `cap` 8 s and the random number at 1.0, how long are the first three waits with `attempts=10`? Which waits change with full jitter?
5. Why does `/auth/start` give the same answer for an unknown email?
6. Ben changes the name inside his cookie to Ana's. What does the server do, and why?
7. Why does someone else's session id return an empty conversation instead of an error?
8. In the walk-through, the output guard removed Chen's email. Why was that not enough?
9. What happens when Ana presses Confirm twice?
10. Ana asks to return K-1005, delivered 90 days ago. Is she asked to confirm? Why?

<details>
<summary>Answers</summary>

1. Any two of these:
    - people wait, so the steps stream;
    - the model fails out of sight, so transient errors are retried within a deadline and other errors become a polite message;
    - text reaches a browser, so it is written with `textContent` behind a CSP;
    - strangers share the server, so they sign in and every conversation has an owner.
2. The output guard and the citation check need the whole answer before anyone sees it. Words already shown can't be redacted.
3. A model call changes nothing, so repeating it is safe. A tool like `start_return` has an effect, so repeating it would do it twice.
4. 0.5 s, 1 s, 2 s. With full jitter, each is a random time between 0 and those values.
5. A different answer would tell anyone whether that email is a customer (enumeration).
6. It refuses the cookie with 401: the signature no longer matches the edited text, and Ben can't make a matching one without the server's secret.
7. An error would confirm that the id exists and belongs to someone. The empty conversation looks exactly like a new one.
8. The guard cleans only what the model says. The model still saw Chen's whole conversation, order details included, and another question could get them out.
9. The first press runs the return once. The second gets the same result, and no second return is started.
10. No. The policy check runs before the question. The return isn't allowed, so the tool fails with the reason and the model explains it.

</details>

## Key terms

- **Server-sent events (SSE):** a stream of `data:` lines from a server to a page, one event each.
- **Transient error:** a failure that may pass if the same call is tried again (timeout, 429, 5xx).
- **Exponential backoff:** waiting twice as long after each failure, up to a cap.
- **Full jitter:** making each wait a random time between zero and the backoff.
- **Deadline:** the time by which a whole request must finish, retries included.
- **Idempotent:** safe to repeat; doing it twice has the same effect as once.
- **HMAC signature:** a code computed from a message and a secret, which proves that the message wasn't changed.
- **One-time code:** a short code sent to an inbox, valid once and briefly.
- **Enumeration:** learning who has an account from differences in a system's answers.
- **XSS:** untrusted text run as code in a browser.
- **Content-Security-Policy:** a response header limiting what a page may load and run.
- **Owner:** the identity a conversation is stored under; part of the key that finds it.

## Sources

- Marc Brooker, "Timeouts, retries, and backoff with jitter", Amazon Builders' Library (2019): https://builder.aws.com/content/3EumjoZascWd1oZiEgL8ORlv3qE/timeouts-retries-and-backoff-with-jitter
- OpenAI, "March 20 ChatGPT outage: Here's what happened" (24 March 2023): https://openai.com/index/march-20-chatgpt-outage/
- OWASP, Authentication Cheat Sheet ("Authentication and Error Messages"): https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html
- OWASP, Session Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html
- WHATWG, HTML Living Standard, "Server-sent events": https://html.spec.whatwg.org/multipage/server-sent-events.html
- MDN, "Using server-sent events": https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events
- MDN, "Content Security Policy (CSP)": https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CSP
