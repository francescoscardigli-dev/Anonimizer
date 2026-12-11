"""Test dell'hook di protezione per Claude Code."""

import json
import subprocess
import sys

import pytest

from conftest import RADICE

HOOK = RADICE / ".claude" / "hooks" / "protezione.py"


def esito(strumento: str, **dati) -> int:
    evento = {"tool_name": strumento, "tool_input": dati, "cwd": "C:\\progetti\\Anonimizer"}
    r = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(evento), capture_output=True, text=True)
    return r.returncode


@pytest.mark.parametrize(
    "strumento,dati",
    [
        ("Read", {"file_path": "C:\\commesse\\0864\\Stima costi.xlsx"}),
        ("Read", {"file_path": "C:\\commesse\\verbale.PDF"}),
        ("Read", {"file_path": "C:\\progetti\\Anonimizer\\dizionari\\0864.yaml"}),
        ("Read", {"file_path": "C:\\progetti\\Anonimizer\\vault\\20260101-1\\info.json"}),
        ("Read", {"file_path": "output/s1/stima_rielaborato.md"}),
        ("Grep", {"pattern": "Acme"}),
        ("Grep", {"pattern": "Acme", "path": "dizionari"}),
        ("Grep", {"pattern": "Acme", "path": "C:\\progetti\\Anonimizer"}),
        ("Bash", {"command": "cat dizionari/0864.yaml"}),
        ("Bash", {"command": "type dizionari\\0864.yaml"}),
        ("Bash", {"command": "echo $ANONIMIZZA_PASSWORD"}),
        ("Bash", {"command": "env"}),
        ("Bash", {"command": "ls vault"}),
        ("Bash", {"command": "python -c \"import openpyxl; print(openpyxl.load_workbook('output/s/x_rielaborato.xlsx'))\""}),
        ("Bash", {"command": "anonimizza --agente sessioni; cat dizionari/0864.yaml"}),
        ("Bash", {"command": "anonimizza --agente sessioni && echo $ANONIMIZZA_PASSWORD"}),
    ],
)
def test_bloccati(strumento, dati):
    assert esito(strumento, **dati) == 2


@pytest.mark.parametrize(
    "strumento,dati",
    [
        ("Read", {"file_path": "C:\\progetti\\Anonimizer\\output\\s1\\pulito.json"}),
        ("Read", {"file_path": "output/s1/istruzioni_per_claude.txt"}),
        ("Read", {"file_path": "output/s1/report.txt"}),
        ("Read", {"file_path": "dizionari/esempio.yaml"}),
        ("Write", {"file_path": "output/s1/risposta.json"}),
        ("Grep", {"pattern": "CLIENTE", "path": "output/s1"}),
        ("Bash", {"command": "anonimizza --agente maschera \"C:\\commesse\\0864\\Stima costi.xlsx\" --commessa 0864"}),
        ("Bash", {"command": ".venv/Scripts/python -m anonimizza.cli --agente ricostruisci --sessione s1"}),
        ("Bash", {"command": "ls dizionari"}),
        ("Bash", {"command": "pytest -q"}),
    ],
)
def test_permessi(strumento, dati):
    assert esito(strumento, **dati) == 0


def test_cli_agente_senza_valori(campioni, base, monkeypatch, capsys):
    """In modalita' agente l'uscita e' JSON e non contiene valori veri."""
    from anonimizza import cli

    monkeypatch.delenv("ANONIMIZZA_PASSWORD", raising=False)
    assert cli.main(["--base", str(base), "--agente", "maschera", str(campioni["word"]), "--commessa", "esempio"]) == 1
    assert "ANONIMIZZA_PASSWORD" in json.loads(capsys.readouterr().out)["messaggio"]

    monkeypatch.setenv("ANONIMIZZA_PASSWORD", "password-di-prova")
    assert cli.main(["--base", str(base), "--agente", "maschera", str(campioni["word"]), "--commessa", "esempio"]) == 0
    uscita = json.loads(capsys.readouterr().out)
    pulito = uscita["file_pulito"]
    risposta = uscita["file_risposta_da_scrivere"]
    with open(pulito, encoding="utf-8") as f, open(risposta, "w", encoding="utf-8") as g:
        g.write(f.read().replace("si concluderanno entro", "termineranno entro"))
    assert cli.main(["--base", str(base), "--agente", "ricostruisci", "--sessione", uscita["sessione"]]) == 0
    testo = capsys.readouterr().out
    ricostruzione = json.loads(testo)
    assert ricostruzione["esito"] == "ok" and "P011" in ricostruzione["report"]
    for vero in ["Mario Rossi", "Acme", "Borgo Fittizio"]:
        assert vero not in testo

    # Un blocco per fuga non mostra il valore trovato
    from anonimizza import flusso
    from anonimizza.controllo import Fuga

    def bloccato(*a, **k):
        raise flusso.ErroreFuga([Fuga("riga 3", "Mario Rossi", True, "valore del dizionario")])

    monkeypatch.setattr(flusso, "maschera", bloccato)
    assert cli.main(["--base", str(base), "--agente", "maschera", str(campioni["word"]), "--commessa", "esempio"]) == 2
    testo = capsys.readouterr().out
    assert json.loads(testo)["esito"] == "bloccato" and "Mario Rossi" not in testo
