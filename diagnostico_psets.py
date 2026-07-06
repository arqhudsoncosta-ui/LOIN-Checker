"""
diagnostico_psets.py
Mostra os nomes EXATOS dos PropertySets de cada IfcBeam no modelo.
"""
import sys
import ifcopenshell
import ifcopenshell.util.element as ifc_util

if len(sys.argv) < 2:
    print("Uso: python diagnostico_psets.py modelo.ifc")
    sys.exit(1)

ifc = ifcopenshell.open(sys.argv[1])
elementos = ifc.by_type("IfcBeam")

print(f"Total de IfcBeam encontrados: {len(elementos)}")
print("=" * 60)

for i, elem in enumerate(elementos[:5]):  # mostra só os 5 primeiros
    guid = getattr(elem, "GlobalId", "SEM_GUID")
    nome = getattr(elem, "Name", "SEM_NOME")
    print(f"\nElemento {i+1}: {nome} [{guid}]")

    # Tenta get_psets normal
    psets = ifc_util.get_psets(elem)
    print(f"  get_psets() retornou {len(psets)} Psets:")
    for k in psets.keys():
        print(f"    repr: {repr(k)}")

    # Tenta também get_properties
    print(f"  Relações IsDefinedBy:")
    try:
        for rel in elem.IsDefinedBy:
            if rel.is_a("IfcRelDefinesByProperties"):
                pset = rel.RelatingPropertyDefinition
                nome_pset = getattr(pset, "Name", "SEM_NOME")
                print(f"    → {repr(nome_pset)}")
    except Exception as e:
        print(f"    Erro: {e}")
