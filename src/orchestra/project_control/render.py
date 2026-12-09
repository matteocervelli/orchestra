"""Bounded Slack text; remote free text is never rendered."""

from __future__ import annotations

from orchestra.project_control.models import Observation, Report

LABELS = {
    "health": "Salute e versione",
    "ci": "Test e pubblicazione",
    "prs": "Richieste di modifica",
    "worktrees_branches": "Cartelle di lavoro e rami",
    "previews": "Ambienti di prova",
    "cleanup": "Pulizie",
    "security": "Sicurezza",
    "deps": "Dipendenze",
    "bugs": "Bug aperti",
    "performance": "Prestazioni",
    "roadmap": "Piano di lavoro",
}
STATES = {
    "ok": "verificato",
    "attention": "da approfondire",
    "error": "problema verificato",
    "not_verified": "non verificato",
    "not_configured": "fonte non collegata",
}


def safe(text: object) -> str:
    value = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return "".join(" " if c in "*`_~\r\n" or ord(c) < 32 else c for c in value)[:300]


def summary(report: Report) -> str:
    observations = {o.dimension: o for o in report.observations}
    health = observations["health"]
    conclusion = _health_conclusion(health)
    version = safe(health.facts.get("version") or "versione non verificata")
    reached = sum(
        o.status not in {"not_verified", "not_configured"} for o in report.observations
    )
    ci_text = _ci_summary(observations["ci"])
    prs_text = _prs_summary(observations["prs"].facts)
    evidence_line = _evidence_summary(report)
    problems = [LABELS[o.dimension] for o in report.observations if o.status == "error"]
    return "\n".join(
        [
            f"*{safe(report.project)} — {conclusion}, {version}*",
            "",
            f"• *Verifica:* {safe(report.observed_at)}.",
            (
                f"• *Copertura:* {reached}/11 ambiti con fonti raggiunte; "
                "gli altri restano non verificati."
            ),
            f"• *Test:* {ci_text}.",
            f"• *Modifiche:* {prs_text}.",
            *(["• *Problemi:* " + ", ".join(problems) + "."] if problems else []),
            evidence_line,
            "",
            (
                "*Da fare per te:* nulla ora; "
                "il responsabile verifica i punti ancora aperti."
            ),
        ]
    )


def _health_conclusion(health: Observation) -> str:
    status = health.facts.get("service_status")
    if health.status == "error":
        return "problema di salute rilevato"
    return "servizio sano" if status in {"healthy", "ok"} else "salute da verificare"


def _ci_summary(ci: Observation) -> str:
    state = ci.facts.get("state")
    if state == "success":
        result = f"{ci.facts['checks']} controlli verdi sul codice principale"
    elif state in {"failure", "error"}:
        result = "controlli falliti sul codice principale"
    elif state:
        result = "controlli in attesa sul codice principale"
    else:
        result = "non verificati"
    if ci.facts.get("remotes_aligned") is False:
        result += "; rami principali non allineati"
    return result


def _prs_summary(prs: dict[str, object]) -> str:
    if "github_open" not in prs:
        return "conteggio non verificato"
    prefix = "" if prs.get("github_complete") else "almeno "
    return (
        f"{prefix}{prs['github_open']} aperte su GitHub; "
        "confronto fra servizi da verificare"
    )


def _evidence_summary(report: Report) -> str:
    stale = sum(
        o.facts.get("freshness") in {"stale", "future", "unknown"}
        for o in report.observations
        if "freshness" in o.facts
    )
    if stale:
        return f"• *Fonti:* {stale} fonti con data scaduta o non verificabile."
    return "• *Limite:* codice unito, versione online e prova funzionale sono distinti."


def facts_text(observation: Observation) -> str:
    f = observation.facts
    renderers = (
        ("freshness" in f, _freshness_text),
        (f.get("reason") == "manual_evidence_required", _manual_evidence_text),
        ("tracker_state" in f, _tracker_text),
        (observation.dimension == "health", _health_text),
        (observation.dimension == "ci" and "state" in f, _ci_text),
        (observation.dimension == "prs" and "github_open" in f, _prs_detail_text),
        ("registered" in f, _worktree_text),
        ("github_open" in f, _issues_text),
    )
    for matches, renderer in renderers:
        if matches:
            return renderer(f)
    return STATES[observation.status] + "."


def _manual_evidence_text(_facts: dict[str, object]) -> str:
    return "punto originale conservato; consegna attuale da verificare."


def _freshness_text(facts: dict[str, object]) -> str:
    states = {
        "fresh": "recente",
        "stale": "scaduta",
        "future": "data futura",
        "unknown": "data non verificata",
    }
    freshness = states.get(str(facts["freshness"]), "non verificata")
    stamp = safe(facts.get("source_timestamp") or "non verificata")
    coverage = safe(facts.get("coverage", "non verificata"))
    return f"fonte {freshness}, evidenza del {stamp}; copertura {coverage}."


def _tracker_text(facts: dict[str, object]) -> str:
    state = safe(facts["tracker_state"])
    return (
        f"richiesta {facts['number']}: stato sul servizio {state}; "
        "consegna e prova funzionale non verificate."
    )


def _health_text(facts: dict[str, object]) -> str:
    status = safe(facts.get("service_status", "non verificato"))
    version = safe(facts.get("version") or "non verificata")
    return f"{status}; versione {version}."


def _ci_text(facts: dict[str, object]) -> str:
    aligned = "sì" if facts["remotes_aligned"] else "no"
    return (
        f"esito {safe(facts['state'])}, controlli {facts['checks']}, "
        f"rami principali allineati: {aligned}."
    )


def _prs_detail_text(facts: dict[str, object]) -> str:
    return (
        f"GitHub: {facts['github_open']}; "
        f"Forgejo: almeno {facts['forgejo_open_lower_bound']}; "
        "riconciliazione non verificata."
    )


def _worktree_text(facts: dict[str, object]) -> str:
    return (
        f"{facts['registered']} cartelle registrate, "
        f"{facts['local_branches']} rami locali; "
        "nessuna sicurezza di rimozione dedotta."
    )


def _issues_text(facts: dict[str, object]) -> str:
    complete = "sì" if facts["github_complete"] else "no"
    return f"{facts['github_open']} richieste rilevate; copertura completa: {complete}."


def detail(report: Report, identifier: str) -> str:
    found = next(
        (o for o in [*report.observations, *report.points] if o.id == identifier), None
    )
    if found is None:
        raise ValueError("Punto non presente nel controllo.")
    title = safe(found.facts.get("title") or LABELS[found.dimension])
    return "\n".join(
        [
            f"*{safe(report.project)} — {title}*",
            "",
            f"• *Richiesta:* verificare {title.lower()}.",
            f"• *Stato:* {STATES[found.status]}; {facts_text(found)}",
            f"• *Fonte:* {safe(found.source)} — {safe(found.observed_at)}.",
            f"• *Prossimo passo:* {safe(found.next_step)}",
            f"• *Responsabile:* {safe(found.owner)}.",
            "",
            (
                "*Da fare per te:* nulla ora; "
                "eventuali decisioni richiedono una proposta verificata."
            ),
        ]
    )
