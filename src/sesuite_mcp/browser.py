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
  // sessão caída: REST responde 401/403, páginas do /softexpert/ redirecionam ao login e telas legadas
  // devolvem a página "php-gen-error" ("O seu usuário foi desconectado"); quem chama confere a sessão
  const lost = r.status === 401 || r.status === 403 || r.url.includes('/softexpert/login') ||
    (!a.binary && body.includes('php-gen-error'));
  return {status: r.status, body, disposition: r.headers.get('content-disposition'), lost};
}
"""
# sevalidation e ping são o que a própria interface usa (SessionManager/TimeoutControl.js): o cabeçalho
# issessionvalid diz se a sessão vale e connectiontimeout quantos ms faltam para o SE desconectar por inatividade
_STATE = """async (path) => { const r = await fetch(path, {method: 'POST', credentials: 'include'});
  return [r.headers.get('issessionvalid') === 'true', Number(r.headers.get('connectiontimeout')) || 0]; }"""
_CLOSED = "navegador do SE Suite não está aberto: use se_login"
_LOST = ("a sessão do SE Suite caiu (provável login do mesmo usuário em outro navegador): peça ao usuário para "
         "entrar de novo na janela do MCP e chame se_login")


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


def _orphan_of_profile(pid: int, profile_dir: Path) -> bool:
    """O navegador que segura o perfil é do MCP e ficou sem o servidor que o abriu (Linux: /proc). Um servidor vivo
    mantém o driver do Playwright como pai do navegador; sem ele, o navegador é sobra de um servidor que morreu."""
    try:
        if str(profile_dir) not in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace"):
            return False
        ppid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        parent = Path(f"/proc/{ppid}/cmdline").read_bytes().decode(errors="replace")
    except (OSError, ValueError, IndexError):
        return False
    return "playwright" not in parent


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

    def _main_page(self):
        """Página onde as chamadas rodam; se a do workspace fechou (tela legada que fecha o top), adota outra aba."""
        if self._ctx and (not self.page or self.page.is_closed()):
            pages = [p for p in self._ctx.pages if not p.is_closed()]
            self.page = next((p for p in pages if p.url.startswith(self.base_url)), pages[0] if pages else None)
        return self.page if self.page and not self.page.is_closed() else None

    async def open(self):
        if self._main_page():
            return
        if self._ctx:  # janela fechada pelo usuário: descarta a anterior e abre de novo
            await self.close()
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        holder = _profile_holder(self.profile_dir)
        if holder and _orphan_of_profile(holder, self.profile_dir):  # sobra de um servidor anterior: fecha
            os.kill(holder, 15)
            for _ in range(20):
                await asyncio.sleep(0.25)
                if not _profile_holder(self.profile_dir):
                    break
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
        """Mantém a sessão viva como a interface faz; sem isso o SE desloga por inatividade.

        Segue valendo se a aba do workspace for trocada; o intervalo encurta se o SE tiver tempo de inatividade curto.
        """
        wait = every
        while self._ctx:
            await asyncio.sleep(wait)
            try:
                _, left = await self._main_page().evaluate(_STATE, "/softexpert/ping")
                wait = min(every, max(left / 2000, 30)) if left else every
            except Exception:  # navegador fechado ou página navegando; a próxima volta tenta de novo
                pass

    def _forget(self):
        """Zera os caches da sessão (prefixo das telas legadas, perfis de segurança): o próximo login pode ser outro."""
        for k in ("_prefix", "_sec_profiles"):
            self.__dict__.pop(k, None)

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
        self._forget()

    async def _check(self):
        """NotLoggedIn com a orientação certa se o navegador fechou ou a sessão do SE caiu."""
        if not self._main_page():
            raise NotLoggedIn(_CLOSED)
        if not await self.logged_in():
            raise NotLoggedIn(_LOST)

    async def request(self, method: str, path: str, *, json=None, form=None, file=None, binary=False,
                      headers: dict | None = None) -> dict:
        """file: (campo, nome, bytes). Retorna {status, body, disposition}; body em base64 se binary."""
        page = self._main_page()
        if not page:
            raise NotLoggedIn(_CLOSED)
        f = None if file is None else {"field": file[0], "name": file[1], "b64": base64.b64encode(file[2]).decode()}
        try:
            r = await page.evaluate(_FETCH, {"method": method, "path": path, "json": json, "form": form,
                                             "file": f, "binary": binary, "headers": headers})
        except Exception:  # página levada ao login ou janela fechada no meio da chamada
            await self._check()
            raise
        if r.pop("lost"):  # 403 também é falta de permissão: só vira NotLoggedIn se a sessão caiu mesmo
            await self._check()
        return r

    @asynccontextmanager
    async def legacy_frame(self, path: str):
        """Carrega uma tela legada do SE num iframe invisível da própria página do MCP, sem abrir aba ou janela.

        Devolve (frame, mensagens): alertas e confirmações da tela são aceitos e guardados em mensagens só
        durante o uso. O iframe é removido no fim, mesmo com erro. Uma tela por vez; com a sessão caída, as telas
        legadas viram "php-gen-error" e levam o workspace ao login, por isso a sessão é conferida antes e, se algo
        falhar no meio, de novo (a falha vira NotLoggedIn quando a causa foi a queda).
        """
        async with self._legacy_lock:
            await self._check()
            try:
                async with self._frame(path) as got:
                    if "php-gen-error" in await got[0].content():
                        await self._check()
                    yield got
            except Exception:
                await self._check()
                raise

    @asynccontextmanager
    async def _frame(self, path: str):
        msgs = []
        page = self.page  # a mesma página do começo ao fim, mesmo que outra seja adotada no meio

        def on_dialog(d):  # alert sem resposta trava a tela
            msgs.append(d.message)
            asyncio.ensure_future(d.accept())
        page.on("dialog", on_dialog)
        # telas feitas para janela própria fecham o top e abrem outra janela ao terminar (ex.: última etapa da
        # instância): sem isso o workspace do MCP fecha. close/open do top ficam neutros enquanto o iframe existe.
        await page.evaluate("""() => { if (!window.__seGuard) { window.__seGuard = [window.close, window.open];
            window.close = () => {}; window.open = () => null; } }""")
        try:
            # fora da tela e invisível: nada aparece para o usuário e a tela não rouba o foco; o sandbox (sem
            # allow-popups e sem allow-top-navigation) impede popups e navegar a página principal
            el = await page.evaluate_handle("""() => { const f = document.createElement('iframe');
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
            page.remove_listener("dialog", on_dialog)
            try:
                await page.evaluate("""() => { if (window.__seGuard) { [window.close, window.open] = window.__seGuard;
                    delete window.__seGuard; } }""")
            except Exception:  # página principal navegando
                pass

    async def logged_in(self) -> bool:
        for _ in range(2):  # a página pode estar no meio de uma navegação (ex.: o SE levando ao login)
            page = self._main_page()
            if not page or "/softexpert/login" in page.url:
                return False
            try:
                return (await page.evaluate(_STATE, "/softexpert/sevalidation"))[0]
            except Exception:
                await asyncio.sleep(2)
        return False

    async def wait_login(self, timeout: float = 600) -> bool:
        """Abre a janela (ou reaproveita a aberta) e espera o login; com a sessão caída, volta a janela ao login."""
        await self.open()
        if not await self.logged_in():
            self._forget()
            try:  # sessão derrubada deixa a página antiga parada ou com a mensagem de desconexão
                if "/softexpert/login" not in self.page.url:
                    await self.page.goto(f"{self.base_url}/softexpert/login", wait_until="domcontentloaded")
                await self.page.bring_to_front()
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
