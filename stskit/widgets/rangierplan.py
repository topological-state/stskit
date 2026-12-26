"""
Qt-Fenster Rangierplan
"""

from __future__ import annotations
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from PySide6 import QtCore
from PySide6.QtCore import (
    Slot,
    QModelIndex,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    QItemSelection,
    QItemSelectionModel,
    QAbstractTableModel,
    Qt,
)
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import QWidget, QAbstractItemView

from stskit.dispo.anlage import Anlage
from stskit.dispo.betrieb import Betrieb
from stskit.plugin.stsobj import Ereignis
from stskit.model.bahnhofgraph import BahnhofElement
from stskit.model.zielgraph import ZielGraphNode, ZielLabelType
from stskit.model.zuggraph import ZugGraphNode
from stskit.plugin.stsobj import format_minutes, format_verspaetung
from stskit.qt.ui_rangierplan import Ui_RangierplanWidget
from stskit.widgets.fahrplan import FahrplanModell


class Lokstatus:
    """
    Status von rangierenden Loks

    Der Status setzt sich aus zwei Elementen zusammen:
    1. Fahrzustand
    2. Gleisfehlerwarnung

    Die Gleisfehlerwarnung überlagert den Fahrzustand.
    """

    WERTEBEREICH = {
        "unbekannt",  # zustand unbekannt
        "gleisfehler",  # lokgleis stimmt nicht mit zuggleis überein (können wir das erkennen?)
        "unsichtbar",  # zug ist noch nicht im stellwerk
        "unterwegs",  # zug/lok fährt
        "halt",  # zug/lok hält vor signal oder sonstwo
        "am gleis",  # zug ist am gleis, wo der rangiervorgang stattfinden soll
        "erledigt",
    }

    DARSTELLUNGSTEXT = {
        "unbekannt": "",
        "gleisfehler": "Gleisfehler",
        "unsichtbar": "",
        "unterwegs": "unterwegs",
        "halt": "Halt",
        "am gleis": "am Gleis",
        "erledigt": "erledigt",
    }

    # SVG colors: https://www.w3.org/TR/SVG11/types.html#ColorKeywords
    DARSTELLUNGSFARBE = {
        "unbekannt": QColor("white"),
        "gleisfehler": QColor("orangered"),
        "unsichtbar": QColor("white"),
        "unterwegs": QColor("limegreen"),
        "halt": QColor("tomato"),
        "am gleis": QColor("skyblue"),
        "erledigt": QColor("gray"),
    }

    EREIGNIS_STATUS_MAP = {
        "einfahrt": "unterwegs",
        "ausfahrt": "erledigt",
        "ankunft": "am gleis",
        "abfahrt": "unterwegs",
        "rothalt": "halt",
        "wurdegruen": "unterwegs",
        "kuppeln": "erledigt",
    }

    def __init__(self):
        self._status = "unbekannt"
        self._letztes_gleis = ""
        self._gleisfehler = False

    def __str__(self) -> str:
        return self.DARSTELLUNGSTEXT[self.status]

    @property
    def status(self) -> str:
        """
        Zusammenfassender Status einer Lok

        Der Status setzt sich aus zwei Elementen zusammen:
        1. Fahrzustand als String-Wert im Attribut _status
        2. Gleisfehlerwarnung als Bool-Wert im Attribut _gleisfehler

        Die Gleisfehlerwarnung überlagert den Fahrzustand.

        Der Property-Setter kann den Gleisfehlerzustand nur setzen, aber nicht löschen.
        Der Gleisfehler sollte daher nur über das Gleisfehler-Property geändert werden.
        """

        if self._gleisfehler:
            return "gleisfehler"
        else:
            return self._status

    @status.setter
    def status(self, status: str) -> None:
        if status not in self.WERTEBEREICH:
            raise ValueError(f"{status} ist kein erlaubter Lokstatus.")
        if status == "gleisfehler":
            self._gleisfehler = True
        else:
            self._status = status

    @property
    def gleisfehler(self) -> bool:
        """
        Gleisfehlerwarnung

        Ein Gleisfehler zeigt an, ob die Lok auf das falsche Gleis programmiert ist.
        Solange der Gleisfehler gesetzt ist, zeigt der Status "gleisfehler".
        Wenn er zurückgesetzt wird, zeigt der Status wieder den Fahrzustand.

        Der Gleisfehler muss von extern gesetzt werden, die Klasse selber kann ihn nicht erkennen.

        Returns:
            True, wenn ein Gleisfehler vorliegt, sonst False.
        """

        return self._gleisfehler

    @gleisfehler.setter
    def gleisfehler(self, gleisfehler: bool) -> None:
        self._gleisfehler = gleisfehler

    @property
    def qt_farbe(self) -> QColor:
        """
        In Qt-Farbe codierter Status.

        Returns:
            Status als QColor.
        """

        return self.DARSTELLUNGSFARBE[self.status]

    def update_von_zug(self, lok: ZugGraphNode):
        """
        Lokstatus aus Zugdaten aktualisieren.

        Args:
            lok: Daten der Lok.

        Returns:
            Neuer Statuswert.
        """

        if self.status in {"erledigt", "halt"}:
            return self.status

        if lok.sichtbar:
            status = "unterwegs"
        elif lok.ausgefahren:
            status = "erledigt"
        else:
            status = "unsichtbar"

        self.status = status
        return self.status

    def update_von_ereignis(self, ereignis: Ereignis) -> str:
        """
        Lokstatus aus Ereignisdaten aktualisieren.

        Args:
            ereignis: Plugin-Ereignis.

        Returns:
            Neuer Statuswert.
        """

        if self.status in {"erledigt"}:
            pass
        else:
            status = self.EREIGNIS_STATUS_MAP.get(ereignis.art, "")
            if status:
                self.status = status

        return self.status

    def toggle_status(self):
        """
        Lokstatus zwischen Unterwegs und Halt umschalten, wenn erlaubt.
        """

        if self.status == "halt":
            self.status = "unterwegs"
        elif self.status == "unterwegs":
            self.status = "halt"


class Zugstatus:
    """
    Status des rangierenden Zuges
    """

    WERTEBEREICH = {
        "unbekannt",
        "unsichtbar",
        "unterwegs",
        "halt",
        "am gleis",
        "bereit",
        "erledigt",
    }

    DARSTELLUNGSTEXT = {
        "unbekannt": "",
        "unsichtbar": "",
        "unterwegs": "Fahrt",
        "halt": "Halt",
        "am gleis": "am Gleis",
        "bereit": "bereit",
        "erledigt": "erledigt",
    }

    DARSTELLUNGSFARBE = {
        "unbekannt": QColor("white"),
        "unsichtbar": QColor("white"),
        "bereit": QColor("khaki"),
        "unterwegs": QColor("limegreen"),
        "halt": QColor("tomato"),
        "am gleis": QColor("skyblue"),
        "erledigt": QColor("gray"),
    }

    EREIGNIS_STATUS_MAP = {
        "einfahrt": "unterwegs",
        "ausfahrt": "erledigt",
        "ankunft": "unterwegs",  # ausser ankunft am zielgleis -> am gleis
        "abfahrt": "unterwegs",  # ausser abfahrt vom zielgleis -> bereit oder erledigt
        "rothalt": "halt",
        "wurdegruen": "unterwegs",
    }

    def __init__(self):
        self._status = "unbekannt"
        self._letztes_gleis = ""

    def __str__(self) -> str:
        return self.DARSTELLUNGSTEXT[self.status]

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, status: str) -> None:
        if status not in self.WERTEBEREICH:
            raise ValueError(f"{status} ist kein erlaubter Zugstatus.")
        self._status = status

    @property
    def qt_farbe(self) -> QColor:
        """
        In Qt-Farbe codierter Status.

        Returns:
            Status als QColor.
        """
        return self.DARSTELLUNGSFARBE[self.status]

    def update_von_zug(self, zug: ZugGraphNode, plangleis: str) -> str:
        """
        Status anhand von Zugdaten aktualisieren.

        Args:
            zug: Zugdaten.
            plangleis: Geplantes Gleis des Rangiervorgangs.

        Returns:
            Neuer Status.
        """

        if self.status in {"erledigt", "halt", "bereit"}:
            return self.status

        if zug.sichtbar:
            if zug.amgleis and zug.plangleis == plangleis:
                status = "am gleis"
            else:
                status = "unterwegs"
        elif zug.ausgefahren:
            status = "erledigt"
        else:
            status = "unsichtbar"

        self.status = status
        return self.status

    def update_von_ereignis(self, ereignis: Ereignis, plangleis: str) -> str:
        """
        Status anhand von Plugin-Ereignis aktualisieren.

        Args:
            ereignis: Plugin-Ereignis.
            plangleis: Geplantes Gleis des Rangiervorgangs.

        Returns:
            Neuer Status.
        """

        if self.status in {"erledigt"}:
            return self.status

        status = self.EREIGNIS_STATUS_MAP.get(ereignis.art, "")

        if ereignis.art == "ankunft":
            self._letztes_gleis = ereignis.plangleis
            if ereignis.amgleis and ereignis.plangleis == plangleis:
                status = "am gleis"
        elif ereignis.art == "abfahrt" and self._letztes_gleis == plangleis:
            if ereignis.amgleis:
                status = "bereit"
            else:
                status = "erledigt"

        if status:
            self.status = status
        return self.status


@dataclass
class Rangiervorgang:
    """
    Zug- und Lokdaten für einen Rangiervorgang.

    Attributes:
        vorgang: "Lokwechsel" oder "Lokumlauf" gemäss Sim-Flag.
        zid: Zug-ID vom Sim.
        name: Zugname (Gattung und Nummer).
        von: Name des Einfahrtsgleises.
        nach: Name des Ausfahrtsgleises.
        fid: Ziel-ID (zid, Zeit, Ort), entsprechend dem Label im Zielgraphen.
        gleis: Name des effektiven Zielgleises, wo der Vorgang stattfindet.
        plan: Name des fahrplanmässigen Zielgleises, wo der Vorgang stattfindet.
        p_an, p_ab: Planmässige Ankunfts- und Abfahrtszeit am Zielgleis in Minuten.
        v_an, v_ab: Ankunfts- und Abfahrtsverspätung am Zielgleis in Minuten.
        t_an: Geschätzte oder erfolgte Ankunftszeit am Zielgleis in Minuten.
        t_erledigt: Zeitpunkt der vollständigen Erledigung am Zielgleis in Minuten.
            Vollständig heisst: Ersatzlok gekuppelt, Ursprungslok ausgefahren.
        zug_status: Status des Zuges.
        lok_zid: Zug-ID der Ursprungslok, verfügbar nach dem Abkuppeln; negativ.
        lok_nach: Name des Ziel-Anschlussgleises der Ursprungslok.
        lok_status: Status der Ursprungslok.
        ersatzlok_zid: Zug-ID der Ersatzlok, verfügbar nach dem ersten Annahmeangebot; negativ.
        ersatzlok_von: Name des Herkunfts-Anschlussgleises der Ersatzlok.
        ersatzlok_status: Status der Ersatzlok.

    Bemerkung:
        Das Lokziel und der Ersatzlokherkunft werden im Fahrplan numerisch als enr angegeben.
        Es wird in mehreren Stellwerken beobachtet, dass diese enr im Signalgraphen nicht verzeichnet ist.
        Wenn der Gleisname verzeichnet ist, enthalten lok_nach und ersatzlok_von den Gleisnamen,
        ansonsten in Klammern die enr.
    """

    vorgang: str = ""
    zid: int | None = None
    name: str = ""
    von: str = ""
    nach: str = ""

    fid: ZielLabelType | None = None
    gleis: str = ""
    plan: str = ""
    p_an: float | int = 0
    p_ab: float | int | None = 0
    v_an: float | int = 0
    v_ab: float | int = 0
    t_an: float | int = 0
    t_erledigt: float | int = 0

    zug_status: Zugstatus = field(default_factory=Zugstatus)
    # die lok-id wird erst beim abkuppeln bekannt
    lok_zid: int | None = None
    lok_nach: str | None = None
    lok_status: Lokstatus = field(default_factory=Lokstatus)
    # die ersatzlok wird erst bei der abfrage bekannt
    ersatzlok_zid: int | None = None
    ersatzlok_von: str | None = None
    ersatzlok_status: Lokstatus = field(default_factory=Lokstatus)


class Rangierplan:
    def __init__(self, anlage: Anlage, betrieb: Betrieb):
        self.anlage = anlage
        self.betrieb: Betrieb = betrieb
        self.rangierliste: dict[ZielLabelType, Rangiervorgang] = {}
        # zugname, zid
        self.loks: dict[str, int] = {}
        # zugname, zid
        self.ersatzloks: dict[str, int] = {}
        # lok-zid, key of rangierliste (loks und ersatzloks)
        self.lok_index: dict[int, ZielLabelType] = {}
        # zug-zid, keys of rangierliste
        self.zug_index: dict[int, set[ZielLabelType]] = {}

    def update(self):
        """
        Reguläre Aktualisierung der Rangiertabelle.

        1. Sucht neue Loks im Zuggraphen.
        2. Sucht Zuege, die Rangiervorgänge im Fahrplan haben.
        3. Aktualisert die Zug- und Lokstatusdaten.

        Views der Rangiertabelle müssen nachher neu eingelesen werden.
        """

        self.loks_suchen()
        self.zuege_suchen()
        self.zuege_aktualisieren()

    def _vorang_erstellen(
        self, zug: ZugGraphNode, ziel: ZielGraphNode, **kwargs
    ) -> Rangiervorgang:
        """
        Unveränderliche Attribute einmalig initialisieren.

        Args:
            zug: Zugdaten.
            ziel: Zieldaten.
            kwargs: Startwerte für die Attribute des Rangiervorgangs.
        """

        rd = Rangiervorgang(**kwargs)
        rd.zid = zug.zid
        rd.fid = ziel.fid
        rd.name = zug.name
        rd.von = zug.von
        rd.nach = zug.nach
        rd.plan = ziel.plan
        rd.gleis = zug.gleis

        return rd

    def zuege_suchen(self):
        """
        Züge suchen, die einen Rangiervorgang im Fahrplan haben.

        Die Fahrziele mit Lokumlauf oder Lokwechsel werden in die Rangierlieste geschrieben.
        Die Rangierdaten-Objekt werden so weit wie möglich ausgefüllt.
        Die Lokdaten (zid und status) werden hier offen gelassen.

        Die Methode sucht die Einfahrts- und Ausfahrtsknoten aus dem Lokwechselflag,
        um Ziel und Herkunft der Lok bzw. Ersatzlok zu bestimmen.
        Dies ist leider nicht immer möglich, weil die Daten von der Pluginschnittstelle oft unvollständig sind.
        Wenn nur die Relation einer Lok fehlt, kann der Name dieses Anschlusses nicht angezeigt werden.
        Wenn beide Relationen fehlen, können die Ursprungs- und Ersatzloks nicht zugeordnet werden.
        """

        for fid, ziel in self.betrieb.zielgraph.nodes(data=True):
            if fid in self.rangierliste:
                continue

            if ziel.lokumlauf:
                zug = self.anlage.zuggraph.nodes[fid.zid]
                rd = self._vorang_erstellen(zug, ziel, vorgang="Lokumlauf")
                rd.lok_nach = ziel.gleis
                rd.zug_status.update_von_zug(zug, ziel.plan)
                self.rangierliste[fid] = rd

            elif (enrs := ziel.lokwechsel) is not None:
                zug = self.anlage.zuggraph.nodes[fid.zid]
                rd = self._vorang_erstellen(zug, ziel, vorgang="Lokwechsel")
                # anhand der enr herausfinden, welches die ersatzlok ist!
                abstellgleise = {
                    enr: self.anlage.bahnhofgraph.find_gleis_enr(enr)
                    or BahnhofElement(BahnhofElement.Typ.AGL, f"({enr})")
                    for enr in enrs
                }
                typen = {
                    enr: self.anlage.signalgraph.nodes[enr]["typ"]
                    if self.anlage.signalgraph.has_node(enr)
                    else 999
                    for enr in enrs
                }
                sortierte_enrs = sorted(enrs, key=lambda enr: typen[enr])

                for enr, renr in zip(sortierte_enrs, reversed(sortierte_enrs)):
                    if typen[enr] == 6:
                        rd.ersatzlok_von = abstellgleise[enr].name
                        if rd.lok_nach is None:
                            rd.lok_nach = abstellgleise[renr].name
                    elif typen[enr] == 7:
                        rd.lok_nach = abstellgleise[enr].name
                        if rd.ersatzlok_von is None:
                            rd.ersatzlok_von = abstellgleise[renr].name

                rd.zug_status.update_von_zug(zug, ziel.plan)
                self.rangierliste[fid] = rd

    def zuege_aktualisieren(self):
        """
        Laufende Rangiervorgänge aus den Anlagedaten aktualisieren.

        Überprüft den Status der in der Rangierliste verzeichneten Vorgänge:
        - Aktualisiert Zielgleis, Zeiten und Verspätung
        - Verknüpft Lok und Ersatzlok mit den Lokdaten aus dem loks-Verzeichnis falls noch nicht geschehen.
        - Aktualisiert den Status von Lok und Ersatzlok.
        - Prüft auf Übereinstimmung der Zielgleise von Zug und Ersatzlok.
        - Setzt die Erledigungszeit, wenn Zug, Lok und Ersatzlok neu alle erledigt sind.
        """

        for fid, rd in self.rangierliste.items():
            ziel = self.betrieb.zielgraph.nodes[fid]

            rd.gleis = ziel.gleis
            rd.p_an = ziel.p_an
            try:
                rd.p_ab = ziel.p_ab
            except AttributeError:
                try:
                    fid2 = self.betrieb.zielgraph.next_node(fid, ersatz_erlaubt=True)
                    ziel2 = self.betrieb.zielgraph.nodes[fid2]
                    rd.p_ab = ziel2.p_an
                except (AttributeError, KeyError, ValueError):
                    rd.p_ab = None

            rd.v_an = ziel.v_an
            rd.v_ab = ziel.v_ab
            rd.t_an = ziel.p_an + ziel.v_an

            if fid.zid in self.zug_index:
                self.zug_index[fid.zid].add(fid)
            else:
                self.zug_index[fid.zid] = {fid}

            if rd.lok_zid is None:
                try:
                    rd.lok_zid = self.loks[rd.name]
                    rd.lok_status.status = "unbekannt"
                except KeyError:
                    pass
                else:
                    if rd.lok_zid is not None:
                        self.lok_index[rd.lok_zid] = fid
            if rd.lok_zid is not None:
                rd.lok_status.update_von_zug(self.anlage.zuggraph.nodes[rd.lok_zid])

            if rd.ersatzlok_zid is None:
                try:
                    rd.ersatzlok_zid = self.ersatzloks[rd.name]
                    rd.ersatzlok_status.status = "unbekannt"
                except KeyError:
                    pass
                else:
                    if rd.ersatzlok_zid is not None:
                        self.lok_index[rd.ersatzlok_zid] = fid
            if rd.ersatzlok_zid is not None:
                rd.ersatzlok_status.update_von_zug(
                    self.anlage.zuggraph.nodes[rd.ersatzlok_zid]
                )
                self.gleisfehler_pruefen(rd)

            if rd.t_erledigt == 0:
                if (
                    rd.zug_status.status == "erledigt"
                    and (rd.lok_zid is None or rd.lok_status.status == "erledigt")
                    and (
                        rd.ersatzlok_zid is None
                        or rd.ersatzlok_status.status == "erledigt"
                    )
                ):
                    rd.t_erledigt = self.anlage.simzeit_minuten

    def gleisfehler_pruefen(self, rd: Rangiervorgang):
        """
        Rangiervorgang auf Gleisfehler prüfen.

        Prüft, ob die Ersatzlok auf das gleiche Gleis wie ihr Zielzug programmiert ist.
        Wenn nicht wird ein Gleisfehler gemeldet, so dass der Fdl die Lok auf das richtige Gleis leiten kann.

        Args:
            rd: Rangierdaten des Zuges.
        """

        if rd.ersatzlok_zid not in self.betrieb.zielgraph.zuganfaenge:
            return

        for fid in self.betrieb.zielgraph.zugpfad(rd.ersatzlok_zid):
            ziel = self.betrieb.zielgraph.nodes[fid]
            if ziel.plan == rd.plan:
                rd.ersatzlok_status.gleisfehler = ziel.gleis != rd.gleis
                break

    def loks_suchen(self):
        """
        Loks und Ersatzloks im Zuggraph suchen

        Sucht Züge im Zuggraph, die mit dem Präfix 'Lok' oder 'Ersatzlok' beginnen und eine negative zid haben.
        Der Präfix wird abgetrennt und die Lok in den loks- bzw. ersatzloks-Dictionaries eingetragen.

        Die Loks werden hier nicht mit einem Rangiervorgang verknüpft.
        Dies erledigt die Methode zuege_aktualisieren.
        """

        for zid, zug in self.anlage.zuggraph.nodes(data=True):
            if zid >= 0:
                continue

            try:
                parts = zug.name.split()
            except AttributeError:
                continue

            if parts[0] == "Lok":
                zug_name = " ".join(parts[1:])
                self.loks[zug_name] = zid
            elif parts[0] == "Ersatzlok":
                zug_name = " ".join(parts[1:])
                self.ersatzloks[zug_name] = zid

    def plugin_ereignis(self, ereignis: Ereignis) -> set[ZielLabelType]:
        """
        Lokstatus nach Plugin-Ereignis aktualisieren.

        Verteilt die Ereignisnachricht auf die lok_ereignis- und zug_ereignis-Methoden.

        Returns:
            fids der geänderten Rangierdatensätze.
        """

        rd_ids = set()

        if ereignis.zid in self.lok_index:
            rd_ids.update(self.lok_ereignis(ereignis))
        elif ereignis.zid in self.zug_index:
            rd_ids.update(self.zug_ereignis(ereignis))

        return rd_ids

    def lok_ereignis(self, ereignis: Ereignis) -> set[ZielLabelType]:
        """
        Lok- bzw. Ersatzlokstatus gemäss Plugin-Ereignis aktualisieren.

        Args:
            ereignis: Plugin-Ereignis.

        Returns:
            fids der geänderten Rangierdatensätze;
            leer, wenn das Ereignis keine Auswirkung hatte.
        """

        rd_ids = set()

        try:
            fid = self.lok_index[ereignis.zid]
            rd = self.rangierliste[fid]
        except KeyError:
            return rd_ids

        if ereignis.zid in self.loks.values():
            if rd.lok_status.status != "erledigt":
                rd.lok_status.update_von_ereignis(ereignis)
                rd_ids.add(fid)
        elif ereignis.zid in self.ersatzloks.values():
            if rd.ersatzlok_status.status != "erledigt":
                rd.ersatzlok_status.update_von_ereignis(ereignis)
                rd_ids.add(fid)
        if rd_ids and ereignis.art == "kuppeln":
            rd.zug_status.status = "erledigt"

        return rd_ids

    def zug_ereignis(self, ereignis: Ereignis) -> set[ZielLabelType]:
        """
        Zugstatus gemäss Plugin-Ereignis aktualisieren.

        Args:
            ereignis: Plugin-Ereignis.

        Returns:
            fids der geänderten Rangierdatensätze;
            leer, wenn das Ereignis keine Auswirkung hatte.
        """

        rd_ids = set()

        try:
            fids = self.zug_index[ereignis.zid]
        except KeyError:
            return rd_ids

        for fid in fids:
            rd = self.rangierliste[fid]
            if rd.zug_status.status != "erledigt":
                rd.zug_status.update_von_ereignis(ereignis, rd.plan)
                rd_ids.add(fid)

        return rd_ids


class RangiertabelleModell(QAbstractTableModel):
    """
    Datenmodell für Rangiertabelle
    """

    def __init__(self, anlage: Anlage, betrieb: Betrieb):
        super().__init__()

        self._columns: list[str] = [
            "Zug",
            "Von",
            "An",
            "Ab",
            "Gleis",
            "Status",
            "VAn",
            "Vorgang",
            "L nach",
            "L Status",
            "E von",
            "E Status",
        ]
        self.rangierziele: list[ZielLabelType] = []
        self.rangierplan = Rangierplan(anlage, betrieb)

    def update(self):
        """
        Rangierplan neu berechnen und die Rangierzielliste aktualisieren.
        """
        self.beginResetModel()
        self.rangierplan.update()
        self.rangierziele = list(self.rangierplan.rangierliste.keys())
        self.endResetModel()

    def plugin_ereignis(self, ereignis: Ereignis):
        """
        Rangiertabelle gemäss Plugin-Ereignis aktualisieren.

        Args:
            ereignis: Plugin-Ereignis.
        """
        fids = self.rangierplan.plugin_ereignis(ereignis)
        self.emit_changes(ziele=fids)

    def emit_changes(
        self,
        ziele: Iterable[ZielLabelType] | None = None,
        spalten: Iterable[str] | None = None,
    ):
        """
        Änderungen an den Rangierdaten an den Viewer melden.

        Ruft das entsprechende Qt-Ereignis auf.

        Args:
            ziele: fid's der betroffenen Ziele; alle Zeilen, wenn None.
            spalten: Namen der betroffenen Spalten; alle Spalten, wenn None.
        """

        if ziele:
            ziele = set(ziele)
            rows = [row for row, ziel in enumerate(self.rangierziele) if ziel in ziele]
            row_min = min(rows)
            row_max = max(rows)
        else:
            row_min = 0
            row_max = len(self.rangierziele) - 1

        if spalten:
            spalten = set(spalten)
            cols = [
                col for col, spalte in enumerate(self._columns) if spalte in spalten
            ]
            col_min = min(cols)
            col_max = max(cols)
        else:
            col_min = 0
            col_max = len(self._columns) - 1

        index1 = self.index(row_min, col_min)
        index2 = self.index(row_max, col_max)
        self.dataChanged.emit(index1, index2)

    def columnCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        return len(self._columns)

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        return len(self.rangierziele)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """
        Daten pro Zelle ausgeben.

        Args:
            index: Enthält Spalte und Zeile der gewünschten Zelle.
            role: Gewünschtes Datenfeld:
                - UserRole gibt die Originaldaten aus (zum Sortieren benötigt).
                - DisplayRole gibt die Daten formatiert als str oder int aus.
                - CheckStateRole gibt an, ob ein Zug am Gleis steht.
                - ForegroundRole färbt die eingefahrenen, ausgefahrenen und noch unsichtbaren Züge unterschiedlich ein.
                - TextAlignmentRole richtet den Text aus.

        Returns:
            Verschiedene Qt-Daten.
        """

        if not index.isValid():
            return None

        try:
            fid = self.rangierziele[index.row()]
            rd = self.rangierplan.rangierliste[fid]
            col = self._columns[index.column()]
        except (IndexError, KeyError):
            return None

        if role == Qt.ItemDataRole.UserRole:
            if col == "ID":
                return rd.zid
            elif col == "Zug":
                return rd.name
            elif col == "Von":
                return rd.von
            elif col == "An":
                return rd.t_an
            elif col == "Ab":
                return rd.p_ab
            elif col == "Gleis":
                return rd.gleis
            elif col == "Status":
                return rd.zug_status.status
            elif col == "VAn":
                return rd.v_an
            elif col == "Vorgang":
                return rd.vorgang
            elif col == "L nach":
                return rd.lok_nach
            elif col == "L Status":
                return rd.lok_status.status
            elif col == "E von":
                return rd.ersatzlok_von
            elif col == "E Status":
                return rd.ersatzlok_status.status
            else:
                return None

        if role == Qt.ItemDataRole.DisplayRole:
            if col == "ID":
                return rd.zid
            elif col == "Zug":
                return rd.name
            elif col == "Von":
                return rd.von
            elif col == "An":
                return format_minutes(rd.t_an)
            elif col == "Ab":
                if rd.p_ab is not None:
                    return format_minutes(rd.p_ab)
            elif col == "Gleis":
                return rd.gleis
            elif col == "Status":
                return str(rd.zug_status)
            elif col == "VAn":
                return format_verspaetung(rd.v_an)
            elif col == "Vorgang":
                return rd.vorgang
            elif col == "L nach":
                return rd.lok_nach
            elif col == "L Status":
                return str(rd.lok_status)
            elif col == "E von":
                if rd.ersatzlok_von is not None:
                    return rd.ersatzlok_von
            elif col == "E Status":
                return str(rd.ersatzlok_status)
            else:
                return None

        elif role == Qt.ItemDataRole.ForegroundRole:
            # rgb = self.zugschema.zugfarbe_rgb(zug)
            # farbe = QtGui.QColor(*rgb)

            if col == "ID":
                return None
            elif col == "Status":
                return rd.zug_status.qt_farbe
            elif col == "L Status":
                return rd.lok_status.qt_farbe
            elif col == "E Status":
                return rd.ersatzlok_status.qt_farbe
            else:
                return None

        elif role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignHCenter + Qt.AlignmentFlag.AlignVCenter

        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """
        Den Text der Kopfzeile und -spalte ausgeben.

        Args:
            section: Element-Index.
            orientation: Wahl Zeile oder Spalte.
            role: DisplayRole gibt den Spaltentitel oder die Zug-ID aus.
        """
        if role == Qt.ItemDataRole.DisplayRole:
            if orientation == Qt.Orientation.Horizontal:
                return self._columns[section]
            elif orientation == Qt.Orientation.Vertical:
                return self.rangierziele[section]

        return None


class RangiertabelleFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._simzeit: int = 0
        self._vorlaufzeit: int = 60
        self._nachlaufzeit: int = 5

    @property
    def simzeit(self) -> int:
        return self._simzeit

    @simzeit.setter
    def simzeit(self, minuten: int):
        self._simzeit = minuten

    @property
    def vorlaufzeit(self) -> int:
        return self._vorlaufzeit

    @vorlaufzeit.setter
    def vorlaufzeit(self, minuten: int):
        self._vorlaufzeit = minuten

    @property
    def nachlaufzeit(self) -> int:
        return self._nachlaufzeit

    @nachlaufzeit.setter
    def nachlaufzeit(self, minuten: int):
        self._nachlaufzeit = minuten

    def filterAcceptsRow(self, source_row, source_parent):
        if self.simzeit <= 0:
            return True

        rangiertabelle_modell: RangiertabelleModell | None = None
        while rangiertabelle_modell is None:
            source = self.sourceModel()
            if isinstance(source, RangiertabelleModell):
                rangiertabelle_modell = source
                break

        try:
            fid = rangiertabelle_modell.rangierziele[source_row]
            rd = rangiertabelle_modell.rangierplan.rangierliste[fid]
        except (IndexError, KeyError):
            return False

        status = rd.zug_status.status
        if status in {"unbekannt"}:
            return False
        elif status in {"unsichtbar"}:
            if self._vorlaufzeit <= 0:
                return True

            if rd.t_an > self.simzeit + self._vorlaufzeit:
                return False
        elif status in {"bereit", "erledigt"}:
            if self._nachlaufzeit <= 0 or rd.t_erledigt == 0:
                return True
            if self.simzeit - rd.t_erledigt > self._nachlaufzeit:
                return False

        return True


class RangierplanWindow(QWidget):
    """
    Rangierplanwidget

    """

    def __init__(self, zentrale, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.zentrale = zentrale
        self.zentrale.plan_update.register(self.plan_update)
        self.zentrale.betrieb_update.register(self.plan_update)
        self.zentrale.plugin_ereignis.register(self.plugin_ereignis)

        self.ui = Ui_RangierplanWidget()
        self.ui.setupUi(self)

        self.setWindowTitle("Rangierplan")

        self.rangiertabelle_modell = RangiertabelleModell(
            zentrale.anlage, zentrale.betrieb
        )

        self.rangiertabelle_sort_filter = RangiertabelleFilterProxy(self)
        self.rangiertabelle_sort_filter.setSourceModel(self.rangiertabelle_modell)
        self.rangiertabelle_sort_filter.setSortRole(Qt.ItemDataRole.UserRole)
        self.ui.zugliste_view.setModel(self.rangiertabelle_sort_filter)
        self.ui.zugliste_view.selectionModel().selectionChanged.connect(
            self.zugliste_selection_changed
        )
        self.ui.zugliste_view.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.ui.zugliste_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ui.zugliste_view.sortByColumn(
            self.rangiertabelle_modell._columns.index("An"),
            QtCore.Qt.SortOrder.AscendingOrder,
        )
        self.ui.zugliste_view.setSortingEnabled(True)
        self.toggle_lok_status_shortcut = QShortcut(QKeySequence("L"), self)
        self.toggle_lok_status_shortcut.activated.connect(self.toggle_lok_status)
        self.toggle_ersatz_status_shortcut = QShortcut(QKeySequence("E"), self)
        self.toggle_ersatz_status_shortcut.activated.connect(self.toggle_ersatz_status)

        self.ui.vorlaufzeit_spin.setValue(self.rangiertabelle_sort_filter.vorlaufzeit)
        self.ui.nachlaufzeit_spin.setValue(self.rangiertabelle_sort_filter.nachlaufzeit)
        self.ui.vorlaufzeit_spin.valueChanged.connect(self.vorlaufzeit_changed)
        self.ui.nachlaufzeit_spin.valueChanged.connect(self.nachlaufzeit_changed)

        self.ui.suche_zug_edit.textEdited.connect(self.suche_zug_changed)
        self.ui.suche_loeschen_button.clicked.connect(self.suche_loeschen_clicked)

        self.fahrplan_modell = FahrplanModell(zentrale.anlage, zentrale.betrieb)
        self.fahrplan_modell._columns = ["An", "VAn", "Gleis", "Flags"]
        self.ui.fahrplan_view.setModel(self.fahrplan_modell)
        self.ui.fahrplan_view.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.ui.fahrplan_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ui.fahrplan_view.verticalHeader().setVisible(False)

        self.ui.splitter.setSizes([800, 200])

    def closeEvent(self, event, /):
        self.zentrale.plugin_ereignis.unregister(self)
        self.zentrale.plan_update.unregister(self)
        self.zentrale.betrieb_update.unregister(self)
        super().closeEvent(event)

    def plan_update(self, *args, **kwargs) -> None:
        self.rangiertabelle_sort_filter.simzeit = self.zentrale.simzeit_minuten
        self.rangiertabelle_modell.update()
        self.fahrplan_modell.update()

        self.ui.zugliste_view.resizeColumnsToContents()
        self.ui.zugliste_view.resizeRowsToContents()

    def plugin_ereignis(self, *args, **kwargs) -> None:
        self.rangiertabelle_modell.plugin_ereignis(kwargs["ereignis"])

    @Slot()
    def vorlaufzeit_changed(self):
        try:
            self.rangiertabelle_sort_filter.vorlaufzeit = (
                self.ui.vorlaufzeit_spin.value()
            )
        except ValueError:
            pass

    @Slot()
    def nachlaufzeit_changed(self):
        try:
            self.rangiertabelle_sort_filter.nachlaufzeit = (
                self.ui.nachlaufzeit_spin.value()
            )
        except ValueError:
            pass

    @Slot()
    def suche_zug_changed(self):
        text = self.ui.suche_zug_edit.text()
        if not text:
            return

        column = self.rangiertabelle_modell._columns.index("Zug")
        start = self.rangiertabelle_sort_filter.index(0, column)
        matches = self.rangiertabelle_sort_filter.match(
            start, Qt.ItemDataRole.DisplayRole, text, 1, Qt.MatchFlag.MatchContains
        )

        for index in matches:
            if index.column() == column:
                self.ui.zugliste_view.selectionModel().clear()
                self.ui.zugliste_view.selectionModel().select(
                    index,
                    QItemSelectionModel.SelectionFlag.Select
                    | QItemSelectionModel.SelectionFlag.Rows,
                )
                break
        else:
            self.ui.zugliste_view.selectionModel().clear()

    @Slot()
    def suche_loeschen_clicked(self):
        self.ui.suche_zug_edit.clear()

    def selected_rangiervorgang(self) -> Rangiervorgang | None:
        """
        Ausgewählten Rangiervorgang ermitteln.

        Returns:
            Das Rangiervorgang-Objekt oder None.
        """

        try:
            index = self.ui.zugliste_view.selectedIndexes()[0]
            index = self.rangiertabelle_sort_filter.mapToSource(index)
            row = index.row()
            fid = self.rangiertabelle_modell.rangierziele[row]
            rd = self.rangiertabelle_modell.rangierplan.rangierliste[fid]
        except (IndexError, KeyError):
            return None

        return rd

    @Slot(QItemSelection, QItemSelection)
    def zugliste_selection_changed(self, selected, deselected):
        """
        Fahrplan eines angewählten Zuges darstellen.

        Args:
            selected: Nicht verwendet (die Auswahl wird aus dem Widget ausgelesen).
            deselected: Nicht verwendet.
        """

        if rd := self.selected_rangiervorgang():
            if rd.zid is not None:
                self.fahrplan_modell.set_zug(rd.zid)
            self.ui.fahrplan_label.setText(rd.name)
            self.ui.fahrplan_view.resizeColumnsToContents()
            self.ui.fahrplan_view.resizeRowsToContents()

    @Slot()
    def toggle_lok_status(self):
        if rd := self.selected_rangiervorgang():
            if rd.lok_zid:
                rd.lok_status.toggle_status()
                if rd.fid is not None:
                    self.rangiertabelle_modell.emit_changes(
                        ziele=[rd.fid], spalten=["L Status"]
                    )

    @Slot()
    def toggle_ersatz_status(self):
        if rd := self.selected_rangiervorgang():
            if rd.ersatzlok_zid:
                rd.ersatzlok_status.toggle_status()
                if rd.fid is not None:
                    self.rangiertabelle_modell.emit_changes(
                        ziele=[rd.fid], spalten=["E Status"]
                    )
