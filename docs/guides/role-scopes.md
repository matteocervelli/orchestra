# Perimetri dei ruoli e avvisi

Il pacchetto contiene il validatore `orchestra.orchestra_permissions` e
l'adattatore `deploy/adapters/h5-role-alerts.patch` per i produttori operativi
separati dal repository. La configurazione è un file UTF-8
`scratch/ruoli/<ruolo>.scope.json` per ruolo, sotto la radice operativa.

Esempio sintetico per `cto.scope.json`:

```json
{
  "responsible": "CTO",
  "repositories": ["example/demo"],
  "custody_refs": ["op://demo/service/credential"],
  "slack_channels": ["C01234567"]
}
```

Gli abbinamenti sono esatti. Un array vuoto indica che il campo non autorizza
alcun valore. I riferimenti di custodia identificano campi 1Password già
assegnati al ruolo. Il validatore legge solo i riferimenti e non invoca
`op`. Custode, canali e repository devono essere attestati prima
dell'attivazione. Conservare la configurazione in una directory scrivibile
solo da chi amministra la policy e leggibile dai produttori interessati.

| Produttore | Profilo richiesto | Destinazione verificata |
| --- | --- | --- |
| Richiesta e promemoria di permesso Claude | `matteo` | DM esistente |
| Sentinella autenticazione | `matteo` | DM esistente |
| Avviso di sicurezza aggiornamenti | `cto` | Canale aggiornamenti esistente e repository dichiarato, se presente |
| Fallimento della lettura aggiornamenti | `cto` | Canale alert esistente |

La policy determina `Azione: chi` prima dell'invio. Un ruolo assente, un file
non valido o una destinazione fuori perimetro genera `PolicyDenied` prima
della chiamata Slack e prima della conferma di consegna. L'adattatore usa le
destinazioni già scelte dai produttori. I click di permesso continuano a
richiedere l'identità di Matteo, la corrispondenza di canale e messaggio e lo
stesso contenuto del prompt. Le azioni sensibili continuano a seguire la
policy H2 e i gate esistenti.

## Verifica su copia offline

1. Il test versionato copia i tre produttori sintetici in una directory
   temporanea, esegue `git apply --check` e applica
   `h5-role-alerts.patch`. Nessun sorgente operativo viene letto o modificato.
2. Rendere il pacchetto disponibile al Python dei produttori, installandolo
   nell'ambiente di prova o mettendo `src/` sul suo `PYTHONPATH`. Accertarsi
   che nessun altro modulo omonimo preceda il pacchetto Orchestra.
3. `uv run --frozen pytest tests/unit/test_role_alert_producers.py -q` prepara
   scope sintetici ed esegue i tre produttori con trasporto Slack finto. Attesta
   una chiamata al canale consentito per produttore, la prima riga `Azione: chi`
   e zero chiamate complessive quando i canali sono negati. L'anteprima del
   bollettino usa la stessa policy.
4. Per un'attivazione autorizzata, verificare gli scope attestati su ciascun
   host e lo SHA dei sorgenti da adattare. Conservare la copia precedente
   dei soli tre sorgenti e i rispettivi collegamenti runtime. In caso di
   ripristino, rimettere quei sorgenti e collegamenti. Lo stato di consegna
   resta nel suo percorso operativo.
