"""Genera i file d'esempio FINTI in samples/ (tutti i dati sono inventati).

Uso:  python scripts/genera_campioni.py [cartella_destinazione]

* stima_costi_esempio.xlsx : stima di costo con cliente, sito, persone, prezzi,
  formule (anche "condivise", come le salva Excel), un grafico e un secondo foglio;
* relazione_esempio.docx   : relazione con nomi, email, codici documento, tabella;
* verbale_esempio.pdf      : verbale di riunione di una pagina.
"""

from __future__ import annotations

import io
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font, PatternFill


def partita_iva_finta(base10: str = "1234567890") -> str:
    """Partita IVA inventata ma con cifra di controllo corretta."""
    somma = 0
    for i, c in enumerate(base10):
        n = int(c)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        somma += n
    return base10 + str((10 - somma % 10) % 10)


PIVA = partita_iva_finta()
FOGLIO = "Stima Borgo Fittizio"


# ----------------------------------------------------------------------------- Excel
def _rendi_formule_condivise(dati_xlsx: bytes) -> bytes:
    """Trasforma le formule F7:F11 in una formula condivisa con F6 (come fa Excel),
    per verificare che la ricostruzione le gestisca."""
    zin = zipfile.ZipFile(io.BytesIO(dati_xlsx))
    uscita = io.BytesIO()
    with zipfile.ZipFile(uscita, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            dati = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                xml = dati.decode("utf-8")
                xml, n = re.subn(
                    r'(<c r="F6"(?: s="\d+")?>)<f>D6\*E6</f>',
                    r'\1<f t="shared" ref="F6:F11" si="0">D6*E6</f>',
                    xml,
                )
                assert n == 1, "formula master F6 non trovata"
                for r in range(7, 12):
                    xml = re.sub(
                        rf'<c r="F{r}"( s="\d+")?><f>D{r}\*E{r}</f>',
                        rf'<c r="F{r}"\1><f t="shared" si="0"/>',
                        xml,
                    )
                assert 't="shared" si="0"/>' in xml, "conversione formule condivise fallita"
                dati = xml.encode("utf-8")
            zout.writestr(item, dati)
    return uscita.getvalue()


def crea_excel(percorso: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = FOGLIO
    grassetto = Font(bold=True)
    ws["A1"] = "Stima dei costi - Acme Energia S.p.A."
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Sito: Centrale di Borgo Fittizio - impianto Turbogas TG-7"
    ws["A3"] = "Redatta da: Mario Rossi (mario.rossi@ingegneria-esempio.it)"
    ws["E3"] = "Data:"
    ws["F3"] = datetime(2026, 3, 15)
    ws["F3"].number_format = "DD/MM/YYYY"

    intestazioni = ["Codice", "Descrizione", "UM", "Quantità", "Prezzo unitario", "Totale"]
    for col, testo in enumerate(intestazioni, start=1):
        c = ws.cell(row=5, column=col, value=testo)
        c.font = grassetto
        c.fill = PatternFill("solid", fgColor="DDEBF7")

    voci = [
        ("V01", "Ispezione caldaia Acme", "h", 40, 85.0),
        ("V02", "Sostituzione valvole TG-7", "cad", 6, 1250.0),
        ("V03", "Ponteggi area BF", "m2", 120, 18.5),
        ("V04", "Assistenza ing. Rossi", "gg", 5, 640.0),
        ("V05", "Trasporti", "a corpo", 1, 2300.0),
        ("V06", "Imprevisti", "a corpo", 1, 1500.0),
    ]
    for i, (cod, descr, um, qta, prezzo) in enumerate(voci, start=6):
        ws.cell(row=i, column=1, value=cod)
        ws.cell(row=i, column=2, value=descr)
        ws.cell(row=i, column=3, value=um)
        ws.cell(row=i, column=4, value=qta)
        ws.cell(row=i, column=5, value=prezzo).number_format = "#,##0.00"
        ws.cell(row=i, column=6, value=f"=D{i}*E{i}").number_format = "#,##0.00"

    ws["E13"] = "Totale imponibile"
    ws["F13"] = "=SUM(F6:F11)"
    ws["E14"] = "IVA 22%"
    ws["F14"] = "=F13*0.22"
    ws["E15"] = "Totale"
    ws["F15"] = "=F13+F14"
    for r in (13, 14, 15):
        ws[f"F{r}"].number_format = "#,##0.00"
        ws[f"E{r}"].font = grassetto
    ws["A17"] = '=CONCATENATE("Offerta per ","Acme Energia"," - rev. A")'
    ws.column_dimensions["B"].width = 34
    ws.column_dimensions["E"].width = 18
    ws.column_dimensions["F"].width = 16

    grafico = BarChart()
    grafico.title = "Costi per voce"
    grafico.add_data(Reference(ws, min_col=6, min_row=5, max_row=11), titles_from_data=True)
    grafico.set_categories(Reference(ws, min_col=1, min_row=6, max_row=11))
    ws.add_chart(grafico, "H5")

    note = wb.create_sheet("Note")
    note["A1"] = "Riferimenti"
    note["A2"] = "Referente cliente: Giulia Bianchi, tel. +39 02 1234 5678, cell. 333 123 4567"
    note["A3"] = f"P.IVA Acme Energia S.p.A.: {PIVA}"
    note["A4"] = "Rif. ordine: OdA 4500123456"
    note["A5"] = "Documento di riferimento: 9999-PRC-EL-001-A"
    note["A6"] = "Codice fiscale referente: RSSMRA80A01H501U"
    note["A7"] = int(PIVA)  # partita IVA salvata come numero
    note["A8"] = f"='{FOGLIO}'!F15"
    note["B8"] = "Totale riportato dal foglio di stima"

    buffer = io.BytesIO()
    wb.save(buffer)
    percorso.write_bytes(_rendi_formule_condivise(buffer.getvalue()))


# ----------------------------------------------------------------------------- Word
def crea_word(percorso: Path) -> None:
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "Acme Energia S.p.A. - Progetto Aurora - riservato"
    doc.add_heading("Relazione tecnica - Progetto Aurora", level=1)
    p = doc.add_paragraph("Il cliente ")
    p.add_run("Acme Energia S.p.A.").bold = True
    p.add_run(" ha richiesto la revisione dell'impianto Turbogas TG-7 presso la Centrale di Borgo Fittizio.")
    doc.add_paragraph(
        "Referente tecnico: Mario Rossi (mario.rossi@ingegneria-esempio.it, tel. 02 9876 5432). "
        "Per il cliente segue Giulia Bianchi (g.bianchi@acme-energia.example)."
    )
    doc.add_paragraph("")
    doc.add_heading("Documenti di riferimento", level=2)
    doc.add_paragraph("Specifica tecnica 9999-PRC-EL-001-A", style="List Bullet")
    doc.add_paragraph("Disegno di insieme 9999-DWG-ME-014-B", style="List Bullet")
    doc.add_paragraph("Ordine OdA 4500123456 del 15/03/2026", style="List Bullet")
    doc.add_heading("Gruppo di lavoro", level=2)
    tabella = doc.add_table(rows=3, cols=3)
    tabella.style = "Table Grid"
    righe = [
        ("Ruolo", "Nome", "Contatto"),
        ("Capo progetto", "Mario Rossi", "mario.rossi@ingegneria-esempio.it"),
        ("Referente cliente", "Giulia Bianchi", "+39 02 1234 5678"),
    ]
    for r, valori in enumerate(righe):
        for c, valore in enumerate(valori):
            tabella.cell(r, c).text = valore
    doc.add_heading("Conclusioni", level=2)
    conclusione = doc.add_paragraph(
        "Ingegneria Esempio S.r.l. conferma che le attivita' presso BF si concluderanno entro il 30/06/2026."
    )
    conclusione.runs[0].font.size = Pt(11)
    doc.add_paragraph("Firmato: ing. Rossi")
    doc.save(percorso)


# ----------------------------------------------------------------------------- PDF
def crea_pdf(percorso: Path) -> None:
    """PDF minimale di una pagina scritto a mano (nessuna libreria necessaria)."""
    righe = [
        "Verbale di riunione - Progetto Aurora",
        "",
        "Data: 20/03/2026 - Luogo: Centrale di Borgo Fittizio",
        "Presenti: Mario Rossi (Ingegneria Esempio S.r.l.), Giulia Bianchi (Acme Energia S.p.A.)",
        "",
        "1. Avanzamento: completata l'ispezione del Turbogas TG-7.",
        "2. Documenti: emessa la specifica 9999-PRC-EL-001-A.",
        "3. Ordine: confermato OdA 4500123456.",
        "4. Contatti: mario.rossi@ingegneria-esempio.it, tel. 333 123 4567.",
        "",
        "Prossima riunione: 10/04/2026.",
    ]

    def esc(t: str) -> str:
        return t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    flusso = ["BT", "/F1 11 Tf", "14 TL", "60 780 Td"]
    for riga in righe:
        flusso.append(f"({esc(riga)}) Tj T*")
    flusso.append("ET")
    contenuto = "\n".join(flusso).encode("cp1252")

    oggetti = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(contenuto)).encode() + b" >>\nstream\n" + contenuto + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    posizioni = []
    for i, obj in enumerate(oggetti, start=1):
        posizioni.append(len(pdf))
        pdf += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(oggetti) + 1}\n0000000000 65535 f \n".encode()
    for pos in posizioni:
        pdf += f"{pos:010d} 00000 n \n".encode()
    pdf += f"trailer\n<< /Size {len(oggetti) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    percorso.write_bytes(bytes(pdf))


def genera(cartella: Path) -> dict[str, Path]:
    cartella = Path(cartella)
    cartella.mkdir(parents=True, exist_ok=True)
    file = {
        "excel": cartella / "stima_costi_esempio.xlsx",
        "word": cartella / "relazione_esempio.docx",
        "pdf": cartella / "verbale_esempio.pdf",
    }
    crea_excel(file["excel"])
    crea_word(file["word"])
    crea_pdf(file["pdf"])
    return file


if __name__ == "__main__":
    destinazione = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "samples"
    for tipo, p in genera(destinazione).items():
        print(f"Creato {tipo}: {p}")
