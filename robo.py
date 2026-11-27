"""Robô que lê uma planilha de clientes, entra em um portal, baixa a fatura de cada um e anota o resultado.

Uso:
    python robo.py --demo                         # sobe o portal de treino e roda com a planilha de exemplo
    python robo.py clientes.xlsx --url http://127.0.0.1:8765

O que ele faz, linha por linha da planilha:
    1. consulta o código do cliente no portal;
    2. baixa o PDF e salva em baixados/<código>-<mês>.pdf;
    3. grava na própria planilha: ok ou erro, nome do arquivo, data e hora, detalhe.

Se o portal falhar, tenta de novo (até 3 vezes). Se a execução for interrompida,
a próxima continua de onde parou: linhas com "ok" não são baixadas outra vez.
Em caso de erro, uma captura da tela fica em erros/.

Usuário e senha vêm das variáveis de ambiente PORTAL_USUARIO e PORTAL_SENHA
(o portal de treino aceita demo / demo123). Nenhuma senha fica no código.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from playwright.sync_api import Error as ErroPlaywright
from playwright.sync_api import Page, sync_playwright

COLUNAS = ["Código", "Cliente", "Status", "Arquivo", "Quando", "Detalhe"]
ESPERA_MS = 10_000


class NaoEncontrado(Exception):
    """O portal respondeu que o código não existe; tentar de novo não adianta."""


class PortalInstavel(Exception):
    """Falha passageira do portal; vale tentar de novo."""


class LoginRecusado(Exception):
    """Usuário ou senha não foram aceitos."""


@dataclass
class Resumo:
    baixados: int = 0
    ja_estavam_ok: int = 0
    erros: int = 0
    registro: list[str] = field(default_factory=list)

    def anotar(self, mensagem: str) -> None:
        self.registro.append(mensagem)
        print(mensagem)


def criar_planilha_exemplo(caminho: Path) -> None:
    """Planilha de entrada com 11 códigos que existem no portal de treino e 1 que não existe."""
    from portal_treino import CLIENTES

    livro = Workbook()
    aba = livro.active
    aba.title = "Clientes"
    aba.append(COLUNAS)
    for celula in aba[1]:
        celula.font = Font(bold=True, color="FFFFFF")
        celula.fill = PatternFill("solid", start_color="1F4E78")
    for codigo, nome in list(CLIENTES.items())[:11]:
        aba.append([codigo, nome])
    aba.append(["9999", "Cliente com código errado"])
    for letra, largura in zip("ABCDEF", (10, 32, 9, 26, 18, 44)):
        aba.column_dimensions[letra].width = largura
    aba.freeze_panes = "A2"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    livro.save(caminho)


def entrar(pagina: Page, url: str, usuario: str, senha: str) -> None:
    pagina.goto(f"{url}/login")
    pagina.get_by_label("Usuário").fill(usuario)
    pagina.get_by_label("Senha").fill(senha)
    with pagina.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/login")) as resposta:
        pagina.get_by_role("button", name="Entrar").click()
    if resposta.value.status == 401:
        raise LoginRecusado("usuário ou senha não aceitos pelo portal")
    pagina.wait_for_url(f"{url}/painel")


def baixar_fatura(pagina: Page, url: str, codigo: str, pasta: Path) -> Path:
    """Consulta um código e salva o PDF. Levanta NaoEncontrado ou PortalInstavel."""
    pagina.goto(f"{url}/painel")
    pagina.get_by_label("Código do cliente").fill(codigo)
    with pagina.expect_response(lambda r: "/faturas" in r.url) as resposta:
        pagina.get_by_role("button", name="Consultar").click()
    if resposta.value.status >= 500:
        raise PortalInstavel(f"portal respondeu {resposta.value.status}")
    pagina.wait_for_load_state()
    if pagina.locator("#nao-encontrado").count():
        raise NaoEncontrado("código não encontrado no portal")

    with pagina.expect_download() as download:
        pagina.locator("#baixar").click()
    sugerido = download.value.suggested_filename  # fatura-<código>-<mês>.pdf
    mes = sugerido.removesuffix(".pdf").split("-", 2)[2] if sugerido.count("-") >= 2 else "sem-mes"
    destino = pasta / f"{codigo}-{mes}.pdf"
    download.value.save_as(destino)
    if destino.read_bytes()[:4] != b"%PDF":
        destino.unlink()
        raise PortalInstavel("o arquivo baixado não é um PDF")
    return destino


def executar(planilha: Path, url: str, usuario: str, senha: str, pasta: Path | None = None,
             tentativas: int = 3, mostrar_navegador: bool = False) -> Resumo:
    pasta = pasta or planilha.parent / "baixados"
    pasta_erros = planilha.parent / "erros"
    pasta.mkdir(parents=True, exist_ok=True)

    livro = load_workbook(planilha)
    aba = livro.active
    cabecalho = [str(c.value or "").strip() for c in aba[1]]
    faltando = [c for c in COLUNAS[:2] if c not in cabecalho]
    if faltando:
        raise ValueError(f"A planilha precisa das colunas: {', '.join(faltando)}")
    for nome in COLUNAS[2:]:
        if nome not in cabecalho:
            cabecalho.append(nome)
            aba.cell(row=1, column=len(cabecalho), value=nome)
    coluna = {nome: cabecalho.index(nome) + 1 for nome in COLUNAS}

    resumo = Resumo()
    with sync_playwright() as p:
        navegador = p.chromium.launch(headless=not mostrar_navegador)
        contexto = navegador.new_context(accept_downloads=True)
        contexto.set_default_timeout(ESPERA_MS)
        pagina = contexto.new_page()
        entrar(pagina, url, usuario, senha)

        for linha in range(2, aba.max_row + 1):
            codigo = str(aba.cell(row=linha, column=coluna["Código"]).value or "").strip()
            if not codigo:
                continue
            if str(aba.cell(row=linha, column=coluna["Status"]).value or "").strip().lower() == "ok":
                resumo.ja_estavam_ok += 1
                continue

            status, arquivo, detalhe = "erro", "", ""
            for tentativa in range(1, tentativas + 1):
                try:
                    destino = baixar_fatura(pagina, url, codigo, pasta)
                    status, arquivo = "ok", destino.name
                    detalhe = "" if tentativa == 1 else f"baixado na tentativa {tentativa}"
                    break
                except NaoEncontrado as erro:
                    detalhe = str(erro)
                    break
                except (PortalInstavel, ErroPlaywright) as erro:
                    detalhe = f"{tentativas} tentativas sem sucesso: {str(erro).splitlines()[0]}"
                    resumo.anotar(f"  {codigo}: tentativa {tentativa} falhou ({str(erro).splitlines()[0]})")

            if status == "ok":
                resumo.baixados += 1
            else:
                resumo.erros += 1
                pasta_erros.mkdir(exist_ok=True)
                pagina.screenshot(path=str(pasta_erros / f"{codigo}.png"))
            resumo.anotar(f"{codigo}: {status}" + (f" ({detalhe})" if detalhe else ""))

            for nome, valor in (("Status", status), ("Arquivo", arquivo),
                                ("Quando", datetime.now().strftime("%d/%m/%Y %H:%M")), ("Detalhe", detalhe)):
                aba.cell(row=linha, column=coluna[nome], value=valor)
            livro.save(planilha)  # grava a cada linha: uma queda no meio não perde o que já foi feito

        navegador.close()
    return resumo


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Baixa a fatura de cada cliente de uma planilha e anota o resultado.")
    parser.add_argument("planilha", type=Path, nargs="?", default=Path("clientes.xlsx"))
    parser.add_argument("--url", help="endereço do portal, por exemplo http://127.0.0.1:8765")
    parser.add_argument("--demo", action="store_true", help="sobe o portal de treino e cria a planilha de exemplo se faltar")
    parser.add_argument("--janela", action="store_true", help="mostra o navegador trabalhando")
    opcoes = parser.parse_args(argumentos)

    url = opcoes.url
    if opcoes.demo:
        from portal_treino import iniciar_em_segundo_plano

        _, url = iniciar_em_segundo_plano()
        os.environ.setdefault("PORTAL_USUARIO", "demo")
        os.environ.setdefault("PORTAL_SENHA", "demo123")
        if not opcoes.planilha.exists():
            criar_planilha_exemplo(opcoes.planilha)
            print(f"Planilha de exemplo criada: {opcoes.planilha}")
    if not url:
        parser.error("informe --url ou use --demo")
    usuario, senha = os.environ.get("PORTAL_USUARIO"), os.environ.get("PORTAL_SENHA")
    if not usuario or not senha:
        print("Defina as variáveis de ambiente PORTAL_USUARIO e PORTAL_SENHA.", file=sys.stderr)
        return 2
    if not opcoes.planilha.exists():
        print(f"Planilha não encontrada: {opcoes.planilha}", file=sys.stderr)
        return 2

    try:
        resumo = executar(opcoes.planilha, url, usuario, senha, mostrar_navegador=opcoes.janela)
    except LoginRecusado as erro:
        print(f"Login recusado: {erro}", file=sys.stderr)
        return 1
    except PermissionError:
        print(f"Feche {opcoes.planilha} no Excel e rode de novo.", file=sys.stderr)
        return 1
    print(f"\nBaixados agora: {resumo.baixados} | já estavam ok: {resumo.ja_estavam_ok} | com erro: {resumo.erros}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
