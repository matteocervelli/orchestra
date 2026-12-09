# Parent restore — approved dry-run implementation contract

## Implementation authorization and requirements

Parent adjudication accepts revised draft SHA256
358b0a6ff97b2695944944aeabe2dc9d8f4a89e02b694087750c1242fd5ef1a9.
This approval supersedes draft-status language below; section10 is normative.
Base: 2381177a7e6051f9731a0894c7f8e425593b3560, local origin/auto/integration.
Dedicated branch feature/parent-restore-dry-run-20261027.
No runtime registration, provider invocation, install, merge or deployment.

- REQ-01: Strict bounded registry decoding and direct-record revalidation, duplicate
  detection, deterministic safe errors; no echoed unknown fields or values.
  Every accepted string must encode as strict UTF-8, including after JSON escape
  decoding. Reject lone surrogate code points with a structured INVALID_FIELD;
  do not let digest/renderer fail later with UnicodeEncodeError. Apply equally
  to direct records and observational strings.
- REQ-02: Explicit selection and parent-only planning; unselected and unchanged
  records yield no action; unknown/child roles never authorize opening.
- REQ-03: Validate exact observational structures and PlanningContext. Stale,
  partial, missing or mismatched clockdomain evidence cannot yield action intent.
- REQ-04: Complete identity matching for attach; collision/reuse/ambiguity fail
  closed. Historical expected identity is not current presence after reboot.
  Cross-fact consistency: a current physical pane endpoint may be claimed by
  only one SessionFacts record. Its key is (host_id, boot_id, server identity
  including socket/device/inode/pid/start_ticks, pane_id), excluding declared
  parent/provider/session, window_id and parent process identity. Two distinct
  facts claiming this endpoint are INVALID_OBSERVATION for the whole batch,
  even if one entry is not selected. Do not choose the first or emit two attach
  intents. Duplicate bindings within one fact retain the existing CONFLICT rule.
- REQ-05: Verified absence may yield typed OPEN only for goal none. Other goals
  remain guarded; every output has goal_action/input_action none and no execution.
- REQ-06: Pure deterministic JSON renderer/digests, zero filesystem/process/network/
  environment/clock side effects, immutable records, no CLI or arbitrary commands.
- REQ-07: Synthetic RED/GREEN tests mapped to section7/10, existing repository
  boundary tests preserved; focused Ruff/strict mypy and codebase maps updated.

## File Manifest

- src/orchestra/parent_restore.py
- src/orchestra/parent_restore_contracts.py
- tests/unit/test_parent_restore.py
- tests/unit/test_parent_restore_purity.py
- docs/specs/2026-10-27-parent-restore-dry-run.md
- docs/codebase/INDEX.md
- docs/codebase/architecture.md
- docs/codebase/test.md

Only these paths. If size/complexity requires splitting, report the necessary
responsibility boundary before amending manifest; do not silently add modules.
Parent-approved split: the contracts module owns frozen records/enums,
wire decoding and direct-record validation; the planner module owns planning
policy, canonical digest/rendering and explicit public type re-exports. Contract
module must not import the planner. Both remain pure stdlib. This replaces the
single-module implementation choice and six-path list in the historical design
below; the eight-path manifest here is authoritative. The separate purity test
file owns no-I/O/import guards, canonical renderer/digest and forged-output
rejection; parser/policy tests remain in the original test file. No shared
fixture module or new dependency is required.
No dependency/lock/launcher changes. Reuse existing Python3.12 environment
without sync/install. Parent review and separately documented second review
required before ship; same-family review cannot masquerade as opposite-family.
This pure component alone does not meet the final operational restore requirement.


Data: 2026-10-27. Stato: APPROVED by parent for isolated implementation under Matteo's approved incident plan; no live apply.
Skill applicata: design, template architecture/data summary e patterns.
Destinatario: parent Orchestra; Matteo adjudica scope e azioni operative.

## 1. Fonte, evidenza e perimetro

Fonte di scope: `homelab-incident-parent-plan-20261026.md`, punto 6, con
istruzione parent del 27 ottobre: restore opt-in dei soli parent, prima dry-run,
nessun figlio, replay di task o resume automatico di goal.
`tmux-sessions-restore-20261026.md` è un elenco manuale storico di comandi,
provider/session ID e cwd abbreviati. Non dimostra identità runtime attuale,
ruolo parent, directory assoluta, disponibilità provider o stato goal attuale.
Non è un registro validato e non viene importato o convertito automaticamente.
Questa bozza non riproduce gli ID reali dell'elenco.

In scope:

- decodifica stretta di un registro minimo fornito esplicitamente dal chiamante;
- validazione offline e pianificazione deterministica usando soli dati in input;
- confronto di fatti osservativi già acquisiti da un adapter distinto e fidato;
- output JSON di motivi, conflitti e intent tipizzati, sempre dry-run.

Fuori scope: processi/tmux/provider, filesystem/proc/env, discovery automatica di
registri, lettura di config/auth/history/raw sessions, prompt/transcript, startup,
riavvii, chiusure, invio input, task replay, goal resume e applicazione del piano.
Non viene introdotto un executor, un timer, uno scheduler o un nuovo state store.
Lo snapshot I1b resta congelato e non viene modificato da questo design.

## 2. Architettura e ownership

Scelta: un modulo stdlib puro, dataclass frozen ed enum; dati espliciti in ingresso,
nessun adapter concreto in questa fase. Un solo modulo è sufficiente: niente
framework, interfacce astratte generiche o dependency injection container.

```text
byte del registro + selezione esplicita + fatti osservativi + PlanningContext
                  ↓
        decode_registry → plan_restore → JSON data dry-run
                  ↑
      futuro adapter osservativo, progettato e autorizzato separatamente
```

Il core non importa launcher, child lifecycle, tmux, SDK provider, os/subprocess,
client di rete o persistenza. Può usare json, dataclasses, enum, hashlib e
PurePosixPath per controlli lessicali. Nessun Path.resolve/exists/stat/open o clock
implicito. Il renderer restituisce dati/stringhe; il chiamante decide dove mostrarli.

Nexus resta owner di orchestrazione, admission, deduplica e futuro dispatch.
Atrium resta owner dello stato applicativo durevole e dei riferimenti autorevoli.
Il registro esterno è una dichiarazione di intenti dell'operatore, non prova di
liveness/ownership né seconda autorità dei goal. Snapshot e piano sono derivati;
il planner non li salva, non li aggiorna e non crea lock/claim persistenti.

Alternative scartate: script che ricostruisce comandi dal Markdown; tmux-resurrect;
executor incorporato; database locale; matching per nome finestra o solo PID;
normalizzazione automatica di alias provider/cwd/opaque ID. Aumentano autorità o
trasformano una nota storica in prova non disponibile.

## 3. Registro v1 minimo

Wire JSON UTF-8, oggetto con sole chiavi `version` ed `entries`:

```json
{
  "version": 1,
  "entries": [
    {
      "parent_id": "parent-demo",
      "role": "parent",
      "provider": "codex",
      "session_id": "synthetic-opaque-session",
      "cwd": "/synthetic/project",
      "desired_state": "interactive"
    }
  ]
}
```

Ogni entry contiene esattamente questi sei campi; nessun default implicito.
`parent_id` è una chiave logica dichiarata, non prova del ruolo gerarchico.
Il valore role `child` è rappresentabile per diagnosticare un record escluso;
se selezionato viene rifiutato anche con opt-in esplicito.

| Campo | Regola |
| --- | --- |
| version | Intero esatto 1; bool/float/stringa non ammessi. |
| parent_id | ASCII `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`; univoco nel registro. |
| role | Esattamente `parent` o `child`; non inferito da nome/provider/cwd. |
| provider | Catalogo locale `claude`, `codex`, `pi`; non certifica capacità resume. |
| session_id | Opaque string 1..256 caratteri, senza controlli C0/DEL né whitespace ai bordi. Confronto esatto, nessun lowercase/strip/parse UUID; caratteri shell restano dati. |
| cwd | Stringa 1..4096, POSIX assoluta e lessicalmente canonica: niente NUL/controlli, `.`/`..`, segmenti vuoti o slash finale, salvo `/`. Nessuna risoluzione implicita di symlink. |
| desired_state | Esattamente `interactive` o `unchanged`; non contiene comandi. |

Vincoli batch: massimo 64 KiB di input e 128 entry; chiavi JSON duplicate,
campi sconosciuti, UTF-8 invalido, NaN/Infinity, versioni ignote, oggetti troppo
annidati/malformati sono errori. Profondità massima ammessa 4; RecursionError
viene convertito in errore di input. Nessuna migrazione silenziosa.

Duplicati di `parent_id` o della coppia esatta `(provider, session_id)` invalidano
l'intero registro, anche con label/cwd diversi o record non selezionati. Due
provider diversi costituiscono namespace diversi per lo stesso opaque ID.
Campi quali command/argv/env/prompt/transcript/auth/raw_session vengono rifiutati
come qualsiasi campo sconosciuto; non vengono ignorati o riportati nel messaggio.

Le cwd abbreviate della nota manuale non soddisfano il contratto. La conversione
in registro richiede futura ricognizione autorizzata e revisione umana delle entry;
questa fase non la esegue e non inventa path o ID.

## 4. Fatti osservativi: confine e prove necessarie

Un componente puro può verificare struttura e coerenza di fatti forniti, non
certificare che descrivano la macchina. Serve un futuro adapter osservativo,
read-only e separatamente verificato. Un JSON che dichiara `verified=true` non è
una root of trust: il chiamante deve acquisire i fatti dagli owner/adapter fidati.
In questa fase l'adapter non viene implementato né simulato su runtime reale.

Input interno `ObservationBundle`, solo dataclass congelate, non un secondo
formato di registro da persistere. Contiene scope host/server, istante monotonic
osservato, inventario completo/parziale, e fatti per `(provider, session_id)`:

- riferimento parent e ruolo verificato dall'owner, o esplicitamente `unknown`;
- esistenza dell'esatta sessione provider: `present`, `absent`, `unknown`;
- goal: `none`, `paused`, `running`, `unknown`, dall'autorità pertinente;
- prova cwd: path richiesto/canonico, directory esistente, device/inode osservati;
- binding runtime atteso dall'owner e binding osservati, oppure assenza verificata;
- eventuale conflitto/ambiguità rilevato: non viene risolto scegliendo il primo.

Un binding runtime necessario per attach comprende:

```text
host_id + boot_id
server = (socket assoluto, socket device/inode, PID server, start_ticks server)
target = (window_id, pane_id, PID processo parent, start_ticks processo)
owner_ref parent + provider + session_id + cwd canonica
```

Le start_ticks sono stringhe ASCII decimali; PID interi >0, mai bool. Gli ID
window/pane sono riferimenti immutabili, non indici o nomi. Ogni binding deve
contenere tutti i campi: dati mancanti non vengono sostituiti con PID correnti,
nome socket di default o nome finestra. Il provider/session ID deriva da un
mapping osservativo verificato, non da titolo, cmdline parziale o log chat.

| Verificabile offline dal core | Richiede futuro adapter osservativo/owner |
| --- | --- |
| Schema, enum, limiti, duplicati, selezione e role dichiarato. | Ruolo parent reale; relazione root/child e legame all'owner. |
| Cwd assoluta/canonica lessicalmente; uguaglianza coi fatti. | Esistenza, tipo directory, risoluzione canonicale e device/inode. |
| Confronto completo di binding atteso/osservato e loro scope. | PID vivi + start_ticks, boot identity, identità processo server e socket, relazione window/pane/parent/provider session. |
| Verifica che snapshot sia completo e fresco secondo dati forniti. | Completezza effettiva dell'inventario e assenza di duplicati anche fuori dalla finestra dal nome atteso. |
| Conservazione letterale del goal state; mai emissione resume. | Stato goal autorevole; relazione sessione provider ↔ goal. Nessun parsing di transcript. |

Freschezza: budget massimo 10 secondi nel clockdomain esplicito di
PlanningContext(host_id, boot_id, now_ns), iniettato dal chiamante fidato.
Bundle con host/boot diversi, observed_ns nel futuro, età >10s o inventario
parziale → Decision.UNVERIFIED con Reason definito al §10, nessun avvio proposto. Questo budget
è filtro del piano, non autorizzazione all'esecuzione: un futuro executor Nexus
dovrà riacquisire prove e deduplica immediatamente prima di agire.

La cwd deve avere prova directory positiva e path canonico uguale alla cwd nel
registro. Un symlink che porta altrove o directory non verificabile causa rifiuto;
non si corregge il registro implicitamente. Device/inode bindano solo questo
snapshot e andrebbero ricontrollati nell'eventuale fase operativa distinta.

Lo stesso nome visibile non partecipa mai al matching. Un binding CORRENTE che
reclama il parent/target ma differisce dall'atteso per server, PID/start_ticks,
provider/session ID, cwd o ownership è CONFLICT, non assenza. Il binding atteso
può invece essere storico di un boot precedente: da solo non è osservazione di
presenza né conflitto. Inventario completo del boot corrente con zero binding
consente il ramo OPEN se valgono tutte le altre precondizioni (§10). Solo il nome
non prova il legame: UNVERIFIED. PID riusato/server ricreato non diventano match.

## 5. Selezione, decisioni e goal

`selected_parent_ids` è input esplicito dell'invocazione, default tuple vuota:
nessuna selezione implicita di tutte le entry. ID sconosciuti o ripetuti nella
selezione invalidano la richiesta; nessun sottoinsieme viene eseguito comunque.
Registro invalido → errore batch e zero intent. Registro valido → un esito per
entry, in ordine deterministico per parent_id.

Precedenza unica e nomi enum normativi: §10. Le decisioni possibili sono
NO_ACTION, REJECTED_CHILD, UNVERIFIED, REJECTED_CWD, CONFLICT,
BLOCKED_GOAL_GUARD, ATTACH_INTERACTIVE, OPEN_PARENT_CONVERSATION.
La prova parent dell'owner è necessaria per ogni parent selezionato interactive;
la sola dichiarazione produce UNVERIFIED / ROLE_UNVERIFIED.
Nessuna presenza corrente viene riclassificata come assenza per ottenere OPEN.

Un parent vivo esattamente verificato può ricevere un intent di attach anche con
goal paused/unknown: attach è soltanto una proposta di vista interattiva, non
provider start, input, risposta a domande o ripresa goal. Nel piano goal paused
resta paused; unknown resta unknown; running non diventa autorizzazione a replay.
Ogni intent impone `goal_action=none`, `input_action=none` e nessun resume goal.
Non si risponde automaticamente a “Resume paused goal?” né a prompt analoghi.

Scelta conservativa esplicita: questa prima fase non propone l'apertura di un
parent assente se il goal non è attestato none. Ripristinare una conversazione
paused senza riprendere il goal potrebbe essere possibile, ma richiede prova del
comportamento del provider; non la si presume dalla nota “goal ripreso” storica.
Il parent può adjudicare un'estensione futura, non è una scelta lasciata al coder.

## 6. Contratti interni e output

API proposta, senza entrypoint CLI in questa prima implementazione:

```python
def decode_registry(raw: bytes) -> Registry | ValidationFailure: ...
def plan_restore(
    registry: Registry,
    selected_parent_ids: tuple[str, ...],
    observations: ObservationBundle | None,
    context: PlanningContext,
) -> DryRunPlan | ValidationFailure: ...
def plan_to_json(plan: DryRunPlan) -> str: ...
```

`Registry`, entry, ObservationBundle e piano usano record frozen/tuple, nessun
mutable default. Il planner rivalida invarianti dei record in ingresso anche
quando costruiti direttamente, senza aggirare decode_registry.

Output minimo:

- version=1, mode=dry_run, execution_authorized=false, context=PlanningContext;
- registry_digest e observation_digest (oppure null se assenti), calcolati da
  JSON canonico stdlib dei soli dati di contratto;
- per entry: parent_id, selected, decision, reasons ordinati e intent o null;
- un intent ATTACH_INTERACTIVE contiene solo provider/session ID e binding esatto;
  OPEN_PARENT_CONVERSATION contiene solo provider/session ID e cwd verificata;
- goal_state osservato oppure unknown, goal_action=none, input_action=none;
- required_operational_gates fissi, mai convertiti in bool di auto-approvazione.

Niente command, argv, shell, flag provider, template eseguibile o env nel piano.
Nessun identificatore/flag CLI viene inventato da analogie tra provider. Le parole
ATTACH/OPEN sono enum di dominio, non nomi di subcommand supportati. Anche un intent
completo ha execution_authorized=false: il piano non è un job e non può diventare
un executor aggiungendo un'opzione --apply.

Idempotenza garantita qui: stessi input espliciti e PlanningContext → stessi esiti e JSON;
nessuna mutazione. Non è promessa di exactly-once nel runtime. La futura deduplica
atomica di `(provider, session_id)` resta Nexus, con record durevoli Atrium; non
si aggiungono lock o singleton locali al planner.

Errori strutturati: ValidationFailure/ValidationIssue e unico enum Reason
normativi al §10; nessun echo del valore o input grezzo. I rifiuti di pianificazione
sono PlanItem con Decision e Reason, non eccezioni o ValidationFailure del batch.
Nessuna logica di retry o rete.

## 7. Matrice di test sintetica

| Caso | Risultato richiesto |
| --- | --- |
| Registro minimo valido, byte/entry ai limiti. | Decode frozen e roundtrip deterministico. |
| Chiavi duplicate, extra command/env/prompt/auth/raw_session, versione bool/float, JSON profondo, UTF-8 invalido. | Rifiuto batch, nessun valore sensibile ripetuto negli errori. |
| Due label diverse con stesso provider+session ID. | DUPLICATE_SESSION anche se una non è selezionata. |
| Parent selezionato vivo, identità esatta e cwd provata. | ATTACH_INTERACTIVE; zero OPEN, zero nuovi processi. |
| Stesso nome/riferimento ma server, PID start o session ID differente; PID riusato; server sostituito. | CONFLICT/UNVERIFIED se esiste solo il nome; mai OPEN. |
| Due runtime binding che reclamano la stessa sessione. | CONFLICT, nessuna scelta del primo/ultimo. |
| Bundle stale (>10s), futuro, clockdomain diverso dal PlanningContext o parziale. | UNVERIFIED con Reason specifico, nessun avvio proposto. |
| Atteso storico bootA, bundle completo/context bootB, zero binding correnti, parent/sessione/cwd provati e goal none. | OPEN_PARENT_CONVERSATION tipizzato, mai attach al binding storico. |
| Atteso storico bootA ma uno o più binding correnti bootB, anche con stesso nome/session ID. | CONFLICT; non usare lo storico per dichiarare assenza. |
| Cwd relativa, traversal o symlink/canonical mismatch; directory priva di prova. | INVALID_FIELD oppure REJECTED_CWD. |
| Goal paused/unknown con parent vivo verificato. | Solo attach senza input; goal invariato, nessun resume. |
| Goal paused/unknown/running con parent assente. | BLOCKED_GOAL_GUARD, nessun OPEN. |
| Goal none, parent assente verificato, sessione esistente. | OPEN tipizzato non eseguibile; nessuna CLI inventata. |
| Child selezionato anche opt-in. | REJECTED_CHILD, nessun intent. |
| Entry non selezionata o unchanged; selezione vuota. | NO_ACTION, nessun effetto. |
| ID selezione ignoto/duplicato; record frozen costruiti invalidi. | Rifiuto richiesta e zero intent. |
| Opaque ID con caratteri shell o spazi interni. | Conservato come dato JSON; non interpolato in comandi. |
| Tutte le API con filesystem/process/network/clock/env intercettati dopo import. | Nessuna chiamata; nessun uso di provider/tmux o runtime vero. |

Solo ID/path/socket/PID sintetici nelle fixture del repo; non copiare la nota
manuale o un registro reale. Non servono subprocess fixture neppure bounded per
questo modulo puro. Import e invocazioni devono essere privi di side effect.

## 8. Manifest proposto e handoff

Repository proprietario: Orchestra source, stdlib Python3.12. Implementazione
solo dopo adjudication parent/Matteo e spec approvata. Nuovo worktree sotto
`<repo>/.worktrees/parent-restore-dry-run-20261027`, nuovo branch dedicato e base
`origin/auto/integration` verificata in quel momento; non riusare né modificare
il worktree/snapshot I1b. Non importare launcher o consumer live come scorciatoia.

Manifest esatto proposto per quella successiva implementazione:

1. src/orchestra/parent_restore.py — decode/record/plan/renderer puri.
2. tests/unit/test_parent_restore.py — matrice sintetica e guard side effect.
3. docs/specs/2026-10-27-parent-restore-dry-run.md — contratto approvato dal parent.
4. docs/codebase/INDEX.md — responsabilità modulo.
5. docs/codebase/architecture.md — dipendenze e confine adapter.
6. docs/codebase/test.md — verifica pura e gate non coperti.

Nessun registro reale, CLI/provider adapter, configurazione, lock/dependency,
launcher, servizio, timer o installazione nel manifest. TDD: parser/duplicati,
poi decisioni/matching/goal, poi guard purezza e renderer; test mirati, Ruff e
strict mypy nell'env esistente senza sync/install. Review e successivo apply
restano fasi distinte: questo documento non li avvia.

## 9. Gate runtime NON VERIFICATI e tradeoff da adjudicare

1. Mapping read-only dei provider a opaque session ID e prova del ruolo root:
   API/CLI supportate, versioni e capacità da verificare con documentazione primaria.
   Non si leggono raw sessions/config/auth per compensare un'interfaccia assente.
2. Adapter di cwd, processo e server/socket/window/pane: identità completa,
   inventario sufficiente, osservazioni fresche e provenance dagli owner.
3. Eventuale mapping di ATTACH/OPEN a operazioni concrete e assenza di resume
   implicito del goal/input. Nessuna flag è già approvata o presunta esistente.
4. Deduplica/claim e admission Nexus, persistenza Atrium, nuova acquisizione prove
   prima di qualsiasi azione futura; il digest del dry-run non autorizza apply.
5. Elenco concreto parent selezionati e consenso operativo separato di Matteo,
   con comandi/target/impatto/ritorno valutabili in quella fase.

Tradeoff scelti: sicurezza e diagnosi prevalgono sul restore automatico quando
mancano fatti. Nessun attach per nome; nessuna nuova chat sostitutiva; nessuna
apertura del parent assente con goal paused/unknown/running. La nota manuale resta
solo fonte di candidati da verificare, non prova. Questo limita i casi pianificabili
oggi, senza creare un esecutore o un'autorità parallela.

Decisioni del componente puro complete nella bozza; nessuna scelta tecnica è
rimandata al coder. Restano da approvare il contratto e, in fasi separate, da
verificare gli adapter/gate sopra. Nessun task/provider/goal è stato ripristinato.

### Confine provvisorio del gate restore

Il blocco dell'apertura per goal paused/unknown è un gate di prova dell'adapter
futuro, NON l'esito finale accettabile dell'incidente né rinuncia al restore.
Il requisito totale resta ripristinare davvero i parent scelti opt-in preservando
la pausa. Deliverable futuri espliciti: adapter osservativi verificati; mapping
provider di apertura/attach senza resume goal né input automatico; integrazione
Nexus/Atrium con deduplica; test isolati restore effettivo e preservazione pause;
consenso operativo sull'elenco concreto e apply separato. Sono fuori da questa
implementazione pura e dovranno avere contratto/adjudication propri.

## 10. Contratto normativo corretto dopo adjudication parent

Questa sezione prevale su descrizioni riassuntive; nessun adapter viene aggiunto.
Notazione: record = dataclass frozen, campi tutti obbligatori, tuple immutabili;
`|None` è l'unica nullability, nessun default implicito. Provider/role/desired_state
sono gli enum del §3; RoleProof=parent|child|unknown, SessionState=present|absent|unknown,
GoalState=none|paused|running|unknown. I fatti sono assunzioni fidate dal chiamante:
la validazione del core non certifica provenance o verità della macchina.

```text
RegistryEntry(parent_id:str, role:DeclaredRole, provider:Provider,
              session_id:str, cwd:str, desired_state:DesiredState)
Registry(version:int, entries:tuple[RegistryEntry,...])
PlanningContext(host_id:str, boot_id:str, now_ns:int)
ServerIdentity(socket:str, device:int, inode:int, pid:int, start_ticks:str)
RuntimeBinding(host_id:str, boot_id:str, server:ServerIdentity, window_id:str,
               pane_id:str, pid:int, start_ticks:str, parent_id:str,
               provider:Provider, session_id:str, cwd:str)
CwdProof(requested:str, canonical:str|None, is_directory:bool|None,
         device:int|None, inode:int|None)
SessionFacts(parent_id:str, provider:Provider, session_id:str, role:RoleProof,
             session_state:SessionState, goal_state:GoalState, cwd:CwdProof|None,
             expected:RuntimeBinding|None, current:tuple[RuntimeBinding,...])
ObservationBundle(host_id:str, boot_id:str, observed_ns:int, complete:bool,
                  facts:tuple[SessionFacts,...])
ValidationIssue(reason:Reason, locator:str)
ValidationFailure(errors:tuple[ValidationIssue,...])
AttachIntent(provider:Provider, session_id:str, binding:RuntimeBinding)
OpenIntent(provider:Provider, session_id:str, cwd:str)
PlanItem(parent_id:str, selected:bool, decision:Decision, reasons:tuple[Reason,...],
         intent:AttachIntent|OpenIntent|None, goal_state:GoalState,
         goal_action:Literal[none], input_action:Literal[none])
DryRunPlan(version:Literal[1], mode:Literal[dry_run], execution_authorized:Literal[False],
           context:PlanningContext, registry_digest:str, observation_digest:str|None,
           items:tuple[PlanItem,...], required_operational_gates:tuple[str,...])
```

Vincoli esatti aggiuntivi:
- Tutti gli int sono type int, mai bool; PID/inode >0, device/now_ns/observed_ns >=0.
- host_id/boot_id: opaque 1..256 senza controlli o whitespace ai bordi; start_ticks:
  ASCII `[0-9]+`; window_id `@[0-9]+`, pane_id `%[0-9]+`; path come cwd del §3.
- Bundle.facts 0..128, chiave (provider,session_id) unica e presente nel registro;
  parent_id nei facts è confrontato, non corretto. Somma di len(current) <=128.
- current contiene solo binding del host/boot del Bundle che reclamano parent_id
  della fact O la sua coppia provider/session_id; altrimenti INVALID_OBSERVATION.
- expected è ricevuta storica, non presenza: host uguale al context, boot anche
  precedente. Differenze fra expected e record/facts sono conflitti da confrontare,
  non valori da normalizzare. Nessun expected implica mai assenza da solo.
- CwdProof True richiede canonical/device/inode non-null e validi; False/None richiede
  tutti e tre null. Forma incoerente → INVALID_OBSERVATION; prova assente/negativa,
  requested != entry.cwd o canonical != entry.cwd → REJECTED_CWD.
- Bundle.complete=True dichiara copertura di TUTTE le sessioni richieste su tutti
  i server dello scope host/boot; non significa solo finestre col nome atteso.
- clockdomain fidato = (context.host_id,context.boot_id); Bundle deve uguagliarlo.
  observed_ns <= now_ns e now_ns-observed_ns <=10_000_000_000. Nessun clock letto.

Enum Decision unico: NO_ACTION, REJECTED_CHILD, UNVERIFIED, REJECTED_CWD,
CONFLICT, BLOCKED_GOAL_GUARD, ATTACH_INTERACTIVE, OPEN_PARENT_CONVERSATION.
Enum Reason unico (comprende anche errori batch): INVALID_JSON, UNSUPPORTED_VERSION,
UNKNOWN_FIELD, INVALID_FIELD, DUPLICATE_PARENT, DUPLICATE_SESSION, INVALID_SELECTION,
INVALID_CONTEXT, INVALID_OBSERVATION, NOT_SELECTED, UNCHANGED, CHILD_SELECTED,
SNAPSHOT_MISSING, CLOCK_DOMAIN_MISMATCH, SNAPSHOT_FUTURE, SNAPSHOT_STALE,
INVENTORY_PARTIAL, FACTS_MISSING, ROLE_UNVERIFIED, ROLE_CHILD, CWD_UNVERIFIED,
IDENTITY_CONFLICT, SESSION_UNVERIFIED, SESSION_ABSENT, EXPECTED_BINDING_MISSING,
GOAL_GUARD, EXACT_LIVE_MATCH, VERIFIED_ABSENCE.

Prima rivalidare strutture/context/selezione: failure batch e zero intent per input
malformati; errori deduplicati, ordinati (locator,reason.value), primi128, tuple non
vuota. Locator solo $ o nomi/indici di schema noti, mai valori/chiavi extra grezze.
Poi per entry, PRIMA regola applicabile; un solo Reason per PlanItem:
1. Non selezionata → NO_ACTION/NOT_SELECTED; child selezionato → REJECTED_CHILD/CHILD_SELECTED;
   parent unchanged → NO_ACTION/UNCHANGED. Il goal è preservato dai facts o unknown.
2. Bundle assente → UNVERIFIED/SNAPSHOT_MISSING; clockdomain diverso, futuro, stale,
   incomplete → UNVERIFIED con rispettivo Reason (questo ordine).
3. Facts mancanti → UNVERIFIED/FACTS_MISSING; ruolo unknown → UNVERIFIED/ROLE_UNVERIFIED;
   ruolo child → REJECTED_CHILD/ROLE_CHILD. Cwd non provata → REJECTED_CWD/CWD_UNVERIFIED.
4. facts.parent_id diverso; expected con host/parent/provider/session/cwd diversi
   da context/entry; len(current)>1 → CONFLICT/IDENTITY_CONFLICT.
5. session_state unknown/absent → UNVERIFIED/SESSION_UNVERIFIED o SESSION_ABSENT.
6. len(current)==1: expected None → UNVERIFIED/EXPECTED_BINDING_MISSING; altrimenti
   richiedere current[0]==expected su OGNI campo e stessi parent/provider/session/cwd
   della entry; mismatch → CONFLICT/IDENTITY_CONFLICT, mai ramo absent.
   Match → ATTACH_INTERACTIVE/EXACT_LIVE_MATCH + AttachIntent, nessun input/provider.
7. len(current)==0 con prove precedenti valide: expected del vecchio boot non è
   conflitto. goal !=none → BLOCKED_GOAL_GUARD/GOAL_GUARD; goal none →
   OPEN_PARENT_CONVERSATION/VERIFIED_ABSENCE + OpenIntent non eseguibile.

Solo ATTACH/OPEN hanno intent non-null; altri intent null. items ordinati parent_id;
reasons singleton. Gate fissi nell'ordine: observational_adapter, provider_mapping,
nexus_admission, atrium_durability, fresh_recheck, operator_apply_consent.
Digest SHA256 su dataclass→oggetti/tuple→array/enum→value, JSON sort_keys=True,
ensure_ascii=False, separators=(',',':'), allow_nan=False; digest registry/bundle,
nessuna normalizzazione delle tuple. observation_digest null solo se Bundle None.
Test aggiuntivi obbligatori: clockdomain mismatch anche con timestamp compatibile;
bootA expected + bootB completo/current vuoto → OPEN(goal none); stesso caso con
binding corrente differente → CONFLICT; mismatch same-boot → CONFLICT; ordine e
forma esatta ValidationFailure/Decision/Reason e rifiuto record incoerenti diretti.
