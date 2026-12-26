"""Identidade das instalações e ferramentas disponíveis em cada edição."""

from dataclasses import dataclass, replace


IDENTIFICADOR_FREE = "geo_agrimensor"
IDENTIFICADOR_PRO = "geo_agrimensor_pro"
IDENTIFICADOR_LAYOUTS = "geo_agrimensor_layouts"
IDENTIFICADOR_MEMORIAL = "geo_agrimensor_memorial"
ID_PROVEDOR = "geo_agrimensor"
PROVEDORES_INDEPENDENTES = {
    "geolayouts": IDENTIFICADOR_LAYOUTS,
    "geomemorial": IDENTIFICADOR_MEMORIAL,
}
EDICAO_PADRAO = "free"


@dataclass(frozen=True)
class Ferramenta:
    id: str
    titulo: str
    classe_algoritmo: str | None
    sufixo_acao: str
    nome_objeto: str
    metodo: str
    tooltip: str = ""
    dialogo: tuple[str, str] | None = None


_FERRAMENTAS = (
    Ferramenta("importar_pontos", "Importar Pontos", "ImportarPontosAlgorithm",
               "importar_pontos", "ImportarPontos", "_abrir_importar_pontos"),
    Ferramenta("definir_src_utm", "Definir SRC em UTM", "DefinirSrcUtmAlgorithm",
               "definir_utm", "DefinirSrcUtm", "_executar_definir_utm",
               "Define o SRC do projeto para SIRGAS 2000 / UTM conforme o centro do mapa."),
    Ferramenta("geoxyz", "GeoXYZ", "GeoXYZAlgorithm", "geoxyz", "GeoXYZ",
               "_abrir_geoxyz", "GeoXYZ — Importar e Exportar Pontos",
               ("geoxyz_dialog", "GeoXYZDialog")),
    Ferramenta("medir_camadas", "Medir Camadas", "MedirCamadasAlgorithm",
               "medir_camadas", "MedirCamadas", "_abrir_medir_camadas"),
    Ferramenta("dividir_poligonos", "Dividir Polígonos", "DividirPoligonosAlgorithm",
               "dividir_poligonos", "DividirPoligonos", "_abrir_dividir_poligonos"),
    Ferramenta("importar_kml", "Importar KML/KMZ", "ImportarKmlAlgorithm",
               "importar_kml", "ImportarKml", "_abrir_importar_kml"),
    Ferramenta("extrair_selecao", "Extrair Feições Selecionadas", None,
               "extrair_selecao", "ExtrairSelecao", "_extrair_selecao"),
    Ferramenta("memorial_descritivo", "Memorial Descritivo", "MemorialDescritivoAlgorithm",
               "memorial_descritivo", "MemorialDescritivo", "_abrir_memorial_descritivo",
               dialogo=("memorial_descritivo_dialog", "MemorialDescritivoDialog")),
    Ferramenta("modelos_impressao", "Modelos de Impressão", "ModelosImpressaoAlgorithm",
               "modelos_impressao", "ModelosImpressao", "_abrir_modelos_impressao",
               dialogo=("modelos_impressao_dialog", "ModelosImpressaoDialog")),
)

_FREE = frozenset(("importar_pontos", "definir_src_utm", "geoxyz", "medir_camadas",
                   "dividir_poligonos", "importar_kml", "extrair_selecao"))
_EDICOES = {
    "free": _FREE,
    "geolayouts": frozenset(("modelos_impressao",)),
    "geomemorial": frozenset(("memorial_descritivo",)),
    "completo": frozenset(ferramenta.id for ferramenta in _FERRAMENTAS),
}


def ferramentas_da_edicao(edicao):
    if edicao not in _EDICOES:
        raise ValueError(f"Edição do Geo Agrimensor desconhecida: {edicao!r}.")
    ferramentas = tuple(f for f in _FERRAMENTAS if f.id in _EDICOES[edicao])
    if edicao == "free":
        return tuple(replace(f, classe_algoritmo="ExtrairSelecaoAlgorithm")
                     if f.id == "extrair_selecao" else f for f in ferramentas)
    return ferramentas


def _importar_modulo(modulo, classe):
    # QGIS tracks imports through its __import__ hook to unload plugins on replacement.
    pacote, separador, nome = modulo.partition(".")
    if separador:
        __import__(pacote, globals(), fromlist=(nome,), level=1)
    return __import__(modulo, globals(), fromlist=(classe,), level=1)


def carregar_componente(ferramenta, modulo, classe):
    try:
        return getattr(_importar_modulo(modulo, classe), classe)
    except (ImportError, AttributeError) as erro:
        raise RuntimeError(
            f"Geo Agrimensor: não foi possível carregar {ferramenta.titulo} "
            f"({modulo}.{classe}). Confira os arquivos da edição instalada. {erro}"
        ) from erro
