# Documentation

New here? Read the root [README](../README.md), then the [handover summary](HANDOVER.md).

## Running TransformX

- [Handover summary](HANDOVER.md): what TransformX does, the final measurements, what the company
  decides, known limits.
- [Operations guide](OPERATIONS.md): install, start at boot, stop, update, password or PIN, watchdog,
  backups, troubleshooting.
- [Docker](DOCKER.md): run it as a container on a GPU server.
- [RunPod quick start](RUNPOD_QUICKSTART.md): a rented GPU pod, opened from VS Code.
- [Security notes and known limitations](SECURITY_AND_LIMITATIONS.md).
- [Engine, adapters and configuration](ENGINE_SERVICE.md): every setting, translation model
  options, the engine service API, OCR languages, mass testing, speed.
- [Configuration examples](../configs/README.md).
- [Repository layout](REPOSITORY_LAYOUT.md).

## How the engine works

- [PII detection](PII_DETECTION.md), [manual redaction](MANUAL_REDACTION.md) and
  [value-only redaction](VALUE_ONLY_REDACTION.md).
- [PaddleOCR setup](PADDLEOCR.md) and [raster policy](OCR_RASTER_POLICY.txt).
- [BabelDOC sources](BABELDOC_SOURCES.md).

## Evaluation

- [Evaluation contract](EVALUATION.md), [prediction format](PREDICTION_FORMAT.md) and
  [validation](VALIDATION.md).
- [Detailed evaluation](DETAILED_EVALUATION.md) and [GPU dataset evaluation](GPU_DATASET_EVALUATION.md).
- [Load test](LOAD_TEST.md): several people using the website at once.
- [Runtime investigation](RUNTIME_OPTIMIZATION.txt), [controlled experiments](PERFORMANCE_EXPERIMENTS.txt)
  and [persistent OCR experiments](OCR_SESSION_EXPERIMENT.txt).

Generated PDFs are drafts, not human-approved results. When quoting speed, report the hardware,
cache state and what the time covers.

## Archive

[`archive/`](archive/) keeps the guides of earlier stages for reference: the hosted website
(Cloudflare and Supabase) and its private GPU workers, the Streamlit prototype, the extraction lab,
milestone reports and teammate handoffs. They no longer describe how TransformX runs.
