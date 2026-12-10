"""Processing Provider do Geo Agrimensor."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingProvider

from .edicoes import ID_PROVEDOR, carregar_componente


class GeoAgrimensorProvider(QgsProcessingProvider):
    """Disponibiliza os algoritmos autorizados do plugin."""

    def __init__(self, ferramentas, argumentos):
        super().__init__()
        # Resolve missing components before entering Qt's Processing callbacks.
        self._algoritmos = tuple(
            (
                carregar_componente(
                    ferramenta, f"algorithms.{ferramenta.id}", ferramenta.classe_algoritmo
                ),
                argumentos.get(ferramenta.id, ()),
            )
            for ferramenta in ferramentas
        )

    def id(self):
        return ID_PROVEDOR

    def name(self):
        return "Geo Agrimensor"

    def longName(self):
        return "Geo Agrimensor by Agrimensor.net"

    def icon(self):
        caminho = Path(__file__).parent / "icons" / "importar_pontos.svg"
        return QIcon(str(caminho))

    def loadAlgorithms(self):
        for algoritmo, argumentos in self._algoritmos:
            self.addAlgorithm(algoritmo(*argumentos))
