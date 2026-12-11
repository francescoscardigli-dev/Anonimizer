"""Formato PDF: solo estrazione del testo.

* **Estrazione**: il testo di ogni pagina (``pdfplumber``), mascherato, in un
  Markdown con una sezione "### PAGINA n" per pagina.
* **Ricostruzione**: il testo restituito da Claude, con i valori veri, diventa
  un documento Word (.docx) e un Markdown (.md). Il PDF originale NON viene
  ricreato: impaginazione e grafica non si possono ricostruire.

I PDF scansionati (immagini senza testo) non sono gestiti: servirebbe un OCR.
"""

from __future__ import annotations

import io
import re

import pdfplumber
from docx import Document

from ..mascheratore import Mascheratore, smaschera
from ..report import Report

INTESTAZIONE_FILE = "<!-- Testo estratto da un PDF e pseudonimizzato: leggi istruzioni_per_claude.txt -->"
RE_PAGINA = re.compile(r"^###\s+PAGINA\s+\d+\s*$", re.IGNORECASE)


def estrai(percorso, mascheratore: Mascheratore) -> tuple[str, list[str]]:
    righe = [INTESTAZIONE_FILE, ""]
    avvisi = []
    pagine_vuote = 0
    with pdfplumber.open(percorso) as pdf:
        for n, pagina in enumerate(pdf.pages, start=1):
            testo = pagina.extract_text() or ""
            if not testo.strip():
                pagine_vuote += 1
            righe += [f"### PAGINA {n}", mascheratore.maschera_testo(testo), ""]
        totale = len(pdf.pages)
    if pagine_vuote == totale:
        raise ValueError("Il PDF non contiene testo (forse e' una scansione): serve un OCR, non gestito.")
    if pagine_vuote:
        avvisi.append(f"{pagine_vuote} pagine senza testo (immagini o scansioni): non estratte.")
    return "\n".join(righe), avvisi


def _aggiungi_testo(paragrafo, testo: str) -> None:
    """Aggiunge testo gestendo il **grassetto** del Markdown."""
    for i, pezzo in enumerate(re.split(r"\*\*(.+?)\*\*", testo)):
        if pezzo:
            paragrafo.add_run(pezzo).bold = i % 2 == 1


def markdown_in_docx(testo: str) -> bytes:
    """Conversione semplice Markdown -> Word: titoli, elenchi, paragrafi, pagine."""
    doc = Document()
    prima_pagina = True
    for riga in testo.splitlines():
        pulita = riga.strip()
        if not pulita or pulita.startswith("<!--"):
            continue
        if RE_PAGINA.match(pulita):
            if not prima_pagina:
                doc.add_page_break()
            prima_pagina = False
            continue
        titolo = re.match(r"^(#{1,6})\s+(.*)$", pulita)
        elenco = re.match(r"^[-*•]\s+(.*)$", pulita)
        if titolo:
            doc.add_heading(titolo.group(2), level=min(len(titolo.group(1)), 4))
        elif elenco:
            _aggiungi_testo(doc.add_paragraph(style="List Bullet"), elenco.group(1))
        else:
            _aggiungi_testo(doc.add_paragraph(), pulita)
    uscita = io.BytesIO()
    doc.save(uscita)
    return uscita.getvalue()


def ricostruisci(risposta: str, mappa: dict[str, str], report: Report) -> tuple[bytes, str]:
    """Restituisce (docx, markdown) con i valori veri."""
    testo = risposta.strip()
    recinto = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", testo, re.DOTALL)
    if recinto:
        testo = recinto.group(1)
    testo = smaschera(testo, mappa, report.segnaposto_sconosciuti)
    report.avvisi.append("PDF: il risultato e' un Word/Markdown; impaginazione e grafica del PDF non sono ricreate.")
    return markdown_in_docx(testo), testo + "\n"
