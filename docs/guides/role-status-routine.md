# Aggiornamento periodico dei ruoli

Il consumer della routine esistente chiede lo stato delle lane a ogni giro. La lista del ruolo individua le lane da leggere. Il launcher sostituisce atomicamente la ricevuta privata `logs/<slug>.exit` con il solo codice di uscita. Il consumer consulta la ricevuta quando il processo è terminato e conserva lo stato `unknown` se la verifica della liveness è inconcludente. Se il registro manca o è illeggibile, verifica ancora le lane viste in esecuzione nel giro precedente.

```sh
python -m orchestra.status_routine \
  --runtime-root /data/dev/artifacts/orchestra \
  --role pm-ratio --previous /percorso/privato/precedente.json --heartbeat
```

Il comando restituisce `current`, `changed` e `post`. Il consumer usa `changed` per aggiornare le schede delle lane e conserva `current` come baseline privata dopo l'esito del giro. Al primo giro può omettere `--previous` e indicare `--since` come timestamp UTC Unix dell'ultimo aggiornamento, per lasciare fuori i vecchi risultati. `--heartbeat` consente ai ruoli che devono pubblicare a ogni quarto di inviare anche un giro invariato. Si conservano la regola del ruolo, il thread esistente e la deduplicazione per scadenza.

Gli esiti contengono solo slug, stato, codice di uscita e orario attestato. Il comando usa il verificatore `bin/wi_liveness.py` del runtime esistente. Non pubblica su Slack e non installa servizi o timer.

Per l’adozione, integrare nel launcher gestito la scrittura della ricevuta prima di attivare il consumer. Le lane avviate da launcher precedenti conservano la liveness e possono non avere un esito attestato. Il consumer legge soltanto il sidecar dedicato.
