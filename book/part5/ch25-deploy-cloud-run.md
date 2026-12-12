# 25 · Deploying to Cloud Run: a shared store, instance limits, a budget and teardown

> **In this chapter:** Kestrel goes live on Google Cloud Run, at a public URL. You'll learn:
>
> - **What a serverless platform does for you, and what it doesn't.** Cloud Run starts copies of your image when requests arrive and stops them when they don't. That changes where data can live and what a mistake can cost.
> - **A shared store.** Several copies of the service must see the same conversations, so they move from a SQLite file to Firestore. The two races chapter 23 left open (a return confirmed twice on two servers, two wrong sign-in codes at once) are closed with transactions.
> - **Cost guards.** A cap on how many copies can run, a budget that emails you, and a script that deletes everything. A real company's $72,000 bill shows why the cap matters more than the budget.
> - **What went wrong on the first real deploy.** Three things did, and each is a lesson.
>
> Kestrel gains `kestrel/storage_firestore.py`, `update_record` on every store, and `deploy/up.sh`, `deploy/budget.sh` and `deploy/down.sh`. Its health check moves to `/health`.
>
> **Code:** `git checkout ch25`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **Cloud Run** | Google's service that runs your container image and gives it a public HTTPS address. | `kestrel-7dbmlmlfha-uc.a.run.app` (this chapter's run; it's deleted in chapter 30) |
| **Serverless** | You don't manage machines: the platform starts and stops copies of your app as requests come and go. | Kestrel runs only while someone is asking. |
| **Instance** | One running copy of the image. | Up to 2 at once for Kestrel. |
| **Scale to zero** | With no requests, no instance runs, and you pay nothing for it. | `--min-instances=0`. |
| **Cold start** | The wait while a new instance starts, before it can answer. | Measured in section 8. |
| **Concurrency** | How many requests one instance handles at the same time. | 8 for Kestrel; Cloud Run's default is 80. |
| **Max instances** | The most instances that may run at once, however many requests arrive. | 2. |
| **Revision** | One deployed version of the service; each deploy makes a new one. | `kestrel-00003`. |
| **Firestore** | Google's document database: collections of documents, each a small set of fields. | `sessions`, `returns`, `actions`. |
| **Transaction** | A group of reads and writes that happens as one step: all of it, or none of it, with nobody else's write in between. | claiming a return action. |
| **Service account** | An identity for a program, with its own permissions. | `kestrel-run@…`, allowed to use Firestore and read its two secrets. |
| **Budget alert** | An email when spending passes a set amount. It does not stop anything. | $10 a month, emails at 50%, 90%, 100%. |
| **Teardown** | Deleting everything a deploy created. | `deploy/down.sh --yes`. |

## 1. The idea in one sentence

**On a platform that starts as many copies of your app as it likes, keep shared data in a shared database, cap the number of copies, and make deleting everything a single command.**

```mermaid
flowchart TB
    U(["customers"]) --> R["Cloud Run<br/>HTTPS, starts and stops instances"]
    R --> I1["instance 1"]
    R --> I2["instance 2<br/>(at most 2)"]
    I1 --> F[("Firestore<br/>sessions, returns, actions")]
    I2 --> F
    I1 --> SM["Secret Manager<br/>(read at start)"]
    I1 --> M["model API"]
    I2 --> M
```

*Figure: Kestrel on Cloud Run. In words: customers reach one HTTPS address. Cloud Run sends each request to one of at most two instances of Kestrel's image, starting them when needed and stopping them when idle. Both instances read and write the same Firestore database, so either can continue any conversation. Each gets its two secrets from Secret Manager when it starts, and calls the model API for answers.*

## 2. What changes on a serverless platform

### 2.1 Instances come and go

Until now Kestrel was one process on one computer, with its conversations in a SQLite file next to it. On Cloud Run:

- **An instance can stop at any moment** when it's idle. Its disk goes with it, so a SQLite file there would lose every conversation.
- **Two instances can run at once.** Ana's first message might go to one and her second to the other. If each had its own file, the second wouldn't know the first.
- **More requests start more instances**, automatically, up to a limit you set. That's what makes it cheap when idle and what makes a mistake expensive.

So the data moves to one database all instances share: Firestore. And the number of instances gets a firm limit.

### 2.2 What it costs, step by step

Cloud Run's price page (us-central1, the default "request-based" billing) charges, while an instance is handling requests:

- $0.000024 per vCPU-second;
- $0.0000025 per GiB-second of memory.

Kestrel's instance has 1 vCPU and 2 GiB of memory, so one second of it busy costs:

1. CPU: 1 × $0.000024 = $0.000024
2. Memory: 2 × $0.0000025 = $0.000005
3. Together: **$0.000029 a second.**

A question that keeps an instance busy for 10 seconds costs 10 × $0.000029 = $0.00029 in Cloud Run time. So 1,000 such questions cost about **$0.29**. That's before the free tier: each billing account gets 180,000 vCPU-seconds and 360,000 GiB-seconds a month free. The model's own charge for those questions comes on top. With a small model it's usually the larger part, and chapter 26 caps it.

**In plain words:** while nobody is asking, an instance that has scaled to zero costs nothing. The money is in busy time, and in the model calls.

## 3. A shared store: Firestore

### 3.1 The documents

`FirestoreStore` keeps everything `SQLiteStore` kept, as documents:

| Collection | Document id | What's in it |
|---|---|---|
| `sessions` | `sha256(owner):session_id` | the conversation, as the same JSON SQLite stored |
| `returns`, `handoffs` | `R-0001`, `H-0001` | the order, the reason, the time |
| `counters` | `returns`, `handoffs` | the last number used |
| `codes`, `actions` | as chapter 23 chose | sign-in codes (hashed) and returns waiting for Confirm |

The owner is part of a session's id, as chapter 23 made it, so someone else's session id finds a different document. The owner is *hashed*: document ids appear in the Cloud console and in logs, and an email address shouldn't.

### 3.2 The races chapter 23 left open

Chapter 23 noted two problems that only show up with more than one server:

1. **Two Confirm presses, on two instances, at the same moment.** Each reads the action, sees "pending", starts the return. Two returns.
2. **Two wrong sign-in codes, at the same moment.** Each reads "3 tries so far", each writes "4". One guess goes uncounted, and the 5-try limit becomes more.

Both are the same mistake: *read, decide, write* as three separate steps, with room for another server's write in between. Before fixing them, this chapter's tests reproduced both. Two store objects shared one database, and each was made to wait until both had read. The result: 2 returns from one action, and 1 counted attempt from 2 wrong codes.

### 3.3 The fix: one atomic step

Every store gains one method that reads, changes and writes a record as a single step:

```python title="kestrel/storage_firestore.py"
    def update_record(self, kind: str, key: str,
                      change: Callable[[dict | None], dict | None]) -> tuple[dict | None, dict | None]:
        """Read, change and write one record in a transaction: (before, after). None after deletes it.

        Firestore may run `change` more than once if another instance wrote the record meanwhile,
        so `change` must only compute, never act.
        """
        ref = self.client.collection(kind).document(key)

        def body(transaction):
            snap = ref.get(transaction=transaction)
            before = snap.to_dict() if snap.exists else None
            after = change(before)
            if after is None:
                transaction.delete(ref)
            else:
                transaction.set(ref, after)
            return before, after

        return self._transactional(body)(self.client.transaction())
```

The SQLite version does the same with `begin immediate`, which takes the database's write lock before reading.

Note the docstring's warning. If another instance changes the record while a transaction is running, Firestore runs the transaction again from the start. So the function passed in must only *compute* the new value. It must never start a return or send an email itself, or that would happen twice.

That shapes the fix for Confirm. The transaction doesn't run the return. It **claims** the action, moving it from `pending` to `running`. Only the request whose claim succeeded then runs the return:

```python title="kestrel/security/approval.py"
    def _claim(self, action_id: str, owner: str, status: str, text: str) -> tuple[dict | None, bool]:
        """Move a pending action to `status` in one atomic step, so only one request, on any server, wins.

        Returns (the record before, True) to the winner. Everyone else gets (what to show, False):
        None for someone else's or a missing action, else its current status and text.
        """
        def change(record: dict | None) -> dict | None:
            if record is None or record["owner"] != owner or record["status"] != "pending":
                return record  # unchanged
            return {**record, "status": status, "text": text}

        before, _ = self.store.update_record("actions", action_id, change)
        if before is None or before["owner"] != owner:
            return None, False
        if before["status"] != "pending":
            return {"status": before["status"], "text": before["text"] or "Still working on it."}, False
        return before, True
```

```mermaid
sequenceDiagram
    participant A as instance 1
    participant F as Firestore
    participant B as instance 2
    A->>F: claim A-f18d (pending?)
    B->>F: claim A-f18d (pending?)
    F-->>A: yes, now running
    F-->>B: no, it is running
    A->>A: start the return, R-0001
    A->>F: done, R-0001
```

*Figure: two Confirm presses on two instances. In words: both instances ask Firestore to claim the same action at the same moment. Firestore runs the two claims one after the other: the first finds it pending and marks it running, the second finds it already running and is told so. Only instance 1 starts the return, and records the result.*

The sign-in code check works the same way: comparing the code and counting the attempt is one `update_record`. Return numbers come from a counter document, increased inside a transaction, so two returns at once get R-0001 and R-0002, never the same number twice.

The barrier tests went from failing to passing, and the live run in section 7 repeated the Confirm race against the real Firestore.

## 4. Cost guards

### 4.1 What happened to Milkie Way

In 2020 the founder of a small startup, Milkie Way, wrote about testing a web crawler on Cloud Run, with Firebase's Firestore as its database. Their own post is offline now. The facts here come from a Russian translation of it published on Habr, and from a report by the Japanese site Gigazine (both listed in the sources).

- They had set a **budget of $7**.
- The crawler, by mistake, kept calling itself: each request started more requests, with nothing to stop the recursion.
- They had left Cloud Run's defaults: up to **1,000 instances**, each taking **80 requests at a time**.
- In about **two hours** the service made **116 billion Firestore reads and 33 million writes**.
- The bill came to almost **$72,000**. The budget alert arrived as an email. It didn't stop anything. They switched billing off by hand.
- They reported the incident to Google, and Google forgave the bill.

The post's own lesson, in the translation: had they chosen `max-instances=2`, the cost would have been **500 times lower**. With a concurrency of 1, they wouldn't even have noticed the bill.

### 4.2 Why the cap, not the budget, protects you

Do the arithmetic for a runaway loop:

1. Milkie Way's ceiling: 1,000 instances × 80 requests = **80,000 requests in flight at once**.
2. Kestrel's ceiling: 2 instances × 8 requests = **16**.
3. 80,000 ÷ 16 = **5,000 times less** that can happen at once.
4. Kestrel's worst case in Cloud Run time: both instances busy all day is 2 × 86,400 seconds × $0.000029 = **about $5 a day**. That's annoying, but not a company-ending bill.

```mermaid
flowchart TB
    L["a loop sends<br/>more and more requests"] --> C{"instances<br/>below 2?"}
    C -- "yes" --> RUN["start one"]
    C -- "no" --> Q["requests wait or fail"]
    RUN --> M["model calls"]
    M --> S{"spend cap<br/>(chapter 26)"}
    B["budget"] -. "emails, later" .-> YOU(["you"])
```

*Figure: what each guard can stop. In words: when a loop floods the service, the instance cap starts new copies only while fewer than 2 are running, and the extra requests wait or fail. The copies that run can still call the model, which is why chapter 26 adds a spend cap. The budget sits outside the path: it only sends you an email, after the fact.*

The two guards do different jobs:

| Guard | What it does | What it doesn't do |
|---|---|---|
| `--max-instances=2` | makes it *impossible* to run more than 2 copies | limit the model API's spending (each copy can still call the model) |
| A $10 budget | emails you at $5, $9 and $10 | stop anything; and billing data arrives with a delay |
| Kestrel's spend cap (chapter 26) | refuses model calls past a daily amount | exist yet |

**In plain words:** a budget is a smoke alarm. The instance cap is a fire door. You want both, and the alarm is no use alone.

### 4.3 The service's own identity

Cloud Run runs Kestrel as the service account `kestrel-run`, which may only:

- read and write Firestore (`roles/datastore.user`);
- write logs and traces (`roles/logging.logWriter`, `roles/cloudtrace.agent`);
- read **its own two secrets**, and no others (`roles/secretmanager.secretAccessor`, granted on each secret, not on the project).

If Kestrel were tricked into running something it shouldn't, those four permissions are all that something would have.

## 5. The scripts

### 5.1 One project, named twice

Every script starts with the same guard:

```bash title="deploy/lib.sh"
require_project() {
  local wanted="${KESTREL_GCP_PROJECT:-}" current
  [ -n "${wanted// /}" ] || die "set KESTREL_GCP_PROJECT to the project id to use"
  current="$(gcloud config get-value project 2>/dev/null || true)"
  [ "$current" = "$wanted" ] || die "gcloud is set to project '$current' but KESTREL_GCP_PROJECT is '$wanted'; run: gcloud config set project $wanted"
  PROJECT="$wanted"
  RUN_SA="$RUN_SA_NAME@$PROJECT.iam.gserviceaccount.com"
}
```

You name the project in `KESTREL_GCP_PROJECT`, and gcloud must already be set to the same one. A blank name never means "whatever is current". This matters most for `down.sh`: a teardown script that deletes in the wrong project is worse than none.

Every command that changes something is printed before it runs. With `DRY_RUN=1` (or `down.sh --dry-run`) it is only printed, so you can read the whole plan first.

### 5.2 Deploy

`deploy/up.sh` does five things, skipping any already done:

1. turns on the APIs Kestrel uses;
2. creates the two secrets. The model key is read from standard input, never from the command line, where it would land in your shell history. The session secret is made by `secrets.token_urlsafe(32)` and sent straight to Secret Manager, so no one ever sees it;
3. creates the Firestore database;
4. creates the `kestrel-run` account and grants it the four permissions above;
5. builds and deploys:

```bash title="deploy/up.sh"
run gcloud run deploy "$SERVICE" --source=. --region="$REGION" --project="$PROJECT" \
  --service-account="$RUN_SA" \
  --max-instances=2 --min-instances=0 --concurrency=8 --cpu=1 --memory=2Gi --timeout=60 \
  --set-secrets="OPENAI_API_KEY=kestrel-openai-key:$KEY_VERSION,KESTREL_SESSION_SECRET=kestrel-session-secret:$SESSION_VERSION" \
  --set-env-vars="$ENV_VARS" \
  --labels=app=kestrel --allow-unauthenticated --quiet
```

`--source=.` sends the repository (minus `.dockerignore`) to Cloud Build, which builds the chapter 24 `Dockerfile`. The secrets are pinned to version numbers, as chapter 24 explained. `--timeout=60` gives each request at most 60 seconds, above chapter 23's 45-second deadline.

### 5.3 Budget

`deploy/budget.sh` creates a monthly budget for the project (`KESTREL_BUDGET_USD`, default 10) with emails at 50%, 90% and 100%, and prints, every time, that a budget does not stop spending. Run it **before** the first deploy.

### 5.4 Teardown

`deploy/down.sh --yes` deletes the service, the two secrets, the service account and the images Cloud Build made. It touches nothing without `kestrel` in its name, except one thing: with `--delete-data` it also deletes the Firestore database, conversations and returns included. Without `--yes` it refuses, and `--dry-run --yes` lists what it would delete. The budget, which costs nothing, is left, and the script prints how to remove it.

On this chapter's project, `down.sh --dry-run --yes` listed eight commands and ran none: delete the service, delete the two secrets, remove the account's three project roles, delete the account, and delete the `kestrel` images. It then printed that it was keeping the Firestore database and the budget, and that the small bucket of source uploads Cloud Build made (`gs://PROJECT_cloudbuild`) is left too.

## 6. Build it

### 6.1 The tests

```text
uv run pytest -q tests/test_storage_firestore.py tests/test_races.py tests/test_deploy_scripts.py
```

- `test_storage_firestore.py` runs `FirestoreStore` against an in-memory stand-in for the Firestore client (`tests/fakes/firestore.py`). It checks round trips, that a foreign session is empty, and that 20 returns started at once get 20 different numbers.
- `test_races.py` reproduces the two races with two store objects on one database.
- `test_deploy_scripts.py` runs the three scripts with a fake `gcloud` on the `PATH` that records every call and changes nothing. It checks that:
  - the scripts refuse a blank or mismatched project;
  - `down.sh` needs `--yes`, and a dry run deletes nothing;
  - no secret ever appears in a command line;
  - the deploy has `--max-instances=2` and pinned secret versions;
  - the budget has three alerts.

The stand-in for Firestore can't prove the *real* transactions work. Only the live run in section 7 does that.

### 6.2 Deploy it yourself

You need a Google Cloud project with billing on, and gcloud signed in (`gcloud auth login`). Then:

```text
gcloud config set project YOUR-PROJECT
KESTREL_GCP_PROJECT=YOUR-PROJECT bash deploy/budget.sh
DRY_RUN=1 KESTREL_GCP_PROJECT=YOUR-PROJECT KESTREL_MODEL=gpt-4o-mini bash deploy/up.sh < /dev/null
KESTREL_GCP_PROJECT=YOUR-PROJECT KESTREL_MODEL=gpt-4o-mini bash deploy/up.sh < ~/.kestrel-openai-key
```

The key file is one line holding your key. Make it with `chmod 600`, outside the repository. When you're done, run `KESTREL_GCP_PROJECT=YOUR-PROJECT bash deploy/down.sh --yes`.

## 7. Walk-through: the first real deploy

This is what happened when this chapter's code was first deployed, in order. Three things went wrong. None of them would have shown up in the tests alone.

**Attempt 1: it stopped without a word.** The APIs were turned on, then the script ended with exit code 1 and no message. The key file had been made with `printf '%s'`, which writes no newline at the end. `read` returns "failure" when the input ends without a newline, even though it has read the line. Under `set -e`, a failure ends the script, silently. Two fixes, each with a test written first:

- `read -r key || true`, because the key has been read even when `read` says otherwise;
- every script now traps errors and says which line it stopped at. It names the line, not the command, so no value can leak into the message.

**Attempt 2: the container wouldn't start.** This time everything was created: the secrets, Firestore, the service account. Cloud Build built the image, the first real build of the chapter 24 `Dockerfile`. Then:

```text
ERROR: (gcloud.run.deploy) The user-provided container failed to start and listen on the port
defined provided by the PORT=8080 environment variable within the allocated timeout.
```

The container's own log said why:

```text
error: Failed to initialize cache at `/home/kestrel/.cache/uv`
  Caused by: failed to create directory `/home/kestrel/.cache/uv`: Permission denied (os error 13)
```

The image's user had been made with `--no-create-home`, and the start command, `uv run`, wants a cache in the user's home. Chapter 24's simulation ran the `RUN` steps but couldn't run `USER`, and said so. This is what that gap hid. The fix: start the program straight from the image's environment (`/app/.venv/bin/kestrel serve`), which needs nothing writable, give the user a home anyway, and set `HF_HUB_OFFLINE=1`, because the models are already in the image. Cloud Run kept no broken version serving: a revision that doesn't start never gets traffic.

**Attempt 3: deployed, but the health check said 404.** The deploy finished in 2 minutes 39 seconds, build included. Then:

```text
$ URL=...   # the address up.sh printed: kestrel-7dbmlmlfha-uc.a.run.app here
$ curl $URL/healthz
<title>Error 404 (Not Found)!!1</title> ... The requested URL /healthz was not found on this server.
```

That page is Google's, not Kestrel's, and it came back in 0.08 seconds. The request never reached the container. Cloud Run's known-issues page explains: "To prevent conflicts with reserved paths, we recommend avoiding all paths that end in `z`." `/healthz`, a common name for health checks, ends in `z`. Kestrel now answers `/health` too:

```text
$ curl $URL/health
{"ok":true,"version":"5172c8d","prompt":"system@v4"}
```

**Then the checks, on the live service:**

| Check | Result |
|---|---|
| A policy question, not signed in | `search_docs`, then "You can return a tent within 30 days, but it must be clean and dry… [returns#used-items]", in 12.0 s |
| Sign-in | `/auth/start` gave its one answer for every email. The code was read from the log with `gcloud logging read`. `/auth/verify` signed Ana in, and the same code a second time got 401. |
| An order question, as Ana | `lookup_order`, then "Your order K-1001… has been delivered on November 10, 2026", in 1.7 s |
| A stranger with Ana's session id | `/history` returned `{"messages":[]}`. Continuing it, the model said "You haven't asked a question yet." Ana still saw her own messages. |
| A return, with Confirm pressed twice at once | one request got "Return R-0001 started", the other "Still working on it". A third press got R-0001 again, and a stranger got 404. |
| Firestore, read directly | one return (R-0001) and the counter at 1. Session `s-e307619023abc9b6` appears **twice**, under two different owner hashes: Ana's conversation and the stranger's separate, new one. |
| The service's settings | max instances 2, min 0, concurrency 8, timeout 60 s, account `kestrel-run`, both secrets pinned to version 1 |

The first policy question took 12 seconds because that instance was answering its first question. It loaded the search index and the reranker into memory, then called the model twice. Later questions took 1–2 seconds.

![Kestrel's chat page on Cloud Run, at phone width, answering a question about a winter sleeping bag](../assets/ch25/live-phone.png)

*Figure: the chat page served from Cloud Run, on a 390-pixel-wide phone screen. In words: a visitor who isn't signed in asked "Do you sell a sleeping bag for winter camping?" and Kestrel replied, in 1.5 seconds, that there is no specific winter bag but the Aspen -5 sleeping bag could suit colder temperatures. The answer is a little muddled, and it's shown as the model gave it: deploying changes where Kestrel runs, not how well it answers.*

## 8. Cold starts and `--min-instances`

### 8.1 What a cold start costs in time

With `--min-instances=0`, an idle Kestrel has no instance at all. The next request has to wait while Cloud Run starts one. Measured on this chapter's service after 25 idle minutes:

```text
health [200] 6.691542s          <- the first request, which started an instance
health again [200] 0.095323s    <- the same instance, now running
first chat 13.8s                <- that instance's first question
second chat 3.2s
```

The service's log shows the steps:

```text
00:26:33.730  Starting new instance. Reason: AUTOSCALING ...
00:26:40.139  INFO:     Uvicorn running on http://0.0.0.0:8080 (Press CTRL+C to quit)
00:26:40.139  Default STARTUP TCP probe succeeded after 1 attempt for container "kestrel-1" on port 8080.
```

So, step by step:

1. **Starting the instance:** 00:26:40.139 − 00:26:33.730 = **6.4 s**, to fetch the secrets, start the container, load Python and the app, and open the port.
2. **The first question:** 13.8 s. The search index and the reranker are loaded into memory only when they're first needed (chapter 23 builds the retriever once, lazily), and then the model is called twice.
3. **After that:** 1–3 s a question, mostly the model.

A customer who arrives at a cold Kestrel waits about 6 s before anything happens, and about 20 s for their first answer. Chapter 23's streaming helps a little: "Searching our policies…" appears as soon as the model asks for a search, before the index has finished loading.

### 8.2 What keeping one instance warm costs in money

`--min-instances=1` keeps one instance running all the time, so nobody waits for a start. Cloud Run charges a kept-warm instance a lower "idle" price when it isn't handling requests: $0.0000025 per vCPU-second and $0.0000025 per GiB-second. For a month of 30 days:

1. Seconds in the month: 30 × 86,400 = 2,592,000.
2. CPU: 1 vCPU × 2,592,000 × $0.0000025 = **$6.48**.
3. Memory: 2 GiB × 2,592,000 × $0.0000025 = **$12.96**.
4. Together: **about $19.44 a month**, before the free tier, just to be ready.

That is nearly twice this chapter's $10 budget, to save a quiet shop's occasional visitor about 6 seconds, plus the 10-second first-question load that warming wouldn't fix by itself. For a demo, `--min-instances=0` is the right choice. A real shop with steady traffic would have warm instances anyway, and might pay for one more during opening hours.

**In plain words:** scale to zero trades the first visitor's patience for an idle bill of zero. Kestrel takes that trade, and loading the index at start-up (rather than at the first question) is the cheaper way to shorten the wait.

## 9. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| Nothing limits model spending | each of the 2 instances can still call the model as fast as requests arrive | chapter 26: rate limits and a daily spend cap |
| Sign-in codes are read from the logs | real customers can't sign in; anyone who can read the logs can sign in as anyone | a real shop adds an email service; logs are access-controlled meanwhile |
| An action stuck at "running" | if an instance dies between claiming a return and finishing it, the action stays "Still working on it." | an operator checks; chapter 29 practises incidents |
| The first question on a new instance loads the index | a cold visitor waits about 20 s for a first answer | load it at start-up (chapter 28's release checks include it) |
| No alerting on errors or latency | you learn about problems from customers | chapter 27 |
| Every deploy goes straight to all traffic | a bad version reaches everyone at once | chapter 28: staged releases |

## 10. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| Leaving `max-instances` at the platform default | a loop or a crowd can run hundreds of copies | set it to what you can afford: here, 2 |
| Treating a budget as a limit | it only emails, and late | a hard cap, plus an app-level spend cap |
| Keeping data on an instance's disk | it disappears when the instance stops, and other instances can't see it | a shared database |
| Read, decide, write as three steps | two servers can both act on the same "pending" | one transaction, and only the winner acts |
| Side effects inside a transaction function | the database may run it again | compute in the transaction, act after it succeeds |
| A health check at `/healthz` on Cloud Run | Google's front end answers it, so it never reaches you | `/health` |
| A teardown script that uses "the current project" | deletes in whichever project gcloud happens to point at | name the project and check it matches |
| A secret typed into a command line | lands in shell history and process lists | read it from standard input |

## 11. Self-check

1. Why can't Kestrel keep its SQLite file on Cloud Run?
2. What does "read, decide, write" have to do with two returns from one Confirm?
3. Why must the function passed to `update_record` never start the return itself?
4. Milkie Way's ceiling was 1,000 instances × 80 requests; Kestrel's is 2 × 8. How many times fewer requests can Kestrel run at once?
5. A $10 budget is set. What happens when spending reaches $10?
6. What does one second of a busy Kestrel instance cost, and how is that worked out?
7. Why does `down.sh` refuse to run when `KESTREL_GCP_PROJECT` doesn't match gcloud's project?
8. On the first deploy, why did the script stop without a message?
9. Why did `/healthz` return 404 in 0.08 seconds?
10. In the Firestore check, why does one session id appear under two documents?

<details>
<summary>Answers</summary>

1. An instance's disk disappears when it stops, and other instances can't see it, so conversations would be lost or split.
2. Two instances each read "pending", each decide to start the return, each write. One transaction that claims the action lets only one of them win.
3. Firestore may run it more than once when another instance writes meanwhile, so it must only compute the new value. The return starts after the claim succeeds.
4. 80,000 ÷ 16 = 5,000 times fewer.
5. You get an email. Nothing stops. Billing data also arrives with a delay.
6. $0.000029: 1 vCPU × $0.000024, plus 2 GiB × $0.0000025.
7. So a teardown can never delete in a project you didn't mean. A blank or different name refuses.
8. The key file ended without a newline, so `read` returned failure, and `set -e` ended the script. Now `read` is allowed to "fail" there, and every script names the line it stopped at.
9. Cloud Run's front end reserves paths ending in `z` and answered it itself. The request never reached Kestrel.
10. The document id is the owner's hash plus the session id. The stranger's request made a new, empty conversation under the stranger's own hash, and never touched Ana's.

</details>

## Key terms

- **Serverless:** a platform starts and stops copies of your app as requests come and go.
- **Instance:** one running copy of a container image.
- **Scale to zero:** no instances, and no cost, when there are no requests.
- **Cold start:** the time a new instance takes before it can answer.
- **Max instances:** a hard limit on how many copies can run.
- **Transaction:** reads and writes done as one step, with no one else's write in between.
- **Claim:** atomically moving work from "pending" to "mine", so only one worker does it.
- **Budget alert:** an email about spending, not a limit.
- **Teardown:** deleting everything a deploy made.

## Sources

- Sudeep Chauhan, "We Burnt $72K testing Firebase + Cloud Run and almost went Bankrupt" (Milkie Way, December 2020), original post, no longer online (it was at blog.tomilkieway.com/72k-1)
- The same post in Russian translation, Habr (11 December 2020): https://habr.com/en/articles/532624
- Gigazine, report on the Milkie Way bill (11 December 2020): https://gigazine.net/gsc_news/en/20201211-google-firebase-72k-burn
- Google Cloud, "Cloud Run pricing": https://cloud.google.com/run/pricing
- Google Cloud, "Set maximum instances" (Cloud Run): https://cloud.google.com/run/docs/configuring/max-instances
- Google Cloud, "Set minimum instances" (Cloud Run): https://cloud.google.com/run/docs/configuring/min-instances
- Google Cloud, "Known issues" (Cloud Run), on paths ending in `z`: https://cloud.google.com/run/docs/known-issues
- Google Cloud, "Deploy services from source code": https://cloud.google.com/run/docs/deploying-source-code
- Google Cloud, "Create, edit, or delete budgets and budget alerts": https://cloud.google.com/billing/docs/how-to/budgets
- Google Cloud, "Transactions and batched writes" (Firestore): https://cloud.google.com/firestore/docs/manage-data/transactions
