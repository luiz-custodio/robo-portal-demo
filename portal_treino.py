"""Portal de treino: um site local, com login, consulta por código e download de fatura.

Existe só para demonstrar o robô sem depender de um site de terceiros. Imita o
que portais de verdade fazem: exige login, mostra "código não encontrado" e
falha de vez em quando (um dos códigos responde "serviço indisponível" na
primeira tentativa).

Uso:
    python portal_treino.py            # sobe em http://127.0.0.1:8765
"""
from __future__ import annotations

import html
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pymupdf

USUARIO, SENHA = "demo", "demo123"
MES = "2026-10"
CLIENTES = {
    "1001": "Padaria Bom Trigo", "1002": "Auto Peças Rio Verde", "1003": "Clínica Vida Plena",
    "1004": "Mercado Boa Compra", "1005": "Gráfica Ponto Final", "1006": "Escola Pequeno Sábio",
    "1007": "Restaurante Sabor da Serra", "1008": "Farmácia Bem Estar", "1009": "Oficina Dois Irmãos",
    "1010": "Loja Casa e Jardim", "1011": "Hotel Estrada Real", "1012": "Academia Corpo Ativo",
}
INSTAVEIS = {"1007"}  # respondem 503 na primeira consulta

PAGINA = """<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><title>Portal de treino</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:560px;margin:48px auto;color:#1f2933}}
h1{{font-size:20px}}label{{display:block;margin:12px 0 4px}}input{{padding:8px;width:100%;box-sizing:border-box}}
button,a.botao{{display:inline-block;margin-top:16px;padding:9px 18px;background:#1F4E78;color:#fff;border:0;
border-radius:4px;text-decoration:none;font-size:14px;cursor:pointer}}.erro{{color:#b42318;font-weight:600}}
.cartao{{border:1px solid #cfd4da;border-radius:6px;padding:16px;margin-top:16px}}</style></head>
<body><h1>Portal de treino · 2ª via de fatura</h1>{corpo}</body></html>"""


class Estado:
    def __init__(self) -> None:
        self.sessoes: set[str] = set()
        self.consultas: dict[str, int] = {}
        self.downloads: list[str] = []
        self.trava = threading.Lock()


def pdf_da_fatura(codigo: str) -> bytes:
    documento = pymupdf.open()
    pagina = documento.new_page(width=420, height=300)
    pagina.insert_text((40, 60), "FATURA (documento de treino)", fontsize=14, fontname="hebo")
    pagina.insert_text((40, 95), f"Cliente: {CLIENTES[codigo]}", fontsize=11, fontname="helv")
    pagina.insert_text((40, 115), f"Código: {codigo}", fontsize=11, fontname="helv")
    pagina.insert_text((40, 135), f"Referência: {MES}", fontsize=11, fontname="helv")
    pagina.insert_text((40, 155), f"Valor: R$ {int(codigo) % 97 * 13 + 120},00", fontsize=11, fontname="helv")
    conteudo = documento.tobytes()
    documento.close()
    return conteudo


class Portal(BaseHTTPRequestHandler):
    server_version = "PortalTreino/1.0"

    def log_message(self, *args) -> None:  # silencioso; o robô tem o próprio registro
        pass

    @property
    def estado(self) -> Estado:
        return self.server.estado  # type: ignore[attr-defined]

    def _logado(self) -> bool:
        cookie = self.headers.get("Cookie", "")
        token = next((p.split("=", 1)[1] for p in cookie.split("; ") if p.startswith("sessao=")), "")
        return token in self.estado.sessoes

    def _responder(self, status: int, corpo: str, cabecalhos: dict[str, str] | None = None) -> None:
        dados = PAGINA.format(corpo=corpo).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dados)))
        for nome, valor in (cabecalhos or {}).items():
            self.send_header(nome, valor)
        self.end_headers()
        self.wfile.write(dados)

    def _redirecionar(self, destino: str, cabecalhos: dict[str, str] | None = None) -> None:
        self.send_response(303)
        self.send_header("Location", destino)
        for nome, valor in (cabecalhos or {}).items():
            self.send_header(nome, valor)
        self.end_headers()

    def _formulario_login(self, status: int = 200, aviso: str = "") -> None:
        self._responder(
            status,
            f'{aviso}<form method="post" action="/login"><label for="usuario">Usuário</label>'
            '<input id="usuario" name="usuario"><label for="senha">Senha</label>'
            '<input id="senha" name="senha" type="password"><button type="submit">Entrar</button></form>',
        )

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path in ("/", "/login"):
            if self._logado():
                return self._redirecionar("/painel")
            return self._formulario_login()
        if not self._logado():
            return self._redirecionar("/login")

        if url.path == "/painel":
            return self._responder(
                200,
                '<form method="get" action="/faturas"><label for="codigo">Código do cliente</label>'
                '<input id="codigo" name="codigo"><button type="submit">Consultar</button></form>',
            )

        if url.path == "/faturas":
            codigo = parse_qs(url.query).get("codigo", [""])[0].strip()
            with self.estado.trava:
                self.estado.consultas[codigo] = self.estado.consultas.get(codigo, 0) + 1
                primeira = self.estado.consultas[codigo] == 1
            if codigo in INSTAVEIS and primeira:
                return self._responder(503, '<p class="erro" id="indisponivel">Serviço temporariamente indisponível.</p>')
            if codigo not in CLIENTES:
                return self._responder(
                    200, f'<p class="erro" id="nao-encontrado">Código {html.escape(codigo)} não encontrado.</p>'
                )
            return self._responder(
                200,
                f'<div class="cartao"><strong>{html.escape(CLIENTES[codigo])}</strong><br>Fatura de {MES}<br>'
                f'<a class="botao" id="baixar" href="/download/{codigo}">Baixar 2ª via</a></div>',
            )

        if url.path.startswith("/download/"):
            codigo = url.path.rsplit("/", 1)[1]
            if codigo not in CLIENTES:
                return self._responder(404, '<p class="erro">Arquivo não encontrado.</p>')
            dados = pdf_da_fatura(codigo)
            with self.estado.trava:
                self.estado.downloads.append(codigo)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Disposition", f'attachment; filename="fatura-{codigo}-{MES}.pdf"')
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)
            return None

        return self._responder(404, '<p class="erro">Página não encontrada.</p>')

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/login":
            return self._responder(404, '<p class="erro">Página não encontrada.</p>')
        tamanho = int(self.headers.get("Content-Length", "0"))
        campos = parse_qs(self.rfile.read(tamanho).decode("utf-8"))
        if campos.get("usuario", [""])[0] == USUARIO and campos.get("senha", [""])[0] == SENHA:
            token = secrets.token_hex(16)
            self.estado.sessoes.add(token)
            return self._redirecionar("/painel", {"Set-Cookie": f"sessao={token}; Path=/; HttpOnly"})
        return self._formulario_login(401, '<p class="erro" id="login-invalido">Usuário ou senha inválidos.</p>')


def criar_servidor(porta: int = 0) -> ThreadingHTTPServer:
    """Cria o servidor (porta 0 = escolhe uma livre). Use `.server_address[1]` para saber a porta."""
    servidor = ThreadingHTTPServer(("127.0.0.1", porta), Portal)
    servidor.estado = Estado()  # type: ignore[attr-defined]
    return servidor


def iniciar_em_segundo_plano(porta: int = 0) -> tuple[ThreadingHTTPServer, str]:
    servidor = criar_servidor(porta)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return servidor, f"http://127.0.0.1:{servidor.server_address[1]}"


if __name__ == "__main__":
    portal = criar_servidor(8765)
    print(f"Portal de treino em http://127.0.0.1:8765  (usuário: {USUARIO}, senha: {SENHA})  Ctrl+C para parar")
    try:
        portal.serve_forever()
    except KeyboardInterrupt:
        pass
