"""Ferramenta nativa de mapa para alternar a seleção de pontos do GeoXYZ."""

import math

from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtGui import QCursor
from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeatureRequest,
    QgsProject,
    QgsRectangle,
)
from qgis.gui import QgsMapTool


class GeoXYZSelectionMapTool(QgsMapTool):
    """Seleciona o Point/PointZ mais próximo do clique, em pixels."""

    def __init__(self, canvas, layer, finalizar_callback, tolerancia_pixels=8):
        super().__init__(canvas)
        self.canvas = canvas
        self.layer = layer
        self.finalizar_callback = finalizar_callback
        self.tolerancia_pixels = tolerancia_pixels
        self.setCursor(QCursor(Qt.CursorShape.CrossCursor))

    def canvasReleaseEvent(self, event):
        self.alternar_ponto_em_pixel(event.pos().x(), event.pos().y())

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            event.accept()
            self.finalizar_callback()
            return
        super().keyPressEvent(event)

    def alternar_ponto_em_pixel(self, x, y):
        """Alterna a feiçã mais próxima e retorna seu ID, ou None."""
        if self.layer is None or not self.layer.isValid():
            return None
        mapa_crs = self.canvas.mapSettings().destinationCrs()
        camada_crs = self.layer.crs()
        if not mapa_crs.isValid() or not camada_crs.isValid():
            return None

        canto_a = self.toMapCoordinates(
            QPoint(x - self.tolerancia_pixels, y - self.tolerancia_pixels)
        )
        canto_b = self.toMapCoordinates(
            QPoint(x + self.tolerancia_pixels, y + self.tolerancia_pixels)
        )
        retangulo_mapa = QgsRectangle(canto_a, canto_b)
        contexto = QgsProject.instance().transformContext()
        try:
            mapa_para_camada = QgsCoordinateTransform(
                mapa_crs, camada_crs, contexto
            )
            camada_para_mapa = QgsCoordinateTransform(
                camada_crs, mapa_crs, contexto
            )
            retangulo_camada = mapa_para_camada.transformBoundingBox(
                retangulo_mapa
            )
        except QgsCsException:
            return None

        melhor_id = None
        melhor_distancia = math.inf
        map_to_pixel = self.canvas.mapSettings().mapToPixel()
        requisicao = QgsFeatureRequest().setFilterRect(retangulo_camada)
        for feicao in self.layer.getFeatures(requisicao):
            geometria = feicao.geometry()
            if geometria.isNull() or geometria.isEmpty():
                continue
            if geometria.wkbType() not in (Qgis.WkbType.Point, Qgis.WkbType.PointZ):
                continue
            ponto = geometria.constGet()
            try:
                ponto_mapa = camada_para_mapa.transform(ponto.x(), ponto.y())
            except QgsCsException:
                continue
            pixel = map_to_pixel.transform(ponto_mapa)
            distancia = (pixel.x() - x) ** 2 + (pixel.y() - y) ** 2
            if distancia <= self.tolerancia_pixels**2 and distancia < melhor_distancia:
                melhor_distancia = distancia
                melhor_id = feicao.id()

        if melhor_id is None:
            return None
        if melhor_id in self.layer.selectedFeatureIds():
            self.layer.deselect(melhor_id)
        else:
            self.layer.select(melhor_id)
        return melhor_id
