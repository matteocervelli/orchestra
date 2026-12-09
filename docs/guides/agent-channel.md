# Canale Slack dell’agente da Atrium

Atrium presenta il clic a Matteo e invia a Orchestra una richiesta verificabile.
Orchestra associa il canale via ID. Notify verifica il workspace e gestisce gli
inviti. CLI, API e MCP chiamano `AgentChannelService.execute` con lo stesso
bearer Tessera e la stessa attestazione Atrium. L’associazione e le ricevute
risiedono nel journal del runtime Orchestra, accessibile solo tramite il servizio.

## S1 · identità propria del CMO

Il BFF Atrium usa la stessa route `POST /v1/agent-channels/ensure`, gli stessi
header e il grant Tessera `agent-channel.bind`. Il body S1 è
`{"agent":"cmo","mode":"provision-identity","revision":"card-v1"}`. La revisione
è l'identificatore immutabile della scheda approvata. Il verificatore della prova
deve restituire, dalla stessa attestazione autenticata, l'evento, l'attore, il
comando esatto con revisione e una `ApprovedCard` con `display_name` e
`icon_sha256` SHA-256 esadecimale. Atrium ricava nome e digest dalla scheda
approvata lato server. Il browser invia il clic. Il body verso Orchestra accetta
solo agente, modalità e revisione. L'asset va risolto dal runtime tramite il
digest da una fonte approvata, verificando i byte prima di mutare Slack.

Il clic e il rollback S1 rispondono 202 quando il lavoro è accodato o in
compensazione. Il replay autenticato, con la stessa richiesta oppure una nuova
attestazione per la stessa revisione, restituisce la stessa ricevuta e uno
snapshot dello stato. Gli esiti `committed` e `rolled_back` rispondono 200
anche se la configurazione di ruolo è cambiata dopo l'ammissione.
La ricevuta riporta workspace, canale, revisione, app ID, bot ID e passi
attestati quando disponibili. `pending_step` segnala una scrittura dall'esito
incerto. I dati della scheda e le prove di autenticazione sono assenti da
ricevute e messaggi della coda. La fixture
[`atrium-cmo.json`](../../tests/fixtures/agent_channel/atrium-cmo.json) mostra
per il PM Atrium la corrispondenza tra richiesta BFF, output del verificatore e
configurazione di ruolo. API, MCP e CLI condividono la stessa semantica. La CLI
esce con 0 anche su accettazione asincrona.

La modalità precedente continua ad accettare il payload `name` nella
composizione legacy. Una composizione S1 richiede `provision-identity` con
revisione per un nuovo clic CMO e risponde `identity_revision_required` al
vecchio body CMO. Il rollback mantiene il body precedente con un'attestazione
distinta che autorizza quella ricevuta. I vecchi journal restano leggibili.
La stessa revisione annullata conserva la ricevuta terminale. Una nuova
revisione richiede la compensazione della precedente identità S1 prima di
poter creare la successiva.

### Composizione S1 e prova

1. Atrium deve collegare al clic Canale il proprio BFF autenticato, emettere la
   prova per il payload S1 e fornire al verificatore Orchestra i campi della
   scheda approvata della fixture. La route Orchestra del candidato resta il
   confine previsto. Nel checkout Atrium consultato manca l'integrazione con
   questa route e con l'attestazione S1.
2. Il runtime deve risolvere la voce `ruoli.cmo.slack_agent_channel` nella
   configurazione fidata `ruoli.yaml`, con `workspace_id` e `channel_id`
   attestati. Orchestra richiede corrispondenza con la mappa fidata del
   workspace e verifica via ID che il canale sia `marketing`, attivo e locale.
   Il file operativo consultato manca della voce del CMO. Serve l'attestazione
   del mapping prima di comporre il worker.
3. Collegare `IdentityQueue.enqueue` alla coda del dispatcher esistente e
   registrare `AgentChannelService.process_identity` come handler di workflow.
   Il job porta solo `workspace_id`, `receipt` e `action`. La chiave stabile
   `agent-channel:<workspace_id>:<receipt>:<action>` consente la deduplica
   dell'ammissione e la riconsegna del lavoro incompleto. Il dispatcher deve
   riconsegnare o permettere il retry della stessa chiave in caso di errore
   recuperabile, preservando la ricevuta. Dopo un restart del consumer,
   `resume_identity_dispatch` risottomette i riferimenti aperti dal journal
   per recuperare un'interruzione tra ammissione e ack. Il dispatcher Nexus
   ispezionato gestisce `orchestra.task` con task file e child di coding.
   Manca la registrazione di un handler applicativo per questo messaggio.
4. Comporre `AgentChannelService` con `queue` e `identity` nello stesso host
   del journal, dopo l'attestazione del provider al punto successivo. Il
   trasporto Slack operativo per Notify è quello di `bin/slack_api.py`.
   `NotifySlack` accetta il trasporto dell'host per le riletture di identità,
   workspace, canale e membri. L'adapter di lifecycle deve usare il percorso
   Slack consentito per invito e rimozione. Il servizio S1 risponde `disabled`
   senza entrambe le dipendenze. Con un provider che non supera il controllo
   preliminare il worker risponde `provider_unattested` prima di ogni nuova
   scrittura e conserva la ricevuta. Il controllo copre i passi diretti
   rimanenti e l'intero percorso inverso quando si sta creando l'identità.
   In compensazione copre tutti i passi inversi ancora da eseguire.

Il lock già usato dal journal serializza gli effetti e la compensazione per
workspace. La ricevuta deriva da tenant, workspace, agente e revisione.
Lo stesso ID evento legato a un'altra richiesta o la stessa revisione con
metadati diversi produce `receipt_conflict`. Prima di ogni effetto il journal
registra l'intento. Un esito ignoto ferma il workflow finché una rilettura
autenticata del provider dimostra che proprio quell'intento ha avuto effetto.
Una prova riporta ricevuta, passo, workspace, canale e identità Slack
pertinenti. Nome coincidente e sola presenza del bot in canale sono evidenze
insufficienti. La compensazione ritira il binding S1, poi rimuove l'invito,
disinstalla e cancella l'app secondo i soli passi attestati, in ordine inverso.
La compensazione usa il canale registrato nella ricevuta. I controlli Notify
sul canale servono per la rimozione dell'invito. Disinstallazione e
cancellazione di oggetti propri possono procedere quando l'invito manca o è
già compensato, anche se la configurazione di ruolo o il canale sono cambiati.
La prova del provider deve confermare proprietà e stato dell'oggetto in
compensazione. `#marketing` e i bot preesistenti sono esclusi dagli oggetti
di compensazione.

I test sintetici attraversano il body del BFF, attore e permesso simulati,
coda, worker e journal SQLite. Il provider fake registra il nome e verifica i
byte dell'icona, produce un'app e un bot distinti e usa il fake Notify per la
membership. Una prova ritarda l'effetto visibile dell'invito dopo un timeout:
senza rilettura della membership il binding resta assente, anche dopo aver
riconciliato l'intento. Con membership riletta il worker conclude `committed`.
Un altro test interrompe l'uninstall durante la compensazione. Il replay
attestato conclude `rolled_back` con ordine inverso e senza ripetere
l'uninstall.

### Slack documentato e attestazione del workspace

- `apps.manifest.create` accetta il nome dal manifest Web API e restituisce
  app ID e URL di autorizzazione. L'installazione OAuth è separata e prevede un
  consenso utente. Il manifest Web API espone il nome e il colore, mentre
  Slack documenta l'icona tramite il metodo separato `apps.icon.set`, con
  condizioni sul token. L'installazione automatica via `managed_apps:install`
  è riservata ai partner Slack. [Creazione app](https://docs.slack.dev/reference/methods/apps.manifest.create/),
  [manifest](https://docs.slack.dev/reference/app-manifest/),
  [OAuth](https://docs.slack.dev/authentication/installing-with-oauth/),
  [icona](https://docs.slack.dev/reference/methods/apps.icon.set/),
  [grant partner](https://docs.slack.dev/reference/scopes/managed_apps.install/).
- Slack CLI v4.1.0 documenta `SLACK_CLI_APP_ICON_PATH` per l'installazione e
  richiede l'esperimento `set-icon` in quella release per app non ospitate.
  `slack app install` documenta selezione di app, team, ambiente e sorgente
  del manifest, oltre a `--token -` via stdin. Slack documenta il service
  token CLI per app Deno SDK e il suo uso in CI. Le credenziali bot già usate
  dal trasporto Notify attestano un tipo di trasporto diverso. Le fonti
  consultate non stabiliscono che la credenziale gestita prevista per questo
  workspace possa completare il flusso per una nuova app classica, inclusi
  icona, approvazione e installazione senza prompt.
  [CLI v4.1.0](https://docs.slack.dev/changelog/2026/05/19/slack-cli/),
  [`slack install`](https://docs.slack.dev/tools/slack-cli/reference/commands/slack_install/),
  [autorizzazione CLI](https://docs.slack.dev/tools/slack-cli/guides/authorizing-the-slack-cli/),
  [tipi di token](https://docs.slack.dev/authentication/tokens/).
- L'attivazione richiede prova per il workspace reale della credenziale
  compatibile e dell'approvazione unattended, del file icona effettivamente
  pubblicato e rileggibile, dell'identità bot, di permessi e membership
  Notify per invito/rimozione e di prove correlabili per installazione e
  compensazione. In particolare va attestato come rileggere il digest
  dell'icona pubblicata se Slack trasforma l'immagine e come disambiguare
  una creazione con risposta persa. Il candidato fornisce il confine
  `IdentityProvider` e la prova fake. La composizione live resta disattivata.

## Contratto wire legacy

Esempio per il pilota con valori segnaposto:

```http
POST /v1/agent-channels/ensure
Content-Type: application/json
Authorization: Bearer <access-token-di-servizio-Tessera>
X-Atrium-Action-Proof: <attestazione-del-clic-Atrium>

{"agent":"cmo","name":"marketing","mode":"bind-existing"}
```

Risposta 200: `{"receipt":"<id-ricevuta>","channel_id":"<id-Slack>"}`.
Gli agenti sono `cmo`, `cfo`, `docs` e `bridge`. Il nome è lo slug Slack
senza `#`. `bind-existing` richiede un ID atteso nella mappa server-side.
`create-private` richiede un grant Tessera distinto e un clic per quella precisa
modalità. `marketing` è riservato al CMO e ammette solo `bind-existing`.
L’assenza del canale, una discordanza, Slack Connect, la condivisione tra
workspace, l’archiviazione o una collisione bloccano l’operazione.

Per il rollback usare `POST /v1/agent-channels/rollback`, con gli stessi header
e un’attestazione nuova per il rollback. Il body è
`{"agent":"cmo","receipt":"<id-ricevuta>"}`. La risposta 200 riporta la ricevuta
e `binding_channel_id`, con valore `null` se prima mancava il binding.
Si può annullare la ricevuta più recente ancora attiva dell’agente. Un secondo
rollback della stessa ricevuta restituisce il risultato già registrato.

Registrare nel runtime MCP i tool `agent_channel_ensure` e
`agent_channel_rollback` con gli stessi oggetti JSON dei body. L’host MCP
estrae bearer e prova dai metadati autenticati della richiesta e li passa
come `Credentials`. I tool ricevono nei loro argomenti soltanto i campi del
body. La CLI usa `bin/agent_channel.py ensure|rollback`; nell’host che la
compone, lo stdin ha i campi `authorization`, `action_proof` e `arguments`.
La CLI stampa il body JSON ed esce con 0 su successo e 1 su errore.

| HTTP | Codice | Esito |
| --- | --- | --- |
| 400 / 413 | `invalid_request`, `request_too_large` | Input fuori contratto. |
| 401 | `invalid_credential` | Bearer assente o rifiutato dal verificatore Tessera. |
| 403 | `forbidden`, `pilot_policy` | Identità, grant, prova del clic o policy CMO incompatibili. |
| 404 / 405 | `receipt_not_found`, `route_not_found`, `tool_not_found`, `method_not_allowed` | Ricevuta o ingresso assente, o metodo HTTP diverso da POST. |
| 409 | `channel_conflict`, `workspace_conflict`, `membership_conflict`, `mapping_changed`, `receipt_conflict` | Il contesto osservato o la ricevuta non consentono di procedere. |
| 502 | `slack_rejected` | Rifiuto definitivo per la chiamata corrente. Gli effetti confermati in precedenza restano nel journal. |
| 503 | `disabled`, `authorization_unavailable`, `journal_unavailable`, `slack_unavailable`, `effect_uncertain` | Ingresso inattivo, dipendenza indisponibile o esito di una scrittura Slack indeterminato. |

Le risposte di errore includono la ricevuta quando l’operazione è già registrata
e la ricevuta è disponibile. L’host HTTP deve usare TLS, limitare il body prima
di passarlo all’adapter, escludere bearer e prova dai log e applicare
`Cache-Control: no-store` alle risposte. CLI e MCP restituiscono lo stesso codice
applicativo nel body.

## Composizione del runtime

Il runtime deve fornire congiuntamente questi componenti prima di montare gli
ingressi. Senza composizione, l’adapter e il comando distribuiti nel repository
restituiscono `disabled`. Questa modifica non monta route o tool.

1. Il percorso documentato in Tessera #23 emette l’access token di servizio con
   `POST /token/client` e usa il verificatore dedicato
   `IssuerTokenVerifier.verify_service`, con audience `orchestra`, tenant dalla
   configurazione server e lo scope dell’operazione. Le rotte utente
   `/sso/verify` e `/sso/introspect` rifiutano i token di servizio di quel
   contratto. Il runtime deve collegare quel verificatore o la sua integrazione
   canonica. Orchestra controlla anche `token_use=service`, `sub=client_id=atrium`,
   audience, tenant e scope esplicito (`agent-channel.bind`,
   `agent-channel.create-private` o `agent-channel.rollback`).
   [Spec Tessera #23](https://git.adlimen.dev/adlimen/tessera/src/branch/fix/tessera-per-consumer-20261206-sol/docs/specs/2026-12-06-service-permissions-issue-23.md)
2. Il verificatore dell’attestazione Atrium deve autenticarne provenienza e
   durata, e confermare che Atrium abbia autorizzato il clic. Orchestra confronta
   l’ID evento stabile, il subject di Matteo, il principal di servizio, il
   tenant, il workspace, l’audience e il comando esatto. La prova copre anche
   la modalità di creazione o la ricevuta di rollback. Il runtime deve
   tradurre un rifiuto del verificatore in `ValueError` e un’indisponibilità
   in `OSError` o `RuntimeError`. Nessun campo del body afferma chi ha fatto clic.
3. Fornire una configurazione fidata con tenant, ID del workspace, ID app e
   bot user ID di Notify e degli agenti CMO, CFO, Docs e Bridge, subject e Slack
   user ID di Matteo e l’ID approvato di `#marketing`. Notify deve essere già
   membro del canale esistente. `auth.test` collega la credenziale Notify al
   workspace e al bot user ID previsti. L’ID dell’app e il bot user ID del bot
   da invitare provengono dalla stessa mappa fidata. Un cambio di mappa blocca
   la continuazione di una ricevuta iniziata con i valori precedenti.
4. Comporre un journal in una directory privata del processo con storage locale
   durevole e la stessa istanza logica per tutti gli ingressi. Il lock
   per workspace serializza anche gli agenti che potrebbero competere per lo
   stesso nome o ID. L’integrazione richiede un host per workspace con lock
   POSIX. Atrium interagisce tramite il contratto sopra.

## Checkpoint e rollback

Il journal registra l’intento prima di ogni scrittura Slack, poi l’ID restituito
da una creazione confermata e gli inviti effettivamente confermati. Il binding
viene pubblicato in SQLite dopo la rilettura di canale e membri. Le richieste
ripetute per il binding già attivo condividono la ricevuta e non ripetono gli
inviti. Un ID del clic già associato a una ricevuta annullata non riapre
l’operazione. Dopo un rifiuto Slack privo di effetti, il retry riparte dagli
ultimi checkpoint registrati.

Per un canale esistente il rollback rimuove solo le membership aggiunte secondo
la ricevuta. Per un canale creato, verifica di nuovo workspace, ID, nome, privacy
e creatore Notify prima di archiviarlo. Il CMO resta sempre fuori dal percorso
di archiviazione. Il binding precedente torna visibile quando la compensazione
si conclude. Slack non fornisce un confronto atomico tra rilettura e mutazione:
in caso di modifiche concorrenti esterne, ogni controllo usa la vista
disponibile al momento della chiamata.

Dopo il timeout di create o invite, un omonimo o la sola presenza del membro
non dimostrano l’attribuzione dell’effetto. Il checkpoint resta bloccato per
riconciliazione operativa con evidenza indipendente. Il runtime non offre una
forzatura automatica o una seconda scrittura a quel punto. Per un archivio o
una rimozione dall’esito incerto, la rilettura dell’archiviazione o dell’assenza
del membro può riconciliare il rollback senza ripetere la scrittura.

## Scope Slack proposti

| Contesto Notify | Scope proposti | Uso |
| --- | --- | --- |
| Canale privato | `groups:read` e `groups:write` | Rilettura e membership. Creazione, invito, rimozione e archivio secondo la modalità autorizzata. |
| Bind di un canale pubblico, se necessario | `channels:read` e `channels:manage` | Rilettura di canale e membri, eventuali inviti e compensazioni. |

Queste proposte riguardano il token bot di Notify. CMO, CFO, Docs e Bridge
mantengono i propri grant applicativi. Orchestra li invita come bot già
installati, usando i loro bot user ID. Il sorgente versionato di Orchestra
identifica Notify come app tecnica ma non attesta i grant Notify
`groups:read`, `groups:write`, `channels:read` o `channels:manage`.
Le dichiarazioni consultate non attestano nemmeno gli scope installati dei
quattro bot agente. Lo stato dei grant, la membership e la possibilità di
invitare i bot nel workspace reale restano da accertare in una lane autorizzata.
[Slack Conversations API](https://docs.slack.dev/apis/web-api/using-the-conversations-api/)
[Slack scope channels:manage](https://docs.slack.dev/reference/scopes/channels.manage/)

Le verifiche di questa implementazione usano fixture sintetiche. La prima
operazione live è subordinata all’attivazione dell’integrazione e al clic
autorizzato di Matteo da Atrium.
