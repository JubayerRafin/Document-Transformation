"""Several people using one TransformX website at once: a load test without real people.

    python -m evaluation.load.multi_user RESULTS [--url http://127.0.0.1:8080] [--users 5]
        [--docs-per-user 3] [--seed 1]

Each simulated person signs in (when the site has a password: TRANSFORMX_PASSWORD in the
environment, never on the command line), uploads their own documents at a random moment in the
first --stagger seconds, and then behaves like the website does in a browser: the job list and the
server status every 5 seconds, their own jobs every 3 seconds. When a job ends they download the
result. The documents are made here (PDF, Word and PowerPoint, with made-up names and email
addresses), a mix of translation, PII redaction and both, so nothing real is needed.

Checked for every job:
  * it finished (succeeded), and the result opens as the format that was uploaded;
  * the result is the person's own: every document carries a reference code (LT-U3-D2-K9F4Q) that
    translation keeps, and no other document's code may appear in it;
  * redaction removed the document's made-up email address (PII and "both" jobs);
  * every job shows in the shared job list.
Measured: how long the website took to answer while jobs ran (median, 95th percentile, slowest),
how long jobs waited in the queue and ran, and how many ran at the same time (the server runs
TRANSFORMX_SERVICE_WORKERS jobs side by side, 2 on a 40 GB GPU).

RESULTS/summary.json holds every number; RESULTS/report.md is the readable report; RESULTS/jobs/
keeps each source and result. Exit status 1 when any check failed.
"""
import argparse
import http.cookiejar
import io
import json
import os
import random
import statistics
import string
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

POLL_LIST, POLL_JOB = 5.0, 3.0
TERMINAL = ('succeeded', 'failed', 'interrupted', 'cancelled')
MEDIA = {'pdf': 'application/pdf',
         'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
         'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation'}
FIRST = ['Alex Morgan', 'Priya Natarajan', 'Daniel Okafor', 'Mina Seo', 'Lucas Ferreira', 'Hana Kobayashi',
         'Omar Haddad', 'Sofia Rossi', 'Jonas Becker', 'Aisha Rahman']
TOPICS = ['quarterly maintenance report', 'supplier onboarding checklist', 'printer fleet service summary',
          'training schedule', 'warranty claim record', 'office move plan']


def code_for(user, doc, rng):
    return f"LT-U{user}-D{doc}-" + ''.join(rng.choice(string.ascii_uppercase + string.digits) for _ in range(5))


def paragraphs(user, doc, code, rng):
    name = rng.choice(FIRST)
    email = f"{name.split()[0].lower()}.u{user}d{doc}@example.com"
    topic = rng.choice(TOPICS)
    lines = [f"Reference {code}: {topic}",
             f"This document describes the {topic} prepared for the regional office. Contact {name} "
             f"({email}) with any questions about reference {code}.",
             "The service team checked every device on site, replaced worn parts and recorded the counter "
             "readings. Two devices need a follow-up visit next month because their trays jam on heavy paper.",
             "Costs stayed within the approved budget. The next review is planned for the first week of the "
             "coming quarter, after the new devices are installed and the staff have been trained."]
    return lines, name, email


def make_pdf(lines):
    import pymupdf
    pdf = pymupdf.open()
    for page_lines in (lines, lines[1:] + lines[:1]):   # two pages
        page = pdf.new_page()
        box = pymupdf.Rect(72, 72, page.rect.width - 72, page.rect.height - 72)
        page.insert_textbox(box, '\n\n'.join(page_lines), fontsize=11, fontname='helv')
    return pdf.tobytes()


def make_docx(lines):
    import docx
    document = docx.Document()
    document.add_heading(lines[0], level=1)
    for line in lines[1:]:
        document.add_paragraph(line)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def make_pptx(lines):
    import pptx
    from pptx.util import Inches, Pt
    deck = pptx.Presentation()
    for chunk in (lines[:2], lines[2:]):
        slide = deck.slides.add_slide(deck.slide_layouts[5])
        slide.shapes.title.text = lines[0]
        box = slide.shapes.add_textbox(Inches(0.6), Inches(1.6), Inches(8.8), Inches(5)).text_frame
        box.word_wrap = True
        for i, line in enumerate(chunk):
            para = box.paragraphs[0] if i == 0 else box.add_paragraph()
            para.text = line
            para.font.size = Pt(16)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def result_text(kind, data):
    if kind == 'pdf':
        import pymupdf
        with pymupdf.open(stream=data, filetype='pdf') as pdf:
            return '\n'.join(page.get_text() for page in pdf), len(pdf)
    if kind == 'docx':
        import docx
        document = docx.Document(io.BytesIO(data))
        return '\n'.join(p.text for p in document.paragraphs), len(document.paragraphs)
    import pptx
    deck = pptx.Presentation(io.BytesIO(data))
    texts = [shape.text_frame.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame]
    return '\n'.join(texts), len(deck.slides)


class Client:
    """One person's browser: its own cookies (session), the website's API, timings of every request."""

    def __init__(self, base, timings):
        self.base, self.timings, self.csrf = base.rstrip('/'), timings, 'local'
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, path, data=None, headers=None, method=None, timed=None):
        headers = dict(headers or {})
        if method not in (None, 'GET'):
            headers.setdefault('X-CSRF-Token', self.csrf)
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        started = time.monotonic()
        try:
            with self.opener.open(request, timeout=300) as response:
                body, status = response.read(), response.status
        except urllib.error.HTTPError as e:
            body, status = e.read(), e.code
        seconds = time.monotonic() - started
        if timed:
            self.timings.setdefault(timed, []).append(seconds)
        return status, body

    def sign_in(self, password):
        status, body = self.call('/v1/me', timed='me')
        if status == 401:
            if not password:
                raise SystemExit('The website asks for a password: set TRANSFORMX_PASSWORD in the environment.')
            status, body = self.call('/v1/session', json.dumps({'password': password}).encode(),
                                     {'Content-Type': 'application/json'}, 'POST', timed='sign_in')
            if status != 200:
                raise SystemExit(f'Sign-in refused ({status}): {body[:200]!r}')
        self.csrf = json.loads(body).get('csrf', 'local')

    def submit(self, name, kind, data, options):
        boundary = '----load' + uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                f'Content-Type: {MEDIA[kind]}\r\n\r\n').encode() + data + \
            (f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="options"\r\n\r\n{json.dumps(options)}\r\n'
             f'--{boundary}--\r\n').encode()
        status, answer = self.call('/v1/jobs', body, {'Content-Type': f'multipart/form-data; boundary={boundary}',
                                                     'Idempotency-Key': uuid.uuid4().hex}, 'POST', timed='upload')
        if status != 202:
            raise RuntimeError(f'upload refused ({status}): {answer[:200]!r}')
        return json.loads(answer)['job_id']


def plan(users, per_user, rng):
    """(user, doc, kind, operation, target) for every document: every kind and job type appears."""
    kinds = ['pdf', 'docx', 'pptx']
    operations = ['translation', 'pii', 'combined']
    targets = ['ko', 'ja', 'de', 'fr', 'es']
    out = []
    n = 0
    for user in range(1, users + 1):
        for doc in range(1, per_user + 1):
            out.append((user, doc, kinds[n % 3], operations[(n // 3 + n) % 3], targets[n % len(targets)]))
            n += 1
    rng.shuffle(out)
    return sorted(out, key=lambda item: item[0])


def person(user, docs, args, shared, rng):
    client = Client(args.url, shared['timings'])
    client.sign_in(os.environ.get('TRANSFORMX_PASSWORD', ''))
    time.sleep(rng.uniform(0, args.stagger))
    mine = []
    for _, doc, kind, operation, target in docs:
        code = code_for(user, doc, rng)
        lines, name, email = paragraphs(user, doc, code, rng)
        data = {'pdf': make_pdf, 'docx': make_docx, 'pptx': make_pptx}[kind](lines)
        filename = f'load-user{user}-doc{doc}.{kind}'
        options = {'operation': operation, 'source_language': 'en', 'target_language': target,
                   'output_format': kind, 'protected_values': [], 'document_context': '',
                   'pii_categories': [] if operation == 'translation' else ['Names', 'Email addresses']}
        entry = {'user': user, 'doc': doc, 'kind': kind, 'operation': operation, 'target': target,
                 'filename': filename, 'code': code, 'email': email, 'name': name}
        folder = Path(args.results) / 'jobs' / filename.rsplit('.', 1)[0]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ('source.' + kind)).write_bytes(data)
        try:
            entry['job'] = client.submit(filename, kind, data, options)
            entry['uploaded'] = time.time()
        except Exception as e:  # noqa: BLE001  (reported, not raised: the other people go on)
            entry['problems'] = [f'upload failed: {e}']
        mine.append(entry)
        with shared['lock']:
            shared['jobs'].append(entry)
        time.sleep(rng.uniform(0.5, 3))
    open_jobs = [e for e in mine if e.get('job')]
    last_list = 0.0
    while open_jobs:
        now = time.monotonic()
        if now - last_list >= POLL_LIST:
            last_list = now
            status, body = client.call('/v1/jobs', timed='job_list')
            if status == 200:
                listed = {j['id']: j['status'] for j in json.loads(body)}
                with shared['lock']:
                    running = sum(1 for s in listed.values() if s == 'running')
                    shared['max_running'] = max(shared['max_running'], running)
                for entry in mine:
                    if entry.get('job') in listed:
                        entry['listed'] = True
            client.call('/v1/workers', timed='server_status')
        for entry in list(open_jobs):
            status, body = client.call(f"/v1/jobs/{entry['job']}", timed='job_status')
            if status != 200:
                continue
            job = json.loads(body)
            if job['status'] == 'running' and 'started_seen' not in entry:
                entry['started_seen'] = time.time()
            if job['status'] in TERMINAL:
                entry['finished_seen'] = time.time()
                entry['status'], entry['error_code'] = job['status'], job.get('error_code')
                # The server's own times: the engine's measured run time, and the rest of the time from
                # upload to the end, spent waiting in the queue.
                client.call(f"/v1/jobs/{entry['job']}/events", timed='job_events')  # as the progress page does
                entry['server_seconds'] = (job.get('metrics') or {}).get('total_seconds')
                if entry['server_seconds'] and job.get('created') and job.get('updated'):
                    entry['run_seconds'] = round(entry['server_seconds'], 1)
                    entry['queue_seconds'] = round(max(0.0, job['updated'] - job['created'] - entry['server_seconds']), 1)
                entry['pages'] = job.get('pages')
                if job['status'] == 'succeeded':
                    result = next(a for a in job['artifacts'] if a['kind'] == 'result')
                    code, data = client.call(f"/v1/jobs/{entry['job']}/artifacts/{result['id']}", timed='download')
                    entry['result_bytes'] = len(data) if code == 200 else 0
                    if code == 200:
                        suffix = result['filename'].rsplit('.', 1)[-1].lower()
                        folder = Path(args.results) / 'jobs' / entry['filename'].rsplit('.', 1)[0]
                        (folder / ('result.' + suffix)).write_bytes(data)
                        entry['result_kind'] = suffix
                        entry['result_data'] = data
                open_jobs.remove(entry)
        time.sleep(POLL_JOB)


def check(entries):
    codes = {e['code'] for e in entries}
    for e in entries:
        problems = e.setdefault('problems', [])
        if not e.get('job'):
            continue
        if e.get('status') != 'succeeded':
            problems.append(f"ended {e.get('status')} ({e.get('error_code')})")
            continue
        data = e.pop('result_data', None)
        if not data:
            problems.append('result could not be downloaded')
            continue
        if e.get('result_kind') != e['kind']:
            problems.append(f"result is .{e.get('result_kind')}, uploaded .{e['kind']}")
            continue
        try:
            text, units = result_text(e['kind'], data)
        except Exception as exc:  # noqa: BLE001
            problems.append(f'result does not open: {exc}')
            continue
        flat = ''.join(text.split())
        if e['code'] not in flat:
            problems.append(f"its reference code {e['code']} is missing from the result")
        others = sorted(c for c in codes if c != e['code'] and c in flat)
        if others:
            problems.append(f'another document\'s code is in the result: {", ".join(others)}')
        if e['operation'] != 'translation' and e['email'] in text:
            problems.append(f"the email address {e['email']} was not redacted")
        if not e.get('listed'):
            problems.append('never shown in the job list')


def stats(values):
    if not values:
        return None
    ordered = sorted(values)
    return {'count': len(ordered), 'median': round(statistics.median(ordered), 3),
            'p95': round(ordered[max(0, int(round(0.95 * len(ordered))) - 1)], 3),
            'max': round(ordered[-1], 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('results')
    parser.add_argument('--url', default='http://127.0.0.1:8080')
    parser.add_argument('--users', type=int, default=5)
    parser.add_argument('--docs-per-user', type=int, default=3)
    parser.add_argument('--stagger', type=float, default=20.0, help='people start within this many seconds')
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args()
    results = Path(args.results)
    results.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    docs = plan(args.users, args.docs_per_user, rng)
    shared = {'lock': threading.Lock(), 'jobs': [], 'timings': {}, 'max_running': 0}
    started = time.time()
    threads = []
    for user in range(1, args.users + 1):
        own = [d for d in docs if d[0] == user]
        t = threading.Thread(target=person, args=(user, own, args, shared, random.Random(args.seed * 100 + user)))
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
    wall = time.time() - started
    entries = sorted(shared['jobs'], key=lambda e: (e['user'], e['doc']))
    check(entries)
    for e in entries:  # the browser's view when the server gave no stage times
        if 'queue_seconds' not in e and e.get('started_seen') and e.get('uploaded'):
            e['queue_seconds'] = round(e['started_seen'] - e['uploaded'], 1)
        if 'run_seconds' not in e and e.get('finished_seen') and e.get('started_seen'):
            e['run_seconds'] = round(e['finished_seen'] - e['started_seen'], 1)
    failed = [e for e in entries if e['problems']]
    summary = {
        'url': args.url, 'users': args.users, 'documents': len(entries), 'wall_seconds': round(wall, 1),
        'succeeded': sum(e.get('status') == 'succeeded' for e in entries),
        'checks_failed': len(failed), 'max_jobs_running_together': shared['max_running'],
        'website_seconds': {k: stats(v) for k, v in sorted(shared['timings'].items())},
        'queue_seconds': stats([e['queue_seconds'] for e in entries if 'queue_seconds' in e]),
        'run_seconds': stats([e['run_seconds'] for e in entries if 'run_seconds' in e]),
        'jobs': [{k: v for k, v in e.items() if k != 'result_data'} for e in entries],
    }
    (results / 'summary.json').write_text(json.dumps(summary, indent=1), encoding='utf-8')
    lines = [f"# Load test: {args.users} people at once", '',
             f"{len(entries)} documents ({args.docs_per_user} per person; PDF, Word and PowerPoint; translation, "
             f"PII and both), {summary['succeeded']} succeeded, {len(failed)} with a failed check. "
             f"Wall time {wall / 60:.1f} min; at most {shared['max_running']} jobs ran at the same time.", '',
             '## How fast the website answered while jobs ran', '',
             '| Request | Count | Median s | 95% s | Slowest s |', '|---|---|---|---|---|']
    for name, s in summary['website_seconds'].items():
        if s:
            lines.append(f"| {name} | {s['count']} | {s['median']} | {s['p95']} | {s['max']} |")
    for label, key in (('Waiting in the queue', 'queue_seconds'), ('Running', 'run_seconds')):
        s = summary[key]
        if s:
            lines.append(f"\n{label}: median {s['median']} s, 95% {s['p95']} s, longest {s['max']} s.")
    lines += ['', '## Every document', '', '| Person | File | Job | Status | Queue s | Run s | Problems |',
              '|---|---|---|---|---|---|---|']
    for e in entries:
        lines.append(f"| {e['user']} | {e['filename']} | {e['operation']} → {e['target']} | {e.get('status', '-')} | "
                     f"{e.get('queue_seconds', '-')} | {e.get('run_seconds', '-')} | {'; '.join(e['problems']) or 'none'} |")
    (results / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines[:3]))
    print('Report:', results / 'report.md')
    raise SystemExit(1 if failed else 0)


if __name__ == '__main__':
    main()
