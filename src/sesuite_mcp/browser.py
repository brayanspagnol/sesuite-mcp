"""Sessão no SE Suite através de um navegador real.

O usuário faz login na janela que o MCP abre (perfil próprio, separado do navegador do dia a dia).
Toda chamada HTTP roda dentro dessa página com fetch(): o MCP nunca lê senha nem cookie, e
SSO, MFA e servidores com cadeia TLS incompleta funcionam como no uso normal.
"""
import asyncio
import base64
import os
from contextlib import asynccontextmanager
from pathlib import Path

from playwright.async_api import async_playwright

_FETCH = """
async (a) => {
  const init = {method: a.method, credentials: 'include', headers: Object.assign({}, a.headers || {})};
  if (a.json !== null) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(a.json); }
  else if (a.form !== null) { init.body = new URLSearchParams(a.form); }
  else if (a.file !== null) {
    const bin = Uint8Array.from(atob(a.file.b64), c => c.charCodeAt(0));
    const fd = new FormData(); fd.append(a.file.field, new Blob([bin]), a.file.name); init.body = fd;
  }
  const r = await fetch(a.path, init);
  let body;
  if (a.binary) {
    const b = new Uint8Array(await r.arrayBuffer()); let s = '';
    for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
    body = btoa(s);
  } else body = await r.text();
  return {status: r.status, body, disposition: r.headers.get('content-disposition')};
}
"""


class NotLoggedIn(RuntimeError):
    pass


def _profile_holder(profile_dir: Path) -> int | None:
    """PID do navegador que ainda segura o perfil (Chromium grava SingletonLock -> 'host-pid')."""
    try:
        pid = int(os.readlink(profile_dir / "SingletonLock").rsplit("-", 1)[1])
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError, IndexError):
        return None


class Session:
    def __init__(self, base_url: str, profile_dir: str | None = None, executable: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.profile_dir = Path(profile_dir or Path.home() / ".cache" / "sesuite-mcp" / "profile")
        self.executable = executable
        self._pw = self._ctx = self.page = None
        self._legacy_lock = asyncio.Lock()  # a proteção da janela e os diálogos são da página inteira

    @classmethod
    def from_env(cls) -> "Session":
        url = os.environ.get("SESUITE_URL")
        if not url:
            raise RuntimeError("defina SESUITE_URL com o endereço do SE Suite, ex.: https://se.empresa.com.br")
        return cls(url, os.environ.get("SESUITE_PROFILE_DIR"), os.environ.get("SESUITE_BROWSER"))

    async def open(self):
        if self.page and not self.page.is_closed():
            return
        if self._ctx:  # janela fechada pelo usuário: descarta a anterior e abre de novo
            await self.close()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        holder = _profile_holder(self.profile_dir)
        if holder:
            raise RuntimeError(f"o perfil do navegador do MCP já está aberto (processo {holder}); "
                               "feche a janela do SE Suite aberta anteriormente e tente de novo")
        self._pw = await async_playwright().start()
        kw = {"headless": False, "no_viewport": True}
        if os.environ.get("SESUITE_DEBUG_PORT"):  # diagnóstico: permite inspecionar a janela pelo DevTools
            kw["args"] = [f"--remote-debugging-port={int(os.environ['SESUITE_DEBUG_PORT'])}"]
        if self.executable:
            kw["executable_path"] = self.executable
        else:
            kw["channel"] = os.environ.get("SESUITE_BROWSER_CHANNEL", "chrome")
        self._ctx = await self._pw.chromium.launch_persistent_context(str(self.profile_dir), **kw)
        self.page = self._ctx.pages[0] if self._ctx.pages else await self._ctx.new_page()
        for extra in self._ctx.pages[1:]:  # abas restauradas de uma sessão anterior do perfil do MCP
            await extra.close()
        await self.page.goto(f"{self.base_url}/softexpert/workspace")
        self._keepalive = asyncio.create_task(self._ping())

    async def _ping(self, every: float = 300):
        """Mantém a sessão viva como a interface faz; sem isso o SE desloga por inatividade."""
        while self.page and not self.page.is_closed():
            await asyncio.sleep(every)
            try:
                await self.request("POST", "/softexpert/ping")
            except Exception:  # navegador fechado ou página navegando; a próxima volta tenta de novo
                pass

    async def close(self):
        if getattr(self, "_keepalive", None):
            self._keepalive.cancel()
        for closer in (self._ctx and self._ctx.close, self._pw and self._pw.stop):
            if closer:
                try:
                    await closer()
                except Exception:  # navegador já encerrado
                    pass
        self._pw = self._ctx = self.page = None

    async def request(self, method: str, path: str, *, json=None, form=None, file=None, binary=False,
                      headers: dict | None = None) -> dict:
        """file: (campo, nome, bytes). Retorna {status, body, disposition}; body em base64 se binary."""
        if not self.page or self.page.is_closed():
            raise NotLoggedIn("navegador do SE Suite não está aberto: use se_login")
        f = None if file is None else {"field": file[0], "name": file[1], "b64": base64.b64encode(file[2]).decode()}
        return await self.page.evaluate(_FETCH, {"method": method, "path": path, "json": json, "form": form,
                                                 "file": f, "binary": binary, "headers": headers})

    @asynccontextmanager
    async def legacy_frame(self, path: str):
        """Carrega uma tela legada do SE num iframe invisível da própria página do MCP, sem abrir aba ou janela.

        Devolve (frame, mensagens): alertas e confirmações da tela são aceitos e guardados em mensagens só
        durante o uso. O iframe é removido no fim, mesmo com erro. Uma tela por vez; com a sessão caída, algumas
        telas legadas chamam o logout do workspace, por isso a sessão é conferida antes.
        """
        async with self._legacy_lock:
            if not self.page or self.page.is_closed():
                raise NotLoggedIn("navegador do SE Suite não está aberto: use se_login")
            if not await self.logged_in():
                raise NotLoggedIn("a sessão do SE Suite caiu: use se_login")
            async with self._frame(path) as got:
                yield got

    @asynccontextmanager
    async def _frame(self, path: str):
        msgs = []

        def on_dialog(d):  # alert sem resposta trava a tela
            msgs.append(d.message)
            asyncio.ensure_future(d.accept())
        self.page.on("dialog", on_dialog)
        # telas feitas para janela própria fecham o top e abrem outra janela ao terminar (ex.: última etapa da
        # instância): sem isso o workspace do MCP fecha. close/open do top ficam neutros enquanto o iframe existe.
        await self.page.evaluate("""() => { if (!window.__seGuard) { window.__seGuard = [window.close, window.open];
            window.close = () => {}; window.open = () => null; } }""")
        try:
            # fora da tela e invisível: nada aparece para o usuário e a tela não rouba o foco; o sandbox (sem
            # allow-popups e sem allow-top-navigation) impede popups e navegar a página principal
            el = await self.page.evaluate_handle("""() => { const f = document.createElement('iframe');
                f.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-forms allow-modals');
                f.style = 'position:fixed;left:-20000px;top:0;width:1280px;height:900px;border:0;visibility:hidden';
                return document.body.appendChild(f); }""")
            try:
                frame = await el.content_frame()
                await frame.goto(f"{self.base_url}{path}", wait_until="domcontentloaded")
                yield frame, msgs
            finally:
                try:
                    await asyncio.wait_for(el.evaluate("f => f.remove()"), 10)
                except Exception:  # página principal navegando ou fechada
                    pass
        finally:
            self.page.remove_listener("dialog", on_dialog)
            try:
                await self.page.evaluate("""() => { if (window.__seGuard) { [window.close, window.open] = window.__seGuard;
                    delete window.__seGuard; } }""")
            except Exception:  # página principal navegando
                pass

    async def logged_in(self) -> bool:
        r = await self.request("GET", "/softexpert/rest-read/v1/process/import/check")
        return r["status"] in (200, 204)

    async def wait_login(self, timeout: float = 600) -> bool:
        await self.open()
        try:  # sessão derrubada deixa a página antiga parada: mostra a tela de login
            if not await self.logged_in() and "/softexpert/login" not in self.page.url:
                await self.page.goto(f"{self.base_url}/softexpert/login", wait_until="domcontentloaded")
        except Exception:
            pass
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            try:
                await self.open()
                if await self.logged_in():
                    return True
            except Exception:  # página ainda navegando durante o login
                pass
            await asyncio.sleep(3)
        return False
