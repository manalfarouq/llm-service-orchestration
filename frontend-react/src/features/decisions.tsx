import { useEffect, useId, useState, useSyncExternalStore } from "react";
import { ArrowRight, Check, ClipboardList, FileClock, RefreshCw } from "lucide-react";
import { api, directRead, readMode } from "../lib/api";
import { canRecheck, decide, getAccessCode, getOrigin, getResults, isBusy, reconcileQueue,
  recheck, snapshot, subscribe } from "./decision-state";
import type { DecisionRecord, Mode, PendingAction } from "./decision-state";
import "./decisions.css";

export { getOrigin, rememberOrigin } from "./decision-state";
export type { PendingAction } from "./decision-state";

const actionLabels: Record<string, string> = { replace: "Remplacer", remove: "Retirer", keep: "Conserver" };
const statusLabels: Record<string, string> = { approved: "Validée", refused: "Refusée", pending: "En attente", cancelled: "Annulée" };
const coverageLabels: Record<string, string> = { stockout: "rupture", critical: "critique", overstock: "surstock", no_demand: "sans demande", ok: "normal", missing_data: "donnée manquante" };
const availabilityLabels: Record<string, string> = { in_stock: "en stock", limited: "stock limité", out_of_stock: "indisponible" };
const errorText = (error: unknown) => error instanceof Error ? error.message : "Service indisponible.";
const dateText = (value: string) => new Date(value).toLocaleString("fr-FR");
const actionTitle = (value?: string) => value ? actionLabels[value] || value : "Proposition";
const money = (value: number, currency?: string) =>
  value.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " " + (currency || "(devise non confirmée)");

type ItemDetail = { name: string; category: string; unit_price: number; currency?: string };
type Stock = { available: number; coverage_status: string };
type Replacement = { name: string; supplier_name: string; price: number; currency?: string; availability: string; lead_time_days: number };
function ProductComparison({ action, real }: { action: PendingAction; real: boolean }) {
  const { product_id: product, replacement_id: replacement } = action.args;
  const [details, setDetails] = useState<{ product: string | undefined; replacement: string | null | undefined;
    item?: ItemDetail; stock?: Stock; supplier?: Replacement }>();
  useEffect(() => {
    let current = true;
    if (real && product) {
      void directRead().then(async allowed => {
        if (!allowed || !current) return;
        const [item, stock, supplier] = await Promise.all([
          api<ItemDetail>("catalog", "/catalog/products/" + encodeURIComponent(product)).catch(() => undefined),
          api<Stock>("inventory", "/stocks/" + encodeURIComponent(product)).catch(() => undefined),
          replacement ? api<Replacement>("catalog", "/catalog/supplier-products/" + encodeURIComponent(replacement)).catch(() => undefined) : undefined,
        ]);
        if (current && await readMode() === false && current) setDetails({ product, replacement, item, stock, supplier });
      }).catch(() => {});
    }
    return () => { current = false; };
  }, [real, product, replacement]);
  const data = real && details?.product === product && details?.replacement === replacement ? details : undefined;
  return <div className="decision-products">
    <div><small>Produit concerné</small><strong>{data?.item?.name || product || "Produit inconnu"}</strong>
      <code>{data?.item && product}</code>
      {data?.item && <small>{data.item.category} · {money(data.item.unit_price, data.item.currency)}</small>}
      {data?.stock && <small>Stock disponible {data.stock.available} · {coverageLabels[data.stock.coverage_status] || data.stock.coverage_status}</small>}
    </div>
    {action.args.action === "replace" && replacement && <><ArrowRight size={17} aria-hidden="true"/><div>
      <small>Remplacement proposé</small><strong>{data?.supplier?.name || replacement}</strong>
      {data?.supplier && <><code>{replacement}</code><small>{data.supplier.supplier_name} · {money(data.supplier.price, data.supplier.currency)}</small>
        <small>{availabilityLabels[data.supplier.availability] || data.supplier.availability} · livraison en {data.supplier.lead_time_days} j</small></>}
    </div></>}
  </div>;
}

export function DecisionCard({ action, origin }: { action: PendingAction; origin: Mode }) {
  useSyncExternalStore(subscribe, snapshot);
  const [mode, setMode] = useState<Mode>(null);
  const [loading, setLoading] = useState(true);
  const [confirm, setConfirm] = useState<boolean | null>(null);
  const [code, setCode] = useState(getAccessCode);
  const [note, setNote] = useState("");
  const labelId = useId();
  const id = action.action_id;
  const provenance = origin === getOrigin(id) ? origin : null;
  useEffect(() => {
    let alive = true;
    void readMode().then(m => { if (alive) { setMode(m); setLoading(false); } });
    return () => { alive = false; };
  }, [id, provenance]);
  const result = getResults()[id];
  const busy = isBusy(id);
  const compatible = provenance !== null && mode === provenance;
  async function confirmDecision() {
    if (confirm === null) return;
    setNote("");
    try { await decide(action, confirm, code, provenance); }
    catch (error) { setMode(await readMode()); setNote(errorText(error)); }
    finally { setConfirm(null); setCode(getAccessCode()); }
  }
  return <article className="decision-card panel">
    <header><div><small>Proposition <code>{id}</code></small><h3>{actionTitle(action.args.action)} un produit</h3></div>
      <span className="decision-origin">Provenance {provenance === null ? "inconnue" : provenance ? "simulée" : "réelle"}</span></header>
    <ProductComparison action={action} real={mode === false && provenance === false}/>
    {action.args.reason && <p className="decision-reason"><small>Motif proposé</small>{action.args.reason}</p>}
    <div aria-live="polite">
      {busy ? <p className="notice">Vérification en cours…</p> : result ? <>
        <p className="notice" data-outcome={result.outcome}>{result.detail}</p>
        {canRecheck(result) && <button className="btn" onClick={async () => {
          try { setNote((await recheck(result)) || ""); } catch (error) { setNote(errorText(error)); }
        }}>Vérifier l’état</button>}
      </> : loading ? <p className="muted">Vérification de la provenance…</p>
        : !compatible ? <p className="notice">La provenance ou le mode actuel empêche la confirmation. Relancez une analyse depuis l’Assistant.</p>
        : confirm === null ? <div className="decision-actions">
          <button type="button" className="btn btn-primary" id={labelId + "-approve"} onClick={() => { setConfirm(true); setNote(""); }}><Check size={15}/> Valider</button>
          <button type="button" className="btn" id={labelId + "-refuse"} onClick={() => { setConfirm(false); setNote(""); }}>Refuser</button></div>
        : <form className="decision-confirm" onSubmit={event => { event.preventDefault(); void confirmDecision(); }}>
          <strong>Confirmer {confirm ? "la validation" : "le refus"} de cette proposition ?</strong>
          <label htmlFor={labelId}>Votre code d’accès</label>
          <input id={labelId} className="field" type="password" autoComplete="off" autoFocus required value={code} maxLength={200} onChange={e => setCode(e.target.value)} />
          <div className="decision-actions"><button type="submit" disabled={!code.trim()} className="btn btn-primary">
            Confirmer {confirm ? "la validation" : "le refus"}</button>
            <button type="button" className="btn" onClick={() => { setConfirm(null); requestAnimationFrame(() => document.getElementById(labelId + (confirm ? "-approve" : "-refuse"))?.focus()); }}>Annuler</button></div>
        </form>}
      {note && <p className="notice">{note}</p>}
    </div>
  </article>;
}

type AuditEvent = { from_status: string | null; to_status: string; at: string; actor: string; client: string; note?: string };
type AuditRecord = DecisionRecord & { events: AuditEvent[] };
async function requireCatalogue() {
  if (await readMode() !== false) throw new Error("L’historique est accessible lorsque le mode réel est confirmé.");
  if (!(await directRead())) throw new Error("La lecture directe du catalogue est désactivée.");
}
function History({ refresh }: { refresh: number }) {
  const [filter, setFilter] = useState("");
  const [selected, select] = useState<number | null>(null);
  const [records, setRecords] = useState<DecisionRecord[]>([]);
  const [detail, setDetail] = useState<AuditRecord | null>(null);
  const [error, setError] = useState("");
  const [detailError, setDetailError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let current = true;
    setError(""); setLoading(true); setRecords([]); select(null);
    void (async () => {
      await requireCatalogue();
      const data = await api<{items: DecisionRecord[]}>("catalog", "/decisions?limit=200" + (filter ? "&status=" + filter : ""));
      await requireCatalogue();
      if (current) setRecords(data.items);
    })().catch(error => { if (current) setError(errorText(error)); }).finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [filter, refresh]);
  useEffect(() => {
    let current = true;
    setDetail(null); setDetailError("");
    if (selected !== null) {
      void (async () => {
        await requireCatalogue();
        const data = await api<AuditRecord>("catalog", "/decisions/" + selected);
        await requireCatalogue();
        if (current) setDetail(data);
      })().catch(error => { if (current) setDetailError(errorText(error)); });
    }
    return () => { current = false; };
  }, [selected, refresh]);
  return <section className="decision-history panel"><header><h2>Historique du catalogue</h2>
    <label>Statut <select value={filter} onChange={e => setFilter(e.target.value)} className="field"><option value="">Tous</option>
      {Object.entries(statusLabels).map(([value, label]) => <option value={value} key={value}>{label}</option>)}</select></label></header>
    {loading ? <p role="status">Lecture du catalogue…</p> : error ? <p className="notice" role="status">{error}</p>
      : records.length === 0 ? <p className="muted">Aucune décision pour ce filtre.</p>
      : <div className="decision-table"><table><thead><tr>{["Décision", "Produit", "Action", "Statut", "Décideur", "Date"].map(t => <th key={t}>{t}</th>)}</tr></thead>
        <tbody>{records.map(d => <tr key={d.decision_id}><td><button className="btn" aria-label={`Ouvrir le journal de la décision ${d.decision_id}`}
          onClick={() => select(d.decision_id)}>N° {d.decision_id}</button></td><td>{d.product_id}</td><td>{actionTitle(d.action)}</td>
          <td>{statusLabels[d.decision_status] || d.decision_status}</td><td>{d.decided_by || "—"}</td><td>{dateText(d.created_at)}</td></tr>)}</tbody></table></div>}
    {selected !== null && !error && <div aria-live="polite" className="decision-audit"><h3>Journal de la décision n° {selected}</h3>
      {detailError ? <p>{detailError}</p> : detail?.decision_id === selected ? <>
        <p>{detail.reason}</p>{detail.replacement_id && <p>Remplacement {detail.replacement_id}</p>}
        <p>Décideur · {detail.decided_by || "—"}<br/>Client d’enregistrement · {detail.recorded_by_client}</p>
        <ol>{detail.events.map((event, i) => <li key={i}><strong>{statusLabels[event.from_status || ""] || "Création"} → {statusLabels[event.to_status] || event.to_status}</strong>
          <span>{dateText(event.at)} · {event.actor} · {event.client}</span>{event.note && <span>{event.note}</span>}</li>)}</ol>
      </> : <p>Lecture du journal…</p>}</div>}
  </section>;
}

const tabs = ["En attente", "Traitées en session", "Historique"] as const;
export function DecisionsPage() {
  useSyncExternalStore(subscribe, snapshot);
  const [tab, setTab] = useState<typeof tabs[number]>("En attente");
  const [queue, setQueue] = useState<PendingAction[] | null>(null);
  const [selectedId, select] = useState("");
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let active = true;
    const before = getResults();
    setQueue(null); setError("");
    void api<PendingAction[]>("orchestrator", "/actions/pending").then(items => {
      if (active) { reconcileQueue(items, before); setQueue(items); }
    }).catch(error => { if (active) setError(errorText(error)); });
    return () => { active = false; };
  }, [refresh, tab]);
  const results = getResults();
  const items = tab === "Traitées en session" ? Object.values(results).map(r => r.action)
    : (queue || []);
  const selected = items.find(a => a.action_id === selectedId) || items[0];
  return <section className="decisions-view"><header className="page-head"><div><h1>Décisions</h1>
    <p className="muted">Examinez les propositions et retrouvez les décisions enregistrées.</p></div>
    <button className="btn" onClick={() => setRefresh(n => n + 1)}><RefreshCw size={15}/> Actualiser</button></header>
    <div className="decision-tabs" role="group" aria-label="Vue des décisions">{tabs.map(t =>
      <button type="button" key={t} aria-pressed={t === tab} onClick={() => setTab(t)}>{t}</button>)}</div>
    {tab === "Historique" ? <History refresh={refresh}/> : <>
      {tab === "En attente" && error ? <p className="notice" role="alert">{error}</p>
        : tab === "En attente" && queue === null ? <p className="muted" role="status">Lecture des propositions…</p>
        : selected ? <div className="decision-layout"><aside className="panel decision-list" aria-label="Propositions">
          <h2>Propositions <span>{items.length}</span></h2>
          {items.map(a => <button type="button" aria-pressed={selected.action_id === a.action_id} key={a.action_id} onClick={() => select(a.action_id)}>
            <span>{actionTitle(a.args.action)} · {a.args.product_id}</span><code>{a.action_id}</code></button>)}</aside>
          <DecisionCard key={selected.action_id + ":" + refresh} action={selected} origin={getOrigin(selected.action_id)}/></div>
        : <div className="panel decision-empty">{tab === "En attente" ? <ClipboardList aria-hidden="true"/> : <FileClock aria-hidden="true"/>}
          <h2>{tab === "En attente" ? "Aucune proposition en attente" : "Aucune décision traitée dans cet onglet"}</h2>
          {tab === "En attente" && <a className="btn" href="/assistant">Ouvrir l’Assistant <ArrowRight size={14}/></a>}</div>}
    </>}
  </section>;
}
