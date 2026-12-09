# Percorsi delle lane, storie e board in Atrium

Specifica operativa per Orchestra, 9 dicembre 2026. Obiettivo: ogni lavoro entra come storia, sceglie un percorso, produce la prova prevista e termina con verifica. Questa è una specifica: non modifica launcher, Orchestra o Atrium. Le parti marcate come proposta non sono da leggere come capacità già attive.

## 1. Inventario verificato

Il catalogo portabile delle skill è la base del nuovo contratto; gli adapter dei singoli harness restano livelli di compatibilità e non sono fonti normative. I costi sotto sono stime operative, non promesse di token.

| Skill | Ingresso | Uscita | Costo tipico |
|---|---|---|---|
| `map-codebase` | Repo esistente, area o refresh | Mappe in `docs/codebase/` e `INDEX.md`; verifica mapper | Alto una volta per repo; basso per area |
| `spec` | Scope approvato/issue, mappe e fonti | Spec decision-complete in `docs/specs/`; non codice | Medio-alto, perché legge issue, mappe, superfici e alternative |
| `implementation` | Spec approvata, manifest e mappe | Worktree, implementazione TDD, test, review e handoff | Alto; più fasi |
| `fix` | Bug con causa confermata, opzionalmente issue | Worktree, fix minimo, regressione e review | Medio |
| `quick` | Ritocco piccolo e delimitato | Edit minimo e verifica stretta; escalation se cresce | Basso |
| `story` | Scope approvato/problema già validato | Storie/issue con criteri, dipendenze e DoD; verifica INVEST | Basso per storia, medio per decomposta |
| `goal` | Non risulta nel catalogo portabile verificato | Nessun contratto disponibile; non usarla come percorso | N/A |

Fonti dell’inventario: le definizioni canoniche `map-codebase`, `spec`, `implementation`, `fix`, `quick` e `story` nel catalogo portabile delle skill. Le copie degli adapter sono state usate solo per verificare la compatibilità.

Oggi `scripts/spawn.sh` accetta le opzioni `--worker` e `--handoff` prima dei sei argomenti posizionali `slug tool model effort workdir task-file`, costruisce un prompt comune e avvia la lane in una finestra tmux. Registra log ed exit receipt. Fonte: `scripts/spawn.sh` in questo repository.

## 2. Scelta del percorso

Il servizio applicativo Nexus sceglie il percorso alla creazione della storia, usando la tabella seguente. Il PM può correggere la scelta solo prima dell’avvio della lane; la correzione deve restare nel record della storia con autore e motivo. La decisione canonica sta nel campo fisso `percorso` della storia, che Nexus passa all’adapter di esecuzione Orchestra e proietta tramite l’API documentata di Atrium.

| Tipo di lavoro | Percorso | Regola |
|---|---|---|
| Funzione nuova o comportamento multi-superficie | `story → map-codebase → spec → implementation → review → deploy → verify` | Usa `implementation`; prima mappa se il repo non ha mappe affidabili |
| Correzione con causa nota | `story → fix → review → deploy → verify` | Usa `fix`; se la causa non è provata, passa a diagnosi prima del fix |
| Ritocco locale, testo o config semplice | `story → quick → verify` | Usa `quick` solo se resta piccolo e senza contratto condiviso |
| Migrazione, schema, dipendenze o confini tra sistemi | `story → map-codebase → spec → implementation → review → deploy → verify` | È sempre percorso completo; aggiunge piano di rollback |
| Analisi, causa ignota o decisione | `story → map-codebase/diagnose → decisione` | Nessun codice finché l’analisi non produce una decisione o un handoff |

Il PM sceglie il tipo della singola lane quando scrive la storia; Nexus controlla la classificazione e può rifiutare un percorso troppo corto prima di chiamare Orchestra. La regola è coerente con i contratti canonici delle skill `fix`, `quick` e `implementation`.

## 3. Storie a costo ridotto

Nexus prepara la storia per il PM; il PM approva una storia per ogni lane. Il formato è fisso, senza prosa:

```yaml
id: ORC-YYYYMMDD-NN
titolo: "verbo + risultato"
repo: "nome repo"
lane: "nome lane"
tipo: nuova|correzione|ritocco|migrazione|analisi
percorso: "story → ... → verify"
problema: "una frase"
persona: "ruolo o utente interessato"
as_is: "situazione osservata prima del lavoro"
risultato: "una frase osservabile"
valore: "beneficio atteso in una frase"
scope: ["...", "..."]
non_scope: ["..."]
dipendenze: ["...", "..."]
prove: ["test/comando/evidenza", "..."]
criteri: ["condizione osservabile", "..."]
owner: PM|lane|revisore|Sistemi
stato: storia_pronta
```

Una storia è finita per ruolo quando:

- PM: formato completo, scope/non-scope, percorso e prove accettabili; card creata.
- Lane: output del percorso prodotto, test locali stretti verdi o blocco documentato; receipt collegato.
- Revisore: verdict e finding con file/prova; nessun finding critico o importante non assegnato.
- Sistemi: deploy/rollback eseguito secondo piano e prova di salute registrata.

Questo formato rappresenta esplicitamente persona, valore, AS-IS, dipendenze, criteri e definizione di finito richiesti dal contratto `story`, ma li mantiene brevi. Una lane non riceve task libero: riceve storia, percorso e prova.

## 4. Board Atrium

L’inventario del repository Atrium non trova un progetto letterale `HQ`, ma documenta una board Orchestra in `docs/guides/orchestra-board.md` e i relativi componenti in `apps/webapp/src/features/orchestra/board/`. La board legge work-item snapshot, filtri per repo/stato e card con dettaglio: questa è la superficie da riusare, non una seconda board. La disponibilità effettiva di questi file sul branch Atrium destinato al deploy resta un prerequisito da verificare.

Gli stati visibili del percorso diventano status canonici del work item, con label italiane:

| Stato board | Chi lo sposta | Prova minima |
|---|---|---|
| Storia pronta | Nexus/PM | YAML completo e card creata |
| Specifica pronta | PM | link alla spec e manifest |
| In lavoro | Nexus all’avvio della lane Orchestra | spawn receipt e percorso |
| In revisione | Lane | diff stabile, test stretti e receipt |
| Unita | Nexus/PM | commit/PR integrato |
| In produzione | Sistemi | deploy receipt e health check |
| Verificata | PM + Sistemi | criteri della storia verificati; link a prova |
| Bloccata | chi rileva il blocco | motivo, owner e prossimo evento |

Il card mostra sempre `id`, repo, lane, tipo, percorso, owner, issue/PR, worktree, prove e ultimo evento. L’azione di cambio stato passa dal servizio applicativo Nexus; UI, CLI, API e MCP sono adapter sottili dello stesso servizio e applicano gli stessi permessi. Nexus persiste lo stato soltanto attraverso l’API documentata di Atrium con una service key dedicata, mai attraverso il database o file condivisi. Orchestra emette ricevute ed eventi di esecuzione ma non diventa autorità dello stato.

La board Atrium esistente usa già il modello di work item Orchestra; non si crea `HQ`. Se il filtro “HQ” serve come vista, sarà un filtro salvato `repo=orchestra`/`lane` e non un nuovo progetto o schema. Questo evita di confondere i progetti commerciali e i task: Atrium documenta `project_id` sui task e la board Kanban dei task in `docs/user-guide/features/tasks.md`, mentre il Kanban progetti ha una pipeline diversa in `docs/user-guide/features/projects.md` e `apps/webapp/src/routes/projects.kanban.tsx`.

**Correzione di provenienza e stato.** La board di Atrium è una superficie da riusare, non una prova che il contratto eventi sia già operativo. La ricerca dell'8 dicembre rileva che oggi esistono più proiezioni dello stato e che alcune capacità Nexus/board sono spente o non collegate. Quindi: il work item e la card restano il modello operativo desiderato; Atrium è l'autorità dello stato attivo quando il contratto di eventi sarà consegnato; fino ad allora ogni campo va marcato come snapshot/proiezione e non come fonte autonoma. Il passaggio canonico proposto è `evento Orchestra → servizio Nexus → API documentata Atrium → vista board`.

## 5. Contratti presi dal confronto storico

Il piano iniziale del 16 ottobre aveva già deciso Orchestra come repository dedicato eseguito da Nexus, Atrium come superficie e il percorso SDLC completo. Il confronto Paperclip ha poi fissato un confine: adottare i concetti di board, governance, budget, heartbeat e adapter, ma non il suo database, dominio multi-company o UI come core di Nexus. HQ ha aggiunto tre regole operative utili: modelli di lavoro con definizione di finito, consegna standard e policy unica per azioni sensibili. Queste regole sono compatibili con questa specifica, ma la loro implementazione è ancora proposta.

Non si reintroducono nel percorso: un progetto chiamato HQ, una seconda board, un secondo orchestratore o un catalogo generico senza prova. La definizione di finito resta per ruolo; va solo resa eseguibile dal contratto della storia, dal receipt e dagli eventi di stato.

## 6. Disegno della modifica a `spawn.sh`

Non implementata in questa fase. Disegno:

1. Aggiungere l’opzione esplicita `--percorso <enum>` tra le opzioni iniziali, prima dei sei argomenti posizionali; valori ammessi: `story-map-spec-implementation`, `story-fix`, `story-quick`, `story-analysis`.
2. Validare l’enum prima di aprire tmux. Un valore presente ma sconosciuto termina con errore leggibile. L’assenza resta valida per i caller legacy e viene registrata come `legacy`; i nuovi dispatch Nexus devono sempre passare l’opzione e Nexus rifiuta prima dello spawn una nuova storia che ne sia priva.
3. Passare alla lane sia il task file sia una riga di prompt strutturata: `PERCORSO_CANONICO=<...>`; il task file resta la fonte dei campi della storia.
4. Scrivere il percorso nel record spawn/receipt; Nexus consuma l’evento e aggiorna la card tramite l’API Atrium, senza duplicare la logica di stato nel launcher.
5. Mantenere invariati slug, modello, effort, workdir, `--read-only`, log, exit receipt, Slack e la dispatch path esistente.

## 7. Introduzione

1. Applicare il formato alle nuove lane Nexus di oggi; Nexus controlla classificazione e storia prima dello spawn e aggiorna la card tramite Atrium.
2. Aggiungere il passaggio `--percorso` a `spawn.sh` e collegare il campo al board Orchestra in Atrium.
3. Usare una lane Nexus reale per provare tutti gli stati e la verifica finale; correggere solo le lacune osservate.
4. Estendere agli altri progetti, uno alla volta, con la stessa storia minima e senza migrare subito lo storico.

Nexus resta la priorità: lo storico viene visualizzato come legacy; il nuovo percorso vale per le lane nuove finché il PM non approva la conversione.

## 8. Decisione chiusa il 9 dicembre 2026

Matteo ha deciso il 9/12/2026:

- la specifica è obbligatoria solo per funzioni nuove e migrazioni;
- per una correzione basta la causa provata;
- per un ritocco bastano la storia e una verifica stretta.

La domanda aperta sulla specifica per le correzioni è quindi chiusa. Il filtro HQ resta una vista/alias della board Orchestra, non un progetto nuovo; il deploy receipt porta a `In produzione` e l’health check contribuisce a `Verificata`. Queste sono decisioni registrate, non raccomandazioni.

## 9. Fonti uniche del percorso

Il contratto operativo va letto insieme a `docs/specs/percorsi-lane-confronto.md`, che registra le decisioni storiche, distingue capacità presenti e proposte e identifica le fonti esterne per nome. La prova di consolidamento è conservata in `proofs/orchestra-percorsi-lane-spec-20261209-luna/RISULTATO.md`.

## Fonti principali

- Skill e percorsi: contratti canonici `map-codebase`, `spec`, `implementation`, `fix`, `quick` e `story` nel catalogo portabile.
- Launcher Orchestra: `scripts/spawn.sh` in questo repository.
- Board Atrium: `atrium:docs/guides/orchestra-board.md` e `atrium:apps/webapp/src/features/orchestra/board/`.
- Modello task/progetti Atrium: `atrium:docs/user-guide/features/tasks.md`, `atrium:docs/user-guide/features/projects.md` e le route Kanban nello stesso repository.
- Confini applicativi e quattro superfici: istruzioni globali Ad Limen, richiamate come vincolo architetturale e non come percorso locale.
- Confronto Paperclip/Nexus: `nexus:docs/paperclip-vs-nexus.md`, `nexus:docs/development/nexus-vs-paperclip.md` e ADR 0001–0002 nel repository Nexus.
- Ricerca HQ e piani Nexus dell’8 dicembre: evidenze archiviate nel record di consolidamento del 9 dicembre, riassunte in `docs/specs/percorsi-lane-confronto.md`.
