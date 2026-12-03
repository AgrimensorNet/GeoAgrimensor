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
PyQGIS e Processing disponíveis. O ambiente de referência é QGIS 3.44.8.

```sh
python -m unittest tests.test_importar_pontos
python -m unittest discover -s tests
```

O primeiro comando exemplifica um teste focado. Algumas verificações da suíte
usam `pyproj`, e uma verificação opcional de XLSX usa `openpyxl`. Essas
bibliotecas são usadas nos testes, fora do plugin distribuído.

## Originalidade e privacidade

Envie código e recursos que você possa distribuir sob
[GPL-3.0-or-later](LICENSE). Identifique a origem e a licença de qualquer
componente reaproveitado e preserve os avisos aplicáveis. Use funcionalidades
de outros plugins como referência conceitual e desenvolva uma implementação
própria.

Use somente dados sintéticos em amostras, testes, capturas de tela e relatos
públicos. Mantenha arquivos de clientes, levantamentos reais e saídas
particulares fora das contribuições públicas.
