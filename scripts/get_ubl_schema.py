"""
Downloads the OASIS UBL 2.1 invoice schema used by the tests into tests/xsd/.

The files come from fixed versions of phax/ph-ubl and phax/ph-xsds. Two imports
are adjusted so that the schema works offline: the core types get a file name,
and the digital signature modules, which we do not use, are left out.
"""
import re
import urllib.request
from pathlib import Path

RAW = "https://raw.githubusercontent.com/phax/"
UBL = RAW + "ph-ubl/85dfbf4235fc005eaa153e2c778f2784869ada5e/ph-ubl21/src/main/resources/external/schemas/ubl21/"
CORE_TYPES = RAW + ("ph-xsds/ddd7cc49f2fd67a157750dc37e2a2fc1cb68afc1/ph-xsds-ccts-cct-schemamodule/"
                    "src/main/resources/schemas/CCTS_CCT_SchemaModule.xsd")
OUT = Path(__file__).parent.parent / "tests" / "xsd"


def replace_once(pattern: bytes, new: bytes, data: bytes) -> bytes:
    data, count = re.subn(pattern, new, data)
    if count != 1:
        raise SystemExit(f"unexpected schema content: {pattern!r}")
    return data


waiting, done = ["maindoc/UBL-Invoice-2.1.xsd", "common/CCTS_CCT_SchemaModule.xsd"], set()
while waiting:
    name = waiting.pop()
    if name in done:
        continue
    done.add(name)
    url = CORE_TYPES if "CCTS" in name else UBL + name
    with urllib.request.urlopen(url, timeout=60) as answer:
        data = answer.read()
    if "UnqualifiedDataTypes" in name:
        data = replace_once(rb'(<xsd:import namespace="[^"]*CoreComponentTypeSchemaModule:2")',
                            rb'\1 schemaLocation="CCTS_CCT_SchemaModule.xsd"', data)
    if "ExtensionContentDataType" in name:
        data = replace_once(rb"<xsd:import[^>]*CommonSignatureComponents[^>]*/>", b"", data)
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    waiting += ["common/" + Path(found.decode()).name for found in re.findall(rb'schemaLocation="([^"]+)"', data)]
print(f"{len(done)} files in {OUT}")
