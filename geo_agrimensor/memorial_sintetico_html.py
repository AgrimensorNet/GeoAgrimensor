"""Renderização da tabela compacta do Memorial Descritivo Sintético."""

from html import escape


def renderizar_sintetico_html(conteudo, _logo=None):
    coordenadas, azimutes, linhas = conteudo
    largura = 3 + len(coordenadas) + len(azimutes)
    subcolunas = "".join(f"<th>{escape(c)}</th>" for c in (*coordenadas, *azimutes))
    corpo = "".join(
        "<tr>" + "".join(f"<td>{escape(valor)}</td>" for valor in linha) + "</tr>"
        for linha in linhas
    )
    return f"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>Memorial Descritivo Sintético</title>
<style>
@page {{ margin: 0; }}
body {{ margin: 0; background: #fff; color: #222; font: 10pt/1.2 Arial, sans-serif; }}
table {{ border-collapse: collapse; }}
th, td {{ border: .5pt solid #444; text-align: center; padding: .15em .35em; }}
th {{ background: #eee; }}
</style>
</head>
<body>
<table>
<thead>
<tr><th colspan="{largura}">MEMORIAL DESCRITIVO SINTÉTICO</th></tr>
<tr><th rowspan="2">Vértice</th><th colspan="{len(coordenadas)}">Coordenadas</th>
<th rowspan="2">Lado</th><th colspan="{len(azimutes)}">Azimutes</th>
<th rowspan="2">Distância (m)</th></tr>
<tr>{subcolunas}</tr>
</thead>
<tbody>{corpo}</tbody>
</table>
</body>
</html>
"""
