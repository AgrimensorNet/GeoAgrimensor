"""Processing Provider do Geo Agrimensor."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingProvider

from .algorithms.definir_src_utm import DefinirSrcUtmAlgorithm
from .algorithms.dividir_poligonos import DividirPoligonosAlgorithm
from .algorithms.geoxyz import GeoXYZAlgorithm
from .algorithms.importar_pontos import ImportarPontosAlgorithm
from .algorithms.medir_camadas import MedirCamadasAlgorithm
from .algorithms.memorial_descritivo import MemorialDescritivoAlgorithm


class GeoAgrimensorProvider(QgsProcessingProvider):
    """Disponibiliza os algoritmos autorizados do plugin."""

    def __init__(
        self,
        iface=None,
        abrir_geoxyz=None,
        registrar_medicao=None,
        abrir_memorial=None,
    ):
        super().__init__()
        self.iface = iface
        self.abrir_geoxyz = abrir_geoxyz
        self.registrar_medicao = registrar_medicao
        self.abrir_memorial = abrir_memorial

    def id(self):
        return "geo_agrimensor"

    def name(self):
        return "Geo Agrimensor"

    def longName(self):
        return "Geo Agrimensor by Agrimensor.net"

    def icon(self):
        caminho = Path(__file__).parent / "icons" / "importar_pontos.svg"
        return QIcon(str(caminho))

    def loadAlgorithms(self):
        self.addAlgorithm(ImportarPontosAlgorithm())
        self.addAlgorithm(DefinirSrcUtmAlgorithm(self.iface))
        self.addAlgorithm(GeoXYZAlgorithm(self.abrir_geoxyz))
        self.addAlgorithm(
            MedirCamadasAlgorithm(self.iface, self.registrar_medicao)
        )
        self.addAlgorithm(DividirPoligonosAlgorithm())
        self.addAlgorithm(MemorialDescritivoAlgorithm(self.abrir_memorial))
