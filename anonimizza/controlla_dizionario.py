"""Controllo di un dizionario di commessa, senza mascherare nessun documento.

Cosa si controlla:

* **formato**: YAML valido, chiavi doppie (YAML terrebbe solo l'ultima, perdendo
  le voci precedenti), campi sconosciuti (es. "variante" al posto di "varianti"),
  espressioni regolari valide;
* **voci**: forme troppo corte, parole comuni (verrebbero mascherate in tutti i
  documenti), solo cifre, stessa forma in due voci diverse;
* **regole**: ogni regola scritta nel YAML deve riconoscere i suoi ``esempi_si``
  e ignorare i suoi ``esempi_no``; non deve trovare nulla in un testo tecnico
  neutro (altrimenti e' troppo generica).

Ogni problema ha due descrizioni: una completa (con i valori, per l'utente) e
una "sicura" senza valori, per la modalita' agente.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .dizionario import CATEGORIE_DIZIONARIO, Dizionario, carica_dizionario_file

CHIAVI_PRINCIPALI = {"commessa", "voci", "regole"}
CHIAVI_VOCE = {"valore", "varianti", "maiuscole_esatte"}
CHIAVI_REGOLA = {
    "pattern", "attiva", "validatore", "anche_numeri", "maiuscole_esatte",
    "contesto", "finestra", "senza_contesto_se", "esempi_si", "esempi_no",
}

# Parole che non devono mai essere una forma del dizionario: verrebbero
# mascherate ovunque e il testo per Claude diventerebbe incomprensibile.
PAROLE_COMUNI = set("""
il lo la i gli le un uno una di a da in con su per tra fra e ed o od ma se che non
del dello della dei degli delle al allo alla ai agli alle dal dallo dalla dai dagli
dalle nel nello nella nei negli nelle sul sullo sulla sui sugli sulle come anche piu
centrale impianto impianti cliente clienti sito siti progetto progetti societa
ingegneria energia servizi servizio gruppo italia italiana italiano nord sud est
ovest centro area zona reparto ufficio stabilimento commessa commesse documento
documenti ordine ordini offerta contratto fornitore fornitori fornitura lavori
lavoro tecnico tecnica relazione specifica disegno verbale riunione sede via
piazza strada nuovo nuova generale spa srl ing ingegnere geom dott direttore
responsabile capo manager project engineering power plant gas acqua elettrico
elettrica meccanico meccanica civile turbina caldaia pompa valvola linea rete
cabina sottostazione progettazione costruzione manutenzione cantiere
""".split())

# Testo tecnico "neutro": una regola personalizzata non dovrebbe trovarci nulla.
TESTO_NEUTRO = """\
Il giorno 15/03/2026 si e' svolta la riunione di avanzamento. Il totale e' di
1.250.000,00 euro (IVA 22%), quantita' 120 m2, revisione A, pagina 3 di 12.
La consegna e' prevista entro 30 giorni dalla data dell'ordine. Voce V01,
articolo 4, comma 2. Temperatura 450 gradi C, pressione 12,5 bar, portata
3.500 kg/h, potenza 250 kW, tensione 400 V. Norme UNI EN ISO 9001:2015 e
CEI 64-8. Tabella 2.1, figura 7, allegato B, capitolo 5.3.
"""


@dataclass
class Problema:
    errore: bool  # True = errore (il dizionario non va usato), False = avviso
    testo: str  # descrizione completa, con i valori
    sicuro: str  # descrizione senza valori (modalita' agente)


@dataclass
class EsitoControllo:
    percorso: Path
    problemi: list[Problema] = field(default_factory=list)
    riepilogo: dict = field(default_factory=dict)

    @property
    def errori(self) -> list[Problema]:
        return [p for p in self.problemi if p.errore]

    @property
    def avvisi(self) -> list[Problema]:
        return [p for p in self.problemi if not p.errore]

    def aggiungi(self, errore: bool, testo: str, sicuro: str | None = None) -> None:
        self.problemi.append(Problema(errore, testo, sicuro or testo))


# ----------------------------------------------------------------- YAML senza chiavi doppie
class _CaricatoreSenzaDoppioni(yaml.SafeLoader):
    """Come SafeLoader, ma annota le chiavi ripetute nello stesso blocco."""

    doppioni: list[tuple[str, int]]

    def construct_mapping(self, node, deep=False):
        visti = set()
        for chiave_nodo, _valore in node.value:
            chiave = self.construct_object(chiave_nodo, deep=deep)
            if chiave in visti:
                self.doppioni.append((str(chiave), chiave_nodo.start_mark.line + 1))
            visti.add(chiave)
        return super().construct_mapping(node, deep=deep)


def _leggi_grezzo(percorso: Path, esito: EsitoControllo) -> dict | None:
    caricatore = _CaricatoreSenzaDoppioni(percorso.read_text(encoding="utf-8"))
    caricatore.doppioni = []
    try:
        dati = caricatore.get_single_data() or {}
    except yaml.YAMLError as e:
        segno = getattr(e, "problem_mark", None)
        riga = f" alla riga {segno.line + 1}" if segno is not None else ""
        esito.aggiungi(True, f"Errore di formato YAML: {e}", f"Errore di formato YAML{riga}.")
        return None
    finally:
        caricatore.dispose()
    for chiave, riga in caricatore.doppioni:
        esito.aggiungi(
            True,
            f"Riga {riga}: la chiave {chiave!r} compare due volte nello stesso blocco: "
            "YAML tiene solo l'ultima e le voci precedenti andrebbero perse. Unisci i due blocchi.",
            f"Riga {riga}: chiave ripetuta nello stesso blocco (le voci precedenti andrebbero perse).",
        )
    if not isinstance(dati, dict):
        esito.aggiungi(True, "Il file non contiene un dizionario (commessa / voci / regole).")
        return None
    return dati


def _controlla_struttura(dati: dict, esito: EsitoControllo) -> None:
    for k in dati:
        if k not in CHIAVI_PRINCIPALI:
            esito.aggiungi(False, f"Chiave principale sconosciuta {k!r} (attese: commessa, voci, regole): ignorata.")
    for categoria, elenco in (dati.get("voci") or {}).items():
        if str(categoria).upper() not in CATEGORIE_DIZIONARIO:
            esito.aggiungi(
                False,
                f"Categoria {categoria!r} non standard (va bene, ma controlla che non sia un errore di battitura).",
            )
        for i, voce in enumerate(elenco or [], start=1) if isinstance(elenco, list) else []:
            if not isinstance(voce, dict):
                continue
            for k in voce:
                if k not in CHIAVI_VOCE:
                    esito.aggiungi(
                        False,
                        f"{categoria} n.{i}: campo sconosciuto {k!r} (attesi: valore, varianti, maiuscole_esatte): ignorato.",
                    )
            if isinstance(voce.get("varianti"), str):
                esito.aggiungi(
                    False,
                    f"{categoria} n.{i}: 'varianti' e' scritto come testo singolo; usa un elenco: [\"a\", \"b\"].",
                )
    for nome, regola in (dati.get("regole") or {}).items():
        if isinstance(regola, dict):
            for k in regola:
                if k not in CHIAVI_REGOLA:
                    esito.aggiungi(False, f"Regola {nome}: campo sconosciuto {k!r}: ignorato.")


def _controlla_voci(diz: Dizionario, esito: EsitoControllo) -> None:
    viste: dict[str, tuple[str, int]] = {}
    for voce in diz.voci:
        etichetta = f"{voce.categoria} n.{voce.indice}"
        for k, forma in enumerate(voce.forme(), start=1):
            dove = f"{etichetta}, forma n.{k}"
            normale = re.sub(r"\s+", " ", forma).casefold()
            if len(forma) <= 2:
                esito.aggiungi(
                    False,
                    f"{dove} {forma!r}: solo 2 caratteri: si cerca come parola intera, ma puo' coincidere con sigle comuni (unita' di misura, abbreviazioni).",
                    f"{dove}: forma troppo corta (2 caratteri o meno).",
                )
            elif len(forma) == 3 and not forma.isupper() and not voce.maiuscole_esatte:
                esito.aggiungi(
                    False,
                    f"{dove} {forma!r}: 3 lettere non tutte maiuscole, cercate senza distinguere le maiuscole. "
                    "Se e' una sigla scrivila maiuscola o aggiungi 'maiuscole_esatte: true'.",
                    f"{dove}: forma di 3 lettere cercata senza distinguere le maiuscole.",
                )
            if normale.strip(".") in PAROLE_COMUNI:
                esito.aggiungi(
                    False,
                    f"{dove} {forma!r}: e' una parola comune, verrebbe mascherata in tutti i documenti.",
                    f"{dove}: forma che e' una parola comune.",
                )
            if forma.replace(" ", "").isdigit() and len(forma.replace(" ", "")) < 5:
                esito.aggiungi(
                    False,
                    f"{dove} {forma!r}: numero corto, potrebbe coincidere con quantita' o importi.",
                    f"{dove}: numero corto.",
                )
            if normale in viste and viste[normale] != (voce.categoria, voce.indice):
                cat, idx = viste[normale]
                esito.aggiungi(
                    False,
                    f"{dove} {forma!r}: e' anche una forma di {cat} n.{idx}. Vale la prima voce: toglila da una delle due.",
                    f"{dove}: stessa forma gia' presente in {cat} n.{idx}.",
                )
            viste.setdefault(normale, (voce.categoria, voce.indice))


def _controlla_regole(diz: Dizionario, esito: EsitoControllo) -> None:
    for regola in diz.regole:
        if not regola.personalizzata:
            continue
        nome = regola.categoria
        if not regola.esempi_si and not regola.esempi_no:
            esito.aggiungi(
                False,
                f"Regola {nome}: nessun esempio. Aggiungi 'esempi_si' ed 'esempi_no' per poterla verificare.",
            )
        for k, esempio in enumerate(regola.esempi_si, start=1):
            trovati = list(regola.trova(esempio))
            if not trovati:
                esito.aggiungi(
                    True,
                    f"Regola {nome}: NON riconosce l'esempio da riconoscere {esempio!r}.",
                    f"Regola {nome}: non riconosce l'esempio_si n.{k}.",
                )
            elif "valore" not in regola.regex.groupindex and (trovati[0][1] - trovati[0][0]) < len(esempio.strip()):
                parte = esempio[trovati[0][0] : trovati[0][1]]
                esito.aggiungi(
                    False,
                    f"Regola {nome}: dell'esempio {esempio!r} riconosce solo {parte!r}.",
                    f"Regola {nome}: riconosce solo una parte dell'esempio_si n.{k}.",
                )
        for k, esempio in enumerate(regola.esempi_no, start=1):
            trovati = [esempio[i:f] for i, f in regola.trova(esempio)]
            if trovati:
                esito.aggiungi(
                    True,
                    f"Regola {nome}: riconosce {trovati[0]!r} nell'esempio da ignorare {esempio!r}.",
                    f"Regola {nome}: riconosce l'esempio_no n.{k}, che dovrebbe ignorare.",
                )
        neutri = [TESTO_NEUTRO[i:f] for i, f in regola.trova(TESTO_NEUTRO)]
        if neutri:
            esito.aggiungi(
                False,
                f"Regola {nome}: in un normale testo tecnico trova {neutri[:3]!r}: forse e' troppo generica.",
                f"Regola {nome}: trova {len(neutri)} valori in un normale testo tecnico: forse e' troppo generica.",
            )


def controlla(cartella_dizionari: Path, commessa: str | None = None, file: Path | None = None) -> EsitoControllo:
    """Controlla ``dizionari/<commessa>.yaml`` oppure un file indicato."""
    percorso = Path(file) if file else Path(cartella_dizionari) / f"{commessa}.yaml"
    esito = EsitoControllo(percorso=percorso)
    if not percorso.exists():
        esito.aggiungi(True, f"File non trovato: {percorso}")
        return esito
    dati = _leggi_grezzo(percorso, esito)
    if dati is None:
        return esito
    _controlla_struttura(dati, esito)
    try:
        diz = carica_dizionario_file(percorso)
    except ValueError as e:
        esito.aggiungi(True, f"Il dizionario non si carica: {e}")
        return esito
    _controlla_voci(diz, esito)
    _controlla_regole(diz, esito)

    per_categoria: dict[str, int] = {}
    for v in diz.voci:
        per_categoria[v.categoria] = per_categoria.get(v.categoria, 0) + 1
    esito.riepilogo = {
        "voci_per_categoria": per_categoria,
        "forme_totali": sum(len(v.forme()) for v in diz.voci),
        "regole_personalizzate": [r.categoria for r in diz.regole if r.personalizzata],
        "regole_attive": [r.categoria for r in diz.regole],
    }
    return esito
