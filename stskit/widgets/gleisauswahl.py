"""
Modell für Gleisauswahl in QTreeView

Das Modul deklariert eine GleisauswahlModell-Klasse,
mit der in einem QTreeView Gleise asugewählt werden können.

Das Modell hat eine Baumstruktur.
Jeder Knoten besteht aus einem GleisauswahlItem.
Jeder Ebene sind Elemente eines bestimmten Typs zugeordnet.
Die Ebenen sind in GleisauswahlItem.TYPEN deklariert.
`root` ist der unsichtbare Wurzelknoten.
Alle Ebenen haben nur eine Spalte.
"""

from __future__ import annotations
from collections.abc import Iterable
import logging
from typing import Any, cast

import networkx as nx

from PySide6 import QtCore
from PySide6.QtCore import QModelIndex, QPersistentModelIndex

from stskit.dispo.anlage import Anlage
from stskit.model.bahnhofgraph import BahnhofElement

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


class GleisauswahlItem:
    """
    Repräsentation eines Gleises bzw. der zugeordneten Betriebselemente.

    Wird intern von GleisauswahlModell verwendet.
    """

    TYPEN: set[BahnhofElement.Typ | str] = {
        "root",
        "Kat",
        BahnhofElement.Typ.ANST,
        BahnhofElement.Typ.AGL,
        BahnhofElement.Typ.BF,
        BahnhofElement.Typ.BFT,
        BahnhofElement.Typ.BS,
        BahnhofElement.Typ.GL,
    }

    def __init__(
        self, modell: GleisauswahlModell, typ: BahnhofElement.Typ | str, name: str
    ):
        super().__init__()
        assert typ in self.TYPEN, f"Unbekannter GleisauswahlItem-Typ {typ}"
        self.modell = modell
        self.typ = typ
        self.name = name
        self._column_count = 1
        self._parent = None
        self._children = []
        self._row = 0
        self._check_state: bool = False

    def columnCount(self) -> int:
        return self._column_count

    def childCount(self) -> int:
        return len(self._children)

    def child(self, row: int) -> GleisauswahlItem | None:
        try:
            return self._children[row]
        except IndexError:
            return None

    def children(self) -> Iterable[GleisauswahlItem]:
        for child in self._children:
            yield child

    def parent(self):
        return self._parent

    def row(self):
        return self._row

    def addChild(self, child: GleisauswahlItem):
        child._parent = self
        child._row = len(self._children)
        self._children.append(child)

    def checkState(self) -> QtCore.Qt.CheckState:
        if len(self._children):
            checked = 0
            unchecked = 0
            undefined = 0
            for item in self._children:
                state = item.checkState()
                if state == QtCore.Qt.CheckState.Checked:
                    checked += 1
                elif state == QtCore.Qt.CheckState.Unchecked:
                    unchecked += 1
                else:
                    undefined += 1

            if checked == len(self._children):
                return QtCore.Qt.CheckState.Checked
            elif unchecked == len(self._children):
                return QtCore.Qt.CheckState.Unchecked
            else:
                return QtCore.Qt.CheckState.PartiallyChecked
        else:
            return (
                QtCore.Qt.CheckState.Checked
                if self._check_state
                else QtCore.Qt.CheckState.Unchecked
            )

    def setCheckState(self, check_state: QtCore.Qt.CheckState):
        if len(self._children) == 0:
            self._check_state = check_state == QtCore.Qt.CheckState.Checked

    def flags(self):
        flags = QtCore.Qt.ItemFlag.ItemIsEnabled

        if self.name:
            flags = (
                flags
                | QtCore.Qt.ItemFlag.ItemIsSelectable
                | QtCore.Qt.ItemFlag.ItemIsUserCheckable
            )
        if self.typ in {BahnhofElement.Typ.GL, BahnhofElement.Typ.AGL}:
            flags = flags | QtCore.Qt.ItemFlag.ItemNeverHasChildren
        else:
            flags = flags | QtCore.Qt.ItemFlag.ItemIsAutoTristate

        return flags

    def data(self, column, role):
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return self.name
            if column == 1:
                return ""

        elif role == QtCore.Qt.ItemDataRole.CheckStateRole:
            if column == 0:
                return self.checkState()

        elif role == QtCore.Qt.ItemDataRole.UserRole:
            if column == 0:
                return BahnhofElement(cast(BahnhofElement.Typ, self.typ), self.name)

        return None

    def setData(self, index: QModelIndex, value: Any, role: int) -> bool:
        column = index.column()
        if role == QtCore.Qt.ItemDataRole.EditRole:
            return False

        elif role == QtCore.Qt.ItemDataRole.CheckStateRole:
            value = QtCore.Qt.CheckState(value)
            if column == 0:
                self.setCheckState(value)
                if len(self._children):
                    for child in self._children:
                        child_index = self.modell.index(child._row, column, index)
                        child.setData(child_index, value, role)
                self.modell.dataChanged.emit(index, index)
                return True

        elif role == QtCore.Qt.ItemDataRole.UserRole:
            if column == 0:
                self.typ = value.typ
                self.name = value.name
                self.modell.dataChanged.emit(index, index)
                return True

        return False


class GleisauswahlModell(QtCore.QAbstractItemModel):
    """
    Modell für Gleisauswahl.

    Um in einem Treeview eine Gleisauswahl anzubieten,
    wird dem Treeview eine Instanz dieser Klasse zugeordnet.

    Die Daten werden über die Methoden
    gleise_definieren, set_auswahl und get_auswahl ein- und ausgelesen.
    """

    def __init__(self, parent: QtCore.QObject | None):
        super(GleisauswahlModell, self).__init__(parent)
        self._root = GleisauswahlItem(self, "root", "")

        self.alle_gleise: set[BahnhofElement] = set()

    def columnCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        return 1

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        if parent is ... or not parent.isValid():
            return self._root.childCount()
        else:
            return parent.internalPointer().childCount()

    def index(self, row: int, column: int, parent=QModelIndex()) -> QModelIndex:
        if not self.hasIndex(row, column, parent):
            return QModelIndex()

        parent_item = self.getItem(parent)
        child_item = parent_item.child(row)

        if child_item:
            return self.createIndex(row, column, child_item)
        else:
            return QModelIndex()

    def hasIndex(self, row, column, parent=QModelIndex()) -> bool:
        if not parent.isValid():
            return 0 <= row < len(self.alle_gleise) and column == 0
        else:
            parent_item = self.getItem(parent)
            return (
                0 <= row < parent_item.childCount()
                and 0 <= column < parent_item.columnCount()
            )

    def getItem(self, index: QModelIndex) -> GleisauswahlItem:
        if index.isValid():
            item = index.internalPointer()
            if item:
                return item
        return self._root

    def parent(
        self, child: QModelIndex | QPersistentModelIndex | None = None, /
    ) -> QModelIndex:  # ty:ignore[invalid-method-override]
        if child is not None and child.isValid():
            p = child.internalPointer().parent()
            if p and p is not self._root:
                return self.createIndex(p.row(), 0, p)
        return QtCore.QModelIndex()

    def addChild(self, node: GleisauswahlItem, _parent: QModelIndex) -> None:
        if not _parent or not _parent.isValid():
            parent = self._root
        else:
            parent = _parent.internalPointer()
        parent.addChild(node)

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if orientation == QtCore.Qt.Orientation.Horizontal:
                if section == 0:
                    return "Gleis"

        return None

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> QtCore.Qt.ItemFlag:
        if not index.isValid():
            return QtCore.Qt.ItemFlag.ItemIsEnabled

        node: GleisauswahlItem = index.internalPointer()
        return node.flags()

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        if not index.isValid():
            return None

        node: GleisauswahlItem = index.internalPointer()
        return node.data(index.column(), role)

    def setData(
        self,
        index: QModelIndex | QPersistentModelIndex,
        value: Any,
        role: int = QtCore.Qt.ItemDataRole.EditRole.value,
    ) -> bool:
        if not index.isValid():
            return False

        node: GleisauswahlItem = index.internalPointer()

        if role == QtCore.Qt.ItemDataRole.CheckStateRole:
            value = QtCore.Qt.CheckState(value)
            node.setData(index, value, role)

            parent_index = index
            while True:
                parent_index = self.parent(parent_index)
                if parent_index.isValid():
                    self.dataChanged.emit(parent_index, parent_index)
                else:
                    break

            return True

        return False

    def gleise_definieren(
        self, anlage: Anlage, bahnsteige=True, anschluesse=False
    ) -> None:
        """
        Gleisliste aus Anlagendefinition übernehmen.

        Bahnsteiggleise und Anschlüsse können gefiltert werden.

        Args:
            anlage: Anlagendefinition
            bahnsteige: Bahnsteige inkludieren?
            anschluesse: Einfahrten inkludieren?

        Returns:
            Kein
        """

        self.beginResetModel()

        self._root = GleisauswahlItem(self, "root", "")

        self.alle_gleise = set()

        items: dict[tuple[str, str], GleisauswahlItem] = {}

        if anschluesse:
            alle_agl = (
                node
                for node in anlage.bahnhofgraph.nodes
                if node.typ is BahnhofElement.Typ.AGL
            )
            self.alle_gleise.update(alle_agl)

            anschluesse_item = GleisauswahlItem(self, "Kat", "Anschlüsse")
            self._root.addChild(anschluesse_item)

            for anst in anlage.bahnhofgraph.anschlussstellen():
                anst_item = GleisauswahlItem(self, BahnhofElement.Typ.ANST, anst)
                anschluesse_item.addChild(anst_item)
                for agl in sorted(anlage.bahnhofgraph.anschlussgleise(anst)):
                    agl_item = GleisauswahlItem(self, BahnhofElement.Typ.AGL, agl)
                    anst_item.addChild(agl_item)

        if bahnsteige:
            alle_gl = (
                node
                for node in anlage.bahnhofgraph.nodes
                if node.typ is BahnhofElement.Typ.GL
            )
            self.alle_gleise.update(alle_gl)

            bahnsteige_item = GleisauswahlItem(self, "Kat", "Bahnsteige")
            self._root.addChild(bahnsteige_item)
            items[(BahnhofElement.Typ.BST, BahnhofElement.Typ.BF)] = bahnsteige_item

            for node1, node2 in nx.dfs_edges(
                anlage.bahnhofgraph,
                source=(BahnhofElement.Typ.BST, BahnhofElement.Typ.BF),
            ):
                assert isinstance(node2, BahnhofElement)
                item = GleisauswahlItem(self, node2.typ, node2.name)
                items[node2] = item
                items[node1].addChild(item)

        self.endResetModel()

    def gleis_items(
        self, parent: GleisauswahlItem | None = None, level: int = 0
    ) -> Iterable[GleisauswahlItem]:
        """
        Zu einem Parent gehörende Gleiselemente auflisten.

        Args:
            parent:
            level:

        Returns:
            Generator
        """

        if parent is None:
            parent = self._root
        for i in range(parent.childCount()):
            item = parent.child(i)
            if item is None:
                continue
            if item.childCount() > 0:
                yield from self.gleis_items(parent=item, level=level + 1)
            else:
                yield item

    def set_auswahl(
        self, gleise: Iterable[BahnhofElement] | Iterable[BahnhofElement]
    ) -> None:
        """
        Auswahlstatus aller Gleise auf einmal setzen.

        Args:
            gleise: Set von Gleisnamen. Nicht gelistete Gleise werden abgewählt.

        Returns:
            Kein
        """

        gleise = set(gleise)
        for item in self.gleis_items():
            state = (
                QtCore.Qt.CheckState.Checked
                if BahnhofElement(cast(BahnhofElement.Typ, item.typ), item.name)
                in gleise
                else QtCore.Qt.CheckState.Unchecked
            )
            item.setCheckState(state)

        self.dataChanged.emit(
            self.index(0, 0, QModelIndex()),
            self.index(
                self._root.columnCount() - 1, self._root.childCount() - 1, QModelIndex()
            ),
        )

    def get_auswahl(self) -> set[BahnhofElement]:
        """
        Auswahlstatus aller Gleise auf einmal auslesen.

        Returns:
            Set von Gleisnamen
        """

        gleise = set()
        for item in self.gleis_items():
            element = BahnhofElement(cast(BahnhofElement.Typ, item.typ), item.name)
            state = item.checkState()
            if element in self.alle_gleise and state == QtCore.Qt.CheckState.Checked:
                gleise.add(element)

        return gleise
