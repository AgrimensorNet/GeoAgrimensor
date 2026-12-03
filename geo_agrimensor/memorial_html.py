"""Conteúdo do memorial e renderização HTML autocontida."""

from dataclasses import dataclass
from html import escape

from .memorial_descritivo import (
    agrupar_confrontantes,
    formatar_azimute_gms,
    formatar_gms,
    formatar_numero_brasileiro,
)


METODOS = {
    "utm": ("Cartesiano / UTM", "Azimute Plano",
            "Área, perímetro e distâncias horizontais na quadrícula UTM, sujeitos "
            "à escala da projeção."),
    "elip": ("Elipsoidal (GRS80)", "Azimute Verdadeiro",
             "Área, perímetro, distâncias e azimutes geodésicos no elipsoide GRS80. "
             "As altitudes exibidas não integram essas medições."),
    "sgl": ("SGL — Padrão INCRA", "Azimute Verdadeiro",
            "Área e distâncias horizontais no Sistema Geodésico Local, com valores Z "
            "interpretados como altitudes elipsoidais em metros. Os azimutes são "
            "geodésicos em GRS80 pela rotina do QGIS, que difere do formulário "
            "de Puissant indicado pelo manual do INCRA."),
}

MESES = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
)


@dataclass(frozen=True)
class SegmentoMemorial:
    origem: str
    coordenadas: str
    destino: str
    azimute: str
    distancia: str


@dataclass(frozen=True)
class ConteudoMemorial:
    identificacao: tuple
    descricao: str
    area_m2: str
    area_ha: str
    perimetro: str
    grupos: tuple
    metodo: str
    tipo_azimute: str
    metodologia: str
    referencia: str
    emissao: str
    assinatura: tuple


def _campos(dados, rotulos):
    return tuple((rotulo, dados[chave]) for chave, rotulo in rotulos if dados.get(chave))


def preparar_conteudo(
    dados, vertices, nomes, confrontantes, medicao, azimutes, *,
    metodo, referencias, geograficas, mostrar_z, precisao,
):
    """Formata os resultados já calculados e organiza as seções do memorial."""
    segmentos = []
    for i, vertice in enumerate(vertices):
        if geograficas:
            lon = formatar_gms(vertice.longitude, "longitude", precisao["gms"])
            lat = formatar_gms(vertice.latitude, "latitude", precisao["gms"])
            coordenadas = f"longitude {lon}, latitude {lat}"
        else:
            este = formatar_numero_brasileiro(vertice.este, precisao["utm"])
            norte = formatar_numero_brasileiro(vertice.norte, precisao["utm"])
            coordenadas = f"N {norte} m, E {este} m"
        if mostrar_z:
            altitude = formatar_numero_brasileiro(vertice.z, precisao["z"])
            coordenadas += f" e h {altitude} m"
        distancia = medicao.distancias_m[i] if metodo == "sgl" else medicao.segmentos[i][1]
        segmentos.append((SegmentoMemorial(
            nomes[i], coordenadas, nomes[(i + 1) % len(nomes)],
            formatar_azimute_gms(azimutes.segmentos[i][0], precisao["azimute"]),
            formatar_numero_brasileiro(distancia, precisao["distancia"]),
        ), confrontantes[i]))

    imovel = _campos(dados, (
        ("denominacao", "Denominação"), ("proprietario", "Proprietário ou possuidor"),
        ("endereco", "Endereço ou localidade"), ("municipio", "Município"), ("uf", "UF"),
        ("comarca", "Comarca"), ("matriculas", "Matrícula(s)"),
        ("codigo_incra", "Código do imóvel no INCRA"),
        ("inscricao_imobiliaria", "Inscrição imobiliária"),
    ))
    assinatura = _campos(dados, (
        ("nome_tecnico", "Responsável técnico"), ("titulo_profissional", "Título profissional"),
        ("conselho_profissional", "Conselho profissional"),
        ("registro_profissional", "Registro profissional"), ("rt", "RT"),
        ("credenciamento_incra", "Credenciamento INCRA"),
    ))
    data_emissao = dados["data_emissao"]
    data = f"{data_emissao.day} de {MESES[data_emissao.month - 1]} de {data_emissao.year}"
    local = dados["local_emissao"]
    nome_metodo, tipo_azimute, metodologia = METODOS[metodo]
    src_utm = (
        f"{referencias.sistema_geodesico} / UTM {referencias.fuso}{referencias.hemisferio}"
        f" ({referencias.utm.authid()})"
    )
    if geograficas:
        src_coordenadas = f"Geográficas {referencias.sistema_geodesico} ({referencias.geografico.authid()})"
        if metodo == "utm":
            metodologia += f" SRC de cálculo: {src_utm}."
    else:
        src_coordenadas = src_utm
    return ConteudoMemorial(
        (("Tipo", dados["tipo"].capitalize()), *imovel), dados["descricao_complementar"],
        formatar_numero_brasileiro(medicao.area_m2, precisao["m2"]),
        formatar_numero_brasileiro(medicao.area_ha, precisao["ha"]),
        formatar_numero_brasileiro(medicao.perimetro_m, precisao["distancia"]),
        agrupar_confrontantes(segmentos, incluir_brancos=True),
        nome_metodo, tipo_azimute, metodologia, src_coordenadas,
        f"{local}, {data}" if local else data, assinatura,
    )


def _cabecalho_html(conteudo):
    dados = dict(conteudo.identificacao)
    urbano = dados.get("Tipo") == "Urbano"
    area = ("Área (m²)", conteudo.area_m2) if urbano else ("Área (ha)", conteudo.area_ha)
    linhas = (
        (("Imóvel", dados.get("Denominação")), ("INCRA", dados.get("Código do imóvel no INCRA"))),
        (("Proprietário", dados.get("Proprietário ou possuidor")),),
        (("Município", dados.get("Município")), ("Estado", dados.get("UF"))),
        (("Matrícula(s)", dados.get("Matrícula(s)")),),
        (area, ("Perímetro (m)", conteudo.perimetro)),
        (("Sistema de Referência de Coordenadas", conteudo.referencia),),
        (("Tipo", dados.get("Tipo")), ("Comarca", dados.get("Comarca"))),
        (("Endereço ou localidade", dados.get("Endereço ou localidade")),),
        (("Inscrição imobiliária", dados.get("Inscrição imobiliária")),),
    )
    html = []
    for linha in linhas:
        campos = [(rotulo, valor) for rotulo, valor in linha if valor]
        if campos:
            span = ' colspan="2"' if len(campos) == 1 else ""
            celulas = "".join(
                f"<td{span}><strong>{escape(rotulo)}:</strong> {escape(valor)}</td>"
                for rotulo, valor in campos
            )
            html.append(f"<tr>{celulas}</tr>")
    return "".join(html)


def _perimetro_html(conteudo):
    coordenadas = {s.origem: s.coordenadas for _, grupo in conteudo.grupos for s in grupo}
    inicial = conteudo.grupos[0][1][0].origem

    def vertice(nome):
        return f"vértice <strong>{escape(nome)}</strong>, de coordenadas <strong>{escape(coordenadas[nome])}</strong>"

    trechos = []
    for nome, grupo in conteudo.grupos:
        inicio = (
            f"deste, segue confrontando com <strong>{escape(nome)}</strong>, com "
            if nome else "deste, segue com "
        )
        for i, segmento in enumerate(grupo):
            trecho = (
                f"{escape(conteudo.tipo_azimute)} de {escape(segmento.azimute)} e distância de "
                f"{escape(segmento.distancia)} m até o {vertice(segmento.destino)}"
            )
            trechos.append((inicio if i == 0 else "") + trecho)
    return (
        f"Inicia-se a descrição deste perímetro no {vertice(inicial)}, "
        + "; ".join(trechos) + ", ponto inicial da descrição deste perímetro."
    )


def _assinatura_html(itens):
    dados = dict(itens)
    registro = " - ".join(dados[c] for c in ("Registro profissional", "Conselho profissional") if c in dados)
    nome = dados.get("Responsável técnico")
    linhas = ([nome.upper()] if nome else []) + ([registro.upper()] if registro else [])
    html = "".join(f"<div>{escape(linha)}</div>" for linha in linhas)
    rt = f'<div class="rt">RT: {escape(dados["RT"])}</div>' if dados.get("RT") else ""
    return html + "<div>RESPONSÁVEL TÉCNICO</div>" + rt


def renderizar_html(conteudo, logo_png_base64=None):
    """Renderiza conteúdo preparado, sem consultar a geometria ou o projeto."""
    logo = (f'<img alt="Logomarca" src="data:image/png;base64,{escape(logo_png_base64)}">'
            if logo_png_base64 else "")
    dados = dict(conteudo.identificacao)
    descricao = conteudo.descricao.strip()
    if not descricao:
        tipo = dados.get("Tipo", "").lower()
        imovel = f"imóvel {tipo}".strip()
        nome = f' denominado {dados["Denominação"]}' if dados.get("Denominação") else ""
        descricao = f"O presente memorial descreve o perímetro do {imovel}{nome}."
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>Memorial Descritivo</title>
<style>
@page {{ size: A4 portrait; margin: 22mm 20mm; }}
body {{ margin: 0 auto; max-width: 170mm; padding: 12mm;
       font: 12pt/1.2 "Times New Roman", Times, serif; color: #202020; }}
header {{ text-align: center; margin-bottom: .7em; }}
header img {{ max-width: 50mm; max-height: 18mm; object-fit: contain; }}
h1 {{ font-size: 14pt; font-weight: bold; text-decoration: underline; margin: .4em 0; }}
table {{ width: 100%; border-collapse: collapse; margin-bottom: .7em; }}
td {{ border: 0; padding: 0 .8em .15em 0; vertical-align: top; overflow-wrap: anywhere; }}
p {{ text-align: justify; text-indent: 2em; margin: .5em 0; overflow-wrap: anywhere; }}
.descricao {{ white-space: pre-wrap; }}
.emissao {{ text-align: right; text-indent: 0; margin-top: 1em; }}
.assinatura {{ text-align: center; margin-top: 16mm; break-inside: avoid; }}
.linha {{ border-top: 1px solid; width: 85mm; max-width: 100%; margin: 0 auto; }}
.rt {{ font-size: 10pt; }}
@media print {{ body {{ padding: 0; max-width: none; }} }}
</style>
</head>
<body>
<header>{logo}<h1>MEMORIAL DESCRITIVO</h1></header>
<table aria-label="Identificação do imóvel">{_cabecalho_html(conteudo)}</table>
<p class="descricao">{escape(descricao)}</p>
<p class="perimetro">{_perimetro_html(conteudo)}</p>
<p>Coordenadas apresentadas em {escape(conteudo.referencia)}. Método de cálculo:
{escape(conteudo.metodo)}. {escape(conteudo.metodologia)}</p>
<p class="emissao">{escape(conteudo.emissao)}</p>
<div class="assinatura"><div class="linha"></div>
{_assinatura_html(conteudo.assinatura)}</div>
</body>
</html>
"""
