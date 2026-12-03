"""Conteúdo e apresentação do Cálculo Analítico do Memorial."""

from dataclasses import dataclass
from html import escape

from .memorial_descritivo import formatar_azimute_gms, formatar_gms, formatar_numero_brasileiro
from .memorial_html import METODOS


TITULO = "CÁLCULO ANALÍTICO DE ÁREA, PERÍMETRO, AZIMUTES, LADOS E COORDENADAS"


@dataclass(frozen=True)
class ConteudoAnalitico:
    identificacao: tuple[tuple[str, str], ...]
    colunas: tuple[str, ...]
    linhas: tuple[tuple[str, ...], ...]
    totais: tuple[tuple[str, str], ...]
    observacao: str


def preparar_analitico(
    dados, vertices, nomes, medicoes, *, metodo, referencias, mostrar_z, azimutes, precisao,
):
    """Formata as coordenadas e medições já preparadas pelo diálogo."""
    medicao = medicoes[metodo]
    colunas = ["Estação", "Vante", "Leste (m)", "Norte (m)"]
    if mostrar_z:
        colunas.append("Altura (h) [m]")
    if "utm" in azimutes:
        colunas.append("Azimute Plano")
    if "elip" in azimutes:
        colunas.append("Azimute Verdadeiro")
    colunas.extend(("Distância (m)", "Longitude", "Latitude"))

    linhas = []
    for i, vertice in enumerate(vertices):
        linha = [
            nomes[i], nomes[(i + 1) % len(nomes)],
            formatar_numero_brasileiro(vertice.este, precisao["utm"]),
            formatar_numero_brasileiro(vertice.norte, precisao["utm"]),
        ]
        if mostrar_z:
            linha.append(formatar_numero_brasileiro(vertice.z, precisao["z"]))
        for tipo in ("utm", "elip"):
            if tipo in azimutes:
                linha.append(formatar_azimute_gms(
                    medicoes[tipo].segmentos[i][0], precisao["azimute"]
                ))
        distancia = medicao.distancias_m[i] if metodo == "sgl" else medicao.segmentos[i][1]
        linha.extend((
            formatar_numero_brasileiro(distancia, precisao["distancia"]),
            formatar_gms(vertice.longitude, "longitude", precisao["gms"]),
            formatar_gms(vertice.latitude, "latitude", precisao["gms"]),
        ))
        linhas.append(tuple(linha))

    municipio_uf = " - ".join(filter(None, (dados.get("municipio"), dados.get("uf"))))
    nome_metodo, _, observacao = METODOS[metodo]
    identificacao = (
        ("Imóvel", dados.get("denominacao")),
        ("Município-UF", municipio_uf),
        ("SGR", f"{referencias.sistema_geodesico} ({referencias.geografico.authid()})"),
        ("Projeção", f"UTM {referencias.fuso}{referencias.hemisferio} ({referencias.utm.authid()})"),
        ("Método de cálculo", nome_metodo),
    )
    totais = (
        ("Perímetro (m)", formatar_numero_brasileiro(medicao.perimetro_m, precisao["distancia"])),
        ("Área total (m²)", formatar_numero_brasileiro(medicao.area_m2, precisao["m2"])),
        ("Área total (ha)", formatar_numero_brasileiro(medicao.area_ha, precisao["ha"])),
    )
    return ConteudoAnalitico(
        tuple((rotulo, valor) for rotulo, valor in identificacao if valor),
        tuple(colunas), tuple(linhas), totais, observacao,
    )


def renderizar_analitico_html(conteudo, logo_png_base64=None):
    identificacao = "".join(
        f"<div><strong>{escape(rotulo)}:</strong> {escape(valor)}</div>\n"
        for rotulo, valor in conteudo.identificacao
    )
    perimetro, area_m2, area_ha = (escape(valor) for _, valor in conteudo.totais)
    logo = (f'<img alt="Logomarca" src="data:image/png;base64,{escape(logo_png_base64)}">'
            if logo_png_base64 else "")
    cabecalho = "".join(f'<th scope="col">{escape(c)}</th>' for c in conteudo.colunas)
    linhas = "".join(
        "<tr>" + "".join(f"<td>{escape(celula)}</td>" for celula in linha) + "</tr>"
        for linha in conteudo.linhas
    )
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>{TITULO}</title>
<style>
@page {{ size: A4 landscape; margin: 10mm; }}
body {{ margin: 0 auto; max-width: 277mm; padding: 6mm;
       font: 12pt/1.2 "Times New Roman", Times, serif; color: #202020; }}
header {{ text-align: center; }}
header img {{ display: block; margin: 0 auto; width: auto; height: auto;
              max-width: min(55mm, 100%); max-height: 20mm; }}
h1 {{ font-size: 14pt; font-weight: bold; margin: .4em 0; }}
.identificacao {{ margin: .5em 0; overflow-wrap: anywhere; }}
table {{ border-collapse: collapse; table-layout: auto; width: 100%; font-size: 11pt; }}
thead {{ display: table-header-group; }}
th, td {{ border: .5pt solid #444; padding: .12em .25em; text-align: center; }}
th {{ font-weight: bold; }}
tr {{ break-inside: avoid; }}
td {{ overflow-wrap: anywhere; }}
.resumo {{ margin-top: .5em; break-inside: avoid; overflow-wrap: anywhere; }}
@media print {{ body {{ padding: 0; max-width: none; }} }}
</style>
</head>
<body>
<header>{logo}<h1>{TITULO}</h1></header>
<div class="identificacao">{identificacao}</div>
<table aria-label="Cálculo analítico dos segmentos">
<thead><tr>{cabecalho}</tr></thead>
<tbody>{linhas}</tbody>
</table>
<div class="resumo">
<div><strong>Perímetro:</strong> {perimetro} m</div>
<div><strong>Área Total:</strong> {area_m2} m² / {area_ha} ha</div>
<div><strong>Observação:</strong> {escape(conteudo.observacao)}</div>
</div>
</body>
</html>
"""
