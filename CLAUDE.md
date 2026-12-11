# Progetto Anonimizer

Tool `anonimizza`: pseudonimizzazione reversibile di documenti Excel, Word e PDF.

## Regole per Claude in questo progetto

- Per rielaborare un documento dell'utente usa la skill `anonimizza`
  (`.claude/skills/anonimizza/SKILL.md`) e il comando `anonimizza --agente`.
- Non aprire mai documenti originali, file `*_rielaborato*`, la cartella `vault/`
  o i dizionari veri in `dizionari/` (solo `esempio.yaml` e' consultabile).
- Non leggere ne' stampare la variabile `ANONIMIZZA_PASSWORD`.
- L'hook `.claude/hooks/protezione.py` blocca queste operazioni: se ti blocca,
  rispetta il divieto.
- Durante lo sviluppo usa solo i file finti di `samples/` (rigenerabili con
  `python scripts/genera_campioni.py`). Test: `pytest`.
- Codice e commenti in italiano.
