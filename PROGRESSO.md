# Progresso do PLANO_NOBARA_QR.md

Legenda: `[x]` feito e testado · `[~]` feito, pendente de teste (motivo ao lado) · `[ ]` a fazer.

**Agora:** Fase 1, branch `fase-1-login-qr`.

## Ambiente (conferido em 2026-12-22)

| Item | Valor |
|---|---|
| Sistema | Nobara 44 (KDE), kernel 7.2.6 |
| Sessão | KDE Plasma 6.7.4, Wayland |
| Python | 3.14.7 |
| Repositório | `main` em `11b813f`, igual à base do plano |
| Já instalados | PyGObject, GStreamer, `pipewiresrc`, `pw-record`, `pw-dump`, `pw-link` |
| Rede | cabo, `192.168.0.0/24`, firewalld na zona `FedoraWorkstation` |
| Apps para testar | Brave (rpm), Spotify e Stremio (Flatpak). Não há Firefox, Chrome, VLC, mpv nem Haruna |

Ambiente de desenvolvimento: `python3 -m venv --system-site-packages .venv`, depois
`.venv/bin/pip install -r requirements.txt pytest`. Testes: `.venv/bin/python -m pytest`.

## Itens [verificar]

| Fase | Hipótese | Resultado |
|---|---|---|
| 1 | `r["success"]`, `r["result"]["qrcode"]` | Erro confirmado: `{"success": false, "code": "USERCODE_INCORRECT", "msg": …}`. Sucesso: falta um código de verdade |
| 1 | `ip` da nuvem pode ser o público | Não usamos esse campo. Conferir no primeiro login, só por registro |
| 3 | `stackingOrder` vem de trás para frente | a fazer |
| 3 | Netflix sai preto na captura | a fazer |
| 4 | Nome no D-Bus igual no Flatpak e no nativo | a fazer |
| 4 | `node.dont-fallback` e `node.dont-reconnect` evitam o microfone | a fazer |

## Diferenças em relação ao plano

- **Log do SDK em `CRITICAL`, não `WARNING`.** Ao renovar o token, o SDK põe o `refresh_token` na
  URL e registra a falha de rede com `logger.error`, com a URL dentro. Testado com um token falso: em
  `WARNING` ele aparecia no log. Pelo mesmo motivo, o texto das exceções de rede nunca é repassado.
- **`update_device_cache()` sem as consultas extras.** Ele faz 4 chamadas por aparelho
  (especificações, estratégia…) que só servem para controlar pela nuvem, e uma falha em qualquer
  uma derruba a lista inteira. Elas são desligadas; ficam a lista e o cômodo das lâmpadas.

## Fase 1: login por QR code

- [ ] `config.py`: `SESSION_PATH`, `load_session`, `save_session`, `clear_session`; `.gitignore`
- [ ] `ambiluz/cloud_qr.py`
- [ ] Testes com o SDK simulado
- [ ] `discovery.py`: sessão QR, depois Access ID, depois `devices.json`
- [ ] Linha de comando `python -m ambiluz.cloud_qr CODIGO`
- [ ] Dependências em `requirements.txt` e `packaging/setup.py`
- [ ] `app.py` do Mac: QR numa janela, método antigo em "avançado"
- [ ] `TUYA_HELP`, mensagens de `_search_done` e README

Pronto quando:

- [ ] Dados vazios, comando, QR escaneado: lâmpadas com nome e cômodo
- [ ] `python app.py` no Mac controla uma lâmpada com a chave do QR
- [ ] Sem internet e com a rede local, as lâmpadas respondem

## Fase 2: separar o código por plataforma

- [ ] Mover o código do macOS para `platform/macos/`
- [ ] `find_target()` sobre `list_windows()`
- [ ] `PLAYERS`, `BROWSERS` e `IGNORE` por plataforma
- [ ] Caminhos do Linux em `config.py`
- [ ] `controller.py` (só o Linux usa)
- [ ] Dependências divididas e `install.sh`
- [ ] Testes: `_video_page`, `find_target`, `VideoRegion`, `palette`

Pronto quando:

- [ ] Tudo em `ambiluz/`, fora `platform/macos` e `menuviews`, importa no Linux
- [ ] Testes passam, e no Mac vídeo, Spotify e luz fixa seguem iguais

## Fase 3: vídeo no Nobara

- [x] 3.0 Conferir o ambiente (KDE com Wayland, nada a instalar)
- [ ] 3.1 Rede: `python -m ambiluz.discovery` e firewall
- [ ] 3.2 Janelas: serviço D-Bus e script do KWin
- [ ] 3.3 Captura: portal ScreenCast e PipeWire

Pronto quando:

- [ ] YouTube em janela e em tela cheia, VLC e Stremio mudam a cor
- [ ] Corte de cena sem atraso perceptível
- [ ] Pausar por 20 s devolve a luz anterior
- [ ] Reiniciar o app não pede permissão de novo
- [ ] CPU em 1080p medida (meta: menos de 15% de um núcleo)
- [ ] Netflix no Firefox e no Chrome testado

## Fase 4: Spotify no Nobara

- [ ] 4.1 MPRIS
- [ ] 4.2 Só o som do Spotify
- [ ] 4.3 Canvas

Pronto quando:

- [ ] Cores mudam com a capa e a luz pulsa, com caixa e com fone
- [ ] Um vídeo tocando junto não interfere
- [ ] Com o Spotify fechado, nenhuma ligação com o microfone

## Fase 5: interface e instalação

- [ ] 5.1 Interface em PySide6
- [ ] 5.2 Instalação

Pronto quando:

- [ ] Conta limpa: instalar, QR e "Seguir o vídeo" só com o README
- [ ] Depois de reiniciar o PC, o app abre e as lâmpadas voltam ao modo anterior

## Fase 6: fechamento

- [ ] Opcional: `app.py` do Mac no `controller.py`
- [ ] CI no GitHub Actions
- [ ] Teste de resistência
- [ ] Versão em `packaging/setup.py`

## Para conferir no Mac

Nada foi testado no Mac a partir do Nobara. A lista cresce a cada fase.
