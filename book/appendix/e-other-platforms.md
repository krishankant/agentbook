# E · Other places to run it

The book deploys to Google Cloud Run. Nothing in Kestrel's design needs Cloud Run in particular, but some pieces are written for Google Cloud. This appendix lists what you'd change. It's a map, not a tutorial: none of it was run for this book.

## What Kestrel needs from a platform

| Need | On Cloud Run | What to look for elsewhere |
|---|---|---|
| Run a container that listens on `$PORT` | Cloud Run | any service that runs containers over HTTPS |
| A cap on instances | `--max-instances=2` | a maximum replica or instance count. Chapter 26's rate limit is per instance, so the real limit is the rate times the cap |
| Scale to zero | `--min-instances=0` | optional: without it, you pay for idle time |
| Secrets as environment variables | Secret Manager | the platform's secret store, mounted at start-up |
| A shared store with atomic updates | Firestore | anything that can read, change and write one record atomically. The `Store` interface (chapter 25) is small: one new adapter |
| Logs as JSON lines | Cloud Logging reads stdout | any collector that parses JSON from stdout. Change the field names in `kestrel/telemetry.py` |
| Traces | Cloud Trace exporter | an OpenTelemetry exporter for your backend (OTLP is the common one). The spans themselves don't change |
| A budget alert | Cloud Billing budget | the platform's billing alerts |
| The client's address | the last `X-Forwarded-For` hop, added by Google's front end | whichever header *your* load balancer sets, and trust only that hop (chapter 26) |

## What to change, by file

- **`deploy/`:** every script is Google Cloud. Write the same steps for your platform: create, deploy with a cap, a canary with a tag or a second service, rollback, teardown. Keep the guards: one named project, a dry run, and `--yes` to delete.
- **`kestrel/storage_firestore.py`:** a new adapter for your database, passing the same tests (`tests/test_storage_firestore.py` runs against an in-memory fake, so copy its pattern).
- **`kestrel/telemetry.py`:** the exporter and the log field names for trace correlation.
- **`kestrel/limits.py`:** `client_ip` trusts the last hop. That's right behind Google's front end, and may be wrong behind yours.

## A single server

For a small shop, one virtual machine running the container with SQLite also works. There's no shared store to worry about, because there's only one instance. You give up scaling to zero and automatic restarts across machines, and you take on patching the operating system and keeping backups of the database file.
