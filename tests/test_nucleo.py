"""Test di dizionario, mascheratore, controllo anti-fuga, vault e CLI."""

import pytest

from anonimizza import cli, flusso, vault
from anonimizza.controllo import controlla_fughe
from anonimizza.dizionario import carica_dizionario
from anonimizza.mascheratore import Mascheratore, correggi_segnaposto, smaschera, trova_segnaposto_alterati

from conftest import PASSWORD, RADICE


@pytest.fixture
def diz():
    return carica_dizionario(RADICE / "dizionari", "esempio")


def test_varianti_e_ripristino_esatto(diz):
    m = Mascheratore(diz)
    testo = "Acme Energia S.p.A. (ACME, acme energia) presso BF; bf resta minuscolo."
    pulito = m.maschera_testo(testo)
    assert pulito == "[[CLIENTE_1]] ([[CLIENTE_1_V2]], [[CLIENTE_1_V3]]) presso [[SITO_1_V2]]; bf resta minuscolo."
    assert smaschera(pulito, m.mappa) == testo
    # stesso valore -> stesso segnaposto
    assert m.maschera_testo("di nuovo ACME") == "di nuovo [[CLIENTE_1_V2]]"


def test_regole_regex(diz):
    m = Mascheratore(diz)
    pulito = m.maschera_testo(
        "Tel. 02 1234 5678, cell. +39 333 1234567, mail a.b@c.it, data 01-02-2026 e 15/03/2026, "
        "importo 1.250.000 euro, P.IVA 12345678903, P.IVA errata 12345678900, CF RSSMRA80A01H501U, "
        "ordine n. 4500123456, doc 0864-PRC-EL-001-A"
    )
    assert "[[TELEFONO_1]]" in pulito and "[[TELEFONO_2]]" in pulito and "[[EMAIL_1]]" in pulito
    assert "01-02-2026" in pulito and "15/03/2026" in pulito and "1.250.000" in pulito
    assert "[[PARTITA_IVA_1]]" in pulito and "12345678900" in pulito  # cifra di controllo sbagliata
    assert "[[CODICE_FISCALE_1]]" in pulito and "ordine n. [[ORDINE_1]]" in pulito
    assert "[[CODICE_DOC_1]]" in pulito


def test_parole_che_contengono_un_nome(diz):
    m = Mascheratore(diz)
    assert m.maschera_testo("Acmeplast e Rossini") == "Acmeplast e Rossini"
    fughe = controlla_fughe([("x", "Acmeplast")], diz)
    assert fughe and not fughe[0].certa  # sospetto, non certo


def test_segnaposto_alterati():
    testo = "[[CLIENTE_1]] [[cliente_1]] [CLIENTE_2] [[ CLIENTE 3 ]]"
    assert trova_segnaposto_alterati(testo, {"CLIENTE"}) == {"[[cliente_1]]", "[CLIENTE_2]", "[[ CLIENTE 3 ]]"}
    sconosciuti = set()
    assert smaschera("[[CLIENTE_1]] e [[CLIENTE_5]]", {"[[CLIENTE_1]]": "Acme"}, sconosciuti) == "Acme e [[CLIENTE_5]]"
    assert sconosciuti == {"[[CLIENTE_5]]"}


def test_vault(tmp_path):
    vault.crea_vault(tmp_path, "s1", "segreta123", {"formato": "excel"}, {"mappa": {"a": "b"}}, b"originale")
    _, dati, originale = vault.apri_vault(tmp_path, "s1", "segreta123")
    assert dati["mappa"] == {"a": "b"} and originale == b"originale"
    with pytest.raises(vault.PasswordErrata):
        vault.apri_vault(tmp_path, "s1", "sbagliata")
    # nei file cifrati i valori non compaiono in chiaro
    assert b"originale" not in (tmp_path / "s1" / "originale.enc").read_bytes()
    assert vault.elenca_sessioni(tmp_path)[0]["sessione"] == "s1"


def test_sospetti_bloccano_se_non_accettati(campioni, base):
    """Un valore dentro un'altra parola blocca il mascheramento, salvo --accetta-sospetti."""
    voce = '\n  ALTRO:\n    - valore: "Progetto Aurora"\n    - valore: "Ispezione"\n'
    yaml = (base / "dizionari" / "esempio.yaml").read_text(encoding="utf-8")
    yaml = yaml.replace('  ALTRO:\n    - valore: "Progetto Aurora"\n', voce.lstrip("\n"))
    (base / "dizionari" / "esempio.yaml").write_text(yaml + "\n", encoding="utf-8")
    # "Ispezione" viene mascherato, ma "Ispezioneextra" no: lo inseriamo nel foglio
    import openpyxl

    wb = openpyxl.load_workbook(campioni["excel"])
    wb["Note"]["C1"] = "Ispezioneextra"
    file = base / "test.xlsx"
    wb.save(file)
    with pytest.raises(flusso.ErroreFuga) as e:
        flusso.maschera(file, "esempio", PASSWORD, base=base)
    assert all(not f.certa for f in e.value.fughe)
    r = flusso.maschera(file, "esempio", PASSWORD, base=base, accetta_sospetti=True)
    assert r.sospetti_accettati


def test_cli_completa(campioni, base, monkeypatch, capsys):
    monkeypatch.setenv("ANONIMIZZA_PASSWORD", PASSWORD)
    assert cli.main(["--base", str(base), "maschera", str(campioni["excel"]), "--commessa", "esempio"]) == 0
    sessione = vault.elenca_sessioni(base / "vault")[0]["sessione"]
    pulito = base / "output" / sessione / "pulito.json"
    assert cli.main(["--base", str(base), "verifica", str(pulito), "--sessione", sessione]) == 0
    assert cli.main(["--base", str(base), "ricostruisci", str(pulito), "--sessione", sessione]) == 0
    assert cli.main(["--base", str(base), "sessioni"]) == 0
    assert sessione in capsys.readouterr().out
    # un file con un dato vero viene segnalato
    sporco = base / "sporco.md"
    sporco.write_text("Riunione con Mario Rossi", encoding="utf-8")
    assert cli.main(["--base", str(base), "verifica", str(sporco), "--commessa", "esempio"]) == 2
    assert cli.main(["--base", str(base), "maschera", "x.xls", "--commessa", "esempio"]) == 1


def test_correzione_segnaposto():
    mappa = {"[[CLIENTE_1]]": "Acme", "[[CLIENTE_1_V2]]": "ACME", "[[PARTITA_IVA_1]]": "12345678903"}
    testo = "[[cliente_1]], [CLIENTE_1], [[CLIENTE 01 V2]], [[partita iva 1]], [[CLIENTE_1]], [[cliente_3]]"
    corretto, corretti, non_corretti = correggi_segnaposto(testo, mappa)
    assert corretto == "[[CLIENTE_1]], [[CLIENTE_1]], [[CLIENTE_1_V2]], [[PARTITA_IVA_1]], [[CLIENTE_1]], [[cliente_3]]"
    assert corretti == {
        "[[cliente_1]]": "[[CLIENTE_1]]",
        "[CLIENTE_1]": "[[CLIENTE_1]]",
        "[[CLIENTE 01 V2]]": "[[CLIENTE_1_V2]]",
        "[[partita iva 1]]": "[[PARTITA_IVA_1]]",
    }
    assert non_corretti == {"[[cliente_3]]"}


@pytest.mark.parametrize(
    "testo,mascherato",
    [
        ("Importo 345.678.901 euro", False),  # puntini e nessun contesto: e' un importo
        ("tel. 345.678.901", True),
        ("Contatto: 347.12.34.567", True),
        ("cell 333-1234567", True),
        ("333-1234567 da solo", False),
        ("333 1234567", True),  # formato tipico di cellulare: sempre
        ("333 123 4567", True),
        ("02 1234 5678", True),  # fisso: sempre
        ("+39 345.678.9012", True),  # prefisso internazionale: sempre
    ],
)
def test_telefono_con_contesto(diz, testo, mascherato):
    assert ("[[TELEFONO_" in Mascheratore(diz).maschera_testo(testo)) is mascherato
