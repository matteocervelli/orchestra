# Parent restore observation acquisition — approved SOURCE/test specification

Scope source: parent SOURCE/test GO and accepted design b800779724140b28bad2313f6528f6fe536e10ee1092852b9acfa5e059052d1a, follow-up design review PASS. Dependency overlay: eight-file freeze5eccdff7ff9da3310f5f02b64a9ab47b2bfa4ff9ab91df3420458f959611a292. Current purity content reviewed PASS16; previous delta origin UNKNOWN; full planner review PENDING. No runtime, bootstrap, production, install, network, commit or push authorized.

## Scelta e fonti

Serve un acquisitore finito, chiamato esplicitamente dal chiamante fidato:
**owner/host snapshot → letture Codex correlate → revalidation → SessionFacts
e ObservationBundle → plan_restore reale**. Nessun nuovo store, daemon, servizio
di discovery o framework. Registro e planner restano quelli esistenti.

Il consumer frozen già implementa la semantica richiesta: goal null esplicito
bound→absent, proprietà mancante/errori→unknown, paused→paused, active→running
(`homelab_codex_observation_probe_20261027.py:213`). Non serve un ulteriore
convertitore isolato. Il suo read/enroll invece impone R/G, owned_root e /work
(:181–211): queste condizioni non sono enrollment operativo generalizzabile.
Una versione repo-native dovrà riusare le primitive/semantiche provate, adattando
quel confine esplicitamente; il prodotto non importerà file assoluti da scratch.

I contratti esistenti espongono già RegistryEntry, PlanningContext, CwdProof,
RuntimeBinding, SessionFacts e ObservationBundle
(`parent_restore_contracts.py:95–166`). Il planner verifica freschezza, completezza,
ruolo, cwd, sessione e binding prima del goal (`parent_restore.py:115–203`).
La validazione rileva collisioni fisiche cross-fact (:contracts 354–405).
security/process.py è un runner batch con stdin finito e fallback start_identity
a solo PID: non è un client RPC interattivo né prova di binding tmux. Non si
riusa quel fallback per restore e non si amplia il runner security per analogia.

Evidenza runtime disponibile: persistence A/B LIMIT per R read -32600→unknown;
G paused durabile/notLoaded pre-post e orderly restart PASS. Prova esclusivamente
su stato inventato privato, non su parent utente. L'addendum capability conserva
questa distinzione; non è un ObservationBundle importabile.

## REQ-01 — autorità e enrollment

Registry v1 rimane invariato: parent_id, role dichiarato, provider, session_id,
cwd, desired_state. Per Codex session_id deve essere esattamente thread.id
provider-local. Non rinominare o reinterpretare automaticamente registry storici,
non usare Thread.sessionId (identità condivisa dell'albero).

L'owner Nexus/Orchestra fornisce un enrollment esplicito in memoria con chiave
(parent_id, provider, thread.id), cwd attesa e ruolo provato; l'identità dell'owner
è quella del chiamante/autorizzazione di acquisizione, non un campo verified=true
deserializzato. Il record di expected RuntimeBinding storico resta una ricevuta
dell'owner, distinto da current osservato. Atrium resta l'autorità durevole:
non introdurre un file di enrollment parallelo per questo incremento.

Il registro dichiara intenzione, non prova ruolo/provider binding. Senza owner
attendibile role UNKNOWN. Child dichiarato o ancestry/subAgent espliciti non
diventano parent; assenza di tali campi, source exec, nickname e titolo non
provano root. Nessun matching per nome, cmdline parziale, trascrizioni o log.
La sorgente concreta dell'enrollment reale non è dimostrata dai file esaminati:
implementare il confine iniettato, non un produttore fittizio che dichiara fiducia.

## REQ-02 — snapshot fidato e scope

Un solo piccolo contratto di acquisizione owner/host, iniettato e testabile,
restituisce uno snapshot frozen con: PlanningContext corrente; observed_ns di
inizio; tuple enrollment; tuple CwdProof per le chiavi registry; expected/current
RuntimeBinding; scope completo delle chiavi registry e dei server inclusi;
complete bool. Questi dati sono temporanei in memoria, non un nuovo wire/store.
Tutti i campi di dominio riusano i tipi esistenti; gli unici campi aggiuntivi sono
scope e istante necessari a controllare la raccolta. Nessun bool autentica la
sorgente: solo l'istanza di acquisitore ammessa dal chiamante può produrre prove.

Forma interna precisa: `Enrollment(parent_id, provider, session_id, cwd, role)`;
`HostFact(enrollment, cwd:CwdProof|None, expected:RuntimeBinding|None,
current:tuple[RuntimeBinding,...])`; `HostSnapshot(context:PlanningContext,
observed_ns:int, covered_keys:tuple[tuple[Provider,str],...],
server_scope:tuple[ServerIdentity,...], complete:bool, facts:tuple[HostFact,...])`.
Tutti frozen, campi obbligatori, limiti e validazioni identici ai tipi riusati;
enrollment usa str/Provider/RoleProof già definiti. `snapshot_source.capture
(registry, deadline_ns)→HostSnapshot`; `clock()→PlanningContext` dalla stessa
autorità host/boot. Chiavi duplicate/extra o record incoerenti sono errore
strutturale globale, non vengono normalizzati.

| Fatto | Acquisizione/prova necessaria | Mancanza o race |
| --- | --- | --- |
| host_id, boot_id, monotonic_ns | Autorità host/clock comune a snapshot e PlanningContext; boot confrontato prima/dopo. Non ricavati da risposte Codex o env non fidato. | Bundle non utilizzabile/nessun OPEN. |
| cwd | Canonicalizzazione e directory positiva con device/inode da stat tramite sorgente host; richiesta e canonical devono eguagliare registry.cwd. Ricontrollo dopo RPC. | CwdProof negativa/unknown coerente, mai correzione silenziosa del registro. |
| current | Inventario completo nello scope host/boot di tutti i server pertinenti, socket path/device/inode, server PID/start_ticks, window_id/pane_id, parent PID/start_ticks e mapping owner/provider/thread.id/cwd. | Parziale→complete false; collisioni/mismatch conservati, mai scelta del primo. |
| expected | Ricevuta storica dell'owner sulla stessa identità parent/provider/thread.id/cwd. | None resta None; non si copia current per fabbricare l'atteso. |
| provider session | Read Codex riuscito sull'esatto thread.id corrente. | RPC error/not-found/omissione→UNKNOWN, mai ABSENT. |

Un PID senza start_ticks non è prova; notLoaded/idle Codex non rappresentano
assenza di un processo o di una pane. Zero current è un fatto negativo soltanto
con inventario completo di quello scope. Il codice non cerca nuove pane/socket
o processi fuori dallo scope ammesso per completare una prova mancante.

Snapshot prima e dopo devono coincidere per host/boot, enrollment, scope,
identità cwd, binding correnti/attesi e completezza. Differenze invalidano la
raccolta: complete false, nessuna promozione a assenza; conservare soltanto
diagnostica a codici fissi. Binding già discordanti in uno snapshot stabile
passano al planner per CONFLICT, non vengono cancellati per ottenere OPEN.
La riconvalida non è un'operazione atomica: riduce race, non le elimina; Nexus
dovrà riacquisire prove al futuro confine operativo prima di ogni azione.

## REQ-03 — acquisizione metadata-only, correlazione e limiti

Due soli ingressi sostituibili, con responsabilità concrete: sorgente snapshot
owner/host e **CodexProtocolSession già ammessa e inizializzata**, la medesima
istanza usata dal bootstrap per l'handshake. Il prossimo incremento implementa
coordinamento e consumer della sessione; non crea processi, non sceglie
CODEX_HOME, endpoint o credenziali e non apre sessioni al caricamento.

La sessione possiede un canale, una generation immutabile, allocator di ID,
pending/completed ledger e framing buffer dalla prima byte dell'handshake.
Initialize è registrata nello stesso allocator/ledger; initialized non consuma
ID. Il chiamante passa questa istanza viva, non watermark arbitrari, snapshot
JSON o un ledger ricostruito. Nessun constructor/from_dict per adottare un
canale già inizializzato senza il suo stato. La factory interna è usata dal
bootstrap ammesso prima del handshake; non è un meccanismo per certificare
una connessione arbitraria o fiducia nel processo remoto.

Il canale interno espone write(frame:bytes,deadline_ns) e
read(deadline_ns)→(stream,chunk), stream stdout/stderr/EOF come enum chiuso.
Framing/schema/ledger sono posseduti dalla sessione, non ricreati dal collector.
Ogni lettura, notifica e scrittura passa da quell'istanza. Bootstrap e chiamante
conservano lo stesso oggetto dopo il ritorno, inclusi ID già consumati, byte
accumulati e counters; non accedono al raw handle durante il lease. La generation
non prova da sola processo/namespace/stato provider: la loro ammissione resta
responsabilità del chiamante e richiede il futuro GO runtime.

Prima del primo snapshot il collector richiede un lease esclusivo non bloccante,
vincolato alla generation e valido fino a revalidation/chiusura dell'acquisizione.
Condizioni: handshake completato, sessione valida, nessun altro lease/writer,
pending vuoto, nessun frame parziale o messaggio già bufferizzato non consumato.
Lease già occupato→rifiuto senza RPC e senza interferire con il proprietario;
in-flight o framing non quiescente→rifiuto senza nuovo RPC, nessun fatto.
Il proprietario può completare il lavoro pendente con lo stesso stato: il
collector non drena, scarta buffer o manda richieste per ripararlo. Acquisizioni
concorrenti non attendono per ottenere un nuovo budget10s.

La quiescenza è stato protocollo verificato tramite l'istanza owner, non un
bool del caller, né una promessa che nessuna byte futura arriverà. Una reply
tardiva rimasta nel trasporto sarà giudicata dal ledger conservato. Un writer
concorrente tramite API della sessione è negato dal lease; un accesso raw esterno
che aggiri l'ownership viola il confine fidato e non è reso sicuro da un token.
Eventuale interferenza osservata invalida la sessione e la raccolta corrente.

Per ogni chiave Codex selezionata ed enrolled con ruolo parent provato: thread/read con
{threadId: session_id, includeTurns: false}, thread/goal/get con esatto threadId,
thread/read di controllo. Nessun thread/start, goal/set, resume, turn, history,
list/discovery o unsubscribe. Schema null/missing resta quello installato
0.164.0; nessuna opzione di soppressione goal viene inventata.

Una richiesta pendente per connessione, request ID int esatto non bool,
strettamente crescente a partire dal successivo mai allocato, senza riuso anche
fra bootstrap, errori e acquisizioni diverse. Ledger associa ID a
metodo/thread.id/generation e conserva ogni completed ID; error response completa
il suo ID come result. Response error e result sono mutuamente esclusivi.
Duplicati, unsolicited response e riuso ID invalidano sessione/lease e ogni
fatto corrente da essa candidato, anche se schema/thread/cwd coincidono.
Un null vale solo tramite ledger e read bound della stessa acquisizione, non
perché il payload sembra valido. Il bound set dei facts è locale al lease:
seconda acquisizione richiede nuovi read/get/read con nuovi ID.

Lifetime bounded: massimo4096 ID allocati per sessione inclusa initialize,
completed ledger mai evictato; frame massimo1MiB e contatori lifetime aggregati
stdout4MiB/stderr64KiB/notifiche256 includono handshake e tutte le acquisizioni.
Al raggiungimento del limite non si alloca il successivo ID; superamento di
byte/frame/notification cap o protocol failure invalida la sessione. Nessuna
eviction, wrap/reset del watermark, compattazione che ammetta ID già usati o
hidden RPC/reinitialize per riparare. Per un limite insufficiente a completare
il lavoro residuo si interrompe conservativamente e si restituisce incomplete.

Cambio generation/reconnect invalida irrevocabilmente vecchia sessione, lease,
buffer e fatti candidati, non li trapianta in una nuova istanza. Solo bootstrap
esplicito del chiamante può creare una nuova sessione con nuovo handshake e
generation distinta; non è un fallback dell'acquisitore. Al ritorno normale il
lease si rilascia solo con pending vuoto e nessun frame/messaggio residuo già
bufferizzato; residui o pending non risolti invalidano la sessione, non sono
cancellati. Timeout con pending non può tornare come sessione riutilizzabile.
Il caller conserva sempre lo stato risultante, anche quando invalido: non deve
ricostruirlo dai facts. Non si pretende di rendere eterno il piano già restituito;
il futuro recheck prima di apply rimane obbligatorio.

I read validano schema, id, cwd e ancestry contro enrollment/snapshot; due read
con identità diversa invalidano il fatto. Thread.sessionId può essere confrontato
per stabilità nel campione, mai usato come chiave univoca. Risposte metadata-only
devono avere turns vuoto: storia inattesa→stop/scarto senza persisterla.
Goal esplicito null→NONE salvo il campione activeThread descritto sotto;
paused→PAUSED; active→RUNNING; altri stati, missing o
errore→UNKNOWN. Goal oggetto con threadId diverso invalida il fatto. Read fallito
produce SessionState.UNKNOWN/GoalState.UNKNOWN; read valido con solo get fallito
mantiene PRESENT/UNKNOWN. Nessun RPC error implica SessionState.ABSENT.

Portare nel consumer repo-native una sola implementazione delle regole già
provate (schema/ledger/goal/notifiche), adattata al lifetime appena definito;
nessun nuovo RequestPolicy(next_id=1)/ResponseLedger vuoto sopra una connessione
esistente, nessun import runtime scratch o modifica dei suoi globali.

NB activeThread: Thread.status active letto come metadata o lifecycle sull'ID
iscritto è osservazione di un parent già attivo, non prova che l'acquisitore
abbia avviato un turn. Non copiare il rifiuto incondizionato di Consumer.read
del probe zero-execution. Goal status active→RUNNING e guardia no-OPEN;
goal paused rimane PAUSED anche con thread active. Thread active da solo non
attribuisce goal RUNNING. Se un read pre/post è active ma get è null, conservare
PRESENT/UNKNOWN (null non abilita OPEN in questo campione attivo); get mancante
o errore rimane UNKNOWN. Binding vivo esatto può ancora produrre solo ATTACH,
senza input. Una notifica turn/item unsolicited invalida sessione/raccolta, senza
affermare che il collector abbia lanciato quel turn. Nessun RPC del collector
può avviare un turn o riprendere un goal.
Le notifiche informative ammesse restano quelle schema-validate già provate:
configWarning conteggiato/redatto, remoteControl/status/changed solo disabled;
lifecycle solo ID già iscritto. Nessun pending start/early-enrollment qui.

Limiti per invocazione, aggiuntivi ai lifetime cap senza azzerarli:
registry massimo128 come oggi; acquisizione10s assoluti
dal primo snapshot (inclusa revalidation), per-RPC deadline=min(10s,residuo),
stdout4MiB/stderr64KiB/frame1MiB/notifiche256 aggregati fra le letture, nessun
reset per notifiche o entry. Timeout/cap/protocol failure interrompe i nuovi RPC,
bundle complete false e diagnostica fissa; niente retry implicito. observed_ns
del bundle è l'inizio più antico, mai il tempo finale per ringiovanire i facts.
Context.now_ns è acquisito dalla stessa sorgente fidata al termine.

Non essendoci spawn in questo incremento, la vita del canale appartiene al
chiamante: invalidazione vieta ulteriori RPC e restituisce il controllo. Teardown
di un eventuale processo sarà contratto del futuro transport, entro il suo
deadline globale e solo PIDs posseduti; nessun kill di provider/daemon condivisi.

## REQ-04 — output e uso reale del planner

API repo-native proposta:
`acquire_observations(registry, selected_parent_ids, *, snapshot_source, codex_session, clock)
→ AcquisitionResult(bundle, context, diagnostics)`.
Registry e tuple di selezione esplicita sono rivalidati al confine e passati
invariati a plan_restore; selezione invalida→errore prima di acquisizione.
Selezione vuota→nessun canale/snapshot, bundle None e context dal clock.
Inventario/ownership coprono tutto il registro per completezza e collisioni,
ma i RPC riguardano soltanto parent Codex selezionati e provati. Per gli altri
facts session/goal restano UNKNOWN; non si consultano tutti i thread del provider.
Snapshot/sessione/clock sono capability iniettate
dal chiamante fidato; non accettare JSON arbitrario come loro sostituto.

AcquisitionResult è frozen interno, diagnostics tuple di codici/stage/indici noti;
bundle None per errore strutturale globale, bundle incomplete per raccolta
parziale, UNKNOWN per singola capability non disponibile. Provider diversi da
Codex restano con fatti non acquisiti, inventario completo non si presume per
essi. complete true richiede che lo scope copra tutte le chiavi del registry
e i server pertinenti e che revalidation sia riuscita; non significa goal noti.
La sessione provider PRESENT e current vuoto sono assi separati.

Il chiamante passa bundle/context direttamente al vero plan_restore e usa il
renderer esistente. Nessun intent eseguibile, sempre goal_action/input_action
none. Paused e unknown con parent assente non producono OPEN; con tutte le prove
e binding vivo esatto possono produrre solo ATTACH_INTERACTIVE. Nessuna nuova
policy parallela nell'acquisitore. I facts restano in memoria; non stampare
raw preview/name/objective/response/error/paths. Il renderer del piano espone
identificatori necessari al piano solo al destinatario autorizzato; non diventa
un log pubblico. Diagnostica del canale redatta prima di lasciare l'acquisitore.

## File Manifest

Nuovo worktree dedicato da base adjudicata contenente il planner; non modificare
il WT frozen letto qui. Manifest proposto per il GO source/test:

- `src/orchestra/parent_restore_observation.py`: snapshot/capability minime,
  coordinamento, revalidation e assemblaggio dei tipi esistenti.
- `src/orchestra/codex_observation.py`: consumer/ledger già provati adattati a
  enrollment/cwd reali e sessione persistente dall'handshake, lease e limiti
  lifetime, usati dal coordinamento; nessun launcher o CLI.
- `src/orchestra/_schemas/codex_0164/ThreadReadResponse.json`,
  `src/orchestra/_schemas/codex_0164/ThreadGoalGetResponse.json`,
  `src/orchestra/_schemas/codex_0164/ServerNotification.json`: copie byte-esatte dei
  soli tre schemi pubblici self-contained usati per validation, pin sotto.
- `tests/unit/test_parent_restore_observation.py`: percorso intero fake-channel
  e fake-owner→acquire_observations→plan_restore→plan_to_json.
- `tests/unit/test_codex_observation.py`: protocollo, redaction e schema.
- `docs/specs/2026-10-27-parent-restore-observation-acquisition.md` e mappe
  `docs/codebase/INDEX.md`, `docs/codebase/architecture.md`, `docs/codebase/test.md`: contratto/prove aggiornati.

I due moduli planner/contracts esistenti non cambiano. Nessuna dipendenza nuova,
schema framework, registro nuovo o modulo che chiami un provider da import/default.
Validator limitato alle keyword dei tre schemi pinned come nel consumer provato;
unknown keyword/versione→errore, non fallback permissivo. Non si copiano tutti i 458 schemi
né si genera schema runtime. pyproject attuale dichiara il package src/orchestra;
risorse dentro quel package, lette con importlib.resources solo su acquisizione
esplicita e hash verificati. Packaging dei tre resource va verificato con tooling
già disponibile senza install/rete; nessuna modifica al build nel manifest.

Test-first, in questo ordine:

1. Enrollment esatto provider/thread.id e read/get/read correlati costruiscono
   SessionFacts reali; G paused + snapshot completo/current vuoto produce
   BLOCKED_GOAL_GUARD. Read R -32600 produce UNKNOWN e nessun OPEN. Nessun bypass
   con SessionFacts preassemblati nel test principale.
2. Explicit null valido con tutti i facts sintetici e current vuoto produce solo
   intent OPEN non eseguibile; missing/null senza ledger/ID diverso/reconnect
   no OPEN. Questo non è una nuova prova runtime durable_R.
3. Owner unknown, child interno/esterno non enrolled, cwd diversa, PID riusato,
   socket/server ricreato, collisione pane cross-fact, inventory partial e
   cambio boot/identità fra snapshot→rifiuto/unknown/incomplete, mai falsa assenza.
4. Binding esatto con paused→solo ATTACH; binding corrente diverso→CONFLICT;
   selected vuoto→NO_ACTION. Goal/input action e execution_authorized invariati.
5. Clock fake: deadline non si estende con notifiche; stale/future/mixed-domain,
   flood/oversize, partial EOF, warning/raw objective/preview/ID canary non
   trapelano in diagnostics/eccezioni. Default/import nessun I/O/provider.

Test B1 aggiuntivi, tramite vera sessione/ledger e collector fino al planner:

| Sequenza sintetica | Verifica obbligatoria |
| --- | --- |
| Handshake usa ID1, poi prima acquisizione | Read/get/read usano2/3/4; reply ID1 duplicata non soddisfa read, invalida; nessun NONE/OPEN. |
| Seconda acquisizione sulla stessa generation | Usa5/6/7, stessa istanza/ledger e buffer, nessun nuovo watermark; bound precedente non basta. |
| Dopo la prima acquisizione arriva una reply null tardiva ID3, ora pending6 | ID3 già completed→invalidazione; nessun timestamp fresco/NONE/OPEN dalla vecchia risposta. Coprire anche replay metadata sullo stesso thread/cwd. |
| Writer concorrente o secondo collector durante lease | API write/acquire rifiuta, zero frame intercalati; il primo lease rimane owner. Non simulare un raw writer come uso supportato. |
| Handshake o altro RPC ancora in-flight, oppure frame parziale già bufferizzato | Lease negato senza nuovi RPC, discard o drain di riparazione; niente facts. |
| Reconnect/cambio generation durante read/get/revalidation | Vecchio lease/sessione invalidi, nessun riuso di ledger/bound/facts; nessun auto-handshake. |
| Ledger4096 o lifetime byte/notification cap | Invalidazione/stop bounded, nessuna eviction/reset/ID riutilizzato, caller conserva sessione invalida. |
| Thread active + goal active/paused/null | Rispettivamente RUNNING/PAUSED/UNKNOWN; no OPEN con current vuoto, ATTACH solo con binding esatto; non fallire per sola osservazione active. |
| Thread active osservato, poi unsolicited turn/item | Sessione invalida e nessun nuovo fatto; zero turn/start emessi, nessuna attribuzione infondata del turn al collector. |

Tutti i test del primo GO sono sintetici in-process con I/O/runtime proibiti;
devono attraversare i moduli reali, non restituire il piano atteso da un mock.
Poi suite planner esistente, lint/type/security e review separata prima di runtime.

## Gate successivi e unknown operativi

Il GO source/test non autorizza l'acquisizione di sessioni vere. Primo GO runtime
proposto: integrare il nuovo percorso repo-native con canale e fixture A/B già
provati nel recinto privato, conservando pin/cap/deadline/preexec e thread inventati.
Nessun turn per R. Verificare G paused e R unknown fino al planner reale; i facts
owner/host devono provenire da un acquisitore verificato nel recinto oppure essere
marcati esplicitamente sintetici/incomplete, mai fatti host reali per convenzione.
Riutilizzare una ricevuta precedente non sostituisce questa prova d'integrazione.

Restano da progettare/adjudicare prima del collector host reale: sorgente concreta
enrollment Nexus/Atrium; protocollo autorevole di mapping pane/processo→thread.id;
scope e completezza multi-server; sorgente host/boot e clock; operazioni supportate
per inventario tmux. Non inventare subcommand/flag né derivarli dai nomi degli
intent. La prova di socket/PID/cwd su soli processi posseduti richiederà GO e
target/comandi esatti dopo verifica read-only delle interfacce installate; non
leggerà raw sessions/auth/log per colmare quei gap.

L'apertura del parent paused senza resume è un'altra capability non provata e
non sbloccata da questo design. Il goal totale richiederà ancora provider mapping,
admission/deduplica Nexus, durabilità Atrium, recheck e consenso apply sui parent
opt-in. Questi gate non sono nuovi automatismi né una rinuncia al restore.


## Schema pin inputs and SOURCE/test checkpoint

- ThreadReadResponse.json: `1bfe56f686a9810f9e28ff7e025b2d30662866f140f7430d606a03638e01c5a8`.
- ThreadGoalGetResponse.json: `f610000963194731c96ce2b45e46722ca700f1b6ccc1fc55a2fd95e526018fd9`.
- ServerNotification.json: `e21533d2f9bd7ad554f8aeb1f8ac3fac912668ff0a02ceed2c82bb32e55538a6`.

The source/test GO implements the proposed modules, not the later runtime gates.
The caller supplies an already admitted fresh channel before the protocol-only
initialize operation; no operational admission/bootstrap implementation exists.
Injected reads/writes/snapshot capture must honor the supplied absolute deadline:
this synchronous collector does not claim OS-level preemption of a malicious
callback. Initialization and session counters are shared through successive
leases. There is no production activation, apply, subprocess, state discovery,
new dependency or registry/schema redesign. The independent SOURCE review and
full planner review remain separate promotion gates.

## B1 amendment — protected initial clock boundary

Parent accepted CODE review B1/P2, hash
5a6670047a888fe00e84d08c26e3d2735a2857cdc9017f8d8206ad89ccb70ebf.
This amendment precedes the fix and prevails for clock failure behavior only.

The first clock invocation and its context validation are protected. Validate
PlanningContext independently of the user registry/selection using the existing
contracts validator with a valid empty control Registry and selection. This is
validation scaffolding, never a fabricated host/boot/time context. An exception
from the clock/getters/validation or any invalid/malformed context produces only
ObservationError("clock_invalid"), raised from None. No payload, raw exception,
public cause, invalid context record/dict, nullable result or synthetic context
may cross that boundary. No snapshot/channel call occurs on this branch.

Once a valid initial context exists, invalid registry/selection returns the
existing invalid_inputs result preserving that same valid context. Protect the
registry/selection validation too; failure cannot expose private exceptions.
On later acquisition failure retain a final valid clock context if available;
validate it independently of registry/selection by the same helper, otherwise
retain the already valid initial context. Existing diagnostics, no-OPEN rules,
metadata RPC/lease/deadline/cap behavior and frozen dependency contracts stay
unchanged. SOURCE-only synthetic regressions cover both reviewer PoCs, invalid
records/dict/missing fields/getter, valid context plus invalid registry/selection,
and final-valid-context preservation. Then affected checks and a new offline
wheel/freeze; no old receipt/report is rewritten and no runtime GO is implied.
