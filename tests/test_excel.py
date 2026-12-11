"""Round-trip Excel: maschera -> finta risposta di Claude -> ricostruisci."""

import io
import json
import zipfile

import openpyxl
import pytest

from anonimizza import flusso
from anonimizza.formati import excel

from conftest import PASSWORD, ricalcola_con_libreoffice, soffice_disponibile

FOGLIO = "Stima Borgo Fittizio"


def _maschera(campioni, base, **kwargs):
    return flusso.maschera(campioni["excel"], "esempio", PASSWORD, base=base, **kwargs)


def _celle(percorso):
    """Valori, formule e stili di tutte le celle, per confrontare due file."""
    wb = openpyxl.load_workbook(percorso)
    risultato = {}
    for ws in wb.worksheets:
        for (r, c), cell in ws._cells.items():
            risultato[(ws.title, cell.coordinate)] = (
                cell.value,
                cell.number_format,
                cell.font.b,
                cell.fill.fgColor.rgb,
            )
    return risultato


def _scrivi_risposta(cartella, dati) -> str:
    percorso = cartella / "risposta.json"
    percorso.write_text("Ecco il file aggiornato:\n```json\n" + json.dumps(dati, ensure_ascii=False) + "\n```\n", encoding="utf-8")
    return percorso


def test_pulito_senza_dati_sensibili(campioni, base):
    r = _maschera(campioni, base)
    testo = r.file_pulito.read_text(encoding="utf-8")
    for vero in ["Acme", "Borgo Fittizio", "Mario Rossi", "Giulia Bianchi", "mario.rossi@", "4500123456",
                 "1234567890", "RSSMRA80A01H501U", "1234 5678", "TG-7", "9999-PRC"]:
        assert vero.lower() not in testo.lower(), vero
    dati = json.loads(testo)
    note = {c["cella"]: c for c in dati["fogli"][1]["celle"]}
    assert note["A7"]["valore"].startswith("[[PARTITA_IVA_")  # P.IVA salvata come numero
    assert "[[CLIENTE_" in dati["fogli"][0]["celle"][-1]["valore"]  # stringa dentro formula
    assert flusso.verifica(r.file_pulito, commessa="esempio", base=base) == []


def test_round_trip_senza_modifiche_identico(campioni, base):
    r = _maschera(campioni, base)
    rr = flusso.ricostruisci(r.file_pulito, r.sessione, PASSWORD, base=base)
    assert not rr.report.ha_anomalie()
    assert rr.file_prodotti[0].read_bytes() == campioni["excel"].read_bytes()
    assert _celle(rr.file_prodotti[0]) == _celle(campioni["excel"])


def test_password_errata(campioni, base):
    r = _maschera(campioni, base)
    with pytest.raises(Exception, match="Password errata"):
        flusso.ricostruisci(r.file_pulito, r.sessione, "sbagliata", base=base)


def _modifica_come_claude(dati):
    """Simula una rielaborazione: prezzo cambiato, testo cambiato, riga nuova,
    formula condivisa modificata, totale esteso, cella svuotata."""
    foglio = dati["fogli"][0]
    celle = {c["cella"]: c for c in foglio["celle"]}
    celle["E7"]["valore"] = 1300
    celle["B6"]["valore"] = "Ispezione approfondita caldaia [[CLIENTE_1_V2]]"
    celle["F6"]["valore"] = "=D6*E6*1.1"  # cella "master" della formula condivisa
    celle["F13"]["valore"] = "=SUM(F6:F12)"
    celle["B7"]["valore"] = celle["B7"]["valore"].replace("[[IMPIANTO_1_V2]]", "[[ impianto 1 v2 ]]")
    foglio["celle"] = [c for c in foglio["celle"] if c["cella"] != "A17"]
    foglio["celle"] += [
        {"cella": "A12", "valore": "V07"},
        {"cella": "B12", "valore": "Collaudo presso [[SITO_1]]"},
        {"cella": "D12", "valore": 2},
        {"cella": "E12", "valore": 400},
        {"cella": "F12", "valore": "=D12*E12", "formula": True},
    ]
    return dati


def test_round_trip_con_modifiche(campioni, base):
    r = _maschera(campioni, base)
    dati = _modifica_come_claude(json.loads(r.file_pulito.read_text(encoding="utf-8")))
    rr = flusso.ricostruisci(_scrivi_risposta(base, dati), r.sessione, PASSWORD, base=base)
    # Svuotando A17 sparisce l'unico [[CLIENTE_1_V3]] ("Acme Energia"): e' giusto che il report lo segnali
    assert rr.report.segnaposto_spariti == {"[[CLIENTE_1_V3]]"}
    assert not rr.report.anomalie and not rr.report.segnaposto_sconosciuti, rr.report.testo()
    assert rr.report.segnaposto_corretti == {"[[ impianto 1 v2 ]]": "[[IMPIANTO_1_V2]]"}
    assert len(rr.report.modificati) == 4 and len(rr.report.aggiunti) == 5 and len(rr.report.eliminati) == 1

    prodotto = rr.file_prodotti[0]
    wb = openpyxl.load_workbook(prodotto)
    ws = wb[FOGLIO]
    assert ws["E7"].value == 1300
    assert ws["B6"].value == "Ispezione approfondita caldaia Acme"
    assert ws["B12"].value == "Collaudo presso Centrale di Borgo Fittizio"
    assert ws["F6"].value == "=D6*E6*1.1"
    assert [ws[f"F{r}"].value for r in range(7, 12)] == [f"=D{r}*E{r}" for r in range(7, 12)]
    assert ws["F12"].value == "=D12*E12"
    assert ws["A17"].value is None
    assert ws["E12"].number_format == "#,##0.00"  # stile preso dalla cella sopra
    assert ws["A1"].font.b and ws["A1"].value == "Stima dei costi - Acme Energia S.p.A."

    # Il resto del file e' intatto: grafico, larghezze, altro foglio
    with zipfile.ZipFile(prodotto) as z, zipfile.ZipFile(campioni["excel"]) as zo:
        assert z.read("xl/charts/chart1.xml") == zo.read("xl/charts/chart1.xml")
        assert z.read("xl/styles.xml") == zo.read("xl/styles.xml")
        assert z.read("xl/worksheets/sheet2.xml") == zo.read("xl/worksheets/sheet2.xml")
    assert ws.column_dimensions["B"].width == 34

    if soffice_disponibile():  # Excel (qui LibreOffice) apre il file e ricalcola
        ricalcolato = ricalcola_con_libreoffice(prodotto, base / "lo")
        v = openpyxl.load_workbook(ricalcolato, data_only=True)[FOGLIO]
        assert v["F6"].value == pytest.approx(40 * 85 * 1.1)
        assert v["F7"].value == pytest.approx(6 * 1300)
        assert v["F12"].value == 800
        atteso = 40 * 85 * 1.1 + 6 * 1300 + 120 * 18.5 + 5 * 640 + 2300 + 1500 + 800
        assert v["F13"].value == pytest.approx(atteso)


def test_numeri_scalati(campioni, base):
    r = _maschera(campioni, base, colonne_scalate=f"'{FOGLIO}'!E:E")
    dati = json.loads(r.file_pulito.read_text(encoding="utf-8"))
    celle = {c["cella"]: c for c in dati["fogli"][0]["celle"]}
    assert celle["E7"]["scalato"] and celle["E7"]["valore"] != 1250
    assert "scalato" not in celle["D7"]
    assert "risultato" not in celle["F7"]  # niente valori calcolati veri
    assert "NUMERI IN SCALA" in r.file_istruzioni.read_text(encoding="utf-8")

    # Claude aumenta tutti i prezzi del 10%
    for c in dati["fogli"][0]["celle"]:
        if c.get("scalato"):
            c["valore"] = round(c["valore"] * 1.1, 4)
    rr = flusso.ricostruisci(_scrivi_risposta(base, dati), r.sessione, PASSWORD, base=base)
    ws = openpyxl.load_workbook(rr.file_prodotti[0])[FOGLIO]
    assert ws["E7"].value == pytest.approx(1375, abs=1e-3)
    assert ws["E8"].value == pytest.approx(20.35, abs=1e-3)


def test_anomalie_segnaposto(campioni, base):
    r = _maschera(campioni, base)
    dati = json.loads(r.file_pulito.read_text(encoding="utf-8"))
    celle = {c["cella"]: c for c in dati["fogli"][0]["celle"]}
    celle["A1"]["valore"] = "Stima dei costi - [[CLIENTE_9]]"  # inventato
    celle["A2"]["valore"] = "Sito: [[sito_1]] - impianto [IMPIANTO_1]"  # storpiati ma correggibili
    celle["A3"]["valore"] = "Redatta da: [[persona_7]] ([[EMAIL_1]])"  # storpiato, PERSONA_7 non esiste
    rr = flusso.ricostruisci(_scrivi_risposta(base, dati), r.sessione, PASSWORD, base=base)
    assert rr.report.ha_anomalie()
    assert "[[CLIENTE_9]]" in rr.report.segnaposto_sconosciuti
    assert rr.report.segnaposto_corretti == {"[[sito_1]]": "[[SITO_1]]", "[IMPIANTO_1]": "[[IMPIANTO_1]]"}
    assert rr.report.segnaposto_alterati == {"[[persona_7]]"}
    assert rr.report.segnaposto_spariti == {"[[PERSONA_1]]"}  # era solo in A3
    ws = openpyxl.load_workbook(rr.file_prodotti[0])[FOGLIO]
    assert ws["A2"].value == "Sito: Centrale di Borgo Fittizio - impianto Turbogas TG-7"
    assert "DA_VERIFICARE" in rr.file_prodotti[0].name
    assert "ATTENZIONE" in rr.file_report.read_text(encoding="utf-8")


def test_blocco_se_resta_un_dato(campioni, base, monkeypatch):
    """Se l'estrazione lasciasse passare un valore vero, il controllo blocca tutto."""
    originale = excel.estrai

    def estrai_bucato(*a, **k):
        dati, avvisi = originale(*a, **k)
        dati["fogli"][0]["celle"][0]["valore"] = "Stima per Acme Energia S.p.A."
        return dati, avvisi

    monkeypatch.setattr(excel, "estrai", estrai_bucato)
    with pytest.raises(flusso.ErroreFuga):
        _maschera(campioni, base)
    assert not (base / "output").exists() and not (base / "vault").exists()


def test_interpreta_scalate():
    i = excel.interpreta_scalate("Foglio1!E:E, 'Stima, costi'!G5:H40,Note!C3")
    assert [(x.foglio, x.min_col, x.max_col, x.min_riga, x.max_riga) for x in i] == [
        ("Foglio1", 5, 5, None, None),
        ("Stima, costi", 7, 8, 5, 40),
        ("Note", 3, 3, 3, 3),
    ]
