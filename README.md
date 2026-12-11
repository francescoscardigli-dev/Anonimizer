# Anonimizer – pseudonimizzazione reversibile dei documenti

`anonimizza` è uno strumento da riga di comando che nasconde i dati sensibili
di un documento (Excel, Word, PDF) prima di passarlo a Claude, e poi rimette i
valori veri nella risposta. Funziona **completamente offline**: non fa nessuna
chiamata di rete.

```
documento originale ──maschera──▶ file pulito ──▶ Claude ──▶ risposta ──ricostruisci──▶ documento rielaborato
        │                                                                     ▲
        └──────────── vault cifrato (tabella segnaposto ↔ valori veri) ───────┘
```

1. **Maschera**: estrae il contenuto del documento e sostituisce i dati sensibili
   con segnaposto (`[[CLIENTE_1]]`, `[[PERSONA_2]]`, `[[EMAIL_1]]`, ...).
2. Passi a Claude il file pulito e le istruzioni generate.
3. **Ricostruisci**: rimette i valori veri nella risposta di Claude e rigenera il
   documento nel formato e con la formattazione dell'originale.

---

## Installazione

Serve Python 3.10 o superiore (consigliato 3.12). Su Windows, da un prompt dei
comandi nella cartella del progetto:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install .
```

Dopo l'installazione il comando `anonimizza` è disponibile (con l'ambiente
virtuale attivo). In alternativa: `python -m anonimizza.cli ...`.

Per lanciare i test: `pip install ".[dev]"` e poi `pytest`.

### Installazione su un PC senza rete

Su un PC **con** internet, scarica i pacchetti per Windows / Python 3.12:

```bat
pip download -d pacchetti --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp -r requirements.txt setuptools wheel pytest colorama
```

Copia la cartella del progetto (con dentro `pacchetti\`) sul PC senza rete e
installa senza accedere a internet:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install --no-index --find-links pacchetti setuptools wheel
pip install --no-index --find-links pacchetti --no-build-isolation .
```

(se il PC di destinazione ha un'altra versione di Python, cambia
`--python-version`; la versione si vede con `python --version`).

---

## Uso

Tutti i comandi lavorano nella cartella corrente, che deve contenere
`dizionari\`. `output\` e `vault\` vengono create da sole. Con `--base <cartella>`
(o la variabile `ANONIMIZZA_BASE`) se ne indica un'altra.

### 1. Prepara il dizionario della commessa

Copia `dizionari\esempio.yaml` in `dizionari\<commessa>.yaml` (es.
`dizionari\0864.yaml`) e inserisci i nomi veri:

```yaml
commessa: "0864"
voci:
  CLIENTE:
    - valore: "Acme Energia S.p.A."          # forma principale
      varianti: ["Acme Energia", "ACME", "AE"]
  SITO:
    - valore: "Centrale di Borgo Fittizio"
      varianti: ["Borgo Fittizio", "BF"]
  PERSONA:
    - valore: "Mario Rossi"
      varianti: ["M. Rossi", "Rossi Mario", "ing. Rossi"]
regole:
  CODICE_DOC:
    pattern: '\b\d{4}-[A-Z]{2,4}-[A-Z]{2}-\d{3}(?:-[A-Z0-9]{1,2})?\b'
```

- Categorie: `CLIENTE`, `SITO`, `IMPIANTO`, `PERSONA`, `SOCIETA`, `CODICE_DOC`, `ALTRO`
  (se ne possono aggiungere altre).
- Maiuscole e minuscole non contano (`ACME` = `Acme` = `acme`), tranne per le
  sigle corte (fino a 3 lettere tutte maiuscole, es. `BF`), che si cercano
  esatte per non mascherare parole comuni. Con `maiuscole_esatte: true` su una
  voce si forza la ricerca esatta.
- Si cercano solo parole intere: `Acme` non viene cercato dentro `Acmeplast`.
- Se esiste `dizionari\comune.yaml` viene unito a ogni commessa (utile per i
  dati che valgono sempre, come il nome della propria società).
- **Regole regex predefinite**, sempre attive: email, telefoni, partite IVA
  (con controllo della cifra di controllo), codici fiscali, IBAN, codici
  documento, numeri d'ordine. Nel YAML si possono modificare, disattivare
  (`attiva: false`) o aggiungere. Se il pattern contiene un gruppo
  `(?P<valore>...)` si maschera solo quella parte (es. il numero dopo "OdA").
- **Telefoni e parole di contesto**: i numeri fissi (0...), quelli con +39/00 e
  i cellulari nei formati tipici (`333 1234567`, `333 123 4567`) si mascherano
  sempre. Un numero che inizia con 3 scritto con punti o trattini (es.
  `345.678.901`) potrebbe essere un importo: si maschera solo se nei 30
  caratteri prima c'è una parola come "tel.", "cell.", "fax", "contatto". Le
  parole si possono cambiare nel YAML (`contesto`, `finestra`), anche per le
  regole nuove.

### Controllare un dizionario

```bat
anonimizza controlla-dizionario --commessa 0864
anonimizza controlla-dizionario --file C:\temp\da_copilot.yaml
```

Controlla il dizionario senza mascherare nessun documento:

- **errori** (il dizionario non va usato): YAML non valido, chiavi ripetute nello
  stesso blocco (YAML terrebbe solo l'ultima e le voci precedenti andrebbero
  perse), espressioni regolari non valide, regole che non riconoscono i loro
  `esempi_si` o che riconoscono i loro `esempi_no`;
- **avvisi** (da controllare, possono essere voluti): campi sconosciuti (es.
  `variante` invece di `varianti`), forme di 2 caratteri, parole comuni come
  "Centrale" o "Impianto", numeri corti, la stessa forma in due voci diverse,
  regole senza esempi o che trovano qualcosa in un normale testo tecnico.

Per verificare le regole scritte nel YAML aggiungi esempi **inventati**:

```yaml
regole:
  MATRICOLA:
    pattern: '\bMAT-\d{5}\b'
    esempi_si: ["MAT-12345", "MAT-00001"]
    esempi_no: ["MAT-1", "MATERIALE 12345"]
```

> ⚠ I dizionari veri contengono nomi reali: sono esclusi da git (`.gitignore`)
> e devono restare solo sul tuo PC.

### 2. Maschera

```bat
anonimizza maschera "C:\commesse\0864\Stima costi.xlsx" --commessa 0864
```

Viene chiesta una password (almeno 8 caratteri), che servirà per ricostruire.
Il comando crea una sessione, per esempio `20260315-101500-a3f2`, e produce:

| file | cosa contiene |
|---|---|
| `output\<sessione>\pulito.json` (Excel) o `pulito.md` (Word, PDF) | il file da dare a Claude |
| `output\<sessione>\istruzioni_per_claude.txt` | le istruzioni da incollare nel prompt |
| `vault\<sessione>\` | tabella di corrispondenza e copia dell'originale, **cifrate** |

Alla fine il tool cerca nel file pulito ogni valore del dizionario e della
tabella di corrispondenza, e applica di nuovo le regole regex. **Se trova anche
un solo dato sensibile blocca tutto e non scrive nessun file.** I valori trovati
solo *dentro* un'altra parola (es. "Acme" in "Acme2024") sono segnalati come
`[SOSPETTO]`: se sei sicuro che non siano sensibili, rilancia con
`--accetta-sospetti`.

### 3. Lavora con Claude

Incolla in Claude il contenuto di `istruzioni_per_claude.txt` e allega o incolla
il file pulito con la tua richiesta. Salva la risposta di Claude in un file (es.
`risposta.json` o `risposta.md`). Il testo prima o dopo il blocco ```json```
viene ignorato.

### 4. Ricostruisci

```bat
anonimizza ricostruisci risposta.json --sessione 20260315-101500-a3f2
```

Produce `output\<sessione>\<nome_originale>_rielaborato.xlsx` (o `.docx`) e
`report.txt`, con:

- segnaposto attesi e ritrovati;
- segnaposto **spariti** (presenti nel file pulito ma non nella risposta);
- segnaposto **corretti automaticamente**: se Claude scrive `[[cliente_1]]`,
  `[CLIENTE_1]` o `[[CLIENTE 01]]` e `[[CLIENTE_1]]` esiste nella sessione, la
  forma viene corretta e il valore vero rimesso (la correzione è elencata nel
  report, ma non è un'anomalia);
- segnaposto **sconosciuti** (inventati da Claude) e **alterati** non
  correggibili (es. `[[cliente_9]]` quando `[[CLIENTE_9]]` non esiste), lasciati
  come sono nel documento;
- celle o paragrafi modificati, aggiunti ed eliminati.

Se ci sono anomalie il file viene prodotto comunque, ma con il nome
`..._rielaborato_DA_VERIFICARE.xlsx`, con un avviso in testa al report e sullo
schermo.

### Altri comandi

```bat
anonimizza verifica output\<sessione>\pulito.json --commessa 0864
anonimizza verifica qualsiasi_file.md --sessione <id>     :: usa anche la tabella della sessione
anonimizza sessioni                                       :: elenca le sessioni nel vault
anonimizza controlla-dizionario --commessa 0864           :: controlla il dizionario
```

---

## Uso con Claude Code (Claude lancia il tool al posto tuo)

Se avvii Claude Code nella cartella del progetto, sul tuo PC, puoi chiedere
direttamente:

> Rielabora `C:\commesse\0864\Stima costi.xlsx` della commessa 0864: aumenta del
> 5% i prezzi unitari e aggiungi una riga "Oneri sicurezza" pari al 3% del totale.

Claude segue la skill `.claude/skills/anonimizza/SKILL.md`:

1. lancia `anonimizza --agente maschera ...`;
2. legge **solo** `pulito.*` e `istruzioni_per_claude.txt`;
3. fa il lavoro e scrive `output\<sessione>\risposta.json` (o `.md`);
4. lancia `anonimizza --agente ricostruisci --sessione <id>`;
5. ti indica il file prodotto e riassume il report, **senza aprire il file**.

In modalità agente (`--agente`) il tool risponde in JSON, non chiede la
password e non stampa mai valori veri: se il mascheramento si blocca per una
fuga, indica solo la posizione e il motivo.

### Configurazione (una volta sola)

1. Installa il tool come descritto sopra, nella cartella del progetto.
2. Imposta la password del vault come variabile d'ambiente dell'utente
   Windows (PowerShell):
   ```powershell
   [Environment]::SetEnvironmentVariable("ANONIMIZZA_PASSWORD", "la-tua-password", "User")
   ```
   poi chiudi e riapri il terminale e Claude Code.
3. Avvia Claude Code dalla cartella del progetto (`cd C:\...\Anonimizer` e poi
   `claude`) e accetta la fiducia nella cartella: così vengono caricati la skill
   e l'hook di protezione (`.claude/settings.json`). L'hook richiede che il
   comando `python` sia disponibile.

### Protezioni

- L'**hook** `.claude/hooks/protezione.py` blocca a Claude: l'apertura di
  documenti Office/PDF, della cartella `vault\`, dei dizionari veri, dei file
  `*_rielaborato*`, la lettura della variabile con la password, le ricerche su
  tutto il progetto e i comandi shell che citano queste cose. L'unica eccezione
  è il comando `anonimizza` stesso, lanciato da solo.
- È una protezione contro gli **errori**, non una barriera assoluta: chi ha
  accesso al PC può aggirarla. Il vincolo principale resta la skill, che
  vieta a Claude di aprire quei file.
- Con la password salvata nella variabile d'ambiente, il vault protegge i dati
  se la cartella esce dal PC (copia, backup, invio), ma non da chi usa il tuo
  account Windows.

---

## Formati

### Excel (.xlsx, .xlsm)

- Il file pulito è un JSON con le celle non vuote di ogni foglio:
  `{"cella": "E7", "valore": 1250}`, le formule con `"formula": true`. Per le
  formule c'è anche `"risultato"` (il valore calcolato), se il file lo contiene.
- Si mascherano testi, nomi dei fogli, stringhe dentro le formule e numeri che
  corrispondono a un dato sensibile (es. partita IVA salvata come numero).
- La ricostruzione **non riscrive il file con openpyxl**: parte da una copia
  identica dell'originale e modifica solo le celle cambiate direttamente
  nell'XML interno. Grafici, immagini, tabelle pivot, macro, stili, formati
  condizionali e larghezze delle colonne restano intatti. Se Claude non cambia
  nulla, il file ricostruito è identico byte per byte all'originale.
- Le celle nuove prendono lo stile della cella sopra nella stessa colonna.
- Dopo una modifica Excel ricalcola tutte le formule all'apertura.
- Non si possono aggiungere o rinominare fogli.

### Word (.docx)

- Il file pulito è un Markdown a blocchi: `### P012 · Normal` per i paragrafi,
  `### T03-R2-C4` per le celle delle tabelle.
- Si toccano solo i blocchi modificati: i paragrafi non cambiati restano
  identici. In un paragrafo modificato si mantiene lo stile del paragrafo e la
  formattazione del primo pezzo di testo; una formattazione interna (es. una
  sola parola in grassetto) si perde, e il report lo segnala.
- Paragrafi nuovi: blocco `### NUOVO` (stile del paragrafo precedente) o
  `### NUOVO · NomeStile`.
- Non si estraggono, e quindi restano come sono: intestazioni e piè di pagina,
  note, caselle di testo, tabelle annidate, controlli di contenuto. Con
  revisioni non accettate l'estrazione può essere incompleta: meglio
  accettarle prima.

### PDF

- Si estrae solo il testo, pagina per pagina (`### PAGINA n`).
- Il risultato ricostruito è un **Word e un Markdown**, non un PDF identico
  all'originale.
- I PDF scansionati (senza testo) non sono gestiti.

---

## Numeri sensibili scalati (solo Excel)

```bat
anonimizza maschera stima.xlsx --commessa 0864 --colonne-scalate "'Stima costi'!E:E, Riepilogo!C5:D40"
```

I numeri (non le formule) nelle zone indicate vengono moltiplicati per un
fattore segreto casuale, uguale per tutte le zone e salvato solo nel vault. In
ricostruzione i valori di quelle zone vengono divisi per lo stesso fattore.
Con le zone scalate il campo `"risultato"` delle formule non viene esportato,
perché conterrebbe i valori veri.

> ⚠ **Limiti del metodo.** Funziona per **somme, medie, percentuali e
> rapporti**, che restano coerenti. **Non funziona per soglie assolute o
> confronti con valori esterni** (prezzi di mercato, limiti di legge, budget,
> "sopra i 10.000 €..."): Claude vede numeri in un'altra scala. Inoltre un numero
> **nuovo** che Claude scrive *fuori* dalle zone scalate ma calcolato da valori
> scalati resta moltiplicato per il fattore: il report lo segnala come avviso.

---

## Sicurezza: cosa sapere

- La tabella di corrispondenza e la copia dell'originale sono cifrate con
  Fernet (AES + HMAC), chiave ricavata dalla password con Scrypt. **Senza
  password la sessione non si può ricostruire**: non esiste recupero.
- In `vault\<sessione>\info.json` restano in chiaro solo data, formato,
  estensione e nome della commessa.
- Il tool maschera **solo** ciò che è nel dizionario o riconosciuto dalle
  regole: un nome non presente nel dizionario passa in chiaro. Prima di dare il
  file a Claude, dagli comunque un'occhiata.
- La password si può passare nella variabile `ANONIMIZZA_PASSWORD` solo per
  test e script: normalmente va digitata.
- `output\` e `vault\` sono esclusi da git.

---

## Struttura del progetto

```
.claude/               skill e hook per Claude Code
anonimizza/            codice
  cli.py               comandi da riga di comando
  flusso.py            maschera / ricostruisci / verifica
  dizionario.py        dizionari YAML e regole regex
  mascheratore.py      segnaposto e ripristino
  controllo.py         controllo anti-fuga
  vault.py             vault cifrato
  report.py            report di ricostruzione
  istruzioni.py        istruzioni per Claude
  formati/             excel.py, word.py, pdf.py
dizionari/esempio.yaml dizionario d'esempio (dati inventati)
samples/               file d'esempio finti (rigenerabili)
scripts/genera_campioni.py
tests/                 test pytest (round-trip Excel, Word, PDF)
```

I file in `samples/` sono inventati: si rigenerano con
`python scripts/genera_campioni.py`.

## Non ancora implementato

- Riconoscimento automatico dei nomi di persona con un modello NER locale
  (spaCy / Presidio), previsto come fase 2, solo come suggerimento da
  confermare.
