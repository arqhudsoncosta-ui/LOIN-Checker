# LOIN-Checker

Verificador de conformidade BIM para modelos IFC contra requisitos LOIN conforme a norma **ISO/DIS 7817-3:2026**.

Desenvolvido como instrumento metodológico de dissertação de mestrado no PPG FECFAU / UNICAMP.

## Funcionalidades

- Leitura de documentos XML LOIN (com e sem prefixo loin:)
- Verificação de PropertySets e propriedades em modelos IFC
- Validação XSD do documento LOIN contra o schema da norma
- Verificação geométrica (Dimensionality, Appearance, ParametricBehaviour, Placeholder)
- Relatório HTML com layout equivalente ao plugin Navisworks
- Exportação CSV
- Modo contínuo --watch para pipelines de entrega de modelos
- Interface grafica .exe sem necessidade de instalar Python

## Como usar

### Interface grafica
Execute LOIN-Checker.exe e siga as instrucoes na tela.

### Linha de comando
pip install ifcopenshell
python loin_checker.py modelo.ifc loin.xml --output relatorio.html

### Gerar o .exe
Execute INSTALAR_E_GERAR_EXE.bat

## Normas de referencia

- ISO/DIS 7817-3:2026
- ISO 23387:2025
- ISO 19650-2:2018
- ISO 16739-1:2024

## Licenca

MIT License

## Citacao

A preencher apos publicacao
