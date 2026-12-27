"""
Dieses Qt-Fenster stellt den Fahrplan (Zugliste und Detailfahrplan eines Zuges) tabellarisch dar.
"""

import logging
from typing import Any, Dict, List, Optional, cast

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import (
    Slot,
    QModelIndex,
    QPersistentModelIndex,
    QItemSelection,
    QSortFilterProxyModel,
    QItemSelectionModel,
)
from PySide6.QtWidgets import QAbstractItemView

from stskit.dispo.anlage import Anlage
from stskit.dispo.betrieb import Betrieb
from stskit.zentrale import DatenZentrale
from stskit.plugin.stsobj import format_verspaetung, format_minutes
from stskit.qt.ui_fahrplan import Ui_FahrplanWidget
from stskit.model.zielgraph import ZielGraph, ZielGraphNode, ZielLabelType
from stskit.model.zuggraph import ZugGraph, ZugGraphNode
from stskit.plots.zielplot import ZielPlot
from stskit.widgets.dispoeditor import DispoModell

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


class ZuglisteModell(QtCore.QAbstractTableModel):
    """
    tabellenmodell für die zugliste

    die tabelle enthält die spalten 'Einfahrt', 'Zug', 'Von', 'Nach', 'Gleis', 'Verspätung'.
    jeder zug wird in einer zeile dargestellt.

    implementiert die methoden von QAbstractTableModel.
    die zugdaten werden per set_zugliste() bzw. get_zug() kommuniziert.

    die tabelle unterhält nur eine referenz auf die originalliste.
    es wird davon ausgegangen, dass die zugliste nicht häufing verändert wird
    und dass änderungen sofort über set_zugliste angezeigt werden.
    """

    def __init__(self, anlage: Anlage, betrieb: Betrieb):
        super().__init__()

        self.anlage = anlage
        self.betrieb = betrieb
        self.zid_liste: List[int] = []
        self._columns: List[str] = [
            "Zug",
            "Status",
            "Von",
            "Nach",
            "Einfahrt",
            "Ausfahrt",
            "Gleis",
            "Verspätung",
        ]
        self.zugschema = self.anlage.zugschema

    @property
    def zuggraph(self) -> ZugGraph:
        return self.anlage.zuggraph

    @property
    def zielgraph(self) -> ZielGraph:
        return self.betrieb.zielgraph

    def update(self):
        """
        Zugdaten aktualisieren

        Args:
            zuggraph:

        Returns:
            None
        """
        self.beginResetModel()
        self.zid_liste = sorted(self.zuggraph.nodes())
        self.endResetModel()

    def get_zug(self, row: int) -> Optional[ZugGraphNode]:
        """
        Zug einer gewählten Tabellenzeile auslesen.

        Args:
            row: Index der Tabellenzeile

        Returns:
            Zugdaten aus dem Originalgraph. None, wenn kein entsprechender Zug gefunden wird.
        """
        try:
            return self.zuggraph.nodes[self.zid_liste[row]]
        except (KeyError, IndexError):
            return None

    @staticmethod
    def zug_status(zug: ZugGraphNode) -> str:
        if zug.sichtbar:
            return "S"
        elif zug.ausgefahren:
            return "A"
        elif zug.gleis:
            return "E"
        else:
            return "?"

    def columnCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        """
        Anzahl spalten in der tabelle

        Args:
            parent: Nicht verwendet

        Returns:
            Die spaltenzahl ist fix.
        """
        return len(self._columns)

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        """
        Anzahl zeilen (züge)

        Args:
            parent: Nicht verwendet

        Returns:
            Anzahl dargestellte züge.
        """
        return len(self.zid_liste)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """
        Daten pro zelle ausgeben.

        Args:
            index: Enthält spalte und zeile der gewünschten zelle
            role: Gewünschtes datenfeld:
            - UserRole gibt die originaldaten aus (zum sortieren benötigt).
            - DisplayRole gibt die daten formatiert als str oder int aus.
            - CheckStateRole gibt an, ob ein zug am gleis steht.
            - ForegroundRole färbt die eingefahrenen, ausgefahrenen und noch unsichtbaren züge unterschiedlich ein.
            - TextAlignmentRole richtet den text aus.

        Returns:
            Verschiedene
        """
        if not index.isValid():
            return None

        try:
            row = index.row()
            zug = self.zuggraph.nodes[self.zid_liste[row]]
            col = self._columns[index.column()]
        except (IndexError, KeyError):
            return None

        if role == QtCore.Qt.ItemDataRole.UserRole:
            if col == "ID":
                return zug.zid
            elif col == "Einfahrt":
                try:
                    fid = self.zielgraph.zuganfaenge[zug.zid]
                    ziel = self.zielgraph.nodes[fid]
                    return ziel.p_an
                except (AttributeError, KeyError):
                    return None
            elif col == "Ausfahrt":
                try:
                    fid = self.zielgraph.zugenden[zug.zid]
                    ziel = self.zielgraph.nodes[fid]
                    return ziel.p_ab
                except (AttributeError, KeyError):
                    return None
            elif col == "Zug":
                return zug.nummer
            elif col == "Verspätung":
                return zug.verspaetung
            elif col == "Von":
                return zug.von
            elif col == "Nach":
                return zug.nach
            elif col == "Gleis":
                return zug.gleis
            elif col == "Status":
                return self.zug_status(zug)
            else:
                return None

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if col == "ID":
                return zug.zid
            elif col == "Einfahrt":
                try:
                    fid = self.zielgraph.zuganfaenge[zug.zid]
                    ziel = self.zielgraph.nodes[fid]
                    return format_minutes(ziel.p_an)
                except (AttributeError, KeyError, TypeError):
                    return None
            elif col == "Ausfahrt":
                try:
                    fid = self.zielgraph.zugenden[zug.zid]
                    ziel = self.zielgraph.nodes[fid]
                    return format_minutes(ziel.p_ab)
                except (AttributeError, KeyError, TypeError):
                    return None
            elif col == "Zug":
                return zug.name
            elif col == "Verspätung":
                try:
                    return format_verspaetung(zug.verspaetung)
                except AttributeError:
                    return ""
            elif col == "Von":
                return zug.von
            elif col == "Nach":
                return zug.nach
            elif col == "Gleis" and zug.gleis:
                if zug.gleis == zug.plangleis:
                    return zug.gleis
                else:
                    return f"{zug.gleis} /{zug.plangleis}/"
            elif col == "Status":
                return self.zug_status(zug)
            else:
                return None

        elif role == QtCore.Qt.ItemDataRole.CheckStateRole:
            if col == "Gleis" and zug.gleis:
                if zug.amgleis:
                    return QtCore.Qt.CheckState.Checked
                else:
                    return QtCore.Qt.CheckState.Unchecked
            elif col == "Status":
                if zug.sichtbar:
                    return QtCore.Qt.CheckState.Checked
                else:
                    return QtCore.Qt.CheckState.Unchecked

        elif role == QtCore.Qt.ItemDataRole.ForegroundRole:
            if zug.sichtbar:
                rgb = self.zugschema.zugfarbe_rgb(zug)
                farbe = QtGui.QColor(*rgb)
            elif zug.gleis:
                rgb = self.zugschema.zugfarbe_rgb(zug)
                farbe = QtGui.QColor(*rgb)
            else:
                farbe = QtGui.QColor("gray")
            return farbe

        elif role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            return (
                QtCore.Qt.AlignmentFlag.AlignHCenter
                + QtCore.Qt.AlignmentFlag.AlignVCenter
            )

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """
        Gibt den text der kopfzeile und -spalte aus.

        Args:
            section: Element-index
            orientation: Wahl zeile oder spalte
            role: DisplayRole gibt den spaltentitel oder die zug-id aus.
        """
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if orientation == QtCore.Qt.Orientation.Horizontal:
                return self._columns[section]
            elif orientation == QtCore.Qt.Orientation.Vertical:
                return self.zid_liste[section]


class ZuglisteFilterProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._simzeit: int = 0
        self._vorlaufzeit: int = 0
        self._nachlaufzeit: int = 15
        self._zugliste_model: ZuglisteModell = None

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

        zugliste_modell: Optional[ZuglisteModell] = None
        while zugliste_modell is None:
            source = self.sourceModel()
            if isinstance(source, ZuglisteModell):
                zugliste_modell = source
                break

        try:
            zug = zugliste_modell.get_zug(source_row)
        except AttributeError:
            return True
        try:
            if zug is None or zug.sichtbar:
                return True
        except AttributeError:
            return False

        if zug.gleis or zug.zid < 0:
            if self._vorlaufzeit <= 0:
                return True

            try:
                anfang_id = zugliste_modell.zielgraph.zuganfaenge[zug.zid]
                anfang = zugliste_modell.zielgraph.nodes[anfang_id]
            except KeyError:
                pass
            else:
                try:
                    if (
                        anfang.p_an + min(0, anfang.v_an)
                        > self.simzeit + self._vorlaufzeit
                    ):
                        return False
                except AttributeError:
                    pass

        else:
            if self._nachlaufzeit <= 0:
                return True

            try:
                ende_id = zugliste_modell.zielgraph.zugenden[zug.zid]
                ende = zugliste_modell.zielgraph.nodes[ende_id]
            except KeyError:
                return False
            else:
                try:
                    if ende.p_ab + ende.v_ab < self.simzeit - self._nachlaufzeit:
                        return False
                except AttributeError:
                    pass

        return True


class FahrplanModell(QtCore.QAbstractTableModel):
    """
    Tabellenmodell für den zugfahrplan

    die spalten sind 'Gleis', 'An', 'VAn', 'Ab', 'VAb', 'Flags', 'Vorgang', 'Vermerke'.
    jede zeile entspricht einem fahrplanziel.

    der anzuzeigende zug wird durch set_zug gesetzt.
    """

    def __init__(self, anlage: Anlage, betrieb: Betrieb):
        super().__init__()

        self.anlage = anlage
        self.betrieb = betrieb
        self.zid: int | None = 0
        self.zug: Optional[ZugGraphNode] = None
        self.zugpfad: List[ZielLabelType] = []
        self.zweige: Dict[ZielLabelType, ZielLabelType] = {}
        self._columns: List[str] = [
            "Gleis",
            "An",
            "VAn",
            "Ab",
            "VAb",
            "Flags",
            "Vermerke",
        ]

    @property
    def zuggraph(self) -> ZugGraph:
        return self.anlage.zuggraph

    @property
    def zielgraph(self) -> ZielGraph:
        return self.betrieb.zielgraph

    def set_zug(self, zid: int | None):
        """
        Anzuzeigenden Zug setzen.

        Args:
            zid: Zug-ID. 0 oder None = leerer Fahrplan.

        Returns:
            None
        """
        self.zid = zid
        self.update()

    def update(self):
        self.beginResetModel()
        if self.zid:
            self.zug = self.zuggraph.nodes[self.zid]
            self.zugpfad = list(self.zielgraph.zugpfad(self.zid))
        else:
            self.zug = None
            self.zugpfad = []
        self._update_zweige()
        self.endResetModel()

    def _update_zweige(self):
        self.zweige = {}

        for fid in self.zugpfad:
            for u, v, d in self.zielgraph.out_edges(fid, data=True):
                if d.typ in {"E", "K", "F"}:
                    self.zweige[fid] = v

    def columnCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        """
        Spaltenzahl

        Args:
            parent: Nicht verwendet.

        Returns:
            Die spaltenzahl ist fix.
        """
        return len(self._columns)

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex = QModelIndex()
    ) -> int:
        """
        Zeilenzahl (anzahl fahrplanziele)

        Args:
            parent: Nicht verwendet
        """
        return len(self.zugpfad)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """
        Daten pro zelle ausgeben.

        Args:
            index: Enthält spalte und zeile der gewünschten zelle
            role: Gewünschtes datenfeld:
            - DisplayRole gibt die daten formatiert als str oder int aus.
            - TextAlignmentRole richtet den text aus.

        Returns:
            Verschiedene
        """
        if not index.isValid():
            return None

        try:
            ziel: ZielGraphNode = self.zielgraph.nodes[self.zugpfad[index.row()]]
            col = self._columns[index.column()]
        except IndexError:
            return None

        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if col == "Gleis" and ziel.gleis:
                if ziel.gleis == ziel.plan:
                    return ziel.gleis
                else:
                    return f"{ziel.gleis} /{ziel.plan}/"
            elif col == "An":
                try:
                    return format_minutes(ziel.p_an)
                except AttributeError:
                    return None
            elif col == "Ab":
                try:
                    return format_minutes(ziel.p_ab)
                except AttributeError:
                    return None
            elif col == "VAn":
                try:
                    return format_verspaetung(ziel.v_an)
                except AttributeError:
                    return ""
            elif col == "VAb":
                try:
                    return format_verspaetung(ziel.v_ab)
                except AttributeError:
                    return ""
            elif col == "Flags":
                return str(ziel.flags)
            elif col == "Vermerke":
                return self.format_vermerke(ziel)
            else:
                return None

        elif role == QtCore.Qt.ItemDataRole.ForegroundRole:
            if self.zug is None:
                return None
            if self.zug.sichtbar:
                if ziel.status == "ab":
                    return QtGui.QColor("darkCyan")
                elif ziel.status == "an" or ziel.gleis == self.zug.gleis:
                    return QtGui.QColor("cyan")
                elif ziel.typ == "B":
                    return QtGui.QColor("orange")
                else:
                    return None
            elif self.zug.ausgefahren:
                return QtGui.QColor("darkCyan")
            elif self.zug.gleis:
                if ziel.typ == "B":
                    return QtGui.QColor("orange")
                else:
                    return None
            else:
                return QtGui.QColor("red")

        elif role == QtCore.Qt.ItemDataRole.TextAlignmentRole:
            return (
                QtCore.Qt.AlignmentFlag.AlignHCenter
                + QtCore.Qt.AlignmentFlag.AlignVCenter
            )

    def format_vermerke(self, ziel: ZielGraphNode) -> str:
        """
        Formatiert die Vermerkzelle.

        Zu den Vermerken gehören: Abhängigkeiten, Ersatz, Kupplung, Flügelung, Betriebshalt.
        """
        operations = []

        for u, v, d in self.zielgraph.in_edges(ziel.fid, data=True):
            if d.typ in {"A", "E", "K", "F"}:
                try:
                    ursprung = self.zuggraph.nodes[u[0]]
                    ursprung_name = ursprung.name
                except KeyError:
                    ursprung_name = "?"

                operations.append(f"{d.typ} ← {ursprung_name}")

        if ziel.typ == "B":
            operations.append("B")

        for u, v, d in self.zielgraph.out_edges(ziel.fid, data=True):
            if d.typ in {"E", "K", "F"}:
                try:
                    folge = self.zuggraph.nodes[v[0]]
                    folge_name = folge.name
                except KeyError:
                    folge_name = "?"

                operations.append(f"{d.typ} → {folge_name}")

        return ", ".join(operations)

    def headerData(
        self,
        section: int,
        orientation: QtCore.Qt.Orientation,
        role: int = QtCore.Qt.ItemDataRole.DisplayRole.value,
    ) -> Any:
        """
        Gibt den text der kopfzeile aus.

        Die fahrplantabelle hat keine kopfspalte.

        Args:
            section: Element-index
            orientation: Wahl zeile oder spalte
            role: DisplayRole gibt den spaltentitel aus.

        Returns:
            Spaltentitel
        """
        if role == QtCore.Qt.ItemDataRole.DisplayRole:
            if orientation == QtCore.Qt.Orientation.Horizontal:
                return self._columns[section]


class FahrplanWindow(QtWidgets.QWidget):
    """
    Fensterklasse für den tabllenfahrplan

    das fenster enthält eine liste aller züge sowie den fahrplan eines gewählten zuges.
    der zug kann in der zugliste durch anklicken ausgewählt werden.
    die zugliste kann durch klicken auf die kopfzeile sortiert werden.
    """

    def __init__(self, zentrale: DatenZentrale, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.zentrale = zentrale
        self.zentrale.plan_update.register(self.plan_update)
        self.zentrale.betrieb_update.register(self.plan_update)

        self.ui = Ui_FahrplanWidget()
        self.ui.setupUi(self)

        self.setWindowTitle("Zugfahrplan")

        self.display_canvas = FigureCanvas(Figure(figsize=(3, 5)))
        self._axes = self.display_canvas.figure.subplots()

        display_layout = QtWidgets.QHBoxLayout(self.ui.grafik_widget)
        display_layout.setObjectName("display_layout")
        display_layout.addWidget(self.display_canvas)

        self.zugliste_modell = ZuglisteModell(zentrale.anlage, zentrale.betrieb)

        self.zugliste_modell.zugschema = self.zentrale.anlage.zugschema
        self.zugliste_sort_filter = ZuglisteFilterProxy(self)
        self.zugliste_sort_filter.setSourceModel(self.zugliste_modell)
        self.zugliste_sort_filter.setSortRole(QtCore.Qt.ItemDataRole.UserRole)
        self.ui.zugliste_view.setModel(self.zugliste_sort_filter)
        self.ui.zugliste_view.selectionModel().selectionChanged.connect(
            self.zugliste_selection_changed
        )
        self.ui.zugliste_view.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.ui.zugliste_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ui.zugliste_view.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.ui.zugliste_view.setSortingEnabled(True)

        self.ui.vorlaufzeit_spin.setValue(self.zugliste_sort_filter.vorlaufzeit)
        self.ui.nachlaufzeit_spin.setValue(self.zugliste_sort_filter.nachlaufzeit)
        self.ui.vorlaufzeit_spin.valueChanged.connect(self.vorlaufzeit_changed)
        self.ui.nachlaufzeit_spin.valueChanged.connect(self.nachlaufzeit_changed)

        self.ui.suche_zug_edit.textEdited.connect(self.suche_zug_changed)
        self.ui.suche_loeschen_button.clicked.connect(self.suche_loeschen_clicked)

        self.fahrplan_modell = FahrplanModell(zentrale.anlage, zentrale.betrieb)
        self.ui.fahrplan_view.setModel(self.fahrplan_modell)
        self.ui.fahrplan_view.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.ui.fahrplan_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ui.fahrplan_view.verticalHeader().setVisible(False)

        self.folgezug_modell = FahrplanModell(zentrale.anlage, zentrale.betrieb)
        self.ui.folgezug_view.setModel(self.folgezug_modell)
        self.ui.folgezug_view.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.ui.folgezug_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ui.folgezug_view.verticalHeader().setVisible(False)

        self.zielplot = ZielPlot(zentrale.anlage, zentrale.betrieb)

        self.dispo_modell = DispoModell(zentrale.anlage, zentrale.betrieb)
        self.dispo_sort_filter = QSortFilterProxyModel(self)
        self.dispo_sort_filter.setSourceModel(self.dispo_modell)
        self.ui.dispo_table.setModel(self.dispo_sort_filter)
        self.ui.dispo_table.selectionModel().selectionChanged.connect(
            self.dispo_selection_changed
        )
        self.ui.dispo_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.ui.dispo_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.ui.dispo_table.verticalHeader().setVisible(False)
        self.ui.dispo_table.sortByColumn(0, QtCore.Qt.SortOrder.AscendingOrder)
        self.ui.dispo_table.setSortingEnabled(True)

    def closeEvent(self, event, /):
        self.zentrale.anlage_update.unregister(self)
        self.zentrale.plan_update.unregister(self)
        self.zentrale.betrieb_update.unregister(self)
        super().closeEvent(event)

    def plan_update(self, *args, **kwargs) -> None:
        """
        Fahrplan mit neuen daten aktualisieren.

        Wird vom hauptprogramm aufgerufen, wenn der fahrplan aktualisiert wurde.

        Returns:
            None
        """

        # memorize selection
        try:
            view_index = self.ui.zugliste_view.selectedIndexes()[0]
            zug_index = self.zugliste_sort_filter.mapToSource(view_index)
        except IndexError:
            zug_index = None

        try:
            view_index = self.ui.dispo_table.selectedIndexes()[0]
            dispo_index = self.dispo_sort_filter.mapToSource(view_index)
        except IndexError:
            dispo_index = None

        self.zugliste_sort_filter.simzeit = self.zentrale.simzeit_minuten
        self.zugliste_modell.update()
        self.dispo_modell.update()
        self.fahrplan_modell.update()
        self.folgezug_modell.update()

        # restore selection
        if zug_index:
            view_index = self.zugliste_sort_filter.mapFromSource(zug_index)
            self.ui.zugliste_view.selectionModel().select(
                view_index,
                QItemSelectionModel.SelectionFlag.Select
                | QItemSelectionModel.SelectionFlag.Rows,
            )

        if dispo_index:
            view_index = self.dispo_sort_filter.mapFromSource(dispo_index)
            self.ui.dispo_table.selectionModel().select(
                view_index,
                QItemSelectionModel.SelectionFlag.Select
                | QItemSelectionModel.SelectionFlag.Rows,
            )

        self.ui.zugliste_view.resizeColumnsToContents()
        self.ui.zugliste_view.resizeRowsToContents()
        self.ui.dispo_table.resizeColumnsToContents()
        self.ui.dispo_table.resizeRowsToContents()

    @Slot(QItemSelection, QItemSelection)
    def zugliste_selection_changed(self, selected, deselected):
        """
        Fahrplan eines angewählten zuges darstellen.

        Args:
            selected: Nicht verwendet (die auswahl wird aus dem widget ausgelesen).
            deselected: Nicht verwendet

        Returns:
            None
        """
        try:
            index = self.ui.zugliste_view.selectedIndexes()[0]
            index = self.zugliste_sort_filter.mapToSource(index)
            row = index.row()
            zug = self.zugliste_modell.get_zug(row)
            zid = zug.zid if zug is not None else None
        except IndexError:
            zid = None
        else:
            self.ui.fahrplan_view.resizeColumnsToContents()
            self.ui.fahrplan_view.resizeRowsToContents()

        if zid is not None:
            folge_zid = self.get_folgezug(zid)
        else:
            folge_zid = None

        if self.ui.zugliste_widget.currentIndex() == 0:
            self.update_zugfahrplan("stamm", zid, "Stammzug")
            self.update_zugfahrplan("folge", folge_zid, "Folgezug")
            self.grafik_update()

    def get_folgezug(self, zid: int) -> int | None:
        for node in self.zentrale.betrieb.ereignisgraph.zugpfad(
            zid, ersatz=True, kuppeln=True
        ):
            if node.zid != zid:
                return node.zid
        return None

    @Slot(QItemSelection, QItemSelection)
    def dispo_selection_changed(self, selected, deselected):
        """
        Fahrplan eines angewählten zuges darstellen.

        Args:
            selected: Nicht verwendet (die auswahl wird aus dem widget ausgelesen).
            deselected: Nicht verwendet

        Returns:
            None
        """
        try:
            index = self.ui.dispo_table.selectedIndexes()[0]
            index = self.dispo_sort_filter.mapToSource(index)
            row = index.row()
            dispo = self.dispo_modell.get_data(row=row)
        except IndexError:
            dispo = {}
        else:
            self.ui.dispo_table.resizeColumnsToContents()
            self.ui.dispo_table.resizeRowsToContents()

        if self.ui.zugliste_widget.currentIndex() == 1:
            zid = dispo.get("zid")
            rzid = dispo.get("rzid")
            self.update_zugfahrplan(
                "stamm", zid if isinstance(zid, int) else None, "Zug"
            )
            self.update_zugfahrplan(
                "folge", rzid if isinstance(rzid, int) else None, "Gegenzug"
            )
            self.grafik_update()

    def update_zugfahrplan(
        self,
        panel: str,
        zid: int | None,
        title: str,
    ):
        if self.zentrale.anlage.zuggraph.has_node(zid):
            zug = self.zentrale.anlage.zuggraph.nodes[zid]
            title = f"{title} {zug.name}"
        else:
            title = f"Kein {title}"

        if panel == "stamm":
            self.ui.fahrplan_label.setText(title)
            self.fahrplan_modell.set_zug(zid)
            self.zielplot.select_zug(cast(int, zid))
            self.ui.fahrplan_view.resizeColumnsToContents()
            self.ui.fahrplan_view.resizeRowsToContents()
        elif panel == "folge":
            self.ui.folgezug_label.setText(title)
            self.folgezug_modell.set_zug(zid)
            self.ui.folgezug_view.resizeColumnsToContents()
            self.ui.folgezug_view.resizeRowsToContents()

    def grafik_update(self):
        self.zielplot.draw(self._axes)

    def on_resize(self, event):
        """
        Matplotlib resize-event

        zeichnet die grafik neu.

        Args:
            event:
        """

        self.grafik_update()

    @Slot()
    def vorlaufzeit_changed(self):
        try:
            self.zugliste_sort_filter.vorlaufzeit = self.ui.vorlaufzeit_spin.value()
        except ValueError:
            pass

    @Slot()
    def nachlaufzeit_changed(self):
        try:
            self.zugliste_sort_filter.nachlaufzeit = self.ui.nachlaufzeit_spin.value()
        except ValueError:
            pass

    @Slot()
    def suche_zug_changed(self):
        text = self.ui.suche_zug_edit.text()
        if not text:
            return

        column = self.zugliste_modell._columns.index("Zug")
        start = self.zugliste_sort_filter.index(0, column)
        matches = self.zugliste_sort_filter.match(
            start,
            QtCore.Qt.ItemDataRole.DisplayRole,
            text,
            1,
            QtCore.Qt.MatchFlag.MatchContains,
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
