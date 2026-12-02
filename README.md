---
title: Noctis
emoji: 🌙
colorFrom: slate
colorTo: yellow
sdk: docker
app_port: 8765
---

# Noctis — Baixador de Vídeos (Modo Noturno)

Aplicação local para baixar vídeos públicos de redes sociais (**Instagram, TikTok, Facebook**, YouTube, X/Twitter e mais) **sem precisar fazer login**, escolhendo a qualidade e a pasta de destino, com cores planejadas para máximo conforto visual à noite.

## Recursos

- **Sem login**: baixa vídeos públicos diretamente no seu computador usando `yt-dlp` + `ffmpeg`.
- **Seleção de qualidade**: `360p`, `480p`, `720p HD`, `1080p Full HD`, `1440p (2K)`, `4K (2160p)`, `Melhor disponível` e `Apenas áudio (MP3)`.
- **Pré-análise opcional**: clique em **Analisar** para ver miniatura, duração e quais resoluções estão disponíveis antes de baixar (ou clique direto em **Baixar vídeo**).
- **Escolha da pasta de destino**: botão **Escolher pasta...** abre o seletor nativo de diretórios do Linux e lembra sua última escolha.
- **Conforto noturno para os olhos**:
  - **Modo Ardósia**: fundo escuro suave sem contraste agressivo (sem preto puro `#000` nem branco puro `#FFF`).
  - **Modo Âmbar**: paleta quente de baixa luz azul, ideal para uso em ambientes escuros à noite.
- **Atualização do motor com 1 clique**: atualize o `yt-dlp` direto pela interface sempre que alguma rede social mudar seu formato.

## Como usar

No terminal:

```bash
cd /home/leonardo/.gemini/antigravity/scratch/social-video-downloader
./start.sh
```

O servidor local será iniciado (por padrão em `http://127.0.0.1:8765`) e abrirá automaticamente no navegador.

> **Observação sobre vídeos privados**: apenas vídeos públicos podem ser baixados sem fazer login. Conteúdos de contas privadas ou restritos a seguidores exigem autenticação na plataforma de origem.
