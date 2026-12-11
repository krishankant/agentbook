# 24 · Packaging, config and secrets

> **In this chapter:** before Kestrel can run on someone else's computer (Google Cloud Run, in chapter 25), it has to become one sealed package, and its settings have to come from outside that package. You'll learn:
>
> - **Config in the environment.** Everything that differs between your laptop and production is read from environment variables, never written in the code.
> - **Secrets are a special kind of config.** Keys and signing secrets never go in the code, the image or a file in the repository. A real company learned this the hard way.
> - **Refuse to start.** A production service checks its own settings at start-up and refuses, listing every problem at once, rather than serving customers in a broken or unsafe state.
> - **The image.** A container image holds the code, its libraries, the search index and the models, and runs as an ordinary user. `.dockerignore` decides what never goes in.
>
> Kestrel gains a `Dockerfile`, a `.dockerignore`, `deploy/env.example` (the names of every production setting, with no values) and `check_production` in `kestrel/config.py`. `kestrel serve` now refuses unsafe settings when `KESTREL_ENV=production`.
>
> **Code:** `git checkout ch24`

---

## 0. Words you'll meet

| Word | Plain meaning | Kestrel example |
|---|---|---|
| **Config** | Every setting that can differ between one place the app runs and another. | which model, which store, which port. |
| **Environment variable** | A named value the operating system hands to a program when it starts. | `KESTREL_PROVIDER=openai`. |
| **Secret** | Config that gives power to whoever reads it: a key, a password, a signing secret. | `OPENAI_API_KEY`, `KESTREL_SESSION_SECRET`. |
| **Secret manager** | A service that stores secrets, controls who may read them, and keeps old versions. | Google Secret Manager (chapter 25). |
| **Container image** | One sealed package: an operating system's files, Python, the app, its libraries and data. Run it anywhere and it behaves the same. | the image built from Kestrel's `Dockerfile`. |
| **Container** | One running copy of an image. | one Cloud Run instance. |
| **Dockerfile** | The recipe for an image: a list of steps, each adding a *layer*. | `FROM python:3.12-slim`, `COPY`, `RUN`, `CMD`. |
| **Layer** | The files one step added. A rebuild reuses every layer whose inputs didn't change. | the libraries layer, rebuilt only when `uv.lock` changes. |
| **Base image** | The image yours starts from. | `python:3.12-slim`. |
| **Build context** | The folder of files sent to the builder. Only these can be copied into the image. | the repository, minus `.dockerignore`. |
| **`.dockerignore`** | A list of files and folders left out of the build context. | `/.env`, `/var`, `/.git`. |
| **Pinning** | Naming one exact version instead of "latest". | `ghcr.io/astral-sh/uv:0.11.21`. |
| **Non-root user** | An ordinary account inside the container, without the power to change system files. | `kestrel`, uid 10001. |
| **Fail fast** | Stop at the first moment you know something is wrong, loudly, instead of limping on. | `kestrel serve` exits with code 2. |

## 1. The idea in one sentence

**Build one image that is the same everywhere and contains no secrets, give it its settings from outside when it starts, and let it refuse to start when those settings aren't safe for customers.**

```mermaid
flowchart LR
    R["repository<br/>code, lock file"] -- "build, minus .dockerignore" --> I["image<br/>code, libraries,<br/>index, models"]
    C["settings<br/>KESTREL_PROVIDER, ..."] -- "at start" --> X["container"]
    S["secrets<br/>from a secret manager"] -- "at start" --> X
    I -- "run" --> X
    X --> K{"settings safe?"}
    K -- "no" --> E["exit 2,<br/>every problem listed"]
    K -- "yes" --> OK["serve customers"]
```

*Figure: what goes in the image and what arrives at start. In words: the image is built from the repository, minus what `.dockerignore` leaves out, and holds the code, its libraries, the search index and the models. Settings and secrets are not in it: they are handed to the container when it starts. The first thing the service does is check them. If they aren't safe it exits and lists every problem. If they are, it serves.*

## 2. Config lives in the environment

### 2.1 The rule

The Twelve-Factor App, a short guide to building web services written by engineers at Heroku, defines config like this: "An app's *config* is everything that is likely to vary between deploys (staging, production, developer environments, etc)." It then says config goes in environment variables, not in the code, and gives a test you can apply to any project:

> "A litmus test for whether an app has all config correctly factored out of the code is whether the codebase could be made open source at any moment, without compromising any credentials."

Kestrel's code *is* open source, so it has to pass that test every day.

### 2.2 Kestrel already does this

Since chapter 1, every setting has come from `load_settings()` in `kestrel/config.py`, which reads `KESTREL_*` variables. This chapter adds two:

| Variable | Values | What it changes |
|---|---|---|
| `KESTREL_ENV` | `dev` (default), `production` | In production, `kestrel serve` checks the settings below and refuses unsafe ones. |
| `KESTREL_STORE` | `sqlite` (default), `firestore` | Where conversations are kept. Chapter 25 adds `firestore`. |

Anything else in production is the same variable you've been setting all along. `deploy/env.example` lists every one the service reads, **names only**:

```text title="deploy/env.example"
# Settings
KESTREL_ENV=production
KESTREL_PROVIDER=openai
KESTREL_MODEL=
OPENAI_BASE_URL=
KESTREL_EMBEDDER=fastembed
KESTREL_RETRIEVER=rerank
KESTREL_GUARDS=output
KESTREL_VERSION=
# Secrets: from Secret Manager, never here
OPENAI_API_KEY=
KESTREL_SESSION_SECRET=
```

**In plain words:** the file is a checklist for whoever deploys Kestrel, not a place to put values. A test (`test_env_example_names_every_production_setting_and_no_values`) fails if either secret ever gets a value in it.

## 3. Secrets

### 3.1 What happened at Toyota

On 7 October 2022 Toyota published a notice about T-Connect, its connected-car service. A company Toyota had contracted to develop the T-Connect website had, against Toyota's handling rules, uploaded part of the site's source code to a GitHub account and left it public. That code contained an access key to a data server. With the key, someone could read the email addresses and customer management numbers stored there: **296,019** of them, for customers who had registered an email since July 2017.

The code was public from **December 2017 until 15 September 2022**, almost five years, and nobody noticed. On 15 September Toyota made the code private. On 17 September it changed the key. Toyota said its access logs showed no misuse it could confirm, but that it couldn't completely rule out that someone had used the key.

Three things to take from it:

1. **The key was in the code.** If it had been read from the environment, the public code would have contained a variable's *name*, which gives nobody any power.
2. **Hiding the code didn't fix anything.** Once a key has been public, assume someone copied it. The fix was *changing the key* (rotating it), two days later.
3. **Nobody looked for five years.** A leak doesn't announce itself. Tools that scan repositories for things that look like keys exist for this reason, such as GitHub's secret scanning.

### 3.2 Kestrel's two secrets

| Secret | What someone holding it could do | Where it comes from |
|---|---|---|
| `OPENAI_API_KEY` | Call the model on your account, at your cost. | Your model provider. |
| `KESTREL_SESSION_SECRET` | Sign a cookie saying they are *any* customer (chapter 23), and read that customer's orders and conversations. | You make it: `python -c "import secrets; print(secrets.token_urlsafe(32))"`. |

The second one is easy to underestimate. Chapter 23's sign-in is only as strong as this one value: the signature on every cookie is computed from it.

### 3.3 Where a secret may be, and where it may not

```mermaid
flowchart TB
    subgraph never["never"]
        N1["the code"]
        N2["the image"]
        N3["a file in the repository"]
        N4["a plain env var in a deploy command"]
    end
    subgraph ok["only here"]
        Y1["a secret manager"] -- "at start" --> Y2["the container's environment"]
        Y3["your .env file, on your laptop,<br/>listed in .gitignore and .dockerignore"]
    end
```

*Figure: the only places a secret may be. In words: a secret is never written in the code, built into the image, committed in a file, or typed as a plain value in a deploy command, where it would end up in the service's visible settings. In production it lives in a secret manager, which hands it to the container when it starts. On your own laptop it may live in a `.env` file that git and Docker both ignore.*

On Cloud Run (chapter 25), Google's Secret Manager hands each secret to the container as an environment variable. The Cloud Run documentation says such variables "are resolved at instance startup time", and that if a secret can't be fetched, the instance doesn't start. It recommends pinning a secret to a version number, rather than `latest`, when you pass it this way. So a rotated secret reaches the service only through a new deploy that names the new version, and you can see in the deploy history when it changed.

### 3.4 Secrets don't print themselves

A secret also leaks through printing. A setting object that is printed in a log or an error message prints everything in it. So `Settings` hides the session secret from its own printed form:

```python title="kestrel/config.py"
    # Signs the sign-in cookie (chapter 23); from Secret Manager in production. Never shown by repr().
    session_secret: str | None = field(default=None, repr=False)
```

`test_secret_never_in_settings_repr` checks that `repr(settings)` and `str(settings)` don't contain it, and that `settings.session_secret` still returns it. The model key was never in `Settings` at all: Kestrel's model adapter reads `OPENAI_API_KEY` straight from the environment when it creates the client. That is why `check_production` takes the environment too, to check the key is there without ever holding it.

## 4. Refuse to start

### 4.1 Why at start

A service can be deployed with settings that *start* but are wrong for customers. Kestrel checks for these:

- the fake model, which gives scripted answers;
- the openai provider with no model name;
- no key for the hosted model, so every question would fail;
- no session secret, so every restart signs everyone out;
- a short session secret, which is easy to guess;
- `KESTREL_DEV=1`, which sends the sign-in cookie over plain http;
- recorded answers instead of the model (`KESTREL_EVAL_CACHE`), or the output guard switched off.

The service would start with any of these. Most of them would even answer questions, so nothing would look broken. The cheapest moment to catch them is before the first customer: at start-up, when the platform is still watching whether the new version comes up. On Cloud Run a revision whose container exits never receives traffic, and the old one keeps serving.

### 4.2 Every problem at once

```python title="kestrel/config.py"
def check_production(settings: Settings, env: Mapping[str, str] | None = None) -> list[str]:
    """Everything wrong with these settings for real customers, all at once (chapter 24).

    A list, not the first problem: fixing a deploy one restart at a time is slow.
    """
    env = os.environ if env is None else env
    problems = []
    if settings.provider == "fake":
        problems.append("KESTREL_PROVIDER is fake: customers would get scripted answers")
    if settings.provider == "openai" and not settings.model:
        problems.append("KESTREL_MODEL is empty: the openai provider has no default model")
    key = KEY_FOR.get(settings.provider)
    if key and not env.get(key, "").strip():
        problems.append(f"{key} is not set: every question would fail")
    if not settings.session_secret:
        problems.append("KESTREL_SESSION_SECRET is not set: sign-ins would end at every restart")
    elif len(settings.session_secret.encode()) < MIN_SECRET_BYTES:
        problems.append(f"KESTREL_SESSION_SECRET is shorter than {MIN_SECRET_BYTES} bytes: too easy to guess")
    if settings.dev:
        problems.append("KESTREL_DEV=1: the sign-in cookie would be sent over plain http")
    if settings.eval_cache != "off":
        problems.append(f"KESTREL_EVAL_CACHE is {settings.eval_cache}: production must call the model, not recordings")
    if settings.guards == "off":
        problems.append("KESTREL_GUARDS is off: replies would reach customers unchecked")
    return problems
```

A deploy to Cloud Run takes a minute or two. If the service reported only the first problem, a deploy with three problems would need three deploys to find them all. Returning a list costs nothing and turns that into one.

`kestrel serve` runs the check only when `KESTREL_ENV=production`, so your laptop keeps the fake model and plain http:

```python title="kestrel/cli.py"
    settings = load_settings()
    if settings.env == "production":
        problems = check_production(settings)
        if problems:  # refuse to start, and say everything that is wrong at once
            print("kestrel: not starting: these settings aren't safe for customers:", file=sys.stderr)
            for problem in problems:
                print(f"  - {problem}", file=sys.stderr)
            return 2
    port = args.port or int(os.environ.get("PORT", "") or 8080)  # Cloud Run sets PORT
```

### 4.3 Why 32 bytes, step by step

The session secret signs cookies, so anyone who can guess it can sign in as anyone. How hard is a guess?

1. A byte has 8 bits, so 32 bytes of random data is 32 × 8 = **256 bits**.
2. 256 random bits can be any of 2²⁵⁶ values, about 1.2 × 10⁷⁷.
3. `secrets.token_urlsafe(32)` makes exactly that: 32 random bytes, written as 43 letters, digits, `-` and `_`.
4. A made-up secret like `dev-secret` is 10 bytes, but its letters aren't random. It's a phrase, and phrases like it are the first things anyone guessing would try.

The length check can't tell a random secret from a long phrase. It catches the common mistake of leaving a short placeholder, and the chapter 25 setup script makes the secret with `token_urlsafe(32)`, so nobody has to type one.

## 5. The image

### 5.1 What goes in

Cloud Run doesn't run your code. It runs an *image*. Kestrel's recipe is about 40 lines:

```dockerfile title="Dockerfile"
FROM python:3.12-slim

# uv, pinned to one version, copied from its official image.
COPY --from=ghcr.io/astral-sh/uv:0.11.21 /uv /uvx /bin/

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Dependencies first, on their own layer: they change less often than the code,
# so a code-only change rebuilds in seconds.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY kestrel ./kestrel
RUN uv sync --frozen --no-dev

# Build the search index and download both models now, so a new container answers
# its first question without a download (and works if the model hub is down).
ENV KESTREL_EMBEDDER=fastembed \
    KESTREL_RETRIEVER=rerank \
    KESTREL_INDEX_DIR=/app/var/index \
    FASTEMBED_CACHE_PATH=/app/.fastembed
RUN uv run --no-sync kestrel index \
 && uv run --no-sync python -c "from kestrel.knowledge.rerank import CrossEncoderReranker; CrossEncoderReranker().score('tent', ['a tent'])"

# Run as an ordinary user, not root: a bug in the app then can't change the image's files.
RUN useradd --uid 10001 --no-create-home kestrel \
 && mkdir -p /app/var \
 && chown -R kestrel /app/var /app/.fastembed
USER kestrel

ENV KESTREL_ENV=production
EXPOSE 8080
# The port comes from $PORT (Cloud Run sets it; kestrel serve defaults to 8080).
CMD ["uv", "run", "--no-sync", "kestrel", "serve", "--host", "0.0.0.0"]
```

Read it as five decisions:

1. **Pinned versions.** The Python base is `3.12-slim`, and uv is the exact version `0.11.21`. `uv sync --frozen` installs exactly what `uv.lock` names and fails if the lock file is out of date. A rebuild next month gets the same libraries.
2. **Libraries before code.** Docker reuses a layer when nothing it depends on changed. The libraries depend only on `pyproject.toml` and `uv.lock`, so they come first. Changing one line of Kestrel rebuilds only the last few layers.
3. **The index and models are built in.** In chapter 9, `kestrel index` downloaded the embedding model on first use and wrote the index to `var/`. A new container on Cloud Run starts empty. Without these lines, every new container would download about 150 MB before answering anyone, and would fail if the download site were down.
4. **Not root.** The service runs as `kestrel`, which can write only to `/app/var` and the model folder. A bug in the service can't rewrite its own code.
5. **`0.0.0.0` and `$PORT`.** Cloud Run's container contract says the container "must listen for requests on `0.0.0.0`", not `127.0.0.1`, which only accepts connections from inside the container. It also says Cloud Run "injects the `PORT` environment variable". So the command names the address but not the port, and `kestrel serve` reads `$PORT`, with 8080 as the default.

`KESTREL_ENV=production` is set in the image, so any container started from it checks its settings. A production image that skipped the check by default would be easy to deploy by mistake.

### 5.2 What stays out

The build context is everything sent to the builder. Only files in it can be copied into the image. Docker's documentation: "You can use a `.dockerignore` file to exclude files or directories from the build context."

```text title=".dockerignore"
/.git
/.github
/.env
/.env.*
/var
/.venv
/.fastembed
/.pytest_cache
**/__pycache__
/.superpowers
/.playwright-mcp
/evals
/tests
/tools
/book
/docs
/_site
**/*.png
```

| Left out | Why |
|---|---|
| `/.env`, `/.env.*` | your local secrets |
| `/var` | your local database, which holds conversations and orders |
| `/.git` | the whole history, including anything ever committed by mistake |
| `/.venv`, `/.fastembed` | built for *your* computer; the image builds its own |
| `/evals`, `/tests`, `/tools`, `/book`, `/docs` | not needed to serve customers |

**In plain words:** the `.dockerignore` is a list of things that must never leave your machine in an upload. With it, Kestrel's build context is 580 KB.

The leading `/` means "only at the top". Docker matches these patterns from the root of the context either way, so `evals` and `/evals` mean the same to it. Other tools don't all agree. When this chapter was written, an unanchored `evals` copied with `rsync --exclude-from` (section 6.2) also dropped `kestrel/evals`, the evaluation code the command line imports, and the copy failed to start with `No module named 'kestrel.evals'`. The slash says what's meant to any tool that reads the file. `test_dockerignore_keeps_the_package_code` keeps it that way.

### 5.3 What the image weighs

From the build in section 6.2:

| Part | Size |
|---|---|
| Libraries (`.venv`) | 259 MB |
| Embedding and reranking models (`.fastembed`) | 152 MB |
| Search index (`var/index`) | 80 KB |
| Kestrel's code and documents | under 1 MB |

The models and libraries are almost all of it. The shop's own content is the smallest thing in the image.

## 6. Build it

### 6.1 The tests

```text
uv run pytest -q tests/test_config.py tests/test_dockerfile.py
...
```

`tests/test_dockerfile.py` reads the `Dockerfile` and `.dockerignore` as text. It doesn't need Docker. It checks that:

- the base images are pinned (no `:latest`);
- the image runs `uv sync --frozen --no-dev`, builds the index and downloads the reranker;
- the last `USER` isn't root;
- the start command listens on `0.0.0.0` and takes the port from `$PORT`;
- no secret's name appears in the Dockerfile at all;
- `.dockerignore` leaves out `.git`, `.env`, `var` and the rest, anchored at the top.

`tests/test_config.py` checks `check_production` with good settings (no problems), bad ones (all problems at once) and a missing model key, and that `kestrel serve` exits with 2 without starting the server.

### 6.2 With Docker

If you have Docker installed:

```text
docker build -t kestrel .
docker run --rm -p 8080:8080 kestrel
```

That second command should refuse to start, because no settings were passed. Passing your local `.env` file (which `.dockerignore` kept out of the image) makes it start:

```text
docker run --rm -p 8080:8080 --env-file .env kestrel
```

The machine this book was written on doesn't have Docker. The image is built for real by Google Cloud Build in chapter 25. For this chapter, the Dockerfile's steps were run by hand in a clean copy:

1. The repository was copied with `rsync --exclude-from=.dockerignore`, giving a 580 KB folder.
2. The `RUN` steps ran under `env -i`, which starts with an empty environment like a fresh container. `uv sync --frozen --no-dev` installed the libraries. `kestrel index` printed `indexed 40 chunks with fastembed:BAAI/bge-small-en-v1.5 (384 dims) in 6.9s`.
3. The service was started with `HF_HUB_OFFLINE=1`, which forbids any model download. A question went through search, reranking and the fake model and was answered in 0.6 s, with no download in the log.

So the recipe's steps work and the image will contain what it needs. What the simulation can't show is the `FROM` and `USER` lines, which only a real container build runs. Chapter 25 is the first real build.

## 7. Walk-through: the secret left at a dev value

Sam is deploying Kestrel for the first time. On their laptop they had set `KESTREL_SESSION_SECRET=dev-secret` in `.env`, to make sign-in work locally. For production they copy the same settings, set the model, and start the service:

```text
$ KESTREL_ENV=production KESTREL_PROVIDER=openai KESTREL_MODEL=gpt-x-mini \
  OPENAI_API_KEY=sk-... KESTREL_SESSION_SECRET=dev-secret kestrel serve
kestrel: not starting: these settings aren't safe for customers:
  - KESTREL_SESSION_SECRET is shorter than 32 bytes: too easy to guess
$ echo $?
2
```

What would have happened without the check? The service would have started, and sign-in would have worked. And anyone who had seen Sam's `.env`, or who simply tried `dev-secret`, could compute a valid signature for a cookie that says `chen.li@mail.example` and read Chen's orders. Nothing in the logs would look wrong: the cookie would be valid.

Sam makes a real secret and tries again:

```text
$ python -c "import secrets; print(secrets.token_urlsafe(32))"
(43 random characters)
$ KESTREL_ENV=production ... KESTREL_SESSION_SECRET=<those 43 characters> kestrel serve
INFO:     Uvicorn running on http://0.0.0.0:8080 (Press CTRL+C to quit)
```

And the first attempt, with nothing set at all, would have listed two problems together:

```text
kestrel: not starting: these settings aren't safe for customers:
  - KESTREL_PROVIDER is fake: customers would get scripted answers
  - KESTREL_SESSION_SECRET is not set: sign-ins would end at every restart
```

The two refusals are copied from real runs against the simulated image in section 6.2. The start that worked is shortened: that run listened on another port on the author's laptop. In chapter 25, the secret never passes through Sam's terminal at all: the setup script makes it and stores it straight in Secret Manager.

## 8. What this doesn't do yet

| Gap | Why it matters | Where |
|---|---|---|
| Nothing has been deployed | the image has only been simulated | chapter 25 builds it with Cloud Build and runs it on Cloud Run |
| A leaked secret is only rotated by hand | after a leak, you make a new version and redeploy | chapter 25 shows the commands |
| No scan for secrets committed by mistake | the Toyota leak went unnoticed for five years | GitHub's secret scanning, turned on in the repository settings |
| The length check can't judge randomness | a long phrase passes | make secrets with `token_urlsafe`, as chapter 25's script does |

## 9. Pitfalls

| Pitfall | Why it hurts | Instead |
|---|---|---|
| A key written in the code "just for now" | the code gets copied, pushed, published | read it from the environment from day one |
| A secret passed as a plain env var in the deploy command | anyone who can view the service's settings sees it | the secret manager, passed at start |
| Making the repository private after a leak | copies already exist | rotate the secret, then clean up |
| `COPY . .` with no `.dockerignore` | your `.env`, database and git history go into the image | a `.dockerignore`, and copy only what's needed |
| `:latest` in `FROM` | a rebuild can silently get different software | pin a version |
| Downloading models at start-up | slow first answers; fails when the download site is down | download them while building the image |
| Running as root | a bug can change anything in the container | an ordinary user |
| Listening on `127.0.0.1` in a container | nothing outside the container can connect | `0.0.0.0` |
| Failing on the first bad setting only | one deploy per problem | report them all at once |

## 10. Self-check

1. What is the Twelve-Factor "litmus test" for config, and does Kestrel pass it?
2. In the Toyota leak, what would have been in the public code if the key had come from the environment?
3. After a secret has been public, why isn't deleting it from the public place enough?
4. Why does `kestrel serve` check its settings at start rather than when a customer signs in?
5. Why does `check_production` return a list rather than raise on the first problem?
6. How many bits of randomness does `secrets.token_urlsafe(32)` give, and why isn't `dev-secret` acceptable even if it were 32 bytes long?
7. Why are the libraries installed before Kestrel's own code is copied into the image?
8. What would a new Cloud Run container do on its first question if the models weren't in the image?
9. Name three things `.dockerignore` keeps out and why.
10. Why does the image's start command say `0.0.0.0` but not the port?

<details>
<summary>Answers</summary>

1. Could the code be made public at any moment without exposing a credential? Yes: Kestrel's code is public, and its secrets are read from the environment.
2. Only the variable's name, which gives no access.
3. Someone may already have copied it. The only fix is to change it (rotate it), as Toyota did two days later.
4. At start, the platform is still checking that the new version comes up, and no customer has been served yet. A bad revision never gets traffic.
5. A deploy takes minutes, and a list shows every problem in one deploy instead of one problem per deploy.
6. 32 × 8 = 256 bits. A phrase isn't random: guessers try words and phrases first, so its real strength is far lower than its length suggests.
7. Docker reuses unchanged layers. The libraries change rarely, so a code-only change reuses the big libraries layer and rebuilds in seconds.
8. Download about 150 MB of models before answering, and fail if the download site were unreachable.
9. Any three, for example: `.env` (local secrets), `var` (local conversations and orders), `.git` (all history, including mistakes), `.venv` (built for another machine).
10. Cloud Run sends requests to the port in `$PORT`, and a container must listen on `0.0.0.0` to be reached from outside. `kestrel serve` reads `$PORT` itself, with 8080 as the default.

</details>

## Key terms

- **Config:** settings that vary between the places an app runs; read from the environment.
- **Secret:** config that grants access; kept in a secret manager and never in code, images or repositories.
- **Rotation:** replacing a secret with a new one, so the old one stops working.
- **Container image:** a sealed package of an app and everything it needs to run.
- **Layer:** the files one Dockerfile step adds; reused when its inputs haven't changed.
- **Build context:** the files sent to the image builder; `.dockerignore` removes some.
- **Pinning:** naming an exact version, so rebuilds get the same thing.
- **Fail fast:** refusing to start with unsafe settings, and saying why.

## Sources

- Toyota Motor Corporation, notice about the possible leak of T-Connect customers' email addresses (7 October 2022, in Japanese): https://global.toyota/jp/newsroom/corporate/38095972.html
- Adam Wiggins, The Twelve-Factor App, "III. Config": https://12factor.net/config
- Google Cloud, "Configure secrets for services" (Cloud Run): https://cloud.google.com/run/docs/configuring/services/secrets
- Google Cloud, "Container runtime contract" (Cloud Run): https://cloud.google.com/run/docs/container-contract
- Docker, "Build context" (including `.dockerignore`): https://docs.docker.com/build/concepts/context/
- Docker, "Dockerfile reference": https://docs.docker.com/reference/dockerfile/
- Astral, "Using uv in Docker": https://docs.astral.sh/uv/guides/integration/docker/
- GitHub, "About secret scanning": https://docs.github.com/en/code-security/secret-scanning/introduction/about-secret-scanning
