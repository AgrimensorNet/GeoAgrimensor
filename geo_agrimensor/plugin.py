"""Ciclo de vida, menu e barra de ferramentas do Geo Agrimensor."""

from pathlib import Path

from qgis import processing
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import QAction, QMenu, QToolBar, QToolButton
from qgis.gui import QgsProjectionSelectionDialog
from qgis.core import (
    QgsApplication, QgsProcessing, QgsProcessingContext, QgsProcessingException,
    QgsProcessingFeedback, QgsProject, QgsVectorLayer,
)

from .edicoes import (
    EDICAO_PADRAO, ID_PROVEDOR, IDENTIFICADOR_LAYOUTS, IDENTIFICADOR_MEMORIAL,
    PROVEDORES_INDEPENDENTES,
    carregar_componente, ferramentas_da_edicao,
)
from .provider import GeoAgrimensorProvider


IMPORTAR_KML_ALGORITHM_ID = f"{ID_PROVEDOR}:importar_kml"
IMPORTAR_PONTOS_ALGORITHM_ID = f"{ID_PROVEDOR}:importar_pontos"
MEDIR_CAMADAS_ALGORITHM_ID = f"{ID_PROVEDOR}:medir_camadas"
DIVIDIR_POLIGONOS_ALGORITHM_ID = f"{ID_PROVEDOR}:dividir_poligonos"


class GeoAgrimensorPlugin:
    """Registra o provider e os pontos de acesso gráficos autorizados."""

    def __init__(self, iface, *, edicao=EDICAO_PADRAO):
        self.iface = iface
        self.edicao = edicao
        self.ferramentas = ferramentas_da_edicao(edicao)
        self._id_provedor = PROVEDORES_INDEPENDENTES.get(edicao, ID_PROVEDOR)
        self._tipos_dialogo = {}
        self._acoes = []
        self.provider = None
        self.action_youtube = None
        self.action_importar_pontos = None
        self.action_importar_kml = None
        self.action_extrair_selecao = None
        self.action_extrair_outro_src = None
        self.action_definir_utm = None
        self.action_geoxyz = None
        self.action_medir_camadas = None
        self.action_dividir_poligonos = None
        self.action_memorial_descritivo = None
        self.action_modelos_impressao = None
        self.geoxyz_dialog = None
        self.memorial_descritivo_dialog = None
        self.modelos_impressao_dialog = None
        self.medicao_refresher = None
        self.funcao_elipsoidal_registrada = False
        self.toolbar = None
        self.menu = None
        self.menu_geotools = None

    def initGui(self):
        if self.provider is not None:
            return
        registro = QgsApplication.processingRegistry()
        existente = registro.providerById(self._id_provedor)
        if existente is not None:
            if self._id_provedor != ID_PROVEDOR:
                raise RuntimeError(f"O {existente.name()} já está ativo neste perfil.")
            raise RuntimeError(
                "Já há uma edição do Geo Agrimensor ativa neste perfil. "
                "Desative a edição que está em uso antes de ativar outra."
            )

        argumentos = {
            "definir_src_utm": (self.iface,),
            "geoxyz": (self._abrir_geoxyz,),
            "extrair_selecao": (self._extrair_selecao if self.iface is not None else None,),
            "medir_camadas": (self.iface, self._registrar_camada_medicao),
            "memorial_descritivo": (self._abrir_memorial_descritivo if self.iface is not None else None,),
            "modelos_impressao": (self._abrir_modelos_impressao if self.iface is not None else None,),
        }
        tipos_dialogo = {
            ferramenta.id: carregar_componente(ferramenta, *ferramenta.dialogo)
            for ferramenta in self.ferramentas if ferramenta.dialogo
        }
        provider = GeoAgrimensorProvider(
            self.ferramentas, argumentos, id_provedor=self._id_provedor, edicao=self.edicao
        )
        if not registro.addProvider(provider):
            raise RuntimeError(f"Não foi possível registrar o provedor Processing do {provider.name()}.")
        self.provider = provider
        self._tipos_dialogo = tipos_dialogo
        try:
            if any(f.id == "medir_camadas" for f in self.ferramentas):
                from .medir_camadas_expression import registrar_funcao_elipsoidal
                from .medir_camadas_refresh import MedicaoVirtualFieldRefresher

                self.funcao_elipsoidal_registrada = registrar_funcao_elipsoidal()
                self.medicao_refresher = MedicaoVirtualFieldRefresher(QgsProject.instance())
                self.medicao_refresher.start()
            if self.iface is not None:
                self._registrar_interface()
        except Exception:
            self.unload()
            raise

    def _registrar_interface(self):
        janela = self.iface.mainWindow()
        pasta_icones = Path(__file__).parent / "icons"
        independente = self._id_provedor != ID_PROVEDOR
        prefixos = {IDENTIFICADOR_LAYOUTS: "GeoLayouts", IDENTIFICADOR_MEMORIAL: "GeoMemorial"}
        prefixo = prefixos.get(self._id_provedor, self.provider.name().replace(" ", ""))
        self.toolbar = QToolBar(self.provider.name(), janela)
        self.toolbar.setObjectName(f"{prefixo}Toolbar")
        janela.addToolBar(self.toolbar)
        self.menu = QMenu(self.provider.name(), janela.menuBar())
        self.menu.setObjectName(f"{prefixo}Menu")
        janela.menuBar().addMenu(self.menu)
        self.menu_geotools = self.menu if independente else self.menu.addMenu("GeoTools")

        for ferramenta in self.ferramentas:
            icone = QIcon(str(pasta_icones / f"{ferramenta.id}.svg"))
            acao = QAction(icone, ferramenta.titulo, janela)
            acao.setObjectName(f"{prefixo}{ferramenta.nome_objeto}Action")
            acao.setToolTip(ferramenta.tooltip or ferramenta.titulo)
            metodo = getattr(self, ferramenta.metodo)
            atributo = f"action_{ferramenta.sufixo_acao}"
            setattr(self, atributo, acao)
            self._acoes.append((atributo, acao, metodo))
            acao.triggered.connect(metodo)
            self.toolbar.addAction(acao)
            self.menu_geotools.addAction(acao)

            if ferramenta.id == "extrair_selecao":
                self._configurar_menu_extracao(acao)

        if self.edicao == "free":
            icone = QIcon(str(pasta_icones / "youtube.svg"))
            acao = QAction(icone, "Canal oficial no YouTube", janela)
            acao.setObjectName("GeoAgrimensorYouTubeAction")
            acao.setToolTip("Geo Agrimensor — Canal oficial no YouTube")
            acao.triggered.connect(self._abrir_youtube)
            self.action_youtube = acao
            self._acoes.append(("action_youtube", acao, self._abrir_youtube))
            self.toolbar.addAction(acao)
            self.menu.addAction(acao)

    def _abrir_youtube(self):
        QDesktopServices.openUrl(QUrl("https://www.youtube.com/@GeoAgrimensor"))

    def _configurar_menu_extracao(self, acao):
        outra = QAction("Extrair Feições em Outro SRC", self.menu_geotools)
        outra.setObjectName("GeoAgrimensorExtrairOutroSrcAction")
        outra.triggered.connect(self._extrair_outro_src)
        self.action_extrair_outro_src = outra
        self.menu_geotools.addAction(outra)

        botao = self.toolbar.widgetForAction(acao)
        menu = QMenu(botao)
        menu.addAction(acao)
        menu.addAction(outra)
        botao.setMenu(menu)
        botao.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)

    def _extrair_outro_src(self):
        self._extrair_selecao(escolher_src=True)

    def _extrair_selecao(self, *, escolher_src=False):
        titulo = "Extrair Feições Selecionadas"
        camada = self.iface.activeLayer()
        mensagens = self.iface.messageBar()
        if not isinstance(camada, QgsVectorLayer) or not camada.isValid():
            mensagens.pushWarning(titulo, "Ative uma camada vetorial válida.")
            return
        if not camada.selectedFeatureCount():
            mensagens.pushWarning(titulo, "Selecione feições na camada ativa.")
            return

        destino = camada.crs()
        if escolher_src:
            if not destino.isValid():
                mensagens.pushWarning(titulo, "A camada ativa precisa de um SRC de origem válido.")
                return
            seletor = QgsProjectionSelectionDialog(self.iface.mainWindow())
            seletor.setCrs(destino)
            if not seletor.exec():
                seletor.deleteLater()
                return
            destino = seletor.crs()
            seletor.deleteLater()
            if not destino.isValid():
                mensagens.pushWarning(titulo, "Escolha um SRC de destino válido.")
                return

        registro = QgsApplication.processingRegistry()
        projeto = QgsProject.instance()
        contexto = QgsProcessingContext()
        contexto.setProject(projeto)
        try:
            etapas = [("native:saveselectedfeatures", {})]
            if destino != camada.crs():
                etapas.append(("native:reprojectlayer", {"TARGET_CRS": destino}))
            entrada = camada
            for identificador, parametros in etapas:
                algoritmo = registro.createAlgorithmById(identificador)
                if algoritmo is None:
                    raise QgsProcessingException(f"Algoritmo nativo indisponível: {identificador}")
                resultado, sucesso = algoritmo.run(
                    {"INPUT": entrada, "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT, **parametros},
                    contexto, QgsProcessingFeedback(),
                )
                if not sucesso:
                    raise QgsProcessingException("Não foi possível criar a camada de seleção.")
                entrada = resultado["OUTPUT"]
        except QgsProcessingException as erro:
            mensagens.pushCritical(titulo, str(erro))
            return
        saida = contexto.takeResultLayer(entrada)
        if saida is None or not saida.isValid():
            mensagens.pushCritical(titulo, "Não foi possível criar a camada de seleção.")
            return
        saida.setName(f"{camada.name()} - Seleção")
        projeto.addMapLayer(saida)
        return True

    def _abrir_importar_kml(self):
        processing.execAlgorithmDialog(IMPORTAR_KML_ALGORITHM_ID, {})

    def _abrir_importar_pontos(self):
        processing.execAlgorithmDialog(IMPORTAR_PONTOS_ALGORITHM_ID, {})

    def _abrir_geoxyz(self):
        if self.geoxyz_dialog is None:
            self.geoxyz_dialog = self._tipos_dialogo["geoxyz"](self.iface)
        self.geoxyz_dialog.show()
        self.geoxyz_dialog.raise_()
        self.geoxyz_dialog.activateWindow()

    def _abrir_medir_camadas(self):
        processing.execAlgorithmDialog(MEDIR_CAMADAS_ALGORITHM_ID, {})

    def _abrir_dividir_poligonos(self):
        processing.execAlgorithmDialog(DIVIDIR_POLIGONOS_ALGORITHM_ID, {})

    def _abrir_memorial_descritivo(self):
        if self.memorial_descritivo_dialog is None:
            self.memorial_descritivo_dialog = self._tipos_dialogo["memorial_descritivo"](self.iface)
        self.memorial_descritivo_dialog.show()
        self.memorial_descritivo_dialog.raise_()
        self.memorial_descritivo_dialog.activateWindow()

    def _abrir_modelos_impressao(self):
        if self.modelos_impressao_dialog is None:
            self.modelos_impressao_dialog = self._tipos_dialogo["modelos_impressao"](self.iface)
        self.modelos_impressao_dialog.show()
        self.modelos_impressao_dialog.raise_()
        self.modelos_impressao_dialog.activateWindow()

    def _registrar_camada_medicao(self, camada):
        if self.medicao_refresher is not None:
            self.medicao_refresher.register_layer(camada)

    def _executar_definir_utm(self):
        from .utm_crs import ErroDefinicaoSrcUtm, definir_src_projeto_em_utm

        try:
            resultado = definir_src_projeto_em_utm(
                QgsProject.instance(), self.iface.mapCanvas()
            )
        except ErroDefinicaoSrcUtm as erro:
            self.iface.messageBar().pushCritical("Geo Agrimensor", str(erro))
            return

        if resultado.alterado:
            mensagem = f"SRC do projeto atualizado: {resultado.descricao}."
        else:
            mensagem = f"O SRC do projeto já está correto: {resultado.descricao}."
        self.iface.messageBar().pushSuccess("Geo Agrimensor", mensagem)

    def unload(self):
        for atributo, acao, metodo in self._acoes:
            try:
                acao.triggered.disconnect(metodo)
            except (TypeError, RuntimeError):
                pass
            if self.toolbar is not None:
                self.toolbar.removeAction(acao)
            menu = self.menu if acao is self.action_youtube else self.menu_geotools
            if menu is not None:
                menu.removeAction(acao)
            acao.setParent(None)
            acao.deleteLater()
            setattr(self, atributo, None)
        self._acoes.clear()
        self.action_extrair_outro_src = None

        if self.toolbar is not None:
            self.iface.mainWindow().removeToolBar(self.toolbar)
            self.toolbar.setParent(None)
            self.toolbar.deleteLater()
        if self.menu is not None:
            self.iface.mainWindow().menuBar().removeAction(self.menu.menuAction())
            self.menu.setParent(None)
            self.menu.deleteLater()
        self.toolbar = None
        self.menu_geotools = None
        self.menu = None

        for atributo in ("geoxyz_dialog", "memorial_descritivo_dialog", "modelos_impressao_dialog"):
            dialogo = getattr(self, atributo)
            if dialogo is not None:
                dialogo.close()
                dialogo.setParent(None)
                dialogo.deleteLater()
                setattr(self, atributo, None)
        self._tipos_dialogo.clear()

        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
        if self.medicao_refresher is not None:
            self.medicao_refresher.stop()
            self.medicao_refresher = None
        if self.funcao_elipsoidal_registrada:
            from .medir_camadas_expression import remover_funcao_elipsoidal

            remover_funcao_elipsoidal()
            self.funcao_elipsoidal_registrada = False
