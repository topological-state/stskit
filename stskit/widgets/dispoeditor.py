"""
Dispoeditor-Modul

Das dispoeditor-Modul deklariert ein Qt-Tabellenmodell für das Dispositionsjournal.
Dadurch kann das Journal eingesehen (und in einer späteren Version) bearbeitet werden.
"""

import logging
from typing import Any, cast

from PySide6.QtCore import QModelIndex, QAbstractTableModel, Qt, QPersistentModelIndex
from PySide6.QtGui import QColor

from stskit.dispo.anlage import Anlage
from stskit.dispo.betrieb import Betrieb, JournalIDType
from stskit.model.bahnhofgraph import BahnhofElement
from stskit.model.ereignisgraph import EreignisGraphNode, EreignisLabelType
from stskit.model.journal import Journal, JournalEntryGroup, JournalEntry, JournalEntryLike

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


DispoData = dict[str, int | str | BahnhofElement]


class DispoModell(QAbstractTableModel):
    """
    Datenmodell für Dispotabelle

    Listet die einzelnen Dispobefehle in einem benutzerfreundlichen Format.
    """

    def __init__(self, anlage: Anlage, betrieb: Betrieb):
        super().__init__()

        self._anlage = anlage
        self._betrieb = betrieb
        self._column_titles: dict[str, str] = {  #'zid': 'ID',
            "zug": "Zug",
            "gleis": "Gleis",
            "typ": "Befehl",
            #'rzid': 'Gegen-ID',
            "rzug": "Gegenzug",
            "rgleis": "Gegengleis",
            #'details': 'Details',
        }
        self._columns: list[str] = list(self._column_titles.keys())
        self._rows: list[JournalIDType] = []
        self._data: dict[JournalIDType, DispoData] = {}

    def _get_zug_data(self, zid: int) -> DispoData:
        result: DispoData = {}
        try:
            zug = self._anlage.zuggraph.nodes[zid]
            result.update(zid=zid, zug=zug.name)
        except (IndexError, KeyError):
            result.update(zid=zid, zug=f"({zid})")
        return result

    def _get_journal_data(
        self,
        zid: int,
        entry: JournalEntryLike,
    ) -> DispoData:
        result: DispoData = {}

        if isinstance(entry, JournalEntryGroup):
            for _entry in entry.entries:
                result.update(self._get_journal_data(zid, _entry))

        elif isinstance(entry, JournalEntry):
            target_node = cast(EreignisLabelType | None, entry.target_node)
            if (
                target_node is not None
                and target_node.zid == zid
                and entry.target_graph == "ereignisgraph"
            ):
                node_data = cast(
                    EreignisGraphNode, self._betrieb.ereignisgraph.nodes[target_node]
                )
                result["gleis"] = node_data.gleis
                for edge, edge_data in entry.added_edges.items():
                    edge = cast(tuple[EreignisLabelType, EreignisLabelType], edge)
                    if edge[0].zid != zid and edge_data.get("typ") == "A":
                        node_data = cast(
                            EreignisGraphNode,
                            self._betrieb.ereignisgraph.nodes[edge[0]],
                        )
                        zug_data = self._get_zug_data(node_data.zid)
                        result["rzid"] = node_data.zid
                        result["rzug"] = zug_data.get("zug", "")
                        result["rgleis"] = node_data.gleis
                        break

        return result

    def update(self):
        self.beginResetModel()
        self._rows = sorted(
            cast(list[JournalIDType], list(self.dispo_journal().entries.keys()))
        )

        for jid in self._rows:
            entry = self.dispo_journal().entries[jid]
            data: DispoData = {
                "typ": jid.typ,
                "zid": jid.zid,
                "gleis": jid.bst,
                "zug": "",
                "rzug": "",
                "rzid": "",
                "rgleis": "",
                "details": "",
            }
            data.update(self._get_zug_data(jid.zid))
            data.update(self._get_journal_data(jid.zid, entry))
            self._data[jid] = data

        self.endResetModel()

    def get_data(
        self,
        row: int | None = None,
        jid: JournalIDType | None = None,
    ) -> DispoData:
        if row is not None:
            jid = self._rows[row]
        if jid is not None:
            return self._data[jid]
        else:
            return {}

    def dispo_journal(self) -> Journal:
        return self._betrieb.journal

    def columnCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        return len(self._columns)

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        return len(self._rows)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """Daten pro Zelle ausgeben.

        Args:
            index: Enthält Spalte und Zeile der gewünschten Zelle.
            role: Gewünschtes Datenfeld:
                - `UserRole` gibt die Originaldaten aus (zum Sortieren benötigt).
                - `DisplayRole` gibt die Daten formatiert als `str` oder `int` aus.
                - `CheckStateRole` gibt an, ob ein Zug am Gleis steht.
                - `ForegroundRole` färbt die Einträge ein.
                - `TextAlignmentRole` richtet den Text aus.

        Returns:
            Verschiedene Qt-Daten.
        """

        if not index.isValid():
            return None

        try:
            jid = self._rows[index.row()]
            col = self._columns[index.column()]
            _data = self._data[jid]
            _item = _data[col]
        except (IndexError, KeyError):
            return None

        if role == Qt.ItemDataRole.UserRole.value:
            return _item

        if role == Qt.ItemDataRole.DisplayRole.value:
            return str(_item)

        elif role == Qt.ItemDataRole.TextAlignmentRole.value:
            if col in {"typ", "details"}:
                return Qt.AlignmentFlag.AlignVCenter
            else:
                return Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter

        elif role == Qt.ItemDataRole.ForegroundRole.value:
            zug = self._anlage.zuggraph.nodes[jid.zid]
            zugschema = self._anlage.zugschema
            if zug.sichtbar:
                rgb = zugschema.zugfarbe_rgb(zug)
                farbe = QColor(*rgb)
            elif zug.gleis:
                rgb = zugschema.zugfarbe_rgb(zug)
                farbe = QColor(*rgb)
            else:
                farbe = QColor("gray")
            return farbe

        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """Den Text der Kopfzeile und -spalte ausgeben.

        Args:
            section: Element-Index.
            orientation: Wahl Zeile oder Spalte.
            role: `DisplayRole` gibt den Spaltentitel oder die Zeilennummer aus.

        Returns:
            Kopfzeilen-Text oder Zeilennummer.
        """
        if role == Qt.ItemDataRole.DisplayRole.value:
            if orientation == Qt.Orientation.Horizontal:
                return self._column_titles[self._columns[section]]
            elif orientation == Qt.Orientation.Vertical:
                return section

        return None
