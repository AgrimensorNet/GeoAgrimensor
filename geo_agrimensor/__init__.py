"""Ponto de entrada do plugin Geo Agrimensor."""


def classFactory(iface):
    """Cria a instância do plugin solicitada pelo QGIS."""
    from .plugin import GeoAgrimensorPlugin

    return GeoAgrimensorPlugin(iface)
