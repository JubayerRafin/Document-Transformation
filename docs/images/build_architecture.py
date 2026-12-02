"""TransformX architecture diagram, release v1.0 (3 Dec 2026), in English and Korean.

    python docs/images/build_architecture.py

then render each SVG to PNG at twice its size, for example with a browser:
    msedge --headless --force-device-scale-factor=2 --window-size=1600,968 --screenshot=architecture-v1.0-en.png architecture-v1.0-en.svg

Starts from the prototype v2 diagram (architecture-v2-prototype.svg, 21 Nov), updates it to what
v1.0 is, adds a strip with the final evaluation results, and writes
architecture-v1.0-en.svg and architecture-v1.0-ko.svg next to this script.
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = (HERE / 'architecture-v2-prototype.svg').read_text(encoding='utf-8')

# Every text of the diagram: v2 English text -> (v1.0 English, v1.0 Korean).
TEXT = {
    'Self-hosted System Architecture': ('Self-hosted System Architecture', '자체 서버 시스템 구조'),
    'Browser': ('Browser', '브라우저'),
    'Team · Mentor': ('Company users · Team', '회사 사용자 · 팀'),
    'Private link': ('Private link', '비공개 연결'),
    'SSH tunnel · Optional password': ('SSH tunnel or company network', 'SSH 터널 또는 사내망'),
    'NEXT': ('DELIVERED', '배포 완료'),
    'Docker image · GHCR': ('Docker image · v1.0', 'Docker 이미지 · v1.0'),
    'Cloud host': ('External AI', '외부 AI'),
    'Sign-in': ('Cloud', '클라우드'),
    'Database': ('External DB', '외부 DB'),
    'SELF-HOSTED GPU SERVER': ('COMPANY GPU SERVER (SELF-HOSTED)', '회사 GPU 서버 (자체 운영)'),
    'L40S · 48 GB': ('40 GB+ GPU · TESTED ON L40S', '40 GB 이상 GPU · L40S 검증'),
    'One GPU machine': ('One GPU server', 'GPU 서버 한 대'),
    'Site · Jobs · Models together': ('Site · Jobs · Models · Watchdog', '웹 · 작업 · 모델 · 자동 재시작'),
    'Website': ('Website', '웹사이트'),
    'Upload · Configure · Review': ('Password/PIN · 20 files · Review', '비밀번호/PIN · 20개 업로드 · 검토'),
    'Job manager': ('Job manager', '작업 관리'),
    'Queue · 2 jobs at once · Progress': ('Queue · 2 jobs at once · Progress', '대기열 · 동시 2건 · 진행률'),
    'Local storage': ('Local storage', '로컬 저장소'),
    'Uploads · Results': ('Uploads · Results · Kept', '원본 · 결과 · 보관'),
    'Source PDF': ('Source document', '원본 문서'),
    'INPUT': ('INPUT', '입력'),
    'Original PDF': ('PDF · Word · PPT', 'PDF · Word · PPT'),
    'Digital · Scanned': ('Digital · Scanned', '디지털 · 스캔'),
    '250+ pages': ('Up to 20 files', '최대 20개 파일'),
    'EXTRACTION &amp; OCR': ('EXTRACTION &amp; OCR', '추출 · OCR'),
    'Native page geometry': ('Page structure', '페이지 구조 읽기'),
    'PyMuPDF': ('PyMuPDF · Word/PowerPoint XML', 'PyMuPDF · Word/PowerPoint XML'),
    'Text': ('Text', '텍스트'),
    'Tables': ('Tables', '표'),
    'Figures': ('Figures', '그림'),
    'Image crops': ('Image regions', '이미지 영역'),
    'PaddleOCR': ('PaddleOCR', 'PaddleOCR'),
    'Scans · Image text · 11 scripts': ('+ Tesseract · Scans · 11 languages', '+ Tesseract · 스캔 · 11개 언어'),
    'Text · Regions': ('Text · Regions', '텍스트 · 영역'),
    'Context · Provenance': ('Context · Provenance', '문맥 · 출처'),
    'TRANSFORMATION': ('TRANSFORMATION', '변환'),
    'Context': ('Context', '문맥'),
    'Regions': ('Regions', '영역'),
    'Translation': ('Translation', '번역'),
    'TranslateGemma 12B · 11 languages': ('TranslateGemma 12B · 27B optional', 'TranslateGemma 12B · 27B 선택'),
    'Glossary': ('Glossary', '용어집'),
    'Guard': ('Checks', '값 검증'),
    '2nd model': ('2nd model', '2차 모델'),
    'Combined': ('Combined', '결합'),
    'PII redaction': ('PII redaction', '개인정보 비식별'),
    'Exact source spans': ('Exact source spans', '원문 위치까지 확인'),
    'Reconstruction': ('Reconstruction', '재구성'),
    'BabelDOC + layout fixes': ('BabelDOC · Office in place', 'BabelDOC · Office 원본 유지'),
    'Lines': ('Lines', '줄'),
    'Scans': ('Scans', '스캔'),
    'Fonts': ('Fonts', '글꼴'),
    'Output checks': ('Output checks', '결과 검증'),
    'Page audit': ('Numbers · Privacy re-read', '숫자 · 개인정보 재확인'),
    'PII only': ('PII only', '비식별'),
    'OUTPUT': ('OUTPUT', '출력'),
    'Transformed PDF': ('Transformed file', '변환된 파일'),
    'Preview · Download': ('Same format · Download', '같은 형식 · 다운로드'),
    'Result PDF': ('Result', '결과 파일'),
    'ALWAYS-WARM GPU SERVICES': ('ALWAYS-WARM GPU SERVICES', '상시 대기 GPU 서비스'),
    'vLLM · PII + 2nd model': ('vLLM · PII + 2nd model', 'vLLM · 비식별 + 2차 모델'),
    'Docling tables': ('Docling tables', 'Docling 표 인식'),
    'Shared service': ('Shared service', '공유 서비스'),
    'Layout model': ('Layout model', '레이아웃 모델'),
    'Preloaded workers': ('Preloaded · CPU fallback', '미리 로드 · CPU 대체'),
    'ARTIFACTS &amp; EVALUATION': ('ARTIFACTS &amp; EVALUATION', '기록 · 평가'),
    'Test corpus': ('Test data', '테스트 문서'),
    'Dev + Held-out · 11 languages': ('Fresh sets · WMT24++ · 11 languages', '신규 평가셋 · WMT24++ · 11개 언어'),
    'Real manual · 250-page PDF': ('1,300 jobs · 76,000 segments', '작업 1,300건 · 문장 76,000개'),
    'Run artifacts': ('Run artifacts', '실행 기록'),
    'Independent evaluation': ('Independent evaluation', '독립 평가'),
    'IoU · SSIM · CER/WER · Translation · PII': ('COMET · MetricX · CER · PII · Layout', 'COMET · MetricX · CER · 개인정보 · 레이아웃'),
    'Page audit · Before/after runs': ('Load test · Before/after runs', '부하 테스트 · 수정 전후 비교'),
    'Human review': ('Human review', '사람 검토'),
    'Compare · Annotate': ('Compare · Annotate', '비교 · 주석'),
}

# The final evaluation (output/final-evaluation-20261203/REPORT.md): label, value, note.
RESULTS = {
    'en': ('v1.0 RESULTS · 3 DEC 2026', [
        ('Business documents', 'COMET 0.92', '420 files · 3 sets'),
        ('Real text (WMT24++)', 'COMET 0.82', '19,200 segments'),
        ('Scanned pages', '0.7% errors', '33 scans · 11 languages'),
        ('Personal data', '99.9% found', '3,102 values'),
        ('10 users at once', 'All correct', 'Website 10 ms'),
    ]),
    'ko': ('v1.0 평가 결과 · 2026.12.03', [
        ('업무 문서 번역', 'COMET 0.92', '420개 파일 · 3개 세트'),
        ('실제 텍스트 번역', 'COMET 0.82', 'WMT24++ · 19,200개 문장'),
        ('스캔 문서 OCR', '문자 오류 0.7%', '33장 · 11개 언어'),
        ('개인정보 탐지', '99.9%', '3,102개 값'),
        ('동시 사용자 10명', '모두 정상', '웹 응답 10 ms'),
    ]),
}


def replace_once(svg, old, new):
    assert svg.count(old) == 1, (old, svg.count(old))
    return svg.replace(old, new)


def build(lang):
    svg = BASE
    i = 0 if lang == 'en' else 1
    for old, pair in TEXT.items():
        token = f'>{old}<'
        assert token in svg, old
        svg = svg.replace(token, f'>{pair[i]}<')
    if lang == 'ko':
        svg = replace_once(svg, 'font-family="Segoe UI, Arial, sans-serif"', 'font-family="Malgun Gothic, Segoe UI, Arial, sans-serif"')
    # A taller page for the results strip.
    svg = replace_once(svg, 'width="1600" height="900" viewBox="0 0 1600 900"', 'width="1600" height="968" viewBox="0 0 1600 968"')
    svg = replace_once(svg, '<rect width="1600" height="900" fill="#F7FBFE"/>', '<rect width="1600" height="968" fill="#F7FBFE"/>')
    # Release label instead of the prototype label.
    svg = replace_once(svg, '>PROTOTYPE V2<', '>RELEASE V1.0<')
    svg = replace_once(svg, '>21 NOV 2026<', '>3 DEC 2026<' if lang == 'en' else '>2026.12.03<')
    # "No outside service": the AI model, cloud and database icons, crossed out.
    no_outside = 'NO OUTSIDE SERVICE' if lang == 'en' else '외부 전송 없음'
    svg = replace_once(svg, '<text x="1188" y="136" font-size="12" font-weight="700" fill="#9A5A5A" letter-spacing=".6">RETIRED</text>',
                       ('<text x="1188" y="128" font-size="12" font-weight="700" fill="#9A5A5A" letter-spacing=".6">NO OUTSIDE</text>'
                        '<text x="1188" y="145" font-size="12" font-weight="700" fill="#9A5A5A" letter-spacing=".6">SERVICE</text>')
                       if lang == 'en' else
                       f'<text x="1188" y="136" font-size="13" font-weight="700" fill="#9A5A5A" letter-spacing=".4">{no_outside}</text>')
    svg = replace_once(svg, '<use href="#i-cloud" x="1290" y="104"', '<use href="#i-chip" x="1290" y="104"')
    svg = replace_once(svg, '<use href="#i-key" x="1375" y="104"', '<use href="#i-cloud" x="1375" y="104"')
    # Delivered, not "next": a solid border.
    svg = replace_once(svg, '<rect x="862" y="106" width="250" height="50" rx="25" fill="#FFFFFF" stroke="#2F8FCB" stroke-width="1.4" stroke-dasharray="5 4"/>',
                       '<rect x="862" y="106" width="250" height="50" rx="25" fill="#E3F6EC" stroke="#0E8F5E" stroke-width="1.6"/>')
    # The GPU label is longer: its icon moves left.
    svg = replace_once(svg, '<use href="#i-chip" x="1424" y="194"', '<use href="#i-chip" x="1300" y="194"' if lang == 'en' else '<use href="#i-chip" x="1328" y="194"')
    # The three formats in a smaller size, to fit the input box.
    svg = replace_once(svg, 'class="t" font-size="15">PDF · Word · PPT<', 'class="t" font-size="13.5">PDF · Word · PPT<')
    # A wider "up to 20 files" badge.
    svg = replace_once(svg, '<rect x="88" y="576" width="84" height="19" rx="9.5" fill="#E3F6EC"/>',
                       '<rect x="74" y="576" width="112" height="19" rx="9.5" fill="#E3F6EC"/>')
    # Results strip.
    title, items = RESULTS[lang]
    strip = [f'<text x="60" y="902" class="lab">{title}</text>']
    width, gap, x = 288, 11, 60
    for label, value, note in items:
        strip.append(f'<rect x="{x}" y="910" width="{width}" height="48" rx="10" fill="#FFFFFF" stroke="#0E8F5E" stroke-width="1.4"/>'
                     f'<text x="{x + 14}" y="929" class="xs" font-weight="700" fill="#0B2A4A">{label}</text>'
                     f'<text x="{x + 14}" y="948" class="xs">{note}</text>'
                     f'<text x="{x + width - 14}" y="942" text-anchor="end" font-size="19" font-weight="800" fill="#0E8F5E">{value}</text>')
        x += width + gap
    svg = svg.replace('</svg>', '\n<!-- final evaluation results -->\n' + '\n'.join(strip) + '\n</svg>')
    out = HERE / f'architecture-v1.0-{lang}.svg'
    out.write_text(svg, encoding='utf-8')
    print('wrote', out)


if __name__ == '__main__':
    build('en')
    build('ko')
