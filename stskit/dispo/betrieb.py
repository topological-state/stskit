"""
Änderungen im Betriebsablauf verwalten

Dieses Modul stellt Klassen und Methoden bereit,
über die der Fdl Änderungen an der Anlage und am Fahrplan vornehmen kann.
Änderungen sollten nicht direkt an den Originaldaten vorgenommen werden.
Dank der zentralen Schnittstelle werden:
- Prozesse vereinheitlicht und delegiert,
- Konsistenz der Betriebsdaten sichergestellt,
- andere Module über die Änderungen informiert,
- (ev. später) Änderungen protokolliert und rücknehmbar,
- ...
"""

from __future__ import annotations
import copy
import logging
import math
import os
from pathlib import Path
from typing import NamedTuple, cast

from stskit.dispo.anlage import Anlage
from stskit.model.journal import JournalEntry, JournalEntryGroup, Journal
from stskit.model.bahnhofgraph import BahnhofElement
from stskit.model.ereignisgraph import EreignisGraph, EreignisGraphNode, EreignisGraphEdge, EreignisLabelType
from stskit.model.zielgraph import ZielGraph, ZielGraphEdge, ZielGraphNode, ZielLabelType
from stskit.plugin.stsobj import Ereignis
from stskit.utils.export import write_gml
from stskit.utils.observer import Observable

logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


class JournalIDType(NamedTuple):
    """
    Identifikation von Journaleinträgen

    Ein Journal wird durch Typ, Zug, Bst identifiziert.

    Attributes:
        typ: Betriebshalt, Ankunft, Abfahrt, Kreuzung
        zid: Zug-ID
        bst: Bahnhof oder Anschlussstelle
    """

    typ: str
    zid: int
    bst: BahnhofElement

    def __str__(self):
        return f"{self.typ}, {self.zid}, {self.bst}"


class Betrieb:
    def __init__(self):
        self.anlage: Anlage = None
        self.config_path: Path = Path()
        self.zielgraph = ZielGraph()
        self.ereignisgraph = EreignisGraph()
        self.journal = Journal()
        self.on_change = Observable(self)

    def update(self, anlage: Anlage, config_path: os.PathLike):
        self.anlage = anlage
        self.config_path = Path(config_path)
        self._internal_update()

    def _internal_update(self):
        self.zielgraph = copy.deepcopy(self.anlage.zielgraph)
        self.ereignisgraph = copy.deepcopy(self.anlage.ereignisgraph)

        self.journal_bereinigen()
        self.journal.replay(graph_map={'ereignisgraph': self.ereignisgraph,
                                       'zielgraph': self.zielgraph})

        self.ereignisgraph.prognose()
        self.ereignisgraph.verspaetungen_nach_zielgraph(self.zielgraph)

        self.on_change.trigger()

    def save_graphs(self):
        if logger.isEnabledFor(logging.DEBUG):
            debug_path = self.config_path / "debug"
            write_gml(self.zielgraph, debug_path / f"{self.anlage.anlageninfo.aid}.zielgraph.gml")
            write_gml(self.ereignisgraph, debug_path / f"{self.anlage.anlageninfo.aid}.ereignisgraph.gml")
            # with open(debug_path / f"{self.anlageninfo.aid}.strecken.json", "w") as f:
            #     json.dump(self.strecken.strecken, f)

    def sim_ereignis_uebernehmen(self, ereignis: Ereignis) -> None:
        self.ereignisgraph.sim_ereignis_uebernehmen(ereignis)

    def abfahrt_abwarten(self,
                         wartende_abfahrt: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                         abzuwartende_abfahrt: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                         wartezeit: int = 1,
                         journal: JournalEntryGroup | None = None,
                         dry_run: bool = False) -> JournalEntryGroup:
        """
        Abfahrt/Überholung abwarten

        Wird in folgenden Situationen angewendet:

        - Überholung durch einen anderen Zug.
        - Herstellung der gewünschten Zugreihenfolge.

        Ereignisse können als Ereignisse oder Fahrplanziele angegeben werden.
        In letzterem Fall wird zuerst das zugehörige Abfahrtsereignis (oder Ankunftsereignis bei Durchfahrt) gesucht.
        Ereignisse und Ziele können als Label oder Node Data angegeben werden.

        Bemerkung: Bei Durchfahrt kann ein Zug nicht warten.
        In diesem Fall wird implizit ein Betriebshalt eingefügt.

        Args:
            wartende_abfahrt: Wartende Abfahrt (Ereignis- oder Ziel-, -Label oder -Daten)
            abzuwartende_abfahrt: Abzuwartende Abfahrt (Ereignis- oder Ziel-, -Label oder -Daten).
            wartezeit: Zusätzliche Wartezeit
            journal: Änderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.
                Optional, per Default wird eine neue Journalgruppe angelegt.
            dry_run: Wenn False, nur prüfen, ob Abwarten möglich ist.

        Returns:
            journal: Änderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.

        Raises:
            KeyError, ValueError
        """

        if journal is None:
            journal = JournalEntryGroup()
            journal.title = "Abfahrt abwarten"
            journal.timestamp = self.anlage.simzeit_minuten

        jid = self._abwarten(journal, abzuwartende_abfahrt, {'Ab'}, wartende_abfahrt, wartezeit)

        if not dry_run and journal.valid:
            jid = jid._replace(typ="Abfahrt abwarten")
            self._journal_anwenden(jid, journal)

        return journal

    def ankunft_abwarten(self,
                         wartende_abfahrt: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                         abzuwartende_ankunft: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                         wartezeit: int = 0,
                         journal: JournalEntryGroup | None = None,
                         dry_run: bool = False) -> JournalEntryGroup:
        """
        Ankunft/Kreuzung/Anschluss abwarten

        Wird in folgenden Situationen angewendet:

        - Abwarten eines Anschlusszuges für Umsteigepassagiere.
        - Kreuzung auf eingleisiger Strecke.
        - Herstellung der gewünschten Zugreihenfolge.

        Ereignisse können als Ereignisse oder Fahrplanziele angegeben werden.
        In letzterem Fall wird zuerst das zugehörige Ankunftsereignis gesucht.
        Ereignisse und Ziele können als Label oder Node Data angegeben werden.

        Bemerkung: Bei Durchfahrt kann ein Zug nicht warten.
        In diesem Fall wird implizit ein Betriebshalt eingefügt.

        Args:
            wartende_abfahrt: Wartende Abfahrt (Ereignis- oder Ziel-, -Label oder -Daten)
            abzuwartende_ankunft: Abzuwartende Ankunft (Ereignis- oder Ziel-, -Label oder -Daten).
            wartezeit: Zusätzliche Wartezeit
            journal: Änderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.
                Optional, per Default wird eine neue Journalgruppe angelegt.
            dry_run: Wenn False, nur prüfen, ob Abwarten möglich ist.

        Returns:
            journal: Änderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.

        Raises:
            KeyError, ValueError
        """

        if journal is None:
            journal = JournalEntryGroup()
            journal.title = "Ankunft abwarten"
            journal.timestamp = self.anlage.simzeit_minuten

        jid = self._abwarten(journal, abzuwartende_ankunft, {'An'}, wartende_abfahrt, wartezeit)

        if not dry_run and journal.valid:
            jid = jid._replace(typ="Ankunft abwarten")
            self._journal_anwenden(jid, journal)

        return journal

    def _abwarten(self,
                  journal: JournalEntryGroup,
                  abzuwartendes_ereignis: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                  ereignis_typen: set[str],
                  wartende_abfahrt: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                  wartezeit: int,
                  ) -> JournalIDType:

        """
        Gemeinsamer Teil von Ankunft und Abfahrt abwarten
        """

        abwarten_label = self._ereignis_label_finden(abzuwartendes_ereignis, typen=ereignis_typen)
        pfad = self._halt_ereignispfad_finden(wartende_abfahrt, {'Ab'})
        if abwarten_label is None or len(pfad) < 2:
            raise ValueError("Ungültige/unvollständige Zugsangaben.")

        wartend_label = pfad[-1]
        wartend_data = self.ereignisgraph.nodes[wartend_label]
        bst = self.anlage.bahnhofgraph.find_superior(wartend_data.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})

        haltekante = self.ereignisgraph.get_edge_data(*pfad[-2:])
        if haltekante.typ == 'D':
            self._betriebshalt_statt_durchfahrt(journal, pfad[0], wartezeit)

        wartekante = (abwarten_label, pfad[-1])
        edge = EreignisGraphEdge(typ="A", zid=wartekante[1].zid, dt_fdl=wartezeit or 0, quelle='fdl')
        egj = JournalEntry(target_graph='ereignisgraph', target_node=wartekante[1])
        egj.add_edge(*wartekante, **edge)
        journal.add_entry(egj)
        journal.valid = True

        jid = JournalIDType("Abwarten", wartend_label.zid, bst)
        return jid

    def kreuzung_abwarten(self,
                          *knoten: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                          wartezeit: int = 0,
                          journal: JournalEntryGroup | None = None,
                          dry_run: bool = False) -> JournalEntryGroup:
        """
        Kreuzung abwarten

        Zwei Züge kreuzen sich an einer Ausweichstelle auf einer eingleisigen Strecke.
        Der frühere wartet auf die Ankunft des späteren.
        Die Abhängigkeit ist symmetrisch, die Züge können frühestens abfahren, wenn beide angekommen sind.

        Züge können als Ereignisse oder Fahrplanziele angegeben werden.
        Ereignisse und Ziele können als Label oder Node Data angegeben werden.
        Im Fall von Ereignissen kann jeweils das zu dem Halt oder der Durchfahrt
        gehörende Ankunfts- oder Abfahrtsereignis angegeben werden.
        Beide Ziele müssen im gleichen Bahnhof liegen.

        Bei Durchfahrt wird implizit ein Betriebshalt eingefügt.

        Args:
            knoten: Ankünfte oder Abfahrten der Züge (Ereignis- oder Ziel-, -Label oder -Daten).
                Es werden genau zwei Argumente erwartet.
            wartezeit: Zusätzliche Wartezeit
            journal: Änderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.
                Optional, per Default wird eine neue Journalgruppe angelegt.
            dry_run: Wenn False, nur prüfen, ob Abwarten möglich ist.

        Returns:
            journal: Änderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.

        Raises:
            KeyError, ValueError
        """

        if journal is None:
            journal = JournalEntryGroup()
            journal.title = "Kreuzung"
            journal.timestamp = self.anlage.simzeit_minuten

        zugpfade = [self._halt_ereignispfad_finden(k) for k in knoten]
        laengen = [len(pfad) for pfad in zugpfade]
        if min(laengen) < 2:
            raise ValueError("Ungültige/unvollständige Kreuzungsangaben.")

        for pfad in zugpfade:
            kante = self.ereignisgraph.get_edge_data(*pfad[-2:])
            if kante.typ == 'D':
                self._betriebshalt_statt_durchfahrt(journal, pfad[0], wartezeit)

        ankunft_labels = [l[0] for l in zugpfade]
        abfahrt_labels = [l[-1] for l in zugpfade]

        abfahrt_data = [self.ereignisgraph.nodes[l] for l in abfahrt_labels]
        bst = {self.anlage.bahnhofgraph.find_superior(d.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST}) for d in abfahrt_data}
        if len(bst) != 1:
            raise ValueError("Kreuzung in verschiedenen Bahnhöfen nicht möglich")

        warte_kanten = [(ankunft_labels[0], abfahrt_labels[1]), (ankunft_labels[1], abfahrt_labels[0])]
        for kante in warte_kanten:
            edge = EreignisGraphEdge(typ="A", zid=kante[1].zid, dt_fdl=wartezeit or 0, quelle='fdl')
            egj = JournalEntry(target_graph='ereignisgraph', target_node=kante[1])
            egj.add_edge(*kante, **edge)
            journal.add_entry(egj)
            journal.valid = True

        if not dry_run and journal.valid:
            items = sorted(zip(abfahrt_labels, abfahrt_data, bst), key=lambda x: x[0].zeit)
            _, jid_data, jid_bst = items[0]
            jid = JournalIDType("Kreuzung", jid_data.zid, jid_bst)
            self._journal_anwenden(jid, journal)

        return journal

    def zug_folgen(self):
        pass

    def trasse_verschieben(self):
        pass

    def _halt_ereignispfad_finden(self,
                                  ereignis_oder_ziel: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                                  ereignis_typen: set[str] | None = None,
                                  ) -> list[EreignisLabelType]:
        """
        Zu einem Halt oder Ziel gehörende Ereignisse finden

        Liefert die zu einem Halt gehörenden Ereignisse von Ankunft bis Abfahrt entlang des Zugpfads.
        Im einfachsten Fall sind dies ein Ankunfts- und ein Abfahrtsereignis.
        Im Fall von E/F/K kann der Pfad länger sein und mehr als zwei Ereignisse enthalten.
        Die Anfangs- und Endknoten können dann auch verschiedene Zugnummern aufweisen.

        Args:
            - ereignis_oder_ziel. Das Ereignis oder Ziel muss zu einem Halt oder Durchfahrt gehören.
            - ereignis_typen. Ausgangspunkt des Zugspfads.
              Wenn ereignis_oder_ziel ein Fahrziel ist, wird zuerst das Ereignis gesucht, das diesem Typ entspricht.
              Wenn ereignis_oder_ziel ein Ereignis ist, muss sein Typ einem dieser Typen entsprechen,
              sonst schlägt die Funktion fehl.
              Default: {'An', 'Ab'}.

        Returns:
            Liste von Ereignissen als Ausschnitt aus dem Zugpfad von Ankunft bis Abfahrt.
            Wenn kein geschlossenes Segment gefunden werden kann, ist die Liste leer.
        """

        if ereignis_typen is None:
            ereignis_typen = {'An', 'Ab'}

        ziel_label = self._ereignis_label_finden(ereignis_oder_ziel, ereignis_typen)
        ereignisse: list[EreignisLabelType] = []

        match ziel_label:
            case None:
                pass

            case EreignisLabelType(zid=zid, typ='An'):
                for ereignis in self.ereignisgraph.zugpfad(zid, start=ziel_label, ersatz=True, kuppeln=True):
                    ereignisse.append(ereignis)
                    if ereignis.typ == 'Ab':
                        break
                else:
                    ereignisse = []

            case EreignisLabelType(zid=zid, typ='Ab'):
                for ereignis in self.ereignisgraph.rueckpfad(zid, start=ziel_label, ersatz=True, fluegeln=True):
                    ereignisse.insert(0, ereignis)
                    if ereignis.typ == 'An':
                        break
                else:
                    ereignisse = []

        return ereignisse

    def _ereignis_label_finden(self,
                               ereignis_oder_ziel: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                               typen: set[str],
                               ) -> EreignisLabelType | None:
        """
        Ereignis zu Fahrziel oder Ereignis herausfinden

        Liefert das erste Ereignis eines Zuges, das zu den angegebenen Argumenten passt.
        Wenn das Argument ein Ereignis ist, wird es geliefert, falls es einen der angegebenen Typen hat.
        Wenn das Argument ein Fahrziel ist, wird das erste Ereignis geliefert,
        das zu diesem Ziel gehört und einen der angegebenen Typen hat.
        Anderenfalls wird None zurückgegeben.

        Hinweis: Wenn das Argument ein Ereignis ist, sucht die Methode nicht nach einem anderen Ereignistyp.

        Args:
            ereignis_oder_ziel: Folgende Argumente werden erkannt:
                - Ereignislabel: Attribute zid, zeit und typ
                - Ereignisdaten: Attribut node_id
                - Ziellabel: Attribute zid, zeit und ort
                - Zieldaten: Attribut fid

        Returns:
            Entsprechendes Ereignislabel oder None
        """

        ereignis_label: EreignisLabelType | None = None

        def _ziel_ereignis(**kwargs) -> EreignisLabelType | None:
            for _label in self.ereignisgraph.zugpfad(kwargs['zid']):
                _data = self.ereignisgraph.nodes[_label]
                if (_data.typ in typen and
                        _data.plan == kwargs['plan'] and
                        kwargs['p_an'] - 0.001 <= _data.t_plan <= kwargs['p_ab'] + 0.001):
                    return _label
            return None

        match ereignis_oder_ziel:
            case EreignisLabelType(typ=typ) if typ in typen:
                ereignis_label = ereignis_oder_ziel

            case EreignisGraphNode(node_id=node_id) if node_id.typ in typen:
                ereignis_label: EreignisLabelType = node_id

            case ZielLabelType():
                ziel_data: ZielGraphNode = self.zielgraph.nodes[ereignis_oder_ziel]
                ereignis_label = _ziel_ereignis(**ziel_data)

            case ZielGraphNode():
                ereignis_label = _ziel_ereignis(**ereignis_oder_ziel)

        return ereignis_label

    def _journal_anwenden(self, jid: JournalIDType, journal: JournalEntryGroup):
        try:
            self.journal.entries[jid].merge(journal)
        except KeyError:
            self.journal.add_entry(jid, journal)

        self._internal_update()

    def journal_bereinigen(self):
        """
        Vergangene Abhaengigkeiten bereinigen
        """

        entfernen = []
        for jid, j in self.journal.entries.items():
            jid = cast(JournalIDType, jid)
            if not self.anlage.zuggraph.has_node(jid.zid) or self.anlage.zuggraph.nodes[jid.zid].get("ausgefahren", False):
                entfernen.append(jid)
                logger.debug(f"journal_bereinigen: {jid} (zug ausgefahren)")
                continue

            for node in j.target_nodes():
                if self.ereignisgraph.has_node(node):
                    data = self.ereignisgraph.nodes[node]
                    if data.get("t_mess") is None:
                        break
                else:
                    break
            else:
                entfernen.append(jid)
                logger.debug(f"journal_bereinigen: {jid} (ereignis passiert)")
        for jid in entfernen:
            self.journal.delete_entry(jid)

    def vorzeitige_abfahrt(self,
                           target: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                           ) -> None:
        """
        Vorzeitige Abfahrt
        """

        journal = JournalEntryGroup()
        journal.title = "Vorzeitige Abfahrt"
        journal.timestamp = self.anlage.simzeit_minuten

        pfad = self._halt_ereignispfad_finden(target, ereignis_typen={'Ab'})
        if len(pfad) < 2:
            raise ValueError(f"Ungültige Ereignisangabe {target}")

        abfahrt = pfad[-1]
        abfahrt_data = self.ereignisgraph.nodes[abfahrt]
        abfahrt_bst = self.anlage.bahnhofgraph.find_superior(abfahrt_data.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})
        if not abfahrt_data.vorzeitig:
            raise ValueError("Vorzeitige Abfahrt nicht erlaubt.")

        try:
            ankunft_data = self.ereignisgraph.nodes[pfad[0]]
            ankunftszeit = ankunft_data.t_eff
        except (AttributeError, IndexError, KeyError):
            raise ValueError("Fehlende Ankunftszeit. Vorzeitige Abfahrt nicht erlaubt.")

        egj = JournalEntry(target_graph='ereignisgraph', target_node=abfahrt)
        egj.change_node(abfahrt, t_fdl=ankunftszeit)
        journal.add_entry(egj)
        journal.valid = True

        if journal.valid:
            jid = JournalIDType("Vorzeitige Abfahrt", abfahrt_data.zid, abfahrt_bst)
            self._journal_anwenden(jid, journal)
            logger.debug(f"Abfahrtszeit geändert, {jid}")

    def wartezeit_aendern(self,
                          target: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                          kante: tuple[EreignisLabelType, EreignisLabelType] | None,
                          wartezeit: float,
                          relativ: bool = False):
        """
        Wartezeit ändern

        Die Wartezeit kann geändert werden für:
        - Eingehende Abhängigkeit
        - Halt, Durchfahrt, Betriebshalt

        Args:
            target: Ereignis oder Fahrziel, dessen Abfahrtszeit beeinflusst werden soll.
                Das Ereignis wird auch zum Target (Schlüssel) des Journaleintrags.
                Wenn als Fahrziel angegeben, wird das zuerst das zugehörige Abfahrtsereignis gesucht.
            kante: Ereigniskante, deren Dauer geändert werden soll.
                Falls None, wird die Haltekante des Zuges, die zum Target führt, genommen.
                Wenn eine Anschlusskante geändert werden soll, muss diese explizit angegeben werden.
            wartezeit: Wartezeit in Minuten.
            relativ: Falls True, ist die Wartezeit relativ zu der bisherigen Zeit.

        Raises:
            ValueError: Wenn das Target-Ereignis nicht gefunden wird.
        """

        journal = JournalEntryGroup()
        journal.title = "Wartezeit ändern"
        journal.timestamp = self.anlage.simzeit_minuten

        pfad = self._halt_ereignispfad_finden(target)
        if len(pfad) < 2:
            raise ValueError(f"Ungültige Ereignisangabe {target}")
        if kante is None:
            kante: tuple[EreignisLabelType, EreignisLabelType] = (pfad[-2], pfad[-1])
        abfahrt = pfad[-1]
        abfahrt_data = self.ereignisgraph.nodes[abfahrt]
        abfahrt_bst = self.anlage.bahnhofgraph.find_superior(abfahrt_data.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})

        self._wartezeit_aendern(journal, abfahrt, kante, wartezeit, relativ=relativ)
        journal.valid = True

        if journal.valid:
            jid = JournalIDType("Wartezeit", abfahrt_data.zid, abfahrt_bst)
            self._journal_anwenden(jid, journal)
            logger.debug(f"Wartezeit geändert, {jid}")

    def _wartezeit_aendern(self,
                           journal: JournalEntryGroup,
                           target: EreignisLabelType,
                           kante: tuple[EreignisLabelType, EreignisLabelType],
                           wartezeit: float,
                           relativ: bool = False):
        """
        Wartezeit auf Kante ändern

        Setzt das `dt_fdl`-Attribut auf der gegebenen Kante entweder absolut oder relativ zum bisherigen Wert.
        Wenn kein bisheriger Wert gesetzt ist, geht die Aenderung von `dt_min` aus,
        damit eine Aenderung bemerkbar wird.

        Args:
            journal: Journal-Gruppe, in dem die Aenderung protokolliert werden soll.
            target: Target-Ereignis für das Journal.
            kante: Ereigniskante auf der die Wartezeit geändert werden soll.
            wartezeit: Wartezeit in Minuten.
            relativ: Falls True, ist die Wartezeit relativ zu der bisherigen Zeit.
        """
        eg = self.ereignisgraph
        egj = JournalEntry(target_graph='ereignisgraph', target_node=target)
        edge_data: EreignisGraphEdge = eg.edges[kante]

        if relativ:
            startwert = edge_data.get('dt_fdl', edge_data.get('dt_min', 0))
            dt = startwert + wartezeit
        else:
            dt = wartezeit

        egj.change_edge(*kante, dt_fdl=dt)
        journal.add_entry(egj)

    def abfahrt_zuruecksetzen(self,
                              target: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                              ) -> None:
        """
        Abfahrtskorrektur zurücksetzen

        Es werden alle auf das angegebene Ereignis wirkenden Korrekturen zurückgenommen.

        Args:
            target: Abfahrtsereignis.
        """

        target_label = self._ereignis_label_finden(target, {'Ab', 'An'})
        if target_label is None:
            raise ValueError(f"Ungültiger Zielknoten beim Reset: {target}")
        target_data = self.ereignisgraph.nodes[target_label]
        zid = target.zid
        bst = self.anlage.bahnhofgraph.find_superior(target_data.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})

        loeschen = set()
        for jid, j in self.journal.entries.items():
            for node in j.target_nodes():
                try:
                    node_data = self.ereignisgraph.nodes[node]
                    node_zid = node_data.zid
                    node_bst = self.anlage.bahnhofgraph.find_superior(node_data.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})
                except KeyError:
                    continue
                else:
                    if zid == node_zid and bst == node_bst:
                        loeschen.add(jid)

        for jid in loeschen:
            self.journal.delete_entry(jid)
            logger.debug(f"Korrektur gelöscht: {jid}")
        if len(loeschen) > 0:
            self._internal_update()

    def _betriebshalt_statt_durchfahrt(self,
                                       journal: JournalEntryGroup,
                                       ankunftsereignis: EreignisLabelType,
                                       wartezeit: int = 1) -> EreignisLabelType:

        """
        Betriebshalt statt Durchfahrt

        Ersetzt die Ereignisfolge `Ab1 --P--> An2 --D--> Ab2 --P--> An3` (Durchfahrt in 2)
        durch `Ab1 --P--> An2 --B--> Ab2 --P--> An3`

        Args:
            journal: Aenderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.
            ankunftsereignis: Ankunftsereignis An2 am Durchfahrtsbahnhof
            wartezeit: Voraussichtliche Wartezeit

        Returns:
            Ereignislabel des Abfahrtsknotens

        Raises:
            ValueError: Betriebshalt konnte nicht gesetzt werden.
        """

        if not isinstance(ankunftsereignis, EreignisLabelType):
            raise ValueError(f"Argument ankunftsereignis ({type(ankunftsereignis)}) ist kein Ereignislabel.")

        eg = self.ereignisgraph
        an2_label = ankunftsereignis
        ab2_label = eg.next_ereignis(an2_label)
        if ab2_label is None:
            raise ValueError(f"Kein Folgeereignis zu {an2_label} gefunden.")
        an2_node = eg.nodes[an2_label]
        ab2_node = eg.nodes[ab2_label]

        edge_alt = eg.edges[(an2_label, ab2_label)]
        if edge_alt.typ != 'D':
            raise ValueError(f"Kante {an2_label} --{edge_alt.typ}--> {ab2_label} ist keine Durchfahrt.")
        if an2_node.typ != 'An':
            raise ValueError(f"Ursprungsereignis {an2_label} ist keine Ankunft.")
        if ab2_node.typ != 'Ab':
            raise ValueError(f"Folgeereignis {ab2_label} ist keine Abfahrt.")

        halt_edge = EreignisGraphEdge()
        halt_edge.typ = 'B'
        halt_edge.quelle = 'fdl'
        halt_edge.dt_min = 0
        halt_edge.dt_max = math.inf
        halt_edge.dt_fdl = wartezeit
        halt_edge.ds = 0

        egj = JournalEntry(target_graph='ereignisgraph', target_node=an2_label)
        egj.change_edge(an2_label, ab2_label, **halt_edge)
        journal.add_entry(egj)

        zgj = JournalEntry(target_graph='zielgraph', target_node=an2_node.fid)
        zgj.change_node(an2_node.fid, typ='B')
        journal.add_entry(zgj)

        logger.debug("Betriebshalt erstellt")
        logger.debug(f"    Ankunft: {self.ereignisgraph.node_info(an2_label)}")
        logger.debug(f"    Abfahrt: {self.ereignisgraph.node_info(ab2_label)}")

        return ab2_label

    def _betriebshalt_auf_strecke(self,
                                  journal: JournalEntryGroup,
                                  vorherige_abfahrt: EreignisLabelType,
                                  gleis: BahnhofElement,
                                  ankunftszeit: float | int,
                                  wartezeit: int = 1) -> EreignisLabelType:

        """
        Betriebshalt unterwegs (Bst nicht im Fahrplan)

        Ersetzt die Ereignisfolge `Ab1 --P-> An3`
        durch `Ab1 --P--> An2 --B--> Ab2 --P--> An3`.
        Es werden zwei neue Knoten und drei neue Kanten eingefuegt.
        Die Kante von Ab1 nach An3 wird entfernt.

        Args:
            journal: Aenderungen an 'ereignisgraph' und 'zielgraph' als JournalEntry-Einträge.
            vorherige_abfahrt: Vorhergehendes Abfahrtsereignis im Ereignisgraph
            gleis: Gleis für Betriebshalt in Betriebsstellen-Notation. Muss vom Typ BahnhofElement.Typ.GL sein.
            ankunftszeit: Ankunftszeit in Minuten.
            wartezeit: Voraussichtliche Wartezeit in Minuten

        Returns:
            Ereignislabel des Abfahrtsknotens

        Raises:
            ValueError: Betriebshalt konnte nicht gesetzt werden.
        """

        if not isinstance(vorherige_abfahrt, EreignisLabelType):
            raise ValueError(f"Argument vorherige_abfahrt ({type(vorherige_abfahrt)}) ist kein Ereignislabel.")

        eg = self.ereignisgraph
        zg = self.zielgraph

        ab1_label = vorherige_abfahrt
        an3_label = eg.next_ereignis(ab1_label)

        ab1_node = eg.nodes[ab1_label]
        an3_node = eg.nodes[an3_label]
        alt_edge = eg.edges[(ab1_label, an3_label)]

        if alt_edge.typ != 'P':
            raise ValueError(f"Kante {ab1_label} --{alt_edge.typ}--> {an3_label} ist keine Planfahrt.")
        if ab1_node.typ != 'Ab':
            raise ValueError(f"Ursprungsereignis {ab1_label} ist keine Abfahrt.")
        if an3_node.typ != 'An':
            raise ValueError(f"Folgeereignis {ab1_label} ist keine Ankunft.")
        if gleis.typ != BahnhofElement.Typ.GL:
            raise ValueError(f"Ungültige Gleisbezeichnung {gleis}.")

        try:
            teiler = (ab1_node.t_plan - ankunftszeit) / (ab1_node.t_plan - an3_node.t_plan)
        except ZeroDivisionError:
            teiler = 0.5

        an2_node = copy.copy(ab1_node)
        an2_node.quelle = 'fdl'
        an2_node.typ = 'An'
        an2_node.plan = an2_node.gleis = gleis.name
        an2_node.plan_bst = an2_node.gleis_bst = gleis
        an2_node.t_plan = an2_node.zeit = ankunftszeit
        an2_node.t_mess = None
        an2_label = an2_node.node_id
        an2_node.fid = ZielLabelType(ab1_node.zid, int(an2_node.t_plan), an2_node.gleis)

        ab2_node = copy.copy(an2_node)
        ab2_node.typ = 'Ab'
        ab2_label = ab2_node.node_id

        ankunft_edge = copy.copy(alt_edge)
        ankunft_edge.quelle = 'fdl'
        try:
            ankunft_edge.dt_min = alt_edge.dt_min * teiler
        except AttributeError:
            pass
        try:
            ankunft_edge.ds = alt_edge.ds * teiler
        except AttributeError:
            pass
        ankunft_edge.dt_max = math.inf
        ankunft_edge.dt_fdl = 0

        halt_edge = copy.copy(alt_edge)
        halt_edge.typ = 'B'
        halt_edge.dt_min = 0
        halt_edge.dt_max = math.inf
        try:
            halt_edge.dt_fdl = max(alt_edge.dt_fdl, wartezeit)
        except AttributeError:
            halt_edge.dt_fdl = wartezeit
        halt_edge.ds = 0

        abfahrt_edge = copy.copy(alt_edge)
        abfahrt_edge.dt_min = alt_edge.dt_min * (1. - teiler)
        try:
            abfahrt_edge.ds = alt_edge.ds * (1. - teiler)
        except AttributeError:
            pass
        abfahrt_edge.dt_max = math.inf
        abfahrt_edge.dt_fdl = 0

        egj = JournalEntry(target_graph='ereignisgraph', target_node=ab2_label)
        egj.add_node(ab2_label, **ab2_node)
        egj.add_node(an2_label, **an2_node)
        egj.add_edge(ab1_label, an2_label, **ankunft_edge)
        egj.add_edge(an2_label, ab2_label, **halt_edge)
        egj.add_edge(ab2_label, an3_label, **abfahrt_edge)
        egj.remove_edge(ab1_label, an3_label)
        journal.add_entry(egj)

        ziel1 = zg.nodes[ab1_node.fid]
        ziel3 = zg.nodes[an3_node.fid]
        ziel2 = ZielGraphNode()
        ziel2.fid = an2_node.fid
        ziel2.zid = an2_node.zid
        ziel2.typ = 'B'
        ziel2.plan = ziel2.gleis = gleis.name
        ziel2.p_an = an2_node.t_plan
        ziel2.p_ab = ab2_node.t_plan
        ziel2.flags = ""
        ziel2.status = ""
        ziel2.lokwechsel = None
        ziel2.lokumlauf = False

        edge12 = ZielGraphEdge()
        edge12.typ = 'P'
        edge23 = copy.copy(edge12)

        zgj = JournalEntry(target_graph='zielgraph', target_node=an2_node.fid)
        zgj.add_node(ziel2.fid, **ziel2)
        zgj.add_edge(ziel1.fid, ziel2.fid, **edge12)
        zgj.add_edge(ziel2.fid, ziel3.fid, **edge23)
        zgj.remove_edge(ziel1.fid, ziel3.fid)
        journal.add_entry(zgj)

        logger.debug("Betriebshalt erstellt")
        logger.debug(f"    Ankunft: {self.ereignisgraph.node_info(an2_label)}")
        logger.debug(f"    Abfahrt: {self.ereignisgraph.node_info(ab2_label)}")
        logger.debug(f"    vorher:  {self.ereignisgraph.node_info(vorherige_abfahrt)}")

        return ab2_label

    def betriebshalt_einfuegen(self,
                               neuer_halt: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                               kante: tuple[EreignisLabelType, EreignisLabelType] | None,
                               gleis: BahnhofElement | None,
                               ankunftszeit: float | int | None,
                               wartezeit: int = 1,
                               journal: JournalEntryGroup | None = None,
                               dry_run: bool = False) -> JournalEntryGroup:
        """
        Betriebshalt einfügen

        Wenn das angegebene Fahrziel/Ereignis eine Durchfahrt bezeichnet,
        wird die Durchfahrt in einen Betriebshalt umgewandelt.
        Ansonsten wird ein neues Fahrziel eingefügt.

        Die Funktion prüft nicht, ob die Betriebsstelle auf dem Weg des Zugs liegt!

        Unterstützte Fälle:
            1. vorheriges_ziel bezeichnet ein Abfahrtsereignis oder ein Fahrziel mit Durchfahrt.
                gleis gehört zu der Betriebsstelle des Ereignisses bzw. Ziels.
                Die Durchfahrt wird in einen Betriebshalt umgewandelt.
            2. vorheriges_ziel bezeichnet ein Abfahrtsereignis oder ein Fahrziel mit Halt oder Durchfahrt.
                gleis gehört zu einer Betriebsstelle, die im Fahrplan des Zuges _nicht_ vorkommt.
                Der Betriebshalt wird als neues Fahrziel eingefügt.

        Args:
            neuer_halt: Ereignis oder Fahrziel, das zum Betriebshalt wird oder dem Betriebshalt vorangeht.
            kante: Fahrplanabschnitt (Abfahrt, Ankunft) im Ereignisgraph, in dem der Betriebshalt eingefügt wird.
                Nicht nötig, wenn `neuer_halt` eine bestehende Durchfahrt bezeichnet.
            gleis: Gleis für Betriebshalt in Betriebsstellen-Notation. Muss vom Typ BahnhofElement.Typ.GL sein.
                Nicht nötig, wenn `neuer_halt` eine bestehende Durchfahrt bezeichnet.
            ankunftszeit: Ankunftszeit in Minuten.
                Nicht nötig, wenn `neuer_halt` eine bestehende Durchfahrt bezeichnet.
            wartezeit: Wartezeit in Minuten
            journal: Bestehende JournalEntryGroup zu der die Änderungen hinzugefügt werden.
                Per Default erstellt die Funktion eine neue Gruppe.
            dry_run: Falls True, werden die notwendigen Änderungen berechnet und als JournalEntryGroup zurückgeliefert.
                Falls False (default), werden die Änderungen ausserdem gleich angewendet.

        Returns:
            JournalEntryGroup mit den gemachten bzw. erforderlichen Aenderungen.
            Bei dry_run = False wurden diese bereits auf die dispo-Graphen angewendet.

        Raises:
            ValueError: Wenn die Angaben ungenügend sind.
        """

        if journal is None:
            journal = JournalEntryGroup()
            journal.title = "Betriebshalt"
            journal.timestamp = self.anlage.simzeit_minuten
            journal.valid = True

        halt_pfad = self._halt_ereignispfad_finden(neuer_halt)
        if len(halt_pfad) == 2:
            ankunft_label = halt_pfad[0]
            abfahrt_label = halt_pfad[-1]
            ankunft_node = cast(EreignisGraphNode, self.ereignisgraph.nodes[ankunft_label])
            gleis = ankunft_node.plan_bst
        elif len(halt_pfad) == 0 and kante is not None:
            abfahrt_label = kante[0]
            ankunft_label = kante[1]
        else:
            raise ValueError("Betriebshalt nicht möglich.")
        if gleis is None:
            raise ValueError("Gleisangabe fehlt.")

        abfahrt_node = cast(EreignisGraphNode, self.ereignisgraph.nodes[abfahrt_label])
        abfahrt_bst = self.anlage.bahnhofgraph.find_superior(abfahrt_node.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})
        halt_bst = self.anlage.bahnhofgraph.find_superior(gleis, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})

        if abfahrt_bst == halt_bst:
            abfahrt_label = self._betriebshalt_statt_durchfahrt(journal, ankunft_label, wartezeit)
        else:
            if ankunftszeit is None:
                raise ValueError("Ankunftszeit fehlt.")
            abfahrt_label = self._betriebshalt_auf_strecke(journal, abfahrt_label, gleis, ankunftszeit, wartezeit)

        if not dry_run and journal.valid:
            jid = JournalIDType(typ="Betriebshalt", zid=abfahrt_label.zid, bst=halt_bst)
            self._journal_anwenden(jid, journal)

        return journal

    def betriebshalt_loeschen(self,
                              betriebshalt: EreignisLabelType | EreignisGraphNode | ZielLabelType | ZielGraphNode,
                              ) -> None:
        """
        Betriebshalt aus Ereignisgraph löschen

        Der Betriebshalt wird aus dem Dispojournal gelöscht.
        Der Ereignisgraph wird direkt nicht verändert und muss neu aufgebaut werden.

        Args:
            betriebshalt: Zum Betriebshalt gehöriges Ankunfts- oder Abfahrtsereignis oder Ziel.

        Raises:
            KeyError: Betriebshalt nicht gefunden.
        """

        pfad = self._halt_ereignispfad_finden(betriebshalt)
        if len(pfad) < 2:
            raise ValueError(f"Ungültige Referenz {betriebshalt} für Betriebshalt")
        ankunft_label, abfahrt_label = pfad[0], pfad[-1]
        abfahrt_node = self.ereignisgraph.nodes[abfahrt_label]
        bst = self.anlage.bahnhofgraph.find_superior(abfahrt_node.plan_bst, {BahnhofElement.Typ.BF, BahnhofElement.Typ.ANST})
        jid = JournalIDType(typ="Betriebshalt", zid=abfahrt_label.zid, bst=bst)
        self.journal.delete_entry(jid)
        logger.debug(f"Betriebshalt gelöscht: {jid}")
        self._internal_update()

    def bst_verbinden(self):
        pass

    def bst_umbenennen(self):
        pass

    def bst_erstellen(self):
        pass

    def linie_aufbrechen(self):
        pass

    def linie_verbinden(self):
        pass
