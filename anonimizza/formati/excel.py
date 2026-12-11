"""Formato Excel (.xlsx / .xlsm).

* **Estrazione**: si legge il file con ``openpyxl`` in sola lettura (il file
  originale non viene mai salvato da openpyxl) e si produce un JSON con tutte le
  celle non vuote, foglio per foglio.
* **Ricostruzione**: si parte da una copia byte per byte dell'originale e si
  modificano direttamente le celle nell'XML interno del file (un .xlsx e' uno zip
  di file XML). Tutto il resto (grafici, immagini, pivot, macro, stili,
  larghezze delle colonne, ...) resta identico. Se Claude non ha cambiato nulla
  il file ricostruito e' identico all'originale.
"""

from __future__ import annotations

import io
import json
import math
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, time

import openpyxl
from lxml import etree
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string, range_boundaries
from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900, to_excel
from openpyxl.worksheet.formula import ArrayFormula

from ..mascheratore import Mascheratore, smaschera
from ..report import Report

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
FORMATO = "anonimizza-excel"


def _q(tag: str) -> str:
    return f"{{{NS}}}{tag}"


# =============================================================== numeri scalati
@dataclass
class Intervallo:
    """Zona di un foglio i cui numeri vanno moltiplicati per il fattore segreto."""

    foglio: str
    min_col: int
    max_col: int
    min_riga: int | None
    max_riga: int | None

    def contiene(self, foglio: str, cella: str) -> bool:
        if foglio != self.foglio:
            return False
        lettere, riga = coordinate_from_string(cella)
        col = column_index_from_string(lettere)
        if not self.min_col <= col <= self.max_col:
            return False
        if self.min_riga is not None and riga < self.min_riga:
            return False
        if self.max_riga is not None and riga > self.max_riga:
            return False
        return True

    def come_testo(self) -> str:
        return json.dumps(self.__dict__, ensure_ascii=False)


def interpreta_scalate(spec: str | None) -> list[Intervallo]:
    """Interpreta ``--colonne-scalate``, per esempio
    ``"Foglio1!E:E, 'Stima costi'!G5:G40, Foglio2!C3"``."""
    if not spec:
        return []
    intervalli = []
    for m in re.finditer(r"\s*('(?:[^']|'')+'|[^,!]+)!([A-Za-z$]+\d*(?::[A-Za-z$]+\d*)?)\s*(?:,|$)", spec):
        foglio = m.group(1).strip()
        if foglio.startswith("'"):
            foglio = foglio[1:-1].replace("''", "'")
        zona = m.group(2).replace("$", "").upper()
        if ":" not in zona:
            zona = f"{zona}:{zona}"
        min_col, min_riga, max_col, max_riga = range_boundaries(zona)
        intervalli.append(Intervallo(foglio, min_col, max_col, min_riga, max_riga))
    if not intervalli:
        raise ValueError(
            f"--colonne-scalate non valido: {spec!r}. Esempio: \"Foglio1!E:E\" oppure \"'Stima costi'!E5:G40\""
        )
    return intervalli


def _in_scalate(intervalli: list[Intervallo], foglio: str, cella: str) -> bool:
    return any(i.contiene(foglio, cella) for i in intervalli)


# =============================================================== estrazione
def _valore_semplice(v, mascheratore: Mascheratore) -> dict:
    """Converte un valore (non formula) in una voce JSON mascherata."""
    if isinstance(v, bool):
        return {"valore": v}
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not v.is_integer():
            return {"valore": v}
        testo = str(int(v))
        mascherato = mascheratore.maschera_numero(testo)
        if mascherato != testo:  # es. partita IVA salvata come numero
            return {"valore": mascherato, "tipo": "numero"}
        return {"valore": v}
    if isinstance(v, datetime):
        if v.time() == time(0):
            return {"valore": v.date().isoformat(), "tipo": "data"}
        return {"valore": v.isoformat(), "tipo": "data"}
    if isinstance(v, date):
        return {"valore": v.isoformat(), "tipo": "data"}
    if isinstance(v, time):
        return {"valore": v.isoformat(), "tipo": "ora"}
    return {"valore": mascheratore.maschera_testo(str(v))}


def estrai(percorso, mascheratore: Mascheratore, intervalli: list[Intervallo], fattore: float):
    """Estrae le celle del file. Restituisce (dati_puliti, avvisi)."""
    avvisi: list[str] = []
    wb = openpyxl.load_workbook(percorso, data_only=False)
    nomi_fogli = [ws.title for ws in wb.worksheets]
    for i in intervalli:
        if i.foglio not in nomi_fogli:
            raise ValueError(f"Il foglio {i.foglio!r} indicato in --colonne-scalate non esiste.")
    # I risultati delle formule (valori in cache) aiutano Claude a capire il foglio,
    # ma con i numeri scalati rivelerebbero i valori veri: in quel caso si omettono.
    wb_valori = None if intervalli else openpyxl.load_workbook(percorso, data_only=True)
    if wb.chartsheets:
        avvisi.append(f"{len(wb.chartsheets)} fogli grafico non estratti (restano invariati).")

    fogli = []
    for ws in wb.worksheets:
        celle = []
        for (_riga, _col), cell in sorted(ws._cells.items()):
            v = cell.value
            if v is None:
                continue
            coord = cell.coordinate
            if isinstance(v, ArrayFormula):
                v = v.text if v.text.startswith("=") else "=" + v.text
            if cell.data_type == "f":
                if not isinstance(v, str):  # tabelle dati e casi esotici: non estratti
                    avvisi.append(
                        f"{mascheratore.maschera_testo(ws.title)}!{coord}: formula di tipo non gestito, lasciata invariata."
                    )
                    continue
                voce = {"cella": coord, "valore": mascheratore.maschera_formula(v), "formula": True}
                if wb_valori is not None:
                    risultato = wb_valori[ws.title][coord].value
                    if risultato is not None:
                        voce["risultato"] = _valore_semplice(risultato, mascheratore)["valore"]
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and _in_scalate(intervalli, ws.title, coord):
                voce = {"cella": coord, "valore": round(v * fattore, 4), "scalato": True}
            else:
                voce = {"cella": coord, **_valore_semplice(v, mascheratore)}
            celle.append(voce)
        fogli.append({"nome": mascheratore.maschera_testo(ws.title), "celle": celle})

    return {"formato": FORMATO, "versione": 1, "fogli": fogli}, avvisi


def scrivi_pulito(dati: dict) -> str:
    """JSON leggibile e compatto: una cella per riga."""
    righe = ["{", f' "formato": {json.dumps(dati["formato"])},', f' "versione": {dati["versione"]},', ' "fogli": [']
    for i, foglio in enumerate(dati["fogli"]):
        righe.append(f'  {{"nome": {json.dumps(foglio["nome"], ensure_ascii=False)}, "celle": [')
        celle = [json.dumps(c, ensure_ascii=False) for c in foglio["celle"]]
        righe.append(",\n".join(f"   {c}" for c in celle))
        righe.append("  ]}" + ("," if i < len(dati["fogli"]) - 1 else ""))
    righe += [" ]", "}"]
    testo = "\n".join(righe) + "\n"
    assert json.loads(testo) == dati  # stesso contenuto di json.dumps
    return testo


# =============================================================== lettura della risposta
def leggi_risposta(testo: str) -> dict:
    """Legge il JSON restituito da Claude, anche se racchiuso tra ``` o con testo intorno."""
    testo = testo.strip()
    blocco = re.search(r"```(?:json)?\s*\n(.*?)\n```", testo, re.DOTALL)
    if blocco:
        testo = blocco.group(1)
    else:
        inizio, fine = testo.find("{"), testo.rfind("}")
        if inizio >= 0 and fine > inizio:
            testo = testo[inizio : fine + 1]
    try:
        dati = json.loads(testo)
    except json.JSONDecodeError as e:
        raise ValueError(f"La risposta non e' un JSON valido: {e}") from e
    if not isinstance(dati, dict) or not isinstance(dati.get("fogli"), list):
        raise ValueError("La risposta non ha la struttura attesa (manca l'elenco \"fogli\").")
    return dati


# =============================================================== confronto
def _e_formula(voce: dict) -> bool:
    if "formula" in voce:
        return bool(voce["formula"])
    return isinstance(voce.get("valore"), str) and voce["valore"].startswith("=")


def _uguali(a: dict, b: dict) -> bool:
    if _e_formula(a) != _e_formula(b):
        return False
    va, vb = a.get("valore"), b.get("valore")
    numero = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool)  # noqa: E731
    if numero(va) and numero(vb):
        return math.isclose(va, vb, rel_tol=1e-12, abs_tol=1e-12)
    return type(va) is type(vb) and va == vb


_RE_CELLA = re.compile(r"^[A-Z]{1,3}[1-9]\d{0,6}$")


def _celle_per_foglio(dati: dict, report: Report | None, origine: str) -> dict[str, dict[str, dict]]:
    fogli: dict[str, dict[str, dict]] = {}
    for foglio in dati["fogli"]:
        if not isinstance(foglio, dict) or "nome" not in foglio:
            if report:
                report.anomalie.append(f"{origine}: foglio senza nome, ignorato.")
            continue
        celle = fogli.setdefault(foglio["nome"], {})
        for voce in foglio.get("celle") or []:
            cella = str(voce.get("cella", "")).upper().replace("$", "") if isinstance(voce, dict) else ""
            if not _RE_CELLA.match(cella):
                if report:
                    report.anomalie.append(f"{origine}: indirizzo di cella non valido {voce!r}, ignorato.")
                continue
            if cella in celle and report:
                report.anomalie.append(f"{foglio['nome']}!{cella} compare piu' volte: uso la prima.")
                continue
            celle[cella] = voce
    return fogli


# =============================================================== scrittura nell'XML
def _numero_xml(v: float | int) -> str:
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        return str(int(v))
    return repr(v)


def _svuota_cella(c) -> None:
    for figlio in list(c):
        if figlio.tag in (_q("f"), _q("v"), _q("is")):
            c.remove(figlio)
    c.attrib.pop("t", None)


def _imposta_cella(c, tipo: str, valore) -> None:
    """Scrive un valore in un elemento <c> (lo stile "s" non si tocca)."""
    _svuota_cella(c)
    if tipo == "vuoto":
        return
    if tipo == "f":
        f = etree.Element(_q("f"))
        f.text = valore
        c.insert(0, f)  # senza <v>: Excel ricalcola all'apertura
    elif tipo == "n":
        v = etree.Element(_q("v"))
        v.text = _numero_xml(valore)
        c.insert(0, v)
    elif tipo == "b":
        c.set("t", "b")
        v = etree.Element(_q("v"))
        v.text = "1" if valore else "0"
        c.insert(0, v)
    elif tipo == "s":
        c.set("t", "inlineStr")
        is_ = etree.Element(_q("is"))
        t = etree.SubElement(is_, _q("t"))
        t.text = valore
        if valore != valore.strip() or "\n" in valore:
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        c.insert(0, is_)
    else:
        raise ValueError(tipo)


def _riga(sheet_data, numero: int):
    """Trova o crea la riga <row r="numero">, rispettando l'ordine."""
    for i, row in enumerate(sheet_data.findall(_q("row"))):
        r = int(row.get("r"))
        if r == numero:
            return row
        if r > numero:
            nuova = etree.Element(_q("row"), r=str(numero))
            row.addprevious(nuova)
            return nuova
    return etree.SubElement(sheet_data, _q("row"), r=str(numero))


def _cella(sheet_data, coord: str, stile_sopra):
    """Trova o crea la cella <c r="coord">. Una cella nuova prende lo stile della
    cella piu' vicina sopra di lei nella stessa colonna (come una riga copiata)."""
    lettere, numero = coordinate_from_string(coord)
    col = column_index_from_string(lettere)
    row = _riga(sheet_data, numero)
    row.attrib.pop("spans", None)  # indicazione facoltativa, la si toglie per non renderla incoerente
    for c in row.findall(_q("c")):
        lc, _ = coordinate_from_string(c.get("r"))
        cc = column_index_from_string(lc)
        if cc == col:
            return c
        if cc > col:
            nuova = etree.Element(_q("c"), r=coord)
            c.addprevious(nuova)
            break
    else:
        nuova = etree.SubElement(row, _q("c"), r=coord)
    stile = stile_sopra(col, numero)
    if stile:
        nuova.set("s", stile)
    return nuova


def _stili_sopra(sheet_data):
    """Restituisce una funzione (colonna, riga) -> stile della cella piu' vicina sopra."""
    per_colonna: dict[int, list[tuple[int, str]]] = {}
    for row in sheet_data.findall(_q("row")):
        for c in row.findall(_q("c")):
            if c.get("s"):
                lettere, numero = coordinate_from_string(c.get("r"))
                per_colonna.setdefault(column_index_from_string(lettere), []).append((numero, c.get("s")))

    def stile_sopra(col: int, riga: int) -> str | None:
        migliore = None
        for r, s in per_colonna.get(col, []):
            if r < riga:
                migliore = s
        return migliore

    return stile_sopra


def _espandi_formule_condivise(sheet_data, formule: dict[str, str]) -> None:
    """Le formule "condivise" di Excel sono scritte una volta sola nella prima
    cella e richiamate nelle altre. Se si modifica la prima, le altre si
    rompono: per sicurezza, nei fogli toccati, si riscrivono tutte per esteso
    (stessa formula, solo scritta cella per cella)."""
    for c in sheet_data.iter(_q("c")):
        f = c.find(_q("f"))
        if f is None or f.get("t") != "shared":
            continue
        testo = formule.get(c.get("r"))
        if testo is None:
            continue
        nuova = etree.Element(_q("f"))
        nuova.text = testo
        f.addprevious(nuova)
        c.remove(f)


class _Pacchetto:
    """Il contenuto dello zip .xlsx, con le parti modificate da riscrivere."""

    def __init__(self, dati: bytes):
        self.zip = zipfile.ZipFile(io.BytesIO(dati))
        self.modificate: dict[str, bytes] = {}
        self.rimosse: set[str] = set()

    def xml(self, nome: str):
        return etree.fromstring(self.zip.read(nome))

    def esiste(self, nome: str) -> bool:
        return nome in self.zip.namelist() and nome not in self.rimosse

    def salva_xml(self, nome: str, radice) -> None:
        self.modificate[nome] = etree.tostring(radice, xml_declaration=True, encoding="UTF-8", standalone=True)

    def bytes(self) -> bytes:
        uscita = io.BytesIO()
        with zipfile.ZipFile(uscita, "w") as z:
            for info in self.zip.infolist():
                if info.filename in self.rimosse:
                    continue
                dati = self.modificate.get(info.filename, self.zip.read(info.filename))
                z.writestr(info, dati, compress_type=info.compress_type)
        return uscita.getvalue()


def _percorsi_fogli(pacchetto: _Pacchetto) -> dict[str, str]:
    """Nome del foglio -> percorso del suo XML dentro lo zip."""
    wb = pacchetto.xml("xl/workbook.xml")
    rels = pacchetto.xml("xl/_rels/workbook.xml.rels")
    destinazioni = {r.get("Id"): r.get("Target") for r in rels.findall(f"{{{NS_REL}}}Relationship")}
    percorsi = {}
    for s in wb.find(_q("sheets")).findall(_q("sheet")):
        target = destinazioni.get(s.get(f"{{{NS_R}}}id"), "")
        percorsi[s.get("name")] = target.lstrip("/") if target.startswith("/") else "xl/" + target
    return percorsi


def _forza_ricalcolo_e_togli_calcchain(pacchetto: _Pacchetto) -> None:
    """Chiede a Excel di ricalcolare tutto all'apertura e toglie la "catena di
    calcolo" salvata (calcChain.xml), che dopo le modifiche non sarebbe piu'
    valida: Excel la ricostruisce da solo."""
    wb = pacchetto.xml("xl/workbook.xml")
    calc = wb.find(_q("calcPr"))
    if calc is None:
        calc = etree.Element(_q("calcPr"))
        # calcPr va dopo sheets / functionGroups / externalReferences / definedNames
        precedente = None
        for tag in ("sheets", "functionGroups", "externalReferences", "definedNames"):
            el = wb.find(_q(tag))
            if el is not None:
                precedente = el
        precedente.addnext(calc)
    calc.set("fullCalcOnLoad", "1")
    pacchetto.salva_xml("xl/workbook.xml", wb)

    if pacchetto.esiste("xl/calcChain.xml"):
        pacchetto.rimosse.add("xl/calcChain.xml")
        rels = pacchetto.xml("xl/_rels/workbook.xml.rels")
        for r in rels.findall(f"{{{NS_REL}}}Relationship"):
            if r.get("Type", "").endswith("/calcChain"):
                rels.remove(r)
        pacchetto.salva_xml("xl/_rels/workbook.xml.rels", rels)
        ct = pacchetto.xml("[Content_Types].xml")
        for o in ct.findall(f"{{{NS_CT}}}Override"):
            if o.get("PartName") == "/xl/calcChain.xml":
                ct.remove(o)
        pacchetto.salva_xml("[Content_Types].xml", ct)


# =============================================================== ricostruzione
def ricostruisci(
    originale: bytes,
    baseline: dict,
    risposta: dict,
    mappa: dict[str, str],
    fattore: float,
    intervalli: list[Intervallo],
    report: Report,
) -> bytes:
    """Applica all'originale le modifiche fatte da Claude. ``baseline`` e' il
    file pulito prodotto in mascheramento (per capire cosa e' cambiato)."""
    sconosciuti = report.segnaposto_sconosciuti
    base = _celle_per_foglio(baseline, None, "pulito")
    risp = _celle_per_foglio(risposta, report, "risposta")

    for nome in base:
        if nome not in risp:
            report.anomalie.append(f"Il foglio {nome!r} manca nella risposta: lasciato invariato.")
    for nome in risp:
        if nome not in base:
            report.anomalie.append(
                f"Il foglio {nome!r} e' nuovo: l'aggiunta di fogli non e' gestita, ignorato."
            )

    # Modifiche da applicare: foglio vero -> cella -> voce della risposta (None = svuota)
    modifiche: dict[str, dict[str, dict | None]] = {}
    for nome_mascherato, celle_base in base.items():
        if nome_mascherato not in risp:
            continue
        foglio = smaschera(nome_mascherato, mappa)
        celle_risp = risp[nome_mascherato]
        for cella in sorted(set(celle_base) | set(celle_risp), key=_ordine_cella):
            b, r = celle_base.get(cella), celle_risp.get(cella)
            if r is None:
                report.eliminati.append(f"{nome_mascherato}!{cella} (svuotata)")
            elif b is None:
                report.aggiunti.append(f"{nome_mascherato}!{cella}")
            elif _uguali(b, r):
                continue
            else:
                report.modificati.append(f"{nome_mascherato}!{cella}")
            modifiche.setdefault(foglio, {})[cella] = r

    if not modifiche:
        return originale  # nessuna modifica: copia identica

    pacchetto = _Pacchetto(originale)
    wb = pacchetto.xml("xl/workbook.xml")
    pr = wb.find(_q("workbookPr"))
    epoca = CALENDAR_MAC_1904 if pr is not None and pr.get("date1904") in ("1", "true") else CALENDAR_WINDOWS_1900
    percorsi = _percorsi_fogli(pacchetto)
    scalati_presenti = {i.foglio for i in intervalli}

    for foglio, celle in modifiche.items():
        nome_mascherato = next(n for n in base if smaschera(n, mappa) == foglio)
        if foglio not in percorsi:
            report.anomalie.append(f"Foglio {nome_mascherato!r} non trovato nel file originale.")
            continue
        radice = pacchetto.xml(percorsi[foglio])
        sheet_data = radice.find(_q("sheetData"))
        formule_originali = {
            cella: smaschera(v["valore"], mappa)[1:]
            for cella, v in base[nome_mascherato].items()
            if _e_formula(v) and isinstance(v.get("valore"), str)
        }
        _espandi_formule_condivise(sheet_data, formule_originali)
        stili = _stili_sopra(sheet_data)

        for cella, voce in celle.items():
            c = _cella(sheet_data, cella, stili)
            if voce is None:
                _imposta_cella(c, "vuoto", None)
                continue
            tipo, valore = _da_scrivere(
                voce, foglio, cella, mappa, fattore, intervalli, epoca, sconosciuti, report, nome_mascherato
            )
            if (
                tipo == "n"
                and foglio in scalati_presenti
                and not _in_scalate(intervalli, foglio, cella)
                and cella not in base[nome_mascherato]
            ):
                report.avvisi.append(
                    f"{nome_mascherato}!{cella}: numero nuovo fuori dalle zone scalate. Se deriva da valori "
                    "scalati, e' ancora moltiplicato per il fattore segreto: controllalo."
                )
            _imposta_cella(c, tipo, valore)
        pacchetto.salva_xml(percorsi[foglio], radice)

    _forza_ricalcolo_e_togli_calcchain(pacchetto)
    return pacchetto.bytes()


def _ordine_cella(cella: str):
    lettere, riga = coordinate_from_string(cella)
    return riga, column_index_from_string(lettere)


def _da_scrivere(voce, foglio, cella, mappa, fattore, intervalli, epoca, sconosciuti, report, etichetta):
    """Decide tipo e valore da scrivere nell'XML per una voce della risposta.
    Nel report si usa ``etichetta`` (nome del foglio mascherato), mai il nome vero."""
    v = voce.get("valore")
    if _e_formula(voce) and isinstance(v, str):
        testo = smaschera(v, mappa, sconosciuti)
        return "f", testo[1:] if testo.startswith("=") else testo
    if v is None or v == "":
        return "vuoto", None
    if isinstance(v, bool):
        return "b", v
    if isinstance(v, (int, float)):
        if _in_scalate(intervalli, foglio, cella):
            v = v / fattore
            v = round(v, 6)
        return "n", v
    if not isinstance(v, str):
        report.anomalie.append(f"{etichetta}!{cella}: valore di tipo non gestito {v!r}, scritto come testo.")
        return "s", json.dumps(v, ensure_ascii=False)
    tipo = voce.get("tipo")
    if tipo in ("data", "ora"):
        try:
            if tipo == "ora":
                return "n", to_excel(time.fromisoformat(v))
            return "n", to_excel(datetime.fromisoformat(v), epoca)
        except ValueError:
            report.anomalie.append(f"{etichetta}!{cella}: data non valida {v!r}, scritta come testo.")
    testo = smaschera(v, mappa, sconosciuti)
    if tipo == "numero":
        try:
            return "n", int(testo)
        except ValueError:
            pass
    return "s", testo
