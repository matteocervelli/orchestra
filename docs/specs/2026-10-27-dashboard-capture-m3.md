# Dashboard capture M3 — incremento1 SOURCE

Contratto approvato eea74df7d6c0e42a33fcfaaff8779b6f962ccc69b619cf2f69395fe99bc5f0e0,
parent GO SOURCE. Base2a42a2b6964fb39725cfca58a5877b7e633e7a12. Solo SOURCE;
PARTIAL_DIAGNOSTIC, nessun capture/livehook/apply o replay completeness.

## Requirements

REQ-01: schema chiuso AnnexA, fieldbyfield ricorsivo, mai deepcopy/dump input.
REQ-02: privacy nested/sentinels e normalshape SOURCE; unknownINVALID,
nonexportable gap/pathstatico/count senza accessovalore. No valori nei messaggi.
REQ-03: pending prima collapse e sigillo finalgenerated/boarddigest, defaultNone
zeroeffect, one-shot, probe subset tipizzato; niente provider/reader.
REQ-04:32MiB e limiti record AnnexA, no truncation, nonce/sourcehash/expected/detail
validati, assenti non fake. Captura sempre PARTIAL, baselineNOT_RUN.
REQ-05: storage0700/0600 nofollow/nooverwrite, namespace nonce, receipttrusted
COMMITTED solo dopo fsyncfinaldir; failurepostlinkUNKNOWN, tempvalidorifiutato,
no automaticdelete/retry. Readerreceiptobbligatoria.
REQ-06: hookDORMANT opt-in exporter separato e hashbound. Default core callbacks
immutati, identity/history/curation byteimmutati; niente rigenerazione runtime.
REQ-07: tutti419baseline conservati; coverage>=80, Vulture80, Radon<=B,
Ruff/mypy/security. Freeze indipendente M3 e review parent prima commit/push.

## File Manifest

- docs/specs/2026-10-27-dashboard-capture-m3.md
- src/orchestra/dashboard/capture_schema.py
- src/orchestra/dashboard/capture_projection.py
- src/orchestra/dashboard/capture.py
- src/orchestra/dashboard/capture_store.py
- tests/unit/test_dashboard_capture.py
- tests/unit/test_dashboard_capture_store.py
- tests/unit/test_dashboard_capture_schema.py
- scripts/export_dashboard_producer.py
- scripts/dashboard_capture_adapter.py
- tests/unit/test_dashboard_runtime_export.py
- docs/provenance/dashboard-card-producer-20261027.json
- docs/guides/dashboard-producer.md
- docs/codebase/test.md

Il piccolo helper AST scripts/dashboard_capture_adapter.py mantiene la patch
dormiente separata dall'exporter esistente (~500linee), senza duplicare generatore.
Quattro moduli per responsabilità: record fissi; proiezione fieldbyfield/leaf;
pending/seal/probes e handle diagnostico; storage/receiptreader. Nessuno schema
userdefined o framework/plugin/nuova dipendenza. Ogni file circa<=500linee,
funzioni<=50 salvo tabelle di schema. Test separati per privacy/storage/schema.

## Hook dormant concretizzazione

Exporter aggiunge solo flag include_capture_candidate=False. Un handle esplicito
è passato keyword-only a build/main/publish nel candidate; defaultNone non crea
request/handle/record e non cambia I/O/budget. Prima collapse chiama il solo handle
before_collapse(rawitems,now), dopo normali scritture publish chiama after_publish
con generated/digest finali e strutture approvate inmemoria. Non cattura context
blob, non aggiunge source-reader/probe e non attiva CLI/env. Handle iniziale riceve
source_hashes esplicitamente e registra missing_input per context/stamp non
forniti; non dumpa pubblicazione per calcolare stamp. File non pronto a replay.
AnnexA/B resta contratto dei record/commit; il testo completo approvato segue.

## Phases

1. Readiness e RED privacy/shape/defaultOFF/schema/storage negativo.
2. Implementazione record/proiezione/pending, focusedGREEN.
3. Storage/commit/reader e hookDORMANT, focusedGREEN, static/security/fulltests.
4. Provenance/doc/freeze e STOP parent review, nessun commit/push/apply.

## Approved contract (normativo, AnnexA/B precedono liste narrative)

# M3 — contratto minimo capture diagnostico, default OFF

SOLO design per adjudication parent prima del codice. Base SOURCE2a42a2b6964fb39725cfca58a5877b7e633e7a12,
M1/B1 persistito e9hash invariati. Nessuna cattura live, build, nuovo fetch, lettura
rawlog/session/auth o modifica SOURCE/runtime. Nessun reviewer avviato.

## Decisione e limite verificato

M3-incremento1 implementa soltanto un serializer/sealer con due hook caller dormienti: clone whitelist
immediatamente PRIMA collapse; sigillo SOLO nella publish riuscita con generation
ISO e digest board FINALI. Registra input osservati già in memoria, non riapre
le fonti né raccoglie dati mancanti. Non è un generico framework replay.

Una capsula sintatticamente valida NON prova il replay né conclude M3. La chiusura
M3 richiede anche gli ingressi/seam precisati sotto. M3 offre un capture
**diagnostico**, `full_replay_ready=false` fino a prova M4; nessuna capture reale è
autorizzata da questo lavoro SOURCE. I gap sotto sono già noti: vietato dichiarare
«baseline completa» usando soltanto rawitems+expectedoutput o copiando risultati
come stub dei calcoli. Parent deve accettare espressamente questo confine prima GO.

## API e ciclo one-shot

Nuovo modulo inerte `orchestra.dashboard.capture`, stdlib:
- `CaptureRequest(directory: Path, nonce: str)` esplicito passato dal caller;
  default capture=None, nessuna envvar/auto-discovery. Destinazione sotto scratch
  dedicato del producer autorizzato, mai portable config, pages o log.
- `prepare_capture(raw_items, inputs, *, request, source_hashes, clock)` valida e
  proietta campo per campo soltanto i valori ammessi; ritorna pending privato in memoria.
  Non legge filesystem/provider e non modifica gli oggetti originali. MAI
  deepcopy/dump/dict-copy dell’intero asm/ctx/child/input, neppure prima della
  proiezione: il pending nasce direttamente dalla whitelist ricorsiva campo per
  campo. I valori vietati non vengono letti o copiati nel pending.
- `seal_capture(pending, *, public, archive, detail_manifest, quality, emitted_at)`
  calcola hash e copertura, poi un writer esplicito salva UNA VOLTA. Il nonce è
  consumato anche su fallimento: niente secondo tentativo automatico/stesso run.
  Nessuna serializzazione del pending nel dict data restituito da build.

Caller futuro: `build(..., capture=None)` chiama prepare prima di
`ctx.notes=collapse(...)` (workitems:237), prima che alias/children/card/notes siano
mutati. `main` passa il pending via handle privato a `publish(..., capture=None)`;
non inserisce oggetti callback/Path in JSON. Default non alloca/clona né crea file.
Richiesta esplicita una-tantum tramite argomento caller (eventuale CLI dedicata
solo nel delta futuro); nessuna lettura requestfile/watch/autocapture.

`publish:542` ricalcola generated; `:559` calcola board_digest(public). Sigillare
soltanto dopo entrambe queste operazioni e dopo le normali scritture riuscite
`:564-567`, usando gli stessi oggetti in memoria, senza leggere board/dettagli.
Una failure di publish impedisce la capsula finale. Failure del solo capture non
modifica pubblicazione o note; produce errore capture esplicito al caller, non
una capsula apparentemente completa. Nessun hook live installato da Plan.

## Wire schema v1 e whitelist

Campi top-level ESATTI: schema, nonce, source_hashes, input, probes, coverage,
binding, expected, capsule_digest. Nessun pickle/oggetto Python/provider/environment.
ANNEX A sotto è normativo e chiude il sottoinsieme incremento1: le liste narrative
seguenti descrivono le necessità di closure, NON autorizzano record senza schema.
Ogni contenitore non ammesso dall’annex produce gap senza leggerne le foglie.

`input` contiene:
- raw_items: id, repo, kind, title/goal, issue/pr/prs qualificati, branch, review/
  reviews, aliases/slugs/source, labels, updated, pages, children, outcomes,
  decisions, queue/triage solo se presenti e coperti dal sotto-schema esplicito.
  Stato/approval/ask/steps/pin/hide/priority/answers già presenti restano distinti,
  completi e immutati. Non inventare un primary dal numero dell'ID.
- children: slug/tool/model/running/duration/idle/exit/cost/start/end/outcome,
  repo_refs e card estratto. Card: TEXT_KEYS, repo/repos, pages/preview, ask,
  steps, work_provenance; ask preserva id/_item/_answered/question/rec/link/kind/
  options/multi/questions; step preserva id/text/cmd/link/checked. Le stringhe sono
  valori applicativi consentiti, mai credenziali o stdout. Nessun card.report.
- notes: soltanto note dei target/alias realmente referenziati, con TEXT_KEYS,
  edited_fields, pin/hide/status/blocked/dropped/priority/order, repo/repos,
  pages/pages_exact/preview/ui/mockup_approved, ask/steps/steps_checked/
  step_aliases/step_checks/ask_overrides/step_overrides/proposals/work_provenance,
  merged_into/detach_prs se consumati. Ogni nuovo campo richiede schema/test prima
  di esportarlo. I valori non vengono stampati né committati.
- context: now deterministico; parsed task slug/goal/task_heading/mtime e provenance
  tipizzata; ledger solo slug/outcome/gates/note/cost_usd/timestamps consumati;
  triage/decisioni già normalizzate; AnswerRec come decision+questions normalizzate
  (nessuna risposta/answerfile); acted come insieme ID; issue_prio, previews,
  number_repos, page names, rawPR metadata/closingRefs e pr_issue_map necessari.
  historical_bindings espliciti e fingerprint scope/provenienza se usati.

Vietati SEMPRE: report/final/last/transcript/JSONL/rawsession/native sessionID,
comandi di esecuzione provider/args/env/auth_http_headers/auth/token/cookie, launch directory
locale, percorsi home/worktree, raw task text, raw answer/action file, health
report MD e HTML integrale. `steps.cmd` è il testo applicativo di un passo umano,
non il comando runtime del provider: rifiutare valori con credenziali/pathprivati;
non sostituirli con stringhe finte per far passare il replay. URL con userinfo o
parametri credenziali sono errore. Questo non è una promessa DLP universale:
producer owner deve approvare i campi applicativi del corpus prima di trasferirlo.

Adapter proietta solo campi dichiarati, ricorsivamente anche dentro expected/probes; campi noti vietati sono esclusi con conteggio
senza valore e coverage gap quando influenzano il replay; campo sconosciuto è
`unknown_field` e interrompe la capture. Vietato drop-all-unknown silenzioso.
Ogni limite/conflitto produce soltanto codice, fieldpath strutturale con indici
o wildcard dello schema e count: mai valore, chiave sconosciuta arbitraria, URL,
ID input o path nativo nella diagnostica. Un nonexportable produce limit/conflict
e gap, mai fullready dopo redazione.
Le liste non vengono troncate o deduplicate. Bool/number/string distinti, JSON
finito, chiavi duplicate e riferimenti non coerenti rigettati al load.

`probes`: soltanto risultati dei metodi pubblici realmente consumati dopo il
confine, registrati dal normale producer senza nuove chiamate: pr_meta(repo),
main_contains/tag_contains/is_ancestor, deploy_shas/atrium_version, preview_live,
release_facts/release_membership e health_ci, ciascuno con method+args semanticamente
whitelisted, valore tipizzato e freshness/source già disponibili. No `_run`,
stdout/stderr o gh_json generico. Risultati diversi per la stessa chiave nello
stesso run sono conflitto. Nessun metodo richiesto dal replay può cadere su rete,
cache filesystem, falso{},True/None: assente ⇒ missing_input e replay BLOCK.
Snapshot di probe già usati pre-collapse (pr_issue/pr_meta) va incluso dal memo
normalizzato già in memoria, senza rileggerne le cache. Se non disponibile,
segnalarlo; non rifetch. Non chiamare neppure il recorder nel defaultOFF.

## Binding, expected e copertura

`binding`: final_generated, final_board_digest, input_digest, source_hashes_digest,
expected_digest; generazione/data/digest dei singoli detail devono concordare.
Digest stdlib SHA256 su JSON canonico sort_keys/UTF-8/allow_nan=False. Digest capsula
calcolato escludendo il proprio campo. Non timestamp build come prova snapshot.

`expected`: schema dei valori già pubblicabili finali per board/archive/dettagli/
quality; hash dei byte esatti originali e dimensioni serializzate, più proiezione
consentita di ID/alias/sourceowner/ask/steps/routes/flags/status/stage/approval.
Mai includere i report esclusi usando expected come bypass. Se esclusioni impediscono
la riproduzione dei byte originali, conservarne solo hash, annotare coverage:
il confronto della proiezione non si chiama fullpublish/baseline equivalence.

Coverage ha richieste fisse collapse, finish, pages_gates, health, releases,
actions_taken, publish, consumer_routes; per ognuna available/missing/reason e
source hashes. `capture_valid` è validità schema/binding; `baseline_reproduced`
resta false/NOT_RUN in M3. Solo M4 può produrre receipt distinta BASELINE_PASS
dopo esecuzione del codice reale sulle sole dipendenze catturate. Campo
full_replay_ready del capture non può diventare true per autodichiarazione.

GAP BLOCCANTI GIÀ OSSERVATI:
1. identity.repo_of/wi_repos.derive leggono task.text e launchworkdir; rawtext/path
   vietati. Servono fatti parsedrepo/ref in memoria e un seam puro source-bound
   prima di poter riprodurre quel ramo senza alterare semantica. Nessun testo
   sintetizzato per far coincidere il repository.
2. H.attach:175-248 legge scratch health MD, render_report scrive HTML;
   finish_health:304-307 rilegge report. Non esportare/report né invocare questi
   lettori nel replay. Fatti health già normalizzati possono essere osservati,
   ma copiare il risultato finale al posto di H non prova il suo comportamento.
3. match_pages/gates leggono HTML/local_page e applicano mockup needs; ctx.html non
   è interamente memoizzato a237. Niente export HTML in blocco. Registrare soli
   fatti semantici di pagina già estratti; se il codice replay non può consumarli
   con seam puro verificato, pages_gates manca e baseline completa BLOCK.
4. attach_taken:55-74 rilegge actions/.done; acquisire solo struttura parsed degli
   ownership già letti dal normale producer, non file/body/note privati. Stesso
   vincolo per decisioni, AnswerRec e issue_priorities.
5. child_row:269 aggiunge report snippet che il detail/archive può trattenere.
   Esportarlo è vietato. I byte di dettaglio contenenti quel testo non sono
   riproducibili dalla whitelist: non chiamare il loro hash «verificato» per sola
   copia expected. Anche host(), budget/calls/tempi usati da publish richiedono
   valori osservati e clocks fissati, non una nuova lettura host.

Questi gap rendono il primo incremento diagnostico utile, ma impediscono oggi
una promessa di replay corpus completo. Il report raw resta vietato anche se
gia incluso in un dettaglio pubblico: non è necessario per attestare le invarianti
ID/owner/ask/step/flags/routes. Originalboarddigest e identità della generazione
restano binding; equivalenza di tutti i byte contenenti testo vietato non è il
criterio di chiusura M4. Lo è il ricalcolo completo della proiezione invarianti
con schema esplicito, senza escludere alcuna dipendenza che le influenzi. Non estendere M3 a refactor generalizzato H/pages/
actions: parent adjudica separatamente i seam necessari dopo vedere coverage.

## Bounds e scrittura privata atomica

5000rawitems,20000note/task/probe record per sezione,200children/item,100ask e
200steps per owner, profondità16, stringa applicativa max16384byte, JSON totale
32MiB; sono massimi di ammissione, non limiti di troncamento. Superamento ⇒
overflow, nessuna capsula finale/nessun PASS. Vale anche per expected. Necessità
di limiti maggiori richiede misura e revisione, non modifica automatica.

Writer esplicito sotto scratch dedicato, parentdir0700 non symlink, file temporaneo
0600 con O_EXCL/O_NOFOLLOW, bounded serialization, flush+fsync; finalizzazione
atomica senza overwrite (hardlink no-replace o rename-noreplace equivalente),
fsync directory. Target esistente, symlink, pathescape o sostituzione directory
falliscono. Nessun rimpiazzo di capsule precedenti o stdout payload. In caso
fallimento rimane solo temp privato non consumabile come capsula; NESSUNA cancellazione automatica, nemmeno del proprio temp: il file privato
rimane e si registra soltanto receipt redatta; ogni eventuale cleanup richiede
consenso esplicito con comando/scope/target/effetto mostrati dal root. Mai prune
globale o sovrascrittura per ripartire. Reader verifica namespace finale, nonce e receipt COMMITTED del caller oltre a
mode/type/bounds/schema/digest/generation, come ANNEX B. File trovato o JSON valido
non significano commit; temp completo è sempre rifiutato. Capsule e pending non
entrano in repository, cache pubblica, board o portableconfig.

## Percorso minimo preciso per chiudere i seam (M3-incremento2)

Nessun output item baseline viene restituito come risultato candidate. Separare
soltanto gli ingressi I/O dai calcoli, mantenendo una singola implementazione
canonica per questi ultimi. Prima si prova parità old→extracted su fixture, poi
capture degli ingressi derivati, poi baseline completa, infine candidate.

| Ingresso già letto dal normale producer | Fatti esportabili necessari | Semantica da rieseguire |
| --- | --- | --- |
| health file listing/parse | repo+date, timestamp, parse_state, findings(title,severity), report_page relativo, elenco dated_report_links, proposta PR qualificata+metadata/CI, child runtime facts | selezione latest/audit/impl, `_state`, `health_note`, status/blocked, collegamento PR/ownership e storico: mai copiare `it.health` finale |
| actions/.done parsing | action_id, kind, original_item, dispatched_slug, at; run running/end/exit e insieme queued slugs | costruzione alias→owner, selezione newest per owner, `_state`/taken su item candidate; niente body/done note o risoluzione baseline già pronta |
| HTML/page stat e parse | page_name, exists+suffix ammesso, repo_scope da meta/headings/filename, confronto frames/comparison+mockup-reference facts, link relativi normalizzati, preview URL+probe outcome | `match_pages` e scelta candidate/comparison/mockup+needs/gates con item/note candidate; mai fornire gates/needs finali |
| task/launch scope parsing | slug/goal/task_heading/mtime/provenance, first_path_repo, mentioned_repo set ordinato, declared_scope, reference token facts in ordine con host/owner/kind/numero/defaultcontext; launch_repo derivato | repo resolution/primary validation ricalcolate; tasktext/path non vengono ricreati artificialmente né autorevolizzati |
| ledger/answer/priority readers | righe applicative consentite+ref facts, AnswerRec normalizzato, acted IDs, priority map | `done_status`, asks/enrich/steps/priority/order/history con item candidate; vietati nuovi reader |
| release/probe parsing | release_facts tipizzato raw facts (tag/commit/membership/production evidence già verificata) + page facts; host/clock/budget counters osservati | `R.snapshot/reconcile`, membership/status formatting e publish; non iniettare releases finali o candidate state |

Gli ingressi vengono raccolti al rispettivo reader/parse boundary normale, PRIMA
della semantica sopra; possono arrivare al pending dopo prepare237 ma restano
immutabili una volta clonati. Nuove letture/call non sono introdotte. Unknown
parse branch/field o chiamata non registrata aggiunge gap e impedisce baseline
complete, anche se il serializer ha prodotto un file valido.

Manifest successivo separato (non automaticamente incluso nel primo GO):
`src/orchestra/dashboard/health.py`, `pages.py`, `actions.py` per estrazione pura
dei rispettivi calcoli; `replay_inputs.py` solo per record/task/ref/ledger facts
necessari, senza motore generico. Tests omonimi sintetici e test di parità donor/
canonico con callbackI/O vietate. Runtime adapter futuri `wi_health`, `wi_pages`,
`wi_fields`, `wi_actions`, `wi_repos` e relativi caller fanno ingress→canonico;
vecchi corpi estratti sostituiti, non mantenuti in due copie. Solo simboli realmente
necessari dopo tracing dinamico fixture nel manifest definitivo, hash prima/after.
Se servono taskfacts a identity/history, lo si propone come delta successivo
esplicito con parità/defaultcompatibilità: M1 committato rimane prova immutabile.

Gate closure/privacy di incremento2: enumerare reader/callback/probe realmente
esercitati su fixture comprensiva di health/release/pages/actions; nessun accesso
FS/provider permesso nel replay, ogni lookup mancante failclosed. Confrontare i
calcoli canonici con donor prima e dopo estrazione, input+mutazioni+eccezioni.
Schema invarianti completo (ID/owner/aliases/ask e routing/options/answered, step
checkbox/routes/link, title/needs/pin/hide/status/stage/approval/priority/taken e
board/detail/archive) versionato+hash: nessun report raw richiesto, nessuna proprietà
obbligatoria omessa per far passare il diff. `baseline_reproduced=true` soltanto
nel receipt M4 dopo questo ricalcolo contro expectedprojection della medesima
publish finale. Il sigillo originale generated/boarddigest prova il legame con
la pubblicazione, non da solo la parità semantica o l'ownership corretta.

M3 è CHIUSO soltanto quando incremento2 e gate di closure/privacy consentono M4;
incremento1 da solo è PARTIAL_DIAGNOSTIC, senza claim endstate completo. Reviewer
parent deve approvare separatamente manifest incrementale e privacy prima del
codice/capture. Nessun framework o reader report aggiunto per aggirare questi gap.

## Manifest futuro M3, separato da M1

Prima del codice: nuova docs/specs/2026-10-27-dashboard-capture-m3.md e manifest.
Nuovi src/orchestra/dashboard/capture.py e tests/unit/test_dashboard_capture.py;
scripts/export_dashboard_producer.py + test_dashboard_runtime_export.py soltanto
per patch minima dormant prepare/seal e nessun cambio al default. Provenance e
guide/testmap dedicate alla futura slice. I moduli identity/history/curation restano byte-invariati nel primo incremento.
Il commit M1 e il suo freeze9 restano evidenza storica immutabile; NON si pretende
che guide/provenance/test_export (membri di quel freeze) mantengano i vecchi hash
se il futuro M3 li cambia: il delta M3 avrà manifest proprio, beforehash del commit
2a42 e nuovo freeze/hash per ciascun file toccato. Nessuna estensione automatica
del freeze M1 a M3.

Runtime targets FUTURI (solo root dopo review): workitems build/main/publish e
adapter Probes dei metodi elencati; nessun child_runs reader modificato, nessun
capture live/hook attivato da Plan. Export con prima/afterhash exact e AST dei
caller invariati fuori hook; non riusare il vecchio core bundle per applicarlo.
M3 serializer/recorder tests SOURCE sono autorizzabili dal parent; nessun runtime
consenso implicito. Registry/repo aliases/primary hydration/collector esclusi.

## TDD minimo e prossimo gate

- DefaultOFF zero clone/recorder/write/call budget; richiesta esplicita e one-shot.
- Proiezione field-by-field prima mutate aliases/notes e pop(card) di finish; ask/step/flags originali
  preservati, dueowner207/324 e keycollision testati senza usare report.
- Sentinel transcript/auth/header/env/report presenti negli input, anche annidati
  in children/card/expected/probes: MAI nel pending/capsula/receipt/error. Nessun
  deepcopy/dump globale viene chiamato (sentinel che fallisce su copy/access).
  Nonexportable dà path strutturale+count e coverage incompleta, nessun valore
  o nome chiave arbitrario nel messaggio.
- Unknownfield/overflow/badJSON/missingprobe/conflictingprobe falliscono; nessun
  fallback network/FS e nessuna claim baseline completa con sezione mancante.
- Publish ricalcola generated, stesso-secondo/clockindietro, digest finali per
  detail/board concordi; errore publish/atomicfailure/collision/symlink non produce
  capsula valida né modifica normali output/input. Path privati/credenziali negati.
- Fixture completamente sintetica e chiusa: codice reale collapse→finish→publish
  baseline deve riprodurre expectedoutput e binding PRIMA di provare candidate.
  Corpus reale: prima coverage completa e BASELINE_PASS separato, poi candidate;
  se no, BLOCK con elenco preciso dati mancanti. Nessuna synthetic equivalence.
- Futuro replay nuove44PR del collector può cambiare Assembly; richiede input
  pre-Assembly/pr_by/producers e PRmetadata aggiuntivi, non solo rawitems che sono
  sufficienti al solo confine collapse. Capture M3 lo dichiara outside coverage
  finché tali input non sono autorizzati/schema-bound. Nessuna271missing inferita.
- Futuro endstate misura board/archive byteUTF8 esatti rispetto al consumer
  MAX_FILE_BYTES10485760 (Atriumac0), nessun truncation per rientrare; consumer
  deployed e active/archive action routing richiedono review e consenso root.

Prima di qualsiasi capsula REALE il root esegue SOLO validazione schema/bounds
e scansione locale con output redatto; niente ispezione raw del contenuto in chat
prima di quel gate. Nessun nuovo fetch/build/import runtime per ottenere dati.

STOP contratto: parent adjudication prima SOURCE. Nessuna implementazione M3 qui.


## ANNEX A — schema chiuso M3-incremento1 (B1)

Ogni oggetto seguente ha `additionalProperties=false`, anche annidato. R = chiave
obbligatoria; O = facoltativa; N = può avere null esplicito. Senza N, null non è
ammesso. Assenza di una O non diventa null/default né un valore finto. Se il caller
non dispone di una dipendenza, non passa un record incompleto: omette la O e
aggiunge Gap(missing_input). Mancanza di una R o tipo/bound errato ⇒ INVALID,
nessun pending/capsula finale. Known nonexportable ⇒ gap+PARTIAL, mai fullready;
unknown key ⇒ INVALID senza leggere il valore o riportare la chiave arbitraria.

Tipi scalari esatti: B=bool; I=int escluso bool; F=int/float escluso bool, finito;
T=string UTF8≤16384byte (vuota ammessa); S=string UTF8≤200byte; ID=ASCII
`[A-Za-z0-9][A-Za-z0-9._-]{0,199}`; H=64hex lowercase; SHA=40hex lowercase;
U=URL HTTPS qualificato ammesso o link relativo applicativo, max2048byte,
no userinfo/secretquery/pathprivato; TS=ISO UTC con Z max40byte; Repo=fullname o
alias noto validato dall'autorità registrata, max200byte. Ogni array conserva
ordine/duplicati e ha bound indicato. Map arbitrarie non sono un tipo ammesso.
Nessuna conversione automatica fra tipi. Context task_heading non ha alcuna
relazione con HTTP/auth headers: solo quel fieldpath testuale è ammesso.

`schema` R literal `orchestra-capture/1`; `nonce` R `[a-f0-9]{32}`;
`capsule_digest` R H. `source_hashes` R array1..32 SourceStamp chiuso:
`role` R enum {workitems,assembly,active_identity,active_dedupe,canonical_identity,
canonical_history,canonical_curation,capture,fields,pages,repos,status,health,
actions,releases,quality,provenance,sources,probe_adapter,exporter}; `sha256` R H.
Role unici, almeno workitems/assembly/active_identity/active_dedupe/capture/quality;
ruolo assente ma richiesto da replay ⇒ missing_input, non role arbitrary. Nessun
path locale o ref filename originario nel wire.

| Record/path | Campi esatti (presenza/tipo/bound) |
| --- | --- |
| input R | raw_items R array0..5000 RawItem; now R F≥0; notes O array0..20000 NoteEntry; tasks O array0..20000 Task; historical_bindings O array0..20000 SourceOwner |
| RawItem | id R ID; repo R T≤200; slugs R array0..200 ID; source R array0..20 enum{pr,task,decision,queue,triage}; aliases O array0..500 ID; kind/title/goal/branch/status/updated O T; problem/solution/needs O T; issue O N Issue; pr O N PR; prs O array0..200 PR; labels O array0..100 S; pages O Pages; children O array0..200 Child; ask O array0..100 Ask; steps O array0..200 Step; pin/hide O B; approval O T; priority O enum{P0,P1,P2,P3} |
| Issue | number R I>0; url R U; host/repo O S; URL kind=issue e authority/repo/number coerenti |
| PR | number R I>0; url R U; state O enum{OPEN,MERGED,CLOSED,open,merged,closed}; title/closed/branch O T; head_sha O SHA; host/repo O S; nessun head/state inventato |
| Pages | pre/post/mockup/display R array0..200 U |
| Child | slug R ID; tool/model O S; running O B; duration/idle/cost O N F≥0; exit O N T≤16; start/end O T≤40; outcome O T; repo_refs O array0..100 Repo; card O N Card |
| Card | problem/solution/needs/title/kind/repo/title_it O T; repos O array0..100 Repo; pages O Pages; preview O U; ask O array0..100 Ask; steps O array0..200 Step; work_provenance O Declaration |
| Ask | id R T≤200; question R T; rec/link/kind O T (link validato U o vuoto); _item O ID; _answered/answered/multi O B; options O array0..24 Option; questions O array0..100 Question |
| Option | value R ID≤64 e !=other; label R T≤1000; recommended O B |
| Question | id/text O T≤1000; almeno una chiave presente |
| Step | id R `[A-Za-z0-9_-]{1,40}`; text R T≤500; cmd O T≤1000; link O U o stringavuota; checked O B |
| Declaration | kind R enum{primary_integration,local_artifact_review}; relation R enum{primary,dependency}; subject R Subject; source/validation VIETATE nell'input non-reader |
| Subject | repo R Repo; pr O QualifiedPR; artifact O T≤500; esattamente una pr/artifact secondo parserprovenance vigente |
| QualifiedPR | host R enum{github.com,git.adlimen.dev}; repo R fullname; number R I>0; url R U; tutti coerenti senza mapping fra forge |
| NoteEntry | owner_id R ID; note R Note; owner unici |
| Note | TEXT_KEYS O T ciascuno; edited_fields O array0..7 enum TEXT_KEYS; pin/hide/ui/mockup_approved O B; status/blocked/dropped O T; priority O enum{P0,P1,P2,P3}; order O I fra-9999 e9999; repos O array0..100 Repo; pages O Pages; pages_exact O B; preview O U; ask O array0..100 Ask; steps O array0..200 Step; steps_checked O array0..200 Check; step_aliases O array0..500 StepRoute; merged_into O ID; detach_prs O array0..200 I>0; work_provenance O Declaration |
| Check | step_id R `[A-Za-z0-9_-]{1,40}`; checked R B; passaggio da map originale eseguito fieldbyfield, mai dumpmap |
| StepRoute | source_owner R ID; source_step/target_step R `[A-Za-z0-9_-]{1,40}`; nessun path arbitrario |
| Task | slug R ID; goal O T; task_heading O T; mtime O F≥0; work_provenance O Declaration; provenance_errors O array0..20 enum{invalid_task_metadata_json,task_metadata_schema,invalid_work_provenance,duplicate_task_metadata,task_metadata_limit,task_metadata_depth,misplaced_task_metadata,unclosed_task_metadata} |
| SourceOwner | kind R enum{task,pr}; key R ID se task o URL qualificato sepr; owner R ID≤64; stesso sourcekey con owner diversi ⇒ conflict |

TEXT_KEYS qui è esattamente problem/solution/needs/title/kind/repo/title_it.
I parser-adapter traducono soltanto strutture già derivate dal normale producer
(es.steps_checked da entry id/bool); input map con chiavi non conformi ⇒ INVALID,
mai diagnostic contenente la chiave. Task work_provenance già reader-normalizzata
è ri-proiettata nelle sole kind/relation/subject; il reader-origin non si copia
da payload: viene determinato dal fieldpath Task/Note e validato dal parser.

RawItem.evidence e RawItem.child sono known-nonexportable: gap senza accedere al valore.

Incremento1 NON ammette review/reviews/outcomes/decisions/queue/triage/proposals/
answers/ask_overrides/step_overrides/step_checks/ledger/spawns/html né contenitori
health/release/ctx generici. Presenza produce nonexportable/pathstatico/count e
gap per la seam corrispondente senza leggerne il valore. Assenza di un ingresso
necessario produce missing_input. I loro record saranno chiusi nel manifest
incremento2 PRIMA di esportarli; nessun `dict[str,Any]` o passthrough JSON annidato.
Questa esclusione non autorizza la perdita di dati nel producer: riguarda solo
la capsula diagnostica e mantiene M3 PARTIAL.

`probes` R array0..20000 Probe. Probe chiuso: method R enum sotto; args R esatto
record sotto; result R tipo sotto, anche quando null esplicitamente ammesso;
observed_at R TS; freshness R enum{fresh,stale,unknown}; origin R
enum{provider_result,existing_memo,existing_cache}; source_role R ruolo SourceStamp.
Il result può essere None realmente osservato; mai usarlo al posto di missing.

| method | args chiusi | result chiuso |
| --- | --- | --- |
| pr_meta | repo R Repo | array0..5000 PRMeta |
| main_contains | repo R Repo, commit R SHA | B o null |
| tag_contains | repo R Repo, commit R SHA, pattern R enum{ratio_release,himalaia_release} | B o null |
| is_ancestor | repo R Repo, commit R SHA, target R SHA | B o null |
| deploy_shas | repo R Repo | array0..200 SHA o null |
| atrium_version | oggetto esattamentevuoto | SHA o null |
| preview_live | url R U | B |
| release_membership | repo R Repo, commit R SHA, target R SHA | B o null |

PRMeta chiuso: number R I>0; state O enum{OPEN,MERGED,CLOSED}; headRefName O T≤200;
headRefOid O SHA; mergeCommit O N Commit; mergeable O enum{MERGEABLE,CONFLICTING,UNKNOWN};
reviewDecision O N enum{APPROVED,CHANGES_REQUESTED,REVIEW_REQUIRED};
closingIssuesReferences O array0..100 ClosingIssue.
Commit: oid R SHA. ClosingIssue: number R I>0, url R U, repository R Repo;
nessuna deduzione GitHubissue da numero senza repo. Ordine sourcepinned conservato.
`release_facts`/`health_ci` e ogni gh_json/_run/args/header generico NON ammessi in
incremento1: nonexportable+gap senza leggere valore. Incoerenza argomento reale
con lo schema (es.pattern non rappresentabile) non si converte ad alias finto:
missing/nonexportable e nessun record probe fabbricato.

`coverage` R record chiuso: mode R literal PARTIAL_DIAGNOSTIC;
full_replay_ready R literal false; baseline_reproduced R literal NOT_RUN;
gaps R array1..20000 Gap. Gap: code R enum{missing_input,nonexportable,overflow,
conflict,outside_increment,not_replayed}; seam R enum{collapse,finish,pages_gates,
health,releases,actions_taken,publish,consumer_routes}; fieldpath R token dello
schema v1 (campo dichiarato e indici numerici/wildcard, unknown sempre token
`$unknown`; campi vietati noti usano solo token statici enum{report,final,last,transcript,header,auth,env,token,cookie} o `$nonexportable`, mai la chiave input arbitraria), count R I≥1. Non sono ammessi reason/free message o key arbitrari.
Almeno Gap(not_replayed) per seam; se un bound di gap è superato ⇒ INVALID, non
si tronca la lista.

`binding` R record chiuso: final_generated R TS; final_board_digest/input_digest/
source_hashes_digest/expected_digest R H. I sourcehash sono quelli approvati
per questo run; niente callerprovided trust flag. I digest derivati si ricalcolano,
non si accettano valori discordanti dalla capsula.

`detail_manifest` (argomento seal, serializzato in expected.details) R array0..5000
DetailStamp: id R ID; file R esattamente `{id}.json`; generated R TS uguale binding;
board_digest R H uguale binding; byte_count R I0..33554432; sha256 R H.
ID/file unici. Un artefatto non prodotto o stamp non osservato non diventa
byte_count0/digestvuoto: missing_input. Expected può omettere la O corrispondente,
con gap publish, senza fake stamp. Lo stamp proviene dal buffer/contatore del
NORMALE writer di publish: capture non dumpa public/archive/details per hasharli.

`expected` R record chiuso: invariant_schema R literal orchestra-invariants/1;
board/archive/quality O ArtifactStamp; details O array0..5000 DetailStamp;
invariants R array0..5000 InvariantRow; source_owners O array0..20000 SourceOwner.
ArtifactStamp: file R enum{work-items.json,work-items-archive.json,work-items-quality.json};
byte_count R I0..33554432; sha256 R H; generated R TS uguale binding.
Campo file deve essere quello corrispondente al path expected, non un path arbitrario.
InvariantRow: id R ID; aliases/slugs R array0..500 ID; ask R array0..100 Ask;
steps R array0..200 Step; step_routes O array0..500 StepRoute;
repo/title/needs/status/approval O N T; pin/hide/your_call/running O N B;
priority O N enum{P0,P1,P2,P3}; stage/taken/health/release e altre strutture non
ancora chiuse ⇒ nonexportable+gap, NON copie generiche dell'output.

Se Ask/Step/NoteEntry/invariant contiene valore vietato a qualsiasi profondità,
nessun accesso/copy del valore; limite/conflict riporta fieldpath schema/count.
Il solo `probes[*].args` è record di argomenti semantici chiuso, non comando/argv.
HTTP/auth header/header/env/transcript/report restano chiavi vietate dappertutto,
compreso expected/probes; il solo `input.tasks[*].task_heading` è testo task
ammesso. Non rinominare un HTTPheader a task_heading per aggirare il divieto.
Test sentinel richiede che un valore private con getter/copy che solleva non
venga mai letto, anche se contenitore expected/probe annidato. Nessuna redazione
con placeholder produce complete/fullready. Campi non contemplati nelle
invarianti diagnostiche impediscono M4 completo, come exitplan incremento2.

## ANNEX B — commit verificabile e reader failclosed (B2)

Request accetta directory privata già assegnata dal caller e nonce32hex; non un
filename arbitrario. Namespace fissi sulla stessa filesystem:
- `<directory>/.pending/pending-{nonce}-{random32hex}.tmp`, privato0700/0600;
- `<directory>/capsules/capsule-{nonce}.json`, privato0700/0600.
Il valore path non entra nel wire. Entrambe le directory aperte con dirfd e
O_DIRECTORY/O_NOFOLLOW, permessi/owner verificati; nessun symlink, path escape
o risoluzione da input JSON. Reader rifiuta SEMPRE `.pending`, suffissi tmp,
nome diverso o nonce differente, anche con JSON/digest interamente validi.

Scegliere `os.link` no-replace fra dirfd su file regolare creato O_EXCL/O_NOFOLLOW;
mai rename overwrite. Writer: serializza solo pending già proiettato con bounds,
flush+fsyncfile, fsync `.pending` dir, link finale senza overwrite, poi fsync
`capsules` dir. La link lascia il temp privato; nessuna deletion/cleanup automatica,
anche dopo successo. Collisione è errore, non carica il file presente per riciclare
il successo. Nessun retry automatico con lo stesso nonce o uno nuovo.

`CaptureOutcome` chiuso (return value, NON campo capsula):
state R enum NOT_COMMITTED/COMMITTED/COMMIT_UNKNOWN; nonce R nonce;
receipt O CommittedReceipt; diagnostics R array0..100 Gap, niente testo libero.
- Errore prima della link o errore link che prova nessuna nuova entry (EEXIST
  per collisione, validazione prima della syscall) ⇒ NOT_COMMITTED, receipt assente.
  Temp completo rimasto non è consumabile.
- Link riuscito E fsync directory finale riuscito E verifiche fd/inode coerenti ⇒
  COMMITTED, una CommittedReceipt restituita al caller DOPO questi successi.
- Errore dopo link tentata con esito visibilità incerto, dopo link riuscita ma
  fsync directory finale fallito, o impossibilità verificare file/dir ⇒
  COMMIT_UNKNOWN, receipt assente. Il finalname può esistere: resta NON consumabile.
  Non chiamare reader per promuoverlo, non retry, non overwrite/delete.

CommittedReceipt è un record frozen del caller: schema R literal capture-commit/1;
state R literal COMMITTED; nonce R nonce; final_name R esatto capsule-{nonce}.json;
capsule_digest/final_board_digest R H; final_generated R TS; byte_count R I≤32MiB;
device/inode R I≥0. Questi ultimi vengono da fstat del file realmente linkato,
non da payload; generated/digest dal seal. La capsula NON contiene un flag
COMMITTED autoasserito né la sua receipt. L'errore non costruisce quel tipo.

`load_capture(directory, *, expected_nonce, committed: CommittedReceipt)` non ha
modalità senza receipt. Il caller deve passare la receipt restituita dal writer
tramite il suo canale fidato: nello stesso processo returnvalue frozen; fra
processi il normale handoff/receipt del parent già esistente, con trasporto
esplicitamente scelto dal root, metadata-only e privato. Per persisterla il root
può includerne i soli campi chiusi nel suo normale run receipt/handoff scratch
privato, fsync riuscito verificato prima di consegnare il riferimento esatto al
reader. Nessun nuovo servizio, secret, firma improvvisata o store da auto-scoprire.
Se quella persistenza/trasmissione non è attestata, il reader non riceve receipt
e il run rimane non consumabile dopo restart: file trovato non equivale successo.
Receipt affiancata alla capsula, JSON selfprovided o scan di directory NON sono
fonti fidate e non possono generare un CommittedReceipt. Il boundary di fiducia
è quello del caller/root autorizzato, non una prova crittografica contro quel caller.

Reader apre soltanto il finalname ricostruito da expected_nonce nel dirfd finale,
verifica ricevuta COMMITTED, nonce/name/size/dev/ino/mode/file regolare, bound32MiB,
schema/digest/final_generated/final_board_digest rispetto alla receipt; mismatches
INVALID. Carica JSON con duplicatekeys/NaN vietati; nessun reader di rete/cache.
Nessun successo per temp completo, file finale UNKNOWN o receipt di altro run.
La ricevuta di commit attesta solo durata/identità del capture, non baseline,
semantic truth, ownership corretta o M3 completion.

Test B1 aggiuntivo: forma SOURCE reale di new_item/child_row, con problem/solution/needs
ammessi, card null ammesso e sentinels evidence/child/report esclusi senza accesso;
una chiave genuinamente sconosciuta resta INVALID.

Test obbligatori B2: temp completo schema/digest validi rifiutato; final collision
con file valida preesistente ⇒ NOT_COMMITTED senza overwrite/consumo; link riuscita
ma fsync dir fallito ⇒ COMMIT_UNKNOWN, nessuna receipt, final eventualmente
presente comunque rifiutato; receipt missing/forged-untrusted/wrongnonce/digest/
filename/inode rifiutata; persistenza trustedreceipt assente dopo restart ⇒
non consumabile. B1: matrix R/O/N/bounds, tutti i record chiusi, task_heading
ammesso vs HTTP/auth header nested sentinels esclusi senza lettura, undefined
review/expected/probe container produce gap/INVALID senza valori né chiavi leak.

## Evidence source hashes

- `bin/workitems.py` SHA256 `304b641de96c34503c789289fe1151f8f6588bdeabc18d4639ef24f0f01e1675`
- `bin/wi_assembly.py` SHA256 `fbba30c034ef56cb177fc83ffecb0e651afd0783287ec5e792137726f8cec7e4`
- `bin/wi_fields.py` SHA256 `a8767633bd978f21f1ea833b769a0b858b13533adbe5259414adb08519bac1d4`
- `bin/wi_pages.py` SHA256 `647f4e70e4f59b260838ee701c473e4ef6117b9990867e94dd1393b11594ef2f`
- `bin/wi_repos.py` SHA256 `ab740131657dc92359981f77315ff12ee378ba648d95bdb03d1bf6bb3a68673b`
- `bin/wi_health.py` SHA256 `227cbfd1f908ff94ad0be6a4ad6ba93a125618733e089a86049e8618939c2d23`
- `bin/wi_actions.py` SHA256 `820c27d238c80872a57a730cebb36ca4194cd5850c0a6db9d76a1e77408c3e5f`
- `bin/wi_status.py` SHA256 `20abed18037105e0fc93a843472912d460c5e6763121ba61f051d0693079a9fe`
- `bin/wi_releases.py` SHA256 `24945da51f2a82969f6ac940bd56abd8273f9756f6a7d55f8784a311d932c40b`
