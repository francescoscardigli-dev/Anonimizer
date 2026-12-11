"""Round-trip Word e PDF."""

import re

import docx
import pytest

from anonimizza import flusso
from anonimizza.formati.word import leggi_blocchi

from conftest import PASSWORD

SENSIBILI = ["Acme", "Borgo Fittizio", "Mario Rossi", "Giulia Bianchi", "mario.rossi@", "4500123456",
             "9999-PRC", "9999-DWG", "Rossi", "Aurora", "TG-7", "9876 5432", "Ingegneria Esempio"]


def _assenti(testo):
    for vero in SENSIBILI:
        assert not re.search(rf"(?<!\w){re.escape(vero)}", testo, re.IGNORECASE), vero


def _testi(percorso):
    d = docx.Document(percorso)
    return [p.text for p in d.paragraphs], [[c.text for c in r.cells] for r in d.tables[0].rows]


# ------------------------------------------------------------------------- Word
def test_word_pulito(campioni, base):
    r = flusso.maschera(campioni["word"], "esempio", PASSWORD, base=base)
    testo = r.file_pulito.read_text(encoding="utf-8")
    _assenti(testo)
    assert "### P002 · Normal" in testo and "### T01-R2-C2" in testo
    assert flusso.verifica(r.file_pulito, commessa="esempio", base=base) == []


def test_word_round_trip_identico(campioni, base):
    r = flusso.maschera(campioni["word"], "esempio", PASSWORD, base=base)
    rr = flusso.ricostruisci(r.file_pulito, r.sessione, PASSWORD, base=base)
    assert not rr.report.ha_anomalie(), rr.report.testo()
    assert rr.file_prodotti[0].read_bytes() == campioni["word"].read_bytes()


def test_word_con_modifiche(campioni, base):
    r = flusso.maschera(campioni["word"], "esempio", PASSWORD, base=base)
    blocchi = leggi_blocchi(r.file_pulito.read_text(encoding="utf-8"))
    righe = []
    for id_, stile, testo in blocchi:
        if id_ == "P003":
            continue  # paragrafo eliminato (con EMAIL_2 e TELEFONO_1)
        if id_ == "P011":
            testo = testo.replace("30/06/2026", "31/07/2026")
        if id_ == "T01-R3-C3":
            testo = "[[TELEFONO_2]]\n[[EMAIL_2]]"  # due paragrafi nella cella
        righe += [f"### {id_}" + (f" · {stile}" if stile else ""), testo, ""]
        if id_ == "P002":
            righe += ["### NUOVO", "Il sopralluogo presso [[SITO_1]] e' previsto a maggio.", ""]
        if id_ == "P009":
            righe += ["### NUOVO · Normal", "Il gruppo e' composto come segue.", ""]
    risposta = base / "risposta.md"
    risposta.write_text("```markdown\n" + "\n".join(righe) + "\n```", encoding="utf-8")

    rr = flusso.ricostruisci(risposta, r.sessione, PASSWORD, base=base)
    assert rr.report.segnaposto_spariti == {"[[TELEFONO_1]]"}  # era solo in P003
    assert not rr.report.anomalie and not rr.report.segnaposto_sconosciuti
    assert rr.report.eliminati == ["P003"]
    assert sorted(rr.report.modificati) == ["P011", "T01-R3-C3"]
    assert len(rr.report.aggiunti) == 2

    d = docx.Document(rr.file_prodotti[0])
    paragrafi = d.paragraphs
    testi = [p.text for p in paragrafi]
    i = testi.index("Il sopralluogo presso Centrale di Borgo Fittizio e' previsto a maggio.")
    assert testi[i - 1].startswith("Il cliente Acme Energia S.p.A.")
    assert paragrafi[i].style.name == "Normal"  # stile del paragrafo precedente
    j = testi.index("Il gruppo e' composto come segue.")
    assert testi[j - 1] == "Gruppo di lavoro" and paragrafi[j].style.name == "Normal"
    assert not any(t.startswith("Referente tecnico") for t in testi)
    assert any("31/07/2026" in t and "Ingegneria Esempio S.r.l." in t for t in testi)
    # Paragrafo non modificato: il grassetto su "Acme Energia S.p.A." e' intatto
    p2 = paragrafi[testi.index(next(t for t in testi if t.startswith("Il cliente")))]
    assert [r.text for r in p2.runs if r.bold] == ["Acme Energia S.p.A."]
    cella = d.tables[0].cell(2, 2)
    assert [p.text for p in cella.paragraphs] == ["+39 02 1234 5678", "g.bianchi@acme-energia.example"]
    assert d.tables[0].cell(1, 1).text == "Mario Rossi"
    # Intestazione di pagina non toccata
    assert d.sections[0].header.paragraphs[0].text.startswith("Acme Energia S.p.A.")


def test_word_paragrafo_con_grassetto_modificato(campioni, base):
    r = flusso.maschera(campioni["word"], "esempio", PASSWORD, base=base)
    testo = r.file_pulito.read_text(encoding="utf-8").replace("ha richiesto la revisione", "ha chiesto la revisione")
    risposta = base / "risposta.md"
    risposta.write_text(testo, encoding="utf-8")
    rr = flusso.ricostruisci(risposta, r.sessione, PASSWORD, base=base)
    assert rr.report.modificati == ["P002"]
    assert any("semplificata" in a for a in rr.report.avvisi)
    testi, _ = _testi(rr.file_prodotti[0])
    assert any(t.startswith("Il cliente Acme Energia S.p.A. ha chiesto") for t in testi)


# ------------------------------------------------------------------------- PDF
def test_pdf_round_trip(campioni, base):
    r = flusso.maschera(campioni["pdf"], "esempio", PASSWORD, base=base)
    testo = r.file_pulito.read_text(encoding="utf-8")
    _assenti(testo)
    assert "### PAGINA 1" in testo

    risposta = base / "risposta.md"
    risposta.write_text(
        "# Sintesi del verbale\n\n- Presenti: [[PERSONA_1]] e [[PERSONA_2]]\n- Documento: [[CODICE_DOC_1]]\n"
        "\nTesto con **grassetto** e [[CLIENTE_7]].\n",
        encoding="utf-8",
    )
    rr = flusso.ricostruisci(risposta, r.sessione, PASSWORD, base=base)
    assert rr.report.segnaposto_sconosciuti == {"[[CLIENTE_7]]"}
    docx_out, md_out = rr.file_prodotti
    assert docx_out.suffix == ".docx" and md_out.suffix == ".md"
    md = md_out.read_text(encoding="utf-8")
    assert "Mario Rossi" in md and "9999-PRC-EL-001-A" in md
    d = docx.Document(docx_out)
    assert d.paragraphs[0].style.name == "Heading 1"
    assert any(p.style.name == "List Bullet" and "Mario Rossi" in p.text for p in d.paragraphs)
