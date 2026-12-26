"""Processing Provider do Geo Agrimensor."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import QgsProcessingProvider

from .edicoes import ID_PROVEDOR, IDENTIFICADOR_LAYOUTS, IDENTIFICADOR_MEMORIAL, carregar_componente


_APRESENTACAO = {
    ID_PROVEDOR: ("Geo Agrimensor", "importar_pontos.svg"),
    IDENTIFICADOR_LAYOUTS: ("Geo Agrimensor Layouts", "modelos_impressao.svg"),
    IDENTIFICADOR_MEMORIAL: ("Geo Agrimensor Memoriais", "memorial_descritivo.svg"),
}


class GeoAgrimensorProvider(QgsProcessingProvider):
    """Disponibiliza os algoritmos autorizados do plugin."""

    def __init__(self, ferramentas, argumentos, *, id_provedor=ID_PROVEDOR, edicao="completo"):
        super().__init__()
        self._id_provedor = id_provedor
        self.edicao = edicao
        # Resolve missing components before entering Qt's Processing callbacks.
        self._algoritmos = tuple(
            (
                carregar_componente(
                    ferramenta, f"algorithms.{ferramenta.id}", ferramenta.classe_algoritmo
                ),
                argumentos.get(ferramenta.id, ()),
            )
            for ferramenta in ferramentas if ferramenta.classe_algoritmo is not None
        )

    def id(self):
        return self._id_provedor

    def name(self):
        return _APRESENTACAO[self.id()][0]

    def longName(self):
        return f"{self.name()} — Desenvolvido por Wermison Sousa"

    def icon(self):
        icone = _APRESENTACAO[self.id()][1]
        caminho = Path(__file__).parent / "icons" / icone
        return QIcon(str(caminho))

    def loadAlgorithms(self):
        for algoritmo, argumentos in self._algoritmos:
            self.addAlgorithm(algoritmo(*argumentos))
