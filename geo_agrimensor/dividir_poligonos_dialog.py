"""Diálogo Processing nativo com parâmetros condicionais de divisão."""

from processing.gui.AlgorithmDialog import AlgorithmDialog
from processing.gui.ParametersPanel import ParametersPanel


class PainelDividirPoligonos(ParametersPanel):
    """Painel nativo que mostra apenas os controles do método selecionado."""

    PARAMETROS_POR_METODO = {
        0: ("NUMERO_PARTES",),
        1: ("AREA_DESEJADA", "UNIDADE_AREA", "PARCELAS_SUCESSIVAS"),
        2: ("PORCENTAGEM",),
    }
    PARAMETROS_CONDICIONAIS = frozenset(
        nome
        for nomes in PARAMETROS_POR_METODO.values()
        for nome in nomes
    )

    def __init__(self, parent, algoritmo, in_place=False, active_layer=None):
        super().__init__(parent, algoritmo, in_place, active_layer)
        wrapper_metodo = self.wrappers["METODO_DIVISAO"]
        wrapper_metodo.widgetValueHasChanged.connect(
            self.atualizar_visibilidade_metodo
        )
        self.atualizar_visibilidade_metodo()

    @staticmethod
    def _widget_e_rotulo(wrapper):
        """Obtém os componentes pelo wrapper, sem depender do layout."""
        if hasattr(wrapper, "wrappedWidget"):
            widget = wrapper.wrappedWidget()
            rotulo = wrapper.wrappedLabel()
        else:  # Compatibilidade com wrappers Python legados do QGIS 3.
            widget = wrapper.widget
            rotulo = wrapper.label
        return widget, rotulo

    def metodo_atual(self):
        try:
            return int(self.wrappers["METODO_DIVISAO"].parameterValue())
        except (TypeError, ValueError):
            return 0

    def atualizar_visibilidade_metodo(self):
        """Oculta widgets e rótulos e deixa o layout recalcular as linhas."""
        visiveis = set(self.PARAMETROS_POR_METODO.get(self.metodo_atual(), ()))
        pais = set()
        for nome in self.PARAMETROS_CONDICIONAIS:
            wrapper = self.wrappers[nome]
            widget, rotulo = self._widget_e_rotulo(wrapper)
            exibir = nome in visiveis
            if widget is not None:
                widget.setVisible(exibir)
                pais.add(widget.parentWidget())
            if rotulo is not None:
                rotulo.setVisible(exibir)
                pais.add(rotulo.parentWidget())
        for pai in pais:
            if pai is not None and pai.layout() is not None:
                pai.layout().invalidate()
                pai.layout().activate()
                pai.updateGeometry()
        self.updateGeometry()
        if self.layout() is not None:
            self.layout().invalidate()
            self.layout().activate()

    def parametros_condicionais_visiveis(self):
        """Retorna os nomes efetivamente visíveis para verificação da UI."""
        resultado = set()
        for nome in self.PARAMETROS_CONDICIONAIS:
            widget, rotulo = self._widget_e_rotulo(self.wrappers[nome])
            if widget is not None and not widget.isHidden():
                if rotulo is None or not rotulo.isHidden():
                    resultado.add(nome)
        return resultado


class DialogoDividirPoligonos(AlgorithmDialog):
    """Diálogo padrão do Processing com painel condicional especializado."""

    def __init__(self, algoritmo, parent=None):
        super().__init__(algoritmo, False, parent)

    def getParametersPanel(self, algoritmo, parent):
        return PainelDividirPoligonos(parent, algoritmo)


def criar_dialogo_dividir_poligonos(algoritmo, parent=None):
    return DialogoDividirPoligonos(algoritmo, parent)
