"""Shared document engine, executed locally or in an isolated server job."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import time
from uuid import uuid4
import pymupdf

from extraction.coordinator import extract_pdf,content_ir,text_regions
from transformation.office.package_ir import inspect_package,extract_package,write_package
from transformation.validation.privacy import detect,mask
from transformation.pdf.runner import write_manifest,LANGUAGES
from transformation.profiling import timed


def save_json(path,value):
    Path(path).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


def redact_pdf(data,ir,findings,style='box',boxes=None):
    from transformation.validation.value_redaction import redact_pdf as precise_redact
    return precise_redact(data,ir,findings,style=style,boxes=boxes)


def failure_code(exc):
    """Reason code for the hosted API; the free-text error stays in the private run folder."""
    from transformation.validation.value_redaction import RedactionLocalizationError,RedactionVerificationError
    if isinstance(exc,RedactionLocalizationError):return 'REDACTION_REVIEW_REQUIRED'
    if isinstance(exc,RedactionVerificationError):return exc.code
    if isinstance(exc,TimeoutError):return 'ENGINE_TIMEOUT'
    return 'ENGINE_FAILED'


FINAL_CHECK_ROUNDS=3


def _engine_review_warnings(acceptance):
    """Readable warnings for paragraphs the PDF engine delivered but flagged (transformation/pdf/runner.py)."""
    acceptance=acceptance or {}
    notes={'untranslated_paragraphs':'{} paragraph(s) stayed in the source language because every translation attempt changed a protected value; review them.',
           'mixed_script_paragraphs':'{} paragraph(s) contain letters from a third writing system (for example Japanese kana in Korean text); review them.',
           'shrunk_paragraphs':'{} paragraph(s) were drawn with a smaller font to fit their space; review them.'}
    return [text.format(acceptance[key]) for key,text in notes.items() if isinstance(acceptance.get(key),int) and acceptance[key]>0]


def _overlaps(a,b):
    """At least half of final-check area a (page fractions) lies inside area b on the same page: text
    read under a mask, so the mask did not hide it. Any shared area was counted before, and OCR noise
    on an equipment photo touching an earlier mask by 0.35 pt failed a whole Cisco manual
    (2026-11-23)."""
    if a['page']!=b['page']:return False
    width=min(a['x']+a['width'],b['x']+b['width'])-max(a['x'],b['x'])
    height=min(a['y']+a['height'],b['y']+b['height'])-max(a['y'],b['y'])
    return width>0 and height>0 and width*height>=.5*a['width']*a['height']


def _document_glossary(options,ir,run,info):
    """The document's translation glossary: inherited (a figure run of a larger job), built with the
    PII server's instruction-following model, or {} (disabled, no such server, or the request
    failed: translation then runs without it, as before)."""
    if 'glossary' in options: return options['glossary'] or {}
    if options.get('use_glossary') is False or not options.get('pii_endpoint') or not options.get('pii_model'): return {}
    from transformation.pdf.runner import LANGUAGES
    target=options.get('target','ko'); source=options.get('source','en')
    language=next((n for n,c in LANGUAGES.items() if c==target),target)
    source_name=next((n for n,c in LANGUAGES.items() if c==source),source)
    started=time.monotonic()
    try:
        from transformation.llm.glossary import build
        glossary=build(ir,language,options['pii_endpoint'],options['pii_model'],source_name)
    except Exception as exc:  # advisory: never fail a translation over its glossary
        info.setdefault('warnings',[]).append('Translation glossary unavailable; terms may vary between paragraphs.')
        save_json(run/'translation-glossary.json',{'error':type(exc).__name__,'detail':str(exc)[:300]})
        return {}
    # The customer's own terms (and product names kept as written) always win: an automatic entry for
    # the same term, or one containing it ("Employee ID" for "employee"), would otherwise translate a
    # whole-label paragraph its own way before they are applied.
    configured=[t for t in (options.get('terminology') or {})]
    if configured:
        import re
        contains=re.compile(r'(?<!\w)(?:'+'|'.join(re.escape(t) for t in configured)+r')(?!\w)',re.IGNORECASE)
        glossary={s:t for s,t in glossary.items() if not contains.search(s)}
    save_json(run/'translation-glossary.json',{'language':language,'terms':glossary,
        'seconds':round(time.monotonic()-started,2),'review_status':'model proposal; not human-approved'})
    info['glossary_terms']=len(glossary)
    return glossary


def _start_glossary(options,ir,run,info):
    """Build the glossary in the background while BabelDOC reads the page layout (several seconds,
    no translation server needed), instead of before it (2.6-5.2 s per document, 2026-11-17). The
    translator waits for the file only if it reaches its first paragraph sooner. Returns
    (thread, file) or None when there is no glossary to build (an inherited one is used directly)."""
    if 'glossary' in options or options.get('use_glossary') is False or not options.get('pii_endpoint') or not options.get('pii_model'):
        return None
    import threading
    path=run/'glossary-terms.json'
    def work():
        try:
            glossary=_document_glossary(options,ir,run,info)
        finally:
            temporary=path.with_suffix('.tmp')
            temporary.write_text(json.dumps(locals().get('glossary') or {},ensure_ascii=False),encoding='utf-8')
            temporary.replace(path)
    thread=threading.Thread(target=work,name='translation-glossary',daemon=True)
    thread.start()
    return thread,path


def _pii_memo_path(folder,run,data,ir,categories,model,assist,known_values):
    """Where the PII answers for exactly these inputs are kept within one job (None: no memo).
    Keyed on the document bytes, its extracted IR (with this sub-run's own folder name removed)
    and the detection settings; any difference is a miss and the model is asked as usual."""
    if not folder: return None
    blob=json.dumps({'ir':ir,'categories':list(categories),'model':model,'assist':bool(assist),
                     'known':known_values},sort_keys=True,default=str,ensure_ascii=False)
    for name in sorted({json.dumps(str(run))[1:-1],json.dumps(run.as_posix())[1:-1]},key=len,reverse=True):
        blob=blob.replace(name,'<run>')  # as written inside JSON strings (Windows backslashes are escaped)
    key=hashlib.sha256(data+blob.encode()).hexdigest()
    Path(folder).mkdir(parents=True,exist_ok=True)
    return Path(folder)/(key+'.json')


def run_pipeline(data,filename,*,output_kind='pdf',redact=False,pii_categories=(),pii_assist=True,
                 visual_analysis=False,table_strategy='auto',translate=True,root=Path('runs/transformation'),**options):
    if not isinstance(data,(bytes,bytearray,memoryview)) or not len(data):
        raise ValueError('No document bytes are available. Remove the old upload and upload the document again before starting.')
    data=bytes(data)
    source_extraction_cache=options.pop('source_extraction_cache',None)
    isolated_figure_slots=options.pop('isolated_figure_slots',False)
    # Engine-internal switches; never forwarded to the PDF/translation runners.
    privacy_check=options.pop('privacy_verification',True)
    pii_workers=int(options.pop('pii_workers',8))
    known_values=list(options.pop('known_pii_values',()) or ())
    llm_metrics=bool(options.pop('llm_metrics',True))
    # Figure sub-runs of a translation + PII job (transformation/ocr/pdf_assets.py): a first pass
    # stops after PII detection and stores its answers here; the second pass reuses them, so the
    # GPU switches between the PII and translation models once instead of twice per figure.
    pii_memo=options.pop('pii_memo',None)
    stop_after_pii=bool(options.pop('stop_after_pii',False))
    # Per-job masking style and values the customer wants kept visible. Read with get(), not pop(),
    # so figure sub-runs (which copy these options) apply the same policy.
    pii_style=options.get('pii_style') or 'box'
    from transformation.validation.value_redaction import STYLES as _styles
    if pii_style not in _styles:raise ValueError('Unknown masking style.')
    pii_keep=[k for k in (options.get('pii_keep') or ()) if isinstance(k,str) and k.strip()]
    # PII-only jobs need text blocks and table headers, not Docling's table model
    # (seconds per page on CPU); translation keeps the configured strategy.
    pii_strategy=options.pop('pii_table_strategy','native')
    if not translate and pii_strategy in {'auto','native','docling'}:table_strategy=pii_strategy
    figure_engine=options.pop('figure_engine','babeldoc')
    if figure_engine not in {'babeldoc','ocr-slots'}:
        raise ValueError('figure_engine must be babeldoc or ocr-slots.')
    if isolated_figure_slots and redact:
        raise ValueError('Figure slot mode supports translation only.')
    nativeized_ir_mode=options.pop('nativeized_ir_mode','reextract')
    if nativeized_ir_mode not in {'reextract','reuse'}:
        raise ValueError('nativeized_ir_mode must be reextract or reuse.')
    from transformation.office.office import LEGACY,modernize
    if Path(filename).suffix.lower() in LEGACY:
        # A .doc or .ppt is processed as the .docx or .pptx LibreOffice converts it to.
        data,filename=modernize(data,filename)
        output_kind={'doc':'docx','ppt':'pptx'}.get(output_kind,output_kind)
    kind=Path(filename).suffix.lower().lstrip('.')
    if kind not in {'pdf','docx','pptx'} or output_kind not in {'pdf','docx','pptx'}:
        raise ValueError('Choose PDF, DOCX or PPTX.')
    if not translate and not redact: raise ValueError('Select translation, PII redaction, or both.')
    if redact and not pii_categories: raise ValueError('Select at least one PII category.')
    if redact and not pii_assist and any(c not in {'Email addresses','Phone numbers'} for c in pii_categories):
        raise ValueError('Names, addresses, identifiers and bank accounts require model-assisted detection.')
    started=time.monotonic(); limit=options.get('timeout',3600)
    run=Path(root).resolve()/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:8]); (run/'output').mkdir(parents=True)
    source=run/('source.'+kind); source.write_bytes(data)
    info={'run_id':run.name,'run_dir':str(run),'source_name':filename,'source_format':kind,'output_format':output_kind,
          'source_sha256':hashlib.sha256(data).hexdigest(),'status':'starting','stage':'analysis',
          'integration_version':'separate-workflows-v3-deep-doc','review_status':'requires_human_review',
          'pii_redaction':redact,'warnings':[],'operations':{'translate':translate,'redact':redact},
          'protected_values':options.get('protected_values',[]),'document_context':options.get('document_context','')}
    def emit(stage):
        if stage!='failed' and time.monotonic()-started>limit: raise TimeoutError('Document exceeded the run time limit.')
        info.update(stage=stage,seconds=round(time.monotonic()-started,1)); write_manifest(run,info); return deepcopy(info)
    endpoint=options.get('translation_endpoint',options.get('endpoint','http://127.0.0.1:11434/v1'))
    model=options.get('translation_model',options.get('model','translategemma:12b'))
    pii_endpoint=options.get('pii_endpoint',options.get('endpoint','http://127.0.0.1:11434/v1'))
    pii_model=options.get('pii_model',options.get('model','qwen3.5:9b'))
    options=dict(options,model=model,endpoint=endpoint,translation_model=model,translation_endpoint=endpoint,
                 pii_model=pii_model,pii_endpoint=pii_endpoint)
    info['workflow']='translation_and_pii' if translate and redact else 'translation' if translate else 'pii'
    info['figure_translation_engine']=figure_engine
    info['isolated_figure_slots']=bool(isolated_figure_slots)
    info['source_language']=options.get('source','en')
    info['target_language']=options.get('target','ko') if translate else None
    info['models']={'translation':{'model':model,'endpoint':endpoint,'enabled':translate},
                    'pii':{'model':pii_model,'endpoint':pii_endpoint,'enabled':redact}}
    yield emit('analysis')
    try:
        from transformation.analysis.document_analysis import analyze_pdf
        visual_endpoint,visual_model=(endpoint,model) if translate else (pii_endpoint,pii_model)
        info['models']['visual_analysis']={'model':visual_model,'endpoint':visual_endpoint,'enabled':visual_analysis}
        analysis=analyze_pdf(data,visual_endpoint,visual_model,visual_analysis) if kind=='pdf' else inspect_package(data,kind)
        if kind!='pdf' and visual_analysis:
            from transformation.office.office import to_pdf
            preview=to_pdf(data,filename)
            analysis['visual_analysis']=analyze_pdf(preview,visual_endpoint,visual_model,True)
        save_json(run/'document-analysis.json',analysis)
        info['status']='processing'; yield emit('extraction')
        with timed(run,'source_extraction',strategy=table_strategy):
            if kind=='pdf' and source_extraction_cache:
                from extraction.source_cache import extract as extract_cached
                document,evidence=extract_cached(source,run,table_strategy,analysis,source_extraction_cache)
                info['source_extraction_cache']=evidence
                ir=content_ir(document)
            else:
                ir=content_ir(extract_pdf(source,run,table_strategy,analysis,defer_figures=True)) if kind=='pdf' else extract_package(data,filename)
        # Scanned pages receive OCR before transformation and PII detection.
        if kind=='pdf':
            from transformation.analysis.document_profile import profile_pdf
            profile=profile_pdf(data)
            for unit,profile_page in zip(ir['units'],profile['pages']):
                if profile_page['kind'] not in {'image_only','vector_or_empty'}: continue
                folder=run/'ocr'/unit['id']; folder.mkdir(parents=True)
                with pymupdf.open(stream=data,filetype='pdf') as pdf, pymupdf.open() as single:
                    original_page=pdf[unit['number']-1]
                    if profile_page['kind']=='vector_or_empty' and not original_page.get_drawings():
                        unit['blank_page']=True; continue
                    # Outlined text and rotated scans become an upright raster
                    # for the same Paddle route; original upload stays untouched.
                    if original_page.rotation or profile_page['kind']=='vector_or_empty':
                        raster=single.new_page(width=original_page.rect.width,height=original_page.rect.height)
                        # Keep the scan's native density (or ~216 dpi for vectors), not PyMuPDF's 72 dpi default.
                        from tools.ocr.raster_policy import render_page
                        raster.insert_image(raster.rect,pixmap=render_page(original_page)[0])
                    else: single.insert_pdf(pdf,from_page=unit['number']-1,to_page=unit['number']-1)
                    page_data=single.tobytes(); (folder/'source.pdf').write_bytes(page_data)
                recognition=options.get('ocr_recognition_dir')
                cache_folder=None
                if not recognition and options.get('ocr_cache_root'):
                    from transformation.ocr.cache import location,lookup
                    import os
                    cache_folder=location(page_data,options.get('source','en'),'gpu' if options.get('ocr_remote') or os.environ.get('TRANSFORMX_OCR_DEVICE')=='gpu:0' else 'cpu',options['ocr_cache_root'])
                    recognition=lookup(cache_folder)
                    if recognition:
                        info['ocr_progress']={'stage':'reused_verified_source_evidence','recognition_dir':recognition}
                        yield emit('extraction')
                if not recognition:
                    ocr_output=folder/'paddle'
                    if cache_folder:
                        cache_folder.mkdir(parents=True,exist_ok=True)
                        ocr_output=cache_folder/('attempt-'+uuid4().hex[:8])
                    if options.get('ocr_remote'):
                        from transformation.ocr.remote_ocr import run_remote
                        events=run_remote(folder/'source.pdf',ocr_output,options['ocr_remote'],timeout=max(1,min(int(limit-(time.monotonic()-started)),1200)),source_language=options.get('source','en'))
                    elif options.get('ocr_python'):
                        from transformation.ocr.paddle_pipeline import run_ocr
                        events=run_ocr(folder/'source.pdf',ocr_output,options['ocr_python'],timeout=max(1,min(int(limit-(time.monotonic()-started)),1200)),source_language=options.get('source','en'))
                    else: raise ValueError('Scanned pages require a PaddleOCR mode before transformation.')
                    for progress in events:
                        info['ocr_progress']=progress; yield emit('extraction')
                    recognition=progress['recognition_dir']
                elif options.get('ocr_recognition_dir') and len(ir['units'])!=1: raise ValueError('Saved OCR supports only a matching single-page upload.')
                from transformation.ocr.paddle_handoff import prepare
                try:
                    with timed(run,'ocr_handoff',page=unit['number']):
                        # A blank or illegible detector box is kept as a requires-review
                        # region instead of failing the whole document.
                        prepare(page_data,recognition,folder,filename,allow_unreadable=True)
                except ValueError as exc:
                    # The handoff emits this only after verifying source image
                    # and detector hashes. Reuse validated empty evidence too.
                    if cache_folder and str(exc).startswith('No OCR text detected'):
                        from transformation.ocr.cache import publish
                        publish(cache_folder,recognition)
                    raise
                if cache_folder:
                    from transformation.ocr.cache import publish
                    publish(cache_folder,recognition)
                observed=json.loads((folder/'ocr-document.json').read_text(encoding='utf-8'))
                unit['regions']=observed['pages'][0]['regions']
                for region in unit['regions']: region['id']=unit['id']+':'+region['id']
                unit['ocr_recognition_dir']=str(recognition)
                unit['ocr_folder']=str(folder)
                ir['warnings'].extend(observed['warnings'])
        if kind=='pdf' and any(u.get('ocr_folder') for u in ir['units']):
            from extraction.backends.raster_tables import enrich as enrich_raster_tables
            enrich_raster_tables(data,ir)
        if kind=='pdf':
            from extraction.figures import enrich_figures
            with timed(run,'spatial_figures'):
                enrich_figures(source,ir,run/'extraction')
        from transformation.llm.terminology import schema_terms
        terms,proposals=schema_terms(ir,options.get('terminology'))
        options['terminology']=terms
        info['terminology']=terms
        # Postal addresses are copied unchanged into translations (transformation/llm/address_literals.py).
        from transformation.llm.address_literals import address_literals
        addresses=address_literals(ir)
        if addresses:
            options['protected_values']=list(dict.fromkeys(list(options.get('protected_values',[]))+addresses))
            info['address_literals']=len(addresses)
        save_json(run/'document-terminology.json',{'terms':terms,'source_proposals':proposals,
            'policy':'preserve_model_names_in_explicit_product_columns; configured terms take precedence',
            'review_status':'source_schema_evidence; not human-approved'})
        save_json(run/'source-ir.json',ir)
        info['components']={'analysis':'visual_and_structural' if visual_analysis else 'structural',
            'extraction':ir['backend'],'shared_ir':'transformx-content-1',
            'native_office_reconstruction':'original_ooxml_package',
            'pdf_reconstruction':'babeldoc_with_guarded_ocr_nativeization',
            'office_images':'same_paddle_and_translation_pipeline_when_configured'}
        safe_data=data; findings=[]; analyzed_texts=[]
        if kind!='pdf' and ir['assets']:
            if options.get('ocr_python') or options.get('ocr_remote'):
                from transformation.office.office_assets import process
                for asset_event in process(safe_data,filename,run,translate,redact,pii_categories,pii_assist,options):
                    if 'result' in asset_event: safe_data=asset_event['result']; info['image_processing']=asset_event['reports']
                    else: info['image_progress']=asset_event['part']; yield emit('image_ocr')
            else: info['warnings'].append('Office images require a fresh PaddleOCR mode; image translation and PII coverage are blocked.')
        if redact:
            yield emit('pii_detection')
            if kind=='pdf':
                # Whole native text blocks (with real line breaks), OCR lines, field
                # labels and a document-wide name pass; see pii_document.py.
                from transformation.validation.pii_document import detect_document
                import os
                # Per-call model timings (tokens, latency) for runtime analysis, scoped to this call.
                previous_run_dir=os.environ.get('TRANSFORMX_RUN_DIR')
                if llm_metrics:os.environ['TRANSFORMX_RUN_DIR']=str(run)
                memo=_pii_memo_path(pii_memo,run,data,ir,pii_categories,pii_model,pii_assist,known_values)
                try:
                  if memo and memo.exists():
                      findings,ir['pii_source_regions'],evidence=json.loads(memo.read_text(encoding='utf-8'))
                      evidence['answers_reused_from_first_pass']=True
                  else:
                      findings,ir['pii_source_regions'],evidence=detect_document(data,ir,pii_categories,pii_endpoint,pii_model,pii_assist,
                                                                               workers=pii_workers,known_values=known_values)
                      if memo:
                          try: memo.write_text(json.dumps([findings,ir['pii_source_regions'],evidence],ensure_ascii=False),encoding='utf-8')
                          except (TypeError,ValueError,OSError): memo.unlink(missing_ok=True)  # no reuse; the second pass asks again
                finally:
                  if llm_metrics and previous_run_dir is None:os.environ.pop('TRANSFORMX_RUN_DIR',None)
                  elif llm_metrics:os.environ['TRANSFORMX_RUN_DIR']=previous_run_dir
                analyzed_texts=evidence.pop('analyzed_texts',[])
                if pii_keep:
                    from transformation.validation.pii_document import split_kept
                    findings,kept=split_kept(findings,pii_keep)
                    if kept:
                        evidence['kept_by_customer_exception']=len(kept)
                        info['warnings'].append(f"{len(kept)} detected value(s) were left visible because they match the job's keep-visible list.")
                if evidence.get('unresolved_units'):
                    info['warnings'].append(f"{len(evidence['unresolved_units'])} text unit(s) were masked whole because the model's answer could not be verified.")
                save_json(run/'pii-detection-evidence.json',evidence)
                save_json(run/'source-ir.json',ir)
            else:
                # Word and PowerPoint: tracked changes accepted and author fields cleared first, then the
                # PDF detector reads the document as LibreOffice draws it, notes and comments included.
                from transformation.office import native as office_native
                safe_data,revisions=office_native.accept_revisions(safe_data,kind)
                if revisions:
                    info['warnings'].append(f'{revisions} tracked change(s) were accepted before masking, so deleted text cannot keep a removed value.')
                safe_data=office_native.scrub_properties(safe_data,kind)
                detection=office_native.detection_pdf(safe_data,kind)
                detection_path=run/'office-detection.pdf'; detection_path.write_bytes(detection)
                from transformation.validation.pii_document import detect_document
                (run/'office-detection').mkdir(exist_ok=True)
                detection_ir=content_ir(extract_pdf(detection_path,run/'office-detection','native',
                                                   analyze_pdf(detection,pii_endpoint,pii_model,False),defer_figures=True))
                findings,_,evidence=detect_document(detection,detection_ir,pii_categories,pii_endpoint,pii_model,pii_assist,
                                                    workers=pii_workers,known_values=known_values)
                # Addresses, phone numbers and bank accounts have a fixed form: they are also found in
                # the package's own text, which no rendering changes. In the preview a narrow table
                # cell drew the underscore of "mathis_benoit@..." on a line of its own, the address
                # read there did not match the package and it stayed unmasked (Word and PowerPoint
                # mass test, 2026-11-24).
                from transformation.validation.privacy import detect as pattern_detect
                formats=[c for c in pii_categories if c in ('Email addresses','Phone numbers','Bank accounts')]
                if formats:
                    package_regions=[r for r in text_regions(extract_package(safe_data,filename)) if r.get('text','').strip()]
                    findings+=[dict(f,method='package_pattern') for f in
                               pattern_detect(package_regions,formats,pii_endpoint,pii_model,assist=False)]
                analyzed_texts=evidence.pop('analyzed_texts',[])
                if pii_keep:
                    from transformation.validation.pii_document import split_kept
                    findings,kept=split_kept(findings,pii_keep)
                    if kept:
                        info['warnings'].append(f"{len(kept)} detected value(s) were left visible because they match the job's keep-visible list.")
                save_json(run/'pii-detection-evidence.json',evidence)
            save_json(run/'pii-findings.json',findings)
            if stop_after_pii:
                info.update(status='pii_detected'); yield emit('pii_detection'); return
            values=[f['value'] for f in findings]
            if kind=='pdf':
                from transformation.validation.value_redaction import RedactionLocalizationError
                try:
                    drawn=[];safe_data,redaction_audit=redact_pdf(data,ir,findings,style=pii_style,boxes=drawn)
                except RedactionLocalizationError as exc:
                    save_json(run/'redaction-review-required.json',{'regions':exc.regions,'output_released':False})
                    info['redaction_review_required']=True
                    raise
                save_json(run/'redaction-audit.json',redaction_audit)
                # Review queue for a person: page, box, category and reason only (never the text).
                from transformation.validation.review_items import build as build_review_items
                info['review_items']=build_review_items(data,ir,findings,evidence,redaction_audit)
                # Why each box was drawn: category and detection method per box (never the text).
                from transformation.validation.review_items import redaction_map
                info['redaction_map']=redaction_map(data,findings,drawn)
                save_json(run/'redaction-map.json',info['redaction_map'])
                save_json(run/'review-items.json',info['review_items'])
                collateral=[a for a in redaction_audit if a.get('method')=='collateral_glyph_check']
                if collateral:
                    info['redaction_collateral_pages']=[a['page'] for a in collateral]
                    info['warnings'].append(f"Masks on {len(collateral)} page(s) also removed some nearby characters ({sum(a['removed_unselected_characters'] for a in collateral)} in all); review them.")
                fallbacks=sum(1 for a in redaction_audit if a.get('localization')=='whole_line_fallback')
                if fallbacks:
                    info['redaction_whole_line_fallbacks']=fallbacks
                    info['warnings'].append(f'{fallbacks} scanned/image text line(s) were masked as a whole because the sensitive value could not be separated from its label.')
            else:
                from transformation.validation.value_redaction import replacement_labels
                label=office_native.mask_label(pii_style,replacement_labels(findings,pii_style))
                office_regions=text_regions(extract_package(safe_data,filename))
                office_masks=office_native.office_values(values,[r['text'] for r in office_regions])
                updates=office_native.mask_updates(office_regions,office_masks,label)
                safe_data,notes=write_package(safe_data,kind,updates,office_masks); info['warnings'].extend(notes)
                info['office_masked_paragraphs']=len(updates)
                values=list(dict.fromkeys(values+office_masks))
            info['warnings'].append('PII detection is provisional. Image text, OCR errors, embedded objects and detector omissions require review.')
        safe_source=run/('processing-source.'+kind); safe_source.write_bytes(safe_data)
        purposes=[p['purpose'] for p in analysis.get('visual_pages',[])]
        from transformation.llm.translategemma import reader_note
        safe_context=mask(reader_note(options.get('document_context',''))+('\nProvisional visual purpose: '+json.dumps(purposes,ensure_ascii=False)[:500] if purposes else ''),[f['value'] for f in findings])
        if kind=='pdf':
            if translate:
                if any(u.get('ocr_folder') for u in ir['units']):
                    from transformation.pdf.scan_native import prepare_native
                    from transformation.ocr.source_lines import group_words
                    ocr_ir,source_groups=group_words(ir,[f['value'] for f in findings])
                    if source_groups:
                        save_json(run/'ocr-source-groups.json',source_groups)
                        save_json(run/'ocr-grouped-source-ir.json',ocr_ir)
                    safe_data,scan_blockers=prepare_native(safe_data,ocr_ir,run,[f['value'] for f in findings])
                    info['scan_acceptance_blockers']=scan_blockers
                    native_path=run/'ocr-nativeized.pdf'; native_path.write_bytes(safe_data)
                    with timed(run,'nativeized_extraction',strategy=table_strategy,mode=nativeized_ir_mode):
                        if nativeized_ir_mode=='reuse':
                            from transformation.pdf.nativeized_ir import refresh
                            native_ir=refresh(native_path,run,ocr_ir,analysis)
                        else:
                            native_ir=content_ir(extract_pdf(native_path,run,table_strategy,analysis))
                    for original_unit,native_unit in zip(ocr_ir['units'],native_ir['units']):
                        native_unit['regions'].extend(deepcopy(r) for r in original_unit['regions'] if r['kind']=='table' and r.get('metadata',{}).get('method')=='source_raster_ruled_grid')
                        if original_unit.get('ocr_folder'):
                            report=json.loads((Path(original_unit['ocr_folder'])/'native/scan-reconstruction.json').read_text(encoding='utf-8'))
                            by_id={r['id']:r for r in original_unit['regions']}
                            native_unit['locked_regions']=[dict(by_id[r['id']],text=r['translated_text'],
                                slot_bbox=r['fitting_bbox'],source_font_size=r['font_size'],font_policy=r.get('font_policy',{})) for r in report['regions'] if r['status']=='replaced_requires_review']
                    with pymupdf.open(stream=safe_data,filetype='pdf') as native_pdf:
                        for original_unit,native_unit in zip(ir['units'],native_ir['units']):
                            native_unit['preserve_source_only']=bool(original_unit.get('ocr_folder')) and not native_pdf[original_unit['number']-1].get_text().strip()
                    # Preserve OCR uncertainty alongside the nativeized content.
                    native_ir['ocr_acceptance_blockers']=scan_blockers
                    save_json(run/'ocr-nativeized-ir.json',native_ir)
                from transformation.pdf.document_runner import run_document
                from transformation.llm.gpu_share import ensure as gpu_for
                work_options=dict(options,root=run/'engine',document_context=safe_context,translate=True)
                if redact: work_options['protected_values']=list(options.get('protected_values',[]))+['[REDACTED]']
                # Masking style and keep-visible values apply to redaction above, not to the PDF runner.
                for key in ('translation_model','translation_endpoint','pii_model','pii_endpoint','ocr_cache_root','pii_style','pii_keep','use_glossary'):
                    work_options.pop(key,None)
                from extraction.context_bridge import build,masked_context_ir
                context_ir=masked_context_ir(native_ir if any(u.get('ocr_folder') for u in ir['units']) else ir,
                    [f['value'] for f in findings])
                work_options['external_context']=build(context_ir)
                work_options['external_ir']=context_ir
                # One glossary per document and language (transformation/llm/glossary.py), from the
                # masked context, built while BabelDOC starts. Figure runs inherit it through options.
                pending_glossary=_start_glossary(options,context_ir,run,info)
                if pending_glossary:
                    work_options['glossary_file']=str(pending_glossary[1])
                else:
                    if options.get('glossary'): work_options['glossary']=options['glossary']
                    # The translation stage runs in BabelDOC's own process; on a shared GPU, hand the GPU
                    # to the translation server first (a no-op unless the start script enabled sharing).
                    # With a glossary being built, the PII server has it now and the translator's first
                    # request switches it.
                    gpu_for(endpoint)
                work_options['timeout']=max(1,int(limit-(time.monotonic()-started)))
                if any(u.get('ocr_folder') for u in ir['units']):
                    for key in ('ocr_recognition_dir','ocr_python','ocr_remote'): work_options.pop(key,None)
                if isolated_figure_slots:
                    if redact or len(ir['units'])!=1 or not ir['units'][0].get('ocr_folder'):
                        raise ValueError('Figure slot mode requires one verified OCR page and translation only.')
                    from transformation.pdf.figure_runner import run_figure
                    engine_events=run_figure(source.read_bytes(),ir['units'][0],native_ir['units'][0].get('locked_regions',[]),
                                             run/'engine',work_options)
                else:
                    engine_events=run_document(safe_data,filename,**work_options)
                for event in engine_events:
                    info['engine_run']=event; info['translation_progress']=event.get('translation_progress',{})
                    yield emit('translation_and_reconstruction')
                if pending_glossary:
                    pending_glossary[0].join(timeout=60)
                    try: options['glossary']=json.loads(pending_glossary[1].read_text(encoding='utf-8'))
                    except (OSError,ValueError): options['glossary']={}
                if event['status']!='generated': raise RuntimeError(event.get('error','PDF engine failed.'))
                processed=Path(event['output_pdf']).read_bytes(); info['engine_acceptance']=event.get('acceptance')
                info['warnings'].extend(_engine_review_warnings(event.get('acceptance')))
                engine_runs=[Path(event['run_dir'])]+[Path(p['run_dir']) for p in event.get('page_runs',[]) if p.get('run_dir')]
                from transformation.pdf.ir_bridge import collect_translations
                save_json(run/'ir-translations.json',collect_translations(context_ir,engine_runs))
                info['translation_errors']=sum(len(json.loads((p/'region-errors.json').read_text(encoding='utf-8'))) for p in engine_runs if (p/'region-errors.json').exists())
                # Paragraphs the engine kept in the source language, or left with a third script, are
                # untranslated passages too: a Japanese paragraph kept as it was showed "Checks passed"
                # apart from the scan's own flags (2026-11-23).
                engine_acceptance=event.get('acceptance') or {}
                info['translation_errors']+=sum(engine_acceptance.get(k) for k in ('untranslated_paragraphs','mixed_script_paragraphs')
                                                if isinstance(engine_acceptance.get(k),int) and engine_acceptance.get(k)>0)
                info['warnings'].append('PDF translation uses native BabelDOC geometry with shared-IR context and a page/spatial association report. Ambiguous associations remain unassigned; external boxes do not overwrite native glyph geometry.')
            else: processed=safe_data
            if any(r['kind']=='figure' for u in ir['units'] if not u.get('ocr_folder') for r in u['regions']):
                if options.get('ocr_python') or options.get('ocr_remote'):
                    from transformation.ocr.pdf_assets import process
                    image_options=dict(options,figure_engine=figure_engine,timeout=max(1,int(limit-(time.monotonic()-started))),
                                       # Values selected in this document are masked inside its figures too.
                                       known_pii_values=[{'value':f['value'],'category':f['category']} for f in findings]+list(known_values))
                    for asset_event in process(processed,ir,run,translate,redact,pii_categories,pii_assist,image_options):
                        if 'result' in asset_event: processed=asset_event['result']; info['image_processing']=asset_event['reports']
                        else:
                            info['image_progress']=asset_event['region_id']
                            info['image_stage']=asset_event.get('progress',{}).get('stage')
                            info['image_ocr_progress']=asset_event.get('progress',{}).get('ocr_progress',{})
                            yield emit('image_ocr')
                else: info['warnings'].append('Mixed-page image text requires PaddleOCR; image coverage remains unverified.')
            if translate and not redact:
                # Highlights, notes, form fields and links of the source (pdf/annotations.py).
                from transformation.pdf.annotations import carry
                try:
                    processed,info['carried_annotations']=carry(data,processed)
                except Exception as error:
                    info['warnings'].append(f'Source annotations were not copied: {type(error).__name__}.')
            final_source=run/'output'/'transformed.pdf'; final_source.write_bytes(processed)
            final_ir=content_ir(extract_pdf(final_source,run,'native'))
            if output_kind=='pdf': artifact=processed
            else:
                from transformation.office.layout_export import export
                artifact=export(processed,final_ir,output_kind)
                info['warnings'].append('Fixed-page Office export retains artwork as a raster background and editable text at page coordinates. Original vector objects and semantic table editing require review.')
        else:
            final_ir=extract_package(safe_data,filename); updates={}; errors=[]
            yield emit('translation' if translate else 'reconstruction')
            native=safe_data
            if translate:
                # Paragraph pieces translated concurrently through the same checked path as PDF text
                # (translate_paragraph), formatting carried as **...** markers; see office/native.py.
                from transformation.office import native as office_native
                from transformation.llm.ollama_native import translate_paragraph
                language=next((name for name,code in LANGUAGES.items() if code==options.get('target','ko')),options.get('target','ko'))
                terms=options.get('terminology',{})
                protected=list(options.get('protected_values',[]))+['[REDACTED]',office_native.BOX_MASK]
                if redact:
                    from transformation.validation.value_redaction import replacement_labels
                    protected+=[v for v in replacement_labels(findings,pii_style).values() if v not in protected]
                def translate_one(text):
                    result,stats=translate_paragraph(endpoint,model,text,language,protected,safe_context,
                        structured=len(text)<=200,source_language=options.get('source','en'),terminology=terms)
                    if stats.get('kept_source_requires_review'):
                        raise ValueError('Every translation attempt failed its checks; the source text is kept.')
                    return result
                outcome=None
                for event in office_native.translate_regions(text_regions(final_ir),translate_one,
                                                             workers=int(options.get('office_workers',16))):
                    if 'updates' in event: outcome=event
                    else: info['translation_progress']=event; yield emit('translation')
                updates,errors=outcome['updates'],outcome['errors']
                info['office_translation']=outcome['notes']
                save_json(run/'office-translation.json',{'notes':outcome['notes'],
                    'pairs':[{'src':a,'mt':b} for a,b in outcome['pairs']]})
                for region in text_regions(final_ir):
                    if region['id'] in updates: region['transformed_text']=''.join(updates[region['id']])
                save_json(run/'region-errors.json',errors)
                if errors:
                    info['warnings'].append(f'{len(errors)} paragraph(s) failed translation validation and keep their source text.')
                    if not updates: raise RuntimeError('Every paragraph failed translation. See region-errors.json; no translated output was accepted.')
                from transformation.office.package_ir import refresh_tables
                refresh_tables(final_ir)
                yield emit('reconstruction')
                native,notes=write_package(safe_data,kind,updates,[]); info['warnings'].extend(notes)
                native,chart_pairs,chart_failed=office_native.translate_chart_labels(native,translate_one,
                    workers=int(options.get('office_workers',16)))
                if chart_pairs or chart_failed:
                    info['office_chart_labels']={'translated':len(chart_pairs),'kept':len(chart_failed)}
                    save_json(run/'office-translation.json',{'notes':outcome['notes'],
                        'pairs':[{'src':a,'mt':b} for a,b in outcome['pairs']+chart_pairs]})
                if chart_failed:
                    info['warnings'].append(f'{len(chart_failed)} chart label(s) failed translation validation and keep their source text.')
                source_rtl=options.get('source','en') in office_native.RTL_LANGUAGES
                target_rtl=options.get('target','ko') in office_native.RTL_LANGUAGES
                if source_rtl!=target_rtl:
                    native=office_native.set_direction(native,kind,list(updates),target_rtl)
            (run/'output'/('transformed.'+kind)).write_bytes(native)
            if output_kind==kind: artifact=native
            else:
                if output_kind=='pdf':
                    from transformation.office.office import to_pdf
                    artifact=to_pdf(native,filename)
                else:
                    from transformation.office.office import to_pdf
                    from transformation.office.layout_export import export as layout_export
                    rendered=to_pdf(native,filename); rendered_path=run/'office-rendered.pdf'; rendered_path.write_bytes(rendered)
                    rendered_ir=content_ir(extract_pdf(rendered_path,run,'native'))
                    artifact=layout_export(rendered,rendered_ir,output_kind)
                info['warnings'].append('Office cross-format conversion uses the rendered pagination. Artwork becomes a raster background; native same-format output retains original package objects.')
            info['translation_errors']=len(errors)
        yield emit('validation')
        if output_kind=='pptx' and translate:
            # Translated text measured in LibreOffice's drawing; boxes it outgrew get a smaller font.
            try:
                from transformation.office.native import fit_slides
                artifact,fit_report=fit_slides(artifact,baseline=safe_data)
                save_json(run/'office-fitting.json',fit_report)
                info['office_fitting']={'boxes_shrunk':len({(c['slide'],c['shape_id']) for c in fit_report['changes']}),
                                        'still_overflowing':len(fit_report['still_overflowing'])}
            except (ValueError,RuntimeError,TimeoutError,OSError) as exc:
                fit_report={'still_overflowing':[],'error':str(exc)}
                info['warnings'].append('PowerPoint text fitting could not be measured: '+str(exc))
        destination=run/'output'/('result.'+output_kind); destination.write_bytes(artifact)
        if output_kind=='pdf':
            with pymupdf.open(stream=artifact,filetype='pdf') as pdf: info['pages']=len(pdf)
        else:
            inspect_package(artifact,output_kind)
            from transformation.office.package_ir import open_package
            with open_package(artifact,output_kind) as package:
                for name in package.namelist():
                    if name.endswith('.xml'):
                        from xml.etree.ElementTree import fromstring
                        fromstring(package.read(name))
            info['pages']=len(final_ir['units'])
        save_json(run/'transformed-ir.json',final_ir)
        from transformation.validation.output_validation import inspect_output
        all_values={f['value'] for f in findings}
        intended_overlays=[placement for item in info.get('image_processing',[]) for placement in item.get('intended_text_placements',[])]
        for child in run.rglob('pii-findings.json'):
            all_values.update(f['value'] for f in json.loads(child.read_text(encoding='utf-8')))
        with timed(run,'independent_output_validation'):
            if kind=='pdf' and output_kind=='pdf' and translate and any(u.get('ocr_folder') for u in ir['units']):
                font_regions=[{'page':u['number'],'bbox':r['slot_bbox'],'minimum':r['font_policy']['minimum']}
                              for u in native_ir['units'] for r in u.get('locked_regions',[]) if r.get('font_policy')]
                # The scan's rebuilt text layer (ocr-nativeized.pdf) holds the source text sizes.
                source_text={}
                with pymupdf.open(native_path) as rebuilt:
                    for number,source_page in enumerate(rebuilt,1):
                        source_text[number]=[(pymupdf.Rect(span['bbox']),span['size'])
                                             for block in source_page.get_text('dict')['blocks'] for line in block.get('lines',[])
                                             for span in line['spans'] if span['text'].strip()]
                independent=inspect_output(artifact,output_kind,all_values,min_font_size=8.0,font_regions=font_regions,
                                           intended_overlays=intended_overlays,source_text=source_text)
            else:
                independent=inspect_output(artifact,output_kind,all_values,intended_overlays=intended_overlays)
        if redact and kind=='pdf' and output_kind=='pdf' and not translate:
            from transformation.validation.output_validation import partial_name_residuals
            names=[f['value'] for f in findings if f.get('category')=='Names']
            independent['partial_name_residuals']=partial_name_residuals(data,artifact,names)
            if independent['partial_name_residuals']:
                info['warnings'].append('Part of a selected name remains in the output; review the highlighted names.')
        if independent['known_sensitive_residuals'] and redact and kind=='pdf' and output_kind=='pdf':
            # Values masked where they were detected but still standing elsewhere: masked here and
            # checked again; only what is still readable then blocks the result.
            from transformation.validation.value_redaction import redact_remaining
            save_json(run/'independent-validation-before-repair.json',independent)
            artifact,repaired=redact_remaining(artifact,independent['known_sensitive_residuals'])
            if repaired:
                destination.write_bytes(artifact)
                info['residual_masks']=repaired
                info['warnings'].append(f'{repaired} further occurrence(s) of removed values were masked by the final check; review them.')
                residual_check=inspect_output(artifact,output_kind,all_values)
                independent['known_sensitive_residuals']=residual_check['known_sensitive_residuals']
                independent['residual_repair']=repaired
        save_json(run/'independent-validation.json',independent)
        if independent['known_sensitive_residuals']:
            info['failure_code']='PRIVACY_CHECK_BLOCKED'
            raise ValueError('Independent output validation found selected sensitive values in the artifact.')
        if output_kind!='pdf':
            try:
                from transformation.office.office import render
                preview,layout=render(artifact,'result.'+output_kind)
                (run/'output'/'office-preview.pdf').write_bytes(preview)
                save_json(run/'office-layout.json',layout)
                independent['office_overflow']=(fit_report['still_overflowing'] if output_kind=='pptx' and translate else [])+list(layout['overflow'])
                independent['rendered_layout']=inspect_output(preview,'pdf')
            except (ValueError,RuntimeError,TimeoutError) as exc:
                independent['office_render_error']=str(exc)
        if (redact and independent['uninspected_content'] and (options.get('ocr_python') or options.get('ocr_remote'))
                and privacy_check):
            from transformation.validation.privacy_verification import verify
            from transformation.validation.value_redaction import replacement_labels
            output_language=options.get('target','ko') if translate else options.get('source','en')
            for verification in verify(artifact,output_kind,run,all_values,pii_categories,pii_endpoint,pii_model,pii_assist,options,language=output_language,analyzed_texts=analyzed_texts,
                                       ignore=set(replacement_labels(findings,pii_style).values()),source_language=options.get('source','en') if translate else None,
                                       pages=({c['page'] for c in independent['uninspected_content'] if c.get('page')} if kind=='pdf' and output_kind=='pdf' else None)):
                if 'reports' in verification: independent['rendered_privacy']=verification
                else: info['privacy_verification_page']=verification['page']; yield emit('privacy_verification')
            save_json(run/'privacy-verification.json',verification)
            if any(p['known_residual_values'] for p in verification['reports']):
                info['failure_code']='PRIVACY_CHECK_BLOCKED'
                raise ValueError('Fresh output OCR found a selected sensitive value; the result is blocked.')
            # Safety net: personal data the detector missed but the final check found (for example
            # in a picture that could not be processed) is masked before release, listed for review,
            # and the same pages are checked again. The model's answers on fresh OCR vary between
            # runs, so a recheck can name a different line than the first check (seen 2026-11-16):
            # that line is masked too and checked again, up to FINAL_CHECK_ROUNDS times. The result is
            # blocked when a selected value is still readable, a found line is still readable after
            # its mask, a finding cannot be located, or lines are still found after the last round.
            from transformation.validation.review_items import final_check_regions,unlocated_findings
            found=final_check_regions(verification['reports'],pii_keep) if output_kind=='pdf' else []
            masked_areas=[]
            for round_number in range(1,FINAL_CHECK_ROUNDS+1):
                if not found: break
                from transformation.validation.manual_redaction import redact_regions
                suffix='' if round_number==1 else f'-{round_number}'
                masked=run/'output'/f'result-final-check{suffix}.pdf'
                redact_regions(destination,masked,[f['region'] for f in found],hashlib.sha256(artifact).hexdigest())
                artifact=masked.read_bytes();destination.write_bytes(artifact)
                masked_areas.extend(f['region'] for f in found)
                info.setdefault('review_items',[]).extend(f['item'] for f in found)
                info.setdefault('redaction_map',[]).extend(f['box'] for f in found)
                info['final_check_masked']=info.get('final_check_masked',0)+len(found)
                for verification in verify(artifact,output_kind,run/f'final-check-recheck{suffix}',all_values,pii_categories,pii_endpoint,pii_model,pii_assist,options,
                                           language=output_language,analyzed_texts=analyzed_texts,
                                           ignore=set(replacement_labels(findings,pii_style).values()),pages={f['region']['page'] for f in found},
                                           source_language=options.get('source','en') if translate else None):
                    if 'reports' in verification: independent['rendered_privacy']=verification
                save_json(run/f'privacy-verification-after-masking{suffix}.json',verification)
                found=final_check_regions(verification['reports'],pii_keep)
                if (any(p['known_residual_values'] for p in verification['reports'])
                        or unlocated_findings(verification['reports'],pii_keep)
                        or any(_overlaps(f['region'],area) for f in found for area in masked_areas)):
                    info['failure_code']='PRIVACY_CHECK_BLOCKED'
                    raise ValueError('Personal data was still readable after final-check masking; the result is blocked.')
                if found and round_number==FINAL_CHECK_ROUNDS:
                    # Lines still found after the last round are mostly the model's readings of OCR
                    # noise in photos, a new one each round. They are masked too and listed for
                    # review instead of failing the document (Cisco manual, 2026-11-23).
                    masked=run/'output'/'result-final-check-last.pdf'
                    redact_regions(destination,masked,[f['region'] for f in found],hashlib.sha256(artifact).hexdigest())
                    artifact=masked.read_bytes();destination.write_bytes(artifact)
                    info.setdefault('review_items',[]).extend(f['item'] for f in found)
                    info.setdefault('redaction_map',[]).extend(f['box'] for f in found)
                    info['final_check_masked']=info.get('final_check_masked',0)+len(found)
                    info['final_check_unverified']=len(found)
                    info['warnings'].append(f"{len(found)} line(s) found by the last privacy check round were masked without a further check; review them.")
            if info.get('final_check_masked'):
                info['warnings'].append(f"{info['final_check_masked']} line(s) with personal data found by the final privacy check were masked before release; review them.")
            if verification['passed']:
                independent['ocr_checked_content']=[c for c in independent['uninspected_content'] if c['kind'] in {'image','raster'}]
                independent['uninspected_content']=[c for c in independent['uninspected_content'] if c['kind'] not in {'image','raster'}]
        from transformation.validation.output_validation import set_aside_expected
        set_aside_expected(independent,redact)
        independent['acceptable']=not (independent['known_sensitive_residuals'] or independent['geometry_blockers'] or independent['layout_review_candidates'] or independent.get('office_overflow') or independent.get('office_render_error') or independent.get('rendered_layout',{}).get('geometry_blockers') or independent.get('rendered_layout',{}).get('layout_review_candidates') or info.get('translation_errors') or info.get('scan_acceptance_blockers') or independent['uninspected_content'] or independent.get('partial_name_residuals') or info.get('redaction_collateral_pages'))
        save_json(run/'independent-validation.json',independent)
        info['warnings']=list(dict.fromkeys(ir['warnings']+info['warnings']))
        info.update(status='generated',output_file=str(destination),
            source_ir=str(run/'source-ir.json'),transformed_ir=str(run/'transformed-ir.json'),
            validation={'opens':True,'human_approval':False,'pii_findings':len(findings),
                        'translation_errors':info.get('translation_errors',0),'pii_detection_complete':False if redact else None,
                        'independent_checks':independent,
                        'limitations':'Structural validation is not visual, semantic, or complete PII approval.'})
        if output_kind=='pdf': info['output_pdf']=str(destination)
        save_json(run/'validation.json',info['validation'])
        yield emit('complete')
    except Exception as exc:
        info.setdefault('failure_code',failure_code(exc))
        info.update(status='failed',error=str(exc)); yield emit('failed')
