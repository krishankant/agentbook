# D · The cost of running it

Two kinds of cost: the model provider's tokens, and Google Cloud's services. The first is **measured**: Kestrel meters every call (chapter 26). The second is **illustrative**: it's worked out from Google's published free tiers and Kestrel's settings, because the real figure lives only in the Cloud Billing report, which the book's run didn't export. Check your own in the console, under **Billing → Reports**, filtered to your project.

## 1. The model: measured

The book's production runs used gpt-4o-mini, at $0.15 per million input tokens and $0.60 per million output tokens.

| What | Measured | Where from |
|---|---|---|
| Model spending, all the live runs of chapters 26–30 | **$0.0203** | the spending meter's record for the day (`spend/2026-12-12` in Firestore) |
| Chats with a log line (chapters 27–30) | 69, of which 61 finished | the `chat` log lines |
| Their total cost | $0.0189 | the `cost_usd` field of those lines |
| Median cost of one question | **$0.000292** | the same lines |
| Most expensive question | $0.000957 | the same lines |
| Median tokens per question | 1,671 in, 71 out | the same lines |

The meter's total is higher than the logs' because chapter 26's experiments ran before chapter 27 added the chat log line. The meter counted them, and the logs didn't exist yet.

Most of a question's cost is input: the system prompt, the tool definitions, and the retrieved passages, read on each of the loop's model calls. Step by step, for the median question:

1. Input: 1,671 tokens × $0.15 ÷ 1,000,000 = $0.000251.
2. Output: 71 tokens × $0.60 ÷ 1,000,000 = $0.0000426.
3. Together: $0.000251 + $0.0000426 = **$0.000293**, matching the measured median.

What that means for a shop (illustrative, at the median):

| Questions per day | Per day | Per 30 days |
|---|---|---|
| 100 | $0.03 | $0.88 |
| 1,000 | $0.29 | $8.76 |
| 6,800 | $1.99 | $59.57 |

The default cap, `KESTREL_DAILY_CAP_USD=2`, stops answering at about 6,800 median questions a day: $2 ÷ $0.000292 ≈ 6,849. Raise it on purpose, never by accident (chapter 26).

## 2. Google Cloud: illustrative

These are Google's published free tiers, read from the pricing pages on 12 December 2026. Most are per billing account, per month. They change, so check the pages.

| Service | What Kestrel uses it for | Free each month (Firestore: each day) |
|---|---|---|
| Cloud Run | the service | 2 million requests, 180,000 vCPU-seconds, 450,000 GiB-seconds (us-central1 pricing) |
| Firestore | sessions, sign-in codes, spending | 1 GiB stored, 50,000 reads, 20,000 writes, 20,000 deletes **per day** (one free database per project) |
| Cloud Build | building the image on each deploy | 2,500 build-minutes (e2-standard-2) |
| Artifact Registry | storing the images | 0.5 GiB |
| Secret Manager | the API key and the session secret | 6 active secret versions, 10,000 accesses |
| Cloud Logging | logs | 50 GiB per project |
| Cloud Trace | traces | 2.5 million spans |

### 2.1 What a question uses (illustrative)

Kestrel runs with 1 vCPU and 2 GiB per instance (chapter 25). A question takes about 2.5 seconds (chapter 27's warm traces):

1. **CPU:** 180,000 vCPU-seconds ÷ 2.5 s ≈ 72,000 questions a month, if each had an instance to itself. Up to 8 questions share an instance at once, so busy hours use less than this.
2. **Memory:** 450,000 GiB-seconds ÷ (2 GiB × 2.5 s) = 90,000 questions a month, on the same assumption.
3. **Firestore:** a typical question makes two model calls. Before each, the gateway reads the day's spending, and after each it updates it, which is a read and a write. Add loading and saving the conversation: 1 + 2 + 2 = 5 reads, and 2 + 1 = 3 writes. 20,000 writes a day ÷ 3 ≈ 6,600 questions a day, and 50,000 reads ÷ 5 = 10,000, so writes run out first.
4. **Starting instances:** each new instance spends about 5 seconds warming up (chapter 28), and that time uses CPU and memory too.

So a small shop, at hundreds of questions a day, is likely to stay inside the free tiers for Cloud Run and Firestore. The model tokens are the cost that grows with use.

### 2.2 Costs that don't depend on traffic

- **Images.** Every deploy stores an image in Artifact Registry: Kestrel's is 549 MB, compressed, which is already a little over the free 0.5 GiB (about 537 MB) with the first image. Releases share most layers, and storage above the free amount is charged by the GiB-month. After many releases, delete old images in Artifact Registry, keeping the ones that still serve or might be rolled back to. (`deploy/down.sh` deletes all of them, along with the service: it's for the end, not for pruning.)
- **Builds.** Each deploy builds from source with Cloud Build. The book's deploys took a few minutes each, well inside 2,500 free minutes.
- **The budget alert** (chapter 25) costs nothing, and warns at 50%, 90% and 100% of the amount you set.

## 3. Turning it off

`min-instances=0` means no instance runs, and so nothing is charged for compute, while nobody asks. Stored images, secrets and Firestore data remain. `bash deploy/down.sh --yes` deletes everything Kestrel created (chapter 25), and `kestrel launch-check` confirms first that the teardown plan covers every resource.

## Sources

- Google Cloud, Cloud Run pricing: https://cloud.google.com/run/pricing
- Google Cloud, Firestore pricing: https://cloud.google.com/firestore/pricing
- Google Cloud, Cloud Build pricing: https://cloud.google.com/build/pricing
- Google Cloud, Artifact Registry pricing: https://cloud.google.com/artifact-registry/pricing
- Google Cloud, Secret Manager pricing: https://cloud.google.com/secret-manager/pricing
- Google Cloud, Google Cloud Observability pricing (Logging, Trace): https://cloud.google.com/stackdriver/pricing
- OpenAI, API pricing: https://openai.com/api/pricing/
