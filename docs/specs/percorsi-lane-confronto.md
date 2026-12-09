# Confronto storico dei percorsi delle lane

Confronto preparato il 9 dicembre 2026 per verificare che la specifica attuale non perda decisioni già prese. “Già fatto” indica un artefatto o una capacità osservata; “proposto” indica un disegno non ancora consegnato.

## Fonti e cosa mostrano

| Fonte | Data | Cosa proponeva o registrava | Cosa risulta fatto davvero |
| --- | --- | --- | --- |
| `tasks/orchestra-plan-issues.md` e piano P0–P5 richiamato | 16 ottobre | Repository Orchestra dedicato, Orchestra come dipendente di Nexus, issue per risultato verificabile, Atrium come superficie; il piano non autorizzava a riprendere automaticamente vecchie attività. | Il repository e la pipeline `spawn → lane → revisione → GO → merge` esistono; il piano storico è solo parzialmente attuato e non va trattato come backlog corrente. |
| `tasks/orchestra-system-design.md` e `orchestra-system-design-r2.md` | 16 ottobre | SDLC a due livelli: classificazione, issue, specifica/display, assegnazione, implementazione, controllo frontend, revisione e ciclo di correzione; Orchestra come repository separato; CLM da valutare senza decisione prematura. | La pipeline locale, le skill e le pagine di display esistono; il diagramma completo e il sistema a due livelli non sono un contratto implementato. |
| `tasks/software-factory-proposta-fable.md` | 15 novembre | Ruoli di fabbrica, cadenze, alert con titolare, qualità e manutenzione; distinzione fra CTO, PM e Sistemi. | Ruoli, task e ricevute sono presenti in parte; non esiste ancora un unico catalogo di scope, policy e cadenze applicato da tutte le lane. |
| `scratch/ricerca/hqforwork-20261206.md` | 6 dicembre | Worker riutilizzabili con definition of done, handoff corto, policy per azioni sensibili, scope per ruolo, review graduata e costo per lane. | Task file, skill, worktree, receipt e checkpoint coprono parte del bisogno; template worker, handoff uniforme, risk gate e costo per lane restano proposte. |
| `scratch/ricerca/proposte-nexus-atrium-20261206.md` | 6 dicembre | Una sola fonte attiva: Git per contratti, Atrium per stato, Nexus per esecuzione, Orchestra per sviluppo; eventi verso Atrium e congelamento del porting dormiente. | La decisione architetturale e il board layer sono documentati; il contratto eventi e la sostituzione delle proiezioni su file non sono completati. |
| `proofs/nexus-capacita-piano-20261208/PIANO.md` | 8 dicembre | Prima capacità: sync compito/canvas/board con idempotenza e una fonte; il contratto board non era ancora noto a Nexus. | Piano preparato, nessuna lane lanciata secondo il documento. |
| `proofs/nexus-piano-passaggio-20261208/PIANO.md` | 8 dicembre | Accensione controllata di capacità Nexus/Atrium e prova del percorso di assunzione, con limiti espliciti. | Piano di passaggio; non è prova che tutte le capacità siano attive. |
| `nexus/docs/paperclip-vs-nexus.md`, ADR 0001–0002 | 22 aprile, aggiornato nel repository Nexus | Paperclip come riferimento: board, governance, budget, heartbeat e adapter sì; database, dominio e prodotto Paperclip no. | La decisione “pattern sì, core no” è registrata; la board interna è architettura accettata, ma le primitive sono ancora da consegnare progressivamente. |
| Transcripts locali cercati per `orchestra-plan`/`sdlc` | storico, date non sempre esposte nel nome | Confermano richieste e decisioni riportate nei task; i transcript non sono la fonte canonica quando esiste una pagina o una specifica. | Nessun nuovo requisito affidabile emerso oltre ai documenti sopra; alcuni risultati erano di altri progetti e sono stati esclusi. |

## Matrice idea × fonte

Legenda: **prendo** = entra nel contratto; **già c'è** = esiste come capacità o decisione verificata; **scarto** = non entra per duplicazione, rischio o fuori scope. “Parziale” indica che il concetto esiste ma non è ancora una garanzia eseguibile.

| Idea | Specifica iniziale Orchestra | HQ | Nexus / Paperclip / altri | Specifica attuale | Esito e motivo |
| --- | --- | --- | --- | --- | --- |
| Storia con risultato, confini, dipendenze e prove | già c'è | prendo risultato osservabile | Paperclip usa issue come unità; sistemi coding collegano card a workspace e diff | già c'è | **prendo**: è il minimo comune per evitare task liberi. |
| Percorso deciso prima della lane | già c'è | parziale | i sistemi coding mostrano workflow, ma non il contratto Orchestra | già c'è | **prendo**: resta la decisione canonica nel campo `percorso`. |
| Mappa/spec prima di cambiamenti strutturali | già c'è | non dichiarato | SDLC del 16 ottobre e skill `map-codebase`/`spec` | già c'è | **prendo**: obbligatoria per nuova funzione e migrazione, non per fix provato. |
| Worker/template riutilizzabile con definition of done | non esplicito | prendo | Paperclip ha skill e routines; gstack/Superset hanno ruoli/workflow, ma non sono adottati | parziale | **prendo come proposta**: prima definire formato e prova, poi catalogo. |
| Handoff con stato, prova, prossimo passo e “non rifare” | checkpoint e receipt | prendo | Nexus conserva run/sessione; Paperclip riprende heartbeat | parziale | **prendo**: uniformare senza sostituire i receipt esistenti. |
| Definizione di finito per ruolo | già c'è | prendo | Paperclip governa approvazioni e stati; software factory distingue ruoli | già c'è | **prendo e rafforzo**: ogni avanzamento deve avere prova minima. |
| Board unica con card, filtri e stato | già c'è come board Orchestra/Atrium | prendo visibilità | Paperclip board layer è riferimento; proposta Nexus dice Atrium autorità | già c'è come modello, parziale come integrazione | **prendo** una sola board; **scarto** HQ come progetto separato. |
| Stato attivo in Atrium via API/eventi | non ancora | non dichiarato | proposta 6 dicembre; piano 8 dicembre richiede contratto eventi | la versione precedente era troppo assertiva | **correggo**: è target; gli snapshot locali non sono fonte autonoma. |
| Orchestratore separato in Nexus | Orchestra dipendente di Nexus | bot persistenti | ADR Paperclip: pattern interno, non adozione del prodotto | Nexus resta confine | **prendo** separazione dei ruoli; **scarto** secondo orchestratore e database Paperclip. |
| Ruoli, scope e titolare dell'alert | organigramma e PM/Sistemi | prendo | Paperclip `reportsTo`, hiring e budget; Nexus agent registry parziale | ruoli presenti, scope da completare | **prendo** scope e titolare espliciti; non duplicare registri. |
| Review graduata per rischio | review nel percorso | prendo | Paperclip approval gate; sistemi coding offrono review/PR | review prevista, rischio non formalizzato | **prendo come correzione proposta**; non blocca questa specifica finché non c'è policy. |
| Costo e concorrenza per lane | token e cap nel piano iniziale | prendo | Paperclip cost events/budget; Nexus budget parziale | non è nel contratto | **prendo come residuo**: utile, ma non inventare misure finché non sono registrate. |
| Approvazioni per merge, release, dati sensibili | GO e approvazioni | prendo policy esplicita | Paperclip approvals; regola quattro superfici | approvazioni implicite in più punti | **prendo** una policy unica in futuro; **scarto** approvazione generica senza prova. |
| Worktree isolato e collegamento card→diff→receipt | già c'è | sync/conflitti coperti | Conductor, Superset e Vibe Kanban lo rendono visibile | già c'è parzialmente | **prendo** la tracciabilità; non adotto quei prodotti. |
| Revisione esterna automatica | presente in alcuni percorsi storici | non dichiarato | Paperclip non dimostra qualità automatica; task coding la distinguono | non necessaria al contratto | **scarto come requisito implicito**: review e approvazione restano passaggi espliciti. |

## Decisioni già prese che la specifica aveva perso o rischiava di contraddire

1. **Orchestra resta un repository e non diventa il database o il modulo operativo di Nexus.** Il piano iniziale lo stabiliva; la proposta recente ribadisce di congelare il porting dormiente finché non produce valore verificato.
2. **Atrium è la superficie e l'autorità dello stato attivo, ma solo tramite un contratto documentato.** Dire che la board “usa già” lo stesso modello non dimostra che sincronizzazione ed eventi siano operativi.
3. **Paperclip è una fonte di pattern, non una dipendenza né un secondo prodotto.** Board layer sì; database, dominio multi-company e copia 1:1 no.
4. **La definizione di finito è per ruolo e richiede prova.** Non basta che la lane termini o che un agente dichiari completato.
5. **Le storie non sono prosa libera.** Il formato minimo, il percorso e le prove sono parte dell'intake; il template worker va eventualmente costruito sopra questo contratto, non al suo posto.
6. **La pipeline vera è più stretta del disegno storico.** Oggi sono verificabili spawn, lane, review, GO e merge; la classificazione autonoma, il passaggio completo Nexus e la board event-driven sono ancora target.

## Correzioni applicate alla specifica attuale

- Separata la capacità presente dalla proposta: board e contratto eventi non vengono più presentati come equivalenti.
- Aggiunta la regola `evento Orchestra → API documentata Atrium → vista board`; vietato usare file condivisi o database come integrazione.
- Registrato il confine Paperclip: pattern di board/governance sì, core e database no.
- Aggiunto il raccordo con worker template, handoff, policy sensibili e review per rischio come proposte successive, senza farle passare per implementate.
- Aggiunte le fonti Nexus e le ricerche del 6–8 dicembre alla specifica.

## Limiti della ricognizione

La ricerca è stata locale e read-only. Alcuni transcript non erano pertinenti o non offrivano una data leggibile; le pagine di HQ e i confronti esterni descrivono capacità dichiarate, non prove di produzione Orchestra. Non sono state eseguite installazioni, modifiche a servizi o ricerche esterne aggiuntive. Nessun dato cliente è stato usato.
