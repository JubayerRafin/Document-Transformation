"""Translation of real text: Google's WMT24++ benchmark run through the website as Word documents.

    python -m evaluation.suite.wmt24pp make DOCS                       # download, build the documents
    python -m evaluation.suite.wmt24pp run DOCS RESULTS [--url URL]    # translate them on the website
    python -m evaluation.suite.wmt24pp segments DOCS RESULTS OUT.jsonl # pairs for comet_score.py

WMT24++ (google/wmt24pp on Hugging Face, Apache-2.0; Deutsch et al. 2025) is 998 English segments
from four kinds of real text: literary, news, social media posts and speech transcripts, each with
a professional human translation into 55 languages. It covers all ten of TransformX's non-English
languages (Arabic: ar_SA, Spanish: es_MX, French: fr_FR, Portuguese: pt_BR, Chinese: zh_CN; the
others are the only variant). Segments marked as bad sources are left out.

  English into each language: the English segments, scored against the human translation.
  Each language into English: the human translation as the source, scored against the English
  original (the reverse direction; translated text as source is slightly easier than original text).

Each direction's segments are split by document of the benchmark into Word files of about 60
segments, one paragraph per segment (line breaks inside a segment kept), so the website's Word route
translates them with their neighbours as context and the result's paragraph N is segment N.
DOCS/manifest.json lists every file with its segments (id, domain, source, reference).
"""
import argparse
import json
import re
import time
import urllib.request
import uuid
from pathlib import Path

BASE = 'https://huggingface.co/datasets/google/wmt24pp/resolve/main/'
VARIANTS = {'ko': 'ko_KR', 'ja': 'ja_JP', 'zh': 'zh_CN', 'ar': 'ar_SA', 'hi': 'hi_IN', 'bn': 'bn_IN',
            'fr': 'fr_FR', 'de': 'de_DE', 'es': 'es_MX', 'pt': 'pt_BR'}
PER_FILE = 60
# Control characters (a few segments carry them) cannot be written to a Word file: dropped on both sides.
CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')


def clean(text):
    return CONTROL.sub('', text.replace('\r\n', '\n').replace('\r', '\n'))


DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


def fetch(variant, cache):
    path = cache / f'en-{variant}.jsonl'
    if not path.exists():
        with urllib.request.urlopen(BASE + f'en-{variant}.jsonl', timeout=120) as r:
            path.write_bytes(r.read())
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def write_docx(path, texts):
    import docx
    document = docx.Document()
    for text in texts:
        paragraph = document.add_paragraph()
        lines = text.split('\n')
        for i, line in enumerate(lines):
            run = paragraph.add_run(line)
            if i < len(lines) - 1:
                run.add_break()
    document.save(path)


def chunks(rows):
    """Consecutive rows, cut between benchmark documents near PER_FILE segments."""
    current, last = [], None
    for row in rows:
        if current and len(current) >= PER_FILE and row['document_id'] != last:
            yield current
            current = []
        current.append(row)
        last = row['document_id']
    if current:
        yield current


def make(docs):
    docs = Path(docs)
    cache = docs / 'benchmark'
    cache.mkdir(parents=True, exist_ok=True)
    manifest = []
    for lang, variant in VARIANTS.items():
        rows = [dict(r, source=clean(r['source']), target=clean(r['target'])) for r in fetch(variant, cache)
                if not r.get('is_bad_source')]
        rows = [r for r in rows if r['source'].strip() and r['target'].strip()]
        for direction in ('from-en', 'to-en'):
            source, target = ('en', lang) if direction == 'from-en' else (lang, 'en')
            for n, part in enumerate(chunks(rows), 1):
                name = f'wmt24pp-{source}-{target}-{n:02d}.docx'
                pairs = [(r['source'], r['target']) if direction == 'from-en' else (r['target'], r['source']) for r in part]
                folder = docs / f'{source}-{target}'
                folder.mkdir(exist_ok=True)
                write_docx(folder / name, [src for src, _ in pairs])
                manifest.append({'file': f'{source}-{target}/{name}', 'source': source, 'target': target,
                                 'variant': variant,
                                 'segments': [{'id': r['segment_id'], 'domain': r['domain'], 'document': r['document_id'],
                                               'src': src, 'ref': ref} for r, (src, ref) in zip(part, pairs)]})
        print(lang, len(rows), 'segments', flush=True)
    (docs / 'manifest.json').write_text(json.dumps({'benchmark': 'google/wmt24pp', 'license': 'Apache-2.0',
                                                    'files': manifest}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(len(manifest), 'files,', sum(len(f['segments']) for f in manifest), 'segments')


def call(url, data=None, headers=None, method=None):
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(request, timeout=300) as response:
        return response.read()


def submit(base, path, source, target):
    options = {'operation': 'translation', 'source_language': source, 'target_language': target,
               'output_format': 'docx', 'protected_values': [], 'document_context': '', 'pii_categories': []}
    boundary = '----wmt' + uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
            f'Content-Type: {DOCX}\r\n\r\n').encode() + path.read_bytes() + \
        (f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n{json.dumps(options)}\r\n'
         f'--{boundary}--\r\n').encode()
    answer = call(base + '/v1/jobs', body, {'Content-Type': f'multipart/form-data; boundary={boundary}',
                                            'Idempotency-Key': uuid.uuid4().hex}, 'POST')
    return json.loads(answer)['job_id']


def run(docs, results, url):
    docs, results = Path(docs), Path(results)
    manifest = json.loads((docs / 'manifest.json').read_text(encoding='utf-8'))['files']
    queued = []
    for f in manifest:
        folder = results / Path(f['file']).stem
        if (folder / 'summary.json').exists():
            continue  # done in an earlier run
        queued.append((f, submit(url, docs / f['file'], f['source'], f['target']), folder))
    print(len(queued), 'jobs queued', flush=True)
    for f, job_id, folder in queued:
        while True:
            job = json.loads(call(f'{url}/v1/jobs/{job_id}'))
            if job['status'] in ('succeeded', 'failed', 'interrupted', 'cancelled'):
                break
            time.sleep(5)
        folder.mkdir(parents=True, exist_ok=True)
        metrics = job.get('metrics') or {}
        if job['status'] == 'succeeded':
            result = next(a for a in job['artifacts'] if a['kind'] == 'result')
            (folder / 'output.docx').write_bytes(call(f"{url}/v1/jobs/{job_id}/artifacts/{result['id']}"))
        summary = {'doc': Path(f['file']).stem, 'job': job_id, 'source': f['source'], 'target': f['target'],
                   'status': 'generated' if job['status'] == 'succeeded' else job['status'],
                   'failure_code': job.get('error_code'), 'segments': len(f['segments']),
                   'wall_seconds': metrics.get('total_seconds'), 'checks': metrics.get('checks')}
        (folder / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding='utf-8')
        print(summary['doc'], summary['status'], summary['failure_code'] or '', f"{summary['wall_seconds'] or 0:.0f} s", flush=True)


def paragraphs(path):
    import docx
    return [p.text for p in docx.Document(path).paragraphs]


def segments(docs, results, out):
    docs, results = Path(docs), Path(results)
    manifest = json.loads((docs / 'manifest.json').read_text(encoding='utf-8'))['files']
    rows, problems = [], []
    for f in manifest:
        output = results / Path(f['file']).stem / 'output.docx'
        if not output.exists():
            problems.append(f"{f['file']}: no result")
            continue
        texts = paragraphs(output)
        if len(texts) != len(f['segments']):
            problems.append(f"{f['file']}: {len(texts)} paragraphs for {len(f['segments'])} segments")
            continue
        for seg, mt in zip(f['segments'], texts):
            row = {'doc': Path(f['file']).stem, 'source': f['source'], 'target': f['target'],
                   'kind': seg['domain'], 'id': seg['id'], 'src': seg['src'], 'mt': mt}
            if seg.get('ref'):  # text without a reference (evaluation/suite/fresh_text.py) is scored without one
                row['ref'] = seg['ref']
            rows.append(row)
    Path(out).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    print(len(rows), 'segments,', sum('ref' in r for r in rows), 'with references;', len(problems), 'files left out')
    for p in problems:
        print('  ', p)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('make').add_argument('docs')
    r = sub.add_parser('run')
    r.add_argument('docs'); r.add_argument('results'); r.add_argument('--url', default='http://127.0.0.1:8180')
    s = sub.add_parser('segments')
    s.add_argument('docs'); s.add_argument('results'); s.add_argument('out')
    args = parser.parse_args()
    if args.command == 'make':
        make(args.docs)
    elif args.command == 'run':
        run(args.docs, args.results, args.url)
    else:
        segments(args.docs, args.results, args.out)


if __name__ == '__main__':
    main()
