# TransformX handover summary

Prepared by Jubayer (team TransformX) for the company's IT team, December 2026.

## What TransformX is

An internal website that runs on one of the company's NVIDIA GPU servers. People upload PDF, Word or
PowerPoint documents, up to 20 at once, and get them back:

- **translated** between eleven languages (English, Korean, Japanese, Chinese, Arabic, Hindi,
  Bengali, French, German, Spanish, Portuguese), with the original layout kept;
- **with personal data removed** (names, email addresses, phone numbers, addresses, identifiers, bank
  details, dates of birth), the matching text deleted and the output checked again;
- or **both**.

Results come back in the format that was uploaded. Each result page shows the original and the
result side by side, with warnings and a list of items to check. Everything runs on that one server:
no document, account or log goes to an outside service. The models are open models that run on
the server (TranslateGemma 12B for translation, Qwen 3.5 9B for personal data, PaddleOCR and
Tesseract for scans).

![TransformX architecture, release v1.0.2](images/architecture-v1.0-en.png)

In Korean: [architecture-v1.0-ko.png](images/architecture-v1.0-ko.png).

## Where everything is

| What | Where |
|---|---|
| Source code | https://github.com/JubayerRafin/Document-Transformation (release `v1.0.2`) |
| Docker image | `ghcr.io/jubayerrafin/document-transformation:v1.0.2` ([Docker guide](DOCKER.md)) |
| Install without Docker, start at boot, stop, update, backups, troubleshooting | [Operations guide](OPERATIONS.md) |
| Security notes and known limitations | [SECURITY_AND_LIMITATIONS.md](SECURITY_AND_LIMITATIONS.md) |
| Every setting | [ENGINE_SERVICE.md](ENGINE_SERVICE.md) and `configs/transformx.example.toml` |

## Running it on the company GPU server

The recommended way is the Docker image. The server needs Linux, an NVIDIA GPU of 40 GB or more
(L40S, A6000, A100, H100), the NVIDIA driver, Docker with the NVIDIA Container Toolkit, and about
120 GB of disk.

```bash
docker run -d --name transformx --gpus all --restart unless-stopped \
  -p 127.0.0.1:8080:8080 -v /srv/transformx:/workspace \
  ghcr.io/jubayerrafin/document-transformation:v1.0.2
docker exec -it transformx python3 tools/service/site_access.py set     # the password or PIN
```

The first start downloads the models (about 45 GB) and takes 15–30 minutes (the image itself is a 20 GB download). After that, the
container starts with the server (`--restart unless-stopped`), a watchdog restarts any part that
stops, and `docker ps` shows whether it is healthy. Everything else is in the [Docker guide](DOCKER.md).

## Measured quality

The final evaluation (3 December 2026) used about 1,300 jobs and 76,000 translated segments: test sets
made for it and never used in development, the held-out sets of November, and Google's public WMT24++
benchmark of real text. Every test document, result and score is kept, with the full report:
`output/final-evaluation-20261203/REPORT.md` (on the evaluation computer; it is not in Git). Prepared
and reviewed by Jubayer.

| Area | Test set | Result |
|---|---|---|
| Translation of business documents (PDF) | 300 documents in 3 sets, 20 directions, 11 languages, 23,000 segments | COMET-22 0.916–0.917 (closer to 1 is better); MetricX-24 1.93–2.03 (closer to 0 is better). Best: English → Korean (0.940); weakest: English → Hindi (0.874) |
| Translation of Word and PowerPoint | 120 files in 3 sets | COMET-22 0.922–0.925; MetricX-24 1.28–1.35 |
| Translation of real text (WMT24++) | literary, news, social media and speech; 19,200 segments, 20 directions | COMET-22 0.824; MetricX-24 3.51. Harder text than business documents: every system scores lower on it |
| Layout | the same documents | pictures stay in place; graphics keep their look (SSIM 0.90 PDF, 0.96 Word/PowerPoint) |
| Scanned pages (OCR) | 33 scanned invoices, 11 languages | 0.68–0.74% character error rate; 99.1–99.4% of the values (amounts, dates, codes) read correctly |
| Personal data | 186 PDF and Word/PowerPoint documents, 12 runs, 3,102 values with answer keys | 99.9% found (3 missed); 2 values left readable in all; nothing found was left readable |
| Speed (L40S GPU) | | translation 10.5 s per page on average over the 300 PDFs of the final evaluation (4.9 s per page for a 250-page PDF); PII only about 3 s per page |

The evaluation found and fixed three problems: Bengali numbers that made correct translations be
refused (Bengali text into English: 96% of paragraphs untranslated before, 8% after, on fresh text),
a crash of the OCR fallback to the CPU, and four problems in the Docker image's first start.

Release v1.0.1 (3 December 2026) fixes four problems found by using the website as people will:
a note typed into "Document context" could appear translated inside a PDF result; PDFs holding a
picture with no visible size failed with "Invalid bandwriter header dimensions"; jobs were deleted
after 72 hours although they should be kept (now only when `TRANSFORMX_RUN_RETENTION_HOURS` is set);
and the list of removed values could show a value under the wrong category. Personal-data detection
was measured again on a held-out set of 52 PDFs: 389 values, none missed, no leaks.
Release v1.0.2 (3 December 2026) opens Word and PowerPoint results in the full-screen comparison
(it had refused them with "The PDF version does not match this draft").

<a id="load-test"></a>
## Load test

Several people using the website at once, simulated by `evaluation/load/multi_user.py`
([how it works](LOAD_TEST.md)). Each person signs in, uploads PDF, Word and PowerPoint files and uses the
website as a browser does; every result is checked to be the person's own, with personal data removed.

| Run | Documents | Result | Website answer | Longest wait in queue |
|---|---|---|---|---|
| 5 people | 15 | all succeeded, all checks passed | 5 ms (median) | 50 s |
| 10 people | 30 | all succeeded, all checks passed | 10 ms | 63 s |
| 10 people, Docker image | 30 | all succeeded, all checks passed | 7 ms | 73 s |

Two jobs run at a time on a 48 GB GPU; the others wait in the queue in upload order. The Docker image
also came back by itself 2 minutes 11 seconds after a restart.

## What the company decides

| Decision | Options | Where it is set |
|---|---|---|
| Password or PIN for the website | One shared password for everyone; there are no per-person accounts, so everyone who signs in sees all jobs | `site_access.py set` ([operations](OPERATIONS.md#password-or-pin)) |
| Who may open it | Through an SSH tunnel only (default), or on the company network with a password and, on any network that is not fully trusted, an HTTPS reverse proxy | `-p` in `docker run`, or `TRANSFORMX_HOST` |
| Removing old jobs | Jobs, uploads and results are **never deleted automatically**. Someone removes old job folders by hand when the disk fills or the documents are no longer needed. The watchdog log warns below 5 GB free | `/srv/transformx/jobs/` (Docker) or `runs/local/` |
| Backups | Jobs hold the uploaded documents and may hold personal data: back them up only where they are protected like the server | [operations](OPERATIONS.md#backups-and-disk-space) |

## Known limits

- **Every result is a draft.** Translation and redaction are checked automatically, but a person
  reviews each result before it is shared. Redaction is reviewed masking, not certified secure
  redaction.
- **Two jobs at a time** on a 40 GB GPU; the rest wait in the queue in upload order.
- **No user accounts or permissions**: one shared password.
- **Plain HTTP**: put an HTTPS proxy in front of it when it is opened beyond a tunnel.
- **Uploads**: up to 100 MB and 1,000 pages per file, 20 files at once. Password-protected files are
  not supported. Manual box redaction works on PDF results only.
- **Languages and scans**: sideways scanned pages are not turned upright; very small text on photos
  stays in the source language. The full list is in
  [SECURITY_AND_LIMITATIONS.md](SECURITY_AND_LIMITATIONS.md#known-limitations).

## Contacts

Team TransformX, Woosong University: Jubayer (lead), Kadong Hyun, Nahid, Sahil, Mashrur.
Supervisor: Prof. 김영일. Mentor: Mintae Kim (HP Printing Korea).
