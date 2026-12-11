"""Test di "anonimizza controlla-dizionario"."""

import json

from anonimizza import cli
from anonimizza.controlla_dizionario import controlla

from conftest import RADICE

# Dizionario volutamente sbagliato (dati inventati)
SBAGLIATO = """\
commessa: "prova"
voci:
  CLIENTE:
    - valore: "Altra Ditta S.r.l."
  CLIENTE:
    - valore: "Fittizia Impianti S.p.A."
      varianti: ["Fittizia", "Centrale"]
  SITO:
    - valore: "Stabilimento di Pianura Finta"
      variante: ["Pianura Finta"]
    - valore: "Fittizia"
      varianti: "PF"
  PERSONA:
    - valore: "Anna Verdi"
      varianti: ["120", "Ver"]
regole:
  MATRICOLA:
    pattern: '\\bMAT-\\d{5}\\b'
    esempi_si: ["MAT-12345", "MAT 12345"]
    esempi_no: ["MAT-99999"]
  GENERICA:
    pattern: '\\d+'
    esempi_si: ["12"]
"""


def _scrivi(tmp_path, testo, nome="prova.yaml"):
    (tmp_path / "dizionari").mkdir(exist_ok=True)
    percorso = tmp_path / "dizionari" / nome
    percorso.write_text(testo, encoding="utf-8")
    return percorso


def test_dizionario_esempio_senza_errori():
    esito = controlla(RADICE / "dizionari", commessa="esempio")
    assert not esito.errori
    assert esito.riepilogo["regole_personalizzate"] == ["CODICE_DOC", "ORDINE"]


def test_problemi_trovati(tmp_path):
    esito = controlla(tmp_path / "dizionari", file=_scrivi(tmp_path, SBAGLIATO))
    errori = " | ".join(p.testo for p in esito.errori)
    avvisi = " | ".join(p.testo for p in esito.avvisi)
    assert "'CLIENTE' compare due volte" in errori
    assert "NON riconosce l'esempio da riconoscere 'MAT 12345'" in errori
    assert "riconosce 'MAT-99999'" in errori
    assert "campo sconosciuto 'variante'" in avvisi
    assert "'varianti' e' scritto come testo singolo" in avvisi
    assert "'Centrale': e' una parola comune" in avvisi
    assert "'120': numero corto" in avvisi
    assert "'Ver': 3 lettere non tutte maiuscole" in avvisi
    assert "'Fittizia': e' anche una forma di" in avvisi
    assert "'PF': solo 2 caratteri" in avvisi
    assert "Regola GENERICA: in un normale testo tecnico trova" in avvisi
    assert "Regola MATRICOLA: in un normale testo tecnico" not in avvisi


def test_formato_non_valido(tmp_path):
    esito = controlla(tmp_path, file=_scrivi(tmp_path, 'voci:\n  CLIENTE:\n    - valore: "A\n'))
    assert esito.errori and "YAML" in esito.errori[0].testo
    esito = controlla(tmp_path, file=_scrivi(tmp_path, "regole:\n  X:\n    pattern: '(abc'\n"))
    assert "Espressione regolare non valida nella regola X" in esito.errori[0].testo
    esito = controlla(tmp_path, file=_scrivi(tmp_path, "voci:\n  CLIENTE:\n    - varianti: [a]\n"))
    assert "senza 'valore'" in esito.errori[0].testo


def test_cli_e_modalita_agente_senza_valori(tmp_path, capsys):
    _scrivi(tmp_path, SBAGLIATO)
    assert cli.main(["--base", str(tmp_path), "controlla-dizionario", "--commessa", "prova"]) == 1
    assert "Centrale" in capsys.readouterr().out  # all'utente si mostrano i valori

    assert cli.main(["--base", str(tmp_path), "--agente", "controlla-dizionario", "--commessa", "prova"]) == 1
    uscita = capsys.readouterr().out
    dati = json.loads(uscita)
    assert dati["esito"] == "errori" and dati["errori"] and dati["avvisi"]
    for valore in ["Fittizia", "Centrale", "Anna Verdi", "Pianura", "MAT 12345", "MAT-99999", "120", "Ver'"]:
        assert valore not in uscita, valore

    _scrivi(tmp_path, 'voci:\n  CLIENTE:\n    - valore: "Ditta Inventata S.r.l."\n', "buono.yaml")
    assert cli.main(["--base", str(tmp_path), "--agente", "controlla-dizionario", "--commessa", "buono"]) == 0
    assert json.loads(capsys.readouterr().out)["esito"] == "ok"
