"""Sostituzione dei dati sensibili con segnaposto e ripristino dei valori veri.

Segnaposto: ``[[CATEGORIA_N]]`` per la forma principale di una voce del
dizionario (o per un valore trovato da una regola regex) e
``[[CATEGORIA_N_Vk]]`` per le altre forme della stessa voce (varianti, o la
stessa parola scritta con maiuscole diverse). Ogni forma ha il suo segnaposto,
cosi' in ricostruzione torna esattamente com'era scritta nell'originale.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .dizionario import Dizionario, Voce

# Un segnaposto valido, per esempio [[CLIENTE_1]] o [[CLIENTE_1_V2]].
RE_SEGNAPOSTO = re.compile(r"\[\[([A-Z][A-Z0-9_]*?)_(\d+)(?:_V(\d+))?\]\]")


def _normalizza(testo: str) -> str:
    """Forma di confronto: minuscole e spazi compattati."""
    return re.sub(r"\s+", " ", testo).strip().casefold()


def _regex_forma(forma: str, maiuscole_esatte: bool) -> str:
    """Regex di una forma del dizionario: spazi flessibili e confini di parola."""
    parti = [re.escape(p) for p in forma.split()]
    corpo = r"\s+".join(parti)
    # (?<!\w) e (?!\w) funzionano anche se la forma inizia o finisce con un
    # simbolo (per esempio "S.p.A."), a differenza di \b.
    corpo = rf"(?<!\w){corpo}(?!\w)"
    if maiuscole_esatte:
        corpo = f"(?-i:{corpo})"
    return corpo


def _sigla_corta(forma: str) -> bool:
    """Sigle corte tutte maiuscole (es. "AE", "BF"): si cercano con maiuscole esatte,
    altrimenti troverebbero parole comuni."""
    return len(forma) <= 3 and forma.isupper()


def dividi_fuori_segnaposto(testo: str):
    """Divide il testo in pezzi (pezzo, e_segnaposto) per non toccare i segnaposto."""
    ultimo = 0
    for m in RE_SEGNAPOSTO.finditer(testo):
        if m.start() > ultimo:
            yield testo[ultimo : m.start()], False
        yield m.group(0), True
        ultimo = m.end()
    if ultimo < len(testo):
        yield testo[ultimo:], False


@dataclass
class Mascheratore:
    """Tiene la tabella di corrispondenza di una sessione e maschera i testi."""

    dizionario: Dizionario
    # segnaposto -> valore vero (e' cio' che finisce nel vault)
    mappa: dict[str, str] = field(default_factory=dict)
    # valore vero (forma esatta) -> segnaposto
    _inversa: dict[str, str] = field(default_factory=dict)
    # (categoria, indice voce) -> numero N assegnato
    _numeri_voce: dict[tuple[str, int], int] = field(default_factory=dict)
    # categoria -> ultimo numero N usato
    _contatori: dict[str, int] = field(default_factory=dict)
    # segnaposto base -> ultimo k usato per le varianti
    _varianti: dict[str, int] = field(default_factory=dict)

    def __post_init__(self):
        # Indice forma normalizzata -> voce, e una sola regex con tutte le forme,
        # dalla piu' lunga alla piu' corta (cosi' "Acme Energia S.p.A." vince su "Acme").
        self._voce_per_forma: dict[str, Voce] = {}
        forme: list[tuple[str, bool]] = []
        for voce in self.dizionario.voci:
            for forma in voce.forme():
                self._voce_per_forma.setdefault(_normalizza(forma), voce)
                forme.append((forma, voce.maiuscole_esatte or _sigla_corta(forma)))
        forme.sort(key=lambda x: len(x[0]), reverse=True)
        if forme:
            self._re_dizionario = re.compile(
                "|".join(_regex_forma(f, esatte) for f, esatte in forme), re.IGNORECASE
            )
        else:
            self._re_dizionario = None

    # ------------------------------------------------------------------ segnaposto
    def _nuovo_numero(self, categoria: str) -> int:
        self._contatori[categoria] = self._contatori.get(categoria, 0) + 1
        return self._contatori[categoria]

    def _registra(self, valore: str, segnaposto: str) -> str:
        self.mappa[segnaposto] = valore
        self._inversa[valore] = segnaposto
        return segnaposto

    def segnaposto_voce(self, voce: Voce, testo_trovato: str) -> str:
        """Segnaposto per una forma (esatta) di una voce del dizionario."""
        if testo_trovato in self._inversa:
            return self._inversa[testo_trovato]
        chiave = (voce.categoria, voce.indice)
        if chiave not in self._numeri_voce:
            self._numeri_voce[chiave] = self._nuovo_numero(voce.categoria)
        base = f"{voce.categoria}_{self._numeri_voce[chiave]}"
        if testo_trovato == voce.valore and f"[[{base}]]" not in self.mappa:
            return self._registra(testo_trovato, f"[[{base}]]")
        # Ogni altra forma ha la sua variante: V2, V3, ...
        k = max(self._varianti.get(base, 1), 1) + 1
        self._varianti[base] = k
        return self._registra(testo_trovato, f"[[{base}_V{k}]]")

    def segnaposto_regola(self, categoria: str, testo_trovato: str) -> str:
        """Segnaposto per un valore trovato da una regola regex."""
        if testo_trovato in self._inversa:
            return self._inversa[testo_trovato]
        n = self._nuovo_numero(categoria)
        return self._registra(testo_trovato, f"[[{categoria}_{n}]]")

    # ------------------------------------------------------------------ mascheramento
    def _maschera_dizionario(self, testo: str) -> str:
        if self._re_dizionario is None:
            return testo

        def sostituisci(m: re.Match) -> str:
            voce = self._voce_per_forma.get(_normalizza(m.group(0)))
            if voce is None:  # non dovrebbe succedere
                return m.group(0)
            return self.segnaposto_voce(voce, m.group(0))

        return self._re_dizionario.sub(sostituisci, testo)

    def _maschera_dizionario_fuori(self, testo: str) -> str:
        """Dizionario applicato solo fuori dai segnaposto gia' inseriti."""
        return "".join(
            p if e_segnaposto else self._maschera_dizionario(p)
            for p, e_segnaposto in dividi_fuori_segnaposto(testo)
        )

    def _maschera_regole(self, testo: str, solo_numeri: bool = False) -> str:
        for regola in self.dizionario.regole:
            if solo_numeri and not regola.anche_numeri:
                continue
            pezzi = []
            for pezzo, e_segnaposto in dividi_fuori_segnaposto(testo):
                if e_segnaposto:
                    pezzi.append(pezzo)
                    continue
                risultato, ultimo = [], 0
                for inizio, fine in regola.trova(pezzo):
                    risultato.append(pezzo[ultimo:inizio])
                    risultato.append(self.segnaposto_regola(regola.categoria, pezzo[inizio:fine]))
                    ultimo = fine
                risultato.append(pezzo[ultimo:])
                pezzi.append("".join(risultato))
            testo = "".join(pezzi)
        return testo

    def maschera_testo(self, testo: str, solo_dizionario: bool = False) -> str:
        """Maschera un testo: prima le regole regex (cosi' un'email che contiene
        il nome del cliente sparisce per intero), poi le voci del dizionario."""
        if not testo:
            return testo
        if not solo_dizionario:
            testo = self._maschera_regole(testo)
        return self._maschera_dizionario_fuori(testo)

    def maschera_numero(self, numero_come_testo: str) -> str:
        """Per le celle numeriche: solo dizionario e regole con ``anche_numeri``
        (es. partita IVA salvata come numero). Le altre regole, come il telefono,
        darebbero troppi falsi positivi sugli importi."""
        testo = self._maschera_regole(numero_come_testo, solo_numeri=True)
        return self._maschera_dizionario_fuori(testo)

    def maschera_formula(self, formula: str) -> str:
        """Maschera una formula Excel: le stringhe tra virgolette come testo normale,
        il resto (riferimenti, nomi di fogli) solo con il dizionario."""
        pezzi, ultimo = [], 0
        for m in re.finditer(r'"(?:[^"]|"")*"', formula):
            pezzi.append(self.maschera_testo(formula[ultimo : m.start()], solo_dizionario=True))
            pezzi.append('"' + self.maschera_testo(m.group(0)[1:-1]) + '"')
            ultimo = m.end()
        pezzi.append(self.maschera_testo(formula[ultimo:], solo_dizionario=True))
        return "".join(pezzi)


# ---------------------------------------------------------------------- ripristino
def smaschera(testo: str, mappa: dict[str, str], sconosciuti: set[str] | None = None) -> str:
    """Rimette i valori veri al posto dei segnaposto. I segnaposto che non sono
    nella mappa restano come sono e vengono aggiunti a ``sconosciuti``."""
    if not isinstance(testo, str) or "[[" not in testo:
        return testo

    def sostituisci(m: re.Match) -> str:
        if m.group(0) in mappa:
            return mappa[m.group(0)]
        if sconosciuti is not None:
            sconosciuti.add(m.group(0))
        return m.group(0)

    return RE_SEGNAPOSTO.sub(sostituisci, testo)


def trova_segnaposto(testo: str) -> set[str]:
    """Tutti i segnaposto validi presenti nel testo."""
    return {m.group(0) for m in RE_SEGNAPOSTO.finditer(testo)}


def _regex_sospetti(categorie: set[str]) -> re.Pattern:
    """Segnaposto scritti male: minuscole, spazi, trattini, parentesi singole,
    zeri iniziali ("[[cliente_1]]", "[CLIENTE_1]", "[[ CLIENTE 01 V2 ]]")."""
    alternative = sorted(categorie, key=len, reverse=True)
    cat = "|".join(r"[\s_-]*".join(re.escape(p) for p in c.split("_")) for c in alternative)
    return re.compile(
        rf"\[{{1,2}}\s*(?P<cat>{cat})[\s_-]*(?P<n>\d+)(?:[\s_-]*V(?P<v>\d+))?\s*\]{{1,2}}",
        re.IGNORECASE,
    )


def correggi_segnaposto(testo: str, mappa: dict[str, str]) -> tuple[str, dict[str, str], set[str]]:
    """Corregge i segnaposto storpiati da Claude quando la correzione e' certa,
    cioe' quando la forma corretta esiste nella tabella della sessione.

    Restituisce (testo corretto, {storpiato: corretto}, storpiati non correggibili).
    """
    categorie = {RE_SEGNAPOSTO.match(s).group(1) for s in mappa if RE_SEGNAPOSTO.match(s)}
    if not categorie:
        return testo, {}, set()
    compatte = {re.sub(r"[^A-Z0-9]", "", c): c for c in categorie}
    corretti: dict[str, str] = {}
    non_corretti: set[str] = set()

    def sostituisci(m: re.Match) -> str:
        trovato = m.group(0)
        if RE_SEGNAPOSTO.fullmatch(trovato):
            return trovato  # gia' corretto
        cat = compatte[re.sub(r"[^A-Za-z0-9]", "", m.group("cat")).upper()]
        corretto = f"[[{cat}_{int(m.group('n'))}" + (f"_V{int(m.group('v'))}" if m.group("v") else "") + "]]"
        if corretto in mappa:
            corretti[trovato] = corretto
            return corretto
        non_corretti.add(trovato)
        return trovato

    return _regex_sospetti(categorie).sub(sostituisci, testo), corretti, non_corretti


def trova_segnaposto_alterati(testo: str, categorie: set[str]) -> set[str]:
    """Segnaposto storpiati presenti nel testo (senza correggerli)."""
    if not categorie:
        return set()
    return {
        m.group(0) for m in _regex_sospetti(categorie).finditer(testo) if not RE_SEGNAPOSTO.fullmatch(m.group(0))
    }
