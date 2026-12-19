# minhasMusicas

Servidor de música do TS-150 com [Navidrome](https://www.navidrome.org/) e interface web própria para buscar e baixar músicas.

- **Navidrome (player):** `http://seu-servidor:4533` (lê `/mnt/hd/musicas` em modo só leitura)
- **Downloader (busca e download):** `http://seu-servidor:4534` (baixa em **Opus** com capa e metadados direto para `/mnt/hd/musicas/<Artista>/<Música>.opus`)

## Deploy no Coolify

1. **+ New → Public Repository** → `https://github.com/froeder/minhasMusicas`, branch `main`.
2. Build Pack: **Docker Compose** (arquivo `docker-compose.yml`).
3. Nome do app: **minhasMusicas** (é por esse nome que o painelCasa acha o app).
4. Deploy e abrir `http://seu-servidor:4533`. No primeiro acesso você cria o usuário admin.
5. A primeira varredura da biblioteca começa sozinha. Depois disso ela roda a cada 6 horas (ou pelo botão de varredura na interface).

Se as músicas estiverem em outra pasta, troque `/mnt/hd/musicas` nos dois serviços do `docker-compose.yml`.

## Baixar músicas

Abra `http://seu-servidor:4534` no navegador (PC ou celular com Tailscale):

- Digite o nome da música/artista ou cole um link do YouTube / YouTube Music.
- Clique em **Baixar** (ou em **Editar** para ajustar Artista, Título e Álbum antes de salvar).
- O arquivo é convertido para `.opus` com capa embutida e salvo em `/mnt/hd/musicas/<Artista>/<Música>.opus`.

### Varredura automática no Navidrome (opcional)

Se quiser que o Navidrome atualize a biblioteca assim que um download terminar (sem esperar as 6 horas ou clicar em varrer), defina no Coolify as variáveis de ambiente:

- `NAVIDROME_USER`: seu usuário do Navidrome
- `NAVIDROME_PASS`: sua senha do Navidrome

## Celular

O Finamp é só para Jellyfin. Com o Navidrome, use um app compatível com Subsonic:

- **Symfonium** (Android, pago, o mais completo)
- **Tempo** (Android, grátis, open source)
- **Substreamer** (Android e iOS, grátis)

Servidor: `http://seu-servidor:4533`, com o usuário e a senha do Navidrome. O Tailscale precisa estar ligado no celular.

## Memória

- **Navidrome:** teto de `256m` (`mem_limit`). No uso normal fica em 50 a 100 MB. Se reiniciar durante a primeira varredura de uma biblioteca grande, suba para `384m`.
- **Downloader:** teto de `384m` (`mem_limit`), com limite de 2 downloads simultâneos para não sobrecarregar o servidor durante a conversão com `ffmpeg`.
