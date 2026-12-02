# Load test: several people at once

`evaluation/load/multi_user.py` acts as several people using the website at the same time, so the
website can be tested under load without real people. Each simulated person signs in, uploads their
own documents at a random moment, and then does what the website does in a browser: it asks for the
job list and the server status every 5 seconds and for its own jobs every 3 seconds. When a job
ends, the person downloads the result.

The script makes the documents itself (two-page PDFs, Word files and PowerPoint decks with made-up
names and email addresses), a mix of translation, PII redaction and both, into five languages.

## What it checks

For every job:

- it finished, and the result opens in the format that was uploaded;
- **the result is the person's own**: every document carries its own reference code
  (`LT-U3-D2-K9F4Q`), which translation keeps. The code must be in the result, and no other
  document's code may be;
- redaction removed the document's made-up email address (PII and "both" jobs);
- the job shows in the shared job list.

It also measures how quickly the website answered while jobs ran (median, 95th percentile,
slowest), how long jobs waited in the queue and how long they ran, and how many ran at the same
time. The server runs two jobs side by side on a GPU of 40 GB or more (`TRANSFORMX_SERVICE_WORKERS`);
the rest wait in the queue in upload order.

## Run it

On the GPU server, with TransformX running, use the engine's Python environment (it has the
libraries that make the test documents):

```bash
cd /workspace/transformx-app
TRANSFORMX_PASSWORD='<the site password, if one is set>' \
  /workspace/transformx-engine/bin/python -m evaluation.load.multi_user /workspace/load-test \
  --users 5 --docs-per-user 3
```

`/workspace/load-test/report.md` is the readable report and `summary.json` has every number. Each
document's source and result are kept in `jobs/`. The exit status is 1 when any check failed.

Options: `--users` (5), `--docs-per-user` (3), `--stagger` (people start within 20 seconds),
`--url` (http://127.0.0.1:8080), `--seed` (1; the same seed makes the same documents).

The test jobs stay in the website's job list like any other jobs; delete their folders under
`runs/local/` afterwards if they are not wanted (their file names start with `load-user`).

Without a GPU, `python tools/service/local_server.py --fake-engine` runs a website whose jobs return
a copy of the upload. The script then checks sign-in, uploads, the queue and the job list, but the
redaction checks fail by design, because nothing is redacted.

## Results

The results of the run before the handover are in the [handover summary](HANDOVER.md#load-test).
