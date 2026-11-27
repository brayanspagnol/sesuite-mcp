"""Atualiza o layout de um formulário que já existe no SE, no lugar (sem criar outro formulário).

Usa o designer do próprio SE (form/efms_cafe) aberto numa aba do navegador do MCP: os itens são carregados pelo
designer, recebem a posição, o tamanho e a fonte do layout novo e são gravados pela função de salvar do designer,
o mesmo caminho do botão Salvar da tela.
"""
import asyncio

from .api import SEError
from .browser import Session
from .formats import seform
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
    page = await s._ctx.new_page()
    page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
    try:
        await page.goto(f"{s.base_url}{await legacy_prefix(s)}form/efms_cafe/main_frame.php?oidrevisionform={oidrevisionform}",
                        wait_until="domcontentloaded")
        center = None
        for _ in range(60):
            center = next((f for f in page.frames if "cafe_webmodeler.php" in f.url), None)
            try:
                if center and await center.evaluate("() => typeof cafeItems !== 'undefined' && cafeItems.length > 0"):
                    break
            except Exception:  # designer ainda carregando
                pass
            await page.wait_for_timeout(500)
        else:
            raise SEError("o designer do formulário não abriu (permissão ou formulário fora de revisão?)")
        # o conector de gravação do designer carrega depois dos itens
        await center.wait_for_function("() => typeof PMConnector !== 'undefined' && !!PMConnector", timeout=30000)
        if await center.evaluate("() => typeof CAFE_VIEW_MODE !== 'undefined' && !!CAFE_VIEW_MODE"):
            raise SEError("o formulário está só para visualização no designer: abra uma revisão com se_open_revision")
        result = await center.evaluate("""target => {
            const key = it => it.idstruct ? 'id:' + it.idstruct : it.fgtype + ':' + String(it.nmlabel || '').trim();
            const done = [], missing = [];
            for (const it of cafeItems.filter(i => i.cafeClass === 'cafeItem')) {
                const g = target[key(it)];
                if (!g) { missing.push(key(it)); continue; }
                const fmt = v => v.toFixed(12);
                // em data e hora o designer conta os ícones na largura e grava 34 px a menos
                const extra = /SHAPE_(DATE|HOUR)$/.test(it.cafeShape) ? 34 : 0;
                it.cafeX = g.vlposx; it.cafeY = g.vlposy; it.cafeWidth = g.vlwidth + extra; it.cafeHeight = g.vlheight;
                it.vlposx = fmt(g.vlposx); it.vlposy = fmt(g.vlposy); it.vlwidth = fmt(g.vlwidth); it.vlheight = fmt(g.vlheight);
                if (g.vlfontsize) { it.cafeFontSize = g.vlfontsize; it.vlfontsize = fmt(g.vlfontsize); }
                done.push(key(it));
            }
            return {done, missing};
        }""", target)
        bodies = []

        async def keep(r):  # o designer recarrega depois de gravar: lê a resposta antes disso
            if "cafe_action.php" in r.url:
                try:
                    bodies.append(await r.text())
                except Exception:
                    bodies.append("")
        page.on("response", lambda r: asyncio.ensure_future(keep(r)))
        async with page.expect_response(lambda r: "cafe_action.php" in r.url, timeout=60000) as saved:
            await page.evaluate("() => saveFormEditor(false)")
        if (await saved.value).status != 200:
            raise SEError(f"o designer recusou a gravação: HTTP {(await saved.value).status}")
        await page.wait_for_timeout(1500)
        body = bodies[0] if bodies else ""
        if "ERROR" in body:
            raise SEError(f"o designer recusou a gravação: {body[:300]}")
        return {"updated": len(result["done"]), "not_in_new_layout": result["missing"],
                "not_in_form": sorted(set(target) - set(result["done"]))}
    finally:
        try:  # o designer tem aviso de saída: fecha pelo CDP para a aba não ficar presa
            cdp = await s._ctx.new_cdp_session(page)
            await asyncio.wait_for(cdp.send("Page.close"), 10)
        except Exception:
            pass
