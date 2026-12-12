# C · Model providers and keys

Kestrel talks to every model through one interface (chapter 1). `KESTREL_PROVIDER` picks the adapter, and `KESTREL_MODEL` the model. These are the settings `kestrel/config.py` reads, and nothing else.

| `KESTREL_PROVIDER` | What it is | Key | Default model | Other settings |
|---|---|---|---|---|
| `fake` (default) | a deterministic stand-in, with rules you write; every test uses it | none | `fake` | none |
| `ollama` | a model on your own machine, through Ollama's OpenAI-compatible API | none | `qwen3.5:4b` | `OLLAMA_BASE_URL` (default `http://localhost:11434/v1`) |
| `anthropic` | Claude, through Anthropic's API | `ANTHROPIC_API_KEY` | `claude-haiku-5-5` | none |
| `openai` | OpenAI's API, or any server that speaks it | `OPENAI_API_KEY` | none: you must set `KESTREL_MODEL` | `OPENAI_BASE_URL` (read by the `openai` library) for another compatible server |

The input guard (chapter 20, `KESTREL_GUARDS=on`) uses its own classifier: `KESTREL_GUARD_PROVIDER` (`ollama` or `fake`) and `KESTREL_GUARD_MODEL` (default `llama-guard3:1b`).

## Keys

- **Locally:** export the key in your shell for the session. Never write it into a file in the repository. `.gitignore` won't save you from a key pasted into a chapter's notes.
- **On Cloud Run:** the key lives in Secret Manager, and the service reads it as a secret, never as a plain environment variable (chapter 24). `kestrel launch-check` fails if it finds one set as plain text, and never prints the value.
- **In CI:** there's no key. The evaluation and attack gates replay recorded answers (chapters 14 and 22), so CI needs no model at all.

## Prices

The spending cap (chapter 26) needs your provider's prices: `KESTREL_PRICE_IN` and `KESTREL_PRICE_OUT`, in US dollars per million tokens, copied from the provider's price page on the day you deploy. Production refuses to start for a paid provider without them. The book's runs used gpt-4o-mini at 0.15 and 0.60. Prices change, so check yours.

## Which to use

| For | Use |
|---|---|
| tests, CI, and most of the chapters' examples | `fake` |
| trying it for real, free, offline | `ollama` with a small model |
| production | a hosted provider. Running your own model on Cloud Run needs GPU instances, which cost far more than a hosted model's tokens at a small shop's volume |

The book's production runs used `openai` with `gpt-4o-mini`. The design names Claude as the default for production. Both go through the same interface, and switching is two settings and a secret.
