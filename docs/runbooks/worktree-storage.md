# Nuovi worktree su scratch

Un bind per repository espone `/scratch/worktrees/<parent>--<repo>` in
`<repo>/.worktrees`. Creare sempre i checkout passando a Git
`<repo>/.worktrees/<nome>`. Il launcher riceve quel percorso e il GC
continua a trovare i checkout direttamente sotto il parent pubblico
dopo `Path.resolve()`.

Un link simbolico fa risolvere i checkout fuori dal parent pubblico. Git
può registrare il percorso fisico e il GC esclude il checkout dal proprio
perimetro. I repository con link, directory popolate o registrazioni
esistenti nelle due basi richiedono un passaggio separato di Sistemi
prima di abilitare questo flusso. Il programma conserva entrambi gli
alberi e opera su basi assenti o vuote. I worktree finiti seguono la
procedura GC applicabile.

## Verifiche prima di apply

1. Confermare il mount di scratch e il suo MAJOR:MINOR con l'inventario
   storage di Sistemi. Il device deve essere distinto da quello del
   repository. Eseguire il comando da fuori dai due alberi, nella mount
   namespace prevista per i consumer. Per apply e rollback servono
   privilegi per il bind e lo smontaggio. Usare l'interprete fidato con
   `-I` e una copia revisionata dell'utility. I comandi di manutenzione
   usano binari di sistema assoluti con un ambiente ristretto.
2. Eseguire dry-run per ciascun repository principale. Il report include
   mount e namespace, device, inode, worktree nella base pubblica, nel
   bucket fisico e fuori dalle due basi, e i problemi dei puntatori Git
   nelle due basi. `apply_ready` e `rollback_ready` indicano le
   condizioni osservate dei percorsi e delle registrazioni. La
   disponibilità operativa richiede anche il fermo.
3. Preparare l'eseguibile di verifica dell'attività descritto sotto.
   Bloccare ammissione, ripresa, launcher, hook e interventi Git diretti
   sul target, oltre a ogni modifica concorrente dei mount. Drenare
   utenti, processi, pane, servizi, container e lane che usano o devono
   riprendere le due basi, incluso il GC. Mantenere il fermo anche
   in caso di interruzione.

```sh
python3.12 -I -m orchestra.worktree_storage dry-run \
  --repo "$repo" --scratch-mount "$scratch_mount" --scratch-device "$scratch_device"
```

## Verifica dell'attività

`--activity-check` è un eseguibile fidato fornito da Sistemi. Riceve tre
argomenti assoluti nell'ordine repository, base pubblica e bucket scratch.
Deve interrogare le fonti autorevoli a ogni esecuzione e verificare che
il fermo escluda nuovi consumer. Considerare i riferimenti a entrambi i
percorsi, i relativi alias e gli altri namespace. Per i processi
considerare cwd, root, eseguibili, file aperti, mapping e argomenti
pertinenti. Usare inventari di pane, unit e drop-in systemd, mount e
configurazioni dei container, ammissione, dispatch e ripresa Nexus.
L'inventario per la pulizia è una fonte supplementare. La verifica del
fermo deve coprire anche i riferimenti fuori dal perimetro di pulizia.

Il programma richiede JSON con `scope` uguale ai tre argomenti,
`fenced` uguale a `true` e le cinque liste di stringhe `processes`,
`panes`, `services`, `containers`, `lanes`. Ogni elemento indica un
riferimento attivo. Un inventario incompleto, una fonte inaccessibile o
un fermo incerto richiedono errore o `fenced: false`. Exit non-zero,
timeout, risposta fuori scope o una lista popolata bloccano
l'operazione. L'utility verifica il fermo all'ingresso di apply/rollback
e di nuovo prima del passaggio di mount. Dry-run può invocare lo stesso
eseguibile se specificato.

## Apply e disponibilità del mount

```sh
python3.12 -I -m orchestra.worktree_storage apply \
  --repo "$repo" --scratch-mount "$scratch_mount" --scratch-device "$scratch_device" \
  --activity-check "$activity_check"
```

Apply rifiuta i link, i mount estranei o annidati, le registrazioni
preesistenti nelle due basi e le directory popolate. Può creare le basi
vuote mancanti con proprietà e permessi del repository. Per un bind già esatto,
verifica lo stato dei puntatori Git, riconcilia ogni elemento visibile di primo
livello con un worktree registrato e rifiuta elementi non gestiti prima di
restituire lo stato corrente. L'identità proviene dalla coppia
device/inode a entrambi gli alias e dalla root attesa in mountinfo.

Sistemi verifica il risultato con `git worktree list --porcelain`,
`git status` e creazione/rimozione normale di un checkout di prova via
percorso pubblico. Verificare anche la classificazione del GC in
dry-run. Configurare il mount persistente con sorgente uguale a
`source`, dipendenza dal mount scratch e target uguale a `public`.
Subordinare Nexus, launcher, servizi, hook, interventi Git diretti e
GC alla verifica del bind atteso, anche dopo un riavvio. La perdita del
bind esporrebbe la directory pubblica sottostante. Mantenere il fermo
finché il mount atteso è disponibile nella namespace dei consumer.

Installare `scripts/scratch-worktree.sh` come `scratch-worktree` per i
repository attivati che usano l'helper. Impostare
`ORCHESTRA_SCRATCH_DEVICE` e, per un mount diverso da `/scratch`,
`ORCHESTRA_SCRATCH_MOUNT`. Fornire al processo un interprete con il
pacchetto revisionato installato. L'interfaccia resta
`scratch-worktree REPO NAME [START_POINT]`. L'helper gira come
proprietario del repo, verifica il bind e restituisce su stdout il
percorso pubblico da passare a spawn. Il dispatcher Nexus, l'hook
Claude e Git diretto usano già il percorso pubblico.

## Interruzione e rollback

Dopo un'interruzione mantenere il fermo e ripetere dry-run. Se il bind
atteso manca e le due basi sono vuote, ripetere apply. Se il bind è
visibile e verificato, ripetere apply per confermarlo. Una directory
temporanea `.worktree-prep-*` può restare sotto la radice
`worktrees` o nel checkout principale se il processo si interrompe
durante la preparazione di una base. La sua gestione spetta a Sistemi. Un mount inatteso,
un link o file/registrazioni tra le due basi richiedono un nuovo
inventario di Sistemi.

Per rollback, disabilitare il rimontaggio automatico sotto fermo.
Attendere che i nuovi checkout finiti passino attraverso il normale
ciclo GC e concordare con Sistemi la gestione dei checkout da
conservare. Il report deve indicare entrambe le basi vuote e senza
registrazioni, anche quando il bind manca già. Rollback esegue un normale
smontaggio del bind esatto sotto fermo, controlla la directory pubblica prima
nascosta e, se non è vuota o contiene registrazioni, ripristina subito il bind e
blocca l'operazione. Per questo `rollback_ready` resta falso nel dry-run finché
il bind è attivo: la base nascosta è verificabile solo durante questa sequenza
transazionale. Un rollback riuscito lascia disponibili le directory sottostanti.
Un rollback ripetuto con bind assente e basi vuote restituisce lo stato
corrente.

```sh
python3.12 -I -m orchestra.worktree_storage rollback \
  --repo "$repo" --scratch-mount "$scratch_mount" --scratch-device "$scratch_device" \
  --activity-check "$activity_check"
```
