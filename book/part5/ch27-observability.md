# 27 · Observability: logs, traces, signals, alerts

> **In this chapter:** Kestrel starts telling you what it's doing. You'll learn:
>
> - **The three kinds of record a service leaves:** logs, metrics and traces, and what each one answers.
> - **Traces for an agent.** One question becomes a tree of timed steps: the model calls, the tool calls, the guard. They're named the way OpenTelemetry's conventions for generative AI name them, so any tracing tool can read them.
> - **What never goes in a record.** What customers write, what tools return, and email addresses stay out of every log line and span, and a test checks it.
> - **Signals and alerts.** Google's four golden signals, plus a fifth that an AI service needs: cost. Two alerts that would wake someone.
>
> Kestrel gains `kestrel/telemetry.py`, spans in the agent loop, one JSON log line per question, and `deploy/alerts.sh`.
>
> **Code:** `git checkout ch27`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **Observability** | Being able to tell, from outside, what a running service is doing and why. | Why was that answer slow? |
| **Log line** | One record of something that happened, written as it happens. | `{"event": "chat", "stopped": "done", ...}` |
| **Structured log** | A log line written as data (here JSON), so it can be searched by field, not by guessing at text. | `jsonPayload.stopped != "done"` |
| **Metric** | A number measured over time. | requests a minute, 5xx responses, cost a chat |
| **Trace** | The story of one request: every step it took, how long each took, and which step started which. | one question, about 2.4 s |
| **Span** | One timed step in a trace. Spans nest. | `chat gpt-4o-mini`, 657 ms |
| **Trace id** | A random number shared by every span of one request, and written into its log lines. | `1cdaac34…5203` |
| **OpenTelemetry** | An open standard and set of libraries for making traces, metrics and logs. | `opentelemetry-sdk` |
| **Semantic conventions** | Agreed names for spans and their labels, so tools understand them. | `gen_ai.usage.input_tokens` |
| **Golden signals** | Google's four numbers worth watching for any service: latency, traffic, errors, saturation. | section 5 |
| **Alert policy** | A rule that opens an incident, and can send an email, when a metric crosses a line. | more than 3 server errors in 5 minutes |

## 1. The idea in one sentence

**Make every question leave a trace of its steps and one log line about its outcome, tie the two together with the trace id, keep customers' words out of both, and alert on the few numbers that mean someone should look.**

```mermaid
flowchart TB
    Q(["a question"]) --> K["Kestrel"]
    K -- "spans" --> T[("Cloud Trace<br/>where the time went")]
    K -- "one JSON line" --> L[("Cloud Logging<br/>what happened")]
    L -- "counted into" --> M["log metrics"]
    M --> A{"alert<br/>policies"}
    A --> P(["someone looks"])
    L -. "same trace id" .- T
```

*Figure: what one question leaves behind. In words: Kestrel sends the question's spans to Cloud Trace, which shows where the time went, and writes one JSON log line to Cloud Logging, which records what happened. The two share the trace id, so either leads to the other. Log metrics count matching log lines, and alert policies watch those counts and open an incident when one crosses its line.*

## 2. Three kinds of record

Until now, when Kestrel did something odd, you could only reproduce it on your laptop. On Cloud Run that stops working: the instance that answered may already be gone, and the question may never be asked the same way again. What happened has to be written down *while* it happens.

There are three kinds of record, and each one answers a different question:

| Record | Answers | Kestrel's |
|---|---|---|
| **Log line** | What happened to this request? | one JSON line per question: how it stopped, its tokens, its cost, how long it took |
| **Metric** | How often, how much, over time? | 5xx responses a minute, chats that didn't finish, cost a chat |
| **Trace** | Where did the time go in this request? | `http /chat` → `agent.run` → model and tool calls |

An agent makes the third one matter more than usual. A plain web request does a database read and returns. A Kestrel question can call the model twice, search the documents, look up an order and run the guard. If it took 12 seconds, a log line can say *that*. Only a trace can say *which step*.

## 3. Traces: one question as a tree

### 3.1 The tree

Here is one real question, "Can I return a stove I have used once?", answered on Cloud Run and read back from Cloud Trace:

```text
http /chat                             2630 ms
  agent.run                            2418 ms
    chat gpt-4o-mini                    699 ms
    execute_tool search_docs            696 ms
    chat gpt-4o-mini                   1023 ms
    guard.output                          0 ms
```

Read it from the top. The whole request took 2,630 ms. Inside it, the agent ran for 2,418 ms. Inside *that*, the model was called, asked for a search, the search ran, the model was called again with the results and answered, and the output guard checked the answer. Adding up the agent's steps:

1. Model calls: 699 + 1,023 = **1,722 ms**.
2. The search: **696 ms**.
3. Together: 1,722 + 696 = 2,418 ms, the whole of `agent.run`.
4. Shares of the request: the model 1,722 ÷ 2,630 ≈ **65%**, the search 696 ÷ 2,630 ≈ **26%**, everything else (loading the session, saving it, the guard) about **9%**.

**In plain words:** most of a Kestrel answer is the model thinking, and a quarter of it is the search. If answers got slower tomorrow, this is the first picture you'd want.

### 3.2 Names everyone agrees on

Spans could be called anything. Kestrel names them the way **OpenTelemetry's semantic conventions for generative AI** say to, so that Cloud Trace, or any other tracing tool, knows what they are:

- a model call is `{gen_ai.operation.name} {gen_ai.request.model}`, so `chat gpt-4o-mini`;
- a tool call is `execute_tool {gen_ai.tool.name}`, so `execute_tool search_docs`;
- a model call's tokens go in `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`.

These conventions are still marked **Development**: they may change before they're declared stable. Kestrel uses them anyway, because a name that might change is better than a name only you understand.

```python title="kestrel/loop.py"
            # Span names and attributes follow OpenTelemetry's GenAI conventions: "chat {model}".
            with self._tracer().start_as_current_span(
                    f"chat {self.model.name}", kind=trace.SpanKind.CLIENT,
                    attributes={"gen_ai.operation.name": "chat", "gen_ai.request.model": self.model.name}) as span:
                try:
                    response = self.model.complete(self.system, visible, self.tools.specs())
                except ModelUnavailable:
                    raise  # nothing will work until someone fixes the setup: let the caller say how
                except ModelError as e:
                    span.set_attribute("error.type", type(e).__name__)
                    return RunResult(SAFE_APOLOGY, messages, steps, usage, "model_error", guard)
                span.set_attribute("gen_ai.usage.input_tokens", response.usage.input_tokens)
                span.set_attribute("gen_ai.usage.output_tokens", response.usage.output_tokens)
                span.set_attribute("gen_ai.response.finish_reasons", [response.stop_reason])
```

The agent is given a tracer when the web service builds it. Without one (in `kestrel ask`, or in tests that don't care), it uses OpenTelemetry's "no-op" tracer, which records nothing and costs nothing.

### 3.3 Where the spans go

On a laptop, `KESTREL_TRACE=console` prints each span as it ends. Here are a new server's first two questions, printed as a tree with the same model and retriever as production:

```text
http /chat                             3866 ms
  retriever.load                       1214 ms
  agent.run                            2480 ms
    chat gpt-4o-mini                   1085 ms  in=727 out=15
    execute_tool search_docs            205 ms
    chat gpt-4o-mini                   1189 ms  in=998 out=91
    guard.output                          0 ms
http /chat                             1977 ms
  agent.run                            1972 ms
    chat gpt-4o-mini                    516 ms  in=726 out=16
    execute_tool search_docs            128 ms
    chat gpt-4o-mini                   1327 ms  in=1074 out=63
    guard.output                          0 ms
```

The first time, 1.2 s went on loading the retriever. That span exists because an earlier version of this tree had a 1.5 s hole where nothing was recorded. Section 7 shows what the same step looks like on Cloud Run.

`KESTREL_TRACE` chooses: `off` (the default: spans are made and dropped), `console` (printed, for your laptop), or `gcp` (sent to Cloud Trace in the background, in batches, so the customer never waits for them). `deploy/up.sh` sets `gcp`.

The first live run showed that "sent" isn't the same as "stored". The traces never appeared, and Cloud Trace answered every lookup with `_Trace bucket not found`. Google keeps traces in a storage bucket called `_Trace`, and its documentation says plainly that spans from Cloud Run don't create it: they're "stored only when the observability bucket exists". So every span sent until the bucket appeared was thrown away, without an error anywhere. `up.sh` now checks for the bucket and creates it if it's missing.

## 4. Logs: one line per question

### 4.1 What the line holds

At the end of every question, Kestrel writes one line to standard output. Cloud Run collects anything written there and passes it to Cloud Logging, which reads a JSON line as fields:

```text
{"severity": "INFO", "event": "chat", "session_hash": "7dd1e3607dc26d57", "status": 200, "latency_ms": 3100,
 "stopped": "done", "steps": 2, "tokens_in": 1735, "tokens_out": 72, "cost_usd": 0.000303, "guard": 0,
 "citations_ok": true, "logging.googleapis.com/trace": "projects/kestrel-agentbook-ec61/traces/3ebec387…817f", ...}
```

(Wrapped here to fit the page, and the trace id shortened. On the service it's one line.)

```python title="kestrel/telemetry.py"
def log_event(event: str, severity: str = "INFO", **fields) -> None:
    """One JSON log line: the allowed fields only, plus the current trace, for Cloud Logging."""
    line = {"severity": severity, "event": event}
    line.update({k: v for k, v in fields.items() if k in ALLOWED_FIELDS})
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        line["logging.googleapis.com/trace"] = f"projects/{_project}/traces/{context.trace_id:032x}"
        line["logging.googleapis.com/spanId"] = f"{context.span_id:016x}"
    print(json.dumps(line), file=sys.stdout, flush=True)
```

Two fields are special. Cloud Logging's structured-logging guide lists `severity`, and `logging.googleapis.com/trace` and `spanId`, which it uses "for linking logs with traces". In the Logs Explorer, a line with a trace field gets a link to its trace. In Cloud Trace, a trace shows its log lines. That link is the reason to log the trace id: the log line says *a question was slow*, and the trace says *why*.

`session_hash` is a short one-way hash of the session id. It groups one conversation's lines together without writing down the session id itself, which (with the owner's cookie) opens the conversation.

### 4.2 What never goes in

Nothing a customer wrote, nothing a tool was asked or returned, and no email address goes into a log line or a span. `log_event` keeps only the fields on a fixed list (`event`, `session_hash`, `stopped`, `steps`, `tokens_in`, `tokens_out`, `cost_usd`, `guard`, `citations_ok`, `latency_ms`, `status`) and silently drops anything else. Spans get tool *names* and counts, never arguments. Even the guard's span records only the *kind* of each thing it removed, because a reason like `email ana.ruiz@…` contains the email itself.

Logs are where secrets leak without anyone noticing, because they feel internal. In March 2019, Facebook announced that "some user passwords were being stored in a readable format within our internal data storage systems", found "as part of a routine security review in January". The passwords "were never visible to anyone outside of Facebook", and still it expected to notify "hundreds of millions of Facebook Lite users", "tens of millions of other Facebook users", and, after an update, "millions of Instagram users". Nobody chose to log passwords. Something logged a request that contained one.

The OpenTelemetry GenAI conventions draw the same line for AI services. The attributes that could hold messages or tool results are **opt-in**, with the warning that they're "likely to contain sensitive information including user/PII data."

`test_no_pii_in_spans_or_logs` signs in as Ana, asks where order K-1001 is, and then searches every span attribute, every span event and every log line for her email, her domain, the order id and the question. None may appear.

## 5. Signals: what to watch

A trace explains one request. To know whether *the service* is well, you watch a few numbers. Google's Site Reliability Engineering book names four, the **golden signals**:

| Signal | The SRE book | Kestrel's measure |
|---|---|---|
| **Latency** | "The time it takes to service a request." | `latency_ms` in each log line; Cloud Run's request latencies |
| **Traffic** | "A measure of how much demand is being placed on your system" | Cloud Run's request count; chats a minute |
| **Errors** | "The rate of requests that fail, either explicitly (e.g., HTTP 500s), implicitly..., or by policy." | 5xx responses; chats with `stopped` not `done` |
| **Saturation** | "How 'full' your service is." | instances running out of `max-instances` 2; each instance's CPU |

The book adds a warning that applies directly: "It's important to distinguish between the latency of successful requests and the latency of failed requests." Kestrel's 429s come back in 0.09 s (chapter 26). Averaged in with real answers, a flood of them would make Kestrel look *faster* while customers were being turned away. So answer latency is read from the `chat` log lines, which only real answers write.

An AI service needs a fifth signal: **cost**. A web shop's cost per request barely changes. Kestrel's depends on how much the model reads and writes, and a change to the prompt or to retrieval can double it overnight. Each log line carries `cost_usd`, and the gateway logs a warning when today's total passes 80% of the cap.

`deploy/alerts.sh` turns log lines into metrics, all named `kestrel-…`:

| Metric | Counts |
|---|---|
| `kestrel-not-done` | chats whose `stopped` is not `done`: budget, time limit, model error |
| `kestrel-guard-actions` | chats where the output guard removed something |
| `kestrel-spend-warning` | the day's 80% spending warning |
| `kestrel-cost` | the cost of each chat, as a distribution, to chart spending by the hour |

## 6. Alerts: what should wake someone

Most of those numbers are for looking at when you choose. An alert interrupts someone, so there should be very few, and each one should mean *someone needs to act*. Kestrel has two:

```mermaid
flowchart TB
    R["Cloud Run<br/>request count"] --> E{"more than 3 server<br/>errors in 5 minutes?"}
    W["log line:<br/>spend_warning"] --> S{"any in<br/>5 minutes?"}
    E -- "yes" --> I1["incident:<br/>kestrel-5xx"]
    S -- "yes" --> I2["incident:<br/>kestrel-spend-80"]
    I1 --> C(["the console's Alerting page,<br/>or an email"])
    I2 --> C
```

*Figure: Kestrel's two alerts. In words: one watches Cloud Run's own count of server errors, and opens the kestrel-5xx incident when more than 3 arrive in 5 minutes. The other watches for the spend warning the gateway logs when today's model spending passes 80% of the cap, and opens kestrel-spend-80. Both incidents appear on the Cloud Console's Alerting page, and are emailed too if an address was given.*

1. **`kestrel-5xx`:** more than 3 server errors in 5 minutes. A customer saw "something went wrong", several times. One error can be bad luck, but four in five minutes is a fault.
2. **`kestrel-spend-80`:** today's model spending passed 80% of the cap. At 100%, Kestrel stops answering everyone until midnight UTC (chapter 26). At 80% there's still time to look: is it a flood (chapter 26's walk-through), or a change that made every question more expensive?

The 80% alert needs no clever arithmetic in Cloud Monitoring. The gateway already knows the cap and today's total, so it logs one `spend_warning` the moment the total first passes 80%, and the alert just watches for that line.

Alerts go to the Cloud Console's Alerting page. Set `KESTREL_ALERT_EMAIL` when running `alerts.sh` to have them emailed too. The book's run didn't: an alert that emails is only as good as someone reading the email, and that's a decision for whoever runs the shop.

`alerts.sh` is safe to run again: it updates metrics that exist and skips policies that exist. `down.sh` deletes all of it. (At the tags `ch27` to `ch30`, `down.sh` tries the metrics before the policies that use them, and Google refuses. [Chapter 30](ch30-launch.md#46-and-then-tearing-it-down) found it in the real teardown: use `deploy/down.sh` from the branch's latest commit.)

The first live run of `alerts.sh` made the four metrics and the 5xx policy, then stopped. Cloud Monitoring refused the spend policy: "non-empty content requires non-empty MIME type". Its documentation text needed `"mimeType": "text/markdown"` beside it. A test now reads both policies out of the script and checks that each one is valid JSON, is named `kestrel-`, and has a MIME type wherever it has documentation.

## 7. Walk-through: a slow answer

A customer says Kestrel took ages to answer. Here's how the records find out why, using a real slow answer: the first question after Kestrel had been idle for 20 minutes.

**Step 1: the log line says *that* it was slow.** Searching Cloud Logging for `jsonPayload.event="chat"` finds it:

```text
citations_ok=True;cost_usd=0.000307;event=chat;guard=0;latency_ms=14236;session_hash=ec3c69ab95b18219;status=200;steps=2;stopped=done;tokens_in=1725;tokens_out=81
```

`latency_ms=14236`, against about 2,500 for the questions in section 3. The same question took 1,725 tokens in chapter 26 too, so the model wasn't reading more than usual. The customer, timing from their side, waited 20.95 s.

**Step 2: the gap between those two numbers is the instance starting.** The log also shows `Starting new instance` one second before the question. 20.95 − 14.24 = **6.7 s** before Kestrel's code could run at all, close to the 6.4 s chapter 25 measured. A log line can't explain the other 14 s. The trace can.

**Step 3: the trace says *where*.** The log line's trace field leads to this trace in Cloud Trace:

```text
trace eb02c52f5b09c6a901a1209892fa0bbb
http /chat                            14236 ms
  retriever.load                        179 ms
  agent.run                            9556 ms
    chat gpt-4o-mini                   1797 ms
    execute_tool search_docs           6273 ms
    chat gpt-4o-mini                   1486 ms
    guard.output                          0 ms
```

1. The two model calls: 1,797 + 1,486 = **3,283 ms**. That's slower than usual, but not the problem.
2. **The search: 6,273 ms**, against 570–700 ms on a warm instance (section 3.1). That's nine times its normal time.
3. **Loading the retriever: 179 ms.** Small.
4. **Not inside any span:** 14,236 − 179 − 9,556 = **4,501 ms**.

**Step 4: what that changes.** Before this trace, the guess was that "loading the retriever" was the slow part. Chapter 25 blamed the first question's wait on the index, and the laptop trace in section 3.3 showed `retriever.load` at 1.2 s. The live trace says otherwise. Building the retriever is quick, and the real work happens *inside the first search*: that's when the embedding model and the reranker are actually loaded into memory, on an instance with one CPU. So warming Kestrel up means *running one search* when an instance starts, not just building the retriever. Chapter 28 does that.

**Step 5: the time no span covers.** 4.5 seconds happened inside `http /chat` but outside every span, before or after the agent ran. In that window Kestrel loads the session from Firestore, builds the agent, and saves the session back afterwards. Those are the first Firestore calls on a new instance, so they're the likely place, but the trace can't say which. The fix for not knowing is more spans, so `store.load_session` and `store.save_session` now have their own, and chapter 28's first cold trace shows which one it is.

**In plain words:** the log line found the slow question, and the trace found the slow step. The trace also corrected a guess everyone had been relying on. Time no span covers is a question, not an answer: add a span there.

## 8. Build it

```text
uv run pytest -q tests/test_telemetry.py tests/test_deploy_scripts.py
```

- `test_spans_nested_with_genai_attributes` runs one question with an in-memory span exporter. It checks the tree (`http /chat` → `agent.run` → `chat fake` and `execute_tool search_docs`), the GenAI names and token counts, and that one request is one trace.
- `test_no_pii_in_spans_or_logs`, as in section 4.2.
- `test_log_line_carries_trace_field` checks that the `chat` line's trace field names the same trace as the spans.
- `test_trace_off_adds_no_exporter`, `test_loading_the_retriever_is_its_own_span_once`, and `test_loading_and_saving_the_session_are_spans`.
- The deploy tests check that `alerts.sh` makes the four metrics and two policies, that a dry run changes nothing, that an email channel is made only when asked, that `up.sh` creates the `_Trace` bucket only if it's missing (with the token on standard input, never in a command line), and `test_down_deletes_alerts_and_metrics`.

To see a trace tree on your laptop:

```text
KESTREL_TRACE=console uv run kestrel serve
```

Each span is printed as JSON when it ends. On Cloud Run:

```text
KESTREL_GCP_PROJECT=YOUR-PROJECT bash deploy/alerts.sh
```

## 9. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| A cold instance's first search takes about 6 s | the first customer after a quiet spell waits about 20 s in all | chapter 28 warms the models with one search at start-up |
| No dashboard | the signals are there, but nobody has arranged them on one page | the Cloud Console's Cloud Run page shows latency, requests and instances already |
| Every request is traced | fine at this volume, wasteful at a large one | sample, say 10% of traces, when traffic grows |
| No alert on slow answers | latency could double without anyone noticing | a latency alert, once you know what normal is (chapter 28 measures it per release) |
| The alerts aren't tested by firing them | an alert that never fires might be broken | chapter 29 practises an incident |
| Traces are kept 30 days | an old incident can't be looked at in detail | the log lines, which are kept longer, still carry the numbers |

## 10. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| Logging the request "to help debugging" | customers' words, emails and order ids end up in logs many people can read | an allow-list of fields |
| Putting tool arguments in spans | the same leak, in a different tool | tool names and counts only |
| Log lines as plain sentences | can't be searched or counted by field | one JSON object per line |
| Logs and traces with nothing in common | you can't get from "slow" to "why" | write the trace id into every line |
| Averaging the latency of errors in with answers | fast refusals make a struggling service look quick | measure answers separately |
| An alert for everything | people learn to ignore them | alert only when someone must act |
| Assuming spans arrive because nothing failed | Cloud Run's spans were dropped without an error | read one trace back after every setup change |

## 11. Self-check

1. A question took 12 seconds. Which kind of record says *that* it did, and which says *why*?
2. What does putting the trace id in a log line make possible?
3. In section 3.1's trace, what share of the request was the model?
4. Why does Kestrel log a hash of the session id instead of the id?
5. Why does the guard's span record "email", not the reason it was given?
6. What did the Facebook incident have to do with logs?
7. Name Google's four golden signals, and the fifth one this chapter adds.
8. Why are 429s kept out of the answer-latency numbers?
9. Why does the 80% spending alert watch a log line instead of adding up costs in Cloud Monitoring?
10. Why did the first traces never reach Cloud Trace?

<details>
<summary>Answers</summary>

1. The log line (`latency_ms`) says that it did. The trace, with a span for each step, says which step took the time.
2. Going from a log line straight to that request's trace, and back.
3. (699 + 1,023) ÷ 2,630 ≈ 65%.
4. The session id, with the owner's cookie, opens the conversation. A one-way hash still groups the lines but opens nothing.
5. The reason includes the email address it removed.
6. Readable passwords were stored in internal systems and logs. Nobody chose to log passwords: something logged requests that contained them.
7. Latency, traffic, errors and saturation, plus cost.
8. They come back in a tenth of a second, so averaging them in would make Kestrel look faster while it was turning people away.
9. The gateway already knows the cap and today's total, so it logs one warning when 80% is first passed. The alert only has to notice that line.
10. Google keeps traces in a `_Trace` bucket, spans from Cloud Run don't create it, and spans sent before it existed were dropped without an error.

</details>

## Key terms

- **Observability:** being able to tell from outside what a service is doing and why.
- **Structured log:** a log line written as data, searchable by field.
- **Trace and span:** one request's tree of timed steps, and one step in it.
- **Trace id:** what ties a request's spans and log lines together.
- **Semantic conventions:** agreed names for spans and their attributes.
- **Golden signals:** latency, traffic, errors, saturation.
- **Allow-list:** a fixed list of what may be recorded; everything else is dropped.
- **Alert policy:** a rule that opens an incident when a metric crosses a line.

## Sources

- Rob Ewaschuk, "Monitoring Distributed Systems", in *Site Reliability Engineering* (Google): https://sre.google/sre-book/monitoring-distributed-systems/
- OpenTelemetry, semantic conventions for generative AI, spans (status: Development): https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-spans.md
- OpenTelemetry, semantic conventions for generative AI, tool execution: https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/execute-tool.md
- Pedro Canahuati, "Keeping Passwords Secure" (Meta, 21 March 2019, with later updates): https://about.fb.com/news/2019/03/keeping-passwords-secure/
- Google Cloud, "Structured logging": https://docs.cloud.google.com/logging/docs/structured-logging
- Google Cloud, "Trace storage overview", on the `_Trace` bucket: https://docs.cloud.google.com/trace/docs/storage-overview
- Google Cloud, "Log-based metrics overview": https://cloud.google.com/logging/docs/logs-based-metrics
- Google Cloud, "Alerting overview" (Cloud Monitoring): https://cloud.google.com/monitoring/alerts
