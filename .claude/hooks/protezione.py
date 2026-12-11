"""Hook PreToolUse di Claude Code: impedisce a Claude di leggere dati veri.

Claude Code lo esegue prima di ogni strumento (lettura file, ricerca, comandi
shell...). Se l'operazione toccherebbe dati veri, esce con codice 2: Claude
Code la blocca e mostra a Claude il motivo.

Cosa si blocca:
* documenti Office/PDF (gli originali e i ricostruiti) aperti con gli
  strumenti di lettura;
* la cartella vault/ e i dizionari veri (dizionari/*.yaml, tranne esempio.yaml);
* i file ricostruiti (*_rielaborato*);
* qualsiasi riferimento alla variabile ANONIMIZZA_PASSWORD;
* i comandi shell che citano queste cose, tranne il comando ``anonimizza``
  stesso (che li usa senza mostrarli).

E' una protezione contro gli errori, non contro un uso intenzionalmente
malevolo: chi controlla il PC puo' comunque aggirarla.
Usa solo la libreria standard di Python.
"""

import json
import re
import sys

DOCUMENTI = re.compile(r"\.(xlsx|xlsm|xls|docx|doc|pdf)\b", re.IGNORECASE)
PROTETTI = [
    (re.compile(r"(^|[\\/\s\"'])vault([\\/\s\"']|$)", re.IGNORECASE), "la cartella vault/ (dati cifrati)"),
    (
        re.compile(r"dizionari[\\/](?!esempio\.yaml)[^\s\"']*", re.IGNORECASE),
        "i dizionari veri (contengono i nomi reali)",
    ),
    (re.compile(r"_rielaborato", re.IGNORECASE), "i file ricostruiti (contengono i dati veri)"),
    (re.compile(r"ANONIMIZZA_PASSWORD", re.IGNORECASE), "la password del vault"),
]
# Per gli strumenti di lettura e ricerca anche la cartella dei dizionari in se'
# (una ricerca dentro la cartella leggerebbe i file). Nei comandi shell
# "ls dizionari" resta permesso: elenca solo i nomi dei file.
CARTELLA_DIZIONARI = re.compile(r"(^|[\\/])dizionari[\\/]?$", re.IGNORECASE)
# Un comando che lancia solo il tool, senza concatenare altro
SOLO_TOOL = re.compile(
    r"""^\s*(?:cd\s+[^;&|<>`$]+&&\s*)?
        (?:anonimizza|\S*python(?:3)?(?:\.exe)?\s+-m\s+anonimizza\.cli)
        \s[^;&|<>`$]*$""",
    re.VERBOSE | re.IGNORECASE,
)
STRUMENTI_LETTURA = {"Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep"}


def blocca(motivo: str) -> None:
    print(
        f"BLOCCATO dal progetto Anonimizer: l'operazione toccherebbe {motivo}. "
        "Lavora solo sui file pulito.*, istruzioni_per_claude.txt, risposta.* e report.txt "
        "della sessione, e usa il comando 'anonimizza --agente'.",
        file=sys.stderr,
    )
    sys.exit(2)


def controlla(evento: dict) -> None:
    strumento = evento.get("tool_name", "")
    dati = evento.get("tool_input") or {}

    if strumento == "Bash":
        comando = str(dati.get("command", ""))
        if SOLO_TOOL.match(comando) and "ANONIMIZZA_PASSWORD" not in comando.upper():
            return  # il tool stesso: non stampa valori veri in modalita' agente
        for regex, motivo in PROTETTI:
            if regex.search(comando):
                blocca(motivo)
        if re.search(r"\b(env|printenv|set)\b\s*($|[|>])", comando) or "Get-ChildItem env:" in comando:
            blocca("le variabili d'ambiente (contengono la password del vault)")
        return

    if strumento in STRUMENTI_LETTURA:
        testo = " ".join(str(dati.get(k, "")) for k in ("file_path", "path", "notebook_path", "glob"))
        for regex, motivo in PROTETTI:
            if regex.search(testo):
                blocca(motivo)
        if any(CARTELLA_DIZIONARI.search(str(dati.get(k, "")).strip()) for k in ("file_path", "path")):
            blocca("la cartella dei dizionari veri (contengono i nomi reali)")
        if strumento != "Grep" and DOCUMENTI.search(testo):
            blocca("un documento Office/PDF (potrebbe essere un originale)")
        if strumento == "Grep":
            # Una ricerca su tutto il progetto attraverserebbe anche i dizionari veri
            percorso = str(dati.get("path") or "").replace("\\", "/").rstrip("/")
            radice = str(evento.get("cwd") or "").replace("\\", "/").rstrip("/")
            if percorso in ("", ".", radice):
                blocca("tutto il progetto, dizionari veri compresi (indica una sottocartella)")


def main() -> None:
    try:
        evento = json.load(sys.stdin)
    except json.JSONDecodeError:
        return
    controlla(evento)


if __name__ == "__main__":
    main()
