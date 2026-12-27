import datetime
import logging
import json
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping

import networkx as nx
import numpy as np

from stskit.plugin.stsobj import ZugDetails, FahrplanZeile, Ereignis, time_to_seconds
from stskit.dispo.anlage import Anlage
from stskit.utils.export import JSONEncoder


logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


class FahrzeitAuswertung:
    """
    Auswertungsklasse für fahrzeiten zwischen gleisen.

    messdaten werden per gleis hinzugefügt, können aber auch per gruppe ausgewertet werden.
    die gruppenzuordnung muss vor den daten definiert werden.
    """

    def __init__(self):
        self.gleis_zeiten = nx.DiGraph()
        self.bahnhof_zeiten = nx.DiGraph()
        self.gruppen: Dict[str, str] = {}

    def set_koordinaten(self, koordinaten: Mapping[str, Iterable[str]]) -> None:
        self.gruppen = {}
        for gruppe, gleise in koordinaten.items():
            for gleis in gleise:
                self.gruppen[gleis] = gruppe

    def add_fahrzeit(self, zug: ZugDetails, start: str, ziel: str, fahrzeit: float) -> None:
        """
        Fahrzeit-Messpunkt zur Statistik hinzufügen.

        Args:
            zug: ZugDetails Objekt
            start: Name eines Bahnsteig- oder Einfahrtsgleises
            ziel: Name eines Bahnsteig- oder Ausfahrtsgleises
            fahrzeit: In Sekunden

        Returns:
            None
        """

        try:
            self._add_edge_stats(self.bahnhof_zeiten, self.gruppen[start], self.gruppen[ziel], fahrzeit)
            self._add_edge_stats(self.gleis_zeiten, start, ziel, fahrzeit)
            logger.debug(f"add_fahrzeit({zug.name}, {start}, {ziel}, {fahrzeit})")
        except KeyError:
            logger.debug(f"add_fahrzeit: fehlende gruppenzuordnung für {start} oder {ziel}")

    @staticmethod
    def _add_edge_stats(g: nx.Graph, u: Any, v: Any, wert: float) -> Dict[str, Any]:
        """
        Neue Messung zu Statistikattributen einer Kante addieren

        Args:
            g: Graph
            u: Startknoten
            v: Zielknoten
            wert: Messwert

        Returns:
            Aktualisierter attribut-dict
        """
        try:
            d = g.edges[u, v]
        except KeyError:
            d = {'min': wert, 'max': wert, 'sum': wert, 'sum2': wert**2, 'count': 1}
        else:
            d['min'] = min(d['min'], wert)
            d['max'] = max(d['max'], wert)
            d['sum'] = d['sum'] + wert
            d['sum2'] = d['sum2'] + wert ** 2
            d['count'] = d['count'] + 1

        d['avg'] = d['sum'] / d['count']
        d['sdev'] = np.sqrt(d['sum2'] / d['count'] - d['avg'] ** 2)

        g.add_edge(u, v, **d)
        return d

    def report(self):
        if logger.isEnabledFor(logging.INFO):
            try:
                d = {'gleis_zeiten': dict(nx.node_link_data(self.gleis_zeiten, edges="edges")),
                     'bahnhof_zeiten': dict(nx.node_link_data(self.bahnhof_zeiten, edges="edges"))}
                p = Path.home() / r".stskit" / "auswertung.json"
                with open(p, "w", encoding='utf-8') as fp:
                    json.dump(d, fp, sort_keys=True, indent=4, cls=JSONEncoder)
            except AttributeError:
                pass

    def get_fahrzeit(self, start: str, ziel: str) -> float:
        """
        Durchschnittliche Fahrzeit zwischen zwei Gleisen oder Gruppen auslesen

        Die Fahrzeit wird als Mittelwert der über add_fahrzeit erfassten Einzelmessungen ermittelt.
        Wenn entsprechende Daten vorhanden sind, wird die Fahrzeit zwischen Gleisen ausgegeben.
        Ansonsten wird die Fahrzeit zwischen den entsprechenden Gruppen ausgegeben.
        Gleisnamen werden dabei anhand self.gruppen übersetzt.
        Start und Ziel müssen nicht nebeneinander liegen.
        Jedoch müssen die Teilstrecken lückenlos erfasst worden sein.

        Args:
            start: Gleis- oder Gruppenname
            ziel: Gleis- oder Gruppenname

        Returns:
            Mittlere gemessene Fahrzeit zwischen Start und Ziel in Sekunden.
            numpy.nan, wenn keine passende Verbindung gefunden wurde.
        """

        fahrzeiten = []
        fahrzeiten.extend(self._get_graph_fahrzeit(self.gleis_zeiten, start, ziel))

        try:
            start_bahnhof = self.gruppen[start]
            ziel_bahnhof = self.gruppen[ziel]
        except KeyError:
            pass
        else:
            fahrzeiten.extend(self._get_graph_fahrzeit(self.bahnhof_zeiten, start_bahnhof, ziel_bahnhof))

        return min(fahrzeiten, default=np.nan)

    @staticmethod
    def _get_graph_fahrzeit(graph, start, ziel):
        """
        Fahrzeit aus einem Graphen auslesen.

        Die Fahrzeit wird aus dem 'avg'-Attribut der Kante im Graphen ausgelesen.
        Die Methode gibt eine Liste von bis zu drei Werten aus:
        1. direkte Kante zwischen Start und Ziel,
        2. direkte Kante zwischen Ziel und Start (Rückweg),
        3. Summe über den kürzesten Pfad.

        Args:
            graph: Dies muss einer der eigenen Graphen gleis_zeiten oder bahnhof_zeiten sein
                (oder ein kompatibler Graph).
            start: Startgleis bzw. Startbahnhof
            ziel: Zielgleis bzw. Zielbahnhof

        Returns:
            Liste von Fahrzeiten in Sekunden
        """

        result = []

        try:
            result.append(graph[start][ziel]['avg'])
        except KeyError:
            pass

        try:
            result.append(graph[ziel][start]['avg'])
        except KeyError:
            pass

        try:
            ud = graph.to_undirected(as_view=True)
            p = nx.shortest_path(ud, start, ziel, 'avg')
            s = 0
            for u, v in zip(p[:-1], p[1:]):
                s = s + graph[u][v]['avg']
        except (nx.NetworkXException, KeyError):
            pass
        else:
            result.append(s)

        return result


class ZugAuswertung:
    """
    Zugdaten für die auswertung.

    das objekt verwaltet den aktuellen status der züge
    anhand einer periodischen abfrage und von ereignismeldungen.

    die attribute verspaetung, sichtbar, amgleis entsprechen dem letzten bekannten zustand.
    die attribute gleis und plangleis zeigen das nächste ziel oder sind leer,
    wenn der zug auf die ausfahrt zufährt.

    im "fahrplan" der züge wird nicht der plan,
    sondern die effektiv gefahrene strecke mit den ankunfts- und abfahrtszeiten,
    den effektiven ein- und ausfahrten,
    sowie von signalhalten geführt.
    der grund (ereignisart) für einen fahrplaneintrag steht im hinweistext-feld.

    bemerkungen:
    - züge, die den namen wechseln haben entweder keine einfahrt oder keine ausfahrt.
      der namenswechsel wird durch das "E"-flag angezeigt.
    """

    def __init__(self):
        self.zugliste: Dict[int, ZugDetails] = dict()

    def zuege_uebernehmen(self, zuege: Iterable[ZugDetails]):
        """
        züge in interne liste kopieren.

        bereits vorhandene züge werden aktualisiert,
        unbekannte werde in die liste aufgenommen.
        der fahrplan wird nicht übernommen.

        :param zuege:
        :return:
        """
        for zug in zuege:
            try:
                mein_zug = self.zugliste[zug.zid]
            except KeyError:
                mein_zug = ZugDetails()
                mein_zug.zid = zug.zid
                mein_zug.name = zug.name
                mein_zug.von = zug.von.replace("Gleis ", "") if zug.von else ""
                mein_zug.nach = zug.nach.replace("Gleis ", "") if zug.nach else ""
                self.zugliste[mein_zug.zid] = mein_zug

            mein_zug.gleis = zug.gleis
            mein_zug.plangleis = zug.plangleis
            mein_zug.verspaetung = zug.verspaetung
            mein_zug.amgleis = zug.amgleis
            mein_zug.sichtbar = zug.sichtbar

    def ereignis_uebernehmen(self, ereignis: Ereignis) -> None:
        """
        Ereignis verarbeiten.

        Wenn der zug in der zugliste steht,
        wird das ereignis zuerst an eine der speziellen ereignismethoden übergeben
        und dann der zug-status (verspaetung, sichtbar, gleis, plangleis, amgleis)
        anhand der ereignisdaten aktualisiert.

        Args:
            ereignis:
        """
        try:
            zug = self.zugliste[ereignis.zid]
        except KeyError:
            pass
        else:
            zug.verspaetung = ereignis.verspaetung
            zug.sichtbar = ereignis.sichtbar
            try:
                getattr(self, ereignis.art)(zug, ereignis)
            except AttributeError:
                pass
            zug.gleis = ereignis.gleis
            zug.plangleis = ereignis.plangleis
            zug.amgleis = ereignis.amgleis

    def einfahrt(self, zug: ZugDetails, ereignis: Ereignis):
        """
        Einfahrt verarbeiten.

        Fügt eine neue zeile mit dem einfahrtsgleis (zug.von) und der ereigniszeit in den fahrplan.

        Args:
            zug:
            ereignis:
        """
        fpz = FahrplanZeile(zug)
        fpz.gleis = zug.von
        fpz.plan = zug.von
        fpz.flags = "D"
        fpz.hinweistext = "einfahrt"
        fpz.an = fpz.ab = ereignis.zeit.time()
        zug.fahrplan.append(fpz)

    def ausfahrt(self, zug: ZugDetails, ereignis: Ereignis):
        """
        Ausfahrt verarbeiten.

        Fügt eine neue zeile mit dem ausfahrtsgleis (zug.nach) und der ereigniszeit in den fahrplan.

        Args:
            zug:
            ereignis:
        """
        fpz = FahrplanZeile(zug)
        fpz.gleis = zug.nach
        fpz.plan = zug.nach
        fpz.flags = "D"
        fpz.hinweistext = "ausfahrt"
        fpz.an = fpz.ab = ereignis.zeit.time()
        zug.fahrplan.append(fpz)
        zug.sichtbar = False

    def ankunft(self, zug: ZugDetails, ereignis: Ereignis):
        """
        Ankunft verarbeiten.

        Fügt eine neue zeile mit dem letzten zugziel und der ereigniszeit in den fahrplan.
        Bemerkungen:
        - durchfahrten erzeugen nur ein ankunftsereignis. das ereignis.gleis zeigt dann schon das nächste ziel.
        Wir müssen das gleis deshalb aus dem zug-objekt auslesen.
        - züge, die den namen wechseln werden daran erkannt, dass das zielgleis gleich heisst wie das "nach".
        Das "E"-flag wird gesetzt, und "sichtbar" wird falsch.

        Args:
            zug:
            ereignis:
        """
        fpz = FahrplanZeile(zug)
        fpz.gleis = zug.gleis
        fpz.plan = zug.gleis
        if zug.gleis == zug.nach:
            fpz.flags = "E"
            zug.sichtbar = False
        else:
            fpz.flags = ""
        fpz.hinweistext = "ankunft"
        fpz.an = fpz.ab = ereignis.zeit.time()
        zug.fahrplan.append(fpz)

    def abfahrt(self, zug: ZugDetails, ereignis: Ereignis):
        """
        Abfahrt verarbeiten.

        Aktualisiert die abfahrtszeit der letzten fahrplanzeile.
        Bemerkungen:
        - abfahrtsereignisse entstehen, sobald der zug abfahrbereit (amgleis) ist.
        Bei abfahrt ist amgleis falsch, und gleis zeigt das nächste ziel an.
        - durchfahrten erzeugen nur ein ankunfts- aber kein abfahrtsereignis!
        - züge, die den namen gewechselt haben, haben ein leeres "von".
        Diese koennen im moment nicht verarbeitet werden.

        Args:
            zug:
            ereignis:
        """
        try:
            fpz = zug.fahrplan[-1]
        except IndexError:
            # todo: zug hat namen gewechselt
            # problem: die ereignismeldung zeigt das "von"-gleis nicht an.
            pass
        else:
            if fpz.gleis == zug.gleis:
                fpz.hinweistext = "abfahrt"
                fpz.ab = ereignis.zeit.time()

    def rothalt(self, zug: ZugDetails, ereignis: Ereignis):
        """
        Rothalt verarbeiten.

        Fügt eine neue zeile ohne zugziel in den fahrplan.
        Bemerkungen:
        - wir können nicht wissen, wo der zug genau steht.
        - das ereignis.gleis zeigt das nächste ziel.

        Args:
            zug:
            ereignis:
        """
        fpz = FahrplanZeile(zug)
        fpz.gleis = ""
        fpz.plan = ""
        fpz.flags = ""
        fpz.hinweistext = "rothalt"
        fpz.an = fpz.ab = ereignis.zeit.time()
        zug.fahrplan.append(fpz)

    def wurdegruen(self, zug: ZugDetails, ereignis: Ereignis):
        """
        Wurdegruen verarbeiten.

        Trägt die abfahrtszeit in die letzte fahrplanzeile ein (wenn diese ein rothalt ist).

        Args:
            zug:
            ereignis:
        """
        try:
            fpz = zug.fahrplan[-1]
            if fpz.hinweistext == 'rothalt':
                fpz.ab = ereignis.zeit.time()
        except IndexError:
            pass


class Auswertung:
    def __init__(self, config: Anlage):
        self.config: Anlage = config
        self.fahrzeiten: FahrzeitAuswertung = FahrzeitAuswertung()
        self.zuege: ZugAuswertung = ZugAuswertung()
        self._update_koordinaten()

    def _update_koordinaten(self):
        bahnhoefe = {bahnhof: self.config.bahnhofgraph.bahnhofgleise(bahnhof)
                     for bahnhof in self.config.bahnhofgraph.bahnhoefe()}
        anschluesse = {anschluss: self.config.bahnhofgraph.anschlussgleise(anschluss)
                       for anschluss in self.config.bahnhofgraph.anschlussstellen()}
        wegpunkte = {**bahnhoefe, **anschluesse}
        self.fahrzeiten.set_koordinaten(wegpunkte)

    def zuege_uebernehmen(self, zuege: Iterable[ZugDetails]):
        """
        Neue zugdaten und fahrpläne übernehmen.

        Kann mehrmals aufgerufen werden. nur neue züge werden übernommen.

        Args:
            zuege:
        """

        self.zuege.zuege_uebernehmen(zuege)

    def ereignis_uebernehmen(self, ereignis: Ereignis):
        """
        Daten von einem ereignis in die datenbank aufnehmen.

        Ereignisarten:
        {'einfahrt', 'ankunft', 'abfahrt', 'ausfahrt', 'rothalt', 'wurdegruen', 'kuppeln', 'fluegeln'}

        Args:
            ereignis:
        """

        self.zuege.ereignis_uebernehmen(ereignis)

        if ereignis.art in {'ankunft', 'ausfahrt'}:
            try:
                zug = self.zuege.zugliste[ereignis.zid]
            except KeyError:
                pass
            else:
                self.fahrzeit_auswerten(zug)
                self.rotzeit_auswerten(zug)

    def fahrzeit_auswerten(self, zug: ZugDetails):
        """
        Fahrzeit zum letzten halt auswerten.

        Diese funktion berechnet die fahrzeit zum letzten ankunftsereignis.
        Etwaige haltezeiten (auch ausserplanmässige) werden nicht eingerechnet.

        Args:
            zug:
        """

        try:
            ziel = zug.fahrplan[-1]
            start = zug.fahrplan[-2]
        except IndexError:
            return

        if start.ab is not None and ziel.an is not None:
            ab = time_to_seconds(start.ab)
            an = time_to_seconds(ziel.an)
            strecke = an - ab
            if strecke < 0:
                strecke += 24 * 60 * 60
            if start.gleis and not zug.ist_rangierfahrt:
                self.fahrzeiten.add_fahrzeit(zug, start.gleis, ziel.gleis, strecke)

    def fahrzeit_schaetzen(self, zug: str, start: str, ziel: str) -> float:
        """
        Fahrzeit eines zuges von start zu ziel abschätzen.

        Args:
            zug: Zugname
            start: Name des startpunkts (einfahrt oder bahnsteig)
            ziel: Name des zielpunkts (ausfahrt oder bahnsteig)

        Returns:
            Geschätzte fahrzeit in sekunden, oder None, falls eine schätzung unmöglich ist.
        """

        return self.fahrzeiten.get_fahrzeit(start, ziel)

    def rotzeit_auswerten(self, zug: ZugDetails):
        """
        Rotzeit berechnen.

        Berechnet die gesamte zeit, die der zug vor einem roten signal gestanden ist.
        Das resultat wird als timedelta in das extra hinzugefügte attribut 'rotzeit' des ZugDetails geschrieben.
        Ausserdem wird die zeit in sekunden als funktionsergebnis zurückgegeben.

        Args:
            zug:

        Returns:
            Rotzeit in sekunden
        """
        gesamt = 0
        for fpz in zug.fahrplan:
            if fpz.hinweistext == "rothalt":
                if fpz.ab is not None and fpz.an is not None:
                    zeit = time_to_seconds(fpz.ab) - time_to_seconds(fpz.an)
                    if zeit < 0:
                        zeit += 24 * 60 * 60
                    gesamt += zeit

        zug.rotzeit = datetime.timedelta(seconds=gesamt)
        return gesamt
