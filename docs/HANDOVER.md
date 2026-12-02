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

## Where everything is

| What | Where |
|---|---|
| Source code | https://github.com/JubayerRafin/Document-Transformation (release `v1.0`) |
| Docker image | `ghcr.io/jubayerrafin/document-transformation:v1.0` ([Docker guide](DOCKER.md)) |
| Install without Docker, start at boot, stop, update, backups, troubleshooting | [Operations guide](OPERATIONS.md) |
| Security notes and known limitations | [SECURITY_AND_LIMITATIONS.md](SECURITY_AND_LIMITATIONS.md) |
| Every setting | [ENGINE_SERVICE.md](ENGINE_SERVICE.md) and `configs/transformx.example.toml` |

## Running it on the company GPU server

The recommended way is the Docker image. The server needs Linux, an NVIDIA GPU of 40 GB or more
(L40S, A6000, A100, H100), the NVIDIA driver, Docker with the NVIDIA Container Toolkit, and about
100 GB of disk.

```bash
docker run -d --name transformx --gpus all --restart unless-stopped \
  -p 127.0.0.1:8080:8080 -v /srv/transformx:/workspace \
  ghcr.io/jubayerrafin/document-transformation:v1.0
docker exec -it transformx python3 tools/service/site_access.py set     # the password or PIN
```

The first start downloads the models (about 45 GB) and takes 15–30 minutes. After that, the
container starts with the server (`--restart unless-stopped`), a watchdog restarts any part that
stops, and `docker ps` shows whether it is healthy. Everything else is in the [Docker guide](DOCKER.md).

## Measured quality

All scores were measured on test documents that were never used during development, November 2026.
Prepared and reviewed by Jubayer.

| Area | Test set | Result |
|---|---|---|
| Translation | 100 documents, 20 language directions, 11 languages, 7,720 paragraphs | COMET-22 0.916 (closer to 1 is better); MetricX-24 2.02 (closer to 0 is better; 1.84 on translated paragraphs only); chrF 72.0. Best: English → Korean (COMET 0.940); weakest: English → Hindi (0.868) |
| Scanned pages (OCR) | 11 scanned invoices, one per language, about 18,400 characters | 0.69% character error rate; 99.4% of the values (amounts, dates, codes) read correctly |
| Personal data, PDF | 52 documents, 56 pages, 5 languages, 389 values with an answer key | 100% found, 0 values left readable in the text, 0 of 132 values inside images left readable |
| Personal data, Word and PowerPoint | 10 files with 126 values, then 40 generated files with 200 values | 100% found, 0 left readable |
| Personal data, 11 languages | 55 jobs | 0 values left readable |
| Word and PowerPoint translation | 308 generated files | all opened; 0 of 30,615 text pieces left untranslated |
| Speed (L40S GPU) | Translation | about 8 s per page for short documents; a 250-page PDF at 4.9 s per page |

<a id="load-test"></a>
## Load test

Several people using the website at once, simulated by `evaluation/load/multi_user.py`
([how it works](LOAD_TEST.md)): the result is added here after the final run on a GPU server.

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
