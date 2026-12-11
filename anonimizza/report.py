"""Report della ricostruzione."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Report:
    sessione: str
    unita: str = "elementi"  # "celle" per Excel, "blocchi" per Word
    segnaposto_attesi: set[str] = field(default_factory=set)
    segnaposto_ritrovati: set[str] = field(default_factory=set)
    segnaposto_sconosciuti: set[str] = field(default_factory=set)
    segnaposto_alterati: set[str] = field(default_factory=set)  # storpiati non correggibili
    segnaposto_corretti: dict[str, str] = field(default_factory=dict)  # storpiato -> corretto
    modificati: list[str] = field(default_factory=list)
    aggiunti: list[str] = field(default_factory=list)
    eliminati: list[str] = field(default_factory=list)
    anomalie: list[str] = field(default_factory=list)  # rendono il file "da verificare"
    avvisi: list[str] = field(default_factory=list)  # informazioni utili, non bloccanti

    @property
    def segnaposto_spariti(self) -> set[str]:
        return self.segnaposto_attesi - self.segnaposto_ritrovati

    def ha_anomalie(self) -> bool:
        return bool(
            self.anomalie
            or self.segnaposto_spariti
            or self.segnaposto_sconosciuti
            or self.segnaposto_alterati
        )

    def testo(self, file_prodotto: str = "") -> str:
        r = []
        if self.ha_anomalie():
            r += [
                "!" * 70,
                "!!  ATTENZIONE: SONO STATE TROVATE ANOMALIE. CONTROLLA IL FILE PRIMA DI USARLO.",
                "!" * 70,
                "",
            ]
        r += [
            "REPORT DI RICOSTRUZIONE",
            f"Sessione: {self.sessione}",
            f"Data: {datetime.now().isoformat(sep=' ', timespec='seconds')}",
        ]
        if file_prodotto:
            r.append(f"File prodotto: {file_prodotto}")
        r += ["", "SEGNAPOSTO"]
        r.append(f"  attesi:     {len(self.segnaposto_attesi)}")
        r.append(f"  ritrovati:  {len(self.segnaposto_ritrovati & self.segnaposto_attesi)}")

        def elenco(titolo: str, voci, spiegazione: str = "") -> None:
            voci = sorted(voci)
            r.append(f"  {titolo}: {len(voci)}" + (f"  ({spiegazione})" if voci and spiegazione else ""))
            for v in voci:
                r.append(f"      - {v}")

        elenco("spariti", self.segnaposto_spariti, "presenti nel file pulito, assenti nella risposta")
        elenco("sconosciuti", self.segnaposto_sconosciuti, "inventati da Claude: lasciati come sono")
        elenco("alterati", self.segnaposto_alterati, "scritti male e non correggibili: lasciati come sono")
        r.append(
            f"  corretti automaticamente: {len(self.segnaposto_corretti)}"
            + ("  (scritti male da Claude, forma corretta certa)" if self.segnaposto_corretti else "")
        )
        for storpiato, corretto in sorted(self.segnaposto_corretti.items()):
            r.append(f"      - {storpiato} -> {corretto}")

        r += ["", f"MODIFICHE ({self.unita})"]
        for titolo, voci in (
            ("modificati", self.modificati),
            ("aggiunti", self.aggiunti),
            ("eliminati", self.eliminati),
        ):
            r.append(f"  {titolo}: {len(voci)}")
            for v in voci:
                r.append(f"      - {v}")

        if self.anomalie:
            r += ["", "ANOMALIE"] + [f"  - {a}" for a in self.anomalie]
        if self.avvisi:
            r += ["", "AVVISI"] + [f"  - {a}" for a in self.avvisi]
        if not self.ha_anomalie():
            r += ["", "Nessuna anomalia."]
        return "\n".join(r) + "\n"
