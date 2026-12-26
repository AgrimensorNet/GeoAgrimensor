"""Algoritmos Processing do Geo Agrimensor."""


from qgis.core import QgsProcessingAlgorithm


class GeoToolsAlgorithm(QgsProcessingAlgorithm):
    """A edição gratuita apresenta as ferramentas diretamente sob o provedor."""

    def _sem_grupo(self):
        provider = self.provider()
        return provider is not None and getattr(provider, "edicao", None) == "free"

    def _titulo_processing(self, numero, titulo):
        return f"{numero:02d}. {titulo}" if self._sem_grupo() else titulo

    def group(self):
        return "" if self._sem_grupo() else "GeoTools"

    def groupId(self):
        return "" if self._sem_grupo() else "geotools"
