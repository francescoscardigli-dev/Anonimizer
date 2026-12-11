"""Controllo anti-fuga: cerca nel file pulito i valori veri.

Si fanno due tipi di ricerca:

* **certa**: una forma del dizionario (o un valore della tabella di
  corrispondenza) trovata come parola intera, oppure un valore che una regola
  regex riconosce (email, telefono, ...). Blocca sempre l'operazione.
* **sospetta**: una forma di almeno 4 caratteri trovata *dentro* un'altra
  parola (es. "Acme" in "Acme2024"). Blocca l'operazione, a meno di usare
  ``--accetta-sospetti`` dopo aver controllato.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .dizionario import Dizionario
from .mascheratore import _regex_forma, _sigla_corta, dividi_fuori_segnaposto


@dataclass
class Fuga:
    posizione: str
    valore: str
    certa: bool
    motivo: str

    def __str__(self) -> str:
        tipo = "FUGA" if self.certa else "SOSPETTO"
        return f"[{tipo}] {self.posizione}: {self.valore!r} ({self.motivo})"


# ---------------------------------------------------------------- testi da controllare
def testi_da_json(dati, percorso: str = "") -> list[tuple[str, str]]:
    """Tutte le stringhe di un JSON, con la loro posizione."""
    testi = []
    if isinstance(dati, dict):
        # Per le celle Excel la posizione leggibile e' foglio!cella
        for k, v in dati.items():
            testi.extend(testi_da_json(v, f"{percorso}.{k}" if percorso else str(k)))
    elif isinstance(dati, list):
        for i, v in enumerate(dati):
            etichetta = f"{percorso}[{i}]"
            if isinstance(v, dict) and "cella" in v:
                etichetta = f"{percorso}[{v['cella']}]"
            elif isinstance(v, dict) and "nome" in v:
                etichetta = f"foglio {v['nome']!r}"
            testi.extend(testi_da_json(v, etichetta))
    elif isinstance(dati, str):
        testi.append((percorso, dati))
    return testi


def testi_da_markdown(testo: str) -> list[tuple[str, str]]:
    return [(f"riga {i}", riga) for i, riga in enumerate(testo.splitlines(), start=1)]


def testi_da_file(percorso) -> list[tuple[str, str]]:
    """Legge un file pulito (.json o .md/.txt) e ne restituisce i testi."""
    with open(percorso, encoding="utf-8") as f:
        contenuto = f.read()
    if str(percorso).lower().endswith(".json"):
        return testi_da_json(json.loads(contenuto))
    return testi_da_markdown(contenuto)


# ---------------------------------------------------------------- controllo
def _parti_formula(testo: str) -> tuple[list[str], list[str]]:
    """Divide una formula in stringhe tra virgolette e resto."""
    letterali = [m.group(0)[1:-1] for m in re.finditer(r'"(?:[^"]|"")*"', testo)]
    resto = re.sub(r'"(?:[^"]|"")*"', " ", testo)
    return letterali, [resto]


def controlla_fughe(
    testi: list[tuple[str, str]],
    dizionario: Dizionario | None,
    valori_veri: list[str] | None = None,
) -> list[Fuga]:
    """Cerca valori veri nei testi. Restituisce l'elenco delle fughe trovate."""
    forme: dict[str, bool] = {}  # forma -> maiuscole esatte
    if dizionario is not None:
        for voce in dizionario.voci:
            for forma in voce.forme():
                forme[forma] = voce.maiuscole_esatte or _sigla_corta(forma)
    for v in valori_veri or []:
        v = str(v).strip()
        if v:
            forme.setdefault(v, _sigla_corta(v))

    ordinate = sorted(forme, key=len, reverse=True)
    re_forme = (
        re.compile("|".join(_regex_forma(f, forme[f]) for f in ordinate), re.IGNORECASE)
        if ordinate
        else None
    )
    lunghe = [f.casefold() for f in ordinate if len(f) >= 4]
    regole = dizionario.regole if dizionario is not None else []

    fughe: list[Fuga] = []
    for posizione, testo in testi:
        if not testo:
            continue
        # Le formule Excel: regole regex solo dentro le stringhe tra virgolette.
        if testo.startswith("="):
            letterali, resto = _parti_formula(testo)
            per_regole = letterali
            per_forme = letterali + resto
        else:
            per_regole = per_forme = [testo]

        for blocco in per_forme:
            for pezzo, e_segnaposto in dividi_fuori_segnaposto(blocco):
                if e_segnaposto:
                    continue
                trovate_certe = set()
                if re_forme is not None:
                    for m in re_forme.finditer(pezzo):
                        trovate_certe.add(m.group(0).casefold())
                        fughe.append(Fuga(posizione, m.group(0), True, "valore del dizionario"))
                basso = pezzo.casefold()
                for f in lunghe:
                    if f in basso and f not in trovate_certe and not any(f in t for t in trovate_certe):
                        fughe.append(
                            Fuga(posizione, f, False, "contenuto dentro un'altra parola")
                        )
        for blocco in per_regole:
            for pezzo, e_segnaposto in dividi_fuori_segnaposto(blocco):
                if e_segnaposto:
                    continue
                for regola in regole:
                    for inizio, fine in regola.trova(pezzo):
                        fughe.append(
                            Fuga(posizione, pezzo[inizio:fine], True, f"regola {regola.categoria}")
                        )
    return fughe
