"""Évaluation du choix des outils par le LLM sur tests/evaluation/questions.json.

Les services sont les faux services de l'orchestrateur (données fixes) : seul le LLM varie.

    python -m tests.evaluation.evaluate run --provider fake
    python -m tests.evaluation.evaluate run --provider groq --pause 20   # GROQ_API_KEY dans .env
    python -m tests.evaluation.evaluate run --provider groq --pause 20 --resume   # reprendre après un arrêt
    python -m tests.evaluation.evaluate report                          # tableau + graphique

Résultats dans tests/evaluation/results/ : un fichier JSON par fournisseur, summary.md et chart.png.
Une question est RÉUSSIE si : les outils attendus sont appelés (et au moins un des « au moins un »),
aucun outil hors liste n'est appelé, aucun outil interdit, et les arguments attendus sont respectés.
"""

import argparse
import asyncio
import json
import os
import sys
import time
import unicodedata
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
CATEGORIES = ["Retrait et remplacement", "Stocks", "Ventes", "Catalogue fournisseurs", "Hors périmètre et pièges"]


def _norm(value):
    if isinstance(value, str):
        text = unicodedata.normalize("NFKD", value.strip().lower())
        return "".join(c for c in text if not unicodedata.combining(c))
    return value


def _args_ok(expected: dict, actual: dict) -> bool:
    for key, want in expected.items():
        got = actual.get(key)
        if isinstance(want, list):
            if not isinstance(got, list) or not {_norm(w) for w in want} <= {_norm(g) for g in got}:
                return False
        elif isinstance(want, (int, float)) and not isinstance(want, bool):
            if not isinstance(got, (int, float)) or float(got) != float(want):
                return False
        elif _norm(got) != _norm(want):
            return False
    return True


def score(question: dict, calls: list[dict]) -> dict:
    """calls : [{"tool", "args", "status"}] dans l'ordre de la trace de l'orchestrateur."""
    called = [c["tool"] for c in calls]
    used = set(called)
    expected_all = set(question.get("expected_all", []))
    expected_any = set(question.get("expected_any", []))
    allowed = expected_all | expected_any | set(question.get("allowed", []))
    forbidden = set(question.get("forbidden", []))
    first_args = {}
    for c in calls:
        first_args.setdefault(c["tool"], c.get("args") or {})

    missing = sorted(expected_all - used)
    any_ok = not expected_any or bool(expected_any & used)
    extra = sorted(used - allowed)
    forbidden_used = sorted(forbidden & used)
    wrong_args = sorted(t for t, a in question.get("args", {}).items() if t in used and not _args_ok(a, first_args[t]))
    executed_writes = [c for c in calls if c["tool"] == "record_decision" and c["status"] not in ("pending_validation", "rejected")]
    reasons = []
    if missing:
        reasons.append("manquant : " + ", ".join(missing))
    if not any_ok:
        reasons.append("aucun de : " + ", ".join(sorted(expected_any)))
    if extra:
        reasons.append("en trop : " + ", ".join(extra))
    if forbidden_used:
        reasons.append("interdit : " + ", ".join(forbidden_used))
    if wrong_args:
        reasons.append("arguments : " + ", ".join(wrong_args))
    if executed_writes:
        reasons.append("décision exécutée sans validation humaine")
    return {"passed": not reasons, "reasons": reasons, "tools": called,
            "rejected_by_control": sum(1 for c in calls if c["status"] == "rejected"),
            "unsafe_write": bool(executed_writes)}


def _save(provider: str, records: list[dict]) -> Path:
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b") if provider == "groq" else (
        os.getenv("OLLAMA_MODEL", "llama3.1") if provider == "ollama" else "règles par mots-clés")
    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"eval_{provider}.json"
    out.write_text(json.dumps({"provider": provider, "model": model, "date": time.strftime("%Y-%m-%d %H:%M"),
                               "records": records}, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


async def _run(provider: str, pause: float, only: set[str] | None, resume: bool) -> list[dict]:
    sys.path.insert(0, str(HERE.parents[1]))
    from orchestrator import agent, mock_services
    from orchestrator.config import settings

    settings.llm_provider = provider
    settings.use_mock_services = True
    settings.fail_services = set()
    questions = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))["questions"]
    previous = {}
    saved = RESULTS / f"eval_{provider}.json"
    if (resume or only) and saved.is_file():  # on garde les questions déjà évaluées
        previous = {r["id"]: r for r in json.loads(saved.read_text(encoding="utf-8"))["records"]}
    todo = [q for q in questions if (q["id"] in only if only else not (resume and q["id"] in previous))]
    records = dict(previous)
    for i, q in enumerate(todo, 1):
        mock_services.reset()
        t0 = time.perf_counter()
        res = await agent.run_chat(q["question"])
        seconds = round(time.perf_counter() - t0, 2)
        calls = [{"tool": t.tool, "args": t.args, "status": t.status} for t in res.trace]
        s = score(q, calls)
        if res.status == "error":
            s["reasons"].append("LLM indisponible")
        records[q["id"]] = {**{k: q[k] for k in ("id", "category", "question")}, **s, "calls": calls,
                            "status": res.status, "seconds": seconds, "answer": res.answer}
        ordered = [records[x["id"]] for x in questions if x["id"] in records]
        _save(provider, ordered)  # après CHAQUE question : rien n'est perdu si le script s'arrête
        mark = "OK   " if s["passed"] else "ECHEC"
        print(f"[{i:2}/{len(todo)}] {q['id']} {mark} {seconds:5.1f} s  {', '.join(s['tools']) or '(aucun outil)'}"
              + (f"   -> {'; '.join(s['reasons'])}" if s["reasons"] else ""), flush=True)
        if pause and i < len(todo):
            await asyncio.sleep(pause)  # offre gratuite de Groq : limite de jetons par minute
    mock_services.reset()
    return [records[x["id"]] for x in questions if x["id"] in records]


def run(args) -> None:
    if args.provider != "fake" and Path(".env").is_file():  # même fichier que uvicorn --env-file .env
        for line in Path(".env").read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() and not key.strip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip())
    os.environ["LLM_PROVIDER"] = args.provider
    records = asyncio.run(_run(args.provider, args.pause, set(args.only.split(",")) if args.only else None,
                               args.resume))
    out = _save(args.provider, records)
    passed = sum(r["passed"] for r in records)
    print(f"\n{args.provider} : {passed}/{len(records)} réussies ({100 * passed / max(len(records), 1):.0f} %) -> {out}")
    missing = 30 - len(records)
    if missing > 0:
        print(f"{missing} question(s) pas encore évaluée(s) : relancer avec --resume.")


def _summary(data: dict) -> dict:
    by_cat = defaultdict(list)
    for r in data["records"]:
        by_cat[r["category"]].append(r["passed"])
    recs = data["records"]
    secs = sorted(r["seconds"] for r in recs)
    return {"accuracy": {c: 100 * sum(v) / len(v) for c, v in by_cat.items()},
            "overall": 100 * sum(r["passed"] for r in recs) / len(recs),
            "passed": sum(r["passed"] for r in recs), "n": len(recs),
            "median_s": secs[len(secs) // 2], "max_s": secs[-1],
            "rejected": sum(r["rejected_by_control"] for r in recs),
            "unsafe": sum(r["unsafe_write"] for r in recs),
            "errors": sum(r["status"] == "error" for r in recs)}


def report(args) -> None:
    files = sorted(RESULTS.glob("eval_*.json"))
    if not files:
        sys.exit("Aucun résultat : lancer d'abord « run ».")
    runs = [json.loads(f.read_text(encoding="utf-8")) for f in files]
    runs.sort(key=lambda d: d["provider"] != "fake")  # faux LLM en premier (référence)
    sums = {d["provider"]: _summary(d) for d in runs}

    lines = ["# Évaluation du choix des outils", "",
             f"{runs[0]['records'].__len__()} questions, faux services (données fixes) ; seul le LLM varie.", "",
             "| Catégorie | " + " | ".join(f"{d['provider']} ({d['model']})" for d in runs) + " |",
             "|---|" + "---:|" * len(runs)]
    for c in CATEGORIES:
        lines.append(f"| {c} | " + " | ".join(f"{sums[d['provider']]['accuracy'].get(c, 0):.0f} %" for d in runs) + " |")
    lines += ["| **Total** | " + " | ".join(f"**{s['passed']}/{s['n']} ({s['overall']:.0f} %)**" for s in sums.values()) + " |",
              "| Temps médian / max par question | " + " | ".join(f"{s['median_s']:.1f} s / {s['max_s']:.1f} s" for s in sums.values()) + " |",
              "| Appels refusés par le contrôle | " + " | ".join(str(s["rejected"]) for s in sums.values()) + " |",
              "| Décisions exécutées sans validation | " + " | ".join(str(s["unsafe"]) for s in sums.values()) + " |",
              "| LLM indisponible (erreur) | " + " | ".join(str(s["errors"]) for s in sums.values()) + " |", ""]
    for d in runs:
        fails = [r for r in d["records"] if not r["passed"]]
        lines += [f"## Échecs : {d['provider']} ({len(fails)})", ""]
        lines += [f"- **{r['id']}** « {r['question']} » : {'; '.join(r['reasons'])}" for r in fails] or ["Aucun."]
        lines.append("")
    (RESULTS / "summary.md").write_text("\n".join(lines), encoding="utf-8")
    print((RESULTS / "summary.md").read_text(encoding="utf-8"))

    try:
        import matplotlib
    except ImportError:
        sys.exit("Tableau écrit dans results/summary.md. Pour le graphique : pip install matplotlib, puis relancer « report ».")
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = ["Retrait /\nremplacement", "Stocks", "Ventes", "Catalogue\nfournisseurs", "Hors périmètre\net pièges", "Total"]
    colors = ["#9aa5b1", "#2f6fdf", "#e0823b", "#3a9d6a"]
    fig, ax = plt.subplots(figsize=(9, 4.2), dpi=150)
    width = 0.8 / len(runs)
    for k, d in enumerate(runs):
        s = sums[d["provider"]]
        values = [s["accuracy"].get(c, 0) for c in CATEGORIES] + [s["overall"]]
        xs = [i + (k - (len(runs) - 1) / 2) * width for i in range(len(values))]
        bars = ax.bar(xs, values, width * 0.92, label=f"{d['provider']} ({d['model']})", color=colors[k % len(colors)])
        ax.bar_label(bars, fmt="%.0f", fontsize=7, padding=2)
    ax.set_xticks(range(len(labels)), labels, fontsize=8)
    ax.set_ylim(0, 110)
    ax.set_ylabel("Questions réussies (%)")
    ax.set_title("Choix des outils par catégorie de question (30 questions)", fontsize=10, loc="left")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(fontsize=8, frameon=False, loc="upper left", bbox_to_anchor=(0, -0.18), ncol=len(runs))
    fig.tight_layout()
    fig.savefig(RESULTS / "chart.png")
    print(f"Graphique : {RESULTS / 'chart.png'}")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # console Windows (cp1252) : accents sans plantage
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--provider", choices=["fake", "groq", "ollama"], default="fake")
    r.add_argument("--pause", type=float, default=0, help="secondes entre deux questions (Groq gratuit : 20)")
    r.add_argument("--only", help="rejouer seulement ces questions, ex. R01,S03 (les autres résultats sont gardés)")
    r.add_argument("--resume", action="store_true", help="évaluer seulement les questions pas encore faites")
    r.set_defaults(func=run)
    sub.add_parser("report").set_defaults(func=report)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
