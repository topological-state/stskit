"""
Zugschema und Zugbeschriftung

Das Zugschema ordnet den Zügen eine Kategorie und eine Farbe zu.
Es ist mittels Konfigurationsdateien einstellbar.

Die Zugbeschriftung definiert, wie Züge in den Grafiken beschriftet werden.

Das Modul enthält neben den Datenklassen auch Modelle für Qt-Widgets.
"""

from __future__ import annotations

import json
import logging
import os
from typing import TYPE_CHECKING
from pathlib import Path
from typing import Any

import matplotlib as mpl
from PySide6 import QtCore, QtGui

from stskit.model.bahnhofgraph import BahnhofElement
from stskit.model.ereignisgraph import EreignisGraphNode
from stskit.model.zielgraph import ZielGraphNode
from stskit.model.zuggraph import ZugGraphNode
from stskit.plugin.stsobj import ZugDetails

if TYPE_CHECKING:
    from stskit.dispo.anlage import Anlage

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())

# Uebersetzung von Regionen in Schema-Regionen (Regionen, die das gleiche Schema verwenden).
# Das erste Wort des Regionsnamens ist ausschlaggebend.
REGIONEN_SCHEMA = {
    "Belgien": "Benelux",
    "Bern": "Schweiz",
    "Danmark": "Schweden",
    "Grand": "Frankreich",
    "Großbritannien": "Grossbritannien",
    "Hauts-de-France": "Frankreich",
    "Île-de-France": "Frankreich",
    "Italien": "Italien",
    "Lombardia": "Italien",
    "Luxemburg": "Benelux",
    "Merxferri": "Deutschland",
    "Niederlande": "Benelux",
    "Normandie": "Frankreich",
    "Ostschweiz": "Schweiz",
    "Polen": "Polen",
    "Sverige": "Schweden",
    "Tessin": "Schweiz",
    "Triveneto": "Italien",
    "Tschechien": "Tschechien",
    "Westschweiz": "Schweiz",
    "Zentralschweiz": "Schweiz",
    "Zürich": "Schweiz",
}


class Zugschema:
    """Zugkategorien und Farbschema.

    Das Zugschema legt die Zuordnung von Zügen zu Kategorien sowie die
    Zuordnung von Kategorien zu Farben fest. Beide Zuordnungsschritte sind
    konfigurierbar. Die Zuordnung von Zügen zu einer bestimmten Kategorie
    basiert auf Gattung und Nummer.

    Als Zugkategorien sollten nur die unter ``DEFAULT_KATEGORIEN``
    vordefinierten verwendet werden, da diesen eine spezielle Bedeutung
    zukommt (z. B. ob ein Zug in der Anschlussmatrix vorkommt).

    Alle von matplotlib erkannten Farben sowie RGB-Werte im Format
    ``#RRGGBB`` können verwendet werden. Eine Liste von Farben gibt es unter
    https://matplotlib.org/stable/gallery/color/named_colors.html.
    
    Attributes:
        name:
            Name des Zugschemas, wie er im Namen der Konfigurationsdatei vorkommt
        titel:
            Benutzerfreundlicher Name des Zugschemas.
            Der Titel des Zugschemas wird in der Konfigurationsdatei deklariert.
        pfad:
            Pfad der Konfigurationsdatei
        gattungen:
            Zuordnung von Gattungsnamen zu Zugkategorien
        nummern:
            Zuordnung von Zugnummerbereichen zu Zugkategorien
        kategorien:
            Zugkategorien: Kategorienkürzel -> Beschreibung
        farben:
            Farbschema: Kategorienkürzel -> Matplotlib-Farben
        farbwert:
            Farbschema: Kategorienkürzel -> Index in Farbtabelle
        farbtabelle:
            Farbschema in Matplotlib-Colormap: kategorienindex -> Farbe
    """

    DEFAULT_KATEGORIEN = {
        "X": ["Hochgeschwindigkeitszug", "tab:red"],
        "F": ["Fernverkehr", "tab:orange"],
        "N": ["Nahverkehr", "tab:olive"],
        "S": ["S-Bahn", "tab:brown"],
        "G": ["Güterzug", "tab:blue"],
        "E": ["Schneller Güterzug", "tab:cyan"],
        "K": ["Kombiverkehr", "tab:purple"],
        "D": ["Dienstzug", "tab:green"],
        "O": ["Sonderzug", "tab:pink"],
        "R": ["Übriger Verkehr", "tab:gray"],
    }

    # Verfügbare zugschema-dateien. key = schema-name, value = dateipfad
    schemadateien: dict[str, os.PathLike] = {}
    # titel = Benutzerfreundlicher Name des Zugschemas
    schematitel: dict[str, str] = {}

    def __init__(self) -> None:
        """Initialisiert ein leeres Zugschema mit den Standardkategorien."""
        self.name: str = ""
        self.titel: str = ""
        self.pfad: Path | None = None
        self.gattungen: dict[str, str] = {}
        self.nummern: dict[tuple[int, int], str] = {}
        self.kategorien: dict[str, str] = {}
        self.farben: dict[str, str] = {}
        self.farbwert: dict[str, float] = {}
        self.farbtabelle: mpl.colors.Colormap | None = None

        d = {"kategorien": self.DEFAULT_KATEGORIEN}
        self.set_config(d)

    def reset(self) -> None:
        """Setzt die Schemadaten auf die Ausgangswerte zurück.

        Die Kategorien werden auf ``DEFAULT_KATEGORIEN`` zurückgesetzt;
        alle anderen Attribute werden geleert.
        """

        self.name = ""
        self.titel = ""
        self.pfad = None
        self.gattungen = {"Ersatzlok": "R", "Lok": "R"}
        self.nummern = {}

        d = {"kategorien": self.DEFAULT_KATEGORIEN}
        self.set_config(d)

    def _update_farbtabelle(self) -> None:
        """Erzeugt die interne Farbtabelle aus self.farben neu."""
        n = len(self.farben) - 1
        self.farbwert = {kat: idx / n for idx, kat in enumerate(self.farben.keys())}
        farben = [farbe for farbe in self.farben.values()]
        self.farbtabelle = mpl.colors.ListedColormap(farben)

    def set_config(self, config: dict) -> None:
        """Übernimmt das Zugschema aus einem Konfigurations-Dictionary.

        Diese Methode setzt alle Objektattribute ausser ``self.name`` und
        ``self.pfad``. Attribute, die im Dictionary fehlen, werden nicht
        verändert.

        Args:
            config: Dictionary mit den Schemadaten.
        """

        try:
            self.titel = config["titel"]
        except KeyError:
            try:
                # hatte früher einen anderen namen
                self.titel = config["name"]
            except KeyError:
                pass

        try:
            for kat, schema in config["kategorien"].items():
                try:
                    self.kategorien[kat] = schema[0]
                    self.farben[kat] = schema[1]
                except IndexError:
                    pass
        except KeyError:
            pass

        try:
            for gattung in config["gattungen"]:
                try:
                    if gattung[0]:
                        self.gattungen[gattung[0]] = gattung[3]
                    elif gattung[2] > gattung[1] > 0:
                        self.nummern[(gattung[1], gattung[2])] = gattung[3]
                except (IndexError, TypeError):
                    pass
        except KeyError:
            pass

        self._update_farbtabelle()

    def get_config(self) -> dict:
        """Liest die Konfiguration als Dictionary aus.

        Der Dictionary kann direkt in eine JSON-Konfigurationsdatei geschrieben
        werden.

        Returns:
            Dictionary mit den Schemadaten.
        """

        kategorien = {
            kat: [self.kategorien[kat], self.farben[kat]]
            for kat in self.kategorien.keys()
        }
        gattungsnamen = [[name, 0, 0, kat] for name, kat in self.gattungen.items()]
        gattungsnummern = [
            ["", nummern[0], nummern[1], kat] for nummern, kat in self.nummern.items()
        ]
        config = {
            "_version": 1,
            "titel": self.titel,
            "kategorien": kategorien,
            "gattungen": gattungsnamen + gattungsnummern,
        }

        return config

    def load_config(self, name: str, region: str = "") -> None:
        """Lädt das Zugschema aus einer Konfigurationsdatei.

        Das Dictionary ``self.schemadateien`` muss vorher mittels
        :meth:`find_schemas` befüllt worden sein. Die Methode wählt das Schema
        in der folgenden Reihenfolge aus:

        1. ``name`` (kommt i.d.R. aus der Stellwerkskonfiguration),
        2. ``REGIONEN_SCHEMA`` der Region (nicht alle Regionen sind dort
           erfasst),
        3. ``"deutschland"`` als Default.

        Wenn der Name nicht aufgelöst werden kann, wird das alphabetisch erste
        erfasste Schema geladen. Wenn kein Schema erfasst ist, bleibt das
        Schema leer und eine Fehlermeldung wird in die Log-Datei geschrieben.

        Args:
            name: Name des Zugschemas. Der Name bestimmt die
                Konfigurationsdatei in ``self.schemadateien``.
            region: Name der Stellwerksregion aus der Anlageninfo. Optional.
        """

        self.reset()

        if name:
            name = name.lower()
        else:
            try:
                name = REGIONEN_SCHEMA[region.split(maxsplit=1)[0]].lower()
            except (IndexError, KeyError):
                name = "deutschland"

        try:
            p = self.schemadateien[name]
        except KeyError:
            try:
                name = sorted(self.schemadateien.keys())[0]
                p = self.schemadateien[name]
            except IndexError:
                logger.error("Kein Zugschema definiert")
                return

        try:
            with open(p, encoding="utf-8") as fp:
                d = json.load(fp)
            self.set_config(d)
            self.name = name
            self.pfad = Path(p)
        except OSError:
            logger.error(f"Fehler beim Laden des Zugschemas {name} von {p}")

    @classmethod
    def find_schemas(cls, path: os.PathLike) -> None:
        """Sucht Zugschemadateien und nimmt sie in die Klassenliste auf.

        Sucht Dateien im Format ``zugschema.*.json`` im angegebenen Verzeichnis
        und speichert ihre Pfade in ``cls.schemadateien``. Die Methode kann
        mehrmals aufgerufen werden (z.B. für Vorgabe- und
        Benutzerkonfiguration). Bereits vorhandene Pfade gleichen Namens werden
        überschrieben.

        Args:
            path: Verzeichnispfad, in dem nach Schemadateien gesucht wird.
        """

        p = Path(path)
        for fp in p.glob("zugschema.*.json"):
            try:
                name = fp.name.split(".")[1]
            except IndexError:
                continue

            try:
                with open(fp, encoding="utf-8") as f:
                    d = json.load(f)
                    try:
                        titel = d["titel"]
                    except KeyError:
                        try:
                            titel = d["name"]
                        except KeyError:
                            titel = name
            except OSError:
                continue

            cls.schemadateien[name] = fp
            cls.schematitel[name] = titel

    def kategorie(self, zug: ZugDetails | ZugGraphNode) -> str:
        """Ermittelt die Kategorie eines Zuges.

        Args:
            zug: ZugDetails oder davon abgeleitetes Objekt.

        Returns:
            Kategorienkürzel, z.B. ``"F"``.
        """

        try:
            gattung: str = zug.gattung or ""
            return self.gattungen[gattung]
        except (KeyError, TypeError):
            pass

        nummer = zug.nummer
        for t, f in self.nummern.items():
            if t[0] <= nummer < t[1]:
                return f
        else:
            return "R"

    def zugfarbe(self, zug: ZugDetails | ZugGraphNode) -> str:
        """Gibt den Matplotlib-Farbcode eines Zuges zurück.

        Args:
            zug: ZugDetails oder davon abgeleitetes Objekt.

        Returns:
            Matplotlib-Farbstring, z.B. ``"tab:orange"``.
        """

        kat = self.kategorie(zug)
        return self.farben[kat]

    def zugfarbe_rgb(self, zug: ZugDetails | ZugGraphNode) -> tuple[int, int, int]:
        """Gibt den RGB-Farbcode eines Zuges zurück.

        Args:
            zug: ZugDetails oder davon abgeleitetes Objekt.

        Returns:
            Tuple ``(r, g, b)``. ``r``, ``g`` und ``b`` sind Integer im Bereich
            0-255.
        """

        farbe = self.zugfarbe(zug)
        frgb = mpl.colors.to_rgb(farbe)
        rgb = [round(255 * v) for v in frgb]
        return tuple(rgb)

    def zug_farbwert(self, zug: ZugDetails | ZugGraphNode) -> float:
        """Gibt den Farbwert eines Zuges zurück.

        Args:
            zug: ZugDetails oder davon abgeleitetes Objekt.

        Returns:
            Farbwert im Bereich [0, 1].
        """
        kat = self.kategorie(zug)
        return self.farbwert[kat]

    def kategorie_farbwert(self, kat: str) -> float:
        """Gibt den Farbwert einer Zugkategorie zurück.

        Args:
            kat: Kategorienkürzel, z.B. ``"F"``.

        Returns:
            Farbwert im Bereich [0, 1].
        """
        return self.farbwert[kat]

    def kategorie_farbe(self, kat: str) -> str:
        """Gibt den Matplotlib-Farbcode einer Zugkategorie zurück.

        Äquivalent zu ``self.farben[kat]``.

        Args:
            kat: Kategorienkürzel, z.B. ``"F"``.

        Returns:
            Matplotlib-Farbstring, z.B. ``"tab:orange"``.
        """

        return self.farben[kat]

    def kategorie_rgb(self, kat: str) -> tuple[int, int, int]:
        """Gibt den RGB-Farbcode einer Zugkategorie zurück.

        Kann mit ``QtGui.QColor(*rgb)`` in einen Qt-Farbcode umgewandelt
        werden.

        Args:
            kat: Kategorienkürzel, z.B. ``"F"``.

        Returns:
            Tuple ``(r, g, b)``. ``r``, ``g`` und ``b`` sind Integer im Bereich
            0-255.
        """

        farbe = self.farben[kat]
        frgb = mpl.colors.to_rgb(farbe)
        rgb = [round(255 * v) for v in frgb]
        return tuple(rgb)


# todo : move the Qt classes to a separate module
class ZugschemaAuswahlModell(QtCore.QAbstractTableModel):
    """Tabellenmodell zur Auswahl von Zugkategorien.

    Diese Klasse enthält die Logik, um dem Benutzer die Auswahl von
    Zugkategorien in einem ``QTableView`` zu ermöglichen. Dazu muss eine
    Instanz erzeugt und dem betreffenden ``QTableView`` zugewiesen werden.
    Die Auswahl wird über das Property ``auswahl`` eingelesen und gesetzt.

    Wenn sich das zugrunde liegende Zugschema ändert, muss danach
    :meth:`update` aufgerufen werden.

    Die privaten Attribute dürfen von aussen nicht verändert werden!
    """

    def __init__(self, *args, zugschema: Zugschema, **kwargs) -> None:
        """Initialisiert das Auswahlmodell.

        Args:
            *args: Positionale Argumente für ``QAbstractTableModel``.
            zugschema: Zugschema, dessen Kategorien angezeigt werden.
            **kwargs: Keyword-Argumente für ``QAbstractTableModel``.
        """
        super().__init__(*args, **kwargs)
        self._zugschema = zugschema
        self.auswahl_erlauben = True
        self._kategorien: list[str] = []
        self._titel: dict[str, str] = {}
        self._farben: dict[str, QtGui.QColor] = {}
        self._spalten: list[str] = []
        try:
            self._auswahl = set(zugschema.kategorien.keys())
        except AttributeError:
            self._auswahl = set()
        self.update()

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        /,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> typing.Any:
        """Gibt Daten für eine Zelle an das View zurück.

        Args:
            index: Zeilen- und Spaltenindex der gewünschten Zelle.
            role: Gewünschtes Datenfeld. Unterstützt werden unter anderem:

                - ``UserRole``: Originaldaten (zum Sortieren benötigt).
                - ``DisplayRole``: Daten formatiert als ``str`` oder ``int``.
                - ``CheckStateRole``: Auswahlstatus der Kategorie.
                - ``DecorationRole``
                - ``ForegroundRole``: Textfarbe der Kategorie.
                - ``TextAlignmentRole``: Textausrichtung.
                - ``ToolTipRole``

        Returns:
            Die angeforderten Daten oder ``None``.
        """

        if not index.isValid():
            return None

        try:
            col = index.column()
            if self.auswahl_erlauben:
                col -= 1
            row = index.row()
            kat = self._kategorien[row]
        except (IndexError, KeyError):
            return None

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return kat
            elif col == 1:
                return self._titel[kat]

        elif role == QtCore.Qt.ItemDataRole.CheckStateRole:
            if self.auswahl_erlauben and col == -1:
                if kat in self._auswahl:
                    return QtCore.Qt.CheckState.Checked
                else:
                    return QtCore.Qt.CheckState.Unchecked

        elif role == QtCore.Qt.ItemDataRole.ForegroundRole:
            return self._farben[kat]

        elif role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            if col < 1:
                return (
                    QtCore.Qt.AlignmentFlag.AlignHCenter
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                )
            else:
                return QtCore.Qt.AlignmentFlag.AlignVCenter

        return None

    def setData(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        value: typing.Any,
        /,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> bool:
        """Übernimmt Datenänderungen aus dem View.

        Reagiert nur auf geänderte Auswahl über ``CheckStateRole``.

        Args:
            index: Zeilenindex.
            value: Neuer Wert.
            role: Rolle, für die der Wert gesetzt wird.

        Returns:
            ``True``, wenn sich das Modell geändert hat, sonst ``False``.
        """

        if not index.isValid():
            return False

        try:
            col = index.column()
            if self.auswahl_erlauben:
                col -= 1
            row = index.row()
            kat = self._kategorien[row]
        except (IndexError, KeyError):
            return False

        if role == QtCore.Qt.ItemDataRole.CheckStateRole:
            value = QtCore.Qt.CheckState(value)
            if self.auswahl_erlauben and col == -1:
                if value == QtCore.Qt.CheckState.Checked:
                    self._auswahl.add(kat)
                else:
                    self._auswahl.discard(kat)
                return True

        return False

    def flags(
        self, index: QtCore.QModelIndex | QtCore.QPersistentModelIndex, /
    ) -> QtCore.Qt.ItemFlag:
        """Gibt die Item-Flags für eine Zelle zurück.

        Args:
            index: Zeilenindex.

        Returns:
            Item-Flags. Alle Felder sind ``enabled`` und ``selectable``.
            Die erste Spalte ist zusätzlich ``userCheckable``, wenn
            ``auswahl_erlauben`` gesetzt ist.
        """

        if not index.isValid():
            return QtCore.Qt.ItemFlag.NoItemFlags

        try:
            col = index.column()
            if self.auswahl_erlauben:
                col -= 1
            row = index.row()
            kat = self._kategorien[row]
        except (IndexError, KeyError):
            return QtCore.Qt.ItemFlag.NoItemFlags

        if col == -1:
            return (
                QtCore.Qt.ItemFlag.ItemIsEnabled
                | QtCore.Qt.ItemFlag.ItemIsSelectable
                | QtCore.Qt.ItemFlag.ItemIsUserCheckable
            )
        elif col == 0:
            return (
                QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable
            )
        elif col == 1:
            return (
                QtCore.Qt.ItemFlag.ItemIsEnabled | QtCore.Qt.ItemFlag.ItemIsSelectable
            )

        return QtCore.Qt.ItemFlag.NoItemFlags

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """Gibt den Text der Kopfzeile oder -spalte zurück.

        Args:
            section: Element-Index.
            orientation: Zeile oder Spalte.
            role: ``DisplayRole`` gibt den Titel aus.

        Returns:
            Header-Text oder ``None``.
        """

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if orientation == QtCore.Qt.Orientation.Horizontal:
                return self._spalten[section]
            elif orientation == QtCore.Qt.Orientation.Vertical:
                return None

    def columnCount(
        self,
        /,
        parent: QtCore.QModelIndex
        | QtCore.QPersistentModelIndex = QtCore.QModelIndex(),
    ) -> int:
        """Gibt die Spaltenanzahl zurück.

        Args:
            parent: Nicht verwendet.

        Returns:
            Anzahl Spalten.
        """

        return len(self._spalten)

    def rowCount(
        self,
        /,
        parent: QtCore.QModelIndex
        | QtCore.QPersistentModelIndex = QtCore.QModelIndex(),
    ) -> int:
        """Gibt die Zeilenanzahl zurück.

        Args:
            parent: Nicht verwendet.

        Returns:
            Anzahl wählbarer Kategorien.
        """

        return len(self._kategorien)

    def update(self) -> None:
        """Übernimmt das Zugschema und baut Modell und View neu auf.

        Das Zugschema wird aus der Anlage ausgelesen und Modell sowie View
        neu aufgebaut.
        """

        self.beginResetModel()
        self._kategorien = list(self._zugschema.kategorien.keys())
        self._titel = self._zugschema.kategorien.copy()
        self._farben = {
            k: QtGui.QColor(*self._zugschema.kategorie_rgb(k)) for k in self._kategorien
        }
        self._auswahl.intersection_update(self._kategorien)
        self._spalten = ["Kürzel", "Titel"]
        if self.auswahl_erlauben:
            self._spalten.insert(0, "Auswahl")
        self.endResetModel()

    @property
    def auswahl(self) -> set[str]:
        """Aktuelle Auswahl.

        Returns:
            Menge von Kategorieschlüsseln, z.B. ``{"X", "F", "N"}``.
        """

        return self._auswahl.copy()

    @auswahl.setter
    def auswahl(self, auswahl: set[str]) -> None:
        """Ändert die aktuelle Auswahl.

        Args:
            auswahl: Menge von Kategorieschlüsseln, z.B. ``{"X", "F", "N"}``.
        """

        self.beginResetModel()
        self._auswahl = auswahl
        self.endResetModel()


class ZugschemaBearbeitungModell(QtCore.QAbstractTableModel):
    """Tabellenmodell zur Bearbeitung von Zugkategorien.

    Diese Klasse enthält die Logik, um dem Benutzer die Bearbeitung der
    Gattungs- und Nummernzuordnungen in einem ``QTableView`` zu ermöglichen.
    Dazu muss eine Instanz erzeugt und dem betreffenden ``QTableView``
    zugewiesen werden.

    Wenn sich das zugrunde liegende Zugschema ändert, muss danach
    :meth:`update` aufgerufen werden.

    Die privaten Attribute dürfen von aussen nicht verändert werden!
    """

    def __init__(self, *args, zugschema: Zugschema, **kwargs) -> None:
        """Initialisiert das Bearbeitungsmodell.

        Args:
            *args: Positionale Argumente für ``QAbstractTableModel``.
            zugschema: Zugschema, dessen Zuordnungen angezeigt werden.
            **kwargs: Keyword-Argumente für ``QAbstractTableModel``.
        """
        super().__init__(*args, **kwargs)
        self._zugschema = zugschema
        self._tabelle: list[dict[str, Any]] = []
        self._spalten: list[str] = ["Gattung", "Nummern", "Kürzel", "Kategorie"]
        self.update()

    def data(
        self,
        index: QtCore.QModelIndex | QtCore.QPersistentModelIndex,
        /,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """Gibt Daten für eine Zelle an das View zurück.

        Args:
            index: Zeilen- und Spaltenindex der gewünschten Zelle.
            role: Gewünschtes Datenfeld. Unterstützt werden unter anderem:

                - ``UserRole``: Originaldaten (zum Sortieren benötigt).
                - ``DisplayRole``: Daten formatiert als ``str`` oder ``int``.
                - ``CheckStateRole``: Auswahlstatus.
                - ``DecorationRole``
                - ``ForegroundRole``: Textfarbe der Kategorie.
                - ``TextAlignmentRole``: Textausrichtung.
                - ``ToolTipRole``

        Returns:
            Die angeforderten Daten oder ``None``.
        """

        if not index.isValid():
            return None

        try:
            col = index.column()
            spalte = self._spalten[col]
            row = index.row()
            datum = self._tabelle[row]
        except (IndexError, KeyError):
            return None

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            try:
                return datum[spalte]
            except KeyError:
                return None

        elif role == QtCore.Qt.ItemDataRole.ForegroundRole:
            try:
                return datum["Farbe"]
            except KeyError:
                return None

        elif role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            if spalte == "Kategorie":
                return QtCore.Qt.AlignmentFlag.AlignVCenter
            else:
                return (
                    QtCore.Qt.AlignmentFlag.AlignHCenter
                    | QtCore.Qt.AlignmentFlag.AlignVCenter
                )

        return None

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """Gibt den Text der Kopfzeile oder -spalte zurück.

        Args:
            section: Element-Index.
            orientation: Zeile oder Spalte.
            role: ``DisplayRole`` gibt den Titel aus.

        Returns:
            Header-Text oder ``None``.
        """

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if orientation == QtCore.Qt.Orientation.Horizontal:
                return self._spalten[section]
            elif orientation == QtCore.Qt.Orientation.Vertical:
                return None

    def columnCount(
        self,
        /,
        parent: QtCore.QModelIndex
        | QtCore.QPersistentModelIndex = QtCore.QModelIndex(),
    ) -> int:
        """Gibt die Spaltenanzahl zurück.

        Args:
            parent: Nicht verwendet.

        Returns:
            Anzahl Spalten.
        """

        return len(self._spalten)

    def rowCount(
        self,
        /,
        parent: QtCore.QModelIndex
        | QtCore.QPersistentModelIndex = QtCore.QModelIndex(),
    ) -> int:
        """Gibt die Zeilenanzahl zurück.

        Args:
            parent: Nicht verwendet.

        Returns:
            Anzahl der angezeigten Zuordnungen.
        """

        return len(self._tabelle)

    def update(self) -> None:
        """Übernimmt das Zugschema und baut Modell und View neu auf.

        Das Zugschema wird aus der Anlage ausgelesen und Modell sowie View
        neu aufgebaut.
        """

        self.beginResetModel()
        liste_gattungen = [
            {
                "Kürzel": kat,
                "Kategorie": self._zugschema.kategorien[kat],
                "Gattung": gatt,
                "Nummern": "",
                "Farbe": QtGui.QColor(*self._zugschema.kategorie_rgb(kat)),
            }
            for gatt, kat in self._zugschema.gattungen.items()
        ]
        liste_nummern = [
            {
                "Kürzel": kat,
                "Kategorie": self._zugschema.kategorien[kat],
                "Gattung": "",
                "Nummern": f"{num[0]}-{num[1]}",
                "Farbe": QtGui.QColor(*self._zugschema.kategorie_rgb(kat)),
            }
            for num, kat in self._zugschema.nummern.items()
        ]
        self._tabelle = liste_gattungen + liste_nummern
        self.endResetModel()


class ZugFormatter:
    """Formatiert einzelne Elemente einer Zugbeschriftung.

    Die formatierten Elemente werden als Properties bereitgestellt. Sie
    basieren auf den bei der Erstellung übergebenen Graphdaten.

    Die Angabe der Anlage und des Zuges sind zwingend erforderlich. Für die
    Gleisbelegung kann entweder das Ziel oder die Ankunfts- und
    Abfahrtsereignisse angegeben werden. Für den Bildfahrplan und die
    Anschlussmatrix sind die Ankunfts- und/oder Abfahrtsereignisse nötig; das
    Fahrplanziel ist dort optional. Ereignisangaben haben Vorrang vor dem Ziel.
    """

    def __init__(
        self,
        anlage: Anlage,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
        null_zeigen: bool = False,
    ):
        """Initialisiert den Formatter.

        Args:
            anlage: Die Anlage, in der sich der Zug befindet.
            zug: Der zu formatierende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.
            null_zeigen: Wenn ``True``, wird eine Verspätung von 0
                angezeigt.
        """
        super().__init__()
        self._anlage = anlage
        self._zug = zug
        self._ziel = ziel
        self._ankunft = ankunft
        self._abfahrt = abfahrt
        self._null_zeigen = null_zeigen

    @property
    def von(self) -> str:
        """Name des Zuganfangs.

        Dies ist der Name einer Anschlussstelle oder eines Bahnhofs.

        Returns:
            Name der Anfangsanschlussstelle oder des Bahnhofs.
        """

        try:
            zuganfang = self._anlage.zielgraph.zuganfaenge[self._zug.zid]
            anfangsziel = self._anlage.zielgraph.nodes[zuganfang]
            result = self._anlage.bahnhofgraph.find_superior(
                anfangsziel.gleis_bst, {BahnhofElement.Typ.ANST, BahnhofElement.Typ.BF}
            ).name
        except (AttributeError, KeyError):
            result = ""

        return result

    @property
    def nach(self) -> str:
        """Name des Zugendes.

        Dies ist der Name einer Anschlussstelle oder eines Bahnhofs.

        Returns:
            Name der Endanschlussstelle oder des Bahnhofs.
        """

        try:
            zugende = self._anlage.zielgraph.zugenden[self._zug.zid]
            endziel = self._anlage.zielgraph.nodes[zugende]
            result = self._anlage.bahnhofgraph.find_superior(
                endziel.gleis_bst, {BahnhofElement.Typ.ANST, BahnhofElement.Typ.BF}
            ).name
        except (AttributeError, KeyError):
            result = ""

        return result

    @property
    def zug(self) -> str:
        """Zugbeschreibung mit Name, Anfang und Ende.

        Format: ``Name (von - nach)``.

        Returns:
            Formatierter Zugname mit Herkunft und Ziel.
        """

        von = self.von or "?"
        nach = self.nach or "?"
        return f"{self._zug.name} ({von} - {nach})"

    @property
    def name(self) -> str:
        """Zugname (Gattung und Nummer).

        Returns:
            Zugname oder leerer String, wenn nicht verfügbar.
        """

        try:
            return self._zug.name
        except (AttributeError, KeyError):
            return ""

    @property
    def nummer(self) -> str:
        """Zugnummer.

        Returns:
            Zugnummer als String oder leerer String, wenn nicht verfügbar.
        """

        try:
            return str(self._zug.nummer)
        except (AttributeError, KeyError):
            return ""

    @property
    def gleis_an(self) -> str:
        """Name des disponierten Ankunftsgleises.

        Returns:
            Ankunftsgleis oder leerer String, wenn nicht verfügbar.
        """

        try:
            if self._ankunft is not None:
                g = self._ankunft.gleis
            elif self._ziel is not None:
                g = self._ziel.gleis
            else:
                return ""
        except (AttributeError, KeyError):
            return ""

        return g

    @property
    def gleis_ab(self) -> str:
        """Name des disponierten Abfahrtsgleises.

        Returns:
            Abfahrtsgleis oder leerer String, wenn nicht verfügbar.
        """

        try:
            if self._abfahrt is not None:
                g = self._abfahrt.gleis
            elif self._ziel is not None:
                g = self._ziel.gleis
            else:
                return ""
        except (AttributeError, KeyError):
            return ""

        return g

    @property
    def gleis_plan_an(self) -> str:
        """Namen der geplanten und disponierten Ankunftsgleise.

        Format: ``disponiert/geplant`` falls beide Werte verschieden sind.
        Wenn das Gleis nicht geändert wurde, wird nur das Plangleis
        ausgegeben.

        Returns:
            Formatierter Gleisstring.
        """
        return self._gleis_plan(self._ankunft)

    @property
    def gleis_plan_ab(self) -> str:
        """Namen der geplanten und disponierten Abfahrtsgleise.

        Format: ``disponiert/geplant`` falls beide Werte verschieden sind.
        Wenn das Gleis nicht geändert wurde, wird nur das Plangleis
        ausgegeben.

        Returns:
            Formatierter Gleisstring.
        """
        return self._gleis_plan(self._abfahrt)

    def _gleis_plan(self, ereignis: EreignisGraphNode | None,) -> str:
        """Namen der geplanten und disponierten Gleise.

        Gemeinsamer Code von gleis_plan_an und gleis_plan_ab.

        Format: `disponiert/geplant` falls beide Werte verschieden sind.
        Wenn das Gleis nicht geändert wurde, wird nur das Plangleis
        ausgegeben.

        Args:
            ereignis: EreignisGraphNode oder None. Falls None, wird das Ziel verwendet.

        Returns:
            Formatierter Gleisstring. Leer, wenn die Daten nicht vorhanden sind.
        """
        try:
            if ereignis is not None:
                g = ereignis.gleis
                p = ereignis.plan
            elif self._ziel is not None:
                g = self._ziel.gleis
                p = self._ziel.plan
            else:
                return ""
        except (AttributeError, KeyError):
            return ""

        if g == p:
            return g
        else:
            return f"{g}/{p}"

    @property
    def zeit_v_an(self) -> str:
        """Geplante Ankunftszeit und Verspätung.

        Format: ``← HH:MM+V ABH``.
        Die Verspätung erscheint nur, wenn sie ungleich 0 ist oder das
        Attribut ``null_zeigen`` gesetzt ist. Bestehende Abhängigkeiten
        (``abh_an``) werden angefügt.

        Returns:
            Formatierter Ankunftszeitstring.
        """

        zv = f"← {self.zeit_an}{self.v_an}"
        l = [zv]
        abh = self.abh_an
        if abh:
            l.append(abh)
        return " ".join(l)

    @property
    def zeit_v_ab(self) -> str:
        """Geplante Abfahrtszeit und Verspätung.

        Format: ``→ HH:MM+V ABH``.
        Die Verspätung erscheint nur, wenn sie ungleich 0 ist oder das
        Attribut ``null_zeigen`` gesetzt ist. Bestehende Abhängigkeiten
        (``abh_ab``) werden angefügt.

        Returns:
            Formatierter Abfahrtszeitstring.
        """

        zv = f"→ {self.zeit_ab}{self.v_ab}"
        l = [zv]
        abh = self.abh_ab
        if abh:
            l.append(abh)
        return " ".join(l)

    @property
    def zeit_an(self) -> str:
        """Geplante Ankunftszeit.

        Format: ``HH:MM``.

        Returns:
            Ankunftszeit als String oder leerer String, wenn nicht verfügbar.
        """

        if self._ankunft and hasattr(self._ankunft, "t_plan"):
            zeit = self._ankunft.t_plan
        elif self._ziel and hasattr(self._ziel, "p_an"):
            zeit = self._ziel.p_an
        else:
            return ""

        try:
            result = f"{int(zeit) // 60:02}:{int(zeit) % 60:02}"
        except (ValueError, TypeError):
            return ""

        return result

    @property
    def zeit_ab(self) -> str:
        """Geplante Abfahrtszeit.

        Format: ``HH:MM``.

        Returns:
            Abfahrtszeit als String oder leerer String, wenn nicht verfügbar.
        """

        if self._abfahrt and hasattr(self._abfahrt, "t_plan"):
            zeit = self._abfahrt.t_plan
        elif self._ziel and hasattr(self._ziel, "p_ab"):
            zeit = self._ziel.p_ab
        else:
            return ""

        try:
            result = f"{int(zeit) // 60:02}:{int(zeit) % 60:02}"
        except (ValueError, TypeError):
            return ""

        return result

    @property
    def v_an(self) -> str:
        """Ankunftsverspätung inklusive Vorzeichen.

        Format: ``+V``.
        Die Verspätung erscheint nur, wenn sie ungleich 0 ist oder das
        Attribut ``null_zeigen`` gesetzt ist.

        Returns:
            Formatierter Verspätungsstring.
        """

        try:
            if self._ankunft is not None:
                v = self._ankunft.t_eff - self._ankunft.t_plan
            elif self._ziel is not None:
                v = self._ziel.v_an
            else:
                v = 0
        except (AttributeError, KeyError, TypeError):
            return ""

        v += 0.5
        if self._null_zeigen or abs(v) > 0.5:
            result = f"{int(v):+}"
        else:
            result = ""
        return result

    @property
    def v_ab(self) -> str:
        """Abfahrtsverspätung inklusive Vorzeichen.

        Format: ``+V``.
        Die Verspätung erscheint nur, wenn sie ungleich 0 ist oder das
        Attribut ``null_zeigen`` gesetzt ist.

        Returns:
            Formatierter Verspätungsstring.
        """

        try:
            if self._abfahrt is not None:
                v = self._abfahrt.t_eff - self._abfahrt.t_plan
            elif self._ziel is not None:
                v = self._ziel.v_ab
            else:
                v = 0
        except (AttributeError, KeyError, TypeError):
            return ""

        v += 0.5
        if self._null_zeigen or abs(v) > 0.5:
            result = f"{int(v):+}"
        else:
            result = ""
        return result

    @property
    def abh_an(self) -> str:
        """Ankunftsabhängigkeiten (nicht implementiert).

        Returns:
            Leerer String.
        """

        return ""

    @property
    def abh_ab(self) -> str:
        """Abfahrtsabhängigkeiten (nicht implementiert).

        Returns:
            Leerer String.
        """

        return ""


class Zugbeschriftung:
    """Formatiert Zugbeschriftungen für die Anzeigemodule.

    Diese Klasse stellt Formatierungsmethoden für Labels und Infos bereit.
    Jede Methode definiert das Muster der jeweiligen Beschriftung; die
    einzelnen Elemente werden von einem :class:`ZugFormatter` bereitgestellt.

    Beispiele für die erzeugten Formate:

    Slot-Info:
        ``IC 2662 (WI - TG), BG5/BG4, ← 15:03+6, → 15:04+5``

    Slot-Label:
        ``2662 +6``

    Trasse-Info:
        ``IC 2662 (WI - TG), B 2/B 1 → 15:30+3, C 3 ← 15:40+3``

    Trasse kurz:
        ``2662 +6|+5``

    Anschluss-Info:
        ``IC 2662 (WI - TG), C 3 ← 15:20+3, C 3 → 15:30+3``

    Anschluss-Label:
        ``IC 2662 / WI``

    Anschluss-Inset:
        ``C 3, 15:20, +3``
    """

    def __init__(self, anlage: Anlage):
        """Initialisiert den Beschriftungsformatter.

        Args:
            anlage: Die aktuelle Anlage.
        """
        self._anlage = anlage

    def format_slot_label(
        self,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
    ) -> str:
        """Formatiert ein Slot-Label für die Gleisbelegungsgrafik.

        Format: Zugnummer (ggf. mit Richtungspfeil).

        Args:
            zug: Der darzustellende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.

        Returns:
            Formatierter Label-String.
        """

        fmt = ZugFormatter(self._anlage, zug, ziel, ankunft, abfahrt, null_zeigen=False)

        t = ""
        if ziel is not None:
            typ = ziel.get("typ", "?")
            if typ == "E":
                t = "← "
            elif typ == "A":
                t = "→ "

        result = t + fmt.nummer

        return result

    def format_slot_info(
        self,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
    ) -> str:
        """Formatiert die Zuginfo für die Gleisbelegungsgrafik.

        Format: Zug, Ankunft, Abfahrt.

        Args:
            zug: Der darzustellende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.

        Returns:
            Formatierter Info-String.
        """

        fmt = ZugFormatter(self._anlage, zug, ziel, ankunft, abfahrt, null_zeigen=False)
        zug_info = fmt.zug
        ankunft_info = " ".join([fmt.gleis_plan_an, fmt.zeit_v_an])
        abfahrt_info = fmt.zeit_v_ab

        l = [zug_info]
        if ankunft_info:
            l.append(ankunft_info)
        if abfahrt_info:
            l.append(abfahrt_info)

        result = ", ".join(l)
        return result

    def format_trasse_label(
        self,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
    ) -> str:
        """Formatiert das Trassenlabel für den Bildfahrplan.

        Format: Zugnummer und Verspätung.

        Args:
            zug: Der darzustellende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.

        Returns:
            Formatierter Label-String.
        """

        fmt = ZugFormatter(self._anlage, zug, ziel, ankunft, abfahrt, null_zeigen=False)
        l = []
        v_ab = fmt.v_ab
        if v_ab:
            l.append(v_ab)
        v_an = fmt.v_an
        if v_an:
            l.append(v_an)
        if v_ab == v_an:
            v = v_an
        else:
            v = "|".join(l)

        l = [fmt.nummer]
        if v:
            l.append(v)
        result = " ".join(l)

        return result

    def format_trasse_info(
        self,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
    ) -> str:
        """Formatiert die Zuginfo für den Bildfahrplan.

        Format: Zug, Abfahrt, Ankunft.

        Args:
            zug: Der darzustellende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.

        Returns:
            Formatierter Info-String.
        """

        fmt = ZugFormatter(self._anlage, zug, ziel, ankunft, abfahrt, null_zeigen=False)
        zug_info = fmt.zug
        ankunft_info = " ".join([fmt.gleis_plan_an, fmt.zeit_v_an])
        abfahrt_info = " ".join([fmt.gleis_plan_ab, fmt.zeit_v_ab])

        l = [zug_info]
        if abfahrt_info:
            l.append(abfahrt_info)
        if ankunft_info:
            l.append(ankunft_info)

        result = ", ".join(l)
        return result

    def format_anschluss_label(
        self,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
    ) -> str:
        """Formatiert ein Achsenlabel der Anschlussmatrix.

        Format: Zug, von/nach. ``von`` oder ``nach`` wird je nachdem
        verwendet, ob das Ankunfts- oder Abfahrtsereignis angegeben wird.

        Args:
            zug: Der darzustellende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.

        Returns:
            Formatierter Label-String.
        """

        fmt = ZugFormatter(self._anlage, zug, ziel, ankunft, abfahrt)
        zeilen = [fmt.name]
        if ankunft:
            anst = fmt.von
        elif abfahrt:
            anst = fmt.nach
        else:
            anst = ""
        if anst:
            zeilen.append(anst)

        return "\n".join(zeilen)

    def format_anschluss_inset(
        self,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
    ) -> str:
        """Formatiert ein Inset der Anschlussmatrix.

        Format: Gleis (abgekürzt), Zeit, Verspätung.
        Zeit und Verspätung werden ausgeblendet, nachdem das Ereignis
        eingetreten ist.

        Args:
            zug: Der darzustellende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.

        Returns:
            Formatierter Inset-String.
        """

        fmt = ZugFormatter(self._anlage, zug, ziel, ankunft, abfahrt, null_zeigen=False)
        l = []
        g = z = v = ""
        if ankunft:
            g = fmt.gleis_an
            if not ankunft.get("t_mess"):
                z = fmt.zeit_an
                v = fmt.v_an
        elif abfahrt:
            g = fmt.gleis_ab
            if not abfahrt.get("t_mess"):
                z = fmt.zeit_ab
                v = fmt.v_ab

        g = self._anlage.gleisschema.gleisname_kurz(g)[:6]
        l.append(g)
        l.append(z)
        if int(v or "0") > 0:
            l.append(v)
        result = "\n".join(l)

        return result

    def format_anschluss_info(
        self,
        zug: ZugGraphNode,
        ziel: ZielGraphNode | None = None,
        ankunft: EreignisGraphNode | None = None,
        abfahrt: EreignisGraphNode | None = None,
    ) -> str:
        """Formatiert die Zuginfo für die Anschlussmatrix.

        Format: Zug, Ankunft, Abfahrt.

        Args:
            zug: Der darzustellende Zug.
            ziel: Fahrplanziel. Optional.
            ankunft: Ankunftsereignis. Optional.
            abfahrt: Abfahrtsereignis. Optional.

        Returns:
            Formatierter Info-String.
        """

        fmt = ZugFormatter(self._anlage, zug, ziel, ankunft, abfahrt, null_zeigen=False)
        zug_info = fmt.zug
        ankunft_info = " ".join([fmt.gleis_plan_an, fmt.zeit_v_an])
        abfahrt_info = fmt.zeit_v_ab

        l = [zug_info]
        if ankunft_info:
            l.append(ankunft_info)
        if abfahrt:
            l.append(abfahrt_info)

        result = ", ".join(l)
        return result
