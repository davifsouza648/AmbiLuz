# AmbiLuz

Um app para Mac e Linux (Nobara e Fedora com KDE Plasma) que deixa as lâmpadas RGB da casa da cor do que está passando na tela, como um Ambilight, ou faz elas seguirem a música do Spotify.

Funciona com lâmpadas **Tuya** (Elgin Smart, Smart Life, Positivo, Nova Digital e outras marcas que usam o app Smart Life) e **WiZ**. O app procura as lâmpadas na rede sozinho.

## Instalação no Mac

Para o Linux, veja [Nobara e Fedora](#nobara-e-fedora).

```bash
./install.sh
```

O script gera um `AmbiLuz.app` autônomo (com o próprio Python dentro) e instala em `/Applications`. Depois disso a pasta do projeto pode ser apagada. Para gerar o app é preciso ter Python 3.9+ (python.org ou Homebrew); para usar, não.

Na primeira vez, o macOS pede duas permissões. Libere as duas e reabra o app se necessário:

- **Gravação de Tela e Áudio do Sistema**, para ler as cores do vídeo e o som do Spotify.
- **Rede Local**, para achar e controlar as lâmpadas.

Para seguir o Spotify, o macOS também pergunta se o AmbiLuz pode controlar o Spotify (**Automação**). O app só lê qual música está tocando.

Elas ficam em Ajustes do Sistema → Privacidade e Segurança.

### Onde ficam as coisas

| O quê | Onde |
|---|---|
| App | `/Applications/AmbiLuz.app` |
| Configuração e chaves | `~/Library/Application Support/AmbiLuz/` |
| Log | `~/Library/Logs/AmbiLuz.log` |
| Abrir ao iniciar o Mac | `~/Library/LaunchAgents/local.ambiluz.app.plist` |

As chaves nunca vão para o git (estão no `.gitignore`).

Para desinstalar, rode `./uninstall.sh`, ou `./uninstall.sh --tudo` para apagar também a configuração. Sem a pasta do projeto, basta apagar os itens da tabela.

## Nobara e Fedora

Precisa do KDE Plasma em Wayland, que é o padrão do Nobara. Em outros ambientes dá para controlar as lâmpadas e seguir o Spotify, mas não o vídeo.

```bash
./install-linux.sh
```

O script instala só na sua conta, sem `sudo`. Se faltar algum pacote do sistema (PyGObject, GStreamer ou PipeWire), ele mostra quais e pergunta antes de usar o `dnf`. Depois disso a pasta do projeto pode ser apagada.

1. O AmbiLuz abre sozinho no fim; depois, use o menu de aplicativos ou o comando `ambiluz`. Ele vive na bandeja do sistema: clique no ícone de lâmpada para abrir o painel, e fora dele (ou Esc) para fechar. Se o ícone ficar escondido na setinha ˄ da bandeja, dá para fixá-lo em *Configurar bandeja do sistema*.
2. Lâmpadas Tuya: clique em **Entrar com a conta Tuya…** e siga [os passos da chave local](#lâmpadas-tuya-a-chave-local). Lâmpadas WiZ aparecem sozinhas.
3. Escolha uma lâmpada e ligue **Seguir o vídeo**. O Plasma pergunta qual tela compartilhar: escolha o monitor onde você vê vídeos e deixe marcada a opção de permitir a restauração, para ele não perguntar de novo.

Para sair, use **Sair** no painel ou no botão direito do ícone. **Ajustes → Abrir ao iniciar o sistema** faz ele abrir junto com a sessão.

### O que muda em relação ao Mac

- O painel é o mesmo menu do Mac, encostado na barra do Plasma. No Wayland quem o posiciona é um pequeno script do KWin, que sai junto com o app.
- A captura é do monitor inteiro, pelo portal do sistema, e o app usa só o pedaço da janela do vídeo. Enquanto há um vídeo na tela, o Plasma mostra o aviso de tela compartilhada; ele some 15 s depois que o vídeo acaba. Um vídeo num monitor que você não compartilhou não é visto.
- Se você negar a permissão ou encerrar o compartilhamento, o painel mostra o botão **Tentar de novo**.
- Do Spotify, o app lê a música pelo D-Bus e o som pelo PipeWire, ligado só na saída do Spotify. O microfone nunca é usado. Serve para o Spotify nativo e o Flatpak.
- Players reconhecidos: VLC, mpv, Haruna e Stremio. Navegadores: Firefox, Brave, Chrome e Chromium. Para ver com que nome o Plasma chama uma janela, rode `python -m ambiluz.platform.linux.windows` com o app aberto.

### Onde ficam as coisas no Linux

| O quê | Onde |
|---|---|
| App e bibliotecas | `~/.local/share/ambiluz/` |
| Comando | `~/.local/bin/ambiluz` |
| Atalho e ícone | `~/.local/share/applications/local.ambiluz.app.desktop` e `~/.local/share/icons/` |
| Configuração e chaves | `~/.config/ambiluz/` |
| Log | `~/.local/state/ambiluz/ambiluz.log` |
| Abrir ao iniciar | `~/.config/autostart/local.ambiluz.app.desktop` |

Quando uma atualização do Fedora troca a versão do Python, o app avisa e pede para rodar `ambiluz --reinstalar`. As lâmpadas e os ajustes continuam salvos.

Para desinstalar, rode `./uninstall-linux.sh`, ou `./uninstall-linux.sh --tudo` para apagar também a configuração. Sem a pasta do projeto, há uma cópia em `~/.local/share/ambiluz/app/`.

### Se algo não funcionar

- **Nenhuma lâmpada na rede**: o firewall do Nobara já deixa passar as respostas. Em outra zona do firewalld, libere as portas UDP 6666, 6667 e 7000 (Tuya) e 38899 (WiZ).
- **O vídeo não muda a cor**: com o vídeo tocando, rode `python -m ambiluz.platform.linux.check`. Ele mostra a janela escolhida, a cor e o uso de CPU, sem mexer nas lâmpadas.
- **O Spotify não pulsa**: com uma música tocando, rode `python -m ambiluz.platform.linux.check_music`.

Esses comandos rodam na pasta `~/.local/share/ambiluz/app`, com `../venv/bin/python` no lugar de `python`.

## Lâmpadas

Cada lâmpada encontrada vira um cartão no menu (veja abaixo). Para cada uma dá para:

- escolher se ela segue o vídeo, segue o Spotify ou tem uma luz fixa;
- escolher a **posição**: tela inteira (cor principal), tela inteira (segunda cor da cena), lado esquerdo, lado direito, parte de cima ou parte de baixo;
- **piscar** para descobrir qual é qual.

Com duas lâmpadas, uma de cada lado da TV ou do monitor, use *Lado esquerdo* e *Lado direito*. Se as duas estiverem juntas atrás da tela, use *cor principal* e *segunda cor*: a cena aparece com as suas duas cores mais fortes.

Lâmpadas que não respondem (desligadas no interruptor) são procuradas de novo a cada 30 s enquanto o AmbiLuz está ligado. Se o roteador der outro IP para uma lâmpada, o app a encontra de novo pela rede.

### Lâmpadas WiZ

São encontradas sozinhas, sem conta nem chave.

### Lâmpadas Tuya: a chave local

Lâmpadas Tuya só aceitam comandos pela rede com uma `local_key`, que fica na nuvem da Tuya. O AmbiLuz busca as chaves de todas as lâmpadas da conta com um QR code, sem conta de desenvolvedor:

1. Coloque as lâmpadas no app **Smart Life**. No caso da Elgin, passe do app Elgin Smart para o Smart Life. Elas continuam funcionando com o Google Home; é só vincular o Smart Life lá.
2. No Smart Life, abra **Eu → engrenagem → Conta e Segurança → Código do Usuário** e copie o código.
3. No AmbiLuz, abra **Ajustes → Conta Tuya…**, digite o código e escaneie com o Smart Life o QR code que aparece. Confirme o login no celular.

A nuvem só serve para buscar as chaves, os nomes e os cômodos. Os comandos vão direto para as lâmpadas pela rede da casa: elas respondem mesmo sem internet, e continuam respondendo se o login expirar.

As chaves só mudam quando a lâmpada é pareada de novo. Nesse caso, ou para uma lâmpada nova, use **Procurar lâmpadas na rede**. Se o login tiver expirado, use **Conta Tuya…** outra vez.

O login usa o SDK que a Tuya mantém para o Home Assistant, com o registro público dele. Se a Tuya um dia bloquear esse registro para outros apps, dá para usar outro na variável de ambiente `AMBILUZ_TUYA_CLIENT_ID` ou seguir o método abaixo.

<details>
<summary>Método alternativo: Access ID e Secret</summary>

1. Em https://platform.tuya.com, vá em **Cloud → Development → Create Cloud Project** e escolha Industry *Smart Home*, Development Method *Smart Home* e Data Center **Western America**.
2. Dentro do projeto, abra **Devices → Link App Account → Add App Account** e escaneie o QR code pelo Smart Life (aba **Eu**, ícone de scan).
3. Na aba **Overview**, copie o **Access ID** e o **Access Secret**.
4. Em **Ajustes → Conta Tuya…**, clique em **Usar Access ID e Secret (avançado)…** e cole os dois.

Quem já usava este método não precisa mudar nada.

</details>

## Uso

Clique no 💡, escolha uma lâmpada e ligue **Seguir o vídeo**. O app fica esperando (💤) e só mexe nas lâmpadas quando aparece um vídeo de uma das **Fontes de vídeo**:

- **Stremio**: qualquer janela do Stremio na tela.
- **Players de vídeo**: VLC, IINA, QuickTime, Infuse, Plex, Kodi, mpv…
- **Sites de vídeo no navegador**: YouTube, Netflix, Prime Video, Disney+, Max, Globoplay, Twitch… em Firefox, Chrome, Safari, Arc, Brave, Edge e outros, em tela cheia ou numa janela de qualquer tamanho. Na janela, a aba precisa ser a página de um vídeo (o título é do tipo "Nome do vídeo - YouTube"; a página inicial não conta), e o app acha o player pela parte da janela que se mexe e usa só ela, sem as miniaturas e os comentários em volta. Com o vídeo pausado por 20 s, as lâmpadas voltam à luz normal.
- **Qualquer app em tela cheia**: jogos e o resto. Fica desligado por padrão.

Fora disso, cada lâmpada volta à luz que tinha antes. A primeira linha do menu diz o que o app está fazendo. Quando o app abre, as lâmpadas que seguiam o vídeo voltam a seguir sozinhas.

### Como a luz acompanha o vídeo

- **Brilho imersivo** (padrão): o app aprende o nível médio de luz do que está passando, como o olho se acostuma com o escuro, e reage ao contraste em relação a ele. Um filme escuro deixa a sala numa luz baixa e confortável, e uma explosão ou relâmpago nele estoura na hora e se apaga devagar, mantendo a cor do clarão. Uma cena clara não prende a lâmpada em 100%.
- **Segue o brilho da tela**: o comportamento antigo, em que a lâmpada acompanha o brilho absoluto da imagem.
- **Fixo**: só a cor muda.

O quanto cada lâmpada acende no vídeo é o controle de brilho dela no menu.

A cor vem dos pixels coloridos da cena; as tarjas pretas são ignoradas. Cortes de cena trocam a cor na hora. Cenas quase sem cor viram uma luz branca quente ou fria, conforme o tom da imagem. Os matizes são corrigidos para LED, porque amarelo e laranja de LED RGB puxam para o verde.

**Reação**: *Rápida* (padrão) acompanha flashes e cortes na hora; *Suave* faz transições lentas para filmes calmos.

**Apagar em cenas escuras**: as lâmpadas apagam quando a imagem fica quase preta por 1,5 s (🌑) e reacendem quando clareia.

### Seguir o Spotify

Com **Seguir o Spotify** ligado, a lâmpada entra no clima da música que está tocando no app do Spotify no Mac:

- **Cores da capa**: a cada música, o app tira até 4 cores marcantes da capa do álbum. A cada compasso (4 batidas) a lâmpada passa para a próxima cor, com uma transição rápida. Com várias lâmpadas, cada uma fica numa cor da paleta. Capas sem cor (preto e branco) usam a luz escolhida no menu.
- **Brilho no grave**: a cada batida do bumbo ou do baixo, a luz acende na hora até o brilho escolhido no menu e cai depressa até uns 15% dele, o que deixa o ambiente "dançante". O grave é comparado com os últimos segundos da própria música, então a reação é a mesma num volume baixo ou alto.
- **Só o Spotify**: o som é lido só do Spotify (ScreenCaptureKit, sem microfone e sem driver), então funciona com fone de ouvido, e um vídeo ou uma notificação tocando junto não mexe nas lâmpadas.
- **Spotify pausado ou fechado**: a lâmpada volta para a luz escolhida nas abas *Cor* e *Luz branca*, e volta a seguir a música quando você der play.

O que está tocando é lido do app do Spotify por AppleScript, sem conta de desenvolvedor nem login, e o AmbiLuz nunca abre o Spotify sozinho. A primeira linha do menu mostra a música e o artista. Precisa do macOS 13 ou mais novo.

Seguir o vídeo e seguir o Spotify são exclusivos: ligar um desliga o outro naquela lâmpada. Dá para ter uma lâmpada no vídeo e outra no Spotify ao mesmo tempo.

### Presets: luzes em movimento (Linux)

A aba **Presets** tem cenas que se mexem sozinhas, sem vídeo nem música:

- **Quentes**: *Pôr do sol*, *Lareira* (treme como fogo), *Vela* e *Lava*.
- **Frios e natureza**: *Oceano* (vai e vem como ondas), *Aurora*, *Floresta* e *Tempestade* (azul-escuro com relâmpagos).
- **Coloridos**: *Arco-íris* (todas as cores, devagar), *Festa* (uma cor por segundo), *Neon* e *Algodão-doce*.

Clique para ligar e clique de novo para desligar: a lâmpada volta para a luz escolhida em *Cor* ou *Branco*. O controle de brilho é o máximo do preset. Cada lâmpada pode ter o seu. Com o mesmo preset em duas ou mais, elas andam sincronizadas: mesma cor, ao mesmo tempo, cada uma com o seu brilho.

*Tempestade* tem clarões. Evite se alguém em casa for sensível a luz piscando.

O computador manda as cores, então o movimento para quando o AmbiLuz fecha; ao abrir de novo, o preset volta. Para criar ou ajustar um, edite a lista em `ambiluz/presets.py`: a aba se monta sozinha.

## O menu: uma lâmpada de cada vez

No topo do menu fica um cartão por lâmpada, como nos apps de celular: o ícone na cor em que ela está agora, o nome, o cômodo (vem do app Smart Life) e o que ela está fazendo (▶ YouTube, Esperando vídeo, Âmbar · 60%, Desligada…). O botão ⏻ do cartão acende ou apaga só aquela lâmpada.

Clicando num cartão, os controles logo abaixo passam a valer para aquela lâmpada:

- **Seguir o vídeo**: a lâmpada entra ou sai da sincronização com o vídeo; as outras lâmpadas continuam como estão.
- **Seguir o Spotify**: a lâmpada fica nas cores da capa e pulsa com o grave (veja acima).
- **Cor** e **Luz branca**: duas abas logo no menu. Em *Cor*, uma roda de cores: clique ou arraste para escolher. Em *Luz branca*, os brancos de 2700 K a 6500 K, no modo branco de verdade da lâmpada. Escolher dá uma luz fixa para a lâmpada e a tira do vídeo; no Spotify, é a luz de quando a música está parada. O menu continua aberto, para dar para experimentar.
- **Brilho**: na luz fixa, o brilho dela; no Spotify, o brilho das batidas; seguindo o vídeo, o quanto essa lâmpada acende no vídeo (por exemplo, a do quarto mais fraca que a da sala).
- **Mais**: posição no vídeo, piscar para identificar, renomear e mudar o cômodo.

Embaixo ficam **Apagar todas** e **Ajustes** (reação e brilho no vídeo, fontes de vídeo, cenas escuras, busca de lâmpadas, conta Tuya e abrir ao iniciar o Mac). Apagar uma lâmpada, pelo ⏻ do cartão ou pelo Apagar todas, tira ela do vídeo e do Spotify.

O estado das lâmpadas é lido de novo cada vez que o menu abre, então uma mudança feita pelo Smart Life ou pelo Google Home aparece no cartão.

## Desenvolvimento

No Linux, crie o ambiente com `python3 -m venv --system-site-packages .venv`, instale `requirements-linux.txt` e rode `app_linux.py`.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-macos.txt
.venv/bin/python app.py                                    # roda sem instalar
.venv/bin/python -m ambiluz.cloud_qr CODIGO_DO_USUARIO     # busca as chaves com o QR code no terminal
.venv/bin/python -m ambiluz.cloud_key ACCESS_ID SECRET     # o mesmo, pelo método alternativo
.venv/bin/pip install pytest && .venv/bin/python -m pytest # testes (não usam lâmpada nem a sua configuração)
```

O código do motor de cor está em `ambiluz/engine.py`, a descoberta em `ambiluz/discovery.py`, o login por QR code em `ambiluz/cloud_qr.py`, o controle das lâmpadas em `ambiluz/bulb.py` (Tuya) e `ambiluz/wiz.py`, a luz fixa de cada lâmpada em `ambiluz/manual.py`, a captura do som em `ambiluz/audio.py`, a leitura do Spotify e das cores da capa em `ambiluz/spotify.py`, a reação à música em `ambiluz/music.py`, os presets em `ambiluz/presets.py` e os cartões, a roda de cores, os brancos e as chaves do menu do Mac em `ambiluz/menuviews.py`. O que depende do sistema fica em `ambiluz/platform/`; as regras do app sem interface, em `ambiluz/controller.py` (por enquanto só o Linux usa); e o painel do Linux, em `ambiluz/ui_qt/`.

## Limitações

- Netflix, Prime Video, Disney+ e outros serviços com DRM aparecem pretos na captura de tela do macOS no Safari e às vezes no Chrome. O app avisa (⚠️). No Firefox costuma funcionar.
- Janela minimizada ou em outra mesa (Space) não conta. Picture-in-picture também não.
- Num vídeo em janela que fica parado por muito tempo (um slide, um podcast com imagem fixa), o app não acha o player. Em tela cheia funciona sempre.
- Lâmpadas Wi-Fi aceitam poucos comandos por segundo. O app envia até 15 por segundo e suaviza a transição entre eles.
- No Linux, só o KDE Plasma em Wayland tem a lista de janelas de que o vídeo precisa.
- O suporte a WiZ ainda não foi testado com uma lâmpada de verdade.
