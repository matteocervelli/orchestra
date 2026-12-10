# Gestione agenti · canali Slack, consegne e notifiche

Stato: bozza del **10/12/2026**. Issue: da aprire (bozza in `proofs/atrium-gestione-agenti-backend-spec-20261210-fable/ISSUE.md` della cartella di lavoro di Orchestra).

Spec figlia della spec madre Nexus `docs/specs/2026-12-10-atrium-gestione-agenti-backend.md` (ramo `docs/gestione-agenti-backend-spec-20261210-fable`, requisiti NX-11 e NX-12). Collegata alla spec Atrium `docs/specs/2026-12-10-gestione-agenti-backend-atrium.md` (tabella `agent_channel_bindings`). Estende `docs/specs/2026-11-25-project-control-slack-agent.md`, non la sostituisce.

Riferimenti di codice: `main` locale `a09b60a`. Attenzione: `origin/main` è `1af17f6`, nove commit indietro; `src/orchestra/project_control/slack_bridge.py` non è su `origin/main`.

## Autorità approvata

Orchestra possiede le app Slack e il publisher. Non è l'autorità di stato: lo stato di sessioni ed esecuzioni è di Atrium, l'avvio e la capacità sono di Nexus (`docs/architecture.md:7-13`). Questa spec non cambia quel confine: Orchestra esegue comandi Slack ricevuti da Nexus e restituisce ricevute.

## Cosa chiede il mockup

- Pannello Assumi/Modifica: aggiungere e togliere canali, «Crea il canale se non esiste e invita il bot Nexus».
- Impostazioni · Slack: workspace, bot collegato e da quando, permessi, tabella canale → agente → «Legge e risponde» oppure «Solo consegne».
- Dettaglio esecuzione: «Apri il risultato in Slack».
- Impostazioni · Generale e Notifiche: silenzio notturno, messaggio diretto al titolare su errore, avviso su esecuzione lunga.

## Cosa esiste

| Bisogno                                         | Esiste                                                                                                                                                                                              | Manca                                                                                |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| App e credenziali                               | `slack-app-adlimen-notify` e `slack-app-limen` (`src/orchestra/slack_api.py:19-20`)                                                                                                                 | Nessuna app chiamata «Nexus»: quale app è il «bot Nexus» del mockup non è verificato |
| Pubblicazione                                   | Sink con instradamento per tipo, risoluzione dei nomi da `scratch/slack/channels.json`, 1 messaggio al secondo per canale, nuovi tentativi (`bin/slack_sink.py:77`, `:134`, `:203-229`, `:255-280`) | Instradamento per agente letto da Atrium invece che da file                          |
| Permalink                                       | `chat.getPermalink` (`bin/slack_sink.py:285-295`)                                                                                                                                                   | Permalink salvato nella ricevuta di consegna                                         |
| Ingresso                                        | Comando fisso in un thread configurato, ammesso da Nexus (`src/orchestra/project_control/slack_bridge.py:300`, `slack_runtime.py:274`)                                                              | Messaggio libero in un canale associato a un agente                                  |
| Perimetri                                       | `slack_channels` per ruolo (`src/orchestra/orchestra_permissions.py:13`, `:25`, `:78`)                                                                                                              | Perimetro derivato dalle associazioni salvate                                        |
| Canale del CMO                                  | Associazione configurata a mano per il pilota (prove in `proofs/nexus-primo-turno-consegna-20261209/PRECONFIG-CMO.md`)                                                                              | Associazione creata dal Salva                                                        |
| Creazione canale e invito                       | Nessuna chiamata `conversations.create`, `conversations.invite`, `conversations.join` nel codice                                                                                                    | Tutto                                                                                |
| Silenzio notturno, messaggi diretti di notifica | Nulla                                                                                                                                                                                               | Tutto                                                                                |

Il listener in uso `bin/orchestra_slack_service.py` non è nel repository (`scripts/export_project_control_slack.py:16`): va portato sotto controllo di versione prima di estenderlo.

## Requisiti

- REQ-01 · Allineamento canali. Comando `channels.align` (CLI `orchestra slack channels align`, stessa funzione chiamata da Nexus): riceve `assistant_id`, workspace, elenco `{name, mode, create_if_missing}`. Per ogni canale: risolve l'id; se manca e `create_if_missing` è vero lo crea; invita il bot; restituisce `{name, channel_id, state: active|failed, error_code}`. Ripetibile senza effetti doppi.
- REQ-02 · Niente creazione implicita. Senza `create_if_missing` un canale inesistente dà `failed` con `channel_not_found`; un canale privato dove il bot non è membro dà `bot_not_in_channel`. Nessun tentativo di entrare da solo in canali privati.
- REQ-03 · Instradamento in ingresso. Un messaggio in un canale `read_reply` associato viene inoltrato a Nexus con workspace, canale, thread, autore e testo; Nexus decide se avviare l'esecuzione. In `deliver_only` i messaggi non vengono inoltrati. I messaggi del bot stesso sono ignorati.
- REQ-04 · Ricevuta con permalink. Ogni consegna completata riporta a Nexus `channel_id`, `ts` e `permalink`; la stessa chiave di consegna non pubblica due volte (riuso della riconciliazione già provata per il CMO).
- REQ-05 · Silenzio notturno. Il publisher non decide la fascia: pubblica solo le consegne che Nexus gli rilascia. Deve però accettare `not_before` e non anticipare.
- REQ-06 · Messaggio diretto al titolare. Tipo di consegna `direct` verso l'utente Slack del titolare configurato in Atrium; stesso percorso di ricevuta e deduplica.
- REQ-07 · Panoramica. Comando di sola lettura `slack.overview`: workspace, app usata, data di collegamento, permessi effettivi dell'app. Alimenta Impostazioni · Slack.
- REQ-08 · Perimetri. Il controllo `Slack channel outside role scope` usa le associazioni attive lette da Atrium tramite Nexus; l'elenco statico resta come ripiego a funzione spenta.
- REQ-09 · Segreti. Token delle app solo dall'archivio già in uso; mai in ricevute, log o risposte.
- REQ-10 · Funzione spenta di default (`ORCHESTRA_AGENT_CHANNELS_ENABLED`); il percorso del CMO già provato resta invariato.

## Decisioni aperte

- **Quale app è il «bot Nexus»** e se riceve i permessi Slack di gestione dei canali pubblici e privati. Senza quei permessi REQ-01 può solo invitare in canali esistenti. Raccomandazione: una app dedicata agli agenti, distinta da quella delle notifiche di sistema.
- **Canali privati**: la creazione dal pannello produce canali pubblici o privati? Raccomandazione: privati, con il titolare invitato.

## File Manifest

| File                                                             | Change                                                                          |
| ---------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| `src/orchestra/slack_channels.py`                                | new — allineamento, creazione, invito                                           |
| `src/orchestra/slack_api.py`                                     | edit — chiamate `conversations.*`, selezione dell'app                           |
| `bin/slack_sink.py`                                              | edit — `not_before`, tipo `direct`, permalink in ricevuta                       |
| `bin/orchestra_slack_service.py`                                 | new nel repository — listener oggi fuori versione, con instradamento per canale |
| `src/orchestra/orchestra_permissions.py`                         | edit — perimetro dalle associazioni                                             |
| `tests/test_slack_channels.py`, `tests/test_slack_sink_quiet.py` | new                                                                             |
| `docs/guides/agent-channels.md`                                  | new                                                                             |

## Validazione

Prove mirate con Slack simulato: canale esistente, canale creato, canale privato senza bot, ripetizione dello stesso comando, messaggio in `deliver_only` non inoltrato, consegna con `not_before` futuro non pubblicata, risposta Slack persa con una sola pubblicazione. Nessuna prova sul workspace reale senza via libera.

## Esclusioni

Più workspace; modifica dei permessi dell'app da codice; pianificazione o stato delle esecuzioni.
