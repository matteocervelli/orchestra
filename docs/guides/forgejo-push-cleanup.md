# Pulizia dopo un push Forgejo

Il webhook Forgejo di tipo **Push Events** invia un POST JSON a
`/forgejo/push-cleanup`. Il ricevitore verifica `X-Forgejo-Signature`
sui byte originali e accetta solo repository esplicitamente ammessi e i
riferimenti `refs/heads/main`, `refs/heads/release` e
`refs/heads/release/*`. Il formato è quello dei
[webhook Forgejo](https://forgejo.org/docs/latest/user/repository/webhooks/).

L'unit utente in `deploy/systemd/` ascolta su loopback. Il proxy TLS privato
verso Forgejo inoltra esclusivamente il percorso del webhook. Il file di mappa
indica il nome Forgejo come chiave e il nome GitHub del checkout atteso come
valore, ad esempio `{"forge/fixture":"mirror/fixture"}`. Il gestore del
canary verifica che il checkout risolto dal nome GitHub abbia come unico remoto
Forgejo la chiave corrispondente. L'unit riceve la chiave HMAC come credenziale
systemd e invoca il percorso assoluto del wrapper operativo mediante
`--after-push <forgejo-owner/repo> <github-owner/repo> <ref> <SHA>`. Il wrapper
verifica che entrambe le identità corrispondano ai remoti del checkout e lo SHA
sul remoto Forgejo e il job usa il lock e i report del GC esistente. Dimensionare
il timeout di Forgejo e del proxy a 100 secondi per la verifica sincrona
(copre il limite di 90 secondi del wrapper più il controllo del riferimento).

| Risposta | Esito |
| --- | --- |
| 202 | Trigger accodato, risultato della pulizia nei report esistenti. |
| 200 | Evento, repo o ref escluso, push di cancellazione, oppure replay già accodato. |
| 400 / 403 / 415 | Richiesta malformata, non autenticata o con formato inadatto. |
| 503 | Errore di invocazione o ricevuta da riconciliare. |

Una ricevuta locale per repository, riferimento e SHA registra l'intenzione
prima di invocare il trigger. Le consegne duplicate sono serializzate. In caso
di interruzione, confrontare l'unit transitoria e il report esistente con la
ricevuta prima di autorizzare un nuovo tentativo. Conservare le ricevute perché
sono la base della deduplicazione. Un codice non zero del wrapper è un errore
del trigger anche quando lo SHA è già cambiato sul remoto, dato che il wrapper
corrente usa lo stesso codice anche per le avarie operative.

Il ricevitore elabora una consegna HTTP alla volta: questa serializzazione è
intenzionale e mantiene un solo tentativo di pulizia in corso. Forgejo può
ritentare una consegna che attende oltre il timeout; la ricevuta serializza
anche il retry e impedisce un secondo enqueue per la stessa identità.

## Delta di promozione

Il candidato è riallineato su Orchestra Forgejo `main` a
`edb9152175dce9f6d7b741d51e5d0651cb77258c`. La patch operativa ha SHA-256
`7b2a26e41e6be7976384b7701bc3db42ce3f00754fdb975228372037a91d5f27`.
Il riallineamento non modifica il launcher gestito `scripts/spawn.sh` né i
relativi test introdotti successivamente.

La lettura autenticata dei soli metadati webhook del repository, eseguita il
2026-12-06 senza consegna di prova, ha restituito un elenco vuoto. Nessun
webhook è quindi attivo o attestabile prima del GO; non è stato eseguito alcun
dispatch e questo delta non aggiunge timer.

Il runtime resta separato dal repository. La patch versionata
`deploy/patches/worktree-gc-gates.patch` modifica solo i punti di ingresso e
le guardie esistenti. Il file `src/orchestra/worktree_gc_gates.py` corrisponde
al modulo da affiancare ai file operativi. Verificare che gli SHA-256 dei
quattro file donatori coincidano con quelli in
`tests/unit/test_worktree_gc_runtime_patch.py` e applicare la patch solo a
una copia isolata nella prova. Il test esegue anche `git apply --check`.

| Controllo | Esito |
| --- | --- |
| PR aperte sulle due forge | La classe A salta il ramo quando coincide con head o base di una PR, o quando coincide il commit. Inventario incompleto o guasto produce errore. |
| Protezioni | `release` e `release/*` sono protetti insieme alle protezioni precedenti. |
| Età | La classe A verifica la soglia di 48 ore prima e dopo il bundle. |
| Guardia runtime | Il controllo esistente resta immediatamente prima della rimozione e blocca quando risulta in uso o l'inventario non è verificabile. |
| Bundle | La classe A verifica che il bundle contenga l'HEAD atteso e ripristina gli oggetti in un bare indipendente con `bundle verify`, `unbundle` e `fsck`. Conserva il bundle in una directory privata e include il percorso nel report. |
| Rimozione | Il ramo del worktree e gli SHA devono corrispondere al bundle. La rimozione del worktree usa il comando normale di Git senza `--force`. La cancellazione del ref locale avviene soltanto allo SHA del bundle e dopo il controllo dei checkout. |
| Chiamante legacy | Il merge GitHub conserva il proprio esito e la ricevuta, ma smette di accodare il GC. Il push Forgejo di riallineamento arriva dal webhook. Il timer resta indipendente. |
| Esiti | Un esito `saltato` resta nel report. Un errore produce anche l'uscita 2 del GC e il timer lo distingue nel riepilogo. |

Queste guardie si applicano all'esecuzione di classe A, condivisa dal timer e
da `--after-push`. Il vecchio comando di merge GitHub mantiene le sue
operazioni esplicite prima della ricevuta. Le interrogazioni delle PR
coprono i due repository configurati. Il controllo finale dei checkout e
l'aggiornamento condizionale del ref proteggono da un cambio di SHA, mentre
Forgejo e GitHub possono accettare una nuova PR dopo l'interrogazione.

```bash
PYTHONPATH=src ORCHESTRA_TEST_GC_RUNTIME_SOURCE=/path/to/runtime-source-snapshot \
  pytest -q tests/unit/test_forgejo_push_cleanup.py tests/unit/test_worktree_gc_gates.py \
  tests/unit/test_worktree_gc_runtime_patch.py
```

Il test della patch usa per default lo snapshot donatore pinning in
`tests/fixtures/worktree_gc_runtime`. Per una verifica operativa esplicita,
`ORCHESTRA_TEST_GC_RUNTIME_SOURCE` può indicare una copia esterna con gli stessi
digest attesi. La prova applica la patch a una directory temporanea e intercetta
le invocazioni di rimozione in memoria.

Dopo il GO, configurare un solo repository pilota e verificare prima con il
trigger in simulazione. Controllare una consegna ammessa per ciascuna famiglia
di ref, un replay, una firma errata e una consegna per un ramo di lavoro.
Registrazioni e consegne dei webhook live richiedono un canale che esponga i
soli metadati. Per il rollback disattivare il webhook prima di fermare l'unit
utente e conservare ricevute e bundle.
