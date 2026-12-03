"""Lógica compartilhada para definir o projeto em SIRGAS 2000 / UTM."""

from dataclasses import dataclass
import math

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsProject,
)


SIRGAS_2000_GEOGRAFICO = "EPSG:4674"
LATITUDE_MINIMA_UTM = -80.0
LATITUDE_MAXIMA_UTM = 84.0


class ErroDefinicaoSrcUtm(Exception):
    """Indica que o SRC do projeto não pode ser definido com segurança."""


@dataclass(frozen=True)
class ResultadoDefinicaoSrcUtm:
    crs: QgsCoordinateReferenceSystem
    fuso: int
    hemisferio: str
    alterado: bool

    @property
    def descricao(self):
        return f"{self.crs.authid()} — SIRGAS 2000 / UTM {self.fuso}{self.hemisferio}"


def identificar_fuso_hemisferio(longitude, latitude):
    """Identifica fuso e hemisfério no domínio convencional da UTM."""
    if not math.isfinite(longitude) or not math.isfinite(latitude):
        raise ErroDefinicaoSrcUtm("O centro do mapa possui coordenadas inválidas.")
    if longitude < -180.0 or longitude > 180.0:
        raise ErroDefinicaoSrcUtm("A longitude do centro está fora do intervalo -180° a 180°.")
    if latitude < LATITUDE_MINIMA_UTM or latitude > LATITUDE_MAXIMA_UTM:
        raise ErroDefinicaoSrcUtm(
            "A latitude do centro está fora do domínio UTM (-80° a 84°)."
        )

    # Em um limite exato, adota-se o fuso a leste. 180° é a exceção
    # necessária para manter o resultado dentro do intervalo 1–60.
    fuso = 60 if longitude == 180.0 else int(math.floor((longitude + 180.0) / 6.0)) + 1
    hemisferio = "N" if latitude >= 0.0 else "S"
    return fuso, hemisferio


def codigo_epsg_sirgas_utm(fuso, hemisferio):
    """Retorna o candidato EPSG somente onde ele é definido para SIRGAS 2000."""
    if hemisferio == "N" and 11 <= fuso <= 22:
        return 31954 + fuso
    if hemisferio == "S" and 17 <= fuso <= 25:
        return 31960 + fuso
    return None


def obter_src_sirgas_utm(fuso, hemisferio, criador_crs=None):
    """Cria e valida o SRC, sem substituir o referencial por outro datum."""
    codigo = codigo_epsg_sirgas_utm(fuso, hemisferio)
    if codigo is None:
        raise ErroDefinicaoSrcUtm(
            f"Não há SRC EPSG SIRGAS 2000 / UTM disponível para o fuso "
            f"{fuso}{hemisferio}."
        )

    criador = criador_crs or QgsCoordinateReferenceSystem.fromEpsgId
    crs = criador(codigo)
    descricao_esperada = f"SIRGAS 2000 / UTM zone {fuso}{hemisferio}"
    if (
        crs is None
        or not crs.isValid()
        or crs.authid() != f"EPSG:{codigo}"
        or crs.description() != descricao_esperada
    ):
        raise ErroDefinicaoSrcUtm(
            f"O SRC EPSG:{codigo} — SIRGAS 2000 / UTM {fuso}{hemisferio} "
            "não está disponível no QGIS."
        )
    return crs


def definir_src_projeto_em_utm(project, canvas):
    """Define o SRC do projeto a partir do centro atual e preserva o enquadramento."""
    if project is None or canvas is None:
        raise ErroDefinicaoSrcUtm("O mapa ativo do QGIS não está disponível.")
    if not canvas.layers():
        raise ErroDefinicaoSrcUtm(
            "O projeto não possui camadas visíveis para localizar o centro do mapa."
        )

    origem = canvas.mapSettings().destinationCrs()
    if not origem.isValid():
        raise ErroDefinicaoSrcUtm("O SRC atual do mapa é inválido.")

    extensao = canvas.extent()
    centro = extensao.center()
    if (
        extensao.isEmpty()
        or not math.isfinite(centro.x())
        or not math.isfinite(centro.y())
    ):
        raise ErroDefinicaoSrcUtm("O centro do mapa é inválido.")

    sirgas_geografico = QgsCoordinateReferenceSystem(SIRGAS_2000_GEOGRAFICO)
    if not sirgas_geografico.isValid():
        raise ErroDefinicaoSrcUtm("O SRC geográfico SIRGAS 2000 (EPSG:4674) não está disponível.")

    contexto = project.transformContext()
    try:
        centro_geografico = QgsCoordinateTransform(
            origem, sirgas_geografico, contexto
        ).transform(centro)
    except (QgsCsException, Exception) as erro:
        raise ErroDefinicaoSrcUtm(
            "Não foi possível transformar o centro do mapa para SIRGAS 2000."
        ) from erro

    fuso, hemisferio = identificar_fuso_hemisferio(
        centro_geografico.x(), centro_geografico.y()
    )
    destino = obter_src_sirgas_utm(fuso, hemisferio)
    if project.crs() == destino:
        return ResultadoDefinicaoSrcUtm(destino, fuso, hemisferio, False)

    try:
        extensao_destino = QgsCoordinateTransform(
            origem, destino, contexto
        ).transformBoundingBox(extensao)
    except (QgsCsException, Exception) as erro:
        raise ErroDefinicaoSrcUtm(
            "Não foi possível preservar o enquadramento atual no novo SRC."
        ) from erro

    if extensao_destino.isEmpty():
        raise ErroDefinicaoSrcUtm("O enquadramento transformado para o novo SRC é inválido.")

    project.setCrs(destino)
    canvas.setDestinationCrs(destino)
    canvas.setExtent(extensao_destino)
    canvas.refresh()
    return ResultadoDefinicaoSrcUtm(destino, fuso, hemisferio, True)
