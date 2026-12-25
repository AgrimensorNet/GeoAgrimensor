# Como contribuir

## Problemas e sugestões

Abra uma [issue](https://github.com/AgrimensorNet/GeoAgrimensor/issues) no
repositório oficial. Para um problema, informe a ferramenta, as versões do
plugin e do QGIS, o sistema operacional, os passos para reproduzir e o
resultado esperado e observado. Para uma sugestão, descreva a necessidade de
agrimensura e um exemplo de uso.

## Código e testes

Mantenha a alteração focada e descreva o que mudou e como foi validado no pull
request. Para mudanças de comportamento, cubra o caso alterado com os testes
pertinentes.

Execute os testes a partir da raiz do repositório, usando o Python do QGIS com
PyQGIS e Processing disponíveis. O ambiente de referência é QGIS LTR 3.44.16.
A faixa declarada é 3.44 a 3.44.99. Para KML/KMZ, use GDAL com LIBKML.

```sh
python -m unittest discover -s tests -p test_importar_pontos.py
python -m unittest discover -s tests
```

O primeiro comando exemplifica um teste focado. Algumas verificações da suíte
de divisão usam `pyproj` como referência de cálculo. Essa biblioteca é
usada nos testes, fora do plugin distribuído.

## Originalidade e privacidade

Envie código e recursos que você possa distribuir sob
[GPL-3.0-or-later](LICENSE). Identifique a origem e a licença de qualquer
componente reaproveitado e preserve os avisos aplicáveis. Use funcionalidades
de outros plugins como referência conceitual e desenvolva uma implementação
própria.

Use somente dados sintéticos em amostras, testes, capturas de tela e relatos
públicos. Mantenha arquivos de clientes, levantamentos reais e saídas
particulares fora das contribuições públicas.
