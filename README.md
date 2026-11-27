# Robô de portal: da planilha ao arquivo baixado

Lê uma planilha de clientes, entra em um portal com login, baixa a fatura de cada um, salva com nome padronizado e anota na própria planilha o que deu certo e o que não deu.

Feito para quem toda semana ou todo mês entra em um site, pesquisa código por código e baixa os arquivos à mão: segundas vias, boletos, relatórios, comprovantes.

![Planilha preenchida pelo robô](docs/previa.png)

*Planilha de exemplo depois de uma execução: 11 arquivos baixados, 1 código que o portal não reconhece.*

## O que muda

| Hoje, à mão | Com o robô |
|---|---|
| Entrar no portal, digitar cada código, baixar, renomear, salvar na pasta certa | Um comando faz a lista inteira |
| Não se sabe o que faltou baixar | Cada linha da planilha fica com "ok" ou "erro", arquivo, data e motivo |
| O portal cai no meio e é preciso recomeçar | Ele tenta de novo e, na próxima execução, continua de onde parou |

## O que ele faz

1. Faz login com usuário e senha lidos de variáveis de ambiente (nenhuma senha fica no código).
2. Para cada linha da planilha sem "ok": consulta o código, baixa o PDF e salva em `baixados/<código>-<mês>.pdf`.
3. Confere se o arquivo baixado é mesmo um PDF.
4. Grava o resultado na planilha a cada linha, para não perder o que já foi feito se a execução for interrompida.
5. Se o portal falhar, tenta até 3 vezes. Se o código não existir, anota o motivo e segue.
6. Em caso de erro, salva uma captura da tela em `erros/`.

## Portal de treino

Para a demonstração não depender de um site de terceiros, o repositório traz um portal local (`portal_treino.py`) que se comporta como os de verdade: exige login, responde "código não encontrado" e falha na primeira consulta de um dos códigos.

![Tela do portal de treino](docs/portal.png)

## Como rodar

Requer Python 3.10 ou mais recente.

```
pip install -r requirements.txt
python -m playwright install chromium
python robo.py --demo
```

`--demo` sobe o portal de treino, cria `clientes.xlsx` se ela não existir e executa. Acrescente `--janela` para ver o navegador trabalhando. Rode uma segunda vez para ver que nada que já está "ok" é baixado de novo.

Testes: `python -m pytest`

## Em um portal real

O fluxo é o mesmo; mudam os campos e botões de cada site. Trabalho só com acesso autorizado pelo dono da conta e não contorno captcha nem bloqueios do site. Quando o login pede código por SMS ou captcha, a pessoa faz esse passo e o robô assume a partir dali.

---

## English

A browser robot (Python + Playwright) that reads a client list from Excel, logs in to a web portal, downloads each client's bill, saves it under a standard name, and writes the outcome back to the spreadsheet: ok or error, file name, timestamp, and reason. It retries transient failures, resumes where it stopped, and saves a screenshot on error. The repository includes a local practice portal so the demo runs without any third-party site.

```
pip install -r requirements.txt
python -m playwright install chromium
python robo.py --demo
```

Credentials come from environment variables. I only automate portals with the account owner's authorization and do not bypass captchas.
