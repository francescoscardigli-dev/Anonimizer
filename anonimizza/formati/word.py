"""Formato Word (.docx).

* **Estrazione**: paragrafi del corpo e celle delle tabelle diventano blocchi
  Markdown con un ID::

      ### P012 · Normal        paragrafo 12 (con il nome dello stile)
      ### T03-R2-C4           tabella 3, riga 2, colonna 4

  I paragrafi vuoti non si estraggono (restano come sono).
* **Ricostruzione**: si parte dal documento originale e si toccano solo i
  blocchi cambiati: un paragrafo non modificato resta identico, con tutta la
  sua formattazione. In un paragrafo modificato il testo si riscrive con lo
  stile del paragrafo e la formattazione del suo primo pezzo di testo (un
  grassetto su una sola parola, per esempio, si perde: il report lo segnala).
  Immagini e campi presenti nel paragrafo restano al loro posto.
  I paragrafi nuovi ("### NUOVO") prendono lo stile del paragrafo precedente,
  oppure quello indicato con "### NUOVO · Stile".

Non si estraggono (e quindi restano invariati): intestazioni e piè di pagina,
note, caselle di testo, tabelle dentro altre tabelle, controlli di contenuto.
"""

from __future__ import annotations

import io
import re
from copy import deepcopy

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from ..mascheratore import Mascheratore, smaschera
from ..report import Report

RE_INTESTAZIONE = re.compile(r"^###\s+(NUOVO|P\d+|T\d+-R\d+-C\d+)(?:\s*·\s*(.*?))?\s*$")
INTESTAZIONE_FILE = "<!-- Documento Word pseudonimizzato: leggi istruzioni_per_claude.txt -->"

# Elementi di un run che contengono testo
_TESTUALI = {qn("w:t"), qn("w:tab"), qn("w:br"), qn("w:cr"), qn("w:noBreakHyphen"), qn("w:softHyphen")}
# Elementi da non toccare mai (immagini, campi, rimandi a note e commenti)
_SPECIALI = {
    qn("w:drawing"), qn("w:pict"), qn("w:object"), qn("w:fldChar"), qn("w:instrText"),
    qn("w:footnoteReference"), qn("w:endnoteReference"), qn("w:commentReference"),
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent",
}


# =============================================================== blocchi del documento
def _blocchi(doc):
    """Restituisce in ordine (id, oggetto, elemento_del_corpo) per paragrafi e celle."""
    corpo = doc._body
    n_par = n_tab = 0
    for el in doc.element.body.iterchildren():
        if el.tag == qn("w:p"):
            n_par += 1
            yield f"P{n_par:03d}", Paragraph(el, corpo), el
        elif el.tag == qn("w:tbl"):
            n_tab += 1
            tabella = Table(el, corpo)
            visti = set()  # le celle unite compaiono piu' volte: si prende la prima
            for r, riga in enumerate(tabella.rows, start=1):
                for c, cella in enumerate(riga.cells, start=1):
                    if cella._tc in visti:
                        continue
                    visti.add(cella._tc)
                    yield f"T{n_tab:02d}-R{r}-C{c}", cella, el


def _testo_cella(cella) -> str:
    return "\n".join(p.text for p in cella.paragraphs)


def estrai(percorso, mascheratore: Mascheratore) -> tuple[str, list[str]]:
    """Restituisce (markdown_pulito, avvisi)."""
    doc = Document(percorso)
    avvisi = []
    corpo = doc.element.body
    if corpo.find(".//" + qn("w:ins")) is not None or corpo.find(".//" + qn("w:del")) is not None:
        avvisi.append(
            "Il documento contiene revisioni non accettate: il testo inserito con le revisioni "
            "potrebbe non essere estratto. Meglio accettare/rifiutare le revisioni prima."
        )
    if corpo.find(qn("w:sdt")) is not None:
        avvisi.append("Il documento contiene controlli di contenuto: il loro testo non e' estratto.")
    avvisi.append("Intestazioni, pie' di pagina, note e caselle di testo non sono estratti (restano invariati).")

    righe = [INTESTAZIONE_FILE, ""]
    for id_, oggetto, _el in _blocchi(doc):
        if isinstance(oggetto, Paragraph):
            testo = oggetto.text
            if not testo.strip():
                continue
            stile = mascheratore.maschera_testo(oggetto.style.name) if oggetto.style is not None else ""
            righe.append(f"### {id_} · {stile}" if stile else f"### {id_}")
        else:
            testo = _testo_cella(oggetto)
            righe.append(f"### {id_}")
        righe.append(mascheratore.maschera_testo(testo))
        righe.append("")
    return "\n".join(righe), avvisi


# =============================================================== lettura dei blocchi
def leggi_blocchi(testo: str) -> list[tuple[str, str | None, str]]:
    """Divide un Markdown a blocchi in (id, stile, testo)."""
    testo = testo.strip()
    recinto = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", testo, re.DOTALL)
    if recinto:
        testo = recinto.group(1)
    blocchi, corrente, stile, righe = [], None, None, []

    def chiudi():
        if corrente is not None:
            blocchi.append((corrente, stile, "\n".join(righe).strip("\n")))

    for riga in testo.splitlines():
        m = RE_INTESTAZIONE.match(riga.strip())
        if m:
            chiudi()
            corrente, stile, righe = m.group(1), (m.group(2) or None), []
        elif corrente is not None:
            righe.append(riga)
    chiudi()
    return blocchi


# =============================================================== scrittura del testo
def _run_di_testo(p_el) -> list:
    """I run con testo semplice del paragrafo (diretti o dentro un collegamento)."""
    run = []
    for figlio in p_el:
        candidati = [figlio] if figlio.tag == qn("w:r") else (
            list(figlio.findall(qn("w:r"))) if figlio.tag == qn("w:hyperlink") else []
        )
        for r in candidati:
            tag = {c.tag for c in r}
            if tag & _TESTUALI and not tag & _SPECIALI:
                run.append(r)
    return run


def _formattazione_mista(p_el) -> bool:
    """True se i pezzi di testo del paragrafo hanno formattazioni diverse."""
    formati = set()
    for r in _run_di_testo(p_el):
        rpr = r.find(qn("w:rPr"))
        formati.add(b"" if rpr is None else _xml(rpr))
    return len(formati) > 1


def _xml(el) -> bytes:
    from lxml import etree

    return etree.tostring(el)


def imposta_testo(p_el, testo: str, rpr=None) -> None:
    """Sostituisce il testo di un paragrafo, mantenendo stile del paragrafo,
    immagini e campi. Il testo nuovo prende la formattazione del primo run."""
    run = _run_di_testo(p_el)
    if rpr is None and run:
        diretti = [r for r in run if r.getparent() is p_el]
        sorgente = (diretti or run)[0].find(qn("w:rPr"))
        rpr = deepcopy(sorgente) if sorgente is not None else None
    # Posizione in cui mettere il testo nuovo: dove iniziava quello vecchio
    if run:
        primo = run[0]
        contenitore = primo if primo.getparent() is p_el else primo.getparent()
        indice = list(p_el).index(contenitore)
    else:
        ppr = p_el.find(qn("w:pPr"))
        indice = 1 if ppr is not None else 0
    for r in run:
        genitore = r.getparent()
        genitore.remove(r)
        if genitore is not p_el and genitore.tag == qn("w:hyperlink") and genitore.find(qn("w:r")) is None:
            p_el.remove(genitore)
    if not testo:
        return
    nuovo = OxmlElement("w:r")
    if rpr is not None:
        nuovo.append(rpr)
    nuovo.text = testo  # "\n" diventa un a-capo, "\t" una tabulazione
    p_el.insert(min(indice, len(p_el)), nuovo)


def _nuovo_paragrafo(modello_p, testo: str, dopo):
    """Crea un paragrafo dopo l'elemento ``dopo``, con lo stile di ``modello_p``."""
    p = OxmlElement("w:p")
    rpr = None
    if modello_p is not None:
        ppr = modello_p.find(qn("w:pPr"))
        if ppr is not None:
            p.append(deepcopy(ppr))
        run = _run_di_testo(modello_p)
        if run and run[0].find(qn("w:rPr")) is not None:
            rpr = deepcopy(run[0].find(qn("w:rPr")))
    imposta_testo(p, testo, rpr)
    dopo.addnext(p)
    return p


def imposta_testo_cella(cella, testo: str) -> None:
    """Ogni riga del testo diventa un paragrafo della cella."""
    righe = testo.split("\n") if testo else [""]
    paragrafi = cella._tc.findall(qn("w:p"))
    for i, riga in enumerate(righe):
        if i < len(paragrafi):
            imposta_testo(paragrafi[i], riga)
        else:
            paragrafi.append(_nuovo_paragrafo(paragrafi[-1], riga, paragrafi[-1]))
    for extra in paragrafi[len(righe):]:
        cella._tc.remove(extra)


def _imposta_stile(doc, paragrafo: Paragraph, nome_mascherato: str, mappa, id_: str, report: Report) -> None:
    try:
        paragrafo.style = doc.styles[smaschera(nome_mascherato, mappa)]
    except KeyError:
        report.anomalie.append(
            f"{id_}: stile {nome_mascherato!r} non presente nel documento, lasciato quello originale."
        )


# =============================================================== ricostruzione
def ricostruisci(originale: bytes, baseline: str, risposta: str, mappa: dict[str, str], report: Report) -> bytes:
    sconosciuti = report.segnaposto_sconosciuti
    doc = Document(io.BytesIO(originale))
    elementi = {id_: (oggetto, el) for id_, oggetto, el in _blocchi(doc)}
    base = {id_: (stile, testo) for id_, stile, testo in leggi_blocchi(baseline)}

    # --- lettura della risposta: blocchi esistenti e blocchi nuovi
    risp: dict[str, tuple[str | None, str]] = {}
    nuovi: list[tuple[str | None, str | None, str]] = []  # (ancora, stile, testo)
    ancora = None
    for id_, stile, testo in leggi_blocchi(risposta):
        if id_ == "NUOVO":
            nuovi.append((ancora, stile, testo))
            continue
        if id_ not in elementi:
            report.anomalie.append(f"Blocco {id_} inesistente nel documento originale: ignorato.")
            continue
        if id_ in risp:
            report.anomalie.append(f"Blocco {id_} ripetuto: uso il primo.")
            continue
        risp[id_] = (stile, testo)
        ancora = id_
    if not risp and not nuovi:
        report.anomalie.append("Nella risposta non c'e' nessun blocco riconoscibile (### P001, ...).")

    modifiche = []  # (id, stile, testo)
    for id_ in elementi:
        b, r = base.get(id_), risp.get(id_)
        if r is None:
            if b is not None:
                report.eliminati.append(id_)
            continue
        if b is None:
            if r[1].strip():  # testo scritto in un paragrafo che era vuoto
                modifiche.append((id_, r[0], r[1]))
                report.modificati.append(id_)
            continue
        stile_cambiato = id_.startswith("P") and r[0] and r[0] != b[0]
        if r[1].strip() != b[1].strip() or stile_cambiato:
            modifiche.append((id_, r[0] if stile_cambiato else None, r[1]))
            report.modificati.append(id_)
    if nuovi:
        report.aggiunti.extend(
            f"NUOVO dopo {a or 'inizio documento'}: {t[:50]!r}" for a, _s, t in nuovi
        )

    if not modifiche and not nuovi and not report.eliminati:
        return originale  # nessuna modifica: copia identica

    # --- 1. modifiche
    for id_, stile, testo in modifiche:
        oggetto, _el = elementi[id_]
        testo = smaschera(testo, mappa, sconosciuti)
        if isinstance(oggetto, Paragraph):
            if _formattazione_mista(oggetto._p):
                report.avvisi.append(f"{id_}: formattazione interna (grassetti, corsivi parziali...) semplificata.")
            imposta_testo(oggetto._p, testo)
            if stile:
                _imposta_stile(doc, oggetto, stile, mappa, id_, report)
        else:
            imposta_testo_cella(oggetto, testo)

    # --- 2. paragrafi nuovi (prima delle eliminazioni: l'ancora potrebbe sparire)
    ultimo_inserito: dict[str | None, object] = {}
    provvisorio = None
    for ancora, stile, testo in nuovi:
        if ancora is None:
            primo = next(iter(elementi.values()), (None, None))[1]
            if primo is None:
                report.anomalie.append("Documento vuoto: impossibile inserire paragrafi.")
                continue
            if provvisorio is None:
                provvisorio = OxmlElement("w:p")
                primo.addprevious(provvisorio)  # punto d'inserimento provvisorio
            punto, modello = provvisorio, (primo if primo.tag == qn("w:p") else None)
        else:
            _oggetto, el = elementi[ancora]
            punto = el
            modello = el if el.tag == qn("w:p") else _paragrafo_precedente(el)
        punto = ultimo_inserito.get(ancora, punto)
        # Righe vuote separano piu' paragrafi nello stesso blocco NUOVO
        for parte in [x.strip("\n") for x in re.split(r"\n\s*\n", testo) if x.strip()]:
            p = _nuovo_paragrafo(modello, smaschera(parte, mappa, sconosciuti), punto)
            if stile:
                _imposta_stile(doc, Paragraph(p, doc._body), stile, mappa, "NUOVO", report)
            punto = p
        ultimo_inserito[ancora] = punto
    if provvisorio is not None:
        provvisorio.getparent().remove(provvisorio)

    # --- 3. eliminazioni: paragrafi tolti, celle svuotate
    for id_ in report.eliminati:
        oggetto, el = elementi[id_]
        if isinstance(oggetto, Paragraph):
            el.getparent().remove(el)
        else:
            imposta_testo_cella(oggetto, "")

    uscita = io.BytesIO()
    doc.save(uscita)
    return uscita.getvalue()


def _paragrafo_precedente(el):
    """Il paragrafo del corpo piu' vicino prima dell'elemento (per copiarne lo stile)."""
    precedente = el.getprevious()
    while precedente is not None and precedente.tag != qn("w:p"):
        precedente = precedente.getprevious()
    return precedente
