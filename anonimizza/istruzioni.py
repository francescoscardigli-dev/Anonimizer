"""Testo delle istruzioni da incollare nel prompt insieme al file pulito."""

COMUNI = """\
ISTRUZIONI SUI DATI PSEUDONIMIZZATI (da leggere prima di lavorare sul file)

Nel file i dati sensibili sono stati sostituiti da segnaposto tra doppie
parentesi quadre, per esempio [[CLIENTE_1]], [[PERSONA_2]], [[EMAIL_1]].

Regole obbligatorie:
1. Non modificare, tradurre, inventare o eliminare i segnaposto [[...]]:
   riportali IDENTICI, lettera per lettera, con le doppie parentesi quadre.
2. Non provare a indovinare i valori veri dietro i segnaposto.
3. Non creare segnaposto nuovi. Se ti serve un dato che non c'e', scrivi
   "DA COMPLETARE".
4. [[CATEGORIA_N]] e [[CATEGORIA_N_V2]], [[CATEGORIA_N_V3]], ... indicano la
   STESSA entita' scritta in forme diverse (per esempio nome esteso e sigla):
   puoi usarle come sinonimi, ma sempre identiche.
5. Se nel testo devi citare un'entita' gia' presente, usa il suo segnaposto.
"""

EXCEL = """
FORMATO DEL FILE (JSON di celle Excel)

Il file e' un JSON con l'elenco dei fogli e, per ogni foglio, le celle non
vuote: "cella" (indirizzo, es. "B7") e "valore". Le formule hanno
"formula": true e il valore inizia con "=". "risultato", se presente, e' il
valore calcolato dalla formula (solo informativo).

Restituisci il file COMPLETO, nello STESSO formato JSON, dentro un unico
blocco ```json:
- per modificare una cella cambia solo il suo "valore";
- per aggiungere una cella aggiungi una voce {"cella": ..., "valore": ...}
  (con "formula": true se e' una formula);
- per svuotare una cella toglila dall'elenco;
- non rinominare i fogli e non aggiungerne di nuovi;
- le date restano nel formato "AAAA-MM-GG" con "tipo": "data".
"""

EXCEL_SCALATI = """
NUMERI IN SCALA

Le celle con "scalato": true contengono numeri moltiplicati per un fattore
segreto (identico per tutte). Somme, medie, percentuali e rapporti restano
corretti; NON confrontare questi numeri con soglie o valori esterni (prezzi di
mercato, limiti di legge, budget...), perche' sono in un'altra scala.
"""

MARKDOWN_WORD = """
FORMATO DEL FILE (Markdown a blocchi)

Ogni paragrafo o cella di tabella del documento e' un blocco che inizia con
una riga di intestazione:
    ### P012 · Stile         (paragrafo 12, con il suo stile)
    ### T03-R2-C4            (tabella 3, riga 2, colonna 4)
Sotto l'intestazione c'e' il testo del blocco.

Restituisci il documento COMPLETO nello stesso formato:
- NON modificare le righe di intestazione "### ..." (sono gli ID dei blocchi);
- per modificare un blocco cambia solo il testo sotto la sua intestazione;
- per eliminare un paragrafo togli il blocco intero (intestazione compresa);
- per AGGIUNGERE un paragrafo nuovo scrivi un blocco con intestazione
  "### NUOVO" subito dopo il blocco dopo il quale va inserito (un blocco
  "### NUOVO" per ogni paragrafo nuovo). Il paragrafo nuovo prende lo stile
  del precedente; per uno stile diverso, tra quelli gia' usati nel
  documento, scrivi "### NUOVO · NomeStile";
- per cambiare lo stile di un paragrafo cambia il nome dopo "·";
- in una cella di tabella ogni riga di testo e' un paragrafo della cella;
- non aggiungere tabelle nuove.
"""

MARKDOWN_PDF = """
FORMATO DEL FILE (testo estratto da un PDF)

Il file contiene il testo del PDF, pagina per pagina ("### PAGINA n").
Puoi riorganizzarlo liberamente in Markdown (titoli con #, elenchi con -):
il risultato verra' convertito in un documento Word.
"""


def istruzioni(formato: str, scalati: bool = False) -> str:
    testo = COMUNI
    if formato == "excel":
        testo += EXCEL + (EXCEL_SCALATI if scalati else "")
    elif formato == "word":
        testo += MARKDOWN_WORD
    elif formato == "pdf":
        testo += MARKDOWN_PDF
    return testo
