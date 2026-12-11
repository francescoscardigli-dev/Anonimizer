"""Le tre operazioni principali: maschera, ricostruisci, verifica.

Cartelle usate (dentro la cartella base, di solito quella da cui si lancia il comando):
    dizionari/<commessa>.yaml   dizionari
    output/<sessione>/          file pulito, istruzioni, file ricostruito, report
    vault/<sessione>/           tabella di corrispondenza cifrata + originale cifrato
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path

from . import controllo, vault
from .dizionario import carica_dizionario
from .formati import excel, pdf, word
from .istruzioni import istruzioni
from .mascheratore import Mascheratore, correggi_segnaposto, trova_segnaposto
from .report import Report

FORMATI = {".xlsx": "excel", ".xlsm": "excel", ".docx": "word", ".pdf": "pdf"}


class ErroreFuga(Exception):
    """Nel file pulito sono rimasti valori veri: il mascheramento e' bloccato."""

    def __init__(self, fughe: list[controllo.Fuga]):
        self.fughe = fughe
        super().__init__(f"Trovati {len(fughe)} possibili dati sensibili nel file pulito.")


@dataclass
class RisultatoMaschera:
    sessione: str
    file_pulito: Path
    file_istruzioni: Path
    cartella_vault: Path
    segnaposto: int
    avvisi: list[str] = field(default_factory=list)
    sospetti_accettati: list[controllo.Fuga] = field(default_factory=list)


@dataclass
class RisultatoRicostruzione:
    file_prodotti: list[Path]
    file_report: Path
    report: Report


def _cartelle(base: Path) -> tuple[Path, Path, Path]:
    base = Path(base)
    return base / "dizionari", base / "output", base / "vault"


def formato_di(percorso: Path) -> str:
    estensione = Path(percorso).suffix.lower()
    if estensione not in FORMATI:
        if estensione in (".xls", ".doc"):
            raise ValueError(
                f"Il formato {estensione} (vecchio Office) non e' gestito: salva il file come "
                f"{estensione}x e riprova."
            )
        raise ValueError(f"Formato non gestito: {estensione}. Formati: {', '.join(FORMATI)}")
    return FORMATI[estensione]


# ======================================================================= maschera
def maschera(
    percorso,
    commessa: str,
    password: str,
    base: Path = Path("."),
    colonne_scalate: str | None = None,
    accetta_sospetti: bool = False,
) -> RisultatoMaschera:
    percorso = Path(percorso)
    formato = formato_di(percorso)
    cartella_diz, cartella_out, cartella_vault = _cartelle(base)
    dizionario = carica_dizionario(cartella_diz, commessa)
    mascheratore = Mascheratore(dizionario)

    intervalli = excel.interpreta_scalate(colonne_scalate)
    if intervalli and formato != "excel":
        raise ValueError("--colonne-scalate vale solo per i file Excel.")
    # Fattore segreto casuale (generatore crittografico), salvato solo nel vault.
    fattore = random.SystemRandom().uniform(1.5, 9.5) if intervalli else 1.0

    # --- estrazione e mascheramento
    if formato == "excel":
        baseline, avvisi = excel.estrai(percorso, mascheratore, intervalli, fattore)
        testo_pulito = excel.scrivi_pulito(baseline)
        testi = controllo.testi_da_json(baseline)
        nome_pulito = "pulito.json"
    elif formato == "word":
        baseline, avvisi = word.estrai(percorso, mascheratore)
        testo_pulito = baseline
        testi = controllo.testi_da_markdown(baseline)
        nome_pulito = "pulito.md"
    else:
        baseline, avvisi = pdf.estrai(percorso, mascheratore)
        testo_pulito = baseline
        testi = controllo.testi_da_markdown(baseline)
        nome_pulito = "pulito.md"

    # --- controllo anti-fuga: nessun valore vero deve restare nel file pulito
    fughe = controllo.controlla_fughe(testi, dizionario, list(mascheratore.mappa.values()))
    certe = [f for f in fughe if f.certa]
    sospette = [f for f in fughe if not f.certa]
    if certe or (sospette and not accetta_sospetti):
        raise ErroreFuga(certe + sospette)

    # --- vault cifrato (prima di scrivere il file pulito)
    sessione = vault.nuovo_id_sessione()
    dati_vault = {
        "formato": formato,
        "nome_originale": percorso.name,
        "commessa": commessa,
        "mappa": mascheratore.mappa,
        "fattore": fattore,
        "intervalli": [i.__dict__ for i in intervalli],
        "baseline": baseline,
    }
    cartella_sessione_vault = vault.crea_vault(
        cartella_vault,
        sessione,
        password,
        info={"formato": formato, "estensione": percorso.suffix.lower(), "commessa": commessa},
        dati=dati_vault,
        originale=percorso.read_bytes(),
    )

    # --- file per Claude
    cartella = cartella_out / sessione
    cartella.mkdir(parents=True, exist_ok=True)
    file_pulito = cartella / nome_pulito
    file_pulito.write_text(testo_pulito, encoding="utf-8")
    file_istruzioni = cartella / "istruzioni_per_claude.txt"
    file_istruzioni.write_text(istruzioni(formato, scalati=bool(intervalli)), encoding="utf-8")

    return RisultatoMaschera(
        sessione=sessione,
        file_pulito=file_pulito,
        file_istruzioni=file_istruzioni,
        cartella_vault=cartella_sessione_vault,
        segnaposto=len(mascheratore.mappa),
        avvisi=avvisi,
        sospetti_accettati=sospette,
    )


# ======================================================================= ricostruisci
def ricostruisci(file_risposta, sessione: str, password: str, base: Path = Path(".")) -> RisultatoRicostruzione:
    _, cartella_out, cartella_vault = _cartelle(base)
    _info, dati, originale = vault.apri_vault(cartella_vault, sessione, password)
    formato = dati["formato"]
    mappa: dict[str, str] = dati["mappa"]
    baseline = dati["baseline"]
    risposta_testo = Path(file_risposta).read_text(encoding="utf-8-sig")

    # --- controllo dei segnaposto (comune a tutti i formati)
    report = Report(sessione=sessione)
    # Segnaposto storpiati da Claude ([[cliente_1]], [CLIENTE_1], ...): si
    # correggono se la forma giusta esiste nella sessione, gli altri si segnalano.
    risposta_testo, report.segnaposto_corretti, report.segnaposto_alterati = correggi_segnaposto(
        risposta_testo, mappa
    )
    testo_baseline = json.dumps(baseline, ensure_ascii=False) if isinstance(baseline, dict) else baseline
    report.segnaposto_attesi = trova_segnaposto(testo_baseline)
    report.segnaposto_ritrovati = trova_segnaposto(risposta_testo)
    report.segnaposto_sconosciuti = {s for s in report.segnaposto_ritrovati if s not in mappa}

    nome = Path(dati["nome_originale"])
    cartella = cartella_out / sessione
    cartella.mkdir(parents=True, exist_ok=True)

    # --- ricostruzione specifica del formato
    if formato == "excel":
        report.unita = "celle"
        risposta = excel.leggi_risposta(risposta_testo)
        intervalli = [excel.Intervallo(**i) for i in dati["intervalli"]]
        contenuti = {
            nome.suffix: excel.ricostruisci(
                originale, baseline, risposta, mappa, dati["fattore"], intervalli, report
            )
        }
    elif formato == "word":
        report.unita = "paragrafi e celle"
        contenuti = {".docx": word.ricostruisci(originale, baseline, risposta_testo, mappa, report)}
    else:
        report.unita = "testo"
        docx_bytes, md = pdf.ricostruisci(risposta_testo, mappa, report)
        contenuti = {".docx": docx_bytes, ".md": md.encode("utf-8")}

    suffisso = "_rielaborato" + ("_DA_VERIFICARE" if report.ha_anomalie() else "")
    prodotti = []
    for estensione, contenuto in contenuti.items():
        destinazione = cartella / f"{nome.stem}{suffisso}{estensione}"
        destinazione.write_bytes(contenuto)
        prodotti.append(destinazione)

    file_report = cartella / "report.txt"
    file_report.write_text(report.testo(", ".join(p.name for p in prodotti)), encoding="utf-8")
    return RisultatoRicostruzione(file_prodotti=prodotti, file_report=file_report, report=report)


# ======================================================================= verifica
def verifica(
    file_pulito,
    commessa: str | None = None,
    sessione: str | None = None,
    password: str | None = None,
    base: Path = Path("."),
) -> list[controllo.Fuga]:
    """Ricontrolla un file pulito (o una risposta di Claude) con il dizionario
    della commessa, le regole regex e, se indicata, la tabella della sessione."""
    cartella_diz, _, cartella_vault = _cartelle(base)
    valori: list[str] = []
    if sessione:
        _info, dati, _ = vault.apri_vault(cartella_vault, sessione, password or "")
        valori = list(dati["mappa"].values())
        commessa = commessa or dati.get("commessa")
    dizionario = carica_dizionario(cartella_diz, commessa)
    return controllo.controlla_fughe(controllo.testi_da_file(file_pulito), dizionario, valori)
