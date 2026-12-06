# Handoff di una lane

Scrivi `handoff.md` a fine esecuzione e prima di compaction o respawn. Ogni
sezione richiede testo e le intestazioni devono comparire nell'ordine
dell'esempio. Usa lo SHA Git completo del lavoro da riprendere, oppure `N/A`
per un lavoro senza commit. Scrivi «Nessuno» quando non ci sono blocchi. Indica
le verifiche già eseguite e i loro esiti in «Da non ripetere».

```markdown
# Handoff

## Stato
Correzione locale pronta per la revisione.

## SHA
d34db33fd34db33fd34db33fd34db33fd34db33f

## Prossimo passo
Rivedere il filtro sulla fixture sintetica.

## Blocchi
Nessuno.

## Da non ripetere
Il test mirato è già passato.
```

## Registrare l'uscita

Nel launcher versionato, il percorso esplicito `--handoff` attiva la verifica
prima della chiamata a `cleanup_hooks.py record-exit`. `--worker` assegna
automaticamente un percorso nuovo nello stesso spazio del report H1, così una
lane che termina senza scrivere il file non riutilizza un checkpoint precedente.
Un percorso esplicito vuoto o già esistente, incluso un collegamento simbolico,
viene rifiutato prima di creare log o avviare la lane. I percorsi relativi sono
risolti una volta rispetto alla worktree della lane e poi usati in forma
assoluta sia dal prompt sia dal gate.

```sh
python3 scripts/lane_handoff.py record-exit \
  --hook "$ORCHESTRA_ROOT/bin/cleanup_hooks.py" --root "$ORCHESTRA_ROOT" \
  --handoff "$HANDOFF" "$SLUG" "$WORKDIR" "$TASK"
```

Con un handoff valido, l'adattatore invoca il vero hook e ne restituisce il
codice di uscita. Con criteri H1 o handoff assenti, illeggibili o incompleti esce
con 2 prima di invocarlo. Il launcher registra comunque il codice di uscita del
processo della lane e scrive la coppia adiacente `wall`/`EXIT` prima del cleanup
hook. Dopo le eventuali diagnostiche, `HANDOFF_GATE=0` attesta il passaggio del
gate, mentre un valore diverso attesta il rifiuto. I chiamanti legacy a sei argomenti continuano a non
attivare il gate e mantengono metadata e percorso d'uscita precedenti.

Per i worker H1, il launcher passa `--worker` e `--worker-report` allo stesso
gate. L'esito 0 attesta la chiusura del worker. L'esito 1 attesta un blocco
documentato e consente di registrare l'uscita con un handoff che descrive il
blocco e il prossimo passo. L'esito 2 indica un report non valido e impedisce la
registrazione. Il comando autonomo resta disponibile:
`python3 scripts/worker_done.py "$WORKER" "$WORKER_REPORT"`.

## Riprendere il lavoro

Il PM valida e legge lo stesso file prima di comporre il nuovo task.
`resume` restituisce il Markdown su stdout con codice 0, oppure codice 2 senza
produrre contenuto. Aggiungi al nuovo task il Markdown come checkpoint della
lane precedente e verifica lo SHA nel checkout prima di proseguire.

```sh
checkpoint=$(python3 scripts/lane_handoff.py resume "$HANDOFF") || exit "$?"
printf '\n%s\n' "$checkpoint" >> "$NEW_TASK"
```

## Prova sintetica del percorso launcher

Il test usa launcher, provider, trasporto tmux e cleanup hook sintetici. Verifica
che una lane termini in entrambi i casi, che nessuna uscita sia registrata senza
criteri e handoff e che la stessa uscita sia registrata quando entrambe le prove
sono presenti.

```sh
uv run --frozen pytest \
  tests/unit/test_launchers.py::test_typed_lane_exit_requires_worker_criteria_and_handoff -q
```
