"use client";
import { useRef, useState, type FormEvent, type DragEvent } from "react";
import { m, useReducedMotion } from "motion/react";
import {
  ArrowRight,
  Check,
  ChevronDown,
  FileText,
  Globe2,
  Info,
  Layers2,
  Loader2,
  ShieldCheck,
  UploadCloud,
  X,
} from "lucide-react";
import {
  ApiClient,
  PII_CATEGORIES,
  type PiiStyle,
  validateDocument,
  documentKind,
  resultFormat,
  DOCUMENT_LABEL,
  MAX_PAGES,
  MAX_MB,
  type Operation,
  type TransformOptions,
  type Worker,
} from "@/lib/api";
import { Button } from "./ui/button";
import { Label, Textarea } from "./ui/input";
import { Checkbox } from "./ui/checkbox";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./ui/tabs";
import { LANGUAGES } from "@/lib/languages";
/** Documents one upload may send together (each is its own job). */
export const BATCH_MAX = 20;
export function UploadPanel({
  api,
  workers,
  initialMode = "translation",
  onSubmitted,
  onBatchSubmitted,
  onError,
  readOnly = false,
}: {
  api: ApiClient;
  workers: Worker[];
  initialMode?: Operation;
  onSubmitted: (id: string) => Promise<void>;
  /** Several documents were sent at once (one job each). */
  onBatchSubmitted?: (ids: string[]) => Promise<void>;
  onError: (e: unknown) => void;
  readOnly?: boolean;
}) {
  const [files, setFiles] = useState<File[]>([]),
    [fileError, setFileError] = useState(""),
    [dragging, setDragging] = useState(false),
    [busy, setBusy] = useState(false),
    [sent, setSent] = useState(0),
    [error, setError] = useState("");
  const [mode, setMode] = useState<Operation>(initialMode),
    [source, setSource] = useState("en"),
    [target, setTarget] = useState("ko"),
    [context, setContext] = useState(""),
    [protectedValues, setProtected] = useState(""),
    [categories, setCategories] = useState<string[]>([
      "Names",
      "Email addresses",
      "Phone numbers",
    ]),
    [piiStyle, setPiiStyle] = useState<PiiStyle>("box"),
    [keepVisible, setKeepVisible] = useState(""),
    [translationModel, setTranslationModel] = useState("default"),
    [piiModelId, setPiiModelId] = useState("default"),
    [consent, setConsent] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null),
    selection = useRef(0),
    // One idempotency key per file and settings, so sending again after a network error never
    // makes a second job for a document that already arrived.
    attempts = useRef(new Map<File, { options: string; key: string }>()),
    reduced = useReducedMotion();
  // One server: the GPU server this website runs on.
  const worker = workers[0],
    limits = worker?.capabilities?.limits ?? { max_pages: MAX_PAGES, max_mb: MAX_MB };
  // Translation models the chosen server offers; the selector appears only when there is a choice.
  const models = worker?.capabilities?.translation_models ?? [],
    model = models.find((m) => m.id === translationModel) ?? models[0];
  // PII models the server offers; the selector appears only when there is a choice.
  const piiModels = worker?.capabilities?.pii_models ?? [],
    piiModel = piiModels.find((m) => m.id === piiModelId) ?? piiModels[0];
  const select = async (chosen: File[]) => {
    if (!chosen.length) return;
    const version = ++selection.current;
    setFileError("");
    const checked = await Promise.all(
      chosen.map(async (f) => [f, await validateDocument(f, undefined, worker?.capabilities?.limits)] as const),
    );
    if (version !== selection.current) return;
    const good = checked.filter(([, problem]) => !problem).map(([f]) => f);
    const problems = checked
      .filter(([, problem]) => problem)
      .map(([f, problem]) => (chosen.length > 1 ? `${f.name}: ${problem}` : String(problem)));
    const same = (a: File, b: File) =>
      a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
    const next = [...files, ...good.filter((f) => !files.some((c) => same(c, f)))];
    if (next.length > BATCH_MAX)
      problems.push(`Up to ${BATCH_MAX} documents can be sent at once; the first ${BATCH_MAX} are kept.`);
    setFiles(next.slice(0, BATCH_MAX));
    if (problems.length) setFileError(problems.join(" "));
    setError("");
  };
  const remove = (f: File) => {
    selection.current++;
    setFiles((current) => current.filter((c) => c !== f));
  };
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (!busy) void select([...e.dataTransfer.files]);
  };
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError("");
    if (!files.length) {
      setFileError("Choose a document to continue.");
      return;
    }
    if (!worker) {
      setError("The TransformX server is not answering. Reload the page.");
      return;
    }
    if (mode !== "translation" && !categories.length) {
      setError("Select at least one PII category.");
      return;
    }
    if (!consent) {
      setError("Confirm that you are authorized to process this document.");
      return;
    }
    const options: TransformOptions = {
      operation: mode,
      source_language: source,
      target_language: target,
      worker_id: worker.id,
      output_format: "pdf",
      protected_values: protectedValues
        .split("\n")
        .map((v) => v.trim())
        .filter(Boolean),
      document_context: context,
      pii_categories: mode === "translation" ? [] : categories,
    };
    if (mode !== "pii" && model && model.id !== "default") {
      options.translation_model = model.id;
    }
    if (mode !== "translation" && piiModel && piiModel.id !== "default") {
      options.pii_model = piiModel.id;
    }
    if (mode !== "translation") {
      options.pii_style = piiStyle;
      const keep = keepVisible
        .split("\n")
        .map((v) => v.trim())
        .filter(Boolean);
      if (keep.length > 100 || keep.some((v) => v.length > 200)) {
        setError("Use up to 100 keep-visible values, each no longer than 200 characters.");
        return;
      }
      if (keep.length) options.pii_keep = keep;
    }
    if (
      options.protected_values.length > 200 ||
      options.protected_values.some((v) => v.length > 500)
    ) {
      setError(
        "Use up to 200 protected values, each no longer than 500 characters.",
      );
      return;
    }
    const session = api.csrf;
    const queue = [...files],
      ids: string[] = [],
      failed: File[] = [],
      messages: string[] = [];
    setBusy(true);
    setSent(0);
    try {
      // One after another: the server queues them in this order, each as its own job.
      for (const f of queue) {
        const own = { ...options, output_format: resultFormat(documentKind(f.name) || "pdf") };
        const serialized = JSON.stringify(own);
        let attempt = attempts.current.get(f);
        if (!attempt || attempt.options !== serialized) {
          attempt = { options: serialized, key: crypto.randomUUID() };
          attempts.current.set(f, attempt);
        }
        try {
          const result = await api.submit(f, own, attempt.key);
          if (api.csrf !== session) return;
          ids.push(result.job_id);
          attempts.current.delete(f);
        } catch (e) {
          if (api.csrf !== session) return;
          failed.push(f);
          const text = e instanceof Error ? e.message : "Submission failed. Try again.";
          messages.push(queue.length > 1 ? `${f.name}: ${text}` : text);
          onError(e);
        }
        setSent((n) => n + 1);
      }
      setFiles(failed);
      if (failed.length) {
        setError(
          (ids.length ? `${ids.length} of ${queue.length} documents were sent. ` : "") +
            messages.join(" ") +
            (queue.length > 1 ? " Send again to retry the rest." : ""),
        );
        return;
      }
      if (ids.length === 1) await onSubmitted(ids[0]);
      else if (onBatchSubmitted) await onBatchSubmitted(ids);
      else await onSubmitted(ids[ids.length - 1]);
    } finally {
      setBusy(false);
    }
  }
  if (readOnly)
    return (
      <div className="rounded-xl border border-border bg-background p-8">
        <h2 className="text-lg font-semibold">
          Your account has read-only access
        </h2>
        <p className="mb-0 mt-2 text-sm text-muted-foreground">
          You can review shared results. Ask your administrator for a processing
          account to upload documents.
        </p>
      </div>
    );
  return (
    <div className="grid items-start gap-7 xl:grid-cols-[minmax(0,1fr)_280px]">
      <form onSubmit={submit} className="min-w-0 space-y-6">
        <fieldset
          disabled={busy}
          className="min-w-0 space-y-6 disabled:opacity-80"
        >
          <section className="rounded-2xl border border-border bg-background p-5 sm:p-7">
            <div className="mb-5 flex items-center gap-3">
              <span className="flex size-6 items-center justify-center rounded-full bg-accent text-xs font-semibold text-primary">
                1
              </span>
              <h2 className="mb-0 text-base font-semibold">
                Add your document
              </h2>
            </div>
            <input
              ref={fileInput}
              type="file"
              id="document-upload"
              className="sr-only"
              multiple
              accept=".pdf,.docx,.pptx,.doc,.ppt,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/vnd.openxmlformats-officedocument.presentationml.presentation,application/msword,application/vnd.ms-powerpoint"
              onChange={(e) => {
                void select([...(e.target.files ?? [])]);
                e.target.value = "";
              }}
              aria-label="Choose a PDF, Word or PowerPoint file"
              aria-describedby="upload-hint"
            />
            <div
              onDragOver={(e) => {
                e.preventDefault();
                if (!busy) setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={drop}
              className={`rounded-xl border-2 border-dashed p-7 text-center transition-colors sm:p-9 ${dragging ? "border-primary bg-accent" : "border-border bg-muted/60"}`}
            >
              {files.length ? (
                <div className="space-y-3 text-left">
                  <ul className="space-y-3" aria-label="Chosen documents">
                    {files.map((f) => (
                      <li key={`${f.name}-${f.size}-${f.lastModified}`} className="flex items-center gap-4">
                        <div className="flex size-12 shrink-0 items-center justify-center rounded-xl border border-primary/25 bg-background text-primary">
                          <FileText className="size-6" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="mb-1 truncate text-sm font-semibold">{f.name}</p>
                          <p className="mb-0 text-xs text-muted-foreground">
                            {(f.size / 1_000_000).toFixed(2)} MB · {DOCUMENT_LABEL[documentKind(f.name) || "pdf"]}
                          </p>
                        </div>
                        <Button
                          variant="ghost"
                          size="icon"
                          type="button"
                          aria-label={files.length > 1 ? `Remove ${f.name}` : "Remove document"}
                          onClick={() => remove(f)}
                        >
                          <X />
                        </Button>
                      </li>
                    ))}
                  </ul>
                  {files.length < BATCH_MAX && (
                    <Button variant="outline" size="sm" type="button" onClick={() => fileInput.current?.click()}>
                      Add more documents
                    </Button>
                  )}
                </div>
              ) : (
                <>
                  <div className="mx-auto mb-4 flex size-12 items-center justify-center rounded-xl border border-border bg-background text-primary">
                    <UploadCloud className="size-6" strokeWidth={1.6} />
                  </div>
                  <p className="mb-1 text-sm font-medium">Drop your documents here</p>
                  <p className="mb-4 text-xs text-muted-foreground">
                    or choose one or more files from your device
                  </p>
                  <Button
                    variant="outline"
                    type="button"
                    onClick={() => fileInput.current?.click()}
                  >
                    Choose documents
                  </Button>
                </>
              )}
            </div>
            <p
              id="upload-hint"
              className="mb-0 mt-3 text-xs leading-5 text-muted-foreground"
            >
              PDF, Word (.docx, .doc) or PowerPoint (.pptx, .ppt) files, up to {BATCH_MAX} at once: each
              becomes its own job with the settings below. Maximum {limits.max_mb} MB and {limits.max_pages} pages
              per file. Word and PowerPoint files come back in their own format (.doc and
              .ppt as .docx and .pptx). Password-protected files are not supported.
            </p>
            {fileError && (
              <p className="mb-0 mt-3 text-sm text-destructive" role="alert">
                {fileError}
              </p>
            )}
          </section>
          <section className="rounded-2xl border border-border bg-background p-5 sm:p-7">
            <div className="mb-5 flex items-center gap-3">
              <span className="flex size-6 items-center justify-center rounded-full bg-accent text-xs font-semibold text-primary">
                2
              </span>
              <h2 className="mb-0 text-base font-semibold">
                Choose your transformation
              </h2>
            </div>
            <Tabs value={mode} onValueChange={(v) => setMode(v as Operation)}>
              <TabsList
                aria-label="Transformation type"
                className="mb-6 flex w-full"
              >
                <TabsTrigger value="translation" disabled={busy}>
                  <Globe2 className="hidden size-4 sm:block" />
                  Translation
                </TabsTrigger>
                <TabsTrigger value="pii" disabled={busy}>
                  <ShieldCheck className="hidden size-4 sm:block" />
                  PII redaction
                </TabsTrigger>
                <TabsTrigger value="combined" disabled={busy}>
                  <Layers2 className="hidden size-4 sm:block" />
                  Both
                </TabsTrigger>
              </TabsList>
              {(["translation", "pii", "combined"] as const).map((value) => (
                <TabsContent key={value} value={value} className="sr-only">
                  {value === "translation"
                    ? "Translate your document into your selected language."
                    : value === "pii"
                      ? "Select the information you want to redact."
                      : "Translate your document and redact selected information."}
                </TabsContent>
              ))}
            </Tabs>
            {mode !== "pii" && (
              <m.div
                initial={reduced ? false : { opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                className="mb-6 grid gap-4 sm:grid-cols-2"
              >
                <div className="field">
                  <Label htmlFor="source-language">Source language</Label>
                  <select
                    id="source-language"
                    className="select-input"
                    value={source}
                    onChange={(e) => {
                      const next = e.target.value;
                      setSource(next);
                      // Translating into the same language is never useful: move the target off it.
                      if (next === target) setTarget(next === "en" ? "ko" : "en");
                    }}
                  >
                    {LANGUAGES.map(([code, name]) => (
                      <option key={code} value={code}>
                        {name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <Label htmlFor="target-language">Target language</Label>
                  <select
                    id="target-language"
                    className="select-input"
                    value={target}
                    onChange={(e) => setTarget(e.target.value)}
                  >
                    {LANGUAGES.filter(([code]) => code !== source).map(([code, name]) => (
                      <option key={code} value={code}>
                        {name}
                      </option>
                    ))}
                  </select>
                </div>
              </m.div>
            )}
            {mode !== "translation" && (
              <m.div
                initial={reduced ? false : { opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                className="mb-6"
              >
                <p className="mb-3 text-sm font-medium">
                  Information to redact
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  {PII_CATEGORIES.map((c) => (
                    <Label
                      key={c}
                      className="flex cursor-pointer items-center gap-3 rounded-lg border border-border px-3 py-3 font-normal"
                    >
                      <Checkbox
                        checked={categories.includes(c)}
                        onCheckedChange={(checked) =>
                          setCategories((v) =>
                            checked ? [...v, c] : v.filter((x) => x !== c),
                          )
                        }
                      />
                      {c}
                    </Label>
                  ))}
                </div>
                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <div className="field">
                    <Label htmlFor="pii-style">How removed text looks</Label>
                    <select
                      id="pii-style"
                      className="select-input"
                      value={piiStyle}
                      onChange={(e) => setPiiStyle(e.target.value as PiiStyle)}
                    >
                      <option value="box">Black box</option>
                      <option value="label">Black box with type, e.g. [NAME]</option>
                      <option value="pseudonym">Consistent placeholder, e.g. Person A</option>
                    </select>
                  </div>
                  <div className="field">
                    <Label htmlFor="pii-keep">Keep visible, one per line</Label>
                    <Textarea
                      id="pii-keep"
                      rows={2}
                      value={keepVisible}
                      onChange={(e) => setKeepVisible(e.target.value)}
                      placeholder="Your company name, public office address"
                    />
                  </div>
                </div>
                <p className="mb-0 mt-3 text-xs leading-5 text-muted-foreground">
                  PII evaluation is still pending. Review for missed sensitive
                  content and unnecessary redaction.
                </p>
              </m.div>
            )}
            <div className="field">
              <Label htmlFor="document-context">
                Document context{" "}
                <span className="font-normal text-muted-foreground">
                  (optional)
                </span>
              </Label>
              <Textarea
                id="document-context"
                maxLength={8000}
                rows={3}
                value={context}
                onChange={(e) => setContext(e.target.value)}
                placeholder="Audience, subject area or terminology to keep in mind…"
              />
              <span className="text-right text-[11px] text-muted-foreground">
                {context.length.toLocaleString()} / 8,000
              </span>
            </div>
            <details className="mt-4 border-t border-border pt-4">
              <summary className="flex items-center justify-between text-sm font-medium">
                Protected names and values{" "}
                <ChevronDown className="size-4 text-muted-foreground" />
              </summary>
              <div className="field mt-4">
                <Label
                  htmlFor="protected-values"
                  className="font-normal text-muted-foreground"
                >
                  Keep these values unchanged during translation, one per line
                </Label>
                <Textarea
                  id="protected-values"
                  rows={3}
                  value={protectedValues}
                  onChange={(e) => setProtected(e.target.value)}
                  placeholder="Product names, references or identifiers"
                />
                <p className="mb-0 text-xs leading-5 text-muted-foreground">
                  Protecting a value for translation does not exempt it from
                  selected PII redaction.
                </p>
              </div>
            </details>
          </section>
          <section className="rounded-2xl border border-border bg-background p-5 sm:p-7">
            <div className="mb-5 flex items-center gap-3">
              <span className="flex size-6 items-center justify-center rounded-full bg-accent text-xs font-semibold text-primary">
                3
              </span>
              <h2 className="mb-0 text-base font-semibold">
                Processing server
              </h2>
            </div>
            <p className="mb-0 text-sm leading-6">
              {worker ? (
                <>
                  <span className="font-medium">{worker.name}</span>
                  {" · "}
                  {worker.ready ? "Ready" : "Not ready yet"}
                </>
              ) : (
                "Checking the server…"
              )}
            </p>
            <p className="mb-0 mt-1 text-xs leading-5 text-muted-foreground">
              {worker?.ready
                ? "The models on this server are loaded and ready."
                : worker?.capabilities?.note || "Your job will wait until the server is ready."}
            </p>
            {mode !== "pii" && models.length > 1 && (
              <div className="field mt-4">
                <Label htmlFor="translation-model">Translation model</Label>
                <select
                  id="translation-model"
                  className="select-input"
                  value={model?.id ?? "default"}
                  onChange={(e) => setTranslationModel(e.target.value)}
                >
                  {models.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                      {m.external ? " · outside service" : ""}
                    </option>
                  ))}
                </select>
                {model?.external && (
                  <p className="mb-0 mt-2 text-xs leading-5 text-amber-200">
                    This model runs on an outside service chosen by your server&apos;s administrator:
                    the document&apos;s text is sent there to be translated.
                  </p>
                )}
              </div>
            )}
            {mode !== "translation" && piiModels.length > 1 && (
              <div className="field mt-4">
                <Label htmlFor="pii-model">PII model</Label>
                <select
                  id="pii-model"
                  className="select-input"
                  value={piiModel?.id ?? "default"}
                  onChange={(e) => setPiiModelId(e.target.value)}
                >
                  {piiModels.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.label}
                      {m.external ? " · outside service" : ""}
                    </option>
                  ))}
                </select>
                {piiModel?.external && (
                  <p className="mb-0 mt-2 text-xs leading-5 text-amber-200">
                    This model runs on an outside service chosen by your server&apos;s administrator:
                    the document&apos;s text, including the personal data to be removed, is sent there
                    to be checked.
                  </p>
                )}
              </div>
            )}
            {worker?.ready &&
              !worker.capabilities?.operations?.includes(mode) && (
                <p className="mb-0 mt-3 text-xs text-amber-200">
                  This server does not currently report support for the selected
                  operation. The job will wait.
                </p>
              )}
          </section>
          <Label className="flex items-start gap-3 px-1 text-sm font-normal leading-6">
            <Checkbox
              className="mt-1"
              checked={consent}
              onCheckedChange={(v) => setConsent(v === true)}
            />
            I am authorized to process this document.
          </Label>
        </fieldset>
        {error && (
          <div
            role="alert"
            className="rounded-xl border border-red-800 bg-red-950 p-4 text-sm text-destructive"
          >
            {error}
          </div>
        )}
        <div className="flex flex-wrap items-center justify-between gap-4">
          <p className="mb-0 flex items-center gap-2 text-xs text-muted-foreground">
            <ShieldCheck className="size-4" /> Your files stay on this
            server.
          </p>
          <Button type="submit" size="lg" disabled={busy}>
            {busy ? <Loader2 className="animate-spin" /> : <ArrowRight />}
            {busy
              ? files.length > 1
                ? `Uploading ${Math.min(sent + 1, files.length)} of ${files.length}…`
                : "Uploading document…"
              : files.length > 1
                ? `Start ${files.length} transformations`
                : "Start transformation"}
          </Button>
        </div>
      </form>
      <aside className="space-y-5 xl:sticky xl:top-7">
        <div className="rounded-2xl border border-primary/25 bg-accent/70 p-6">
          <div className="mb-4 inline-flex size-9 items-center justify-center rounded-lg bg-background text-primary">
            <FileText className="size-5" />
          </div>
          <h2 className="mb-3 text-sm font-semibold">
            A little context goes a long way
          </h2>
          <p className="mb-0 text-sm leading-6 text-muted-foreground">
            Tell us who the document is for and which terminology matters. Your
            original document stays available for comparison.
          </p>
        </div>
        <div className="px-2">
          <p className="mb-3 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            What happens next
          </p>
          <ol className="space-y-4 text-xs text-muted-foreground">
            {[
              "Your document joins this server’s queue.",
              "The engine extracts, transforms and reconstructs your document.",
              "Your result appears here for review and download.",
            ].map((t) => (
              <li key={t} className="flex gap-2.5 leading-5">
                <Check className="mt-1 size-3.5 text-primary" />
                {t}
              </li>
            ))}
          </ol>
          <p className="mb-0 mt-5 flex items-start gap-2 border-t border-border pt-4 text-xs leading-5 text-muted-foreground">
            <Info className="mt-0.5 size-3.5" /> Generated output needs review.
            Processing speed depends on the document and server.
          </p>
        </div>
      </aside>
    </div>
  );
}
