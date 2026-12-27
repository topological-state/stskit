from stskit.model.zielgraph import ZielGraphNode
import logging

from PySide6 import QtWidgets, QtCore
from PySide6.QtCore import Slot as QSlot, QModelIndex

from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

from stskit.dispo.anlage import Anlage
from stskit.model.bahnhofgraph import BahnhofElement
from stskit.plots.gleisbelegung import GleisbelegungPlot, Slot, SlotWarnung
from stskit.qt.ui_gleisbelegung import Ui_GleisbelegungWindow
from stskit.qt.icons import set_action_icons
from stskit.widgets.gleisauswahl import GleisauswahlModell
from stskit.zentrale import DatenZentrale

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


class GleisbelegungWindow(QtWidgets.QMainWindow):
    def __init__(self, zentrale: DatenZentrale, ansicht: str = BahnhofElement.Typ.GL):
        """

        Args:
            zentrale: DatenZentrale
            ansicht: BahnhofElement.Typ.GL für Gleisbelegung von Bahnhöfen oder BahnhofElement.Typ.AGL für Ein- und Ausfahrten
        """

        super().__init__()

        self.zentrale = zentrale
        self.zentrale.anlage_update.register(self.anlage_update)
        self.zentrale.plan_update.register(self.plan_update)
        self.zentrale.betrieb_update.register(self.plan_update)
        self.ansicht = ansicht
        self.collapsed_items = set()

        self._pick_event = False

        self.ui = Ui_GleisbelegungWindow()
        self.ui.setupUi(self)
        set_action_icons(self.ui)
        self.gleisauswahl = GleisauswahlModell(None)
        self.ui.gleisView.setModel(self.gleisauswahl)

        self.setWindowTitle("Gleisbelegung")

        self.display_canvas = FigureCanvas(Figure(figsize=(5, 3)))

        display_layout = QtWidgets.QHBoxLayout(self.ui.grafikWidget)
        display_layout.setObjectName("display_layout")
        display_layout.addWidget(self.display_canvas)

        self.ui.actionSetup.triggered.connect(self.settings_button_clicked)
        self.ui.actionUnbelegteGleise.triggered.connect(self.action_unbelegte_gleise)
        self.ui.actionWarnungSetzen.triggered.connect(self.action_warnung_setzen)
        self.ui.actionWarnungIgnorieren.triggered.connect(
            self.action_warnung_ignorieren
        )
        self.ui.actionWarnungReset.triggered.connect(self.action_warnung_reset)
        self.ui.actionBetriebshaltEinfuegen.triggered.connect(
            self.action_betriebshalt_einfuegen
        )
        self.ui.actionVorzeitigeAbfahrt.triggered.connect(
            self.action_vorzeitige_abfahrt
        )
        self.ui.actionPlusEins.triggered.connect(self.action_plus_eins)
        self.ui.actionMinusEins.triggered.connect(self.action_minus_eins)
        self.ui.actionFix.setEnabled(False)
        self.ui.actionLoeschen.triggered.connect(self.action_loeschen)
        self.ui.actionAnkunftAbwarten.triggered.connect(self.action_ankunft_abwarten)
        self.ui.actionAbfahrtAbwarten.triggered.connect(self.action_abfahrt_abwarten)
        self.ui.actionKreuzung.triggered.connect(self.action_kreuzung)
        self.ui.stackedWidget.currentChanged.connect(self.page_changed)

        self.ui.vorlaufzeit_spin.valueChanged.connect(self.vorlaufzeit_changed)
        self.ui.nachlaufzeit_spin.valueChanged.connect(self.nachlaufzeit_changed)

        self.plot = GleisbelegungPlot(self.zentrale, self.display_canvas)
        self.plot.selection_changed.register(self.plot_selection_changed)
        if ansicht is BahnhofElement.Typ.AGL:
            self.plot.vorlaufzeit = 15

        self.update_widgets()
        self.update_actions()

    def closeEvent(self, event, /):
        self.zentrale.anlage_update.unregister(self)
        self.zentrale.plan_update.unregister(self)
        self.zentrale.betrieb_update.unregister(self)
        super().closeEvent(event)

    @property
    def anlage(self) -> Anlage:
        return self.zentrale.anlage

    def update_actions(self):
        display_mode: bool = self.ui.stackedWidget.currentIndex() == 1

        if display_mode:
            n_slots = len(self.plot._slot_auswahl)
            n_warnungen = len(self.plot._warnung_auswahl)
            slot: Slot | None = self.plot._slot_auswahl[0] if n_slots == 1 else None
            ziel: ZielGraphNode | None = (
                self.zentrale.betrieb.zielgraph.nodes[slot.fid] if slot else None
            )
        else:
            n_slots = n_warnungen = 0
            ziel = None

        self.ui.actionSetup.setChecked(not display_mode)
        self.ui.actionUnbelegteGleise.setEnabled(display_mode)
        self.ui.actionUnbelegteGleise.setChecked(self.plot.unbelegte_gleise_zeigen)

        self.ui.actionBetriebshaltEinfuegen.setEnabled(
            ziel is not None and ziel.typ == "D"
        )
        self.ui.actionVorzeitigeAbfahrt.setEnabled(
            ziel is not None and "A" in ziel.flags
        )
        self.ui.actionWarnungSetzen.setEnabled(n_slots >= 1)
        self.ui.actionWarnungReset.setEnabled(n_warnungen >= 1)
        self.ui.actionWarnungIgnorieren.setEnabled(n_warnungen >= 1)
        self.ui.actionLoeschen.setEnabled(n_slots >= 1)
        self.ui.actionPlusEins.setEnabled(n_slots == 1)
        self.ui.actionMinusEins.setEnabled(n_slots == 1)
        self.ui.actionAbfahrtAbwarten.setEnabled(n_slots == 2)
        self.ui.actionAnkunftAbwarten.setEnabled(n_slots == 2)
        self.ui.actionKreuzung.setEnabled(n_slots == 2)

    def update_widgets(self):
        self.ui.vorlaufzeit_spin.setValue(self.plot.vorlaufzeit)
        self.ui.nachlaufzeit_spin.setValue(self.plot.nachlaufzeit)

    def save_expanded_state(
        self,
        level: int = 0,
        index: QModelIndex | None = None,
    ) -> None:
        """
        Save expansion state of all tree view items.

        Adds Bahnhofelement label of collapsed items to collapsed_items attribute.
        At the top level, leave all optional arguments to their default values.
        Arguments are used in the internal recursion.
        """

        view = self.ui.gleisView
        model = view.model()

        if level == 0:
            index = QModelIndex()
            self.collapsed_items = set()
        elif level >= len(BahnhofElement.Typ):
            return
        if index is None:
            return

        if index.isValid():
            element = index.data(QtCore.Qt.ItemDataRole.UserRole)
            if not view.isExpanded(index):
                self.collapsed_items.add(element)

        for row in range(model.rowCount(index)):
            self.save_expanded_state(level + 1, model.index(row, 0, index))

    def restore_expanded_state(
        self,
        level: int = 0,
        index: QModelIndex | None = None,
    ) -> None:
        """
        Restore expansion state of all tree view items.

        Expands each item whose Bahnhofelement label is not present in the collapsed_items attribute.
        At the top level, leave all optional arguments to their default values.
        Arguments are used in the internal recursion.
        """

        view = self.ui.gleisView
        model = view.model()
        updates = False

        if level == 0:
            index = QModelIndex()
            view.setUpdatesEnabled(False)
            updates = True
        elif level >= len(BahnhofElement.Typ):
            return
        if index is None:
            return

        if index.isValid():
            element = index.data(QtCore.Qt.ItemDataRole.UserRole)
            expanded = element not in self.collapsed_items
            view.setExpanded(index, expanded)

        for row in range(model.rowCount(index)):
            self.restore_expanded_state(level + 1, model.index(row, 0, index))

        if updates:
            view.setUpdatesEnabled(True)

    @QSlot()
    def vorlaufzeit_changed(self):
        try:
            self.plot.vorlaufzeit = self.ui.vorlaufzeit_spin.value()
        except ValueError:
            pass

    @QSlot()
    def nachlaufzeit_changed(self):
        try:
            self.plot.nachlaufzeit = self.ui.nachlaufzeit_spin.value()
        except ValueError:
            pass

    def anlage_update(self, *args, **kwargs):
        """
        Änderungen an der Anlage übernehmen
        """

        auswahl = self.gleisauswahl.get_auswahl()
        self.save_expanded_state()
        self.gleisauswahl.gleise_definieren(
            self.anlage,
            anschluesse=self.ansicht is BahnhofElement.Typ.AGL,
            bahnsteige=self.ansicht != BahnhofElement.Typ.AGL,
        )
        self.restore_expanded_state()
        auswahl = auswahl & self.gleisauswahl.alle_gleise
        if not auswahl:
            auswahl = self.gleisauswahl.alle_gleise
        self.gleisauswahl.set_auswahl(auswahl)
        self.plot.belegung.gleise_auswaehlen(auswahl)

    def plan_update(self, *args, **kwargs):
        """
        Daten und Grafik neu aufbauen.

        Nötig, wenn sich z.B. der Fahrplan oder die Verspätungsinformationen geändert haben.
        Einfache Fensterereignisse werden von der Grafikbibliothek selber bearbeitet.

        Returns:
            None
        """

        if not self.plot.belegung.gleise:
            self.anlage_update(*args, **kwargs)

        self.plot.belegung.update()
        self.plot.grafik_update()

    def plot_selection_changed(self, *args, **kwargs):
        text = "\n".join(self.plot.selection_text)
        self.ui.zuginfoLabel.setText(text)
        self.update_actions()

    @QSlot()
    def settings_button_clicked(self):
        if self.ui.stackedWidget.currentIndex() == 0:
            self.ui.stackedWidget.setCurrentIndex(1)
            self.plot.belegung.gleise_auswaehlen(self.gleisauswahl.get_auswahl())
            self.plot.grafik_update()
        else:
            self.ui.stackedWidget.setCurrentIndex(0)
            self.ui.gleisView.expandAll()
            self.ui.gleisView.resizeColumnToContents(0)
            self.gleisauswahl.set_auswahl(self.plot.belegung.gleise)
            self.update_widgets()

    @QSlot()
    def page_changed(self):
        self.update_actions()

    @QSlot()
    def action_unbelegte_gleise(self):
        self.plot.unbelegte_gleise_zeigen = not self.plot.unbelegte_gleise_zeigen
        self.plot.grafik_update()
        self.update_actions()

    @QSlot()
    def action_plus_eins(self):
        try:
            ziel = self.plot._slot_auswahl[0].fid
        except (IndexError, KeyError):
            return
        try:
            self.zentrale.betrieb.wartezeit_aendern(ziel, None, 1, True)
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))

    @QSlot()
    def action_minus_eins(self):
        try:
            ziel = self.plot._slot_auswahl[0].fid
        except (IndexError, KeyError):
            return
        try:
            self.zentrale.betrieb.wartezeit_aendern(ziel, None, -1, True)
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))

    @QSlot()
    def action_loeschen(self):
        try:
            ziel = self.plot._slot_auswahl[0].fid
        except (IndexError, KeyError):
            return
        try:
            self.zentrale.betrieb.abfahrt_zuruecksetzen(ziel)
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))

    @QSlot()
    def action_abfahrt_abwarten(self):
        try:
            ziel = self.plot._slot_auswahl[0].fid
            referenz = self.plot._slot_auswahl[1].fid
        except (IndexError, KeyError):
            return
        try:
            self.zentrale.betrieb.abfahrt_abwarten(ziel, referenz)
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))

    @QSlot()
    def action_ankunft_abwarten(self):
        try:
            ziel = self.plot._slot_auswahl[0].fid
            referenz = self.plot._slot_auswahl[1].fid
        except (IndexError, KeyError):
            return
        try:
            self.zentrale.betrieb.ankunft_abwarten(ziel, referenz)
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))

    @QSlot()
    def action_kreuzung(self):
        try:
            ziel = self.plot._slot_auswahl[0].fid
            referenz = self.plot._slot_auswahl[1].fid
        except (IndexError, KeyError):
            return
        try:
            self.zentrale.betrieb.kreuzung_abwarten(ziel, referenz)
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))

    @QSlot()
    def action_warnung_ignorieren(self):
        for w in self.plot._warnung_auswahl:
            w.status = "fdl-ignoriert"
        self.plot.grafik_update()

    @QSlot()
    def action_warnung_setzen(self):
        slots: set[Slot] = set(self.plot._slot_auswahl)
        if not slots:
            return
        gleise: set[BahnhofElement] = {slot.gleis for slot in slots}
        zeit = min((slot.zeit for slot in slots))
        dauer = max((slot.zeit + slot.dauer for slot in slots)) - zeit
        dauer = max(dauer, 1)
        warnung = SlotWarnung(
            gleise=gleise, zeit=zeit, dauer=dauer, status="fdl-markiert"
        )
        warnung.slots = slots
        self.plot.belegung.warnung_setzen(warnung)
        self.plot.grafik_update()

    @QSlot()
    def action_warnung_reset(self):
        for w in self.plot._warnung_auswahl:
            self.plot.belegung.warnung_loeschen(w.key)
        self.plot.auswahl_loeschen()
        self.plot.grafik_update()

    @QSlot()
    def action_betriebshalt_einfuegen(self):
        """
        Betriebshalt einfügen

        Ein Betriebshalt kann an einem Fahrplanziel mit Durchfahrt eingefügt werden.
        """

        try:
            ziel = self.plot._slot_auswahl[0].fid
            ziel_data: ZielGraphNode = self.zentrale.betrieb.zielgraph.nodes[ziel]
        except (IndexError, KeyError):
            return

        if ziel_data.typ != "D":
            self.ui.zuginfoLabel.setText("Neuer Betriebshalt nicht möglich.")
            return

        try:
            self.zentrale.betrieb.betriebshalt_einfuegen(
                ziel, None, None, None, wartezeit=1
            )
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))

    @QSlot()
    def action_vorzeitige_abfahrt(self):
        """
        Vorzeitige Abfahrt

        Die Wartezeit wird auf das Minimum reduziert.
        """

        try:
            ziel = self.plot._slot_auswahl[0].fid
        except (IndexError, KeyError):
            return

        try:
            self.zentrale.betrieb.vorzeitige_abfahrt(ziel)
        except (KeyError, ValueError) as e:
            self.ui.zuginfoLabel.setText(str(e))
