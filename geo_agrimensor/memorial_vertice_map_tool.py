"""Seleção de um vértice do Memorial no mapa do QGIS."""

import math

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QCursor
from qgis.core import QgsCoordinateTransform, QgsCsException, QgsPointXY, QgsWkbTypes
from qgis.gui import QgsMapTool, QgsRubberBand

from .memorial_descritivo import ErroMemorialDescritivo


class MemorialVerticeMapTool(QgsMapTool):
    """Usa a tolerância em pixels do GeoXYZ sobre os vértices já extraídos."""

    tolerancia_pixels = 8

    def __init__(self, canvas, vertices, crs_origem, contexto, concluir):
        super().__init__(canvas)
        self._concluir = concluir
        self.setCursor(QCursor(Qt.CrossCursor))
        destino = canvas.mapSettings().destinationCrs()
        if not destino.isValid():
            raise ErroMemorialDescritivo("O SRC do mapa não está definido.")
        transformacao = QgsCoordinateTransform(crs_origem, destino, contexto)
        try:
            self._pontos = tuple(
                (v.indice_original, transformacao.transform(QgsPointXY(v.x, v.y)))
                for v in vertices
            )
        except QgsCsException as erro:
            raise ErroMemorialDescritivo("Não foi possível projetar os vértices no mapa.") from erro
        if not all(math.isfinite(p.x()) and math.isfinite(p.y()) for _, p in self._pontos):
            raise ErroMemorialDescritivo("Há vértices fora da projeção do mapa.")

        self._vertices = self._destaque(canvas, QColor("#0070c0"), 9)
        self._cursor = self._destaque(canvas, QColor("#ff9400"), 16)
        for i, (_, ponto) in enumerate(self._pontos):
            self._vertices.addPoint(ponto, i == len(self._pontos) - 1)

    @staticmethod
    def _destaque(canvas, cor, tamanho):
        destaque = QgsRubberBand(canvas, QgsWkbTypes.PointGeometry)
        destaque.setIcon(QgsRubberBand.ICON_CIRCLE)
        destaque.setIconSize(tamanho)
        destaque.setStrokeColor(cor)
        destaque.setFillColor(QColor(255, 255, 255, 180))
        destaque.setWidth(2)
        return destaque

    def _mais_proximo(self, posicao):
        mapa_pixel = self.canvas().mapSettings().mapToPixel()
        melhor = None
        menor = self.tolerancia_pixels**2
        for indice, ponto in self._pontos:
            pixel = mapa_pixel.transform(ponto)
            distancia = (pixel.x() - posicao.x())**2 + (pixel.y() - posicao.y())**2
            if distancia <= menor and (melhor is None or distancia < menor):
                menor = distancia
                melhor = indice, ponto
        return melhor

    def canvasMoveEvent(self, event):
        self._cursor.reset(QgsWkbTypes.PointGeometry)
        alvo = self._mais_proximo(event.pos())
        if alvo is not None:
            self._cursor.addPoint(alvo[1])

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            alvo = self._mais_proximo(event.pos())
            if alvo is not None:
                self._concluir(alvo[0])

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.accept()
            self._concluir(None)
        else:
            super().keyPressEvent(event)

    def retirar_destaques(self):
        for destaque in (self._vertices, self._cursor):
            destaque.hide()
            self.canvas().scene().removeItem(destaque)
            sip.delete(destaque)
        self._vertices = self._cursor = None
