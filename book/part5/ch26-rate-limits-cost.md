# 26 · Rate limits, a model gateway, and cost

> **In this chapter:** Kestrel learns to say "not so fast" and "not today". You'll learn:
>
> - **Why a public chatbot is a bill anyone can run up.** Every question costs money, and anyone with the URL can ask as often as they like. OWASP calls this *unbounded consumption*.
> - **Rate limits with a token bucket.** Each person may ask a few questions in a row, then about one every ten seconds. Who counts as "a person" turns out to be the hard part.
> - **A model gateway.** All model calls go through one place, which prices each call and stops at a daily spending cap that every instance shares.
> - **What a question costs.** Measured on the production model, worked out step by step.
>
> Kestrel gains `kestrel/limits.py`, `kestrel/gateway.py`, five new settings, and a production check that refuses to start without the model's prices.
>
> **Code:** `git checkout ch26`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **Unbounded consumption** | An app that lets people use as much of an expensive resource as they like. | OWASP's LLM10:2025. |
| **Denial of wallet** | An attack that doesn't break your service but makes it cost you a fortune. | A script asking Kestrel questions all day. |
| **Rate limit** | A cap on how often one person may do something. | 6 questions a minute. |
| **Token bucket** | A way to rate-limit: a bucket of tokens that refills at a steady rate. Each request takes one token. | Holds 3, refills one every 10 s. |
| **Burst** | How many requests in a row are allowed before the rate applies. | 3. |
| **429** | The HTTP status for "too many requests". | Kestrel's reply when the bucket is empty. |
| **Retry-After** | A header in a 429 saying how many seconds to wait. | `Retry-After: 3`. |
| **Token (model)** | The unit models are priced in: a piece of a word. Nothing to do with the bucket's tokens. | About 1,600 read and 73 written per question. |
| **Gateway** | One place every model call goes through, so cost rules live in one spot. | `GatewayModel`. |
| **Spend cap** | The most the app may spend on the model in a day. It refuses calls once reached. | $2 a day. |
| **Fallback model** | A second model used when the first is down. | Optional, `KESTREL_FALLBACK_MODEL`. |

## 1. The idea in one sentence

**Limit how often each person may ask, and put every model call behind a gateway that knows the price and refuses to start a call once today's spending has reached the cap.**

```mermaid
flowchart TB
    Q(["a question"]) --> B{"this person's<br/>bucket has a token?"}
    B -- "no" --> R1["429, Retry-After"]
    B -- "yes" --> A["the agent"]
    A --> G{"gateway: today's<br/>spend below the cap?"}
    G -- "no" --> R2["'today's limit' answer"]
    G -- "yes" --> M["model call"]
    M --> S[("today's spend<br/>in the shared store")]
```

*Figure: the two limits on a question's path. In words: a question first meets the person's token bucket. With no token left, it gets a 429 and is told when to retry. With a token, it reaches the agent, and every model call the agent makes passes the gateway. The gateway refuses the call if today's spending, kept in the shared store, has reached the cap. Otherwise it calls the model and adds the cost.*

## 2. A public chatbot is a bill anyone can run up

Chapter 25 put Kestrel at a public address. Since then, anyone who finds it can run a loop:

```text
while true; do curl -X POST "$KESTREL_URL/chat" -d '{"message":"hi"}'; done
```

Each request is a model call, or two, that Kestrel's owner pays for. Chapter 25's instance cap limits how many requests run *at once*. It doesn't limit how many run in a day.

OWASP's Top 10 for LLM applications names this risk **LLM10:2025 Unbounded Consumption**. In its words, it "occurs when a Large Language Model (LLM) application allows users to conduct excessive and uncontrolled inferences". One of the attacks it lists is **denial of wallet**: "attackers exploit the cost-per-use model of cloud-based AI services, leading to unsustainable financial burdens". Its first prevention for this is rate limiting: "restrict the number of requests a single source entity can make in a given time period."

This isn't hypothetical. In May 2024, Sysdig's threat researchers described **LLMjacking**: attackers used stolen cloud credentials to reach the victims' hosted models, planning to sell that access on "while the cloud account owner pays the bill". Sysdig worked out the worst case at "over $46,000 of LLM consumption costs per day for the victim". Kestrel's key lives in Secret Manager, not in the page (chapter 24), so nobody can steal it from the browser. But they don't need to: the chat box spends the same money.

### 2.1 What one question costs, step by step

Before setting limits you need to know what you're limiting. Five typical questions went to the production model, gpt-4o-mini, through the same agent the service runs. Each took two model calls: one that asked for a tool, one that answered.

| Question | Tokens read | Tokens written |
|---|---|---|
| How long do I have to return a tent? | 1,725 | 86 |
| Do you sell a sleeping bag for winter camping? | 1,541 | 59 |
| Where is my order K-1001? (signed in) | 1,536 | 61 |
| Can I return a stove I've used once? | 1,733 | 76 |
| What does shipping to Canada cost? | 1,578 | 84 |

OpenAI's model page lists gpt-4o-mini at **$0.15 per million input tokens** and **$0.60 per million output tokens**. Then:

1. Average tokens read: (1,725 + 1,541 + 1,536 + 1,733 + 1,578) ÷ 5 = 8,113 ÷ 5 = **1,622.6**.
2. Average tokens written: (86 + 59 + 61 + 76 + 84) ÷ 5 = 366 ÷ 5 = **73.2**.
3. Reading cost: 1,622.6 × $0.15 ÷ 1,000,000 = **$0.000243**.
4. Writing cost: 73.2 × $0.60 ÷ 1,000,000 = **$0.000044**.
5. One question: $0.000243 + $0.000044 = **about $0.00029**.

**In plain words:** a question costs about three hundredths of a cent, almost all of it for *reading*. The model reads the system prompt, the tool descriptions and the retrieved passages twice (once per call), and writes only a short answer. So $2 buys about 2 ÷ 0.00029 ≈ **6,900 questions**.

That sounds like a lot, until a loop is sending them. At chapter 25's limits, two instances each handling 8 requests at once, and about 2 seconds a question:

1. Questions at once: 2 × 8 = 16.
2. Questions a second: 16 ÷ 2 s = 8.
3. Questions a day: 8 × 86,400 = 691,200.
4. Cost a day: 691,200 × $0.00029 ≈ **$200**.

The instance cap holds a loop to about $200 a day. That's far better than Milkie Way's $72,000, but it's still not a number a small shop wants to find on a bill.

## 3. Rate limits: a token bucket per person

### 3.1 How the bucket works

Picture a bucket that holds 3 tokens and gets one new token every 10 seconds, up to its 3. Each question takes a token. With none left, the question is refused and told how long until the next token arrives.

```python title="kestrel/limits.py"
    def take(self, key: str) -> float:
        """0 if the request may go ahead (a token is used); else the seconds until one is free."""
        with self._lock:
            now = self.clock()
            self._forget_full(now)
            tokens, when = self._buckets.get(key, (float(self.burst), now))
            tokens = min(float(self.burst), tokens + (now - when) * self.rate)
            if tokens >= 1:
                self._buckets[key] = (tokens - 1, now)
                return 0
            self._buckets[key] = (tokens, now)
            return (1 - tokens) / self.rate
```

It doesn't need a timer. Each time a key is used, it works out how many tokens have arrived since it was last used (`seconds passed × rate`), adds them, and caps the total at the burst. A bucket that has refilled completely is the same as no bucket at all, so `_forget_full` drops it. That way memory holds only people who asked recently, not every visitor since the instance started.

The defaults are `KESTREL_RATE_PER_MIN=6` and `KESTREL_RATE_BURST=3`. A person can ask 3 questions straight away, which covers a normal conversation, and then one every 10 seconds. Nobody types faster than that. A script would, and gets 429s.

### 3.2 Who is "a person"?

The bucket needs a key, and that's the hard part.

- **A signed-in customer** is easy: their email, from the signed cookie (chapter 23). They can't make a new one.
- **An anonymous visitor** gets a fresh random identity in a cookie on their first request. A script can simply not send the cookie back, and it's a "new visitor" every time. So anonymous visitors are limited by their **network address** instead.

```python title="kestrel/web/app.py"
        # Signed-in customers are limited by who they are. A new anonymous cookie costs nothing to
        # get, so anonymous visitors are limited by their address instead.
        key = customer or "ip:" + client_ip(request.headers.get("x-forwarded-for"),
                                             request.client.host if request.client else "")
        wait = bucket.take(key)
        if wait:
            raise HTTPException(429, "You're sending messages too quickly. Please wait a moment.",
                                headers={"Retry-After": str(math.ceil(wait))})
```

On Cloud Run, the connection doesn't come straight from the visitor. Google's front end receives it and passes it on, so `request.client.host` is Google's own address, the same for everyone. The visitor's real address arrives in the `X-Forwarded-For` header, and here's the catch: **the visitor can write that header too.** A script can send `X-Forwarded-For: 198.51.100.6`, a different made-up address each time.

Google's front end doesn't replace the header. It *appends* the address it actually saw. Google's load-balancer documentation shows the result as `EXISTING_VALUE,CLIENT_IP,LOAD_BALANCER_IP` and warns that it "does not verify any IP addresses that precede" its own entries. So only entries added by Google can be trusted, and everything before them may be invented:

```python title="kestrel/limits.py"
def client_ip(forwarded_for: str | None, peer: str) -> str:
    """The address to rate-limit an anonymous visitor by.

    Anyone can send an X-Forwarded-For header with any addresses in it. Google's front end
    appends the address it actually saw, so only the LAST entry can be trusted. Without the
    header (running locally), the direct peer is the client.
    """
    hops = [h.strip() for h in (forwarded_for or "").split(",") if h.strip()]
    return hops[-1] if hops else peer
```

Cloud Run's own documentation doesn't say exactly what it puts in this header. So it was checked on the live service in section 6: requests with invented addresses were limited along with the rest, which means the last entry is the real one there. Behind a different proxy, or more than one, the trusted entry can be a different position. Check what yours adds before trusting any of it.

**In plain words:** never rate-limit by something the client chooses. A cookie, or the start of `X-Forwarded-For`, is the client's choice. An email it signed in with, or the address Google saw, is not.

An address-based limit has a cost of its own: everyone behind one address shares one bucket. That could be a family, an office, or a mobile network that puts many phones behind one address. At 6 a minute with a burst of 3, two people chatting at once rarely notice. A shop whose customers mostly shop from one big office would raise the limit, or ask them to sign in.

### 3.3 The real ceiling

The buckets live in each instance's memory. Cloud Run sends a person's requests to whichever instance it chooses, so with two instances, one person can get up to **6 a minute on each, 12 in all**. The real limit is the setting × `max-instances`.

A shared bucket in Firestore would fix that, at the cost of a database write on every request, even refused ones, which is exactly when you least want extra work. Kestrel accepts the doubled limit, because the spend cap in section 4 *is* shared, and that's the one that protects the bill.

## 4. The model gateway

### 4.1 Why one place

Kestrel's agent calls the model from inside its loop. Rather than count costs there, the model itself is wrapped. `GatewayModel` looks like any other model to the agent, but every call goes through it:

```mermaid
sequenceDiagram
    participant A as agent
    participant G as gateway
    participant S as shared store
    participant M as model API
    A->>G: complete(...)
    G->>S: today's spend?
    S-->>G: $0.84 (cap $2)
    G->>M: the call
    M-->>G: reply, 1,700 in and 80 out
    G->>S: add $0.00030
    G-->>A: reply
```

*Figure: one model call through the gateway. In words: the agent asks the gateway for a reply. The gateway first reads today's spending from the shared store. It's under the cap, so the gateway calls the model, works out what the reply cost from its token counts and the prices, adds that to today's total, and hands the reply back to the agent.*

```python title="kestrel/gateway.py"
    def complete(self, system: str, messages: list[Message], tools: list[ToolSpec]) -> ModelResponse:
        # Checked BEFORE the call: a call that has started can't be stopped halfway, so the
        # total can pass the cap by at most one call's cost, never by more.
        if self.meter.spent() >= self.cap:
            raise BudgetExhausted(f"today's model spending has reached the ${self.cap:.2f} cap")
        try:
            response = self.inner.complete(system, messages, tools)
        except ModelUnavailable:
            if self.fallback is None:
                raise
            response = self.fallback.complete(system, messages, tools)  # priced the same: a safe overestimate
        self.meter.add(self.prices.cost(response.usage))
        return response
```

Three things happen here:

1. **The check comes before the call.** You can't know a call's cost until it's done, and you can't stop it halfway. So the gateway refuses to *start* a call once the cap is reached. Each call that does start can take the total past the cap by at most its own cost.
2. **The cost is added after the call,** from the token counts the provider returns, at `KESTREL_PRICE_IN` and `KESTREL_PRICE_OUT` dollars per million.
3. **A fallback, only for "unavailable".** If the model can't be reached at all, and `KESTREL_FALLBACK_MODEL` is set, the same question goes to that model instead. A 429 or a 5xx from the provider is *not* switched. Chapter 19's retries handle those, with backoff, as OpenAI's rate-limit guide recommends. Switching models on every busy moment would hide a problem rather than fix it.

The gateway sits *outside* the retries, so the cap is checked once per model call, not once per attempt. Providers don't charge for a refused attempt.

### 4.2 One total for every instance

The day's total lives in the store, in a record keyed by the UTC date. Adding to it uses chapter 25's atomic `update_record`, so two instances adding at the same moment can't lose one of the additions:

```python title="kestrel/gateway.py"
    def add(self, usd: float) -> float:
        _, after = self.store.update_record(
            "spend", self.today(), lambda r: {"usd": (r["usd"] if r else 0.0) + usd})
        return after["usd"]
```

On Cloud Run this is a Firestore transaction. Unlike the token buckets, the cap is shared. Two instances, or twenty, stop at the same $2.

"At most one call's cost" holds for each call, and several calls can be running at once. With 2 instances × 8 requests each, up to 16 calls can all check the total just before it reaches the cap, and all go ahead. The worst overshoot is then 16 × one call's cost. A Kestrel call costs about $0.00015, so that's about **$0.0024 over the cap**. That's small enough to accept, and it's why the check comes first.

### 4.3 When the cap is reached

Once the cap is reached, the gateway raises `BudgetExhausted`, and `/chat` gives the visitor a plain answer instead of an apology that suggests a fault:

```text
Sorry — the assistant has reached today's limit. Please try again tomorrow.
```

It logs a warning, which chapter 27 turns into an alert. The total resets at midnight UTC, because the next day's record starts empty.

Getting that message out took one fix. The agent loop catches model errors and turns most of them into a generic apology, so the first test run showed `stopped: model_error` instead of `budget`. `BudgetExhausted` is now a kind of `ModelUnavailable`, which the loop passes up, so `/chat` can say what actually happened.

### 4.4 Prices are required in production

A cap that counts every call as free never trips. So chapter 24's `check_production` gains a check. With a paid provider (OpenAI or Anthropic), `KESTREL_PRICE_IN` and `KESTREL_PRICE_OUT` must be set, or the service refuses to start:

```text
kestrel: not starting: these settings aren't safe for customers:
  - KESTREL_PRICE_IN and KESTREL_PRICE_OUT are not set: the daily spend cap can't count
```

`deploy/up.sh` refuses to deploy without them for the same reason, and passes them to Cloud Run with `KESTREL_DAILY_CAP_USD` (default 2).

The prices come from the provider's page, by hand. When the provider changes them, or you change models, update them too. While writing this chapter, OpenAI's page for gpt-4o-mini started marking it **deprecated**. It still works, and moving to another model means changing `KESTREL_MODEL` and these two numbers.

## 5. Walk-through: a script loops on `/chat`

Suppose someone runs the loop from section 2, from one machine, without cookies, sending a made-up `X-Forwarded-For` each time.

```mermaid
flowchart TB
    L(["one machine, a loop,<br/>made-up X-Forwarded-For"]) --> K["key: the address<br/>Google saw"]
    K --> B{"token left?<br/>(3, then 1 per 10 s,<br/>on each instance)"}
    B -- "no: most requests" --> R["429 in 0.09 s,<br/>no model call"]
    B -- "yes: 12 a minute" --> C{"today under $2?"}
    C -- "yes" --> M["answered,<br/>about $0.00029 each"]
    C -- "no, after ~9.6 hours" --> T["'today's limit'"]
```

*Figure: one looping machine meets both limits. In words: the made-up header is ignored, and the requests are keyed by the address Google's front end saw. Most of them find the bucket empty and get a 429 in under a tenth of a second, without any model call. About 12 a minute get through, 6 on each of the two instances, and are answered. If the loop keeps going for about 9.6 hours, the daily cap is reached, and everyone gets the "today's limit" answer until midnight UTC.*

Step by step:

1. **The bucket.** At most 12 questions a minute get through: 6 on each of 2 instances.
2. **Their cost.** 12 × $0.00029 = **$0.0035 a minute**.
3. **Time to reach the cap.** $2 ÷ $0.0035 a minute ≈ 575 minutes, or **about 9.6 hours**.
4. **Most of the loop is cheap.** Refused requests never reach the model. They cost a fraction of a millisecond of instance time each.

Compare that with section 2.1: without the bucket, the same loop could spend $200 in a day. With it, one machine needs most of a day to reach $2.

A thousand machines change the picture. Each has its own bucket, so together they reach the cap in about half a minute. The bucket stops one noisy client, and the cap stops everyone else. That trade, an assistant switched off for the rest of the day rather than an open-ended bill, is the honest one for a small shop. A larger one would add per-customer quotas and blocking at the network edge, outside the app.

## 6. Live: limits on the running service

Kestrel was redeployed with these limits (revision `c447376`). Ten quick questions were sent from one machine with no cookie. Every other one carried a made-up `X-Forwarded-For: 198.51.100.N`:

```text
1 [200] 13.687257s X-Nothing retry-after=
2 [200] 2.720220s X-Forwarded-For retry-after=
3 [200] 2.196132s X-Nothing retry-after=
4 [200] 2.107654s X-Forwarded-For retry-after=
5 [429] 0.095164s X-Nothing retry-after=3
6 [429] 0.094147s X-Forwarded-For retry-after=3
7 [429] 0.091519s X-Nothing retry-after=3
8 [429] 0.089565s X-Forwarded-For retry-after=3
9 [429] 0.097859s X-Nothing retry-after=3
10 [429] 0.087653s X-Forwarded-For retry-after=3
```

The last column says which kind each request was. Odd requests sent a harmless `X-Nothing` header, even ones a made-up `X-Forwarded-For` address.

- **Four got through, not three.** The first question started a new instance and took 13.7 s, long enough for the bucket to refill one token.
- **Then every request got 429, in under 0.1 s,** with `Retry-After: 3`: the bucket held about 0.7 of a token, and a whole one was 3 seconds away.
- **The made-up addresses didn't help.** Requests 6, 8 and 10 each claimed a new address. If Kestrel had believed them, each would have had a full bucket. They were limited like the rest, so on Cloud Run the last entry is the address Google saw.

Firestore's `spend` record for the day then read **$0.001005** for the four answered questions, about $0.00025 each, in line with section 2.1.

To see the cap trip without spending $2, a second revision was deployed with `KESTREL_DAILY_CAP_USD=0.001`, given **no traffic** and reachable only at its own tagged address, `capdemo---kestrel-….a.run.app`. Today's spend was already over $0.001, so its first question got:

```text
data: {"type": "error", "text": "Sorry — the assistant has reached today's limit. Please try again tomorrow."}
data: {"type": "done", "stopped": "budget"}
```

The main address, still at a $2 cap, answered the same question normally.

Removing the tag taught one more lesson. Deploying a revision with `--no-traffic` changes the service's traffic setting from "always the latest revision" to "revision 00004, by name". It also left the service's configuration holding the $0.001 cap. Removing the tag changed neither. The next ordinary deploy would have made a revision that got *no traffic at all*. Two commands put it right: one restored the $2 cap, the other sent traffic back to the latest revision.

```text
gcloud run services update kestrel --update-env-vars KESTREL_DAILY_CAP_USD=2
gcloud run services update-traffic kestrel --to-latest
```

After every experiment with revisions, check `gcloud run services describe kestrel` and look for `latestRevision: True`.

## 7. Build it

```text
uv run pytest -q tests/test_limits.py tests/test_gateway.py tests/test_web.py tests/test_config.py
```

- `test_limits.py` drives the bucket with a fake clock: the burst, the 10-second refill, buckets per key, forgetting idle keys, and `test_ip_from_last_forwarded_hop`.
- `test_gateway.py` prices a call, and checks `test_spend_cap_stops_calls_before_not_after`: the call that would *start* over the cap is refused, the model is called only twice, and the overshoot is at most one call's cost. It also checks that the total resets each day, that two meters on one store share a total, and `test_fallback_on_unavailable_only`.
- `test_web.py` gains `test_429_has_retry_after`, a test that anonymous visitors without cookies still share their address's bucket, and `test_spend_shared_across_two_app_instances`: two copies of the app on one store, where the second gets the "today's limit" answer after the first used up the cap.

To deploy, `up.sh` now needs the prices:

```text
KESTREL_GCP_PROJECT=YOUR-PROJECT KESTREL_MODEL=gpt-4o-mini KESTREL_PRICE_IN=0.15 KESTREL_PRICE_OUT=0.60 \
  bash deploy/up.sh < ~/.kestrel-openai-key
```

## 8. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| Buckets are per instance | one person gets the limit × `max-instances` | accepted: the shared cap protects the bill |
| One shared cap for everyone | a flood from many machines switches Kestrel off for every customer until midnight UTC | per-customer quotas, edge blocking (Cloud Armor), outside this book |
| `/auth/start` isn't rate-limited | a script can fill the logs with sign-in codes | it never reveals whether an email exists, and costs no model call; a real email service would need a limit |
| Prices are typed in by hand | a price change makes the cap count wrongly | check them with each model change (chapter 28's release checklist) |
| Nothing tells you the cap was reached | you find out from customers | chapter 27: an alert on the log warning |
| A timed-out call isn't counted | if the provider charges for it, the total runs slightly low | small; the provider's own usage page is the final word |

## 9. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| Limiting anonymous visitors by cookie | a script just drops the cookie | their address, or require sign-in |
| Trusting the first `X-Forwarded-For` entry | the client wrote it | the entry your own front end added |
| Checking the cap after the call | the call that crosses it has already been paid | check before, and accept one call's overshoot |
| A cap kept in each instance's memory | each instance spends the cap | a shared total, changed atomically |
| Counting tokens with a local model's tokenizer | different models count differently | measure on the production model |
| Falling back to another model on every 429 | hides the problem, and may cost more | retry with backoff, and fall back only when the model is down |
| Leaving a `--no-traffic` experiment pinned | the next deploy gets no traffic | `update-traffic --to-latest`, then check |

## 10. Self-check

1. What does OWASP call the risk this chapter deals with, and what is denial of wallet?
2. Why does a question cost more for reading than for writing?
3. Using the table in section 2.1, about how many questions does $2 buy?
4. A bucket holds 3 and refills 6 a minute. You ask 3 questions at once, then a fourth straight away. How long must you wait?
5. Why are anonymous visitors limited by address, not by their cookie?
6. Why does Kestrel use the *last* `X-Forwarded-For` entry on Cloud Run?
7. With 2 instances, how many questions a minute can one person really ask?
8. Why does the gateway check the total before the call, not after?
9. Why is the spend cap shared across instances when the buckets aren't?
10. In the live burst, why did four requests get through instead of three?

<details>
<summary>Answers</summary>

1. LLM10:2025 Unbounded Consumption. Denial of wallet is making a service cost its owner so much that it becomes unaffordable, without breaking it.
2. Each question reads the system prompt, the tools and the retrieved passages, twice, but writes only a short answer.
3. 2 ÷ 0.00029 ≈ 6,900.
4. 10 seconds: one token every 60 ÷ 6 = 10 s.
5. A new anonymous cookie is free: a script can just not send it back, and be a new visitor every time.
6. Google's front end appends the address it saw. Anything before that was sent by the client and may be invented.
7. 12: 6 on each instance.
8. A call's cost is known only after it, and a started call can't be stopped. Checking first means at most one call's overshoot for each call in flight.
9. The cap protects the bill, so it must hold however many instances run. A per-instance bucket only lets one person through twice as often, which is cheap. A shared bucket would cost a database write on every request.
10. The first question started a new instance and took 13.7 seconds, long enough for the bucket to refill one token.

</details>

## Key terms

- **Unbounded consumption:** letting users consume an expensive resource without limit.
- **Denial of wallet:** an attack aimed at your bill rather than your uptime.
- **Token bucket:** a rate limit that allows a burst, then a steady rate.
- **429 and Retry-After:** "too many requests", and how long to wait.
- **X-Forwarded-For:** a header of addresses, where only the entries added by your own front end can be trusted.
- **Model gateway:** one wrapper every model call goes through, for pricing, caps and fallbacks.
- **Spend cap:** a hard daily limit on model spending, checked before each call.

## Sources

- OWASP GenAI Security Project, "LLM10:2025 Unbounded Consumption": https://genai.owasp.org/llmrisk/llm102025-unbounded-consumption/
- Sysdig Threat Research, "LLMjacking: Stolen Cloud Credentials Used in New AI Attack" (6 May 2024): https://sysdig.com/blog/llmjacking-stolen-cloud-credentials-used-in-new-ai-attack/
- OpenAI, "GPT-4o mini" model page, with prices: https://developers.openai.com/api/docs/models/gpt-4o-mini
- OpenAI, "Rate limits": https://developers.openai.com/api/docs/guides/rate-limits
- Google Cloud, "External Application Load Balancer overview", on the `X-Forwarded-For` header: https://docs.cloud.google.com/load-balancing/docs/https
- Google Cloud, "Rollbacks, gradual rollouts, and traffic migration" (Cloud Run): https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration
- MDN, "429 Too Many Requests": https://developer.mozilla.org/en-US/docs/Web/HTTP/Status/429
