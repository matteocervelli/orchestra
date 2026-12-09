# Azioni sensibili

Prima di eseguire un'azione, verifica che l'approvatore già abilitato abbia
dato un GO esplicito nel canale indicato e che la prova identifichi esattamente
azione e oggetto. Con più azioni distinte, verifica il GO per ciascuna. In caso
di prova assente, discordante o relativa a un oggetto cambiato, segnala il
blocco nel report. Indica un riferimento alla prova senza riprodurre materiale
riservato.

| Azione | Chi approva | Dove | Prova richiesta |
| --- | --- | --- | --- |
| Merge | Responsabile umano abilitato al merge | PR Forgejo | GO per repo, PR, branch di destinazione e SHA di testa, con review e check richiesti per quello SHA |
| Tag | Responsabile umano abilitato alla release | PR o decisione di release Forgejo | GO per repo, versione, tag e SHA, con verifica di coerenza di changelog e artefatti; firma umana dove prevista |
| Deploy | Responsabile umano abilitato all'ambiente | Approvazione dell'ambiente nel workflow Forgejo, dove prevista; decisione tracciata di deploy negli altri casi | GO per ambiente, versione o SHA e run, con verifiche e procedura di rollback |
| Mail a clienti | Matteo o responsabile umano già delegato all'invio | Conversazione privata o registro delle decisioni riservato | GO per bozza definitiva e destinatari effettivi |
| Spesa | Matteo o titolare umano del budget già abilitato | Registro delle decisioni riservato | GO per fornitore, oggetto, importo e valuta o tetto massimo, con periodo per impegni ricorrenti |
| Cancellazioni | Matteo o responsabile umano già abilitato alla cancellazione | Conversazione privata o registro delle decisioni riservato | GO per comando o operazione, target e perimetro esatti, con stato del backup o del ripristino |
| Dati cliente | Responsabile umano già abilitato per quei dati | Registro delle decisioni riservato | GO per finalità, perimetro, operazione, destinazione e durata autorizzati |

Le abilitazioni e i gate esistenti si applicano in ogni caso. Se una delega
o il canale applicabile non sono verificabili, chiedi a Matteo di individuare
l'approvatore. Un file di GO in attesa, un ACK o una review tecnica sono
segnali da verificare nel canale di approvazione.
