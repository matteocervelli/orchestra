# Azioni sensibili nei sorgenti Orchestra

La matrice [Azioni sensibili](../../policies/azioni-sensibili.md) è la fonte
versionata per approvatore, canale e prova. Il launcher incorpora il testo dal
proprio checkout nel prompt del figlio prima di avviarlo. I sei argomenti
posizionali, i metadati di lancio e l'output per il chiamante restano
compatibili.

Il sorgente `scripts/pending-go.sh` conserva su stdout le righe `PENDING GO`
e `UNACKED MESSAGE`. Quando individua almeno un GO senza riscontro, mostra
la matrice una sola volta su stderr. Con i soli messaggi senza ACK continua a
mostrare soltanto le relative righe su stdout. `ORCHESTRA_ROOT` individua
il percorso dei dati per entrambi i comandi e la policy viene letta dal
checkout dello script. I lettori forniscono contesto per la verifica umana
della prova. I gate e la custodia delle decisioni restano quelli esistenti.

Per ricomporre H1 (`6bb3ac2`), preservare la costruzione del prompt finale
del worker e dei chiamanti posizionali. Allegare la policy al prompt finale
dopo il ramo `--worker`, leggendo il file prima di creare log o task combinati.
Verificare insieme `test_sensitive_actions.py`, `test_launchers.py` e
`test_worker_done.py`.

I sorgenti sono pronti per verifica locale. Qualsiasi adozione nella directory
operativa va trattata separatamente.
