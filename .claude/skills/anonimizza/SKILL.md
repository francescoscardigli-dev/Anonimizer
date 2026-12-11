---
name: anonimizza
description: Rielabora un documento con dati sensibili (Excel, Word o PDF di una commessa) senza mai vederne i dati veri. Lancia il tool anonimizza per mascherarlo, lavora solo sul file pulito, poi ricostruisce il documento finale. Da usare quando l'utente chiede di rielaborare, rivedere, ricalcolare, riscrivere o riassumere un suo documento .xlsx, .xlsm, .docx o .pdf, oppure nomina anonimizza, pseudonimizza o maschera.
---

# Rielaborare un documento senza vederne i dati veri

L'utente ti indica un documento (es. `C:\commesse\0864\Stima costi.xlsx`), la
commessa e cosa fare. Il tool `anonimizza` sostituisce i dati sensibili con
segnaposto `[[CATEGORIA_N]]`; tu lavori solo sulla versione pulita; il tool
rimette i valori veri nel documento finale, che tu **non apri mai**.

## Regole che non si violano

1. **Non aprire mai** il documento originale, i file `*_rielaborato*`, la
   cartella `vault/` e i dizionari in `dizionari/` (tranne `esempio.yaml`).
   Niente Read, cat, script Python, anteprime o conversioni su questi file.
2. **Non leggere, stampare o usare** la variabile `ANONIMIZZA_PASSWORD` e non
   chiedere la password all'utente. La legge il tool.
3. Lancia sempre il tool in **modalita' agente**: `anonimizza --agente ...`.
4. Se il mascheramento viene **bloccato**, non provare ad aggirarlo: riferisci
   all'utente posizioni e motivi e chiedigli di completare il dizionario.
5. Non indovinare i valori dietro i segnaposto e non inventarne di nuovi.
   Quando rispondi all'utente puoi citare i segnaposto (es. `[[CLIENTE_1]]`).

Un hook del progetto (`.claude/hooks/protezione.py`) blocca comunque queste
operazioni. Se ti blocca, non cercare un'altra strada: rispetta il divieto.

## Come lanciare il tool

Lancia i comandi dalla cartella del progetto (quella che contiene
`dizionari/`). Se `anonimizza` non e' trovato, usa
`.venv/Scripts/python -m anonimizza.cli` (Windows) oppure
`python -m anonimizza.cli`. Scrivi il comando da solo, senza concatenarlo ad
altri con `;`, `&&` o `|`.

## Procedura

1. **Raccogli i dati.** Ti servono il percorso del documento, la commessa (il
   nome del dizionario, es. `0864`) e la richiesta. Se manca la commessa,
   elenca i dizionari disponibili con `ls dizionari` (solo i nomi) e chiedi
   all'utente. Per un Excel con importi riservati chiedi se vuole scalare
   delle colonne (`--colonne-scalate "'Foglio'!E:E"`).

   Prima di mascherare controlla il dizionario:
   ```
   anonimizza --agente controlla-dizionario --commessa <commessa>
   ```
   Con `"esito": "errori"` fermati e riferisci gli errori all'utente (sono
   descritti senza valori: indicano categoria, numero della voce e riga).
   Con `"esito": "avvisi"` riferiscili in breve e prosegui.

2. **Maschera.**
   ```
   anonimizza --agente maschera "<percorso documento>" --commessa <commessa>
   ```
   L'uscita e' un JSON:
   - `"esito": "ok"`: annota `sessione`, `file_pulito`, `file_istruzioni` e
     `file_risposta_da_scrivere`. Riferisci all'utente gli eventuali `avvisi`.
   - `"esito": "bloccato"`: fermati, mostra all'utente le `fughe` (posizione e
     motivo) e chiedigli di aggiornare il dizionario. Proponi
     `--accetta-sospetti` solo se tutte le fughe hanno `"certa": false` e
     l'utente conferma che quelle parole non sono sensibili.
   - `"esito": "errore"`: riferisci il `messaggio`. Se manca la password,
     rimanda l'utente al README, sezione "Uso con Claude Code".

3. **Leggi** `file_istruzioni` e `file_pulito` e rispettali alla lettera:
   formato JSON per Excel, blocchi `### ID` per Word, testo per pagina per PDF.

4. **Fai il lavoro richiesto** sul contenuto pulito e scrivi il risultato
   **completo** in `file_risposta_da_scrivere`, nello stesso formato del file
   pulito:
   - Excel: il JSON intero, con tutti i fogli e tutte le celle (anche quelle non
     cambiate; una cella tolta viene svuotata). Le formule iniziano con `=` e
     hanno `"formula": true`.
   - Word: tutti i blocchi con le intestazioni `### ID` invariate; `### NUOVO`
     per i paragrafi nuovi; un blocco tolto e' un paragrafo eliminato.
   - PDF: Markdown libero.
   - Copia i segnaposto identici.

5. **Ricostruisci.**
   ```
   anonimizza --agente ricostruisci --sessione <sessione>
   ```
   Il JSON contiene `esito` (`ok` o `anomalie`), `file_prodotti` e `report`
   (il report e' mascherato, puoi leggerlo).
   - I segnaposto scritti male ma riconoscibili (es. `[[cliente_1]]`) vengono
     corretti dal tool e compaiono in "corretti automaticamente": non sono
     anomalie, ma cerca di non ripetere l'errore.
   - Con anomalie dovute a un tuo errore (segnaposto alterati o inventati, ID di
     blocchi sbagliati, JSON incompleto), correggi `risposta.*` e rilancia
     `ricostruisci`: il file viene rigenerato.
   - Segnaposto **spariti** perche' hai tolto apposta quel testo sono normali:
     spiegalo all'utente.

6. **Rispondi all'utente** con il percorso del file prodotto (senza aprirlo),
   un riassunto delle modifiche (celle o paragrafi modificati, aggiunti ed
   eliminati) e le eventuali anomalie o avvisi del report. Ricordagli di
   controllare il file prima di usarlo, soprattutto se il nome finisce con
   `_DA_VERIFICARE`.

## Numeri scalati (solo Excel)

Le celle con `"scalato": true` sono moltiplicate per un fattore segreto.
Somme, medie, percentuali e rapporti restano corretti; non confrontarle con
soglie o valori esterni. Se crei un numero nuovo calcolato da celle scalate
fuori dalle zone scalate, preferisci una formula a un valore fisso: il tool
dividera' per il fattore solo i valori dentro le zone scalate.
