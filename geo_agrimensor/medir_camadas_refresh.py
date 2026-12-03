"""Atualiza modelos QGIS para campos virtuais dependentes da geometria."""

from qgis.core import (
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextUtils,
)

from .medir_camadas import PROPRIEDADE_RAIZ


class MedicaoVirtualFieldRefresher:
    """Gerencia conexões pontuais, sem alterar atributos persistentes."""

    def __init__(self, project):
        self.project = project
        self._conexoes = {}
        self._iniciado = False

    def start(self):
        if self._iniciado:
            return
        self._iniciado = True
        self.project.layersAdded.connect(self._camadas_adicionadas)
        self.project.layersWillBeRemoved.connect(self._camadas_removidas)
        for camada in self.project.mapLayers().values():
            self.register_layer(camada)

    def stop(self):
        if self._iniciado:
            try:
                self.project.layersAdded.disconnect(self._camadas_adicionadas)
                self.project.layersWillBeRemoved.disconnect(self._camadas_removidas)
            except (TypeError, RuntimeError):
                pass
        for layer_id in list(self._conexoes):
            self.unregister_layer(layer_id)
        self._iniciado = False

    def connection_count(self):
        return len(self._conexoes)

    def _camadas_adicionadas(self, camadas):
        for camada in camadas:
            self.register_layer(camada)

    def _camadas_removidas(self, layer_ids):
        for layer_id in layer_ids:
            self.unregister_layer(layer_id)

    @staticmethod
    def _nomes_campos_gerenciados(camada):
        nomes = []
        for metodo in ("utm", "elip", "sgl"):
            for grandeza in ("area", "perim", "comp"):
                nome = str(
                    camada.customProperty(
                        f"{PROPRIEDADE_RAIZ}/{metodo}/{grandeza}_field", ""
                    )
                )
                if nome and nome not in nomes:
                    nomes.append(nome)
        return nomes

    def register_layer(self, camada):
        if camada is None or not hasattr(camada, "geometryChanged"):
            return False
        nomes = self._nomes_campos_gerenciados(camada)
        if not nomes:
            return False
        layer_id = camada.id()
        if layer_id in self._conexoes:
            return False

        dirty = set()

        def geometry_changed(fid, geometry, layer=camada):
            dirty.add(fid)
            self._refresh_feature(layer, fid, geometry)

        def feature_added(fid, layer=camada):
            dirty.add(fid)
            self._refresh_feature(layer, fid)

        def finish_changes(layer=camada):
            for fid in tuple(dirty):
                self._refresh_feature(layer, fid)
            dirty.clear()

        camada.geometryChanged.connect(geometry_changed)
        camada.featureAdded.connect(feature_added)
        camada.afterCommitChanges.connect(finish_changes)
        camada.afterRollBack.connect(finish_changes)
        self._conexoes[layer_id] = (
            camada,
            geometry_changed,
            feature_added,
            finish_changes,
            dirty,
        )
        return True

    def unregister_layer(self, layer_or_id):
        layer_id = layer_or_id if isinstance(layer_or_id, str) else layer_or_id.id()
        conexao = self._conexoes.pop(layer_id, None)
        if conexao is None:
            return False
        camada, geometry_changed, feature_added, finish_changes, _ = conexao
        try:
            camada.geometryChanged.disconnect(geometry_changed)
            camada.featureAdded.disconnect(feature_added)
            camada.afterCommitChanges.disconnect(finish_changes)
            camada.afterRollBack.disconnect(finish_changes)
        except (TypeError, RuntimeError):
            pass
        return True

    def _refresh_feature(self, camada, fid, geometry=None):
        feicao = camada.getFeature(fid)
        if not feicao.isValid():
            return
        if geometry is not None:
            feicao.setGeometry(geometry)
        contexto = QgsExpressionContext()
        contexto.appendScopes(
            QgsExpressionContextUtils.globalProjectLayerScopes(camada)
        )
        contexto.setFeature(feicao)
        for nome in self._nomes_campos_gerenciados(camada):
            indice = camada.fields().indexOf(nome)
            if indice < 0:
                continue
            texto_expressao = camada.expressionField(indice)
            if not texto_expressao:
                continue
            expressao = QgsExpression(texto_expressao)
            valor = expressao.evaluate(contexto)
            if expressao.hasEvalError():
                valor = None
            camada.attributeValueChanged.emit(fid, indice, valor)
