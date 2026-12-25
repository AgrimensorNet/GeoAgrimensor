"""Algoritmo Processing para medição cartesiana/UTM de camadas."""

from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterEnum,
    QgsProcessingParameterMultipleLayers,
    QgsProcessingParameterNumber,
    QgsVectorLayer,
    QgsWkbTypes,
)

from ..medir_camadas import (
    ErroMedicaoCamadas,
    converter_area,
    converter_distancia,
    aplicar_plano_camadas_dinamicas,
    formatar_medicao,
    preparar_plano_camadas_dinamicas,
)


class MedirCamadasAlgorithm(QgsProcessingAlgorithm):
    """Mede linhas e polígonos e apresenta os resultados no Log."""

    CAMADAS = "CAMADAS"
    UNIDADE_DISTANCIA = "UNIDADE_DISTANCIA"
    UNIDADE_AREA = "UNIDADE_AREA"
    PRECISAO = "PRECISAO"
    METODO = "METODO"
    ROTULOS = "ROTULOS"
    SUBSTITUIR_ROTULAGEM = "SUBSTITUIR_ROTULAGEM"
    SUBSTITUIR_CAMPOS = "SUBSTITUIR_CAMPOS"

    DISTANCIAS = (
        ("Metros (m)", "m"),
        ("Quilômetros (km)", "km"),
        ("Centímetros (cm)", "cm"),
        ("Milímetros (mm)", "mm"),
        ("Pés (ft)", "ft"),
    )
    AREAS = (
        ("Metros quadrados (m²)", "m2"),
        ("Hectares (ha)", "ha"),
        ("Quilômetros quadrados (km²)", "km2"),
        ("Acres (ac)", "ac"),
    )

    def __init__(self, iface=None, registrar_camada=None):
        super().__init__()
        self.iface = iface
        self.registrar_camada = registrar_camada

    def name(self):
        return "medir_camadas"

    def displayName(self):
        return "Medir Camadas"

    def group(self):
        return "GeoTools"

    def groupId(self):
        return "geotools"

    def shortHelpString(self):
        return (
            "Calcula comprimento de linhas e área/perímetro de polígonos "
            "pelos métodos Cartesiano / UTM, Elipsoidal (GRS80) ou "
            "SGL — Padrão INCRA. O método SGL utiliza automaticamente os "
            "valores Z dos vértices e pressupõe que sejam alturas elipsoidais "
            "em metros. "
            "Os resultados são apresentados no Log e em campos virtuais. "
            "Por padrão, campos de medição existentes com o mesmo nome são "
            "substituídos pelos campos virtuais dinâmicos; valores materializados "
            "nesses campos são descartados. Chaves, campos protegidos, campos de "
            "junção e outros atributos não são substituídos."
        )

    def icon(self):
        caminho = Path(__file__).parents[1] / "icons" / "medir_camadas.svg"
        return QIcon(str(caminho))

    def createInstance(self):
        return MedirCamadasAlgorithm(self.iface, self.registrar_camada)

    def flags(self):
        return super().flags() | QgsProcessingAlgorithm.FlagNoThreading

    def initAlgorithm(self, config=None):
        padrao = None
        if self.iface is not None and hasattr(self.iface, "activeLayer"):
            ativa = self.iface.activeLayer()
            if isinstance(ativa, QgsVectorLayer) and ativa.geometryType() in (
                QgsWkbTypes.LineGeometry,
                QgsWkbTypes.PolygonGeometry,
            ):
                padrao = [ativa]
        self.addParameter(
            QgsProcessingParameterMultipleLayers(
                self.CAMADAS,
                "Camadas",
                QgsProcessing.TypeVectorAnyGeometry,
                defaultValue=padrao,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.UNIDADE_DISTANCIA,
                "Unidade de distância",
                options=[rotulo for rotulo, _ in self.DISTANCIAS],
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.UNIDADE_AREA,
                "Unidade de área",
                options=[rotulo for rotulo, _ in self.AREAS],
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.PRECISAO,
                "Precisão decimal",
                QgsProcessingParameterNumber.Integer,
                defaultValue=4,
                minValue=0,
                maxValue=12,
            )
        )
        self.addParameter(
            QgsProcessingParameterEnum(
                self.METODO,
                "Método de cálculo",
                options=["Cartesiano / UTM", "Elipsoidal", "SGL — Padrão INCRA"],
                defaultValue=0,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.ROTULOS,
                "Criar rótulos automáticos com buffer",
                defaultValue=True,
            )
        )
        substituir = QgsProcessingParameterBoolean(
            self.SUBSTITUIR_ROTULAGEM,
            "Confirmo substituir rotulagem existente não gerenciada",
            defaultValue=False,
        )
        substituir.setFlags(
            substituir.flags() | QgsProcessingParameterDefinition.FlagAdvanced
        )
        self.addParameter(substituir)
        substituir_campos = QgsProcessingParameterBoolean(
            self.SUBSTITUIR_CAMPOS,
            "Substituir campos de medição existentes",
            defaultValue=True,
        )
        substituir_campos.setFlags(
            substituir_campos.flags()
            | QgsProcessingParameterDefinition.FlagAdvanced
        )
        self.addParameter(substituir_campos)

    def processAlgorithm(self, parameters, context, feedback):
        camadas = self.parameterAsLayerList(parameters, self.CAMADAS, context)
        if not camadas:
            raise QgsProcessingException("Selecione uma ou mais camadas.")
        unidade_distancia = self.DISTANCIAS[
            self.parameterAsEnum(parameters, self.UNIDADE_DISTANCIA, context)
        ][1]
        unidade_area = self.AREAS[
            self.parameterAsEnum(parameters, self.UNIDADE_AREA, context)
        ][1]
        precisao = self.parameterAsInt(parameters, self.PRECISAO, context)
        criar_rotulos = self.parameterAsBool(parameters, self.ROTULOS, context)
        substituir_rotulagem = self.parameterAsBool(
            parameters, self.SUBSTITUIR_ROTULAGEM, context
        )
        substituir_campos = self.parameterAsBool(
            parameters, self.SUBSTITUIR_CAMPOS, context
        )
        metodo = ("utm", "elip", "sgl")[
            self.parameterAsEnum(parameters, self.METODO, context)
        ]

        try:
            planos = preparar_plano_camadas_dinamicas(
                camadas,
                unidade_distancia,
                unidade_area,
                precisao,
                criar_rotulos,
                substituir_rotulagem,
                metodo,
                substituir_campos_existentes=substituir_campos,
            )
            resumos = aplicar_plano_camadas_dinamicas(planos)
            if self.registrar_camada is not None:
                for plano in planos:
                    self.registrar_camada(plano.camada)
        except ErroMedicaoCamadas as erro:
            raise QgsProcessingException(str(erro)) from erro

        for resumo in resumos:
            feedback.pushInfo(resumo)
        for plano in planos:
            resultado = plano.resultado
            feedback.pushInfo(f"Camada: {resultado.nome_camada}")
            if resultado.metodo == "sgl":
                feedback.pushInfo("Método: SGL — Padrão INCRA")
                feedback.pushInfo("Referencial: SIRGAS 2000; elipsoide: GRS80")
                feedback.pushInfo("Altura: valores Z dos vértices (elipsoidais, em metros)")
            elif resultado.metodo == "elip":
                feedback.pushInfo("Método: Elipsoidal")
                feedback.pushInfo(f"Elipsoide: {resultado.elipsoide}")
                feedback.pushInfo(
                    f"SRC de origem: {resultado.crs_calculo.authid()} — "
                    f"{resultado.crs_calculo.description()}"
                )
            else:
                feedback.pushInfo("Método: Cartesiano / UTM")
                feedback.pushInfo(
                    f"SRC de cálculo: {resultado.crs_calculo.authid()} — "
                    f"{resultado.crs_calculo.description()}"
                )
            for medicao in resultado.medicoes:
                if resultado.tipo_geometria == "poligono":
                    area = formatar_medicao(
                        converter_area(medicao.area_m2, unidade_area), precisao
                    )
                    perimetro = formatar_medicao(
                        converter_distancia(
                            medicao.perimetro_m, unidade_distancia
                        ),
                        precisao,
                    )
                    feedback.pushInfo(
                        f"Feição {medicao.feature_id}: área={area} {unidade_area}; "
                        f"perímetro={perimetro} {unidade_distancia}"
                    )
                else:
                    comprimento = formatar_medicao(
                        converter_distancia(
                            medicao.comprimento_m, unidade_distancia
                        ),
                        precisao,
                    )
                    feedback.pushInfo(
                        f"Feição {medicao.feature_id}: comprimento={comprimento} "
                        f"{unidade_distancia}"
                    )
        return {}
