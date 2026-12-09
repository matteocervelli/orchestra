# Esito — worktree su scratch con percorso Git stabile

Implementata la preparazione dei soli nuovi checkout in base alla correzione
`1796712421.943429`. Un bind per repository espone la directory fisica
`/scratch/worktrees/<parent>--<repo>` su `<repo>/.worktrees`. I tre
comandi sono dry-run, apply e rollback. Il collaudo usa repository sintetici.
Base `origin/auto/integration` al commit `b5f3cba`, modifiche nel worktree
assegnato.

## Censimento in sola lettura

Campione delle 06:54:49 UTC dell'8 dicembre 2026. `/scratch` e `/data`
erano ext4 sui device `259:1` e `259:0`. La namespace osservata non
mostrava mountpoint `.worktrees`. Ai primi rilievi risultavano sei bucket
nominati. Il numero e le registrazioni sono cambiati durante la rilevazione,
quindi questa tabella è una fotografia. Le registrazioni escludono il
checkout principale. «Fisiche» indica registrazioni direttamente sotto il
bucket elencato. «Esterne» indica registrazioni fuori dalle due basi. Le
directory temporanee anonime sono escluse.

| Bucket in `/scratch/worktrees` | Directory | Base pubblica | Registrazioni fisiche / logiche / esterne |
| --- | ---: | --- | --- |
| checks--routing-repo | 1 | assente | 1 / 0 / 0 |
| libs--adlimen-activation | 1 | directory | 1 / 0 / 0 |
| libs--adlimen-auth | 4 | directory | 4 / 6 / 0 |
| libs--adlimen-cicd | 12 | directory | 12 / 1 / 1 |
| libs--adlimen-crm | 1 | directory | 1 / 2 / 0 |
| libs--adlimen-experience | 1 | directory | 1 / 3 / 0 |
| libs--adlimen-harness | 1 | directory | 1 / 4 / 1 |
| libs--adlimen-media | 1 | directory | 1 / 1 / 9 |
| libs--adlimen-tasks | 1 | directory | 1 / 0 / 1 |
| libs--adlimen-timesheet | 1 | directory | 1 / 0 / 0 |
| libs--adlimen-tokens | 1 | directory | 1 / 0 / 0 |
| libs--adlimen-workflow | 1 | directory | 1 / 1 / 0 |
| projects--adlimen-infra | 1 | directory | 1 / 42 / 1 |
| projects--app-conta | 1 | directory | 1 / 2 / 0 |
| projects--app-himalaia | 3 | directory | 3 / 276 / 4 |
| projects--app-nutry | 1 | directory | 1 / 1 / 0 |
| projects--app-oracolo | 264 | directory | 264 / 54 / 14 |
| projects--app-ratio | 7 | directory | 7 / 358 / 2 |
| projects--cli-fj | 4 | directory | 4 / 0 / 0 |
| projects--scalabilityscore | 0 | link simbolico | 0 / 0 / 0 |
| services--adlimen-infra | 8 | directory | 8 / 149 / 6 |
| services--limen-assistant | 9 | directory | 9 / 16 / 1 |
| services--orchestra | 45 | directory | 45 / 27 / 0 |
| services--renovate-config | 2 | directory | 2 / 0 / 0 |
| services--thesaurus | 1 | directory | 1 / 3 / 0 |
| services--venator | 1 | directory | 1 / 0 / 0 |

Il main di routing-repo è stato identificato dal common dir Git su scratch.
Il link di ScalabilityScore puntava al bucket omonimo vuoto al momento
della lettura. L'utility rifiuta tale layout e il runbook descrive il
passaggio, sotto fermo, per un link vuoto.

### Creazione, spawn e GC

- Git diretto e l'hook Claude `WorktreeCreate` passano
  `<repo>/.worktrees/<slug>` a `git worktree add`. Il codice Nexus di
  creazione, tentativo e ripresa usa lo stesso percorso.
- Lo spawn versionato e i launcher installati, legacy e tipizzato,
  ricevono il workdir già creato e lo passano al pane e all'agente.
- Il GC e il post-merge risolvono il worktree e verificano che il parent
  risolto sia `<repo>/.worktrees`. Nella fixture con link, sia la
  risoluzione sia l'elenco Git hanno prodotto il percorso fisico. Le
  fixture di bind preservano il nome pubblico, il parent e i puntatori
  Git. Il caso reale nel kernel resta un gate di pre-attivazione.
- Le registrazioni già fisiche o esterne sono inventariate, con i checkout
  riservati ai rispettivi proprietari. Apply richiede
  basi assenti o vuote e senza registrazioni. Sistemi gestisce gli
  esistenti da conservare. I worktree finiti seguono il GC applicabile.
- L'helper installato `scratch-worktree` usa il bucket fisico
  `<parent>--<repo>` e passava il percorso fisico a Git. La versione
  consegnata mantiene la firma e il bucket. Verifica il bind, passa a
  Git il percorso pubblico e restituisce lo stesso percorso a spawn.

## File e diff

| File | Contenuto |
| --- | --- |
| `src/orchestra/worktree_storage.py` | CLI, inventario, fermo verificato, apply e rollback per directory vuote. |
| `src/orchestra/worktree_mounts.py` | Mountinfo, device/inode, bind e smontaggio normale. |
| `src/orchestra/worktree_git.py` | Inventario Git e verifica dei puntatori di entrambe le direzioni. |
| `scripts/scratch-worktree.sh` | Adattatore compatibile con il launcher. |
| `tests/unit/test_worktree_storage.py` | Fixture Linux/Git e simulazione dei cambi di topologia. |
| `docs/runbooks/worktree-storage.md` | Sequenza di attivazione, contratto del checker e ripresa. |
| `proofs/infra-worktree-scratch-20261208-sol/RISULTATO.md` | Inventario, test e consegna alla funzione Sistemi. |

Il diff aggiunge i file sopra. Nel worktree leggere la patch dei file
nuovi con `git diff --no-index /dev/null <file>`. Live esaminato in sola
lettura. I cambi di stato, i checkout rimossi dal collaudo e le interruzioni
simulate appartengono alle fixture.

## Verifiche

- `uv sync --frozen` con Python 3.12.13.
- `ruff format --check` e `ruff check` sui tre moduli e sul test.
- `mypy --strict` sui tre moduli.
- `pytest tests/unit/test_worktree_storage.py -q` ha superato 23 test.
- Dry-run della CLI su Orchestra con scratch reale, in sola lettura.
  Ha riconosciuto i due device e bloccato l'idoneità di apply a causa
  delle registrazioni già presenti. L'inventario nel tempo è variabile.
- Verificati add/status/list/remove con Git reale nelle fixture e
  creazione tramite il backend dell'adattatore. Lo script è stato
  eseguito come subprocess e ha rifiutato la creazione senza bind.
  Verificati percorso registrato,
  puntatori, originali popolati intatti, ripetizione idempotente,
  gate per lane/processo/pane/servizio/container, rollback dopo
  drenaggio e ripresa dopo errore di bind. Verificati anche alias,
  confine mount, identità del device e riuso della base pubblica locale
  con proprietà, permessi e bit setgid preservati dopo rollback.
- `sh -n` sul launcher. `bandit -ll`, `vulture --min-confidence 80` e
  `radon cc -nc --show-closures` sui tre moduli.
- `unshare --user --map-root-user --mount true` è stato rifiutato con
  `Operation not permitted`. I test usano mountinfo e stat reali per il
  controllo del device e un backend simulato per bind/umount. Il collaudo
  kernel del bind e della persistenza richiede una fixture con i privilegi
  di mount in namespace isolata prima di una modifica live.

### Review indipendente

Prima review con Codex `gpt-5.6-sol`, sforzo alto, esito BLOCK. Rilievi
su percorso dell'helper storico, perimetro limitato ai nuovi checkout,
verifica dei puntatori in dry-run, binari privilegiati risolti via PATH
e ricevuta assente. Il primo follow-up ha segnalato che il rollback
risultava pronto anche senza bind con directory popolate, che il
report non verificava i puntatori fisici e che le categorie si
sovrapponevano. Ha chiesto una prova con lo script reale. Il secondo
follow-up ha dato PASS e suggerito di gestire il caso in cui il
repository di test e `/dev/shm` condividono il device. Aggiunto quel
controllo e verificato il riuso della base pubblica dopo rollback.
Il terzo follow-up ha segnalato la perdita dei bit speciali delle nuove
directory. La creazione ora verifica il modo completo prima di pubblicarle.
L'ultimo follow-up ha dato PASS senza rilievi sul diff finale e ha
verificato la regressione setgid nel test mirato. L'esecuzione dei 23 test
è stata effettuata nella lane.

La review indipendente richiesta dal giro 4 ha poi bloccato l'idempotenza di
apply con elementi non registrati e la verifica della base pubblica nascosta
durante rollback. Il diff ora riconcilia gli elementi visibili e usa uno
smontaggio sotto fermo con ripristino immediato del bind quando la base nascosta
non è vuota. Due regressioni mirate coprono i casi; il task non consente una
seconda review di questa lane, quindi la PR resta WIP.

## Attivazione per Sistemi

1. Predisporre una fixture Linux isolata con privilegi di mount nella
   sola namespace di prova. Ripetere add/status/list/remove da percorso
   pubblico, controllo di mountinfo, gate di attività, rollback e riavvio.
2. Integrare il checker di attività documentato nel runbook con le fonti
   di ammissione e ripresa Nexus, processi, pane, servizi e container.
   Il repository consegna il contratto e il gate. Il checker di produzione
   e la configurazione persistente appartengono a Sistemi.
3. Ripetere il censimento sotto fermo. Scegliere una base pubblica e un
   bucket assenti o vuoti, senza registrazioni. Per repository con dati
   o link, eseguire il passaggio separato di Sistemi e ripetere dry-run.
4. Eseguire apply e verificare report, puntatori Git, status, add/remove e
   GC in dry-run su una fixture. Attivare l'helper aggiornato per il
   repository e rendere obbligatoria la presenza del bind esatto prima
   di riaprire i consumer.
5. Se l'operazione si interrompe, mantenere il fermo e ripetere dry-run.
   Per rollback, disabilitare il rimontaggio automatico, drenare i
   checkout attraverso la procedura applicabile e verificare che
   entrambe le basi siano vuote e senza registrazioni.

Regola proposta per i task orchestrati. Se il file del task è aggiornabile
durante la lane, rileggerlo prima di stabilizzare il diff per la review.
