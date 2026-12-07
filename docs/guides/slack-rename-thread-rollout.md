# Slack «Rinomina thread»: dossier di rollout

Stato: sorgente e adapter inattivi. Questo dossier non autorizza modifiche alla
configurazione Slack, al listener operativo o invii reali. Il rollout richiede
un GO separato.

## Confine e flusso

La shortcut messaggio `orchestra_rename_thread_v1` appartiene all'app Notify e
viene gestita dal Socket Mode esistente. Il listener invia già l'ACK prima di
chiamare `record_choice`; la patch aggiunge il nuovo handler come primo consumer
del solo callback univoco. Il callback viene filtrato prima di leggere la nuova
configurazione; gli altri payload restano al `ButtonHandler` attuale anche se la
variabile workspace della shortcut manca o è errata.
All'avvio, prima di accettare trigger, la patch precarica il bot token Notify.
Per un callback valido la prima chiamata Web API è sempre `views.open`; solo dopo
lo scambio del trigger partono `conversations.info` e `conversations.replies`.
Il modal usa il titolo incluso da Slack nel payload iniziale, mentre il submit
non può produrre scritture finché la rilettura autorevole non ha creato il
contesto.

All'apertura e al submit il servizio verifica workspace, attore
`U0CAE3R24TV`, coordinate, radice e identità autore configurata. Il contesto del
modal è un nonce opaco associato in memoria a workspace, attore, canale, `ts`,
view ID, autore e impronta del contenuto. Scadenza, riuso, doppio submit e
variazioni concorrenti non eseguono una seconda scrittura.
Prima di entrambe le letture della radice, l'app autrice interroga
`conversations.info`: i canali con `is_ext_shared=true`, le risposte prive di
attestazione e i DM che non sono esplicitamente con l'attore autorizzato sono
rifiutati senza scrittura.

Per una radice ordinaria è supportata soltanto questa forma legacy:

```text
*Titolo corrente*
corpo invariato
```

Il servizio sostituisce esclusivamente la prima riga, reinvia senza modificarli
`blocks` e `attachments` e conserva esattamente il resto di `text`. Se la prima
riga non è interamente in grassetto, risponde in effimero con esito non
supportato e non chiama `chat.update`. Per `assistant_app_thread` chiama soltanto
`assistant.threads.setTitle` con l'app autrice; anche su errore di permesso non
esiste fallback a `chat.update`.

Il titolo accetta 1–80 caratteri su una riga. I controlli e i caratteri di
formattazione Slack `*`, `_`, `~` e backtick sono rifiutati; `&`, `<` e `>` sono
escapati soltanto per la riga mrkdwn legacy. Titolo, testo e token non entrano
nell'audit. Ogni riga audit contiene solo correlazione, attore, workspace,
canale, `ts` ed esito.

## Artefatti da applicare dopo GO

- `deploy/adapters/sentinella-slack-rename-thread-listener.patch`: import e
  routing minimo per `/data/dev/artifacts/orchestra/scratch/slack/listener.py`.
- `deploy/adapters/sentinella-slack-rename-thread-shortcut.yaml`: unico oggetto
  da aggiungere a `features.shortcuts` del manifest Notify. Non contiene scope,
  eventi o altre variazioni.
- package installato contenente `orchestra.slack_rename_thread`,
  `orchestra.slack_rename_thread_context` e
  `orchestra.slack_rename_thread_ui` allo SHA approvato.

La patch non contiene il workspace ID. Prima dell'avvio il servizio deve
ricevere `ORCHESTRA_SLACK_WORKSPACE_ID` dall'attuale custodia di configurazione;
non inserirlo nel repository o nei log.

## Scope effettivi da verificare, senza aggiunte

| Percorso | App/token | Scope già necessario |
| --- | --- | --- |
| Message shortcut | Notify | `commands` |
| `views.open` | Notify | nessuno scope aggiuntivo |
| Attestazione contesto con `conversations.info` | App autrice | `channels:read`, `groups:read`, `im:read` o `mpim:read` secondo il tipo |
| Lettura radice in canale | App autrice | `channels:history` |
| Lettura radice privata/DM, se ammessa nel canary | App autrice | rispettivamente `groups:history`, `im:history` o `mpim:history` |
| Esito effimero e update radice Notify | Notify | `chat:write` |
| Update radice Limen ordinaria | Limen | `chat:write` |
| Titolo thread assistant Limen | Limen | `assistant:write` |
| Socket Mode attuale | app token Notify | `connections:write` già operativo |

Il GO si blocca se l'export live non dimostra questi scope per il percorso che
si vuole provare. Questo rollout non autorizza una reinstallazione OAuth, nuovi
scope, nuovi eventi o modifiche al token store. `assistant.threads.setTitle` è
oggi mantenuto da Slack tramite compatibility bridge verso Agent Sessions; è
usato qui perché richiesto dal mandato, senza migrazione implicita.

## Preflight dopo GO

1. Esportare il manifest Notify e salvarne una copia di rollback fuori dal
   repository; verificare che il diff risultante aggiunga soltanto l'oggetto del
   frammento versionato.
2. Verificare con le API di identità già autorizzate che `notify` corrisponda a
   `U0CALB08KK4`, `limen` a `U0CAF8A2C93` e che Limen sia l'app proprietaria dei
   thread assistant da provare. In caso contrario correggere la configurazione
   proposta e richiedere nuova review: non allargare la lista in produzione.
3. Verificare `ORCHESTRA_SLACK_WORKSPACE_ID`, package SHA e applicabilità della
   patch su una copia dello snapshot attestato `b440bcc0`.
4. Eseguire i test focalizzati versionati e confermare la review indipendente e
   la CI sul medesimo SHA.
5. Concordare canale di prova, finestra, osservatore audit e comando di restart
   del servizio esistente. Non avviare un secondo listener.

## Canary sintetico dopo GO

Usare esclusivamente il canale Slack di prova concordato.

1. Pubblicare con Notify una radice sintetica con prima riga `*Titolo canary*`,
   corpo a più righe, un blocco e un allegato innocui; annotare hash/valori del
   corpo, blocchi e allegati fuori dai log del listener.
2. Come `U0CAE3R24TV`, aprire il menu `⋯` sulla radice, scegliere **Rinomina
   thread**, inviare `Titolo canary rinominato` e verificare: modal, un solo
   update, corpo/blocchi/allegati invariati, conferma effimera e nessun messaggio
   nel canale.
3. Ripetere il submit e provare una risposta del thread: devono produrre zero
   ulteriori update. Modificare la radice mentre il modal è aperto: il submit
   deve essere rifiutato come concorrente.
4. Provare una radice umana e una di bot non configurato: nessuna scrittura.
5. Se disponibile un thread assistant Limen di prova, verificare una sola
   `assistant.threads.setTitle`; simulare/indurre un rifiuto autorizzativo solo
   in un ambiente controllato e confermare l'assenza di `chat.update` fallback.
6. Ispezionare le sole righe `rename_thread`: devono contenere attore,
   workspace/canale/ts, esito e correlazione, mai titolo, testo o token.

## Rollback

1. Rimuovere dal manifest Notify soltanto la shortcut con callback
   `orchestra_rename_thread_v1` e verificare il diff contro il backup.
2. Ripristinare il listener dal backup pre-rollout o applicare il reverse della
   patch versionata, quindi riavviare il solo servizio esistente.
3. Lasciare il package installato è sicuro: senza shortcut e routing è inerte.
4. Verificare connessione Socket Mode e gestione dei pulsanti preesistenti. Non
   eliminare log o cache durante il rollback.

## Evidenza locale

`tests/unit/test_slack_rename_thread.py` usa canali, thread, bot e adapter Slack
interamente sintetici. Copre ordine ACK→API, corpo invariato, blocchi/allegati,
assistant, attore non autorizzato, bot estraneo, risposta, errore Slack, legacy
senza titolo, update concorrente, modal scaduto e doppio submit. Non effettua
chiamate di rete e non certifica l'attivazione live.

Riferimenti primari verificati il 7 dicembre 2026:
[message shortcuts](https://docs.slack.dev/interactivity/implementing-shortcuts/),
[`views.open`](https://docs.slack.dev/reference/methods/views.open/),
[`conversations.info`](https://docs.slack.dev/reference/methods/conversations.info/),
[`chat.update`](https://docs.slack.dev/reference/methods/chat.update/),
[`chat.postEphemeral`](https://docs.slack.dev/reference/methods/chat.postEphemeral/)
e
[`assistant.threads.setTitle`](https://docs.slack.dev/reference/methods/assistant.threads.setTitle/).
