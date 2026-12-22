# Progresso do PLANO_NOBARA_QR.md

Legenda: `[x]` feito e testado · `[~]` feito, pendente de teste (motivo ao lado) · `[ ]` a fazer.

**Agora:** código das seis fases pronto, branch `presets`. Faltam os testes com lâmpada, conta e tela de verdade.

## Ambiente (conferido em 2026-12-22)

| Item | Valor |
|---|---|
| Sistema | Nobara 44 (KDE), kernel 7.2.6 |
| Sessão | KDE Plasma 6.7.4, Wayland |
| Python | 3.14.7 |
| Repositório | `main` em `11b813f`, igual à base do plano |
| Já instalados | PyGObject, GStreamer, `pipewiresrc`, `pw-record`, `pw-dump`, `pw-link` |
| Rede | cabo, `192.168.0.0/24`, firewalld na zona `FedoraWorkstation` |
| Apps para testar | Firefox (`/opt/firefox`), Brave (rpm), Spotify e Stremio (Flatpak). Não há Chrome, Chromium, VLC, mpv nem Haruna |

Ambiente de desenvolvimento: `python3 -m venv --system-site-packages .venv`, depois
`.venv/bin/pip install -r requirements-linux.txt pytest`. Testes: `.venv/bin/python -m pytest`.

## Itens [verificar]

| Fase | Hipótese | Resultado |
|---|---|---|
| 1 | `r["success"]`, `r["result"]["qrcode"]` | Erro confirmado: `{"success": false, "code": "USERCODE_INCORRECT", "msg": …}`. Sucesso: falta um código de verdade |
| 1 | `ip` da nuvem pode ser o público | Não usamos esse campo. Conferir no primeiro login, só por registro |
| 3 | `stackingOrder` vem de trás para frente | Confirmado no Plasma 6.7.4; o script inverte |
| 3 | `resourceClass` dos apps | Vistos: `firefox`, `brave-browser`, `com.stremio.Stremio`, `spotify`. Do `.desktop`, sem ver na tela: VLC, mpv, Haruna, Chrome, Chromium |
| 3 | `position` e `size` do stream são do compositor, não pixels | Confirmado em 100% e 125% |
| 3 | `restore_token` vale uma vez | Confirmado: vem um novo a cada `Start`, e o anterior é trocado |
| 3 | Netflix sai preto na captura | pendente: precisa da sua conta |
| 4 | Nome no D-Bus igual no Flatpak e no nativo | Flatpak: `org.mpris.MediaPlayer2.spotify`, confirmado. Nativo: não instalado aqui |
| 4 | `node.dont-fallback` e `node.dont-reconnect` evitam o microfone | Confirmado num PipeWire isolado com microfone falso. Sem elas, o `pw-record` se liga ao microfone quando o Spotify some e quando o serial não existe; com elas, encerra |

## Diferenças em relação ao plano

- **Log do SDK em `CRITICAL`, não `WARNING`.** Ao renovar o token, o SDK põe o `refresh_token` na
  URL e registra a falha de rede com `logger.error`, com a URL dentro. Testado com um token falso: em
  `WARNING` ele aparecia no log. Pelo mesmo motivo, o texto das exceções de rede nunca é repassado.
- **`update_device_cache()` sem as consultas extras.** Ele faz 4 chamadas por aparelho
  (especificações, estratégia…) que só servem para controlar pela nuvem, e uma falha em qualquer
  uma derruba a lista inteira. Elas são desligadas; ficam a lista e o cômodo das lâmpadas.

- **Pipeline do GStreamer.** O KWin informa uma proporção de pixel absurda (1/2147483647), e o
  `videoscale` do plano falhava com "negotiation problem". Largura e altura agora são fixas, sem
  bordas. O limite de 15 quadros/s é pedido ao próprio KWin (`max-framerate`), não só ao `videorate`.
- **Recorte pela `clientGeometry`,** não pela `frameGeometry`: a barra de título fica de fora.
- **O script do KWin responde para o endereço único da conexão,** não para o nome `local.ambiluz.app`.
  Assim um diagnóstico e o app aberto não recebem a lista um do outro. O nome fica para a instância única.

## Fase 1: login por QR code

- [x] `config.py`: `SESSION_PATH`, `load_session`, `save_session`, `clear_session`; `.gitignore`
- [x] `ambiluz/cloud_qr.py`
- [x] Testes com um servidor Tuya simulado por baixo do SDK de verdade (criptografia incluída)
- [x] `discovery.py`: sessão QR, depois Access ID, depois `devices.json`
- [~] Linha de comando `python -m ambiluz.cloud_qr CODIGO`: testada com código errado no servidor
  real e com o simulado; falta um código de verdade
- [x] Dependências em `requirements.txt` e `packaging/setup.py` (o pacote `.app` só dá para gerar no Mac)
- [~] `app.py` do Mac: QR numa janela, método antigo em "avançado". A lógica foi testada com
  AppKit e rumps simulados; a janela de verdade só no Mac
- [x] `TUYA_HELP`, mensagens de `_search_done` e README

Pronto quando:

- [~] Dados vazios, comando, QR escaneado: lâmpadas com nome e cômodo. **Pendente:** o Davi escanear
- [~] `python app.py` no Mac controla uma lâmpada com a chave do QR. **Pendente:** testar no Mac
- [~] Sem internet e com a rede local, as lâmpadas respondem. **Pendente:** precisa das chaves

Decisões:

- O e-mail da conta, que vem no login, não é salvo.
- `devices.json` é mesclado, não substituído: chaves de outra conta ou do método antigo continuam.
- Se o QR falhar e houver Access ID salvo, ele é usado na mesma busca.
- Depois de 5 QRs seguidos sem leitura (15 min), o login desiste em vez de gerar QR para sempre.
- Uma busca antiga que renova o token não sobrescreve um login mais novo.

## Fase 2: separar o código por plataforma

- [x] Mover o código do macOS para `platform/macos/` (`windows.py`, `audio.py`, `spotify.py`)
- [x] `find_target()` sobre `list_windows()`
- [x] `PLAYERS`, `BROWSERS`, `STREMIO`, `SPOTIFY` e `IGNORE` por plataforma
- [x] Caminhos do Linux em `config.py`
- [x] `controller.py` (só o Linux usa)
- [x] Dependências divididas e `install.sh`
- [x] Testes: `_video_page`, `find_target`, `VideoRegion`, `palette`, contrato dos backends, controlador

Pronto quando:

- [x] Tudo em `ambiluz/`, fora `platform/macos` e `menuviews`, importa no Linux sem módulo falso
  (cada módulo importado num processo limpo, em `tests/test_platform.py`)
- [~] Testes passam (102). **Pendente:** confirmar no Mac que vídeo, Spotify e luz fixa seguem iguais.
  Evidência daqui: com um `Quartz` simulado, o `find_target` e a busca da janela do Spotify antigos e
  novos deram o mesmo resultado em 20.000 listas de janelas aleatórias

Decisões:

- `now_playing()` devolve `state = None` quando o app não respondeu: vale o estado anterior.
- `AppAudio` é uma função em `audio.py` que carrega o backend só no uso, para não haver importação circular.
- `Window` e `Track` ficam em `platform/common.py`.
- A janela do QR do Mac ficou em `menuviews.py`, junto das outras peças de AppKit.

## Fase 3: vídeo no Nobara

- [x] 3.0 Conferir o ambiente (KDE com Wayland, nada a instalar)
- [x] 3.1 Rede: `python -m ambiluz.discovery` acha 2 aparelhos Tuya (3.3). A zona `FedoraWorkstation`
  já libera 1025-65535 em UDP e TCP: não há porta a abrir
- [x] 3.2 Janelas: serviço D-Bus e script do KWin (lista em 12 ms, não deixa script carregado)
- [~] 3.3 Captura: portal ScreenCast e PipeWire. Testada num KWin virtual isolado: cor exata, escala de
  100% e 125%, janela tapada, segunda e terceira vez sem diálogo. **Pendente:** a sua tela

Pronto quando:

- [~] YouTube em janela e em tela cheia, VLC e Stremio mudam a cor. **Pendente:** permissão e lâmpadas.
  Já visto: o alvo certo é escolhido com Firefox, Brave e Stremio de verdade
- [~] Corte de cena sem atraso perceptível. Firefox na sessão virtual, em janela e em tela cheia: os 5 cortes
  viraram comando de 133 a 273 ms depois. A maior parte é da página, que sem GPU desenha 9 quadros/s.
  **Pendente:** olhar a lâmpada
- [~] Pausar por 20 s devolve a luz anterior. Visto na sessão virtual, com lâmpada simulada. **Pendente:** lâmpada
- [~] Reiniciar o app não pede permissão de novo. **Pendente:** a sua sessão
- [~] CPU em 1080p (meta: menos de 15% de um núcleo). **16% na sessão virtual, um pouco acima da meta**, com o
  Firefox disputando os núcleos. **Pendente:** medir na sua sessão. Se continuar acima, dá para acelerar
  o `engine.py` sem mudar o resultado, mas isso precisa do seu ok
- [~] Netflix no Firefox e no Chrome. **Pendente:** precisa da sua conta

Decisões:

- A captura liga quando há um vídeo na tela e desliga 15 s depois do último pedido de quadro.
- O que estiver por cima do vídeo vira preto no quadro: não entra como cor nem como movimento.
- Permissão negada ou compartilhamento encerrado: só volta quando o usuário pede.
- A permissão é pedida ao ligar "Seguir o vídeo", não no meio do primeiro vídeo.
- `runner.py` ganhou uma checagem de player tapado; no Mac ela sempre dá zero.

## Fase 4: Spotify no Nobara

- [x] 4.1 MPRIS: testado com o Spotify Flatpak tocando
- [x] 4.2 Só o som do Spotify: testado com o Spotify de verdade no headset e num PipeWire isolado
- [~] 4.3 Canvas: usa a captura da Fase 3, só se já houver permissão. **Pendente:** permissão da tela

Teste sem lâmpada: `.venv/bin/python -m ambiluz.platform.linux.check_music`

Pronto quando:

- [~] Cores mudam com a capa e a luz pulsa, com caixa e com fone. Com o Spotify de verdade e uma lâmpada
  simulada, funciona no headset. **Pendente:** ver na lâmpada, e com a caixa de som (HDMI)
- [x] Um vídeo tocando junto não interfere (tons diferentes no PipeWire isolado: só o do Spotify chega)
- [x] Com o Spotify fechado, nenhuma ligação com o microfone (o gravador encerra em menos de 1 s)

Decisões:

- O fim do `pw-record` conta como som parado há muito tempo: a captura recomeça na hora.
- Spotify "tocando" em outro aparelho (Connect) não tem saída local: ele tenta de novo a cada 1 s.
- Corrigida no `runner.py` uma corrida que já existia: desligar no instante em que a sincronização
  começava podia deixar a thread rodando. Vale também para o Mac.

## Fase 5: interface e instalação

- [x] 5.1 Interface em PySide6 (`ambiluz/ui_qt/`, `app_linux.py`). Conferida na sessão virtual em tema
  claro e escuro; segunda instância, `--sair`, SIGTERM, SIGINT e reabrir depois de `kill -9`
- [x] 5.2 `install-linux.sh`, `uninstall-linux.sh`, atalho e início automático. Testados numa conta limpa
  isolada, com espaço e acento no caminho; reinstalar com o app aberto; Python trocado

Pronto quando:

- [~] Conta limpa: instalar funciona. **Pendente:** QR e "Seguir o vídeo" com a sua conta e lâmpadas
- [~] Depois de reiniciar o PC, o app abre e as lâmpadas voltam ao modo anterior. **Pendente:** reiniciar.
  O arquivo de início automático tem teste, e o controlador religa vídeo e Spotify ao abrir
- [x] Ícone na bandeja e painel: conferidos num Plasma completo isolado, com cliques de um mouse virtual
  (abrir, fechar, submenus, clicar fora), em tema claro e escuro

Decisões:

- PySide6 vem do pip (a versão do app não depende da do sistema). O estilo é o Fusion com as cores do Plasma.
- **Painel na bandeja em vez de janela** (pedido do Davi depois de usar): o desenho segue o menu do Mac,
  sem barra de título nem botão na barra de tarefas. O `kwin_popup.js` o encosta na barra, centrado no
  ícone clicado; aberto pelo menu de aplicativos, fica no canto. Clicar fora ou Esc fecha.
- Sem bandeja, o painel não se esconde sozinho e fechar sai do app.
- O atalho usa o Python do sistema num venv; se a versão mudar, avisa e pede `ambiluz --reinstalar`.
- Um login feito durante uma busca na rede entra na fila em vez de se perder.

## Fase 6: fechamento

- [ ] Opcional: `app.py` do Mac no `controller.py`. Não feito: só dá para testar no Mac
- [~] CI em `.github/workflows/testes.yml`. **Pendente:** só roda depois de um push
- [ ] Teste de resistência (2 h, suspender, trocar de Wi-Fi, lâmpada no interruptor). **Pendente:** lâmpadas
- [x] Versão 2.4 em `packaging/setup.py`

## Depois do plano: presets

- [x] 12 presets em movimento e a aba Presets no painel do Linux. Testados com lâmpadas simuladas
- [ ] Ver na lâmpada: cores, suavidade e a Lareira. **Pendente:** lâmpadas
- [ ] No menu do Mac. Não feito: o `app.py` ainda não usa o `controller.py`, e só dá para testar lá

## Para conferir no Mac

Nada foi testado no Mac a partir do Nobara. A lista cresce a cada fase.

- [ ] Fase 1: `.venv/bin/pip install -r requirements-macos.txt && .venv/bin/python app.py`, depois Ajustes →
  Conta Tuya…: a janela do QR abre, conta o tempo, fecha sozinha ao concluir, e Cancelar funciona
- [ ] Fase 1: em Conta Tuya…, o botão "Usar Access ID e Secret (avançado)…" abre o fluxo antigo
- [ ] Fase 1: `./install.sh` empacota as bibliotecas novas (`tuya_sharing`, `segno`, `paho`)
- [ ] Fase 2: vídeo no navegador em janela e em tela cheia, Stremio ou VLC
- [ ] Fase 2: Seguir o Spotify (cores da capa, do Canvas e pulso no grave)
- [ ] Fase 2: luz fixa, brilho, renomear e apagar todas; nomes das cores nos cartões
- [ ] Fases 3 a 5: vídeo em janela (o localizador do player e o `runner.py` mudaram um pouco), Spotify
  e a roda de cores (a conta foi para `wheel.py`; os pixels são idênticos aos de antes)
- [ ] Fase 6: `./install.sh` gera a versão 2.4
- [ ] Presets: Seguir o Spotify e piscar para identificar (o piscar mudou de lugar no `music.py`)
