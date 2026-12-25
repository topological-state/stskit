import os
from collections import UserDict
from collections.abc import Mapping
import json
from jsonschema import validate, ValidationError
import logging
from pathlib import Path
import sys
from typing import Any, cast

from stskit.model.bahnhofgraph import BahnhofGraph, BahnhofElement
from stskit.utils.export import json_object_hook

logger = logging.getLogger(__name__)


class Config(UserDict):
    """
    Konfiguration

    Das Konfigurationsobjekt ist im wesentlichen ein Dictionary mit dem gleichen Schema wie die JSON-Datei, Version 3.
    Es stellt zudem Methoden und Properties bereit, die den Umgang mit den Daten vereinfachen,
    insbesondere einen Import aus Version 2.
    """

    def __init__(self, _dict=None, /, **kwargs):
        super().__init__(dict=_dict, **kwargs)
        self.loaded_from: Path | None = None
        self._bahnhofelemente = {}
        self.schema_path: Path | None = None
        self.schema: dict | None = None

    def load(self, path: Path, aid: int | None = None) -> None:
        """
        Load a configuration file.

        The method can load configuration files according to schema versions 2 and 3.
        It first probes the schema version and delegates the loading to the `load_v2` or `load_v3` method.

        The method can check that the Anlagen-ID matches the expected value.
        If the IDs do not match, an error is logged and the method returns without changing the data.

        Args:
            path: File path of the configuration file.
            aid: Anlagen-ID to check for.

        Returns:
            None

        Raises:
            OSError: If the file cannot be opened.
            JSONDecodeError(ValueError): If the file content is not valid JSON.
        """

        with open(path, 'r', encoding='utf-8') as fp:
            d = json.load(fp)

        if '_version' not in d:
            d['_version'] = 1
            logger.warning(f"Konfigurationsdatei {path} ohne Versionsangabe, nehme 1 an.")

        if aid is not None and d['_aid'] != aid:
            logger.error(f"Inkompatible Anlangen-ID {d['_aid']} statt {aid}.")
            return

        if d['_version'] == 2:
            self.load_v2(path)
        elif d['_version'] == 3:
            self.load_v3(path)
        else:
            logger.error(f"Inkompatible Konfigurationsdatei {path}, wird ignoriert.")

    def save(self, path: Path) -> None:
        """
        Save the configuration to a JSON file.

        Only schema version 3 is supported.

        Args:
            path: File path.

        Returns:
            None
        """
        self.save_v3(path)

    def load_v2(self, path: Path) -> None:
        """
        Load a configuration file in version 2 format.

        Args:
            path: JSON file path.

        Returns:
            None
        """
        with open(path, 'r', encoding='utf-8') as fp:
            d = json.load(fp, object_hook=json_object_hook)

        self.import_v2(d)
        self.loaded_from = path
        logger.info("Konfiguration geladen. Version 2.")

    def load_v3(self, path: Path) -> None:
        """
        Load a configuration file in version 3 format.

        Args:
            path: JSON file path.

        Returns:
            None
        """

        schema_path = self.schema_path or Path(__file__).parent.parent / 'schema' / 'config.schema3.json'
        with open(schema_path, 'r', encoding='utf-8') as fp:
            self.schema = schema = json.load(fp)
            self.schema_path = schema_path
        with open(path, 'r', encoding='utf-8') as fp:
            data = json.load(fp)

        try:
            validate(data, schema=schema)
        except ValidationError as e:
            logger.error(e)
            print(f"Fehlerhafte Konfigurationsdatei {path}: {e}", file=sys.stderr)
        else:
            self.clear()
            self.update(data)
            self.loaded_from = path
            logger.info(f"Konfiguration geladen. "
                        f"Version {self.get('_version')}, "
                        f"Anlage {self.get('_aid')}, "
                        f"Build {self.get('_build')}, "
                        f"Name {self.get('_name')}, "
                        f"Region {self.get('_region')}")

    def sort_config[T](self, data: T) -> T:
        """
        Recursively sort configuration data alphabetically.
        
        Dictionaries are sorted by key. Lists are sorted only if they contain
        dictionaries with a 'name' key.

        Args:
            data: Configuration data to sort

        Returns:
            Sorted configuration data
        """
        if isinstance(data, dict):
            # Sort dictionary by keys
            typed_data = cast(dict[str, Any], data)
            sorted_dict: dict[str, Any] = {}
            for key in sorted(typed_data.keys()):
                sorted_dict[key] = self.sort_config(typed_data[key])
            return cast(T, sorted_dict)
        elif isinstance(data, list):
            # Check if all items in the list are dictionaries with a 'name' key
            if data and isinstance(data[0], dict) and 'name' in data[0]:
                # Sort list of dictionaries by name
                sorted_list = sorted([self.sort_config(item) for item in data],
                                     key=lambda x: x.get('name', ''))
                return cast(T, sorted_list)
            else:
                # For other lists, sort recursively but don't sort by name
                sorted_list = [self.sort_config(item) for item in data]
                return cast(T, sorted_list)
        else:
            # For simple values (string, int, bool, None), return as is
            return data

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, Config):
            return self.sort_config(self.data) == self.sort_config(other.data)
        return False

    def save_v3(self, path: Path) -> None:
        """
        Save configuration data in JSON format (schema version 3).

        The function essentially produces a JSON dump of the configuration data,
        which complies with schema version 3 if the configuration data are structured according to the schema.

        The configuration data is sorted before saving to ensure consistent ordering.
        The function does not perform any validation.

        Args:
            path: Destination path.

        Returns:
            None
        """
        self.data['_version'] = 3
        data = dict(self.data)
        if 'dict' in data:
            logger.debug("'dict' Element in Konfiguration.")
            del data['dict']
        sorted_data = self.sort_config(data)
        with open(path, "w", encoding='utf-8') as fp:
            json.dump(sorted_data, fp, indent=2, ensure_ascii=False)

    def import_v2(self, d: Mapping) -> None:
        """
        Load configuration data from schema version 2.

        Args:
            d: Dictionary with configuration data according to schema 2.

        Returns:
            None
        """

        def _find_sektor(gleis: str, sektoren_gleise: dict) -> str | None:
            for bahnsteig, gleise in sektoren_gleise.items():
                if gleis in gleise:
                    return bahnsteig
            else:
                return None

        def _find_bahnhofelement(_name: str) -> BahnhofElement | None:
            if (_be := BahnhofElement(BahnhofElement.Typ.ANST, _name)) in elemente:
                return _be
            elif (_be := BahnhofElement(BahnhofElement.Typ.BF, _name)) in elemente:
                return _be
            else:
                return None

        gleis_konfig = {}
        try:
            sektoren = d['sektoren']
        except KeyError:
            logger.info("Fehlende Sektoren-Konfiguration")
            sektoren = {}

        try:
            for bft, gleise in d['bahnsteiggruppen'].items():
                bf = bft
                for gl in gleise:
                    if bf not in gleis_konfig:
                        gleis_konfig[bf] = {bft: {}}
                    bs = _find_sektor(gl, sektoren)
                    if not bs:
                        bs = gl
                    try:
                        gleis_konfig[bf][bft][bs].add(gl)
                    except KeyError:
                        gleis_konfig[bf][bft][bs] = {gl}
        except KeyError:
            logger.info("Fehlende Bahnsteiggruppen-Konfiguration")

        try:
            anschluss_konfig = d['anschlussgruppen']
        except KeyError:
            logger.info("Fehlende Anschlussgruppen-Konfiguration")
            anschluss_konfig = {}

        self.clear()
        self.data["default"] = False

        elemente = {}
        for bf, bf_dict in gleis_konfig.items():
            for bft, bft_dict in bf_dict.items():
                for bs, bs_set in bft_dict.items():
                    for gl in bs_set:
                        elemente[BahnhofElement(BahnhofElement.Typ.BF, bf)] = {"name": bf, "typ": BahnhofElement.Typ.BF, "sichtbar": True, "flags": "", "auto": False}
                        elemente[BahnhofElement(BahnhofElement.Typ.BFT, bft)] = {"name": bft, "typ": BahnhofElement.Typ.BFT, "stamm": bf, "sichtbar": True, "flags": "", "auto": False}
                        elemente[BahnhofElement(BahnhofElement.Typ.BS, bs)] = {"name": bs, "typ": BahnhofElement.Typ.BS, "stamm": bft, "sichtbar": True, "flags": "", "auto": False}
                        elemente[BahnhofElement(BahnhofElement.Typ.GL, gl)] = {"name": gl, "typ": BahnhofElement.Typ.GL, "stamm": bs, "sichtbar": True, "flags": "", "auto": False}

        for anst, anst_set in anschluss_konfig.items():
            for agl in anst_set:
                elemente[BahnhofElement(BahnhofElement.Typ.ANST, anst)] = {"name": anst, "typ": BahnhofElement.Typ.ANST, "sichtbar": True, "flags": "", "auto": False}
                elemente[BahnhofElement(BahnhofElement.Typ.AGL, agl)] = {"name": agl, "typ": BahnhofElement.Typ.AGL, "stamm": anst, "sichtbar": True, "flags": "", "auto": False}

        self.data['elemente'] = elemente.values()

        strecken = {}
        try:
            hauptstrecke = d['hauptstrecke']
        except KeyError:
            logger.info("Keine Hauptstrecke konfiguriert")
            hauptstrecke = ""

        try:
            for name, strecke in d['strecken'].items():
                if not name:
                    continue
                stations = []
                for st in strecke:
                    if be := _find_bahnhofelement(st):
                        stations.append(str(be))
                strecken[name] = {"name": name, "ordnung": 1 if name == hauptstrecke else 9, "stationen": stations}
        except KeyError:
            logger.info("Fehlende Streckenkonfiguration")
        else:
            self.data['strecken'] = strecken.values()

        try:
            markierungen = d['streckenmarkierung']
        except KeyError:
            logger.info("Keine Streckenmarkierungen konfiguriert")
            markierungen = []

        streckenmarkierung = {}
        for markierung in markierungen:
            try:
                station1 = _find_bahnhofelement(markierung[0])
                station2 = _find_bahnhofelement(markierung[1])
                flags = markierung[2]
            except IndexError:
                pass
            else:
                if station1 and station2 and flags:
                    streckenmarkierung[(station1, station2)] = {"station1": str(station1), "station2": str(station2), "flags": flags}
        self.data['streckenmarkierung'] = streckenmarkierung.values()

        try:
            self.data['zugschema'] = d['zugschema']
        except KeyError:
            logger.info("Keine Zugschema konfiguriert")

    def has_manual_entry(self) -> bool:
        """
        Check if any configuration entry was manually modified (auto=False).
        
        Returns:
            bool: True if any auto flag is False, False otherwise
        """
        # the 'default' flag is currently not properly implemented
        # if not self.get('default', True):
        #    return True
            
        for element in self.get('elemente', []):
            if element.get('auto') is False:
                return True
                    
        for strecke in self.get('strecken', []):
            if strecke.get('auto') is False:
                return True

        if self.get('streckenmarkierungen', []):
            return True
                    
        return False

def sort_config_files(directory: os.PathLike) -> list[Path]:
    directory = Path(directory)
    output = []
    for p in directory.glob('*.json'):
        config = Config()
        config.load(p)
        if '_version' in config.data and config.data['_version'] >= 3:
            config.save(p)
            output.append(p)
    return output

def merge_config_files(
        input_dir: os.PathLike,
        output_dir: os.PathLike,
    ) -> list[Path]:
    """
    Merges new configuration files from the input directory into the output directory.

    A configuration file is merged, i.e. copied to the output directory if:

        - It has a version number of 3 or higher.
        - It's time stamp is newer than the corresponding file in the output directory.
        - It contains manual changes.

    This function can be used to update the configuration examples distributed with the source code
    from a user's configuration files, or vice versa.

    Args:
        input_dir: Directory containing the configuration files to merge.
        output_dir: Directory where the merged configuration files will be saved.

    Returns:
        List of changed files.
    """
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    changed_files = []

    for p in input_dir.glob('*.json'):
        if not p.stem.isdigit():
            continue
        q = output_dir / p.name
        if q.is_file() and p.stat().st_mtime <= q.stat().st_mtime:
            continue
        config = Config()
        config.load(p)
        if '_version' in config.data and config.data['_version'] >= 3:
            if config.has_manual_entry():
                config.save(q)
                changed_files.append(q)

    return changed_files
