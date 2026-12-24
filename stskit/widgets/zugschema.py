"""
Qt-Modelle zum Bearbeiten und Auswählen eines Zugschemas

Das Zugschema ordnet den Zügen eine Kategorie und eine Farbe zu.
Es ist mittels Konfigurationsdateien einstellbar.
"""

from __future__ import annotations
import logging
from typing import Any

from PySide6 import QtCore, QtGui

from stskit.model.zugschema import Zugschema


logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


class ZugschemaAuswahlModell(QtCore.QAbstractTableModel):
    """Tabellenmodell zur Auswahl von Zugkategorien.

    Diese Klasse enthält die Logik, um dem Benutzer die Auswahl von
    Zugkategorien in einem `QTableView` zu ermöglichen. Dazu muss eine
    Instanz erzeugt und dem betreffenden `QTableView` zugewiesen werden.
    Die Auswahl wird über das Property `auswahl` eingelesen und gesetzt.

    Wenn sich das zugrunde liegende Zugschema ändert, muss danach
    :meth:`update` aufgerufen werden.

    Die privaten Attribute dürfen von aussen nicht verändert werden!
    """

    def __init__(self, *args, zugschema: Zugschema, **kwargs) -> None:
        """Initialisiert das Auswahlmodell.

        Args:
            *args: Positionale Argumente für `QAbstractTableModel`.
            zugschema: Zugschema, dessen Kategorien angezeigt werden.
            **kwargs: Keyword-Argumente für `QAbstractTableModel`.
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
    ) -> Any:
        """Gibt Daten für eine Zelle an das View zurück.

        Args:
            index: Zeilen- und Spaltenindex der gewünschten Zelle.
            role: Gewünschtes Datenfeld. Unterstützt werden unter anderem:

                - `UserRole`: Originaldaten (zum Sortieren benötigt).
                - `DisplayRole`: Daten formatiert als `str` oder `int`.
                - `CheckStateRole`: Auswahlstatus der Kategorie.
                - `DecorationRole`
                - `ForegroundRole`: Textfarbe der Kategorie.
                - `TextAlignmentRole`: Textausrichtung.
                - `ToolTipRole`

        Returns:
            Die angeforderten Daten oder `None`.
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
        value: Any,
        /,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> bool:
        """Übernimmt Datenänderungen aus dem View.

        Reagiert nur auf geänderte Auswahl über `CheckStateRole`.

        Args:
            index: Zeilenindex.
            value: Neuer Wert.
            role: Rolle, für die der Wert gesetzt wird.

        Returns:
            `True`, wenn sich das Modell geändert hat, sonst `False`.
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
            Item-Flags. Alle Felder sind `enabled` und `selectable`.
            Die erste Spalte ist zusätzlich `userCheckable`, wenn
            `auswahl_erlauben` gesetzt ist.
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
            role: `DisplayRole` gibt den Titel aus.

        Returns:
            Header-Text oder `None`.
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
            Menge von Kategorieschlüsseln, z.B. `{"X", "F", "N"}`.
        """

        return self._auswahl.copy()

    @auswahl.setter
    def auswahl(self, auswahl: set[str]) -> None:
        """Ändert die aktuelle Auswahl.

        Args:
            auswahl: Menge von Kategorieschlüsseln, z.B. `{"X", "F", "N"}`.
        """

        self.beginResetModel()
        self._auswahl = auswahl
        self.endResetModel()


class ZugschemaBearbeitungModell(QtCore.QAbstractTableModel):
    """Tabellenmodell zur Bearbeitung von Zugkategorien.

    Diese Klasse enthält die Logik, um dem Benutzer die Bearbeitung der
    Gattungs- und Nummernzuordnungen in einem `QTableView` zu ermöglichen.
    Dazu muss eine Instanz erzeugt und dem betreffenden `QTableView`
    zugewiesen werden.

    Wenn sich das zugrunde liegende Zugschema ändert, muss danach
    :meth:`update` aufgerufen werden.

    Die privaten Attribute dürfen von aussen nicht verändert werden!
    """

    def __init__(self, *args, zugschema: Zugschema, **kwargs) -> None:
        """Initialisiert das Bearbeitungsmodell.

        Args:
            *args: Positionale Argumente für `QAbstractTableModel`.
            zugschema: Zugschema, dessen Zuordnungen angezeigt werden.
            **kwargs: Keyword-Argumente für `QAbstractTableModel`.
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

                - `UserRole`: Originaldaten (zum Sortieren benötigt).
                - `DisplayRole`: Daten formatiert als `str` oder `int`.
                - `CheckStateRole`: Auswahlstatus.
                - `DecorationRole`
                - `ForegroundRole`: Textfarbe der Kategorie.
                - `TextAlignmentRole`: Textausrichtung.
                - `ToolTipRole`

        Returns:
            Die angeforderten Daten oder `None`.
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
            role: `DisplayRole` gibt den Titel aus.

        Returns:
            Header-Text oder `None`.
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
