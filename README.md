# AmbiLuz

Um app de barra de menus para Mac que deixa a lâmpada RGB (Elgin Smart / Tuya) da cor do que está passando na tela.

## Instalação

1. `./install.sh` instala as dependências e cria o `AmbiLuz.app`.
2. Dê dois cliques em `setup_bulb.command`. O assistente procura a lâmpada no Wi-Fi, busca a chave local na nuvem Tuya e testa as cores.
3. Abra o `AmbiLuz.app`. O 💡 aparece na barra de menus.

Na primeira vez, o macOS pede permissão de **Gravação de Tela** (Ajustes do Sistema → Privacidade e Segurança → Gravação de Tela). Libere o AmbiLuz e reabra o app.

## Como conseguir a chave local

A lâmpada só aceita comandos pela rede local com a `local_key`, que fica na nuvem da Tuya.

1. Passe a lâmpada do app Elgin Smart para o app **Smart Life**. Ela continua funcionando com o Google Home; é só vincular o Smart Life no Google Home.
2. Em https://platform.tuya.com, vá em **Cloud → Development → Create Cloud Project** e escolha Industry *Smart Home*, Development Method *Smart Home* e Data Center **Western America**.
3. Dentro do projeto, abra **Devices → Link App Account → Add App Account** e escaneie o QR code pelo Smart Life (aba **Eu**, ícone de scan).
4. Na aba **Overview**, copie o **Access ID** e o **Access Secret** e cole no assistente. Pela linha de comando também funciona:
   `.venv/bin/python -m ambiluz.cloud_key ACCESS_ID ACCESS_SECRET`

A chave muda toda vez que a lâmpada é pareada de novo. Se parar de conectar depois de um novo pareamento, rode o assistente outra vez.

## Uso

Clique no 💡 na barra de menus e escolha **Ligar**. O app fica esperando (💤) e só mexe na lâmpada quando:

- a janela do **Stremio** está na tela, ou
- um vídeo do **YouTube no Firefox** está em **tela cheia** (tecla F).

Fora disso, a lâmpada volta à luz que tinha antes.

O brilho acompanha a cena: noite fica em torno de 7%, um interior em uns 30% e cenas de sol chegam a 100%.

No menu:
- **Reação**: *Rápida* (padrão) pisca junto com explosões e flashes; *Suave* faz transições lentas para filmes calmos.
- **Apagar em cenas escuras**: a lâmpada apaga quando a imagem fica quase preta por 1,5 s (🌑 no ícone) e reacende quando clareia.

## Limitações

- Janela do Stremio minimizada ou em outra mesa (Space) não conta.
- Lâmpadas Wi-Fi aceitam poucos comandos por segundo. O app envia até 8 por segundo e suaviza a transição entre eles.
