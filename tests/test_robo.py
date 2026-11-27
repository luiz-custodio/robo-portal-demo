from pathlib import Path
import sys

import pytest
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import portal_treino
import robo


@pytest.fixture()
def portal():
    servidor, url = portal_treino.iniciar_em_segundo_plano()
    yield servidor, url
    servidor.shutdown()
    servidor.server_close()


def linhas(planilha: Path) -> dict[str, dict]:
    aba = load_workbook(planilha).active
    cabecalho = [c.value for c in aba[1]]
    return {str(l[0]): dict(zip(cabecalho, l)) for l in aba.iter_rows(min_row=2, values_only=True)}


def test_baixa_tudo_anota_e_retoma(tmp_path, portal):
    servidor, url = portal
    planilha = tmp_path / "clientes.xlsx"
    robo.criar_planilha_exemplo(planilha)

    resumo = robo.executar(planilha, url, "demo", "demo123")
    assert (resumo.baixados, resumo.erros, resumo.ja_estavam_ok) == (11, 1, 0)

    baixados = sorted((tmp_path / "baixados").glob("*.pdf"))
    assert len(baixados) == 11
    assert all(arquivo.read_bytes()[:4] == b"%PDF" for arquivo in baixados)
    assert baixados[0].name == "1001-2026-10.pdf"

    registro = linhas(planilha)
    assert registro["1001"]["Status"] == "ok" and registro["1001"]["Arquivo"] == "1001-2026-10.pdf"
    assert registro["1007"]["Status"] == "ok", "o código instável deve passar na nova tentativa"
    assert registro["1007"]["Detalhe"] == "baixado na tentativa 2"
    assert registro["9999"]["Status"] == "erro"
    assert registro["9999"]["Detalhe"] == "código não encontrado no portal"
    assert (tmp_path / "erros" / "9999.png").exists()
    assert all(r["Quando"] for r in registro.values())

    # Segunda execução: nada que já está ok é baixado de novo.
    downloads_antes = len(servidor.estado.downloads)
    resumo = robo.executar(planilha, url, "demo", "demo123")
    assert (resumo.baixados, resumo.erros, resumo.ja_estavam_ok) == (0, 1, 11)
    assert len(servidor.estado.downloads) == downloads_antes == 11


def test_login_recusado(tmp_path, portal):
    _, url = portal
    planilha = tmp_path / "clientes.xlsx"
    robo.criar_planilha_exemplo(planilha)
    with pytest.raises(robo.LoginRecusado):
        robo.executar(planilha, url, "demo", "senha-errada")
    assert not list((tmp_path / "baixados").glob("*.pdf"))


def test_planilha_sem_as_colunas_necessarias(tmp_path):
    planilha = tmp_path / "errada.xlsx"
    livro = Workbook()
    livro.active.append(["Nome", "Telefone"])
    livro.save(planilha)
    with pytest.raises(ValueError, match="Código"):
        robo.executar(planilha, "http://127.0.0.1:9", "demo", "demo123")


def test_portal_exige_login(portal):
    import urllib.request

    _, url = portal
    resposta = urllib.request.urlopen(f"{url}/download/1001")
    assert resposta.url.endswith("/login"), "sem sessão, o portal manda para a tela de login"
