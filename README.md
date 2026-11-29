# AmbiLuz

Um app de barra de menus para Mac que deixa as lâmpadas RGB da casa da cor do que está passando na tela, como um Ambilight.

Funciona com lâmpadas **Tuya** (Elgin Smart, Smart Life, Positivo, Nova Digital e outras marcas que usam o app Smart Life) e **WiZ**. O app procura as lâmpadas na rede sozinho.

## Instalação

```bash
./install.sh
```

O script gera um `AmbiLuz.app` autônomo (com o próprio Python dentro) e instala em `/Applications`. Depois disso a pasta do projeto pode ser apagada. Para gerar o app é preciso ter Python 3.9+ (python.org ou Homebrew); para usar, não.

Na primeira vez, o macOS pede duas permissões. Libere as duas e reabra o app se necessário:

- **Gravação de Tela**, para ler as cores do vídeo.
- **Rede Local**, para achar e controlar as lâmpadas.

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

## Lâmpadas

Cada lâmpada encontrada vira um cartão no menu (veja abaixo). Para cada uma dá para:

- escolher se ela segue o vídeo ou tem uma luz fixa;
- escolher a **posição**: tela inteira (cor principal), tela inteira (segunda cor da cena), lado esquerdo, lado direito, parte de cima ou parte de baixo;
- **piscar** para descobrir qual é qual.

Com duas lâmpadas, uma de cada lado da TV ou do monitor, use *Lado esquerdo* e *Lado direito*. Se as duas estiverem juntas atrás da tela, use *cor principal* e *segunda cor*: a cena aparece com as suas duas cores mais fortes.

Lâmpadas que não respondem (desligadas no interruptor) são procuradas de novo a cada 30 s enquanto o AmbiLuz está ligado. Se o roteador der outro IP para uma lâmpada, o app a encontra de novo pela rede.

### Lâmpadas WiZ

São encontradas sozinhas, sem conta nem chave.

### Lâmpadas Tuya: a chave local

Lâmpadas Tuya só aceitam comandos pela rede com uma `local_key`, que fica na nuvem da Tuya. Em **Ajustes → Conta Tuya…** o app pede o Access ID e o Access Secret, busca as chaves de todas as lâmpadas da conta e procura cada uma na rede. Para conseguir esses dados:

1. Coloque as lâmpadas no app **Smart Life**. No caso da Elgin, passe do app Elgin Smart para o Smart Life. Elas continuam funcionando com o Google Home; é só vincular o Smart Life lá.
2. Em https://platform.tuya.com, vá em **Cloud → Development → Create Cloud Project** e escolha Industry *Smart Home*, Development Method *Smart Home* e Data Center **Western America**.
3. Dentro do projeto, abra **Devices → Link App Account → Add App Account** e escaneie o QR code pelo Smart Life (aba **Eu**, ícone de scan).
4. Na aba **Overview**, copie o **Access ID** e o **Access Secret**.

As chaves só mudam quando a lâmpada é pareada de novo. Nesse caso, use **Conta Tuya…** ou **Procurar lâmpadas na rede** outra vez.

## Uso

Clique no 💡, escolha uma lâmpada e ligue **Seguir o vídeo** (ou use **Sincronizar com o vídeo** para todas). O app fica esperando (💤) e só mexe nas lâmpadas quando aparece um vídeo de uma das **Fontes de vídeo**:

- **Stremio**: qualquer janela do Stremio na tela.
- **Players de vídeo**: VLC, IINA, QuickTime, Infuse, Plex, Kodi, mpv…
- **Sites de vídeo no navegador**: YouTube, Netflix, Prime Video, Disney+, Max, Globoplay, Twitch… em Firefox, Chrome, Safari, Arc, Brave, Edge e outros, em tela cheia ou numa janela de qualquer tamanho. Na janela, a aba precisa ser a página de um vídeo (o título é do tipo "Nome do vídeo - YouTube"; a página inicial não conta), e o app acha o player pela parte da janela que se mexe e usa só ela, sem as miniaturas e os comentários em volta. Com o vídeo pausado por 20 s, as lâmpadas voltam à luz normal.
- **Qualquer app em tela cheia**: jogos e o resto. Fica desligado por padrão.

Fora disso, cada lâmpada volta à luz que tinha antes. A primeira linha do menu diz o que o app está fazendo.

### Como a luz acompanha o vídeo

- **Brilho imersivo** (padrão): o app aprende o nível médio de luz do que está passando, como o olho se acostuma com o escuro, e reage ao contraste em relação a ele. Um filme escuro deixa a sala numa luz baixa e confortável, e uma explosão ou relâmpago nele estoura na hora e se apaga devagar, mantendo a cor do clarão. Uma cena clara não prende a lâmpada em 100%.
- **Segue o brilho da tela**: o comportamento antigo, em que a lâmpada acompanha o brilho absoluto da imagem.
- **Fixo**: só a cor muda.
- **Intensidade máxima**: limita o brilho (100% a 25%).

A cor vem dos pixels coloridos da cena; as tarjas pretas são ignoradas. Cortes de cena trocam a cor na hora. Cenas quase sem cor viram uma luz branca quente ou fria, conforme o tom da imagem. Os matizes são corrigidos para LED, porque amarelo e laranja de LED RGB puxam para o verde.

**Reação**: *Rápida* (padrão) acompanha flashes e cortes na hora; *Suave* faz transições lentas para filmes calmos.

**Apagar em cenas escuras**: as lâmpadas apagam quando a imagem fica quase preta por 1,5 s (🌑) e reacendem quando clareia.

## O menu: uma lâmpada de cada vez

No topo do menu fica um cartão por lâmpada, como nos apps de celular: o ícone na cor em que ela está agora, o nome, o cômodo (vem do app Smart Life) e o que ela está fazendo (▶ YouTube, Esperando vídeo, Âmbar · 60%, Desligada…). O botão ⏻ do cartão acende ou apaga só aquela lâmpada.

Clicando num cartão, os controles logo abaixo passam a valer para aquela lâmpada:

- **Seguir o vídeo**: a lâmpada entra ou sai da sincronização. Ligar numa lâmpada liga a sincronização se ela estiver desligada; as outras lâmpadas continuam como estão.
- **Cores** e **brancos** (de 2700 K a 6500 K, no modo branco de verdade da lâmpada): clicar dá uma luz fixa para a lâmpada e a tira do vídeo. O menu continua aberto, para dar para experimentar.
- **Brilho**: na luz fixa, o brilho dela; seguindo o vídeo, o quanto essa lâmpada acende no vídeo (por exemplo, a do quarto mais fraca que a da sala).
- **Outra cor…**: a roda de cores do macOS.
- **Mais**: posição no vídeo, piscar para identificar, renomear e mudar o cômodo.

Embaixo ficam **Sincronizar com o vídeo** (liga ou pausa a sincronização para todas as lâmpadas que seguem o vídeo), **Apagar todas** e **Ajustes** (reação, brilho no vídeo, fontes de vídeo, cenas escuras, busca de lâmpadas, conta Tuya e abrir ao iniciar o Mac).

O estado das lâmpadas é lido de novo cada vez que o menu abre, então uma mudança feita pelo Smart Life ou pelo Google Home aparece no cartão.

## Desenvolvimento

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py                                    # roda sem instalar
.venv/bin/python -m ambiluz.cloud_key ACCESS_ID SECRET     # busca chaves pela linha de comando
```

O código do motor de cor está em `ambiluz/engine.py`, a descoberta em `ambiluz/discovery.py` o controle das lâmpadas em `ambiluz/bulb.py` (Tuya) e `ambiluz/wiz.py`, a luz fixa de cada lâmpada em `ambiluz/manual.py` e os cartões, as bolinhas e as chaves do menu em `ambiluz/menuviews.py`.

## Limitações

- Netflix, Prime Video, Disney+ e outros serviços com DRM aparecem pretos na captura de tela do macOS no Safari e às vezes no Chrome. O app avisa (⚠️). No Firefox costuma funcionar.
- Janela minimizada ou em outra mesa (Space) não conta. Picture-in-picture também não.
- Num vídeo em janela que fica parado por muito tempo (um slide, um podcast com imagem fixa), o app não acha o player. Em tela cheia funciona sempre.
- Lâmpadas Wi-Fi aceitam poucos comandos por segundo. O app envia até 15 por segundo e suaviza a transição entre eles.
- O suporte a WiZ ainda não foi testado com uma lâmpada de verdade.
