"""Arquivo .seform (export de formulário do SE Suite).

Formato: zip com um único "<nameRDM>.txt" cujo conteúdo é base64 de um JSON.
O layout é absoluto: cada item tem vlposx, vlposy, vlwidth e vlheight.
"""
import base64
import io
import json
import re
import secrets
import zipfile

HEX32 = re.compile(r"^[0-9a-f]{32}$")

# fgtype dos itens do designer (observado na versão de export 2.02.04)
PANEL, LABEL, IMAGE, SELECT, TEXT, DATE, TEXTAREA, GRID = "7", "10", "13", "1", "3", "14", "17", "16"
CHECKBOX, RADIO, BUTTON = "2", "6", "23"


def loads(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if len(names) != 1:
            raise ValueError(f".seform deveria ter 1 arquivo, tem {len(names)}")
        return json.loads(base64.b64decode(z.read(names[0])))


def dumps(doc: dict) -> bytes:
    raw = base64.b64encode(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()).decode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{doc['form']['nameRDM']}.txt", raw)
    return buf.getvalue()


def remap_oids(doc, keep=()):
    """Troca todos os OIDs por novos, mantendo as referências entre eles (gera uma cópia nova)."""
    new = {}

    def oid(o):
        return o if o in keep else new.setdefault(o, secrets.token_hex(16))

    def walk(o):
        if isinstance(o, dict):
            return {(oid(k) if HEX32.match(k) else k): walk(v) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x) for x in o]
        return oid(o) if isinstance(o, str) and HEX32.match(o) else o

    return walk(doc)


def form_refs(doc: dict) -> dict:
    """Referências que um processo usa para vincular este formulário."""
    f = doc["form"]
    rev = next(iter(f["formData"].values()))
    return {
        "idform": rev["idform"], "nmform": rev["nmform"], "oidform": rev["oidform"],
        "revisionformoid": rev["oid"], "oidentity": f["oidentity"],
        "entid": f["entityList"][f["oidentity"]]["idname"],
    }
