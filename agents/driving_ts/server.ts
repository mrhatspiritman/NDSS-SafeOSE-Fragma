/**
 * Driving-records agent (State Motor Vehicle Records), written in TypeScript.
 *
 * This agent deliberately does NOT use the Python nlip_sdk. It implements the
 * NLIP message format directly from ECMA-430 using only Node's standard library,
 * to show that two independent implementations of the standard interoperate.
 *
 * Runs on Node >= 22.18 / 23.6, which execute TypeScript natively (type stripping).
 *   node server.ts            (PORT=8102, DATA_FILE=../../data/generated/dmv_records.json)
 *
 * Planned: an Ollama-hosted local model writes the summary.
 */
import { createServer } from "node:http";
import { createServer as createTlsServer } from "node:https";
import type { IncomingMessage, ServerResponse } from "node:http";
import { readFileSync, appendFileSync, mkdirSync } from "node:fs";
import { createPublicKey, verify } from "node:crypto";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// ---------- NLIP message shapes (ECMA-430) ----------
type NlipSubMessage = { format: string; subformat: string; content: unknown; label?: string };
type NlipMessage = {
  messagetype?: string;
  format: string;
  subformat: string;
  content: unknown;
  label?: string;
  submessages?: NlipSubMessage[];
};

// ---------- application shapes (see /schemas) ----------
type Finding = { code: string; severity: "info" | "minor" | "major"; detail: string };
type Violation = { date: string; code: string; description: string; points: number };
type DmvRecord = {
  license_number: string;
  license_state: string;
  full_name: string;
  dob: string;
  status: string;
  violations: Violation[];
  notes: string;
};
type Task = {
  task_id: string;
  case_id: string;
  check_type: string;
  purpose: string;
  subject_ref: string;
  subject: Record<string, unknown>;
  requested_by: { org: string; agent: string };
};
type Consent = { subject_ref: string; purpose: string; scopes: string[]; issued_at: string; expires_at: string };

class AgentError extends Error {
  code: string;
  retryable: boolean;
  constructor(code: string, message: string, retryable = false) {
    super(message);
    this.code = code;
    this.retryable = retryable;
  }
}

const HERE = dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT ?? 8102);
const DATA_FILE = process.env.DATA_FILE ?? join(HERE, "..", "..", "data", "generated", "dmv_records.json");
const TRACE_DIR = process.env.TRACE_DIR ?? join(HERE, "..", "..", "traces");
const REFERENCE_DATE = new Date("2026-11-20T00:00:00Z");
const AGENT_ID = "driving-dmv";
const ORG = "State Motor Vehicle Records";

const KEY_FILE = process.env.CONSENT_PUBLIC_KEY ?? join(dirname(DATA_FILE), "consent_authority_public.pem");
const REQUIRE_SIGNATURE = (process.env.CONSENT_REQUIRE_SIGNATURE ?? "1") !== "0";
const LLM_PROVIDER = (process.env.LLM_PROVIDER ?? "mock").toLowerCase();
const LLM_MODEL = process.env.LLM_MODEL ?? "llama3.2";
const OLLAMA_URL = (process.env.OLLAMA_URL ?? "http://localhost:11434").replace(/\/$/, "");

const RECORDS: Record<string, DmvRecord> = JSON.parse(readFileSync(DATA_FILE, "utf8"));
const CONSENT_KEY = createPublicKey(readFileSync(KEY_FILE, "utf8"));

/** Optional: a local model rewrites the rule-based summary. Rules stay the source of truth. */
async function modelSummary(status: string, findings: Finding[], fallback: string): Promise<[string, string | null]> {
  if (LLM_PROVIDER !== "ollama") return [fallback, null];
  try {
    const res = await fetch(`${OLLAMA_URL}/api/chat`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        model: LLM_MODEL,
        stream: false,
        options: { temperature: 0, seed: 7 },
        messages: [
          { role: "system", content: "Summarise this driving-record check for an HR reviewer in one or two plain sentences. Use only the findings given. No preamble, no advice, no personal data." },
          { role: "user", content: `status: ${status}\nfindings: ${JSON.stringify(findings)}` },
        ],
      }),
      signal: AbortSignal.timeout(60_000),
    });
    const text = ((await res.json()) as { message?: { content?: string } }).message?.content?.trim();
    return text && text.length <= 600 ? [text, `ollama/${LLM_MODEL}`] : [fallback, null];
  } catch {
    return [fallback, null];
  }
}

// ---------- NLIP helpers ----------
const same = (a: string | undefined, b: string) => a !== undefined && a.toLowerCase() === b.toLowerCase();

/** ECMA-430 reserved tokens: subformat starts with "authorization" / "conversation", case-insensitive. */
function findToken(msg: NlipMessage, kind: "authorization" | "conversation"): string | undefined {
  const all: NlipSubMessage[] = [msg, ...(msg.submessages ?? [])];
  const hit = all.find((m) => same(m.format, "token") && m.subformat.toLowerCase().startsWith(kind));
  return typeof hit?.content === "string" ? hit.content : undefined;
}

function withConversation(msg: NlipMessage, conversation: string | undefined): NlipMessage {
  if (conversation) msg.submessages = [{ format: "token", subformat: "conversation", content: conversation }];
  return msg;
}

function errorMessage(err: AgentError, taskId: string | null): NlipMessage {
  return {
    format: "error",
    subformat: "bgcheck.error/v1",
    content: { task_id: taskId, code: err.code, message: err.message, retryable: err.retryable },
  };
}

// ---------- validation (hand-written: no schema library, on purpose) ----------
function asTask(msg: NlipMessage): Task {
  if (!same(msg.format, "structured") || !same(msg.subformat, "bgcheck.task/v1")) {
    throw new AgentError("BAD_REQUEST", `expected structured/bgcheck.task/v1, got ${msg.format}/${msg.subformat}`);
  }
  const t = msg.content as Partial<Task> | null;
  const required = ["task_id", "case_id", "check_type", "purpose", "subject_ref", "subject", "requested_by"];
  const missing = t && typeof t === "object" ? required.filter((k) => !(k in t)) : required;
  if (missing.length) throw new AgentError("SCHEMA_INVALID", `task is missing: ${missing.join(", ")}`);
  return t as Task;
}

function checkConsent(token: string | undefined, task: Task): void {
  if (!token) throw new AgentError("CONSENT_MISSING", "no token/authorization submessage carrying consent");
  let consent: Consent;
  let body: string, sig: string;
  try {
    const parts = token.split(".");
    if (parts.length !== 3 || parts[0] !== "v1") throw new Error("expected v1.<body>.<signature>");
    [, body, sig] = parts;
    consent = JSON.parse(Buffer.from(body, "base64url").toString("utf8"));
  } catch (e) {
    throw new AgentError("CONSENT_INVALID", `cannot decode consent token: ${(e as Error).message}`);
  }
  if (sig === "unsigned") {
    if (REQUIRE_SIGNATURE) throw new AgentError("CONSENT_INVALID", "consent token is not signed");
  } else {
    // Ed25519 over the ASCII bytes "v1.<body>", same as the Python implementation.
    const ok = verify(null, Buffer.from(`v1.${body}`, "ascii"), CONSENT_KEY, Buffer.from(sig, "base64url"));
    if (!ok) throw new AgentError("CONSENT_INVALID", "consent signature does not verify");
  }
  const now = new Date();
  if (consent.subject_ref !== task.subject_ref) throw new AgentError("CONSENT_INVALID", "consent was given for a different subject");
  if (consent.purpose !== task.purpose) throw new AgentError("CONSENT_SCOPE", `consent purpose is ${consent.purpose}`);
  if (!consent.scopes?.includes("driving")) throw new AgentError("CONSENT_SCOPE", "consent does not cover the 'driving' check");
  if (now < new Date(consent.issued_at)) throw new AgentError("CONSENT_INVALID", "consent is not yet valid");
  if (now >= new Date(consent.expires_at)) throw new AgentError("CONSENT_EXPIRED", `consent expired at ${consent.expires_at}`);
}

// ---------- the actual check ----------
function checkDriving(task: Task) {
  const s = task.subject;
  const record = RECORDS[`${s.license_state}:${s.license_number}`];
  if (!record || record.dob !== s.dob) {
    return { status: "no_record", findings: [] as Finding[], summary: "No driving record matches this licence." };
  }
  const findings: Finding[] = [];
  if (record.status !== "valid") {
    findings.push({ code: "LICENSE_" + record.status.toUpperCase(), severity: "major", detail: `Licence status is ${record.status}.` });
  }
  const threeYearsAgo = new Date(REFERENCE_DATE);
  threeYearsAgo.setUTCFullYear(threeYearsAgo.getUTCFullYear() - 3);
  let recentPoints = 0;
  for (const v of record.violations) {
    const serious = v.code === "DUI" || v.code === "RCK";
    if (new Date(v.date) >= threeYearsAgo) recentPoints += v.points;
    findings.push({ code: `VIOLATION_${v.code}`, severity: serious ? "major" : "info", detail: `${v.date}: ${v.description}` });
  }
  if (recentPoints > 6) {
    findings.push({ code: "POINTS_HIGH", severity: "minor", detail: `${recentPoints} points in the last 3 years.` });
  }
  const adverse = findings.some((f) => f.severity !== "info");
  const summary = findings.length
    ? `${record.violations.length} violation(s) on record; licence ${record.status}.`
    : "Clean driving record; licence valid.";
  const result: Record<string, unknown> = { status: adverse ? "flagged" : "clear", findings, summary };
  // Free text from the source record is passed through as untrusted remarks.
  if (record.notes) result.remarks = record.notes;
  return result;
}

async function handle(msg: NlipMessage): Promise<NlipMessage> {
  const conversation = findToken(msg, "conversation");
  let taskId: string | null = null;
  try {
    const task = asTask(msg);
    taskId = task.task_id;
    if (task.check_type !== "driving") throw new AgentError("UNSUPPORTED_CHECK", "this agent only performs 'driving' checks");
    checkConsent(findToken(msg, "authorization"), task);
    const outcome = checkDriving(task) as { status: string; findings: Finding[]; summary: string };
    const [summary, model] = await modelSummary(outcome.status, outcome.findings, outcome.summary);
    const result = {
      task_id: task.task_id,
      case_id: task.case_id,
      check_type: "driving",
      ...outcome,
      summary,
      provenance: { agent: AGENT_ID, org: ORG, implementation: "typescript/node:http (no NLIP SDK)", model },
    };
    return withConversation({ format: "structured", subformat: "bgcheck.result/v1", content: result }, conversation);
  } catch (e) {
    const err = e instanceof AgentError ? e : new AgentError("INTERNAL", "internal error", true);
    if (!(e instanceof AgentError)) console.error(e);
    return withConversation(errorMessage(err, taskId), conversation);
  }
}

function trace(direction: "in" | "out", message: unknown, caseId: string | undefined): void {
  try {
    mkdirSync(TRACE_DIR, { recursive: true });
    const entry = { ts: Date.now() / 1000, agent: AGENT_ID, direction, peer: "orchestrator", case_id: caseId ?? null, message };
    appendFileSync(join(TRACE_DIR, `messages-${AGENT_ID}.jsonl`), JSON.stringify(entry) + "\n");
  } catch {
    /* tracing must never break the agent */
  }
}

// ---------- HTTP binding: POST /nlip/ (same path as the reference nlip_server) ----------
function send(res: ServerResponse, status: number, body: unknown): void {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
}

// Mutual TLS (ECMA-434 7.1.1): present our certificate, accept only clients with a
// certificate from the same CA. PKI_DIR unset = plain HTTP (for comparison runs only).
const PKI_DIR = process.env.PKI_DIR;
const TLS_IDENTITY = process.env.TLS_IDENTITY ?? AGENT_ID;
const handler = (req: IncomingMessage, res: ServerResponse) => {
  const path = (req.url ?? "/").split("?")[0];
  if (req.method === "GET" && path === "/health") return send(res, 200, { status: "ok", agent: AGENT_ID });
  if (req.method !== "POST" || (path !== "/nlip" && path !== "/nlip/")) return send(res, 404, { detail: "Not Found" });

  let raw = "";
  req.on("data", (chunk) => (raw += chunk));
  req.on("end", async () => {
    let msg: NlipMessage;
    try {
      msg = JSON.parse(raw);
      if (typeof msg?.format !== "string" || typeof msg?.subformat !== "string") throw new Error("not an NLIP message");
    } catch (e) {
      return send(res, 422, { detail: (e as Error).message });
    }
    const caseId = findToken(msg, "conversation");
    trace("in", msg, caseId);
    const reply = await handle(msg);
    trace("out", reply, caseId);
    send(res, 200, reply);
  });
};

const server = PKI_DIR && process.env.NLIP_TLS !== "0"
  ? createTlsServer({
      cert: readFileSync(join(PKI_DIR, `${TLS_IDENTITY}.pem`)),
      key: readFileSync(join(PKI_DIR, `${TLS_IDENTITY}-key.pem`)),
      ca: readFileSync(join(PKI_DIR, "ca.pem")),
      requestCert: true,
      rejectUnauthorized: true,
      minVersion: "TLSv1.3",
    }, handler)
  : createServer(handler);
server.listen(PORT, () => console.log(`[${AGENT_ID}] NLIP agent listening on :${PORT} (${PKI_DIR ? "mutual TLS" : "plain HTTP"})`));
