# Histórico de versões

## 0.3.0 — Geo Agrimensor

- Reúne Importar Pontos, Definir SRC em UTM, GeoXYZ, Medir Camadas,
  Dividir Polígonos, Importar KML/KMZ e Extrair Feições Selecionadas.
- Preserva os identificadores da versão 0.2.1. Importar Pontos permite
  rotular pelos códigos da tabela. A ativação aceita uma camada raster ativa.
- KML/KMZ usa GDAL com LIBKML e enquadra as camadas importadas.
  A extração mantém o SRC original ou reprojeta a seleção em uma cópia.
- Atualiza a identidade, os créditos de Wermison Sousa e os metadados
  bilíngues. A pesquisa aceita Geo Agrimensor e GeoAgrimensor.
  O canal oficial no YouTube abre pelo botão ou pelo menu.
- Declara QGIS 3.44 a 3.44.99 e registra a validação no QGIS LTR 3.44.16.

## 0.2.1 — Correção de classificação

- Define a edição estável como `experimental=False` nos metadados do catálogo
  do QGIS.
- Mantém a faixa declarada de QGIS 3.44.x e registra os testes manuais em
  QGIS 3.44.8 e 3.44.16 no mesmo computador Windows.

## 0.2.0 — GeoTools Free

- Inclui Importar Pontos, Definir SRC em UTM, Medir Camadas e Dividir Polígonos.
- Preserva a identidade de instalação e os IDs Processing das quatro ferramentas.
- Incorpora um ícone PNG para o catálogo, derivado do SVG existente.
- A migração substitui a instalação pública 0.1.0. Fluxos que chamem GeoXYZ ou
  Memorial Descritivo precisam de uma edição que inclua essas ferramentas.

## 0.1.0 — 2026-12-03

- **Importar Pontos** cria pontos 2D e 3D a partir de tabelas, preserva atributos
  e aceita coordenadas em graus, minutos e segundos.
- **Definir SRC em UTM** configura o SRC SIRGAS 2000 / UTM do projeto a partir do
  centro do mapa.
- **GeoXYZ** importa pontos por coordenadas ou WKT e exporta pontos selecionados
  para WKT na área de transferência ou em TXT.
- **Medir Camadas** calcula comprimentos, áreas e perímetros pelos métodos
  Cartesiano / UTM, Elipsoidal (GRS80) e SGL, com campos de medição dinâmicos.
- **Dividir Polígonos** oferece partes iguais, área desejada, porcentagem e
  parcelas sucessivas, com cortes paralelos à linha de referência.
- **Memorial Descritivo** reúne vértices, medidas, azimutes, confrontantes e
  dados do imóvel. Exporta o Memorial Descritivo em HTML, TXT e ODT, e o Cálculo
  Analítico e o Memorial Sintético em HTML, ODT, ODS e XLSX.
