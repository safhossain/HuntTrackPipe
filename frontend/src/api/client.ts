// Typed fetch wrapper for the HuntTrackPipe API (proxied at /api).

export class ApiError extends Error {
  renameTo?: string
  status: number
  type?: string
  /** Filled for 409 DuplicateError responses. */
  duplicates: DuplicateHit[]
  constructor(status: number, detail: string, type?: string, duplicates: DuplicateHit[] = []) {
    super(detail)
    this.status = status
    this.type = type
    this.duplicates = duplicates
  }
  get isLocked() {
    return this.status === 423
  }
  get isDuplicate() {
    return this.status === 409 && this.type === 'DuplicateError'
  }
}

async function raw(path: string, init?: RequestInit, json = true): Promise<Response> {
  const res = await fetch(`/api${path}`, {
    ...(json ? { headers: { 'Content-Type': 'application/json' } } : {}),
    ...init,
  })
  if (!res.ok) {
    let detail = res.statusText
    let type: string | undefined
    let renameTo: string | undefined
    let duplicates: DuplicateHit[] = []
    try {
      const body = await res.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body)
      type = body.type
      if (typeof body.detail?.rename_to === 'string') renameTo = body.detail.rename_to
      if (Array.isArray(body.duplicates)) duplicates = body.duplicates
    } catch {
      /* non-JSON error body */
    }
    const error = new ApiError(res.status, detail, type, duplicates)
    error.renameTo = renameTo
    throw error
  }
  return res
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await (await raw(path, init)).json()) as T
}

/** multipart POST; FormData sets its own Content-Type boundary. */
async function upload<T>(path: string, form: FormData): Promise<T> {
  return (await (await raw(path, { method: 'POST', body: form }, false)).json()) as T
}

/** Trigger a browser download of a binary response. */
export async function downloadResponse(res: Response, fallbackName: string): Promise<string> {
  const cd = res.headers.get('Content-Disposition') ?? ''
  const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd)
  const name = m ? decodeURIComponent(m[1] ?? m[2] ?? fallbackName) : fallbackName
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
  return name
}

export async function waitForApi(maxMs = 90_000): Promise<void> {
  const start = Date.now()
  let delay = 300
  while (Date.now() - start < maxMs) {
    try {
      await request<{ ok: boolean }>('/health')
      return
    } catch {
      await new Promise((r) => setTimeout(r, delay))
      delay = Math.min(delay * 1.5, 3000)
    }
  }
  throw new Error('API did not come up in time')
}

// ---- types (mirror backend/api/models.py + sessions/models.py) ----
export type RowValue = string | number | null
export type Row = Record<string, RowValue>

/** One pay band the posting lists (session.pay_bands). min / max may hold typed text until saved. */
export interface PayBand {
  label: string | null
  min: number | string | null
  max: number | string | null
  currency: string | null
  period: string | null
}

/** Exchange rates for the pay number line (GET /fx/rates, backend/fx.py): units per 1 ``base``. */
export interface FxRates {
  base: string
  date: string
  rates: Record<string, number>
  fetched_at: string
  source: string
  /** The last refresh failed: these are the latest saved rates. */
  stale: boolean
  error: string | null
}

export interface PayLineEnds {
  min: number | null
  max: number | null
}

/** One pipeline stage recorded in session.json (for the dashboard Outcome Sankey). */
export interface StageEntry {
  stage: string
  date: string | null
}

export interface Meta {
  extracted_columns: string[]
  manual_columns: string[]
  engine_columns: string[]
  date_columns: string[]
  /** Excel number columns (Comp_Min / Comp_Max): typed text like "85k" is parsed by the API. */
  number_columns: string[]
  options: Record<string, string[]>
  editable_option_columns: string[]
  doc_types: string[]
  upload_modes: string[]
}

export interface AddOptionResponse {
  column: string
  value: string
  options: Record<string, string[]>
  excel_synced: boolean
  excel_error: string | null
}

export interface DropdownColumnDiff {
  column: string
  htp: string[]
  excel: string[] | null
  changed: boolean
}

export interface DropdownSyncStatus {
  status: 'in_sync' | 'mismatched' | 'locked' | 'missing' | 'error' | string
  columns: DropdownColumnDiff[]
  checked_at: string | null
  tracker_mtime: number | null
  detail: string | null
}

export interface TrackerStatus {
  locked: boolean
  lock_source: string | null
  owner_file: string | null
  tracker_path: string
  changed_at: string | null
  watching: boolean
  dropdown_sync: DropdownSyncStatus
  suggest_sync: boolean
  claude_credit_low: boolean
  openai_credit_low: boolean
  ollama_reachable?: boolean
  ollama_models?: string[]
}

export type ModelProvider = 'anthropic' | 'openai' | 'ollama'

export interface SettingsView {
  config: Record<string, unknown> & { llm?: { extract_provider?: ModelProvider } }
  paths: Record<string, string>
  keys: Record<string, boolean>
  tracker_exists: boolean
  candidate_context_exists: boolean
  qa_bank_exists?: boolean
  qa_bank_count?: number
  tracker_status?: TrackerStatus | null
}

export interface NoulAnswer { type: 'noul'; noul: number }
export interface ChoiceAnswer { type: 'choice'; choice: string; confidence?: number; probabilities?: Record<string, number> }
export type JevAnswer = NoulAnswer | ChoiceAnswer | { type: string; [k: string]: unknown }

export interface JevDerived {
  schema_fields: string[]
  direct_values: Record<string, string>
  low_confidence_choices: string[]
  upload_mode: string
  upload_mode_confidence: number | null
  required_docs: string[]
  is_job_posting: number | null
  warnings: string[]
}

export interface JevRecord {
  model: string
  at: string
  answers: Record<string, JevAnswer>
  usage: Record<string, unknown>
  derived: JevDerived
}

export interface LLMRecord {
  model: string
  at: string
  schema: Record<string, unknown>
  output: Record<string, unknown>
  usage: Record<string, unknown>
}

export interface DuplicateHit {
  folder: string
  reason: string
}

export interface ExtractResponse {
  jev: JevRecord | null
  llm: LLMRecord | null
  derived: JevDerived
  values: Row
  warnings: string[]
  duplicates: DuplicateHit[]
  pay_bands: PayBand[]
}

export interface DiffEntry {
  column: string
  current: RowValue
  proposed: RowValue
  changed: boolean
}

export interface ReextractResponse {
  extraction: ExtractResponse
  row: Row | null
  diff: DiffEntry[]
}

export interface LogsResponse {
  path: string
  lines: string[]
}

export interface WriteReport {
  row: number
  created: boolean
  written: Row
  skipped: Record<string, [RowValue, RowValue]>
}

export interface InputFile {
  id: string
  index: number
  file: string
  doc_type: string | null
  original: string
  size: number | null
  pages: number | null
  added_at: string
  source_id?: string | null
  converted_format?: string | null
}

export interface FinalFile {
  file: string
  doc_type: string
  from: number | null
  at: string
}

export interface CombinedFile {
  file: string
  from_indices: number[]
  pages: number | null
  at: string
}

export interface Files {
  inputs: InputFile[]
  finals: FinalFile[]
  combined: CombinedFile | null
}

export interface FilesView {
  files: Files
  upload_mode: string
  upload_mode_source: string
  required_docs: string[]
  untracked: string[]
  missing: string[]
  x: string
  candidate: string
  tools: { soffice: string | null; pdf2docx: boolean; targets: string[] }
}

export interface Limit {
  unit: 'chars' | 'words'
  value: number
}

export interface Question {
  id: string
  text: string
  limit: Limit | null
  status: 'pending' | 'answered'
  answer: string | null
  feedback: string | null
  answered_at: string | null
  model: string | null
  note: string | null
  created_at: string
}

export interface QA {
  questions: Question[]
  usage: Record<string, number>
  last_answered_at: string | null
}

/** One row of the read-only cross-application Questions page. */
export interface QuestionIndexItem {
  folder: string
  created_at: string
  organization: string | null
  title: string | null
  question: Question
}

export interface QuestionIndexResponse {
  items: QuestionIndexItem[]
  tracker_error: string | null
}

export interface QAView {
  qa: QA
  candidate_context_exists: boolean
  candidate_context_path: string
  answers_md: string | null
  organization: string | null
  title: string | null
  warnings: string[]
  banked_question_ids?: string[]
  review_mode?: 'plan_b' | 'plan_c' | string
  similarity_backend?: string
  fallback_notes?: string[]
}

export interface QABankEntry {
  id: string
  question: string
  answer: string
  voice_sample: boolean
  tags: string[]
  source_folder: string | null
  source_question_id: string | null
  updated_at: string
}

export interface QABankResponse {
  entries: QABankEntry[]
  pii_terms: string[]
  bank_path: string
  pii_terms_path: string
}

export interface SimilarEntry {
  entry: QABankEntry
  score: number
}

export interface SimilarCheckResponse {
  matches: SimilarEntry[]
  backend_used: string
  fallback_reason: string | null
  warn_threshold: number
}

export interface PIIMatch {
  category: string
  text: string
  placeholder: string
  start: number
  end: number
}

export interface BankReviewResponse {
  mode_used: 'plan_b' | 'plan_c' | string
  redacted_answer: string
  pii_matches: PIIMatch[]
  pii_notes: string[]
  similar: SimilarEntry[]
  similarity_backend: string
  similarity_fallback_reason: string | null
  contradictions: string[]
  job_coupled: boolean
  job_coupled_reason: string
  review_fallback_reason: string | null
  model: string | null
}

export interface SalarySource {
  title: string
  url: string
}

export interface SalaryResearchResponse {
  source: 'posted' | 'researched' | 'none' | string
  min: number | null
  max: number | null
  currency: string | null
  period: string | null
  suggested_answer: string
  rationale: string
  sources: SalarySource[]
  model: string | null
  usage: Record<string, unknown>
  web_search_used: boolean
  fallback_reason: string | null
  has_posted_band: boolean
  warnings: string[]
}

export interface Session {
  schema_version: number
  session_id: string
  created_at: string
  folder: string
  posting: { text: string; url: string | null; hash: string | null }
  jev: JevRecord | null
  llm: LLMRecord | null
  review: {
    values: Row
    written_at: string | null
    pending_write: { values: Row; force_columns: string[] } | null
  }
  upload_mode: string
  upload_mode_source: string
  files: Files
  qa: QA
  notes: string
  pay_bands: PayBand[]
  /** The Compensation number line's ends, yearly amounts; null = automatic. */
  pay_line: PayLineEnds
  stages?: StageEntry[]
  exclude_time_metrics?: boolean
  /** The one re-apply: date mirrors Reapplied_Date; previous status/outcome/stages are history. */
  reapply: {
    date: string
    previous_status: string | null
    previous_outcome: string | null
    previous_stages?: StageEntry[]
    at: string
  } | null
}

export interface SessionSummary {
  folder: string
  created_at: string
  upload_mode: string
  pending_write: boolean
  row: Row | null
  /** Metro areas of the row's cities (empty when no city). */
  metros?: string[]
  /** Recorded pipeline stages (session.json only). */
  stages?: StageEntry[]
  /** When true, excluded from time-period analytics on the dashboard. */
  exclude_time_metrics?: boolean
}

export interface SessionListResponse {
  sessions: SessionSummary[]
  unmanaged: string[]
  tracker_error: string | null
}

export interface SessionDetail {
  session: Session
  row: Row | null
  row_error: string | null
}

export const api = {
  meta: () => request<Meta>('/meta'),
  fxRates: () => request<FxRates>('/fx/rates'),
  addOption: (column: string, value: string) =>
    request<AddOptionResponse>(`/meta/options/${encodeURIComponent(column)}`, {
      method: 'POST',
      body: JSON.stringify({ value }),
    }),
  syncOptions: () => request<TrackerStatus>('/meta/options/sync', { method: 'POST' }),
  trackerStatus: (force = false) =>
    request<TrackerStatus>(`/tracker/status${force ? '?force=true' : ''}`),
  settings: () => request<SettingsView>('/settings'),
  updateSettings: (config: Record<string, unknown>) =>
    request<SettingsView>('/settings', { method: 'PUT', body: JSON.stringify({ config }) }),
  logs: (lines = 200) => request<LogsResponse>(`/logs?lines=${lines}`),
  extract: (posting_text: string, use_jev: boolean, use_llm: boolean, posting_url: string | null = null) =>
    request<ExtractResponse>('/extract', {
      method: 'POST',
      body: JSON.stringify({ posting_text, use_jev, use_llm, posting_url }),
    }),
  /** Comp_Min / Comp_Max / Comp_Currency / Comp_Period read from a Compensation text. Writes nothing. */
  parseCompensation: (text: RowValue, country: RowValue) =>
    request<{ values: Row; notes: string[]; bands: PayBand[] }>('/extract/compensation', {
      method: 'POST',
      body: JSON.stringify({ text: text === null ? null : String(text), country: country === null ? null : String(country) }),
    }),
  sessions: () => request<SessionListResponse>('/sessions'),
  session: (folder: string) => request<SessionDetail>(`/sessions/${encodeURIComponent(folder)}`),
  createSession: (body: {
    posting_text: string
    posting_url: string | null
    extraction: ExtractResponse
    manual: Row
    allow_duplicate?: boolean
    exclude_time_metrics?: boolean
  }) => request<{ session: Session; report: WriteReport }>('/sessions', { method: 'POST', body: JSON.stringify(body) }),
  deleteSession: (folder: string) =>
    request<{ warning: string | null }>(`/sessions/${encodeURIComponent(folder)}`, { method: 'DELETE' }),
  duplicateSession: (folder: string, values: Row = {}) =>
    request<{ session: Session; report: WriteReport }>(`/sessions/${encodeURIComponent(folder)}/duplicate`, {
      method: 'POST',
      body: JSON.stringify({ values }),
    }),
  setSessionNotes: (folder: string, notes: string) =>
    request<{ notes: string }>(`/sessions/${encodeURIComponent(folder)}/notes`, {
      method: 'PUT',
      body: JSON.stringify({ notes }),
    }),
  setPayLine: (folder: string, ends: PayLineEnds) =>
    request<PayLineEnds>(`/sessions/${encodeURIComponent(folder)}/pay-line`, {
      method: 'PUT',
      body: JSON.stringify(ends),
    }),
  setSessionStages: (folder: string, stages: StageEntry[]) =>
    request<StageEntry[]>(`/sessions/${encodeURIComponent(folder)}/stages`, {
      method: 'PUT',
      body: JSON.stringify({ stages }),
    }),
  setSessionFlags: (folder: string, flags: { exclude_time_metrics: boolean }) =>
    request<{ exclude_time_metrics: boolean }>(`/sessions/${encodeURIComponent(folder)}/flags`, {
      method: 'PUT',
      body: JSON.stringify(flags),
    }),
  setSessionPosting: (folder: string, text: string) =>
    request<Session['posting']>(`/sessions/${encodeURIComponent(folder)}/posting`, {
      method: 'PUT',
      body: JSON.stringify({ text }),
    }),
  reextract: (folder: string, use_jev: boolean, use_llm: boolean) =>
    request<ReextractResponse>(`/sessions/${encodeURIComponent(folder)}/reextract`, {
      method: 'POST',
      body: JSON.stringify({ use_jev, use_llm }),
    }),
  /** ``pay_bands`` replaces the saved bands in the same save; omit it to leave them as they are. */
  writeRow: (folder: string, values: Row, force_columns: string[], confirmed_folder?: string, pay_bands?: PayBand[]) =>
    request<{ folder: string; report: WriteReport; row: Row | null; stages?: StageEntry[] | null }>(`/sessions/${encodeURIComponent(folder)}/row`, {
      method: 'PUT',
      body: JSON.stringify({ values, force_columns, confirmed_folder, pay_bands }),
    }),
  reapply: (folder: string, date: string) =>
    request<{ folder: string; report: WriteReport; row: Row | null }>(`/sessions/${encodeURIComponent(folder)}/reapply`, {
      method: 'POST',
      body: JSON.stringify({ date }),
    }),
  retryRow: (folder: string, confirmedFolder?: string) =>
    request<{ folder: string; report: WriteReport; row: Row | null; stages?: StageEntry[] | null }>(`/sessions/${encodeURIComponent(folder)}/row/retry${confirmedFolder ? '?confirmed_folder=' + encodeURIComponent(confirmedFolder) : ''}`, { method: 'POST' }),

  // ---- files ----
  files: (folder: string) => request<FilesView>(filesPath(folder)),
  uploadFiles: (folder: string, files: File[]) => {
    const form = new FormData()
    for (const f of files) form.append('files', f, f.name)
    return upload<FilesView>(filesPath(folder), form)
  },
  adoptFile: (folder: string, name: string) =>
    request<FilesView>(`${filesPath(folder)}/adopt`, { method: 'POST', body: JSON.stringify({ name }) }),
  reorderFiles: (folder: string, order: number[]) =>
    request<FilesView>(`${filesPath(folder)}/order`, { method: 'PUT', body: JSON.stringify({ order }) }),
  setUploadMode: (folder: string, upload_mode: string) =>
    request<FilesView>(`${filesPath(folder)}/upload-mode`, { method: 'PUT', body: JSON.stringify({ upload_mode }) }),
  setDocType: (folder: string, index: number, doc_type: string | null) =>
    request<FilesView>(`${filesPath(folder)}/${index}`, { method: 'PUT', body: JSON.stringify({ doc_type }) }),
  deleteInput: (folder: string, index: number) => request<FilesView>(`${filesPath(folder)}/${index}`, { method: 'DELETE' }),
  deleteInputs: (folder: string, indices: number[] | null) =>
    request<FilesView>(`${filesPath(folder)}/inputs/delete`, { method: 'POST', body: JSON.stringify({ indices }) }),
  deleteAllInputs: (folder: string) => request<FilesView>(`${filesPath(folder)}/inputs`, { method: 'DELETE' }),
  deleteAllFiles: (folder: string) => request<FilesView>(`${filesPath(folder)}/all`, { method: 'DELETE' }),
  convertInput: (folder: string, index: number, target: string) =>
    request<FilesView>(`${filesPath(folder)}/${index}/convert`, { method: 'POST', body: JSON.stringify({ target }) }),
  convertAllToPdf: (folder: string) =>
    request<FilesView>(`${filesPath(folder)}/convert-all-pdf`, { method: 'POST' }),
  makeFinals: (folder: string, indices: number[] | null) =>
    request<FilesView>(`${filesPath(folder)}/final`, { method: 'POST', body: JSON.stringify({ indices }) }),
  combine: (folder: string, indices: number[] | null) =>
    request<FilesView>(`${filesPath(folder)}/combine`, { method: 'POST', body: JSON.stringify({ indices }) }),
  revealFile: (folder: string, name: string) =>
    request<{ path: string }>(`${filesPath(folder)}/reveal/${encodeURIComponent(name)}`, { method: 'POST' }),
  openFolder: (folder: string) =>
    request<{ path: string }>(`/sessions/${encodeURIComponent(folder)}/open-folder`, { method: 'POST' }),
  deleteOutput: (folder: string, name: string) =>
    request<FilesView>(`${filesPath(folder)}/output/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  // Absolute URLs for <img src> / <a href> (not routed through request()).
  thumbUrl: (folder: string, name: string, stamp?: string | number) =>
    `/api${filesPath(folder)}/thumb/${encodeURIComponent(name)}${stamp !== undefined ? `?v=${encodeURIComponent(String(stamp))}` : ''}`,
  downloadUrl: (folder: string, name: string, inline = false) =>
    `/api${filesPath(folder)}/download/${encodeURIComponent(name)}${inline ? '?inline=true' : ''}`,

  // ---- Q&A ----
  questionIndex: () => request<QuestionIndexResponse>('/questions'),
  qa: (folder: string) => request<QAView>(qaPath(folder)),
  addQuestions: (folder: string, questions: { text: string; limit: Limit | null }[]) =>
    request<QAView>(`${qaPath(folder)}/questions`, { method: 'POST', body: JSON.stringify({ questions }) }),
  updateQuestion: (folder: string, qid: string, body: { text?: string; limit?: Limit | null; clear_limit?: boolean; answer?: string }) =>
    request<QAView>(`${qaPath(folder)}/questions/${encodeURIComponent(qid)}`, { method: 'PUT', body: JSON.stringify(body) }),
  reorderQuestions: (folder: string, order: string[]) =>
    request<QAView>(`${qaPath(folder)}/questions/order`, { method: 'PUT', body: JSON.stringify({ order }) }),
  deleteQuestion: (folder: string, qid: string) =>
    request<QAView>(`${qaPath(folder)}/questions/${encodeURIComponent(qid)}`, { method: 'DELETE' }),
  answerQuestions: (folder: string, ids: string[] | null) =>
    request<QAView>(`${qaPath(folder)}/answer`, { method: 'POST', body: JSON.stringify({ ids }) }),
  regenerate: (folder: string, qid: string, feedback: string | null) =>
    request<QAView>(`${qaPath(folder)}/regenerate/${encodeURIComponent(qid)}`, { method: 'POST', body: JSON.stringify({ feedback }) }),
  salaryExpectation: (
    folder: string,
    body: { question_id?: string | null; question_text?: string | null; limit?: Limit | null; research?: boolean },
  ) => request<SalaryResearchResponse>(`${qaPath(folder)}/salary`, { method: 'POST', body: JSON.stringify(body) }),
  applySalaryEstimate: (
    folder: string,
    body: { min: number; max: number; currency: string; period: string; label?: string },
  ) =>
    request<{ folder: string; report: WriteReport; row: Row | null }>(`${qaPath(folder)}/salary/apply-estimate`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // ---- Q&A Bank ----
  qaBank: () => request<QABankResponse>('/qa-bank'),
  upsertBankEntry: (body: {
    question: string
    answer: string
    voice_sample?: boolean
    tags?: string[]
    source_folder?: string | null
    source_question_id?: string | null
    entry_id?: string | null
  }) => request<QABankEntry>('/qa-bank/entries', { method: 'POST', body: JSON.stringify(body) }),
  updateBankEntry: (
    entryId: string,
    body: { question?: string; answer?: string; voice_sample?: boolean; tags?: string[] },
  ) =>
    request<QABankEntry>(`/qa-bank/entries/${encodeURIComponent(entryId)}`, {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  deleteBankEntry: (entryId: string) =>
    request<QABankResponse>(`/qa-bank/entries/${encodeURIComponent(entryId)}`, { method: 'DELETE' }),
  setPiiTerms: (terms: string[]) =>
    request<QABankResponse>('/qa-bank/pii-terms', { method: 'PUT', body: JSON.stringify({ terms }) }),
  qaBankSimilar: (body: { text: string; top_k?: number; min_score?: number; exclude_entry_id?: string | null }) =>
    request<SimilarCheckResponse>('/qa-bank/similar', { method: 'POST', body: JSON.stringify(body) }),
  qaBankReview: (body: { question: string; answer: string; mode?: string | null; exclude_entry_id?: string | null }) =>
    request<BankReviewResponse>('/qa-bank/review', { method: 'POST', body: JSON.stringify(body) }),

  // ---- standalone converter ----
  tools: () => request<{ soffice: string | null; pdf2docx: boolean; targets: string[] }>('/files/tools'),
  convertFile: async (file: File, target: string) => {
    const form = new FormData()
    form.append('file', file, file.name)
    form.append('target', target)
    return raw('/files/convert', { method: 'POST', body: form }, false)
  },
  convertAllFilesToPdf: async (files: File[]) => {
    const form = new FormData()
    for (const f of files) form.append('files', f, f.name)
    return raw('/files/convert-all-pdf', { method: 'POST', body: form }, false)
  },
}

function filesPath(folder: string) {
  return `/sessions/${encodeURIComponent(folder)}/files`
}

function qaPath(folder: string) {
  return `/sessions/${encodeURIComponent(folder)}/qa`
}
