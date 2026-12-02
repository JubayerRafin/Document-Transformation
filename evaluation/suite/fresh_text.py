"""Fresh text into English for a before/after check of a translation fix, as Word files.

    python -m evaluation.suite.fresh_text DOCS [--wiki-paragraphs 300] [--ntrex-lines 1000]

Two sources, never used before in TransformX's development or evaluation:

  wikipedia  Bengali Wikipedia paragraphs that write numbers in Bengali digits (CC BY-SA), picked
             from random articles. No reference translation: scored reference-free (MetricX-24 QE,
             COMET-QE) and by how many paragraphs stay untranslated.
  ntrex      NTREX-128 (Microsoft, CC BY-SA 4.0): news sentences professionally translated from
             English into 128 languages. Bengali, Arabic and Hindi into English, scored against the
             English original. Its numbers are in 0-9, so it checks that nothing else changed.

The files have the layout evaluation/suite/wmt24pp.py writes (manifest.json, one paragraph per
segment), so its `run` and `segments` commands translate and collect them.
"""
import argparse
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from evaluation.suite.wmt24pp import PER_FILE, clean, write_docx

AGENT = {'User-Agent': 'transformx-evaluation/1.0 (translation quality check; contact via repository)'}
BENGALI_DIGIT = re.compile('[০-৯]')
NTREX = 'https://raw.githubusercontent.com/MicrosoftTranslator/NTREX/main/NTREX-128/newstest2019-{}.txt'


def fetch(url):
    for attempt in range(8):
        request = urllib.request.Request(url, headers=AGENT)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                # One line per sentence: a downloaded "\r\n" written again on Windows became "\r\r\n",
                # an empty line after each sentence, which paired every sentence with the wrong English
                # reference (found and corrected, 2026-12-03).
                return response.read().decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(10 * (attempt + 1))  # Wikipedia asks scripts to slow down
    raise RuntimeError('the server kept refusing requests (429): ' + url)


# Words that come with numbers (in the year, AD, born, founded, population, area, km): articles are
# found through Wikipedia's search for each, so most introductions hold Bengali digits.
SEARCH_WORDS = ['সালে', 'খ্রিস্টাব্দে', 'জন্ম', 'প্রতিষ্ঠিত', 'জনসংখ্যা', 'আয়তন', 'কিলোমিটার', 'নির্বাচন']
# A second set, from other articles, for measuring a fix found with the first (--second).
SECOND_WORDS = ['বিশ্ববিদ্যালয়', 'নদী', 'উপজেলা', 'চলচ্চিত্র', 'খেলোয়াড়', 'মন্দির', 'বই', 'গ্রাম']


def wikipedia_paragraphs(count, cache, words=SEARCH_WORDS, name='bn-wikipedia.json', exclude=()):
    """Introduction paragraphs of 80-700 characters with Bengali digits, one per article."""
    path = cache / name
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    api = 'https://bn.wikipedia.org/w/api.php?'
    pages = []
    for word in words:
        query = urllib.parse.urlencode({'action': 'query', 'format': 'json', 'list': 'search', 'srsearch': word,
                                        'srnamespace': 0, 'srlimit': 100})
        pages += [hit['pageid'] for hit in json.loads(fetch(api + query))['query']['search']]
        time.sleep(1.5)
    pages = [p for p in dict.fromkeys(pages) if str(p) not in exclude]
    found = []
    for n in range(0, len(pages), 20):   # introductions come 20 at a time (full texts only one)
        query = urllib.parse.urlencode({'action': 'query', 'format': 'json', 'prop': 'extracts|info', 'exintro': 1,
                                        'explaintext': 1, 'exlimit': 20, 'inprop': 'url',
                                        'pageids': '|'.join(map(str, pages[n:n + 20]))})
        for page in json.loads(fetch(api + query)).get('query', {}).get('pages', {}).values():
            for paragraph in (page.get('extract') or '').split('\n'):
                paragraph = clean(paragraph.strip())
                if 80 <= len(paragraph) <= 700 and BENGALI_DIGIT.search(paragraph):
                    found.append({'id': f"{page['pageid']}", 'src': paragraph, 'url': page.get('fullurl')})
                    break  # one paragraph per article keeps the set varied
        if len(found) >= count:
            break
        time.sleep(1.5)
    path.write_text(json.dumps(found[:count], ensure_ascii=False, indent=1), encoding='utf-8')
    return found[:count]


def files(manifest, docs, name, source, rows, domain):
    folder = docs / f'{source}-en'
    folder.mkdir(parents=True, exist_ok=True)
    for n in range(0, len(rows), PER_FILE):
        part = rows[n:n + PER_FILE]
        file = f'{name}-{source}-en-{n // PER_FILE + 1:02d}.docx'
        write_docx(folder / file, [r['src'] for r in part])
        manifest.append({'file': f'{source}-en/{file}', 'source': source, 'target': 'en', 'variant': name,
                         'segments': [{'id': r['id'], 'domain': domain, 'document': name, 'src': r['src'],
                                       'ref': r.get('ref')} for r in part]})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('docs')
    parser.add_argument('--wiki-paragraphs', type=int, default=300)
    parser.add_argument('--ntrex-lines', type=int, default=1000)
    parser.add_argument('--second', metavar='FIRST_DOCS',
                        help='a second Bengali Wikipedia set from other articles than FIRST_DOCS (no NTREX)')
    args = parser.parse_args()
    docs = Path(args.docs)
    cache = docs / 'sources'
    cache.mkdir(parents=True, exist_ok=True)
    manifest = []
    if args.second:
        first = json.loads((Path(args.second) / 'sources' / 'bn-wikipedia.json').read_text(encoding='utf-8'))
        rows = wikipedia_paragraphs(args.wiki_paragraphs, cache, SECOND_WORDS, 'bn-wikipedia-2.json',
                                    exclude={r['id'] for r in first})
        files(manifest, docs, 'wikipedia2', 'bn', rows, 'wikipedia')
        (docs / 'manifest.json').write_text(json.dumps({'sources': ['bn.wikipedia.org (CC BY-SA)'], 'files': manifest},
                                                       ensure_ascii=False, indent=1), encoding='utf-8')
        print(len(manifest), 'files,', sum(len(f['segments']) for f in manifest), 'segments')
        return
    files(manifest, docs, 'wikipedia', 'bn', wikipedia_paragraphs(args.wiki_paragraphs, cache), 'wikipedia')
    english = fetch(NTREX.format('src.eng')).split('\n')
    for lang, code in (('bn', 'ben'), ('ar', 'arb'), ('hi', 'hin')):
        path = cache / f'ntrex-{code}.txt'
        if not path.exists():
            path.write_text(fetch(NTREX.format('ref.' + code)), encoding='utf-8', newline='\n')
        lines = path.read_text(encoding='utf-8').replace('\r\n', '\n').split('\n')
        rows = [{'id': f'ntrex-{i}', 'src': clean(s), 'ref': clean(e)}
                for i, (s, e) in enumerate(zip(lines, english)) if s.strip() and e.strip()][:args.ntrex_lines]
        files(manifest, docs, 'ntrex', lang, rows, 'ntrex-news')
    (docs / 'manifest.json').write_text(json.dumps({'sources': ['bn.wikipedia.org (CC BY-SA)',
                                                                'MicrosoftTranslator/NTREX (CC BY-SA 4.0)'],
                                                    'files': manifest}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(len(manifest), 'files,', sum(len(f['segments']) for f in manifest), 'segments')


if __name__ == '__main__':
    main()
