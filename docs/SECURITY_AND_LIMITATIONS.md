# Security notes and known limitations

## Where documents go

- **Engine.** A job's input, intermediate files and output stay in its job folder on the machine
  that runs the engine. Model requests carry document text to the configured model servers only.
- **Model servers.** By default only servers on the same machine are used. A server elsewhere is
  used only when an operator lists it in `TRANSFORMX_OPENAI_COMPATIBLE`; it must use HTTPS unless
  `TRANSFORMX_ALLOW_HTTP_REMOTE=1` is set for a trusted internal network. Document text then leaves
  the machine for that server, so it must be one the organization trusts with the documents.
- **Website.** The website, its job queue and the engine run on the same GPU server
  (`tools/service/local_server.py`). Uploads and results are kept in `runs/local/` on that server,
  one folder per job, and are **not deleted automatically**: an administrator removes old job
  folders by hand (see [operations](OPERATIONS.md#backups-and-disk-space)). Nothing is sent to an
  outside service.
- **Who can open it.** By default the website listens on `127.0.0.1` only and is reached through an
  SSH tunnel. With a password or PIN (`python3 tools/service/site_access.py set`), everyone signs in
  first; the password is stored only as a salted scrypt hash, sessions are HttpOnly SameSite=Strict
  cookies, and an address waits after 5 wrong tries. There are no separate user accounts: everyone
  who signs in sees every job. The site speaks plain HTTP: on any network that is not fully trusted,
  put an HTTPS reverse proxy (nginx, Caddy or the company's own) in front of it.
- **Translation model choice.** When the GPU server offers a model on another machine (for example
  an OpenAI API), users see a notice before choosing it, and only that job's text goes there.
- **Engine service.** Listens on `127.0.0.1` unless told otherwise. With an API key it refuses
  unauthenticated requests; without one it has no sign-in and must sit behind a proxy that
  provides it. Finished jobs are deleted after 24 hours by default; `DELETE /v1/jobs/{id}` deletes
  one at once.

## Secrets

- Model API keys, the engine service key and worker credentials are read from the environment or
  from key files (`..._FILE`). They are never written into job options, run folders, logs or the
  settings file the start script writes.
- A model endpoint may not contain a user name, password or query string; keys go in the
  environment instead.
- Worker configs (`*.local.json`), `.env` files and job outputs are ignored by Git.

## PII masking

PII masking finds candidates with rules and a language model, deletes the matched text objects from
the page and re-reads the output (including OCR of images) before a job may finish. It is
**reviewed masking, not certified secure redaction**: detection can miss values, and complete
removal and unrecoverability of every masked value have not been independently verified. Treat
masked output as a draft that a person checks before it is shared.

## Known limitations

- **Review needed.** Every result is a draft with warnings and a review list, not an approved
  translation.
- **Speed.** On an L40S, 10.5 s per page on average over the 300 PDFs of the final evaluation
  (mostly one- and two-page documents) and 4.9 s per page for a 250-page PDF (translation,
  November 2026). Two jobs run at a time; the rest wait in the queue.
- **OCR languages.** Scanned pages are read in all eleven languages; Bengali and Hindi lines are
  confirmed by a second recognition model. Sideways scanned pages are not turned upright yet
  (that needs PaddleOCR's page-orientation model, which is not installed).
- **Dense scans.** On densely set scanned pages a translated paragraph that needs much more room
  than the original lines is set small, or keeps its source pixels when it cannot fit at the
  minimum size. A line whose OCR readings disagree also keeps its source pixels.
- **Tight layouts.** A translation longer than its one-line source in a tightly set document (for
  example numbered contract clauses with little space between them) is shrunk to fit its line.
- **Korean sources.** Months and quarters (`11월`, `3분기`, `Q3`) may be written in words by the
  translation; other numbers attached to Korean words stay protected literals, so such a sentence
  can still translate awkwardly. The Korean OCR model sometimes drops spaces.
- **Scanned layouts.** Very small letter-spaced labels on photos stay in the source language;
  headings rebuilt from scans are regular weight unless the scan shows clear bold; a title that
  wraps without punctuation is translated line by line. Text on a picture that overlaps the page's
  own text is kept as it is.
- **Copying text from outputs.** Mixed Arabic and Latin lines can come out of copy and paste in the
  wrong order; dates and IDs in Arabic text copy and search with their parts reversed
  ("14-08-2023" for 2023-08-14), although the page shows them correctly.
- **Model wording.** The translation model occasionally picks a wrong term ("Subtotal" as "부가세
  전액") or, into Bengali, leaves a single word in another language. A customer glossary fixes
  terms per customer; every result needs review.
- **Annotations.** Highlights, notes, form fields and links are copied into translation outputs
  with their own text unchanged (a note is not translated). Redaction outputs do not carry them,
  because a note can hold personal data.
- **Source scripts.** Arabic, Hebrew, Hindi, Bengali and other shaped-script paragraphs whose
  characters the PDF reader gets wrong (letters stored only as ActualText, as Word and LibreOffice
  do, or right-to-left text stored in drawing order) are read again with a second reader and checked
  before use (recorded in the run's `unmapped-text.json`). A paragraph that cannot be read either
  way is still translated from the wrong text; scans in these scripts are not read.
- **Size limit.** The website accepts files of up to 100 MB and 1,000 pages (`TRANSFORMX_SERVICE_MAX_MB`,
  `TRANSFORMX_MAX_PAGES`). The longest documents tested are a 250-page PDF and a 302-page manual.
- **Glossaries.** A forced term can produce awkward compound words (German).
- **Accounts.** One shared password or PIN, no per-person accounts or permissions; everyone who
  signs in sees and can download every job.
