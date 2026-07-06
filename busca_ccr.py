"""
busca_ccr.py
Procura qualquer propriedade com 'CCR' no nome em qualquer lugar do IFC.
Também mostra TODAS as propriedades do primeiro elemento para análise completa.
"""
import sys
import ifcopenshell
import ifcopenshell.util.element as ifc_util

if len(sys.argv) < 2:
    print("Uso: python busca_ccr.py modelo.ifc")
    sys.exit(1)

ifc = ifcopenshell.open(sys.argv[1])

# ── 1. Busca global por qualquer propriedade com CCR no nome ─────────────────
print("=" * 60)
print("BUSCA GLOBAL: propriedades com 'CCR' em qualquer elemento")
print("=" * 60)

encontrados = []
for pset in ifc.by_type("IfcPropertySet"):
    nome_pset = getattr(pset, "Name", "")
    for prop in getattr(pset, "HasProperties", []):
        nome_prop = getattr(prop, "Name", "")
        if "CCR" in nome_prop.upper() or "CCR" in nome_pset.upper():
            encontrados.append((nome_pset, nome_prop))

if encontrados:
    print(f"Encontrados {len(encontrados)} ocorrências:")
    for pset_n, prop_n in sorted(set(encontrados)):
        print(f"  Pset: '{pset_n}' → Propriedade: '{prop_n}'")
else:
    print("Nenhuma propriedade com 'CCR' encontrada no IFC.")

# ── 2. Mostra TODAS as propriedades do primeiro IfcBeam com GUID ─────────────
print("\n" + "=" * 60)
print("TODAS AS PROPRIEDADES do 1º IfcBeam com GUID preenchido")
print("=" * 60)

for elem in ifc.by_type("IfcBeam"):
    guid = getattr(elem, "GlobalId", "")
    if not guid:
        continue
    nome = getattr(elem, "Name", "")
    print(f"\nElemento: {nome} [{guid}]")
    psets = ifc_util.get_psets(elem)
    for pset_nome, props in psets.items():
        print(f"\n  Pset: '{pset_nome}'")
        if isinstance(props, dict):
            for k, v in props.items():
                print(f"    {k} = {repr(v)}")
    break  # só o primeiro

# ── 3. Verifica se há IfcPropertySetTemplate com nomes CCR ──────────────────
print("\n" + "=" * 60)
print("TEMPLATES de PropertySet com 'CCR' ou 'Dados Projeto'")
print("=" * 60)
for t in ifc.by_type("IfcPropertySetTemplate"):
    nome = getattr(t, "Name", "")
    if any(x in nome for x in ["CCR", "Dados", "Info", "Propriedade", "Requisitos"]):
        print(f"  Template: '{nome}'")
