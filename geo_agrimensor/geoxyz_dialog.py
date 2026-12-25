"""Diálogo único da ferramenta GeoXYZ."""

import math
from pathlib import Path

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    QgsCoordinateTransform,
    QgsCsException,
    QgsProject,
    QgsWkbTypes,
    Qgis,
)
from qgis.gui import (
    QgsFieldComboBox,
    QgsFileWidget,
    QgsMapLayerComboBox,
    QgsProjectionSelectionWidget,
)

from .geoxyz import (
    ErroGeoXYZ,
    ErroExportacaoGeoXYZ,
    aplicar_rotulagem_nome,
    criar_camada_resultado,
    determinar_src_exportacao,
    gerar_wkt_exportacao,
    geometria_de_coordenadas,
    geometria_de_wkt,
    salvar_camada_geopackage,
    texto_previa,
    validar_geometria_e_src,
)
from .geoxyz_map_tool import GeoXYZSelectionMapTool


class GeoXYZDialog(QDialog):
    """Importa um único Point/PointZ por coordenadas ou WKT."""

    def __init__(self, iface, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface = iface
        self.setWindowTitle("GeoXYZ — Importar e Exportar Pontos")
        self.setMinimumSize(520, 480)
        self.resize(590, 560)
        self._camada_conectada = None
        self._ferramenta_selecao = None
        self._ferramenta_anterior = None
        self._montar_interface()
        self._conectar_sinais()
        self._alternar_entrada()
        self._alternar_destino()
        self.atualizar_previa()

    def _montar_interface(self):
        layout = QVBoxLayout(self)
        self.abas = QTabWidget(self)
        layout.addWidget(self.abas)

        aba_importar = QWidget(self.abas)
        importar_layout = QVBoxLayout(aba_importar)
        formulario = QFormLayout()
        importar_layout.addLayout(formulario)

        self.tipo_entrada = QComboBox(aba_importar)
        self.tipo_entrada.addItems(["Coordenadas individuais", "Geometria WKT"])
        formulario.addRow("Forma de entrada:", self.tipo_entrada)

        self.painel_coordenadas = QWidget(aba_importar)
        coordenadas_layout = QFormLayout(self.painel_coordenadas)
        coordenadas_layout.setContentsMargins(0, 0, 0, 0)
        self.campo_x = QLineEdit(self.painel_coordenadas)
        self.campo_y = QLineEdit(self.painel_coordenadas)
        self.campo_z = QLineEdit(self.painel_coordenadas)
        coordenadas_layout.addRow("X / Este / Longitude:", self.campo_x)
        coordenadas_layout.addRow("Y / Norte / Latitude:", self.campo_y)
        coordenadas_layout.addRow("Z / Altitude (opcional):", self.campo_z)
        formulario.addRow(self.painel_coordenadas)

        self.painel_wkt = QWidget(aba_importar)
        wkt_layout = QFormLayout(self.painel_wkt)
        wkt_layout.setContentsMargins(0, 0, 0, 0)
        self.campo_wkt = QPlainTextEdit(self.painel_wkt)
        self.campo_wkt.setPlaceholderText(
            "Point (548854.331 9524461.348)\n"
            "Point Z (548854.331 9524461.348 71.311)"
        )
        self.campo_wkt.setMaximumHeight(90)
        wkt_layout.addRow("WKT:", self.campo_wkt)
        formulario.addRow(self.painel_wkt)

        self.seletor_crs = QgsProjectionSelectionWidget(aba_importar)
        crs_projeto = QgsProject.instance().crs()
        if crs_projeto.isValid():
            self.seletor_crs.setCrs(crs_projeto)
        formulario.addRow("SRC das coordenadas:", self.seletor_crs)

        self.campo_nome = QLineEdit(aba_importar)
        self.campo_descricao = QLineEdit(aba_importar)
        formulario.addRow("Nome do ponto (opcional):", self.campo_nome)
        formulario.addRow("Descrição (opcional):", self.campo_descricao)

        self.campo_previa = QLineEdit(aba_importar)
        self.campo_previa.setReadOnly(True)
        formulario.addRow("Prévia WKT:", self.campo_previa)

        self.tipo_destino = QComboBox(aba_importar)
        self.tipo_destino.addItems(["Camada temporária", "Salvar em GeoPackage"])
        formulario.addRow("Destino:", self.tipo_destino)
        self.arquivo_saida = QgsFileWidget(aba_importar)
        self.arquivo_saida.setStorageMode(QgsFileWidget.StorageMode.SaveFile)
        self.arquivo_saida.setFilter("GeoPackage (*.gpkg)")
        formulario.addRow("Arquivo GeoPackage:", self.arquivo_saida)

        self.centralizar = QCheckBox("Centralizar mapa no ponto importado", aba_importar)
        self.centralizar.setChecked(True)
        importar_layout.addWidget(self.centralizar)
        self.exibir_rotulo = QCheckBox("Exibir rótulo com buffer", aba_importar)
        self.exibir_rotulo.setChecked(True)
        importar_layout.addWidget(self.exibir_rotulo)

        self.mensagem = QLabel(aba_importar)
        self.mensagem.setWordWrap(True)
        importar_layout.addWidget(self.mensagem)
        importar_layout.addStretch(1)

        botoes = QHBoxLayout()
        botoes.addStretch(1)
        self.botao_importar = QPushButton("Importar", aba_importar)
        self.botao_fechar = QPushButton("Fechar", aba_importar)
        botoes.addWidget(self.botao_importar)
        botoes.addWidget(self.botao_fechar)
        importar_layout.addLayout(botoes)

        self.abas.addTab(aba_importar, "Importar")
        self._montar_aba_exportar()

    def _montar_aba_exportar(self):
        aba = QWidget(self.abas)
        layout = QVBoxLayout(aba)
        formulario = QFormLayout()
        layout.addLayout(formulario)

        self.camada_exportacao = QgsMapLayerComboBox(aba)
        self.camada_exportacao.setFilters(Qgis.LayerFilter.PointLayer)
        self._atualizar_camadas_exportaveis()
        formulario.addRow("Camada de pontos:", self.camada_exportacao)
        self.quantidade_selecionada = QLabel("0", aba)
        formulario.addRow("Pontos selecionados:", self.quantidade_selecionada)
        controles_selecao = QHBoxLayout()
        self.botao_selecionar_mapa = QPushButton("Selecionar no mapa", aba)
        self.botao_finalizar_selecao = QPushButton("Finalizar seleção", aba)
        self.botao_limpar_selecao = QPushButton("Limpar seleção", aba)
        self.botao_finalizar_selecao.setEnabled(False)
        controles_selecao.addWidget(self.botao_selecionar_mapa)
        controles_selecao.addWidget(self.botao_finalizar_selecao)
        controles_selecao.addWidget(self.botao_limpar_selecao)
        formulario.addRow(controles_selecao)

        self.tipo_crs_saida = QComboBox(aba)
        self.tipo_crs_saida.addItems(
            [
                "SRC original da camada",
                "SRC do projeto",
                "UTM — SIRGAS 2000",
                "Geográficas — SIRGAS 2000",
                "SRC personalizado",
            ]
        )
        formulario.addRow("Sistema de coordenadas de saída:", self.tipo_crs_saida)
        self.crs_personalizado = QgsProjectionSelectionWidget(aba)
        formulario.addRow("SRC personalizado:", self.crs_personalizado)
        self.crs_utilizado = QLabel("—", aba)
        self.crs_utilizado.setWordWrap(True)
        formulario.addRow("SRC utilizado:", self.crs_utilizado)

        self.origem_altitude = QComboBox(aba)
        self.origem_altitude.addItems(
            ["Geometria do ponto", "Campo de atributo", "Sem altitude (Point 2D)"]
        )
        formulario.addRow("Origem da altitude:", self.origem_altitude)
        self.campo_altitude = QgsFieldComboBox(aba)
        formulario.addRow("Campo de altitude:", self.campo_altitude)

        self.tipo_precisao = QComboBox(aba)
        self.tipo_precisao.addItems(
            ["Precisão original", "Casas decimais personalizadas"]
        )
        formulario.addRow("Precisão das coordenadas:", self.tipo_precisao)
        self.casas_xy = QSpinBox(aba)
        self.casas_xy.setRange(0, 15)
        self.casas_xy.setValue(3)
        formulario.addRow("Casas decimais X/Y:", self.casas_xy)
        self.casas_z = QSpinBox(aba)
        self.casas_z.setRange(0, 15)
        self.casas_z.setValue(3)
        formulario.addRow("Casas decimais Z:", self.casas_z)

        self.previa_exportacao = QPlainTextEdit(aba)
        self.previa_exportacao.setReadOnly(True)
        layout.addWidget(QLabel("Prévia WKT:", aba))
        layout.addWidget(self.previa_exportacao, 1)
        self.mensagem_exportacao = QLabel(aba)
        self.mensagem_exportacao.setWordWrap(True)
        layout.addWidget(self.mensagem_exportacao)

        botoes = QHBoxLayout()
        botoes.addStretch(1)
        self.botao_copiar = QPushButton("Copiar", aba)
        self.botao_salvar_txt = QPushButton("Salvar TXT", aba)
        botoes.addWidget(self.botao_copiar)
        botoes.addWidget(self.botao_salvar_txt)
        layout.addLayout(botoes)
        self.abas.addTab(aba, "Exportar")

        camada_ativa = self.iface.activeLayer() if hasattr(self.iface, "activeLayer") else None
        if (
            camada_ativa is not None
            and hasattr(camada_ativa, "wkbType")
            and QgsWkbTypes.geometryType(camada_ativa.wkbType())
            == Qgis.GeometryType.Point
        ):
            self.camada_exportacao.setLayer(camada_ativa)

    def _conectar_sinais(self):
        self.tipo_entrada.currentIndexChanged.connect(self._alternar_entrada)
        self.tipo_destino.currentIndexChanged.connect(self._alternar_destino)
        self.arquivo_saida.fileChanged.connect(self.atualizar_previa)
        self.campo_x.textChanged.connect(self.atualizar_previa)
        self.campo_y.textChanged.connect(self.atualizar_previa)
        self.campo_z.textChanged.connect(self.atualizar_previa)
        self.campo_wkt.textChanged.connect(self.atualizar_previa)
        self.seletor_crs.crsChanged.connect(self.atualizar_previa)
        self.botao_importar.clicked.connect(self.importar)
        self.botao_fechar.clicked.connect(self.close)
        self.camada_exportacao.layerChanged.connect(
            self._camada_exportacao_alterada
        )
        self.tipo_crs_saida.currentIndexChanged.connect(
            self._configuracao_crs_exportacao_alterada
        )
        self.crs_personalizado.crsChanged.connect(
            self._crs_personalizado_alterado
        )
        self.origem_altitude.currentIndexChanged.connect(
            self._origem_altitude_alterada
        )
        self.campo_altitude.fieldChanged.connect(self.atualizar_previa_exportacao)
        self.tipo_precisao.currentIndexChanged.connect(
            self._precisao_exportacao_alterada
        )
        self.casas_xy.valueChanged.connect(self.atualizar_previa_exportacao)
        self.casas_z.valueChanged.connect(self.atualizar_previa_exportacao)
        self.botao_copiar.clicked.connect(self.copiar_exportacao)
        self.botao_salvar_txt.clicked.connect(self.salvar_exportacao_txt)
        self.botao_selecionar_mapa.clicked.connect(
            self.ativar_selecao_interativa
        )
        self.botao_finalizar_selecao.clicked.connect(
            self.finalizar_selecao_interativa
        )
        self.botao_limpar_selecao.clicked.connect(self.limpar_selecao)
        self.abas.currentChanged.connect(self._aba_alterada)
        QgsProject.instance().layersAdded.connect(
            self._atualizar_camadas_exportaveis
        )
        QgsProject.instance().layersRemoved.connect(
            self._atualizar_camadas_exportaveis
        )
        self._camada_exportacao_alterada(self.camada_exportacao.currentLayer())
        self._configuracao_crs_exportacao_alterada()
        self._origem_altitude_alterada()
        self._precisao_exportacao_alterada()

    def _alternar_entrada(self):
        coordenadas = self.tipo_entrada.currentIndex() == 0
        self.painel_coordenadas.setVisible(coordenadas)
        self.painel_wkt.setVisible(not coordenadas)
        self.atualizar_previa()

    def _alternar_destino(self):
        self.arquivo_saida.setVisible(self.tipo_destino.currentIndex() == 1)
        self.atualizar_previa()

    def geometria_atual(self):
        if self.tipo_entrada.currentIndex() == 0:
            return geometria_de_coordenadas(
                self.campo_x.text(), self.campo_y.text(), self.campo_z.text()
            )
        return geometria_de_wkt(self.campo_wkt.toPlainText())

    def atualizar_previa(self):
        try:
            geometria = self.geometria_atual()
            validar_geometria_e_src(geometria, self.seletor_crs.crs())
        except ErroGeoXYZ as erro:
            self.campo_previa.clear()
            self.campo_previa.setPlaceholderText(str(erro))
            self.botao_importar.setEnabled(False)
            return
        self.campo_previa.setText(texto_previa(geometria))
        destino_arquivo = self.tipo_destino.currentIndex() == 1
        caminho_ausente = destino_arquivo and not self.arquivo_saida.filePath().strip()
        self.botao_importar.setEnabled(not caminho_ausente)
        if caminho_ausente:
            self.mensagem.setText("Selecione o arquivo GeoPackage de destino.")
            self.mensagem.setStyleSheet("color: #b3261e;")
            return
        self.mensagem.clear()

    def _confirmar_sobrescrita(self, caminho):
        destino = Path(caminho)
        if destino.suffix.lower() != ".gpkg":
            destino = destino.with_suffix(".gpkg")
        if not destino.exists():
            return True
        resposta = QMessageBox.question(
            self,
            "Confirmar substituição",
            f'O arquivo "{destino}" já existe. Deseja substituí-lo?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return resposta == QMessageBox.StandardButton.Yes

    def importar(self):
        try:
            geometria = self.geometria_atual()
            crs = self.seletor_crs.crs()
            validar_geometria_e_src(geometria, crs)
            camada = criar_camada_resultado(
                geometria,
                crs,
                self.campo_nome.text(),
                self.campo_descricao.text(),
            )
            if self.tipo_destino.currentIndex() == 1:
                caminho = self.arquivo_saida.filePath().strip()
                if not caminho:
                    raise ErroGeoXYZ("Selecione o arquivo GeoPackage de destino.")
                if not self._confirmar_sobrescrita(caminho):
                    return
                camada, _ = salvar_camada_geopackage(
                    camada, caminho, QgsProject.instance()
                )
        except ErroGeoXYZ as erro:
            self.mensagem.setText(str(erro))
            self.mensagem.setStyleSheet("color: #b3261e;")
            return

        if self.exibir_rotulo.isChecked():
            aplicar_rotulagem_nome(camada)
        QgsProject.instance().addMapLayer(camada)
        if self.centralizar.isChecked():
            self._centralizar(geometria, crs)
        self.mensagem.setText("Ponto importado com sucesso.")
        self.mensagem.setStyleSheet("color: #176b45;")
        self.iface.messageBar().pushSuccess(
            "Geo Agrimensor", "Ponto importado com sucesso."
        )

    def _centralizar(self, geometria, crs_origem):
        canvas = self.iface.mapCanvas()
        crs_mapa = canvas.mapSettings().destinationCrs()
        if not crs_mapa.isValid():
            self.iface.messageBar().pushWarning(
                "Geo Agrimensor", "O ponto foi importado, mas o SRC do mapa é inválido."
            )
            return
        ponto = geometria.constGet()
        escala = canvas.scale()
        try:
            centro = QgsCoordinateTransform(
                crs_origem, crs_mapa, QgsProject.instance().transformContext()
            ).transform(ponto.x(), ponto.y())
        except QgsCsException:
            self.iface.messageBar().pushWarning(
                "Geo Agrimensor",
                "O ponto foi importado, mas não foi possível centralizar o mapa.",
            )
            return
        canvas.setCenter(centro)
        if math.isfinite(escala) and escala > 0:
            canvas.zoomScale(escala)
        canvas.refresh()

    def _camada_exportacao_alterada(self, camada):
        self.finalizar_selecao_interativa(retornar_foco=False)
        if self._camada_conectada is not None:
            try:
                self._camada_conectada.selectionChanged.disconnect(
                    self.atualizar_previa_exportacao
                )
            except (TypeError, RuntimeError):
                pass
        self._camada_conectada = camada
        self.campo_altitude.setLayer(camada)
        if camada is not None:
            camada.selectionChanged.connect(self.atualizar_previa_exportacao)
            self.origem_altitude.setCurrentIndex(
                0 if QgsWkbTypes.hasZ(camada.wkbType()) else 2
            )
        self._configuracao_crs_exportacao_alterada()
        self.atualizar_previa_exportacao()

    def ativar_selecao_interativa(self):
        camada = self.camada_exportacao.currentLayer()
        if camada is None:
            self.mensagem_exportacao.setText("Selecione uma camada de pontos.")
            self.mensagem_exportacao.setStyleSheet("color: #b3261e;")
            return
        canvas = self.iface.mapCanvas()
        if (
            self._ferramenta_selecao is not None
            and canvas.mapTool() is self._ferramenta_selecao
        ):
            return
        self.finalizar_selecao_interativa(retornar_foco=False)
        self._ferramenta_anterior = canvas.mapTool()
        self._ferramenta_selecao = GeoXYZSelectionMapTool(
            canvas, camada, self.finalizar_selecao_interativa
        )
        canvas.setMapTool(self._ferramenta_selecao)
        self.botao_selecionar_mapa.setEnabled(False)
        self.botao_finalizar_selecao.setEnabled(True)
        self.mensagem_exportacao.setText(
            "Clique nos pontos para selecionar ou remover. Pressione Esc para finalizar."
        )
        self.mensagem_exportacao.setStyleSheet("color: #176b45;")

    def finalizar_selecao_interativa(self, retornar_foco=True):
        ferramenta = self._ferramenta_selecao
        if ferramenta is None:
            return
        canvas = self.iface.mapCanvas()
        if canvas.mapTool() is ferramenta:
            if self._ferramenta_anterior is not None:
                canvas.setMapTool(self._ferramenta_anterior)
            else:
                canvas.unsetMapTool(ferramenta)
        ferramenta.deleteLater()
        self._ferramenta_selecao = None
        self._ferramenta_anterior = None
        self.botao_selecionar_mapa.setEnabled(True)
        self.botao_finalizar_selecao.setEnabled(False)
        self.atualizar_previa_exportacao()
        if retornar_foco and self.isVisible():
            self.raise_()
            self.activateWindow()

    def limpar_selecao(self):
        camada = self.camada_exportacao.currentLayer()
        if camada is not None:
            camada.removeSelection()

    def _aba_alterada(self, indice):
        if indice != 1:
            self.finalizar_selecao_interativa(retornar_foco=False)

    def closeEvent(self, event):
        self.finalizar_selecao_interativa(retornar_foco=False)
        super().closeEvent(event)

    def _atualizar_camadas_exportaveis(self, *args):
        incompatíveis = []
        for camada in QgsProject.instance().mapLayers().values():
            if hasattr(camada, "wkbType") and camada.wkbType() not in (
                Qgis.WkbType.Point,
                Qgis.WkbType.PointZ,
            ):
                incompatíveis.append(camada)
        self.camada_exportacao.setExceptedLayerList(incompatíveis)

    def _configuracao_crs_exportacao_alterada(self):
        personalizado = self.tipo_crs_saida.currentIndex() == 4
        self.crs_personalizado.setVisible(personalizado)
        indice = self.tipo_crs_saida.currentIndex()
        if indice == 3:
            self.casas_xy.setValue(9)
        elif indice == 2:
            self.casas_xy.setValue(3)
        else:
            if indice == 1:
                crs = QgsProject.instance().crs()
            elif indice == 4:
                crs = self.crs_personalizado.crs()
            else:
                camada = self.camada_exportacao.currentLayer()
                crs = camada.crs() if camada is not None else QgsProject.instance().crs()
            self.casas_xy.setValue(9 if crs.isValid() and crs.isGeographic() else 3)
        self.atualizar_previa_exportacao()

    def _crs_personalizado_alterado(self):
        if self.tipo_crs_saida.currentIndex() == 4:
            crs = self.crs_personalizado.crs()
            self.casas_xy.setValue(
                9 if crs.isValid() and crs.isGeographic() else 3
            )
        self.atualizar_previa_exportacao()

    def _origem_altitude_alterada(self):
        self.campo_altitude.setVisible(self.origem_altitude.currentIndex() == 1)
        self.atualizar_previa_exportacao()

    def _precisao_exportacao_alterada(self):
        personalizada = self.tipo_precisao.currentIndex() == 1
        self.casas_xy.setVisible(personalizada)
        self.casas_z.setVisible(personalizada)
        self.atualizar_previa_exportacao()

    def _modo_crs_exportacao(self):
        return ("original", "projeto", "utm", "geografico", "personalizado")[
            self.tipo_crs_saida.currentIndex()
        ]

    def atualizar_previa_exportacao(self):
        self.previa_exportacao.clear()
        self.crs_utilizado.setText("—")
        self.botao_copiar.setEnabled(False)
        self.botao_salvar_txt.setEnabled(False)
        camada = self.camada_exportacao.currentLayer()
        feicoes = camada.selectedFeatures() if camada is not None else []
        self.quantidade_selecionada.setText(str(len(feicoes)))
        try:
            if camada is None:
                raise ErroExportacaoGeoXYZ("Selecione uma camada de pontos.")
            if not feicoes:
                raise ErroExportacaoGeoXYZ("Selecione um ou mais pontos no mapa.")
            crs_saida = determinar_src_exportacao(
                camada,
                feicoes,
                self._modo_crs_exportacao(),
                QgsProject.instance(),
                self.crs_personalizado.crs(),
            )
            origem_altitude = ("geometria", "atributo", "sem")[
                self.origem_altitude.currentIndex()
            ]
            personalizada = self.tipo_precisao.currentIndex() == 1
            texto = gerar_wkt_exportacao(
                camada,
                feicoes,
                crs_saida,
                origem_altitude,
                self.campo_altitude.currentField(),
                self.casas_xy.value() if personalizada else None,
                self.casas_z.value() if personalizada else None,
                QgsProject.instance(),
            )
        except ErroExportacaoGeoXYZ as erro:
            self.mensagem_exportacao.setText(str(erro))
            self.mensagem_exportacao.setStyleSheet("color: #b3261e;")
            return
        identificacao = crs_saida.authid() or crs_saida.description()
        self.crs_utilizado.setText(f"{identificacao} — {crs_saida.description()}")
        self.previa_exportacao.setPlainText(texto)
        self.mensagem_exportacao.clear()
        self.botao_copiar.setEnabled(True)
        self.botao_salvar_txt.setEnabled(True)

    def copiar_exportacao(self):
        texto = self.previa_exportacao.toPlainText()
        if not texto:
            return
        QApplication.clipboard().setText(texto)
        self.mensagem_exportacao.setText("WKT copiado para a área de transferência.")
        self.mensagem_exportacao.setStyleSheet("color: #176b45;")

    def salvar_exportacao_txt(self):
        texto = self.previa_exportacao.toPlainText()
        if not texto:
            return
        caminho, _ = QFileDialog.getSaveFileName(
            self, "Salvar pontos em WKT", "", "Arquivo de texto (*.txt)"
        )
        if not caminho:
            return
        destino = Path(caminho)
        if destino.suffix.lower() != ".txt":
            destino = destino.with_suffix(".txt")
        if destino.exists():
            resposta = QMessageBox.question(
                self,
                "Confirmar substituição",
                f'O arquivo "{destino}" já existe. Deseja substituí-lo?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if resposta != QMessageBox.StandardButton.Yes:
                return
        try:
            destino.write_text(texto, encoding="utf-8")
        except OSError as erro:
            self.mensagem_exportacao.setText(
                f"Não foi possível salvar o arquivo TXT: {erro}"
            )
            self.mensagem_exportacao.setStyleSheet("color: #b3261e;")
            return
        self.mensagem_exportacao.setText("Arquivo TXT salvo com sucesso.")
        self.mensagem_exportacao.setStyleSheet("color: #176b45;")
