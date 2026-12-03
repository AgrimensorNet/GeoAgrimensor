"""Função de expressão elipsoidal do Geo Agrimensor."""

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsExpression,
    QgsExpressionFunction,
    QgsGeometry,
    QgsProject,
)

from .medir_camadas import ErroMedicaoCamadas, medir_geometria_elipsoidal
from .medir_camadas_sgl import ErroMedicaoSgl, medir_geometria_sgl


NOME_FUNCAO_ELIPSOIDAL = "geo_agrimensor_elip_measure"
NOME_FUNCAO_SGL = "geo_agrimensor_sgl_measure"


class GeoAgrimensorElipMeasureFunction(QgsExpressionFunction):
    """Mede uma geometria com GRS80, sem herdar elipsoide do projeto."""

    def __init__(self):
        super().__init__(
            NOME_FUNCAO_ELIPSOIDAL,
            3,
            "Geo Agrimensor",
            "Mede área, perímetro ou comprimento no elipsoide GRS80.",
            handlesNull=True,
        )

    def func(self, values, context, parent, node):
        geometria, definicao_crs, grandeza = values
        if geometria is None or definicao_crs is None or grandeza is None:
            return None
        if not isinstance(geometria, QgsGeometry):
            return None
        if geometria.isNull() or geometria.isEmpty() or not geometria.isGeosValid():
            return None
        crs = QgsCoordinateReferenceSystem(str(definicao_crs))
        try:
            return medir_geometria_elipsoidal(
                geometria,
                crs,
                str(grandeza),
                QgsProject.instance().transformContext(),
            )
        except ErroMedicaoCamadas as erro:
            if parent is not None:
                parent.setEvalErrorString(str(erro))
            return None


class GeoAgrimensorSglMeasureFunction(QgsExpressionFunction):
    """Mede com as equações SGL oficiais e parâmetros persistidos na expressão."""

    def __init__(self):
        super().__init__(
            NOME_FUNCAO_SGL,
            5,
            "Geo Agrimensor",
            "Mede área ou distância horizontal pelo método SGL do INCRA.",
            handlesNull=True,
        )

    def func(self, values, context, parent, node):
        geometria, definicao_crs, grandeza, origem_altura, altura = values
        if not isinstance(geometria, QgsGeometry):
            return None
        crs = QgsCoordinateReferenceSystem(str(definicao_crs))
        try:
            resultado = medir_geometria_sgl(
                geometria,
                crs,
                str(grandeza),
                str(origem_altura),
                None if altura is None else float(altura),
                QgsProject.instance().transformContext(),
            )
            return resultado.area_m2 if str(grandeza) == "area" else resultado.distancia_m
        except (ErroMedicaoSgl, TypeError, ValueError) as erro:
            if parent is not None:
                parent.setEvalErrorString(str(erro))
            return None


_FUNCAO = None
_FUNCAO_SGL = None


def registrar_funcao_elipsoidal():
    global _FUNCAO, _FUNCAO_SGL
    if _FUNCAO is not None and _FUNCAO_SGL is not None:
        return True
    if QgsExpression.functionIndex(NOME_FUNCAO_ELIPSOIDAL) >= 0:
        return False
    funcao = GeoAgrimensorElipMeasureFunction()
    if not QgsExpression.registerFunction(funcao, False):
        return False
    _FUNCAO = funcao
    if QgsExpression.functionIndex(NOME_FUNCAO_SGL) < 0:
        funcao_sgl = GeoAgrimensorSglMeasureFunction()
        if not QgsExpression.registerFunction(funcao_sgl, False):
            QgsExpression.unregisterFunction(NOME_FUNCAO_ELIPSOIDAL)
            _FUNCAO = None
            return False
        _FUNCAO_SGL = funcao_sgl
    return True


def remover_funcao_elipsoidal():
    global _FUNCAO, _FUNCAO_SGL
    if _FUNCAO is None:
        return False
    removida = QgsExpression.unregisterFunction(NOME_FUNCAO_ELIPSOIDAL)
    if _FUNCAO_SGL is not None:
        QgsExpression.unregisterFunction(NOME_FUNCAO_SGL)
        _FUNCAO_SGL = None
    _FUNCAO = None
    return removida
