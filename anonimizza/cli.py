"""Interfaccia a riga di comando ``anonimizza``.

    anonimizza maschera <file> --commessa 0864 [--colonne-scalate "Foglio1!E:E"]
    anonimizza ricostruisci <file_risposta_claude> --sessione <id>
    anonimizza verifica <file_pulito> [--commessa 0864] [--sessione <id>]
    anonimizza sessioni

La password del vault si chiede a schermo. Solo per usi automatici (test,
script, Claude) si puo' passare nella variabile d'ambiente ANONIMIZZA_PASSWORD.

Modalita' agente (``--agente`` oppure variabile ANONIMIZZA_AGENTE=1), pensata
per essere usata da Claude Code: la password si legge solo da
ANONIMIZZA_PASSWORD (mai chiesta a schermo), l'uscita e' un JSON e nessun valore
vero viene stampato (le fughe riportano solo posizione e motivo).
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from . import controlla_dizionario, flusso, vault


class ErroreAgente(Exception):
    pass


def _json(dati: dict) -> None:
    print(json.dumps(dati, ensure_ascii=False, indent=2, default=str))


def _fughe_senza_valori(fughe) -> list[dict]:
    """In modalita' agente le fughe si descrivono senza il valore trovato."""
    return [{"posizione": f.posizione, "motivo": f.motivo, "certa": f.certa} for f in fughe]


def _password(conferma: bool, agente: bool = False) -> str:
    da_ambiente = os.environ.get("ANONIMIZZA_PASSWORD")
    if da_ambiente:
        return da_ambiente
    if agente:
        raise ErroreAgente(
            "Variabile ANONIMIZZA_PASSWORD non impostata. In modalita' agente la password non si "
            "chiede a schermo: l'utente deve impostarla (vedi README, sezione Claude Code)."
        )
    while True:
        pw = getpass.getpass("Password del vault: ")
        if len(pw) < 8:
            print("La password deve avere almeno 8 caratteri.")
            continue
        if conferma and getpass.getpass("Ripeti la password: ") != pw:
            print("Le password non coincidono, riprova.")
            continue
        return pw


def _cmd_maschera(a) -> int:
    try:
        r = flusso.maschera(
            a.file,
            commessa=a.commessa,
            password=_password(conferma=True, agente=a.agente),
            base=a.base,
            colonne_scalate=a.colonne_scalate,
            accetta_sospetti=a.accetta_sospetti,
        )
    except flusso.ErroreFuga as e:
        if a.agente:
            _json({
                "esito": "bloccato",
                "messaggio": "Nel file pulito resterebbero dati sensibili: nessun file scritto. "
                "L'utente deve completare il dizionario (o usare --accetta-sospetti se sono solo sospetti).",
                "fughe": _fughe_senza_valori(e.fughe),
            })
            return 2
        print("\n!! MASCHERAMENTO BLOCCATO: nel file pulito resterebbero dati sensibili.")
        print("!! Nessun file e' stato scritto.\n")
        for f in e.fughe:
            print("   " + str(f))
        print(
            "\nAggiungi le forme mancanti al dizionario della commessa e riprova."
            "\nI [SOSPETTO] sono parole che contengono un valore del dizionario: se sei"
            "\nsicuro che non siano sensibili, rilancia con --accetta-sospetti."
        )
        return 2
    if a.agente:
        estensione = r.file_pulito.suffix
        _json({
            "esito": "ok",
            "sessione": r.sessione,
            "cartella_sessione": str(r.file_pulito.parent),
            "file_pulito": str(r.file_pulito),
            "file_istruzioni": str(r.file_istruzioni),
            "file_risposta_da_scrivere": str(r.file_pulito.parent / f"risposta{estensione}"),
            "segnaposto": r.segnaposto,
            "avvisi": r.avvisi,
            "sospetti_accettati": _fughe_senza_valori(r.sospetti_accettati),
        })
        return 0
    print(f"\nSessione: {r.sessione}")
    print(f"Segnaposto creati: {r.segnaposto}")
    print(f"File pulito da dare a Claude:  {r.file_pulito}")
    print(f"Istruzioni da incollare:       {r.file_istruzioni}")
    print(f"Vault cifrato:                 {r.cartella_vault}")
    for s in r.sospetti_accettati:
        print(f"Accettato: {s}")
    for avviso in r.avvisi:
        print(f"Avviso: {avviso}")
    print(
        f"\nQuando hai la risposta di Claude, salvala in un file e lancia:\n"
        f"  anonimizza ricostruisci <file_risposta> --sessione {r.sessione}"
    )
    return 0


def _cmd_ricostruisci(a) -> int:
    file_risposta = a.file
    if file_risposta is None:  # predefinito: output/<sessione>/risposta.json|md
        info = vault.leggi_info(Path(a.base) / "vault", a.sessione)
        estensione = ".json" if info["formato"] == "excel" else ".md"
        file_risposta = Path(a.base) / "output" / a.sessione / f"risposta{estensione}"
    try:
        r = flusso.ricostruisci(file_risposta, a.sessione, _password(conferma=False, agente=a.agente), base=a.base)
    except vault.PasswordErrata as e:
        if a.agente:
            _json({"esito": "errore", "messaggio": str(e)})
        else:
            print(f"Errore: {e}")
        return 1
    if a.agente:
        _json({
            "esito": "anomalie" if r.report.ha_anomalie() else "ok",
            "file_prodotti": [str(p) for p in r.file_prodotti],
            "file_report": str(r.file_report),
            "report": r.report.testo(),
        })
        return 1 if r.report.ha_anomalie() else 0
    if r.report.ha_anomalie():
        print("\n" + "!" * 70)
        print("!!  ATTENZIONE: ANOMALIE NELLA RICOSTRUZIONE. LEGGI IL REPORT PRIMA DI USARE IL FILE.")
        print("!" * 70)
    for p in r.file_prodotti:
        print(f"File ricostruito: {p}")
    print(f"Report:           {r.file_report}\n")
    print(r.report.testo())
    return 1 if r.report.ha_anomalie() else 0


def _cmd_verifica(a) -> int:
    password = _password(conferma=False, agente=a.agente) if a.sessione else None
    fughe = flusso.verifica(a.file, commessa=a.commessa, sessione=a.sessione, password=password, base=a.base)
    if a.agente:
        _json({"esito": "ok" if not fughe else "trovati", "fughe": _fughe_senza_valori(fughe)})
        return 0 if not fughe else 2
    if not a.commessa and not a.sessione:
        print("Nota: senza --commessa o --sessione controllo solo le regole regex (email, telefoni, ...).")
    if not fughe:
        print("OK: nessun dato sensibile trovato.")
        return 0
    print(f"Trovati {len(fughe)} possibili dati sensibili:")
    for f in fughe:
        print("   " + str(f))
    return 2


def _cmd_controlla_dizionario(a) -> int:
    if not a.commessa and not a.file:
        raise ValueError("Indica --commessa <nome> oppure --file <percorso.yaml>.")
    e = controlla_dizionario.controlla(Path(a.base) / "dizionari", commessa=a.commessa, file=a.file)
    codice = 1 if e.errori else 0
    if a.agente:
        _json({
            "esito": "errori" if e.errori else ("avvisi" if e.avvisi else "ok"),
            "errori": [p.sicuro for p in e.errori],
            "avvisi": [p.sicuro for p in e.avvisi],
            "riepilogo": e.riepilogo,
        })
        return codice
    print(f"Dizionario: {e.percorso}\n")
    if e.riepilogo:
        r = e.riepilogo
        voci = ", ".join(f"{c} {n}" for c, n in r["voci_per_categoria"].items()) or "nessuna"
        print(f"Voci: {voci}  (forme in tutto: {r['forme_totali']})")
        print(f"Regole personalizzate: {', '.join(r['regole_personalizzate']) or 'nessuna'}")
        print(f"Regole attive: {', '.join(r['regole_attive'])}\n")
    for titolo, elenco in (("ERRORI (da correggere)", e.errori), ("AVVISI (da controllare)", e.avvisi)):
        if elenco:
            print(f"{titolo}: {len(elenco)}")
            for p in elenco:
                print(f"  - {p.testo}")
            print()
    if e.errori:
        print("Il dizionario ha errori: correggili prima di usarlo.")
    elif e.avvisi:
        print("Nessun errore. Controlla gli avvisi: possono essere voluti.")
    else:
        print("OK: nessun problema trovato.")
    return codice


def _cmd_sessioni(a) -> int:
    sessioni = vault.elenca_sessioni(Path(a.base) / "vault")
    if a.agente:
        _json({"esito": "ok", "sessioni": [{k: v for k, v in s.items() if k != "sale"} for s in sessioni]})
        return 0
    if not sessioni:
        print("Nessuna sessione nel vault.")
        return 0
    print(f"{'SESSIONE':<24} {'CREATA':<20} {'FORMATO':<8} COMMESSA")
    for s in sessioni:
        print(f"{s['sessione']:<24} {s['creata']:<20} {s['formato']:<8} {s.get('commessa', '')}")
    return 0


def crea_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="anonimizza",
        description="Pseudonimizzazione reversibile di documenti (Excel, Word, PDF), offline.",
    )
    p.add_argument(
        "--base",
        type=Path,
        default=Path(os.environ.get("ANONIMIZZA_BASE", ".")),
        help="cartella che contiene dizionari/, output/ e vault/ (predefinita: cartella corrente)",
    )
    p.add_argument(
        "--agente",
        action="store_true",
        default=os.environ.get("ANONIMIZZA_AGENTE") == "1",
        help="modalita' per Claude Code: uscita JSON, nessun valore vero stampato, password solo da ambiente",
    )
    sub = p.add_subparsers(dest="comando", required=True)

    m = sub.add_parser("maschera", help="maschera un documento e crea una sessione")
    m.add_argument("file", type=Path)
    m.add_argument("--commessa", required=True, help="nome del dizionario in dizionari/ (es. 0864)")
    m.add_argument("--colonne-scalate", help="zone con numeri da scalare, es. \"Foglio1!E:E\"")
    m.add_argument(
        "--accetta-sospetti",
        action="store_true",
        help="non bloccare per i valori trovati solo dentro altre parole",
    )
    m.set_defaults(funzione=_cmd_maschera)

    r = sub.add_parser("ricostruisci", help="rimette i valori veri nella risposta di Claude")
    r.add_argument(
        "file",
        type=Path,
        nargs="?",
        help="file con la risposta di Claude (predefinito: output/<sessione>/risposta.json o .md)",
    )
    r.add_argument("--sessione", required=True)
    r.set_defaults(funzione=_cmd_ricostruisci)

    v = sub.add_parser("verifica", help="controlla che un file non contenga dati sensibili")
    v.add_argument("file", type=Path)
    v.add_argument("--commessa")
    v.add_argument("--sessione")
    v.set_defaults(funzione=_cmd_verifica)

    c = sub.add_parser("controlla-dizionario", help="controlla un dizionario senza mascherare documenti")
    c.add_argument("--commessa", help="controlla dizionari/<commessa>.yaml")
    c.add_argument("--file", type=Path, help="controlla un file YAML in un altro percorso")
    c.set_defaults(funzione=_cmd_controlla_dizionario)

    s = sub.add_parser("sessioni", help="elenca le sessioni nel vault")
    s.set_defaults(funzione=_cmd_sessioni)
    return p


def main(argv: list[str] | None = None) -> int:
    # Su Windows la console potrebbe non essere UTF-8: evita errori sugli accenti.
    for flusso_uscita in (sys.stdout, sys.stderr):
        try:
            flusso_uscita.reconfigure(errors="replace")
        except AttributeError:
            pass
    args = crea_parser().parse_args(argv)
    try:
        return args.funzione(args)
    except (FileNotFoundError, ValueError, ErroreAgente) as e:
        if args.agente:
            _json({"esito": "errore", "messaggio": str(e)})
        else:
            print(f"Errore: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
