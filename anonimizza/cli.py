"""Interfaccia a riga di comando ``anonimizza``.

    anonimizza maschera <file> --commessa 0864 [--colonne-scalate "Foglio1!E:E"]
    anonimizza ricostruisci <file_risposta_claude> --sessione <id>
    anonimizza verifica <file_pulito> [--commessa 0864] [--sessione <id>]
    anonimizza sessioni

La password del vault si chiede a schermo. Solo per usi automatici (test,
script) si puo' passare nella variabile d'ambiente ANONIMIZZA_PASSWORD.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from . import flusso, vault


def _password(conferma: bool) -> str:
    da_ambiente = os.environ.get("ANONIMIZZA_PASSWORD")
    if da_ambiente:
        return da_ambiente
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
            password=_password(conferma=True),
            base=a.base,
            colonne_scalate=a.colonne_scalate,
            accetta_sospetti=a.accetta_sospetti,
        )
    except flusso.ErroreFuga as e:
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
    try:
        r = flusso.ricostruisci(a.file, a.sessione, _password(conferma=False), base=a.base)
    except vault.PasswordErrata as e:
        print(f"Errore: {e}")
        return 1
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
    password = _password(conferma=False) if a.sessione else None
    fughe = flusso.verifica(a.file, commessa=a.commessa, sessione=a.sessione, password=password, base=a.base)
    if not a.commessa and not a.sessione:
        print("Nota: senza --commessa o --sessione controllo solo le regole regex (email, telefoni, ...).")
    if not fughe:
        print("OK: nessun dato sensibile trovato.")
        return 0
    print(f"Trovati {len(fughe)} possibili dati sensibili:")
    for f in fughe:
        print("   " + str(f))
    return 2


def _cmd_sessioni(a) -> int:
    sessioni = vault.elenca_sessioni(Path(a.base) / "vault")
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
    r.add_argument("file", type=Path, help="file con la risposta di Claude")
    r.add_argument("--sessione", required=True)
    r.set_defaults(funzione=_cmd_ricostruisci)

    v = sub.add_parser("verifica", help="controlla che un file non contenga dati sensibili")
    v.add_argument("file", type=Path)
    v.add_argument("--commessa")
    v.add_argument("--sessione")
    v.set_defaults(funzione=_cmd_verifica)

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
    except (FileNotFoundError, ValueError) as e:
        print(f"Errore: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
