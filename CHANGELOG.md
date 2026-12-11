# Histórico de versões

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
