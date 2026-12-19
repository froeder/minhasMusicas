# minhasMusicas

Servidor de música do TS-150 com [Navidrome](https://www.navidrome.org/). Lê as músicas de `/mnt/hd/musicas` (só leitura) e fica em `http://servidor.tailc4c14a.ts.net:4533`.

## Deploy no Coolify

1. **+ New → Public Repository** → `https://github.com/froeder/minhasMusicas`, branch `main`.
2. Build Pack: **Docker Compose** (arquivo `docker-compose.yml`).
3. Nome do app: **minhasMusicas** (é por esse nome que o painelCasa acha o app).
4. Deploy e abrir `http://servidor.tailc4c14a.ts.net:4533`. No primeiro acesso você cria o usuário admin.
5. A primeira varredura da biblioteca começa sozinha. Depois disso ela roda a cada 6 horas (ou pelo botão de varredura na interface).

Se as músicas estiverem em outra pasta, troque `/mnt/hd/musicas` no `docker-compose.yml`.

## Celular

O Finamp é só para Jellyfin. Com o Navidrome, use um app compatível com Subsonic:

- **Symfonium** (Android, pago, o mais completo)
- **Tempo** (Android, grátis, open source)
- **Substreamer** (Android e iOS, grátis)

Servidor: `http://servidor.tailc4c14a.ts.net:4533`, com o usuário e a senha do Navidrome. O Tailscale precisa estar ligado no celular.

## Memória

O container tem teto de 256 MB (`mem_limit`). No uso normal o Navidrome fica em uns 50 a 100 MB. A primeira varredura de uma biblioteca grande pode chegar perto do teto. Se ele for reiniciado por falta de memória durante a varredura, suba para `384m`.
