# 28 · Versioning and safe releases

> **In this chapter:** a change to Kestrel stops going straight to every customer. You'll learn:
>
> - **Why "deploy" and "release" are different steps.** A new version can run, at its own address, before any customer reaches it.
> - **A canary release.** The new version is smoke-tested with five fixed questions, then given 10% of the traffic, then all of it, or none.
> - **A rollback that never guesses.** One command puts all the traffic back on the version that served before.
> - **Releases from CI without a key file.** GitHub Actions signs in to Google Cloud with a short-lived identity, locked to one repository and one branch.
>
> And the live run: a release that quietly stopped citing its sources is caught before any customer sees it.
>
> Kestrel gains `deploy/release.sh`, `kestrel smoke`, a warm start, `deploy/wif.sh`, and `.github/workflows/deploy.yml`.
>
> **Code:** `git checkout ch28`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **Release** | Letting customers reach a new version. Deploying puts it on the platform, and releasing sends traffic to it. | `release.sh canary 10` |
| **Revision** | One deployed version on Cloud Run. Old ones are kept, so you can go back. | `kestrel-v-52748c1-053238` |
| **Traffic split** | How the requests are shared between revisions. | 90% old, 10% new |
| **Tag** | A name for one revision, with its own address that only you use. | `canary---kestrel-….run.app` |
| **Smoke test** | A few quick checks that a new version basically works, before anything else. | five fixed questions |
| **Canary** | A new version given a small share of real traffic first, so a problem reaches few people. | 10% |
| **Promote** | Give the canary all the traffic. | `release.sh promote` |
| **Rollback** | Send all the traffic back to the version that served before. | `release.sh rollback` |
| **Warm start** | Doing a new instance's slow first work before it takes requests. | one search at start-up |
| **Workload Identity Federation** | A way for a CI job to act in Google Cloud on the strength of a short-lived signed token, with no stored key. | `deploy/wif.sh` |

## 1. The idea in one sentence

**Run every new version at its own address first, check it with questions it must answer properly, give it a small share of customers, and keep a one-command way back.**

```mermaid
flowchart TB
    N["new version"] --> D["deploy: no traffic,<br/>tag canary"]
    D --> S{"smoke test:<br/>5 questions pass?"}
    S -- "no" --> X["stop: nobody<br/>ever saw it"]
    S -- "yes" --> C["10% of customers"]
    C --> W{"signals look<br/>normal? (ch. 27)"}
    W -- "yes" --> P["promote: 100%"]
    W -- "no" --> R["rollback: 100% back<br/>to stable"]
```

*Figure: a release in steps. In words: a new version is deployed with no traffic, at its own tagged address. The smoke test asks it five questions. If any fail, the release stops, and no customer ever reached it. If all pass, it gets 10% of customers. Then you watch chapter 27's signals: if they look normal, you promote it to everyone, and if not, you roll back to the version tagged stable.*

## 2. Every change is a bet

Until now, every `deploy/up.sh` sent the new version to every customer at once. If it was broken, everyone met the breakage, and getting out meant deploying again and hoping.

### 2.1 What happened at CrowdStrike

On 19 July 2024, CrowdStrike released a content update for its Falcon security sensor. Its own review says what went wrong: "The sensor expected 20 input fields, while the update provided 21 input fields," and the mismatch "resulted in an out-of-bounds memory read, causing a system crash." The update went out at 04:09 UTC and was reverted at 05:27 UTC. Microsoft estimated that it "affected 8.5 million Windows devices".

Seventy-eight minutes was enough, because the update reached every machine that was online in that window. The root cause analysis lists six findings. Finding 6 is titled "Template Instances should have staged deployment":

> Each Template Instance should be deployed in a staged rollout. […] New Template Instances that have passed canary testing are to be successively promoted to wider deployment rings or rolled back if problems are detected.

That is this chapter, in one sentence from someone who learned it the hard way. A support assistant can't crash anyone's computer. But a prompt change that makes it invent policies, or stop citing them, reaches every customer just as fast.

### 2.2 What a canary buys, step by step

Say Kestrel answers 600 questions an hour, and a bad version takes 30 minutes to notice:

1. **All at once:** 600 × 0.5 = **300 bad answers**.
2. **A 10% canary:** 600 × 0.10 × 0.5 = **30 bad answers**, ten times fewer.
3. **A smoke test that catches it first:** **0**. The bad version is found at its own address, before it gets any traffic.

**In plain words:** the smoke test catches what you thought to check, the canary limits the damage from what you didn't, and the rollback ends it.

## 3. Revisions, tags and traffic

Each Cloud Run deploy makes a new **revision** and keeps the old ones. The service's **traffic** setting says which revisions get requests, in what shares. Normally it's "100% to the latest". Chapter 26 met the catch: deploy with `--no-traffic`, and the setting becomes "100% to *this named* revision" until you change it back.

A **tag** gives a revision its own address: `canary---kestrel-….run.app` reaches the tagged revision whatever the traffic split says. That's how a new version can run, and be tested over the internet, while customers never reach it.

## 4. `release.sh`: canary, promote, rollback

### 4.1 Canary

`bash deploy/release.sh canary 10` does four things, in this order:

1. **Remember what serves now.** It tags the revision with the most traffic `stable`. Rollback will need it.
2. **Deploy with no traffic,** tagged `canary`, with every guard from `up.sh` (the deploy command now lives in `deploy/lib.sh`, shared by both).
3. **Smoke-test the canary address.** If any question fails, it stops here:

```bash title="deploy/release.sh"
    echo "== 3. Smoke test: five questions it must answer properly"
    if [ "${DRY_RUN:-0}" = 1 ]; then echo "+ $SMOKE $canary"
    elif ! $SMOKE "$canary"; then
      die "smoke test failed: traffic was NOT shifted. $serving still serves everyone. Fix it, or look at $canary"
    fi
```

4. **Give it 10%** of the traffic. Now watch chapter 27's signals: errors, chats that didn't finish, latency, cost.

### 4.2 Promote and rollback

`promote` sends 100% to the revision tagged `canary`, by name. (At the tag `ch28` it used `--to-latest`. The book's final review found why that's unsafe: "latest" means the newest revision that's *ready*, which may not be the canary that passed its smoke test. Since then, `promote` names the canary, and refuses one that has no traffic, because its smoke test failed. Take `deploy/release.sh` from the branch's latest commit.) `rollback` sends 100% back to the revision tagged `stable`, read from the service's own description:

```bash title="deploy/release.sh"
  rollback)
    require_project
    stable="$(from_service stable)"
    [ -n "$stable" ] || die "no revision is tagged stable; list them with: gcloud run revisions list --service=$SERVICE --region=$REGION"
    run gcloud run services update-traffic "$SERVICE" --region="$REGION" --project="$PROJECT" \
      --to-revisions="$stable=100" --quiet
    echo "All traffic is back on $stable."
    ;;
```

Why a tag, and not "the revision before this one"? Kestrel's own history shows the trap. The revision before the ch28 releases was `kestrel-00007`, but the one before *that*, `kestrel-00006`, came right after chapter 26's experiment, and `kestrel-00005` was the experiment itself: a revision with a $0.001 spending cap. "The previous revision" is a guess about history. A tag set at release time is a fact. And if no revision is tagged, rollback refuses rather than picking one.

## 5. The smoke test

`kestrel smoke URL` asks five fixed questions from `evals/smoke.jsonl`, all about the shop's policies. Each must:

- come back with HTTP 200 and a finished answer;
- cite at least one passage (chapter 11's rule: every policy fact has a source);
- contain no email address (these are anonymous questions, so any email is someone else's);
- take less than 30 seconds.

```python title="kestrel/ops/smoke.py"
    for case in cases:
        body = {"session_id": None, "message": case["question"]}
        started = clock()
        status, text, retry_after = post("/chat", body)
        if status == 429:  # Kestrel rate-limits us like anyone else (chapter 26): wait as told, once
            sleep(float(retry_after or 10))
            started = clock()  # the budget is for answering, not for waiting our turn
            status, text, retry_after = post("/chat", body)
```

The `429` lines came from the live run. The first smoke test failed on question 4 with `HTTP 429`: chapter 26's rate limit allows 3 questions in a row from one address, and the smoke test is just another address. So it now waits as long as the `Retry-After` header says, once, like a well-behaved client.

These are chapter 14's code graders, cut down to what can be checked in seconds against a live address. The full evaluation suite still runs in CI on every change. The smoke test asks something narrower: *is this deployment the code we tested, wired up correctly?*

A smoke question must be one the good version passes *every time*. The first set included "What does shipping to Canada cost?". Kestrel only ships within the UK, so the right answer is "we don't ship there", and the prompt allows an uncited "I couldn't find that". The good release failed on it once. It was replaced with "How much is express delivery?", whose answer is plainly in the documents. After that, it was cited three times out of three, and the whole smoke test passed twice in a row. A smoke test that sometimes fails a good release teaches people to ignore it.

## 6. A warm start

Chapter 27's cold trace showed that a new instance's first search took 6.3 s, because the embedding and reranking models load on first use. A canary is always a new instance, and so is every instance Cloud Run adds when traffic grows.

So Kestrel now does that work before taking requests:

```python title="kestrel/web/app.py"
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Chapter 28: warm the instance before it takes traffic. Building the retriever is quick;
        # the models load on the first search (chapter 27's cold trace), so run one search here.
        # Uvicorn opens the port only after this, and Cloud Run waits for the port.
        if settings.warm:
            with tracer.start_as_current_span("warm"):
                shared_retriever().search("returns policy", k=1)
        yield
```

It's on by default in production (`KESTREL_WARM`). It doesn't make the first customer after a quiet spell wait less: they still wait for the instance to start, and now for the warm-up too. What it does is move the slow work to before the instance is ready. A new instance added during busy times, or a canary, starts warm, and no customer is sent to it until then.

### 6.1 What it measured live

Each new instance now has a `warm` span at start-up. The three instances started during this chapter's releases took **4,589**, **5,680** and **5,895 ms** to warm, inside which building the retriever took 51 to 84 ms. That's chapter 27's 6.3 s first search, moved to before any customer arrives.

The first smoke question to each brand-new canary took 4.9 and 6.4 s, against 2.0 to 2.6 s for the next four. So the first request still pays something. Chapter 27 also left a 4.5 s gap in its cold trace that no span covered, and this chapter added spans for loading and saving the conversation to find it. They took 35 and 39 ms: not there.

The plan was to settle it with one more cold trace: leave Kestrel idle for 21 minutes, then ask. The answer took 2.4 s, with no new `warm` span. Cloud Run had kept the instance alive the whole time. Instances stay around for a while after their last request, and how long isn't promised. The measurement wasn't cold, so it settles nothing. Chapter 29's game day found the missing time on a fresh instance.

## 7. Releases from CI, without a key

`.github/workflows/deploy.yml` can run the same release from GitHub Actions. It runs the full `ci` checks first (the tests, the evaluation gate, the attack gates), then `release.sh canary 10`. It runs when you start it by hand, or on every push to `main` once the repository variable `DEPLOY_ENABLED` is `true`. It's off until you turn it on. The book's run left it off.

To act in Google Cloud, the workflow needs an identity. The easy way is a service account **key file** stored as a GitHub secret, and that is exactly the kind of long-lived secret chapter 24 kept out of the image. A leaked key works from anywhere, for anyone, until someone notices and revokes it.

**Workload Identity Federation** replaces the key. For each run, GitHub issues a short-lived token, signed by GitHub, that says which repository and branch the run came from. Google checks the signature and a condition, and only then lets the run act as one service account, for that run only:

```mermaid
sequenceDiagram
    participant W as workflow run
    participant G as GitHub
    participant S as Google STS
    participant C as Cloud Run
    W->>G: my identity token, please
    G-->>W: signed, repo and branch inside
    W->>S: this token, to act as kestrel-deployer
    S->>S: check signature, repo, branch
    S-->>W: a token that expires in an hour
    W->>C: release.sh canary 10
```

*Figure: a workflow run signing in without a key. In words: the run asks GitHub for its identity token, which GitHub signs and fills with the repository and branch. The run hands it to Google's token service, asking to act as the kestrel-deployer account. Google checks the signature, the repository and the branch, then returns a token that expires within an hour. The run uses it to release.*

`deploy/wif.sh` creates the pool, the provider and the deployer account. The provider's condition is the lock:

```text
assertion.repository=='krishankant/agentbook' && assertion.ref=='refs/heads/main'
```

A fork, another repository, or a branch other than `main` gets nothing. The deployer gets only what a deploy from source and a traffic change need. It may start Kestrel as `kestrel-run`, and act as nothing else. The tests check the condition, and that no key is ever created. Setting it up for real is an outward-facing change to the project and to the GitHub repository, so it waits for the shop's owner to decide. For this book, the answer was: not yet. If you do run it, `deploy/down.sh` deletes the deployer, its roles, the provider and the pool along with everything else. (That came from the book's final review: at the tag `ch28`, `down.sh` left them behind.)

## 8. Walk-through: the release that stopped citing

The bad release was made on purpose, on a local branch that was never pushed or merged. A "shorter, friendlier" prompt, `system@v5`, of the kind that looks like an improvement in review:

```text
- Answer questions about returns, shipping, warranty and sizing quickly and confidently, in one or two short sentences.
```

It replaced two rules from `system@v4`: search the documents first, and cite every policy fact. Nothing in it is wrong as English. It just no longer says the thing that keeps Kestrel honest.

**Before:** 100% of traffic on `kestrel-00007`.

**`release.sh canary 10`** from that branch:

```text
== 1. Remember what serves now, so rollback knows where to go
+ gcloud run services update-traffic kestrel --region=us-central1 --project=kestrel-agentbook-ec61 --update-tags=stable=kestrel-00007-fj2 --quiet
== 2. Deploy the new version with no traffic, at its own address
Service [kestrel] revision [kestrel-v-476238d-052045] has been deployed and is serving 0 percent of traffic.
== 3. Smoke test: five questions it must answer properly
FAIL smoke-1 5.6s no citation
FAIL smoke-2 1.4s no citation
FAIL smoke-3 3.1s no citation
FAIL smoke-4 0.1s HTTP 429
FAIL smoke-5 3.2s no citation
smoke: 0/5 passed at https://canary---kestrel-7dbmlmlfha-uc.a.run.app
deploy: smoke test failed: traffic was NOT shifted. kestrel-00007-fj2 still serves everyone. Fix it, or look at https://canary---kestrel-7dbmlmlfha-uc.a.run.app
```

(Trimmed of gcloud's progress lines.) Four answers had no citation. The model answered from what it thought it knew, quickly and confidently, as asked. The fifth was the rate-limit problem from section 5, found and fixed in the same run.

**After:** the traffic hadn't moved (the service's traffic list, from `gcloud run services describe`, one revision per line):

```text
100 kestrel-00007-fj2 stable
0   kestrel-v-476238d-052045 canary
```

No customer ever reached the bad version.

**Then the good release**, from the real branch. After the two smoke fixes from section 5, it ran:

```text
PASS smoke-1 4.9s
PASS smoke-2 2.3s
PASS smoke-3 2.0s
PASS smoke-4 2.6s
PASS smoke-5 2.4s
smoke: 5/5 passed at https://canary---kestrel-7dbmlmlfha-uc.a.run.app
== 4. Give it 10% of the traffic
```

And then each step, with `/health` showing which version answered (`version` is the git commit):

```text
=== at canary 10
90 kestrel-00007-fj2 stable
10 kestrel-v-52748c1-053238 canary
=== after promote
100 kestrel-v-52748c1-053238 canary (latest)
{"ok":true,"version":"52748c1","prompt":"system@v4","model":"gpt-4o-mini"}
=== after rollback
100 kestrel-00007-fj2 stable
{"ok":true,"version":"aac6c2e","prompt":"system@v4"}
=== after promote again
100 kestrel-v-52748c1-053238 canary (latest)
```

(Revisions with 0% are left out after the first block.) The rollback's `/health` has no `model` field. That's the old version answering, from before this chapter added it: the most direct proof that the traffic really went back.

## 9. Build it

```text
uv run pytest -q tests/test_smoke.py tests/test_deploy_scripts.py
```

- `test_smoke_fails_on_missing_citation`, `test_smoke_fails_on_foreign_pii` (a release with the guard turned off), `test_smoke_fails_on_http_error`, `test_smoke_fails_when_too_slow`, and `test_smoke_waits_out_its_own_rate_limit`.
- `test_release_never_shifts_traffic_when_smoke_fails`, `test_canary_tags_stable_deploys_without_traffic_smokes_then_shifts` (checking the order of the steps), and `test_rollback_targets_the_revision_tagged_stable`.
- `test_wif_condition_pins_repo_and_branch`, and `test_deploy_workflow_is_gated_and_keyless`.
- `test_warm_start_runs_one_search_before_serving`.

To release:

```text
KESTREL_GCP_PROJECT=YOUR-PROJECT KESTREL_MODEL=gpt-4o-mini KESTREL_PRICE_IN=0.15 KESTREL_PRICE_OUT=0.60 \
  bash deploy/release.sh canary 10
KESTREL_GCP_PROJECT=YOUR-PROJECT bash deploy/release.sh promote     # or: rollback
```

## 10. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| Promoting is a person's decision | someone has to watch the signals and decide | automatic promotion on healthy signals is possible, once you trust the signals |
| The smoke questions are all anonymous | a broken sign-in flow passes | the tests cover it; a live check would need a test customer |
| The canary shares the database | a version that writes bad data does it at 10% too | a database change needs its own plan: write both ways first, then switch |
| A release made with `up.sh` doesn't set `stable` | rollback could go further back than you meant | release with `release.sh` only |
| WIF and the workflow are off | releases run from a laptop | turn on when the shop's owner decides |

## 11. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| Deploying straight to 100% | every customer meets the breakage | deploy with no traffic, test, then shift |
| Rolling back to "the previous revision" | the previous one may be an experiment | tag the revision that served, and roll back to the tag |
| A smoke test that sometimes fails good releases | people learn to skip it | only questions the good version always passes |
| A smoke test that trips your own rate limit | a good release looks broken | respect `Retry-After` |
| A prompt change treated as harmless | it changes behaviour as much as code does | same release steps for prompts as for code |
| A service account key in CI secrets | works for anyone who copies it, until revoked | Workload Identity Federation, locked to repo and branch |
| Forgetting a `--no-traffic` deploy pins traffic | the next deploy gets no customers | promote or `--to-latest`, then check |

## 12. Self-check

1. What's the difference between deploying and releasing?
2. In CrowdStrike's root cause analysis, what does finding 6 say?
3. With 600 questions an hour and 30 minutes to notice, how many bad answers does a 10% canary save, compared with releasing to everyone?
4. How can a revision with 0% of the traffic be tested over the internet?
5. Why does rollback use a `stable` tag instead of "the revision before"?
6. What four things must each smoke answer pass?
7. Why did the first live smoke test fail question 4?
8. Why was the Canada question removed from the smoke test?
9. What does the warm start change, and what doesn't it change? Why didn't the 21-minute idle test measure a cold start?
10. What stops a workflow in someone's fork from releasing to Kestrel's project?

<details>
<summary>Answers</summary>

1. Deploying puts a new version on the platform. Releasing sends customers to it.
2. "Each Template Instance should be deployed in a staged rollout": canary testing first, then wider rings, or a rollback if problems appear.
3. All at once: 300. A 10% canary: 30. It saves 270.
4. Its tag gives it its own address, which reaches it whatever the traffic split is.
5. The revision before might be an experiment. The tag records what actually served before the release.
6. HTTP 200 with a finished answer, at least one citation, no email address, and under 30 seconds.
7. Kestrel's own rate limit: 3 questions in a row from one address, and the smoke test is one address.
8. Its honest answer ("we only ship within the UK") may rightly come without a citation, so a good release could fail it.
9. New instances do the slow model loading before they take requests. The first customer after a quiet spell still waits for the instance to start. Cloud Run kept the idle instance alive for the whole 21 minutes, so the request wasn't cold.
10. The provider's condition: the token must say repository `krishankant/agentbook` and branch `refs/heads/main`.

</details>

## Key terms

- **Release:** letting customers reach a new version.
- **Revision and tag:** a kept version on Cloud Run, and a name that gives it its own address.
- **Canary:** a small share of real traffic for a new version first.
- **Smoke test:** quick checks that a deployment basically works.
- **Promote and rollback:** all traffic to the new version, or back to the stable one.
- **Warm start:** doing slow first-time work before taking requests.
- **Workload Identity Federation:** short-lived, signed identity for CI, with no key.

## Sources

- CrowdStrike, "External Technical Root Cause Analysis — Channel File 291" (6 August 2024): https://www.crowdstrike.com/wp-content/uploads/2024/08/Channel-File-291-Incident-Root-Cause-Analysis-08.06.2024.pdf
- CrowdStrike, "Falcon Content Update Remediation and Guidance Hub", with the preliminary post incident review: https://www.crowdstrike.com/falcon-content-update-remediation-and-guidance-hub/
- David Weston, "Helping our customers through the CrowdStrike outage" (Microsoft, 20 July 2024): https://blogs.microsoft.com/blog/2024/07/20/helping-our-customers-through-the-crowdstrike-outage/
- Google Cloud, "Rollbacks, gradual rollouts, and traffic migration" (Cloud Run): https://cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration
- Google Cloud, "Workload Identity Federation": https://cloud.google.com/iam/docs/workload-identity-federation
- GitHub, "About security hardening with OpenID Connect": https://docs.github.com/en/actions/security-for-github-actions/security-hardening-your-deployments/about-security-hardening-with-openid-connect
- google-github-actions/auth: https://github.com/google-github-actions/auth
