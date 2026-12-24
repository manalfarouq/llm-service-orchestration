import { api, ApiError, directRead, readMode } from "../lib/api";

export type Mode = boolean | null;
export interface PendingAction {
  action_id: string;
  tool: string;
  args: { action?: string; product_id?: string; replacement_id?: string | null; reason?: string };
}
export interface DecisionRecord {
  decision_id: number;
  product_id: string;
  replacement_id?: string | null;
  action: string;
  decision_status: string;
  created_at: string;
  reason: string;
  decided_by: string | null;
  recorded_by_client: string;
}
export interface DecisionResult {
  action: PendingAction;
  origin: Mode;
  approved: boolean;
  outcome: "uncertain" | "conflict" | "verified" | "simulated" | "rejected";
  detail: string;
  proofId?: number;
}
interface DecisionSession {
  origins: Record<string, Mode>;
  results: Record<string, DecisionResult>;
}

const key = "smartretail.decisions.v1";
function restore(): DecisionSession {
  try {
    const data = JSON.parse(sessionStorage.getItem(key) || "null");
    if (data?.origins && data?.results) return { origins: data.origins, results: data.results };
  } catch { /* Storage may be unavailable in private browsing. */ }
  return { origins: {}, results: {} };
}

let session = restore();
// The personal access code stays in memory: never written to browser storage.
let accessCode = "";
const locks = new Set<string>();
const listeners = new Set<() => void>();
let revision = 0;
export const snapshot = () => revision;
export function subscribe(callback: () => void) {
  listeners.add(callback);
  return () => { listeners.delete(callback); };
}
function publish() {
  revision++;
  for (const listener of listeners) listener();
}
function save(next: DecisionSession) {
  session = next;
  try { sessionStorage.setItem(key, JSON.stringify(next)); } catch { /* In-memory session still works. */ }
  publish();
}
export const getOrigin = (id: string): Mode => session.origins[id] ?? null;
export const getResults = () => session.results;
export const getAccessCode = () => accessCode;
export const isBusy = (id: string) => locks.has(id);
export function rememberOrigin(id: string, mode: Mode) {
  const exists = Object.hasOwn(session.origins, id);
  if (exists && getOrigin(id) === mode) return;
  save({ ...session, origins: { ...session.origins, [id]: exists ? null : mode } });
}
function put(result: DecisionResult) {
  save({ ...session, results: { ...session.results, [result.action.action_id]: result } });
}
export const canRecheck = (result: DecisionResult) =>
  result.outcome === "uncertain" || result.outcome === "rejected";

export function reconcileQueue(pending: PendingAction[], beforeRead: Record<string, DecisionResult>) {
  const results = { ...session.results };
  let changed = false;
  for (const { action_id } of pending) {
    const previous = results[action_id];
    if (previous && beforeRead[action_id] === previous && canRecheck(previous) && !locks.has(action_id)) {
      delete results[action_id];
      changed = true;
    }
  }
  if (changed) save({ ...session, results });
}

async function hasProof(result: DecisionResult) {
  if (!result.proofId || result.origin !== false || !(await directRead())) return false;
  const row = await api<DecisionRecord>("catalog", `/decisions/${result.proofId}`);
  const args = result.action.args;
  return row.decision_id === result.proofId &&
    row.decision_status === (result.approved ? "approved" : "refused") &&
    !!args.action && row.action === args.action && !!args.product_id &&
    row.product_id === args.product_id && (row.replacement_id ?? null) === (args.replacement_id ?? null);
}
const verified = (result: DecisionResult): DecisionResult => ({
  ...result, outcome: "verified",
  detail: `${result.approved ? "Validation" : "Refus"} vérifié${result.approved ? "e" : ""} dans le catalogue (n° ${result.proofId}).`,
});
interface Reply {
  status: string;
  detail?: string;
  catalog_status?: number;
  result?: { decision_id?: number };
}

// The lock is shared by both routes. Persist uncertainty before the POST so a page reload
// after the catalogue commits cannot silently make this proposal actionable again.
export async function decide(action: PendingAction, approved: boolean, code: string, origin: Mode) {
  const id = action.action_id;
  const trimmed = code.trim();
  if (origin === null || origin !== getOrigin(id) || !trimmed || trimmed.length > 200 ||
      locks.has(id) || getResults()[id]) return;
  // Such a character cannot travel in an HTTP header, so the code cannot be a valid one.
  if (!/^[\x21-\x7e]+$/.test(trimmed)) throw new Error("Code d’accès invalide.");
  locks.add(id);
  publish();
  try {
    if (await readMode() !== origin || getOrigin(id) !== origin) {
      throw new Error("Le mode a changé ou reste inconnu. Actualisez la proposition avant de décider.");
    }
    let result: DecisionResult = { action, origin, approved, outcome: "uncertain",
      detail: "Résultat incertain. Vérifiez l’état avant toute nouvelle tentative." };
    accessCode = trimmed;
    save({ ...session, results: { ...session.results, [id]: result } });
    try {
      const reply = await api<Reply>("orchestrator", `/actions/${encodeURIComponent(id)}/decision`, { approved }, trimmed);
      if (reply.status === "failed" && reply.catalog_status === 409) {
        result = { ...result, outcome: "conflict", detail: "Conflit (409). Une autre décision existe sous cette clé. Consultez l’historique." };
      } else if (reply.status === (approved ? "executed" : "refused")) {
        const mode = await readMode();
        if (mode === origin && getOrigin(id) === origin) {
          if (mode) {
            result = { ...result, outcome: "simulated", detail: `${approved ? "Validation simulée" : "Refus simulé"}. Le catalogue réel reste inchangé.` };
          } else {
            const proofId = reply.result?.decision_id;
            if (typeof proofId === "number" && Number.isSafeInteger(proofId) && proofId > 0) result.proofId = proofId;
            result.detail = "Réponse reçue de l’orchestrateur. L’enregistrement dans le catalogue reste à vérifier.";
            if (await hasProof(result).catch(() => false)) result = verified(result);
          }
        }
      } else if (reply.status === "failed" && reply.catalog_status && reply.catalog_status < 500) {
        result = { ...result, outcome: "rejected", detail: reply.detail || "Le catalogue a rejeté la demande." };
      } else if (reply.detail) {
        result.detail += " " + reply.detail;
      }
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        result = { ...result, outcome: "conflict", detail: "Conflit (409). Consultez l’historique du catalogue." };
      } else if (error instanceof ApiError && error.status >= 400 && error.status < 500 &&
                 ![404, 408].includes(error.status) && !result.proofId) {
        if (error.status === 401) accessCode = "";
        result = { ...result, outcome: "rejected", detail: error.message };
      }
    }
    put(result);
  } finally {
    locks.delete(id);
    publish();
  }
}
export async function recheck(result: DecisionResult) {
  const id = result.action.action_id;
  if (!canRecheck(result) || locks.has(id)) return;
  locks.add(id);
  publish();
  try {
    const queue = await api<PendingAction[]>("orchestrator", "/actions/pending");
    if (queue.some(action => action.action_id === id)) {
      const results = { ...session.results };
      delete results[id];
      save({ ...session, results });
      return "La proposition est de nouveau en attente. Une nouvelle confirmation est nécessaire.";
    }
    if (getOrigin(id) === false && await readMode() === false && await hasProof(result)) {
      put(verified(result));
    } else {
      put({ ...result, outcome: "uncertain", detail: "Proposition absente de la file. Son enregistrement reste à vérifier." });
    }
  } finally {
    locks.delete(id);
    publish();
  }
}
