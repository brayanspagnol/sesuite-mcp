"""Atualiza o layout de um formulário que já existe no SE, no lugar (sem criar outro formulário).

Usa o designer do próprio SE (form/efms_cafe) carregado num iframe invisível da página do MCP: os itens são
carregados pelo designer, recebem a posição, o tamanho e a fonte do layout novo e são gravados pela mesma chamada
do botão Salvar da tela.
"""
from .api import SEError
from .browser import Session
from .workflow import legacy_prefix


def _key(it: dict) -> str:
    return f"id:{it['idstruct']}" if it.get("idstruct") else f"{it.get('fgtype')}:{(it.get('nmlabel') or '').strip()}"


def geometry(doc: dict) -> dict:
    """Posição, tamanho e fonte de cada item, pela chave identificador/rótulo."""
    out = {}
    for it in doc["form"]["itemList"].values():
        out[_key(it)] = {k: float(it[k]) for k in ("vlposx", "vlposy", "vlwidth", "vlheight", "vlfontsize") if it.get(k)}
    return out


async def update_layout(s: Session, oidrevisionform: str, new_doc: dict) -> dict:
    """Aplica o layout de new_doc (gerado por se_build_form com os mesmos identificadores) ao formulário existente."""
    target = geometry(new_doc)
    async with s.legacy_frame(f"{await legacy_prefix(s)}form/efms_cafe/main_frame.php?oidrevisionform={oidrevisionform}") as (main, _):
        center = None
        for _ in range(60):
            center = next((f for f in s.page.frames if "cafe_webmodeler.php" in f.url), None)
            try:
                if center and await center.evaluate("() => typeof cafeItems !== 'undefined' && cafeItems.length > 0"):
                    break
            except Exception:  # designer ainda carregando
                pass
            await main.wait_for_timeout(500)
        else:
            raise SEError("o designer do formulário não abriu (permissão ou formulário fora de revisão?)")
        # o conector de gravação do designer carrega depois dos itens
        await center.wait_for_function("() => typeof PMConnector !== 'undefined' && !!PMConnector", polling=500,
                                       timeout=30000)
        if await center.evaluate("() => typeof CAFE_VIEW_MODE !== 'undefined' && !!CAFE_VIEW_MODE"):
            raise SEError("o formulário está só para visualização no designer: abra uma revisão com se_open_revision")
        # grava como o saveForm do designer, mas sem as funções de window.top (no iframe, top é o workspace)
        result = await center.evaluate("""target => {
            const key = it => it.idstruct ? 'id:' + it.idstruct : it.fgtype + ':' + String(it.nmlabel || '').trim();
            const done = [], missing = [];
            for (const it of cafeItems.filter(i => i.cafeClass === 'cafeItem')) {
                const g = target[key(it)];
                if (!g) { missing.push(key(it)); continue; }
                const fmt = v => v.toFixed(12);
                // data e hora (tipos 14 e 15): o designer soma 34 px dos ícones ao carregar e tira ao gravar
                const extra = [14, 15].includes(Number(it.fgtype)) ? 34 : 0;
                it.cafeX = g.vlposx; it.cafeY = g.vlposy; it.cafeWidth = g.vlwidth + extra; it.cafeHeight = g.vlheight;
                it.vlposx = fmt(g.vlposx); it.vlposy = fmt(g.vlposy); it.vlwidth = fmt(g.vlwidth); it.vlheight = fmt(g.vlheight);
                if (g.vlfontsize) { it.cafeFontSize = g.vlfontsize; it.vlfontsize = fmt(g.vlfontsize); }
                done.push(key(it));
            }
            const text = b => typeof b === 'string' ? b : JSON.stringify(b);
            return new Promise(ok => CafeSaveAndReturnPromise('form/efms_cafe/cafe_action.php',
                {oidentity, oidrevisionform, showDevMode: getStorageItem('showDevMode')}, false,
                {success: (b, st, x) => ok({done, missing, status: x.status, body: text(b)}),
                 error: x => ok({done, missing, status: x.status, body: text(x.responseText)})}));
        }""", target)
    if result["status"] != 200:
        raise SEError(f"o designer recusou a gravação: HTTP {result['status']}")
    if "ERROR" in result["body"]:
        raise SEError(f"o designer recusou a gravação: {result['body'][:300]}")
    return {"updated": len(result["done"]), "not_in_new_layout": result["missing"],
            "not_in_form": sorted(set(target) - set(result["done"]))}
