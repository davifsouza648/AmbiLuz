# AmbiLuz

Um app de barra de menus para Mac que deixa a lâmpada RGB (Elgin Smart / Tuya) da cor do que está passando na tela.

## Instalação

1. Rode `./install.sh`. Ele cria o `/Applications/AmbiLuz.app` já com o código e as dependências dentro, então a pasta do projeto pode ser apagada depois.
2. Se a lâmpada ainda não estiver configurada, o assistente abre sozinho no Terminal. Ele procura a lâmpada no Wi-Fi, busca a chave local na nuvem Tuya e testa as cores. Ele também fica no menu, em **Configurar lâmpada…**.
3. O 💡 aparece na barra de menus.

Na primeira vez, o macOS pede permissão de **Gravação de Tela** (Ajustes do Sistema → Privacidade e Segurança → Gravação de Tela). Libere o AmbiLuz e reabra o app.

O app precisa do Python 3.9+ que estava instalado quando o `install.sh` rodou (python.org ou Homebrew). Se você trocar ou remover esse Python, rode o `install.sh` de novo.

### Onde ficam as coisas

| O quê | Onde |
|---|---|
| App | `/Applications/AmbiLuz.app` |
| Configuração e chaves | `~/Library/Application Support/AmbiLuz/` |
| Log | `~/Library/Logs/AmbiLuz.log` |
| Abrir ao iniciar o Mac | `~/Library/LaunchAgents/local.ambiluz.app.plist` |

As chaves nunca vão para o git (estão no `.gitignore`).

Para desinstalar, rode `./uninstall.sh`, ou `./uninstall.sh --tudo` para apagar também a configuração. Sem a pasta do projeto, basta apagar os itens da tabela.

## Como conseguir a chave local

A lâmpada só aceita comandos pela rede local com a `local_key`, que fica na nuvem da Tuya.

1. Passe a lâmpada do app Elgin Smart para o app **Smart Life**. Ela continua funcionando com o Google Home; é só vincular o Smart Life no Google Home.
2. Em https://platform.tuya.com, vá em **Cloud → Development → Create Cloud Project** e escolha Industry *Smart Home*, Development Method *Smart Home* e Data Center **Western America**.
3. Dentro do projeto, abra **Devices → Link App Account → Add App Account** e escaneie o QR code pelo Smart Life (aba **Eu**, ícone de scan).
4. Na aba **Overview**, copie o **Access ID** e o **Access Secret** e cole no assistente.

A chave muda toda vez que a lâmpada é pareada de novo. Se parar de conectar depois de um novo pareamento, use **Configurar lâmpada…** outra vez.

## Uso

Clique no 💡 na barra de menus e escolha **Ligar**. O app fica esperando (💤) e só mexe na lâmpada quando:

- a janela do **Stremio** está na tela, ou
- um vídeo do **YouTube no Firefox** está em **tela cheia** (tecla F).

Fora disso, a lâmpada volta à luz que tinha antes. A primeira linha do menu diz o que o app está fazendo.

O brilho acompanha a cena: noite fica em torno de 7%, um interior em uns 30% e cenas de sol chegam a 100%.

No menu:
- **Reação**: *Rápida* (padrão) pisca junto com explosões e flashes; *Suave* faz transições lentas para filmes calmos.
- **Apagar em cenas escuras**: a lâmpada apaga quando a imagem fica quase preta por 1,5 s (🌑 no ícone) e reacende quando clareia.
- **Abrir e ligar ao iniciar o Mac**: o AmbiLuz abre sozinho no login, já ligado, esperando o vídeo.
- **Configurar lâmpada…**: abre o assistente de configuração.

Se o roteador der outro IP para a lâmpada, o app procura por ela na rede sozinho e guarda o IP novo.

## Desenvolvimento

Para rodar direto do código, sem instalar:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py          # app
.venv/bin/python setup_bulb.py   # assistente
```

## Limitações

- Janela do Stremio minimizada ou em outra mesa (Space) não conta.
- Lâmpadas Wi-Fi aceitam poucos comandos por segundo. O app envia até 8 por segundo e suaviza a transição entre eles.
- Só controla uma lâmpada por vez.
