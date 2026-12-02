# Configuration

`config/` holds earlier extraction-lab defaults. `configs/` holds evaluation and
processing-worker configuration. Both paths are retained because existing tools
use them.

- `transformx.example.toml`: the settings file, with every setting explained (model servers,
  translation model choices, PII, OCR, output, worker, engine service). Copy it to
  `transformx.toml` (ignored by Git) on the machine that runs the engine and check it with
  `python -m transformation.settings check`. Keys never go in it: each `key_file` names a file
  holding the key. See [engine, adapters and configuration](../docs/ENGINE_SERVICE.md#settings-file).
- `gpu-evaluation.example.json`: portable dataset/evaluation template. Copy to a
  new `*.local.json`, then fill in your actual document and interpreter paths.
- `hosted-engine.example.json`: example **engine_profile** fields (engine paths and options) as the
  job runner reads them.
- `*.local.json`: private machine-specific configs; intentionally ignored.

The website's password or PIN is not a setting here: it is stored as a hash by
`python3 tools/service/site_access.py set` (see [operations](../docs/OPERATIONS.md#who-can-open-the-website)).

Fresh-result benchmarks use `ignore_cache: true`, `ocr_cache_mode: "fresh"`, and
disabled source-extraction result caching in the trusted engine options. Model
residency is independent. The example keeps normal cache reuse and persistent
OCR off until the server environment has been checked. Do not copy past RunPod
hosts or private key paths into shared templates.
