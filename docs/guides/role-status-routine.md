# Aggiornamento periodico dei ruoli

Il consumer della routine esistente chiede lo stato delle lane a ogni giro. La lista del ruolo individua le lane da leggere. La verifica del processo vivo prevale su una ricevuta di uscita rimasta da un'esecuzione precedente. La nuova coppia `wall` / `EXIT` segnala la conclusione anche quando la lista e le altre schede del ruolo sono immutate.

```sh
python -m orchestra.status_routine \
  --runtime-root /data/dev/artifacts/orchestra \
  --role pm-ratio --previous /percorso/privato/precedente.json --heartbeat
```

Il comando restituisce `current`, `changed` e `post`. Il consumer usa `changed` per aggiornare le schede delle lane e conserva `current` come baseline privata dopo l'esito del giro. Al primo giro può omettere `--previous` e indicare `--since` come timestamp UTC Unix dell'ultimo aggiornamento, per lasciare fuori i vecchi risultati. `--heartbeat` consente ai ruoli che devono pubblicare a ogni quarto di inviare anche un giro invariato. Si conservano la regola del ruolo, il thread esistente e la deduplicazione per scadenza.

Gli esiti contengono solo slug, stato, codice di uscita e orario attestato. Il comando usa il verificatore `bin/wi_liveness.py` del runtime esistente. Non pubblica su Slack e non installa servizi o timer.
