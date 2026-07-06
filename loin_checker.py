"""
loin_checker.py
===============
Verificador de conformidade LOIN para modelos IFC.
Equivalente funcional ao plugin LOIN-Checker (C#/.NET / Autodesk Navisworks).

Referência normativa: ISO/DIS 7817-3:2026
Dependência: ifcopenshell  →  pip install ifcopenshell

Uso:
    python loin_checker.py modelo.ifc loin_viga_longarina.xml
    python loin_checker.py modelo.ifc loin_viga_longarina.xml --output relatorio.html
    python loin_checker.py modelo.ifc loin_viga_longarina.xml --output relatorio.json
    python loin_checker.py modelo.ifc loin_viga_longarina.xml --output relatorio.csv
    python loin_checker.py modelo.ifc loin_viga_longarina.xml --watch   # modo contínuo
"""

import sys
import re
import json
import csv
import time
import argparse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Optional

try:
    import ifcopenshell
    import ifcopenshell.util.element as ifc_util
except ImportError:
    print("Erro: ifcopenshell não encontrado. Execute: pip install ifcopenshell")
    sys.exit(1)

_WEASYPRINT = False

try:
    from lxml import etree as lxml_etree
    _LXML = True
except ImportError:
    _LXML = False


# ── Namespaces do XML LOIN ──────────────────────────────────────────────────
NS = {
    "loin": "https://iso.org/2024/LOIN",
    "dt":   "https://standards.iso.org/iso/23387/ed-2/en/",
}

NS_LOIN = "https://iso.org/2024/LOIN"
NS_DT   = "https://standards.iso.org/iso/23387/ed-2/en/"

def _find(el, tag_local):
    """
    Busca um elemento filho por tag local, aceitando:
      - sem namespace      (XML sem elementFormDefault=qualified  — padrão norma)
      - com namespace LOIN (XML com elementFormDefault=qualified  — nossos XMLs antigos)
    Retorna o primeiro encontrado ou None.
    """
    if el is None:
        return None
    # sem namespace (padrão correto do XSD oficial)
    found = el.find(tag_local)
    if found is not None:
        return found
    # com namespace loin: (XMLs gerados anteriormente)
    found = el.find(f"{{{NS_LOIN}}}{tag_local}")
    if found is not None:
        return found
    return None

def _findall(el, tag_local):
    """Mesmo que _find mas retorna lista."""
    if el is None:
        return []
    results = el.findall(tag_local)
    if results:
        return results
    return el.findall(f"{{{NS_LOIN}}}{tag_local}")

def _findall_root(root, xpath_local):
    """
    Busca por XPath simples a partir da raiz, tentando com e sem namespace LOIN.
    Suporta apenas .//Tag e Tag/SubTag (sem predicados).
    """
    results = root.findall(xpath_local)
    if results:
        return results
    # converte cada segmento para namespace qualificado
    parts = xpath_local.lstrip('./').split('/')
    ns_xpath = './/' + '/'.join(f"{{{NS_LOIN}}}{p}" for p in parts)
    return root.findall(ns_xpath)



# ── Estruturas de dados ─────────────────────────────────────────────────────

@dataclass
class ResultadoXSD:
    """Resultado da validação do XML contra o XSD da norma ISO/DIS 7817-3:2026."""
    valido:       bool
    erros:        list = field(default_factory=list)   # lista de strings com mensagens
    avisos:       list = field(default_factory=list)
    xsd_path:     str  = ""
    metodo:       str  = ""   # 'lxml' | 'interno'



@dataclass
class ResultadoGeom:
    """Resultado de uma verificação geométrica de um elemento IFC."""
    elemento_guid: str
    elemento_nome: str
    aspecto:       str   # Dimensionality | Appearance | ParametricBehaviour | Placeholder
    esperado:      str   # valor do XML LOIN
    encontrado:    str   # valor/estado no IFC
    status:        str   # OK | FALHA | AVISO
    detalhe:       str = ""


@dataclass
class RequisitoProp:
    """Requisito de uma propriedade individual, lido do XML LOIN."""
    guid:         str
    nome:         str           # dt:Name do XML
    grupo:        str           # nome do GroupOfProperties pai
    tipo_dado:    str           # STRING | REAL | INTEGER | BOOLEAN
    min_inclusive: Optional[float] = None
    max_inclusive: Optional[float] = None
    possible_values: Optional[list] = None


@dataclass
class ResultadoProp:
    """Resultado da verificação de uma propriedade em um elemento IFC."""
    elemento_guid:  str
    elemento_nome:  str
    ifc_type:       str
    grupo:          str
    propriedade:    str
    status:         str         # OK | PSET_AUSENTE | PROP_AUSENTE | TIPO_INVALIDO | RANGE_VIOLADO
    valor_encontrado: Optional[str] = None
    detalhe:        str = ""


@dataclass
class RelatorioVerificacao:
    """Relatório completo de uma execução de verificação."""
    arquivo_ifc:    str
    arquivo_loin:   str
    data_execucao:  str
    duracao_s:      float
    total_elementos: int
    total_checks:   int
    total_ok:       int
    total_falhas:   int
    resultados:     list = field(default_factory=list)
    emitido_por:    str = ""
    empresa:        str = ""
    setor:          str = ""
    revisao:        str = ""
    xsd_resultado:  object = None   # ResultadoXSD | None
    geom_resultados: list  = field(default_factory=list)  # [ResultadoGeom]

    @property
    def percentual_conformidade(self) -> float:
        if self.total_checks == 0:
            return 0.0
        return round(self.total_ok / self.total_checks * 100, 1)


# ── Validação XSD ────────────────────────────────────────────────────────────

# XSD embutido corrigido da norma ISO/DIS 7817-3:2026
# Correções aplicadas vs. Annex B original:
#   1. namespace http (não https) no XMLSchema
#   2. elementFormDefault="unqualified" explícito
#   3. dt:GUID em Specification removido (não consta no XSD oficial)
_XSD_LOIN_INLINE = """<?xml version="1.0" encoding="UTF-8"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
    targetNamespace="https://iso.org/2024/LOIN"
    xmlns="https://iso.org/2024/LOIN"
    xmlns:dt="https://standards.iso.org/iso/23387/ed-2/en/"
    elementFormDefault="unqualified"
    attributeFormDefault="unqualified">

  <xs:import namespace="https://standards.iso.org/iso/23387/ed-2/en/"
             schemaLocation="https://standards.iso.org/iso/23387/ed-2/en/ISO_23387_AnnexE_XSD.xsd"/>

  <xs:simpleType name="EMailAddressType">
    <xs:restriction base="xs:string">
      <xs:pattern value="[^@]+@[^.]+[.].+"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:complexType name="ActorType">
    <xs:sequence>
      <xs:element name="Role" type="dt:MultiLanguageTextType"/>
      <xs:element name="Description" type="dt:MultiLanguageTextType" minOccurs="0"/>
      <xs:element name="EMailAddress" type="EMailAddressType" minOccurs="0"/>
    </xs:sequence>
    <xs:attribute name="firstName" type="xs:string" use="optional"/>
    <xs:attribute name="lastName"  type="xs:string" use="optional"/>
    <xs:attribute ref="dt:GUID" use="required"/>
  </xs:complexType>

  <xs:complexType name="PurposeType">
    <xs:sequence>
      <xs:choice maxOccurs="unbounded">
        <xs:element name="Name"       type="dt:MultiLanguageTextType"/>
        <xs:element name="Definition" type="dt:MultiLanguageTextType" minOccurs="0"/>
      </xs:choice>
    </xs:sequence>
    <xs:attribute ref="dt:GUID" use="required"/>
  </xs:complexType>

  <xs:complexType name="InformationDeliveryMilestoneType">
    <xs:sequence>
      <xs:element name="Name"        type="dt:MultiLanguageTextType"/>
      <xs:element name="Description" type="dt:MultiLanguageTextType" minOccurs="0" maxOccurs="unbounded"/>
    </xs:sequence>
    <xs:attribute name="Date" type="xs:dateTime" use="optional"/>
    <xs:attribute ref="dt:GUID" use="required"/>
  </xs:complexType>

  <xs:complexType name="PrerequisitesType">
    <xs:sequence>
      <xs:element name="Purpose"                    type="PurposeType"/>
      <xs:element name="InformationDeliveryMilestone" type="InformationDeliveryMilestoneType"/>
      <xs:element name="ProvidingActor"             type="ActorType"/>
      <xs:element name="ReceivingActor"             type="ActorType"/>
    </xs:sequence>
    <xs:attribute ref="dt:GUID" use="required"/>
  </xs:complexType>

  <xs:simpleType name="ShapeAssemblyEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="SingleObjectSingularShape"/>
      <xs:enumeration value="SingleObjectMultipleShapes"/>
      <xs:enumeration value="MultipleObjects"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="ShapeRepresentationEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="SingleBoundingPrimitive"/>
      <xs:enumeration value="OuterShellAsSingularShape"/>
      <xs:enumeration value="OuterShellAsSeparateShapes"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="InsideGeometryEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="NoInsideGeometry"/>
      <xs:enumeration value="InsideGeometryAsPartOfShape"/>
      <xs:enumeration value="SeparateShapes"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="ConnectionsEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="NoConnections"/>
      <xs:enumeration value="ConnectionsAsPartOfShape"/>
      <xs:enumeration value="SeparateShapes"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="OpeningsEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="NoOpenings"/>
      <xs:enumeration value="OpeningsAsPartOfShape"/>
      <xs:enumeration value="SeparateShapes"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="OperatingAndClearanceZonesEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="NoZones"/>
      <xs:enumeration value="ZonesAsPartOfShape"/>
      <xs:enumeration value="SeparateShapes"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="FeaturesEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="NoFeatures"/>
      <xs:enumeration value="FeaturesAsPartOfShape"/>
      <xs:enumeration value="SeparateShapes"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:complexType name="ShapeInfluenceType">
    <xs:sequence>
      <xs:element name="InsideGeometry"            type="InsideGeometryEnum" minOccurs="0"/>
      <xs:element name="Connections"               type="ConnectionsEnum" minOccurs="0"/>
      <xs:element name="Openings"                  type="OpeningsEnum" minOccurs="0"/>
      <xs:element name="OperatingAndClearanceZones" type="OperatingAndClearanceZonesEnum" minOccurs="0"/>
      <xs:element name="Features"                  type="FeaturesEnum" minOccurs="0"/>
    </xs:sequence>
  </xs:complexType>

  <xs:complexType name="DetailType">
    <xs:sequence>
      <xs:element name="ShapeAssembly"    type="ShapeAssemblyEnum" minOccurs="0"/>
      <xs:element name="ShapeRepresentation" type="ShapeRepresentationEnum" minOccurs="0"/>
      <xs:element name="ShapeInfluence"   type="ShapeInfluenceType" minOccurs="0"/>
    </xs:sequence>
  </xs:complexType>

  <xs:simpleType name="DimensionalityEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="0D"/><xs:enumeration value="1D"/>
      <xs:enumeration value="2D"/><xs:enumeration value="3D"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="AppearanceEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequired"/>
      <xs:enumeration value="NoAppearanceInformation"/>
      <xs:enumeration value="SymbolicByMapping"/>
      <xs:enumeration value="SingularMaterial"/>
      <xs:enumeration value="MultipleMaterials"/>
      <xs:enumeration value="ConceptualAppearance"/>
      <xs:enumeration value="RealisticAppearance"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="ParametricBehaviourEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotRequested"/>
      <xs:enumeration value="Requested"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:simpleType name="PositioningEnum">
    <xs:restriction base="xs:string">
      <xs:enumeration value="NotDefined"/>
      <xs:enumeration value="Absolute"/>
      <xs:enumeration value="Relative"/>
    </xs:restriction>
  </xs:simpleType>

  <xs:complexType name="PositioningType">
    <xs:sequence>
      <xs:element name="RelativeOrAbsolute" type="PositioningEnum"/>
      <xs:element name="ReferenceObject"    type="xs:string" minOccurs="0"/>
    </xs:sequence>
  </xs:complexType>

  <xs:complexType name="GeometricalInformationType">
    <xs:sequence>
      <xs:element name="Detail"             type="DetailType" minOccurs="0"/>
      <xs:element name="Dimensionality"     type="DimensionalityEnum" minOccurs="0"/>
      <xs:element name="Appearance"         type="AppearanceEnum" minOccurs="0"/>
      <xs:element name="ParametricBehaviour" type="ParametricBehaviourEnum" minOccurs="0"/>
      <xs:element name="Location"           type="PositioningType" minOccurs="0"/>
    </xs:sequence>
    <xs:attribute ref="dt:GUID" use="required"/>
    <xs:attribute name="placeholder" type="xs:boolean" default="false"/>
  </xs:complexType>

  <xs:complexType name="FormatType">
    <xs:sequence>
      <xs:element name="FormatName"    type="dt:MultiLanguageTextType" maxOccurs="unbounded"/>
      <xs:element name="FormatVersion" type="dt:MultiLanguageTextType" maxOccurs="unbounded"/>
    </xs:sequence>
    <xs:attribute ref="dt:GUID" use="optional"/>
  </xs:complexType>

  <xs:complexType name="RequiredDocumentType">
    <xs:sequence>
      <xs:element name="Name"        type="dt:MultiLanguageTextType"/>
      <xs:element name="Description" type="dt:MultiLanguageTextType" minOccurs="0" maxOccurs="unbounded"/>
      <xs:element name="Format"      type="FormatType"/>
    </xs:sequence>
    <xs:attribute name="type"    type="xs:string" use="optional"/>
    <xs:attribute name="form"    type="xs:string" use="optional"/>
    <xs:attribute name="content" type="xs:string" use="optional"/>
    <xs:attribute ref="dt:GUID" use="required"/>
  </xs:complexType>

  <xs:complexType name="DocumentationType">
    <xs:sequence>
      <xs:element name="Document" type="RequiredDocumentType" minOccurs="0" maxOccurs="unbounded"/>
    </xs:sequence>
    <xs:attribute ref="dt:GUID" use="required"/>
  </xs:complexType>

  <xs:complexType name="SpecificationPerObjectTypeType">
    <xs:complexContent>
      <xs:extension base="dt:ConceptType">
        <xs:sequence>
          <xs:element name="ObjectType" type="dt:ObjectTypeType"/>
          <xs:element name="AlphanumericalInformation" minOccurs="0">
            <xs:complexType>
              <xs:sequence>
                <xs:element name="Property" type="dt:PropertyType" minOccurs="0" maxOccurs="unbounded"/>
                <xs:element name="QuantityKind" type="dt:QuantityKindType" minOccurs="0" maxOccurs="unbounded"/>
                <xs:element name="GroupsOfProperties" minOccurs="0">
                  <xs:complexType>
                    <xs:sequence>
                      <xs:element name="GroupOfProperties" type="dt:GroupOfPropertiesType" minOccurs="0" maxOccurs="unbounded"/>
                    </xs:sequence>
                  </xs:complexType>
                </xs:element>
                <xs:element name="Unit" type="dt:UnitType" minOccurs="0" maxOccurs="unbounded"/>
                <xs:element name="Dimension" type="dt:DimensionType" minOccurs="0" maxOccurs="unbounded"/>
              </xs:sequence>
              <xs:attribute ref="dt:GUID" use="required"/>
            </xs:complexType>
          </xs:element>
          <xs:element name="Documentation"        type="DocumentationType" minOccurs="0"/>
          <xs:element name="GeometricalInformation" type="GeometricalInformationType" minOccurs="0"/>
        </xs:sequence>
      </xs:extension>
    </xs:complexContent>
  </xs:complexType>

  <xs:complexType name="SpecificationType">
    <xs:sequence>
      <xs:element name="Prerequisites"             type="PrerequisitesType"/>
      <xs:element name="SpecificationPerObjectType" type="SpecificationPerObjectTypeType"
                  minOccurs="0" maxOccurs="unbounded"/>
    </xs:sequence>
    <xs:attribute name="name" type="xs:string" use="required"/>
    <xs:attribute ref="dt:GUID" use="required"/>
  </xs:complexType>

  <xs:element name="LevelOfInformationNeed">
    <xs:complexType>
      <xs:sequence>
        <xs:element name="Specification" type="SpecificationType"
                    minOccurs="1" maxOccurs="unbounded"/>
      </xs:sequence>
    </xs:complexType>
  </xs:element>

</xs:schema>"""


def validar_xml_xsd(caminho_xml: str, caminho_xsd: str = None) -> "ResultadoXSD":
    """
    Valida o documento XML contra o XSD da norma ISO/DIS 7817-3:2026.

    Se caminho_xsd for fornecido, usa esse arquivo.
    Caso contrário, usa o XSD embutido corrigido.

    Requer lxml para validação completa. Sem lxml, faz verificação estrutural básica.
    """
    erros = []
    avisos = []

    # ── Verifica bem-formação primeiro ──────────────────────────────────────
    try:
        ET.parse(caminho_xml)
    except ET.ParseError as e:
        return ResultadoXSD(valido=False, erros=[f"XML mal formado: {e}"], metodo="interno")

    # ── Validação XSD com lxml ───────────────────────────────────────────────
    if _LXML:
        try:
            import tempfile, os
            from lxml import etree

            # Carrega o XML
            xml_doc = etree.parse(caminho_xml)

            # Carrega o XSD (arquivo externo ou embutido)
            if caminho_xsd and Path(caminho_xsd).exists():
                xsd_doc = etree.parse(caminho_xsd)
                xsd_path = caminho_xsd
            else:
                # Usa XSD embutido — só valida estrutura LOIN (sem ISO 23387)
                xsd_doc = etree.fromstring(_XSD_LOIN_INTERNO.encode())
                xsd_path = "XSD embutido (estrutura LOIN)"

            schema = etree.XMLSchema(xsd_doc)
            valido = schema.validate(xml_doc)

            for err in schema.error_log:
                erros.append(f"Linha {err.line}: {err.message}")

            return ResultadoXSD(
                valido=valido, erros=erros, avisos=avisos,
                xsd_path=xsd_path, metodo="lxml"
            )

        except Exception as e:
            avisos.append(f"lxml disponível mas falhou: {e}")

    # ── Fallback: verificação estrutural interna (sem lxml) ──────────────────
    return _validar_estrutura_interna(caminho_xml)


def _validar_estrutura_interna(caminho_xml: str) -> "ResultadoXSD":
    """
    Verificação estrutural sem lxml.
    Checa: namespaces, elementos obrigatórios, enumerações, atributos dt:GUID.
    """
    erros = []
    avisos = []

    try:
        tree = ET.parse(caminho_xml)
        root = tree.getroot()
        raw  = open(caminho_xml, 'rb').read()
    except Exception as e:
        return ResultadoXSD(valido=False, erros=[str(e)], metodo="interno")

    NS_LOIN_OK = b'https://iso.org/2024/LOIN'
    NS_DT_OK   = b'https://standards.iso.org/iso/23387/ed-2/en/'

    # 1. Namespaces
    if NS_LOIN_OK not in raw:
        erros.append("Namespace LOIN ausente ou incorreto. Esperado: https://iso.org/2024/LOIN")
    if NS_DT_OK not in raw:
        erros.append("Namespace dt ausente ou incorreto. Esperado: https://standards.iso.org/iso/23387/ed-2/en/")

    # 2. Elementos obrigatórios
    obrigatorios = ["Specification", "Prerequisites", "Purpose",
                    "InformationDeliveryMilestone", "ProvidingActor", "ReceivingActor"]
    for el in obrigatorios:
        found = (root.find(f".//{el}") is not None or
                 root.find(f".//{{{NS_LOIN_OK.decode()}}}{el}") is not None)
        if not found:
            erros.append(f"Elemento obrigatório ausente: <{el}>")

    # 3. Enumerações
    ENUMS = {
        "ShapeAssembly":             ["NotRequired","SingleObjectSingularShape","SingleObjectMultipleShapes","MultipleObjects"],
        "ShapeRepresentation":       ["NotRequired","SingleBoundingPrimitive","OuterShellAsSingularShape","OuterShellAsSeparateShapes"],
        "InsideGeometry":            ["NotRequired","NoInsideGeometry","InsideGeometryAsPartOfShape","SeparateShapes"],
        "Connections":               ["NotRequired","NoConnections","ConnectionsAsPartOfShape","SeparateShapes"],
        "Openings":                  ["NotRequired","NoOpenings","OpeningsAsPartOfShape","SeparateShapes"],
        "OperatingAndClearanceZones":["NotRequired","NoZones","ZonesAsPartOfShape","SeparateShapes"],
        "Features":                  ["NotRequired","NoFeatures","FeaturesAsPartOfShape","SeparateShapes"],
        "Dimensionality":            ["NotRequired","0D","1D","2D","3D"],
        "Appearance":                ["NotRequired","NoAppearanceInformation","SymbolicByMapping",
                                      "SingularMaterial","MultipleMaterials","ConceptualAppearance","RealisticAppearance"],
        "ParametricBehaviour":       ["NotRequested","Requested"],
        "RelativeOrAbsolute":        ["NotDefined","Absolute","Relative"],
    }

    for tag, valores_validos in ENUMS.items():
        for el in list(root.iter(tag)) + list(root.iter(f"{{{NS_LOIN_OK.decode()}}}{tag}")):
            val = (el.text or "").strip()
            if val and val not in valores_validos:
                erros.append(f"<{tag}>: valor '{val}' inválido. Válidos: {valores_validos}")

    # 4. dt:GUID obrigatório nos elementos principais
    NS_DT_STR = NS_DT_OK.decode()
    GUID_ATTR = f"{{{NS_DT_STR}}}GUID"
    para_guid = ["Prerequisites","Purpose","InformationDeliveryMilestone",
                 "ProvidingActor","ReceivingActor","AlphanumericalInformation",
                 "GeometricalInformation"]
    for tag in para_guid:
        for el in list(root.iter(tag)) + list(root.iter(f"{{{NS_LOIN_OK.decode()}}}{tag}")):
            if not el.get(GUID_ATTR):
                erros.append(f"<{tag}>: atributo dt:GUID obrigatório ausente")

    # 5. Property sem dt:Name
    for prop in list(root.iter("Property")) + list(root.iter(f"{{{NS_LOIN_OK.decode()}}}Property")):
        nome_el = prop.find(f"{{{NS_DT_STR}}}Name")
        if nome_el is None or not (nome_el.text or "").strip():
            guid = prop.get(GUID_ATTR, "?")
            erros.append(f"<Property dt:GUID='{guid}'>: dt:Name ausente ou vazio")

    # 6. Aviso se lxml não disponível
    if not _LXML:
        avisos.append("lxml não instalado — validação estrutural básica (sem XSD completo). "
                      "Para validação completa: pip install lxml")

    return ResultadoXSD(
        valido=len(erros) == 0,
        erros=erros, avisos=avisos,
        xsd_path="verificação estrutural interna",
        metodo="interno"
    )

# Alias usado pelo validar_xml_xsd
_XSD_LOIN_INTERNO = _XSD_LOIN_INLINE


# ── Parser do XML LOIN ──────────────────────────────────────────────────────

def parse_loin(caminho_xml: str) -> dict[str, list[RequisitoProp]]:
    """
    Lê o XML LOIN e retorna um dicionário:
        { ifc_class: [RequisitoProp, ...] }

    Aceita XMLs nos dois formatos da norma:
      - Sem prefixo nos elementos locais (elementFormDefault=unqualified — XSD oficial)
      - Com prefixo loin: nos elementos locais (elementFormDefault=qualified — XMLs legados)
    """
    tree = ET.parse(caminho_xml)
    root = tree.getroot()

    resultado: dict[str, list[RequisitoProp]] = {}

    for spec in _findall_root(root, "Specification"):
        for spOT in _findall(spec, "SpecificationPerObjectType"):

            # ── Determina a classe IFC ───────────────────────────────────────
            obj_type = _find(spOT, "ObjectType")
            ifc_class = _extrair_classe_ifc(obj_type)
            if not ifc_class:
                continue

            alpha = _find(spOT, "AlphanumericalInformation")
            if alpha is None:
                continue

            # ── Lê todas as Properties e indexa por GUID ────────────────────
            props_por_guid: dict[str, RequisitoProp] = {}
            for prop_el in _findall(alpha, "Property"):
                guid   = prop_el.get(f"{{{NS_DT}}}GUID", "")
                nome   = _text(prop_el.find(f"{{{NS_DT}}}Name"))
                dtype_el = prop_el.find(f"{{{NS_DT}}}DataType")
                dtype  = _dt_name(dtype_el)
                min_v  = _min_inclusive(dtype_el)
                max_v  = _max_inclusive(dtype_el)
                pv     = _possible_values(dtype_el)

                props_por_guid[guid] = RequisitoProp(
                    guid=guid, nome=nome, grupo="",
                    tipo_dado=dtype, min_inclusive=min_v, max_inclusive=max_v,
                    possible_values=pv
                )

            # ── Mapeia cada Property ao seu GroupOfProperties ────────────────
            grupos_el = _find(alpha, "GroupsOfProperties")
            if grupos_el is not None:
                for grp in _findall(grupos_el, "GroupOfProperties"):
                    nome_grp = _text(grp.find(f"{{{NS_DT}}}Name"))
                    for ref in grp.findall(f"{{{NS_DT}}}HasPropertyRef"):
                        ref_guid = ref.get(f"{{{NS_DT}}}GUID", "")
                        if ref_guid in props_por_guid:
                            props_por_guid[ref_guid].grupo = nome_grp

            resultado.setdefault(ifc_class, []).extend(props_por_guid.values())

    return resultado


def _extrair_classe_ifc(obj_type_el) -> Optional[str]:
    """
    Extrai o nome da classe IFC do ObjectType.
    Tenta: referenceURI buildingSMART → dt:Name começando com Ifc → dt:Name qualquer.
    """
    if obj_type_el is None:
        return None
    # 1. dt:ReferenceDocumentRef com URI buildingSMART
    ref = obj_type_el.find(f"{{{NS_DT}}}ReferenceDocumentRef")
    if ref is not None:
        uri = ref.get(f"{{{NS_DT}}}referenceURI", "")
        m = re.search(r"/class/(Ifc\w+)", uri)
        if m:
            return m.group(1)
    # 2. dt:Name começando com "Ifc"
    nome = _text(obj_type_el.find(f"{{{NS_DT}}}Name"))
    if nome.startswith("Ifc"):
        return nome
    # 3. dt:Name qualquer (ex: "Wing Wall" — não é classe IFC diretamente)
    return nome if nome else None


def _text(el) -> str:
    return (el.text or "").strip() if el is not None else ""


def _dt_name(dtype_el) -> str:
    if dtype_el is None:
        return "STRING"
    return dtype_el.get("name", "STRING").upper()


def _min_inclusive(dtype_el) -> Optional[float]:
    """Suporta MinInclusive e MinExclusive."""
    if dtype_el is None:
        return None
    for tag in (f"{{{NS_DT}}}MinInclusive", f"{{{NS_DT}}}MinExclusive"):
        el = dtype_el.find(tag)
        if el is not None:
            try:
                return float(el.get("value", ""))
            except ValueError:
                pass
    return None


def _max_inclusive(dtype_el) -> Optional[float]:
    """Suporta MaxInclusive e MaxExclusive."""
    if dtype_el is None:
        return None
    for tag in (f"{{{NS_DT}}}MaxInclusive", f"{{{NS_DT}}}MaxExclusive"):
        el = dtype_el.find(tag)
        if el is not None:
            try:
                return float(el.get("value", ""))
            except ValueError:
                pass
    return None



def _possible_values(dtype_el) -> Optional[list]:
    """
    Extrai lista de valores permitidos de dt:PossibleValues/dt:ValueList/dt:Value.
    Retorna lista de strings ou None se não houver PossibleValues.
    """
    if dtype_el is None:
        return None
    pv = dtype_el.find(f"{{{NS_DT}}}PossibleValues")
    if pv is None:
        return None
    valores = []
    for vl in pv.findall(f"{{{NS_DT}}}ValueList"):
        for v in vl.findall(f"{{{NS_DT}}}Value"):
            if v.text:
                valores.append(v.text.strip())
    return valores if valores else None



def _ler_requisitos_geometricos(caminho_xml: str) -> dict:
    """
    Lê os requisitos geométricos do XML LOIN.
    Retorna dict com: dimensionality, appearance, parametric, placeholder,
                      shape_assembly, shape_representation, inside_geometry,
                      connections, openings, zones, features, location
    """
    try:
        tree = ET.parse(caminho_xml)
        root = tree.getroot()
        geo  = _find(_findall_root(root, "SpecificationPerObjectType")[0]
                     if _findall_root(root, "SpecificationPerObjectType") else None,
                     "GeometricalInformation")
        if geo is None:
            return {}

        def _val(tag):
            el = _find(geo, tag)
            return (el.text or "").strip() if el is not None else None

        def _val_detail(tag):
            det = _find(geo, "Detail")
            if det is None: return None
            el = _find(det, tag)
            return (el.text or "").strip() if el is not None else None

        def _val_influence(tag):
            det = _find(geo, "Detail")
            if det is None: return None
            inf = _find(det, "ShapeInfluence")
            if inf is None: return None
            el = _find(inf, tag)
            return (el.text or "").strip() if el is not None else None

        loc = _find(geo, "Location")
        loc_val = None
        if loc is not None:
            r = _find(loc, "RelativeOrAbsolute")
            loc_val = (r.text or "").strip() if r is not None else None

        ph = geo.get("placeholder", "false")

        return {
            "dimensionality":    _val("Dimensionality"),
            "appearance":        _val("Appearance"),
            "parametric":        _val("ParametricBehaviour"),
            "placeholder":       ph.lower() == "true" if ph else False,
            "shape_assembly":    _val_detail("ShapeAssembly"),
            "shape_repr":        _val_detail("ShapeRepresentation"),
            "inside_geometry":   _val_influence("InsideGeometry"),
            "connections":       _val_influence("Connections"),
            "openings":          _val_influence("Openings"),
            "zones":             _val_influence("OperatingAndClearanceZones"),
            "features":          _val_influence("Features"),
            "location":          loc_val,
        }
    except Exception:
        return {}


def _verificar_geometria_elemento(elem, geom_req: dict) -> list:
    """
    Verifica os requisitos geométricos de um elemento IFC.
    Retorna lista de ResultadoGeom.
    """
    resultados = []
    guid  = getattr(elem, "GlobalId", "")
    nome  = getattr(elem, "Name", None) or guid

    def add(aspecto, esperado, encontrado, status, detalhe=""):
        resultados.append(ResultadoGeom(
            elemento_guid=guid, elemento_nome=nome,
            aspecto=aspecto, esperado=esperado,
            encontrado=encontrado, status=status, detalhe=detalhe
        ))

    # ── placeholder=false: elemento deve ter geometria real ─────────────────
    placeholder_req = geom_req.get("placeholder", False)
    has_repr = getattr(elem, "Representation", None) is not None
    if not placeholder_req:
        if has_repr:
            add("Placeholder", "false (geometria real)", "Geometria presente", "OK",
                "Elemento tem representação geométrica no IFC")
        else:
            add("Placeholder", "false (geometria real)", "Sem geometria", "FALHA",
                "XML exige geometria real (placeholder=false) mas elemento não tem representação")

    # ── Dimensionality ───────────────────────────────────────────────────────
    dim_req = geom_req.get("dimensionality")
    if dim_req and dim_req not in ("NotRequired", None):
        repr_obj = getattr(elem, "Representation", None)
        if repr_obj is None:
            add("Dimensionality", dim_req, "Sem representação", "FALHA",
                "Elemento não tem representação geométrica")
        else:
            # Verifica se há representação 3D: ShapeRepresentation com ContextOfItems 3D
            reprs = getattr(repr_obj, "Representations", []) or []
            tipos_3d = {"SweptSolid","Brep","SolidModel","CSG","Clipping","AdvancedSweptSolid","MappedRepresentation"}
            tem_3d = any(getattr(r, "RepresentationType", "") in tipos_3d for r in reprs)
            if dim_req == "3D":
                if tem_3d:
                    add("Dimensionality", "3D", "3D", "OK", "Representação 3D encontrada")
                else:
                    tipos_enc = [getattr(r,"RepresentationType","?") for r in reprs]
                    add("Dimensionality", "3D", str(tipos_enc), "FALHA",
                        f"XML exige 3D mas tipos encontrados: {tipos_enc}")
            elif dim_req == "2D":
                tem_2d = any(getattr(r, "RepresentationType", "") in
                             {"Curve2D","GeometricCurveSet","Annotation2D"} for r in reprs)
                status = "OK" if tem_2d else "AVISO"
                add("Dimensionality", "2D", "2D" if tem_2d else "Não verificado", status)

    # ── Appearance ───────────────────────────────────────────────────────────
    app_req = geom_req.get("appearance")
    if app_req and app_req not in ("NotRequired","NoAppearanceInformation", None):
        # Verifica material via IfcRelAssociatesMaterial
        tem_material = False
        try:
            for rel in getattr(elem, "HasAssociations", []) or []:
                if rel.is_a("IfcRelAssociatesMaterial"):
                    tem_material = True
                    break
        except Exception:
            pass

        if app_req in ("RealisticAppearance","SingularMaterial","MultipleMaterials"):
            if tem_material:
                add("Appearance", app_req, "Material atribuído", "OK",
                    "Elemento tem material associado (IfcRelAssociatesMaterial)")
            else:
                add("Appearance", app_req, "Sem material", "FALHA",
                    f"XML exige {app_req} mas elemento não tem material associado")
        else:
            add("Appearance", app_req, "Não verificável", "AVISO",
                f"Verificação de {app_req} requer inspeção visual")

    # ── ParametricBehaviour ──────────────────────────────────────────────────
    param_req = geom_req.get("parametric")
    if param_req and param_req not in ("NotRequested", None):
        # Verifica se elemento tem tipo definido (IfcRelDefinesByType)
        tem_tipo = False
        try:
            for rel in getattr(elem, "IsDefinedBy", []) or []:
                if rel.is_a("IfcRelDefinesByType"):
                    tem_tipo = True
                    break
        except Exception:
            pass

        if param_req == "Requested":
            if tem_tipo:
                add("ParametricBehaviour", "Requested", "Tipo definido", "OK",
                    "Elemento tem IfcRelDefinesByType — comportamento paramétrico disponível")
            else:
                add("ParametricBehaviour", "Requested", "Sem tipo", "AVISO",
                    "XML solicita comportamento paramétrico mas elemento não tem tipo IFC definido")

    return resultados


# ── Verificador principal ───────────────────────────────────────────────────

def verificar(caminho_ifc: str, caminho_loin: str) -> RelatorioVerificacao:
    """
    Executa a verificação completa.
    Lógica idêntica ao plugin C# do Navisworks:
      1. Para cada elemento do tipo IFC especificado no LOIN
      2. Para cada GroupOfProperties requerido
      3. Verifica: Pset existe? Propriedade existe? Tipo correto? Range respeitado?
    """
    t0 = time.perf_counter()


    # ── Valida XML contra XSD ────────────────────────────────────────────────────
    xsd_resultado = validar_xml_xsd(caminho_loin)

    # ── Lê o XML LOIN ────────────────────────────────────────────────────────
    requisitos = parse_loin(caminho_loin)
    geom_req   = _ler_requisitos_geometricos(caminho_loin)

    # ── Abre o modelo IFC ────────────────────────────────────────────────────
    ifc = ifcopenshell.open(caminho_ifc)

    resultados: list[ResultadoProp] = []
    total_elementos = 0

    for ifc_class, props_requeridas in requisitos.items():
        elementos = ifc.by_type(ifc_class)
        total_elementos += len(elementos)

        for elem in elementos:
            # Obtém todos os Psets do elemento de uma vez (evita múltiplas travessias)
            psets = ifc_util.get_psets(elem)
            nome_elem = getattr(elem, "Name", None) or getattr(elem, "GlobalId", "")
            guid_elem = getattr(elem, "GlobalId", "")

            for req in props_requeridas:
                res = _verificar_propriedade(
                    elem_guid=guid_elem,
                    elem_nome=nome_elem,
                    ifc_type=ifc_class,
                    psets=psets,
                    req=req,
                )
                resultados.append(res)

    # ── Verificação geométrica ───────────────────────────────────────────────
    geom_resultados = []
    if geom_req:
        for ifc_class, _ in requisitos.items():
            for elem in ifc.by_type(ifc_class):
                if getattr(elem, 'GlobalId', None):
                    geom_resultados.extend(
                        _verificar_geometria_elemento(elem, geom_req)
                    )

    t1 = time.perf_counter()
    total_ok     = sum(1 for r in resultados if r.status == "OK")
    total_falhas = len(resultados) - total_ok

    return RelatorioVerificacao(
        arquivo_ifc     = caminho_ifc,
        arquivo_loin    = caminho_loin,
        data_execucao   = datetime.now().isoformat(timespec="seconds"),
        duracao_s       = round(t1 - t0, 3),
        total_elementos = total_elementos,
        total_checks    = len(resultados),
        total_ok        = total_ok,
        total_falhas    = total_falhas,
        resultados      = resultados,
        xsd_resultado   = xsd_resultado,
        geom_resultados = geom_resultados,
    )


def _verificar_propriedade(
    elem_guid: str,
    elem_nome: str,
    ifc_type:  str,
    psets:     dict,
    req:       RequisitoProp,
) -> ResultadoProp:
    """
    Verifica uma propriedade individual em um elemento.

    Ordem de verificação (idêntica ao plugin C#):
    1. Pset (grupo) existe no objeto? → PSET_AUSENTE
    2. Propriedade existe no Pset?    → PROP_AUSENTE
    3. Tipo de dado correto?          → TIPO_INVALIDO
    4. Valor dentro do range?         → RANGE_VIOLADO
    5. Tudo OK                        → OK

    Regras de comparação:
    - Nome do Pset: EXATO — 'A_Dados Projeto' != 'a_dados projeto'
    - Nome da propriedade: case-insensitive — CCR_Comprimento == ccr_comprimento
    - Valores REAL: strip de unidade antes de converter (ex: "12.5 m" → 12.5)
    """
    base = dict(
        elemento_guid=elem_guid,
        elemento_nome=elem_nome,
        ifc_type=ifc_type,
        grupo=req.grupo,
        propriedade=req.nome,
    )

    # ── 1 + 2. Busca propriedade em QUALQUER Pset do elemento ─────────────────
    # Igual ao comportamento do plugin Navisworks: não exige Pset específico,
    # localiza a propriedade onde quer que ela esteja no modelo IFC.
    valor_raw, pset_encontrado = _buscar_prop_em_qualquer_pset(psets, req.nome)
    if valor_raw is None:
        return ResultadoProp(**base, status="PROP_AUSENTE",
                             detalhe=f"Propriedade '{req.nome}' não encontrada em nenhum Pset do elemento")

    valor_str = str(valor_raw).strip()

    # ── 2b. Verifica valor vazio (propriedade existe mas não está preenchida) ─
    VAZIOS = {"", "none", "-", "n/a", "—", "null", "nd", "s/d"}
    if valor_str.lower() in VAZIOS:
        return ResultadoProp(**base, status="VALOR_VAZIO",
                             valor_encontrado=valor_str,
                             detalhe=f"Propriedade '{req.nome}' existe mas está vazia ou indefinida")

    # ── 3. Verifica tipo de dado ────────────────────────────────────────────
    if req.tipo_dado == "REAL":
        valor_num = _parse_real(valor_str)          # strip de unidade incluído
        if valor_num is None:
            return ResultadoProp(**base, status="TIPO_INVALIDO",
                                 valor_encontrado=valor_str,
                                 detalhe=f"Esperado REAL, valor '{valor_str}' não é numérico")

        # ── 4. Verifica range ────────────────────────────────────────────────
        if req.min_inclusive is not None and valor_num < req.min_inclusive:
            return ResultadoProp(**base, status="RANGE_VIOLADO",
                                 valor_encontrado=valor_str,
                                 detalhe=f"Valor {valor_num} < MinInclusive {req.min_inclusive}")
        if req.max_inclusive is not None and valor_num > req.max_inclusive:
            return ResultadoProp(**base, status="RANGE_VIOLADO",
                                 valor_encontrado=valor_str,
                                 detalhe=f"Valor {valor_num} > MaxInclusive {req.max_inclusive}")

    elif req.tipo_dado == "INTEGER":
        try:
            int(str(valor_raw).strip())
        except ValueError:
            return ResultadoProp(**base, status="TIPO_INVALIDO",
                                 valor_encontrado=valor_str,
                                 detalhe=f"Esperado INTEGER, valor '{valor_str}' não é inteiro")

    elif req.tipo_dado == "BOOLEAN":
        if str(valor_raw).strip().upper() not in ("TRUE", "FALSE", "1", "0"):
            return ResultadoProp(**base, status="TIPO_INVALIDO",
                                 valor_encontrado=valor_str,
                                 detalhe=f"Esperado BOOLEAN, valor '{valor_str}' inválido")

    # ── Verifica PossibleValues (lista de valores permitidos) ───────────
    if req.possible_values:
        # Normaliza para comparação: strip + case-insensitive
        pv_norm = [v.strip().lower() for v in req.possible_values]
        if valor_str.strip().lower() not in pv_norm:
            return ResultadoProp(**base, status="VALOR_INVALIDO",
                                 valor_encontrado=valor_str,
                                 detalhe=f"Valor '{valor_str}' não está na lista permitida: {req.possible_values}")

    # STRING: qualquer valor não-nulo é aceito — já verificado no passo 2

    return ResultadoProp(**base, status="OK", valor_encontrado=valor_str,
                         detalhe=f"Encontrado em Pset: {pset_encontrado}")



def _buscar_prop_em_qualquer_pset(psets: dict, nome_prop: str):
    """
    Busca uma propriedade em QUALQUER Pset do elemento, case-insensitive.
    Retorna (valor, nome_do_pset) ou (None, None) se não encontrar.
    Replica o comportamento do plugin Navisworks, que não exige Pset específico.
    """
    nome_lower = nome_prop.lower()
    for pset_nome, props in psets.items():
        if not isinstance(props, dict):
            continue
        for k, v in props.items():
            if str(k).lower() == nome_lower:
                return v, pset_nome
    return None, None


def _buscar_case_insensitive(dicionario: dict, chave: str):
    """Busca case-insensitive num dicionário. Retorna None se não encontrar."""
    chave_lower = chave.lower()
    for k, v in dicionario.items():
        if str(k).lower() == chave_lower:
            return v
    return None


def _buscar_normalizado(dicionario: dict, chave: str):
    """
    Busca com normalização de espaços e case-insensitive.
    Corrige divergência entre nome do Pset no XML vs. como o ifcopenshell
    retorna o nome do Pset lido do IFC (espaços extras, non-breaking spaces, etc.).
    """
    chave_norm = ' '.join(chave.split()).lower()
    for k, v in dicionario.items():
        if ' '.join(str(k).split()).lower() == chave_norm:
            return v
    return None


def _parse_real(valor: str) -> Optional[float]:
    """
    Converte string para float com strip de unidade.
    Ex: "12.5 m" → 12.5 | "0.30m" → 0.30 | "25.0" → 25.0
    Reproduz a correção do bug de strip de unidade do plugin C#.
    """
    limpo = re.sub(r"[^\d.+\-eE].*$", "", valor.strip())
    try:
        return float(limpo)
    except ValueError:
        return None


# ── Exportadores ────────────────────────────────────────────────────────────

def exportar_json(relatorio: RelatorioVerificacao, caminho: str):
    dados = {
        "arquivo_ifc":           relatorio.arquivo_ifc,
        "arquivo_loin":          relatorio.arquivo_loin,
        "data_execucao":         relatorio.data_execucao,
        "duracao_s":             relatorio.duracao_s,
        "total_elementos":       relatorio.total_elementos,
        "total_checks":          relatorio.total_checks,
        "total_ok":              relatorio.total_ok,
        "total_falhas":          relatorio.total_falhas,
        "percentual_conformidade": relatorio.percentual_conformidade,
        "resultados": [asdict(r) for r in relatorio.resultados],
    }
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    print(f"JSON exportado: {caminho}")


def exportar_csv(relatorio: RelatorioVerificacao, caminho: str):
    campos = ["elemento_guid","elemento_nome","ifc_type","grupo",
              "propriedade","status","valor_encontrado","detalhe"]
    with open(caminho, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        w.writeheader()
        for r in relatorio.resultados:
            w.writerow(asdict(r))
    print(f"CSV exportado: {caminho}")



def exportar_html(relatorio: RelatorioVerificacao, caminho: str):
    """Gera relatório HTML no mesmo formato do plugin Navisworks."""
    from collections import OrderedDict

    def _icone(s):
        return {"OK":"✅","PROP_AUSENTE":"❌","PSET_AUSENTE":"❌",
                "VALOR_VAZIO":"⚠️","TIPO_INVALIDO":"⚠️","RANGE_VIOLADO":"⚠️"}.get(s,"❌")

    def _label(s):
        return {"OK":"Conforme","PROP_AUSENTE":"Nao Conforme","PSET_AUSENTE":"Nao Conforme",
                "VALOR_VAZIO":"Parcial","TIPO_INVALIDO":"Parcial","RANGE_VIOLADO":"Nao Conforme"}.get(s,s)

    def _resultado(r):
        if r.status == "OK": return "Conforme"
        if r.status in ("PROP_AUSENTE","PSET_AUSENTE"): return "Propriedade ausente no modelo"
        if r.status == "VALOR_VAZIO": return f"Valor vazio"
        if r.status == "TIPO_INVALIDO":
            p = r.detalhe.split("esperado ")
            return f"Tipo invalido — esperado {p[-1]}" if len(p)>1 else r.detalhe
        return r.detalhe

    # Sumário por grupo
    g_ok, g_tot = {}, {}
    for r in relatorio.resultados:
        g_tot[r.grupo] = g_tot.get(r.grupo, 0) + 1
        if r.status == "OK":
            g_ok[r.grupo] = g_ok.get(r.grupo, 0) + 1

    linhas_sum = ""
    for g in g_tot:
        ok = g_ok.get(g, 0); tot = g_tot[g]
        pct = round(ok/tot*100, 1) if tot else 0
        cor = "#155724" if pct >= 80 else ("#856404" if pct >= 50 else "#721c24")
        bg  = "#d4edda" if pct >= 80 else ("#fff3cd" if pct >= 50 else "#f8d7da")
        pw  = int(pct)
        linhas_sum += (
            f"<tr><td>{g}</td>"
            f"<td style='text-align:center'>{ok}</td>"
            f"<td style='text-align:center'>{tot}</td>"
            f"<td style='text-align:center;color:{cor};font-weight:bold'>{pct}%</td>"
            f"<td><div style='background:#e8edf5;border-radius:4px;height:8px;overflow:hidden'>"
            f"<div style='width:{pw}%;height:100%;background:{cor};border-radius:4px'></div></div></td>"
            f"</tr>\n"
        )

    # Status por elemento
    st_elem = {}
    for r in relatorio.resultados:
        g = r.elemento_guid
        if g not in st_elem: st_elem[g] = "Aprovado"
        if r.status in ("PROP_AUSENTE","PSET_AUSENTE","RANGE_VIOLADO"):
            st_elem[g] = "Rejeitado"
        elif r.status in ("VALOR_VAZIO","TIPO_INVALIDO") and st_elem[g] != "Rejeitado":
            st_elem[g] = "Aprovado Parcialmente"

    n_ap = sum(1 for s in st_elem.values() if s == "Aprovado")
    n_pa = sum(1 for s in st_elem.values() if s == "Aprovado Parcialmente")
    n_rej = sum(1 for s in st_elem.values() if s == "Rejeitado")

    # Detalhes por elemento
    por_elem = OrderedDict()
    for r in relatorio.resultados:
        key = (r.elemento_guid, r.elemento_nome, r.ifc_type)
        por_elem.setdefault(key, []).append(r)

    linhas_det = ""
    for (guid, nome, ifc_type), props in por_elem.items():
        st = st_elem.get(guid, "Rejeitado")
        COR = {"Aprovado":("#155724","#d4edda"),"Aprovado Parcialmente":("#856404","#fff3cd"),"Rejeitado":("#721c24","#f8d7da")}
        fg, bg = COR[st]
        linhas_det += (
            f"<tr style='background:#f0f2f5'>"
            f"<td colspan='7' style='font-weight:bold;padding:8px 12px'>"
            f"<span style='background:{bg};color:{fg};padding:2px 8px;border-radius:4px;"
            f"margin-right:8px;font-size:11px'>{st.upper()}</span>"
            f"[{guid}] {nome} — {ifc_type}</td></tr>\n"
        )
        for r in props:
            ic = _icone(r.status); lb = _label(r.status); res = _resultado(r)
            clb = {"Conforme":"#155724","Nao Conforme":"#721c24","Parcial":"#856404"}.get(lb,"#222")
            pset_det = r.detalhe.split("Encontrado em Pset: ")[-1] if "Encontrado em Pset:" in r.detalhe else ""
            tipo_det = r.detalhe.split("tipo")[0].strip() if "tipo" in r.detalhe else ""
            linhas_det += (
                f"<tr>"
                f"<td style='padding-left:20px'>"
                f"<span style='color:{clb};font-weight:bold'>{ic} {lb}</span></td>"
                f"<td>{r.grupo}</td>"
                f"<td style='font-size:11px;color:#666'>{pset_det}</td>"
                f"<td>{r.propriedade}</td>"
                f"<td>{r.valor_encontrado or ''}</td>"
                f"<td style='font-size:11px'>{r.detalhe.split('(')[1].split(')')[0] if '(' in r.detalhe and r.status in ('TIPO_INVALIDO',) else ''}</td>"
                f"<td>{res}</td>"
                f"</tr>\n"
            )

    # Lê prerequisites do XML — aceita com e sem prefixo loin:
    try:
        import xml.etree.ElementTree as ET
        _NL  = "https://iso.org/2024/LOIN"
        _NDT = "https://standards.iso.org/iso/23387/ed-2/en/"

        def _hf(el, tag):
            if el is None: return None
            r = el.find(tag)
            return r if r is not None else el.find(f"{{{_NL}}}{tag}")

        def _hfa(root_el, tag):
            r = root_el.find(f".//{tag}")
            return r if r is not None else root_el.find(f".//{{{_NL}}}{tag}")

        tree = ET.parse(relatorio.arquivo_loin)
        root = tree.getroot()
        pre  = _hfa(root, "Prerequisites")
        purp = _hf(pre, "Purpose")
        purp_name = _hf(purp, "Name")
        purpose   = purp_name.text if purp_name is not None else "—"
        idm  = _hf(pre, "InformationDeliveryMilestone") if pre is not None else None
        idm_name  = _hf(idm, "Name") if idm is not None else None
        milestone = idm_name.text if idm_name is not None else "—"
        prov = _hf(pre, "ProvidingActor") if pre is not None else None
        recv = _hf(pre, "ReceivingActor") if pre is not None else None
        fornecedor = f"{prov.get('firstName','')} {prov.get('lastName','')}".strip() if prov is not None else "—"
        receptor   = f"{recv.get('firstName','')} {recv.get('lastName','')}".strip() if recv is not None else "—"
        spOT = _hfa(root, "SpecificationPerObjectType")
        obj  = _hf(spOT, "ObjectType") if spOT is not None else None
        ifc_cl_el = obj.find(f"{{{_NDT}}}Name") if obj is not None else None
        ifc_cl = ifc_cl_el.text if ifc_cl_el is not None else "—"
    except Exception:
        purpose = milestone = fornecedor = receptor = ifc_cl = "—"

    cor_c = "#155724" if relatorio.percentual_conformidade >= 80 else ("#856404" if relatorio.percentual_conformidade >= 50 else "#721c24")
    bg_c  = "#d4edda" if relatorio.percentual_conformidade >= 80 else ("#fff3cd" if relatorio.percentual_conformidade >= 50 else "#f8d7da")


    # ── Gera bloco HTML de validação XSD ────────────────────────────────────
    xsd = relatorio.xsd_resultado
    if xsd:
        cor_x  = "#155724" if xsd.valido else "#721c24"
        bg_x   = "#d4edda" if xsd.valido else "#f8d7da"
        ic_x   = "✅" if xsd.valido else "❌"
        lbl_x  = "XML VÁLIDO — conforme ISO/DIS 7817-3:2026" if xsd.valido else f"XML INVÁLIDO — {len(xsd.erros)} erro(s)"
        met_x  = xsd.metodo
        erros_li  = "".join(f"<li style='font-family:monospace;font-size:12px;margin:3px 0;color:#721c24'>{e}</li>" for e in xsd.erros)
        avisos_li = "".join(f"<li style='font-size:12px;margin:3px 0;color:#856404'>{a}</li>" for a in xsd.avisos)
        erros_sec  = f"<ul style='margin:8px 0 0 0;padding-left:20px'>{erros_li}</ul>" if xsd.erros else ""
        avisos_sec = f"<ul style='margin:8px 0 0 0;padding-left:20px'>{avisos_li}</ul>" if xsd.avisos else ""
        xsd_bloco = f"""<div class="section" style="border-left:4px solid {cor_x}">
    <div class="sec-title" style="background:{cor_x}">
      {ic_x} Validação XSD — ISO/DIS 7817-3:2026 &nbsp;
      <span style="font-weight:normal;font-size:11px">(método: {met_x})</span>
    </div>
    <div style="padding:12px 16px">
      <strong style="color:{cor_x}">{lbl_x}</strong>
      {erros_sec}{avisos_sec}
    </div>
  </div>"""
    else:
        xsd_bloco = ""

    # ── Gera bloco HTML de verificação geométrica ────────────────────────────
    geom = relatorio.geom_resultados
    if geom:
        g_ok_n  = sum(1 for g in geom if g.status == "OK")
        g_fa_n  = sum(1 for g in geom if g.status == "FALHA")
        g_av_n  = sum(1 for g in geom if g.status == "AVISO")
        COR_G   = {"OK":"#155724","FALHA":"#721c24","AVISO":"#856404"}
        BG_G    = {"OK":"#d4edda","FALHA":"#f8d7da","AVISO":"#fff3cd"}
        IC_G    = {"OK":"✅","FALHA":"❌","AVISO":"⚠️"}
        linhas_g = ""
        for g in geom:
            cor_g = COR_G.get(g.status,"#222"); bg_g = BG_G.get(g.status,"#fff")
            ic_g  = IC_G.get(g.status,"?")
            linhas_g += (f"<tr>"
                f"<td style='padding-left:12px'>{g.elemento_nome}</td>"
                f"<td style='font-family:monospace;font-size:11px'>{g.elemento_guid}</td>"
                f"<td><strong>{g.aspecto}</strong></td>"
                f"<td>{g.esperado}</td>"
                f"<td>{g.encontrado}</td>"
                f"<td style='background:{bg_g};color:{cor_g};font-weight:bold;text-align:center'>"
                f"{ic_g} {g.status}</td>"
                f"<td style='font-size:11px'>{g.detalhe}</td>"
                f"</tr>\n")
        geom_bloco = f"""<div class="section">
    <div class="sec-title">🔷 Verificação Geométrica
      <span style="font-weight:normal;font-size:11px;margin-left:12px">
        ✅ {g_ok_n} OK &nbsp; ❌ {g_fa_n} Falhas &nbsp; ⚠️ {g_av_n} Avisos
      </span>
    </div>
    <table>
      <thead><tr>
        <th>Elemento</th><th>GUID</th><th>Aspecto</th>
        <th>Esperado (XML)</th><th>Encontrado (IFC)</th><th>Status</th><th>Detalhe</th>
      </tr></thead>
      <tbody>{linhas_g}</tbody>
    </table>
  </div>"""
    else:
        geom_bloco = ""

    html = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8"/>
  <title>Relatório de Verificação ISO/DIS 7817-1</title>
  <style>
    *{{box-sizing:border-box;margin:0;padding:0}}
    .btn-print{{position:fixed;top:16px;right:16px;background:#2E4057;color:#fff;
               border:none;padding:10px 18px;border-radius:6px;font-size:13px;
               font-weight:600;cursor:pointer;z-index:999;box-shadow:0 2px 8px rgba(0,0,0,.2)}}
    .btn-print:hover{{background:#4A90D9}}
    @media print{{
      .btn-print{{display:none}}
      body{{background:#fff}}
      .page{{max-width:100%;padding:12px}}
      .section{{break-inside:avoid;page-break-inside:avoid}}
      tr{{break-inside:avoid;page-break-inside:avoid}}
    }}
    body{{font-family:'Segoe UI',Arial,sans-serif;font-size:13px;color:#222;background:#f4f6f9}}
    .page{{max-width:1100px;margin:0 auto;padding:24px}}
    h1{{font-size:22px;font-weight:600;color:#1a2a3a;margin-bottom:4px}}
    h1 span{{font-size:13px;font-weight:400;color:#666;display:block;margin-top:2px}}
    .grid2{{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:20px 0}}
    .box{{background:#fff;border:1px solid #dde2ea;border-radius:8px;padding:16px}}
    .box-title{{font-size:11px;font-weight:700;color:#4A90D9;text-transform:uppercase;
               letter-spacing:.5px;border-bottom:1px solid #e8edf5;padding-bottom:8px;margin-bottom:10px}}
    .box p{{margin:4px 0;color:#333}}
    .box strong{{color:#111}}
    .counters{{display:flex;gap:12px;margin:16px 0;flex-wrap:wrap}}
    .counter{{background:#fff;border:1px solid #dde2ea;border-radius:8px;
              padding:14px 20px;text-align:center;min-width:110px;flex:1}}
    .counter .n{{font-size:2.2em;font-weight:700;line-height:1}}
    .counter .l{{font-size:11px;color:#666;margin-top:4px}}
    .section{{background:#fff;border:1px solid #dde2ea;border-radius:8px;margin:16px 0;overflow:hidden}}
    .sec-title{{background:#2E4057;color:#fff;padding:10px 16px;font-weight:600;font-size:13px}}
    table{{width:100%;border-collapse:collapse}}
    th{{background:#3d5170;color:#fff;padding:8px 12px;text-align:left;font-weight:600;font-size:12px}}
    td{{padding:7px 12px;border-bottom:1px solid #edf0f5;vertical-align:middle}}
    tr:last-child td{{border-bottom:none}}
    footer{{text-align:center;font-size:11px;color:#888;margin-top:24px;
            border-top:1px solid #dde2ea;padding-top:12px}}
  </style>
</head>
<body>
<button class="btn-print" onclick="window.print()">🖨️ Imprimir / Salvar PDF</button>
<div class="page">
  <h1>Relatório de Verificação de Informação
    <span>Conforme ISO/DIS 7817-1 | ISO 23387:2025 | ISO 19650-2:2018 | ISO 16739-1:2024</span>
  </h1>
  <div class="grid2">
    <div class="box">
      <div class="box-title">Prerequisites — ISO/DIS 7817-1</div>
      <p><strong>Finalidade:</strong> {purpose}</p>
      <p><strong>Marco de Entrega:</strong> {milestone}</p>
      <p><strong>Fornecedor:</strong> {fornecedor}</p>
      <p><strong>Receptor:</strong> {receptor}</p>
      <p><strong>Classe IFC:</strong> {ifc_cl}</p>
    </div>
    <div class="box">
      <div class="box-title">Identificação da Verificação — ISO 19650-2</div>
      <p><strong>Emitido por:</strong> {relatorio.emitido_por or 'LOIN-Checker Python'}</p>
      <p><strong>Empresa:</strong> {relatorio.empresa or '—'}</p>
      <p><strong>Setor:</strong> {relatorio.setor or '—'}</p>
      <p><strong>Revisão:</strong> {relatorio.revisao or '—'}</p>
      <p><strong>Disciplina:</strong> P_AQ042A_2026S1 BIM</p>
      <p><strong>Data/Hora:</strong> {relatorio.data_execucao}</p>
      <p><strong>Duração:</strong> {relatorio.duracao_s}s</p>
      <p><strong>Arquivo IFC:</strong> {relatorio.arquivo_ifc}</p>
      <p><strong>XML LOIN:</strong> {relatorio.arquivo_loin}</p>
    </div>
  </div>
  {xsd_bloco}
  {geom_bloco}
  <div class="counters">
    <div class="counter"><div class="n" style="color:#1a2a3a">{relatorio.total_elementos}</div><div class="l">Total de Elementos</div></div>
    <div class="counter"><div class="n" style="color:#155724">{n_ap}</div><div class="l">Aprovados</div></div>
    <div class="counter"><div class="n" style="color:#856404">{n_pa}</div><div class="l">Aprovados Parcialmente</div></div>
    <div class="counter"><div class="n" style="color:#721c24">{n_rej}</div><div class="l">Rejeitados</div></div>
    <div class="counter" style="background:{bg_c}"><div class="n" style="color:{cor_c}">{relatorio.percentual_conformidade}%</div><div class="l">Conformidade</div></div>
  </div>
  <div class="section">
    <div class="sec-title">Sumário por Grupo de Propriedades</div>
    <table>
      <thead><tr><th>Grupo</th><th>Conformes</th><th>Total</th><th>Conformidade</th><th>Progresso</th></tr></thead>
      <tbody>{linhas_sum}</tbody>
    </table>
  </div>
  <div class="section">
    <div class="sec-title">Verificações Detalhadas</div>
    <table>
      <thead><tr><th>Status</th><th>Grupo</th><th>Pset encontrado</th><th>Propriedade</th><th>Valor Encontrado</th><th>Tipo</th><th>Resultado</th></tr></thead>
      <tbody>{linhas_det}</tbody>
    </table>
  </div>
  <footer>
    Normas: ISO/DIS 7817-1 | ISO 23387:2025 | ISO 19650-2:2018 | ISO 16739-1:2024 &nbsp;|&nbsp;
    Gerado em: {relatorio.data_execucao} &nbsp;|&nbsp;
    LOIN-Checker Python — UNICAMP | P_AQ042A_2026S1 BIM
  </footer>
</div>
</body>
</html>"""

    with open(caminho, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"HTML exportado: {caminho}")




def exportar_pdf(relatorio: RelatorioVerificacao, caminho: str):
    """
    Gera PDF a partir do HTML do relatório.
    Requer: pip install weasyprint
    Se WeasyPrint não estiver disponível, salva o HTML com aviso.
    """
    html_temp = caminho.replace(".pdf", "_temp.html")
    exportar_html(relatorio, html_temp)

    if _WEASYPRINT:
        WeasyHTML(filename=html_temp).write_pdf(caminho)
        Path(html_temp).unlink(missing_ok=True)
        print(f"PDF exportado: {caminho}")
    else:
        import shutil
        destino = caminho.replace(".pdf", ".html")
        shutil.move(html_temp, destino)
        print(f"WeasyPrint não instalado — HTML salvo em: {destino}")
        print("  Para gerar PDF: pip install weasyprint")


def imprimir_resumo(relatorio: RelatorioVerificacao):
    print(f"\n{'─'*60}")
    print(f"  LOIN-Checker Python — Resultado da Verificação")
    print(f"{'─'*60}")
    print(f"  Modelo IFC    : {relatorio.arquivo_ifc}")
    print(f"  XML LOIN      : {relatorio.arquivo_loin}")
    print(f"  Executado em  : {relatorio.data_execucao}")
    print(f"  Duração       : {relatorio.duracao_s}s")
    print(f"{'─'*60}")
    print(f"  Elementos     : {relatorio.total_elementos}")
    print(f"  Total checks  : {relatorio.total_checks}")
    print(f"  OK            : {relatorio.total_ok}")
    print(f"  Falhas        : {relatorio.total_falhas}")
    print(f"  Conformidade  : {relatorio.percentual_conformidade}%")
    print(f"{'─'*60}")
    if relatorio.total_falhas > 0:
        print("\n  Falhas encontradas:")
        for r in relatorio.resultados:
            if r.status != "OK":
                print(f"    [{r.status}] {r.elemento_nome} / {r.grupo} / {r.propriedade}")
                if r.detalhe:
                    print(f"             → {r.detalhe}")
    else:
        print("\n  Todos os elementos estão em conformidade com o LOIN.")
    print()


# ── Modo watch (verificação contínua) ───────────────────────────────────────

def modo_watch(caminho_ifc: str, caminho_loin: str, output: Optional[str], intervalo: int = 30):
    """
    Monitora o arquivo IFC e re-executa a verificação sempre que ele mudar.
    Útil para pipelines de entrega contínua de modelos BIM.
    """
    print(f"[WATCH] Monitorando {caminho_ifc} a cada {intervalo}s. Ctrl+C para sair.")
    ultimo_mtime = None
    while True:
        try:
            mtime = Path(caminho_ifc).stat().st_mtime
            if mtime != ultimo_mtime:
                ultimo_mtime = mtime
                print(f"\n[{datetime.now().strftime('%H:%M:%S')}] Arquivo modificado — executando verificação...")
                relatorio = verificar(caminho_ifc, caminho_loin)
                imprimir_resumo(relatorio)
                if output:
                    _exportar(relatorio, output)
            time.sleep(intervalo)
        except KeyboardInterrupt:
            print("\n[WATCH] Encerrado.")
            break


def _exportar(relatorio: RelatorioVerificacao, caminho: str):
    ext = Path(caminho).suffix.lower()
    if ext == ".json":
        exportar_json(relatorio, caminho)
    elif ext == ".csv":
        exportar_csv(relatorio, caminho)
    elif ext in (".html", ".htm"):
        exportar_html(relatorio, caminho)
    elif ext == ".pdf":
        exportar_pdf(relatorio, caminho)
    else:
        print(f"Formato não reconhecido: {ext}. Use .json, .csv ou .html")


# ── Entry point ─────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="LOIN-Checker Python — Verificação de conformidade IFC × XML LOIN (ISO/DIS 7817-3:2026)"
    )
    parser.add_argument("ifc",   help="Caminho do modelo IFC")
    parser.add_argument("loin",  help="Caminho do XML LOIN")
    parser.add_argument("--output", "-o", help="Arquivo de saída (.json | .csv | .html)")
    parser.add_argument("--watch", "-w",  action="store_true",
                        help="Modo contínuo: re-verifica quando o IFC for modificado")
    parser.add_argument("--intervalo", type=int, default=30,
                        help="Intervalo em segundos para o modo watch (padrão: 30)")
    args = parser.parse_args()

    if args.watch:
        modo_watch(args.ifc, args.loin, args.output, args.intervalo)
    else:
        relatorio = verificar(args.ifc, args.loin)
        imprimir_resumo(relatorio)
        if args.output:
            _exportar(relatorio, args.output)


if __name__ == "__main__":
    main()
