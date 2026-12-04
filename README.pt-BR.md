<div align="center">

# legendaai

**Legendas animadas palavra por palavra para Shorts, Reels e TikTok, geradas 100% no seu computador.**

Transcrição local com Whisper (timestamps por palavra), quebra de linha inteligente e karaokê ASS
estilizado, queimado no vídeo com ffmpeg. Funciona pela linha de comando ou como servidor MCP
para Claude Code, Codex e Cursor.

[![CI](https://github.com/tiagomaker/legendaai/actions/workflows/ci.yml/badge.svg)](https://github.com/tiagomaker/legendaai/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/tiagomaker/legendaai?sort=semver)](https://github.com/tiagomaker/legendaai/releases)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-green.svg)](LICENSE)

[English](README.md) · [Changelog](CHANGELOG.md) · [Como contribuir](CONTRIBUTING.md)

<img src="docs/demo.gif" width="300" alt="Demonstração: vídeo vertical com legendas em caixa alta, a palavra falada fica amarela">

</div>

```bash
legendaai caption video.mp4            # -> video.captioned.mp4
```

O GIF acima é uma execução real, sem edição, num clipe sintético em português (voz do edge-tts
sobre um gradiente do ffmpeg). Tudo (transcrição, layout e render) levou **5,8 s** numa
RTX 4070 Ti SUPER com o modelo `large-v3-turbo`. O script
[`scripts/make-demo.sh`](scripts/make-demo.sh) recria a demo do zero.

<p align="center">
  <img src="docs/before-after.png" width="540" alt="O mesmo quadro antes (esquerda) e depois (direita)">
</p>

## Por quê?

- **Offline:** usa [faster-whisper](https://github.com/SYSTRAN/faster-whisper) em CUDA ou CPU. Nada sai da sua máquina.
- **Sincronizado por palavra:** a palavra falada é destacada por cor, por preenchimento estilo karaokê, ou aparece uma de cada vez com efeito "pop".
- **Quebra de linha de editor:** as legendas quebram em pausas e fins de frase, com linhas equilibradas e limites configuráveis.
- **Transcrição separada do estilo:** você transcreve uma vez para um `words.json` editável e renderiza qualquer estilo em milissegundos.
- **Pronto para agentes:** `legendaai mcp` expõe tudo como ferramentas MCP.

## Instalação

Requisitos: **Python 3.10+** e **ffmpeg** com libass (o do gerenciador de pacotes serve; no
macOS use `brew install ffmpeg-full`, porque o `ffmpeg` padrão do Homebrew vem sem libass, e
ponha-o no `PATH` com `export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"`).

```bash
pipx install "git+https://github.com/tiagomaker/legendaai"
# com o servidor MCP
pipx install "legendaai[mcp] @ git+https://github.com/tiagomaker/legendaai"
```

**GPU:** com `--device auto` (o padrão), o legendaai usa CUDA com `large-v3-turbo` em float16
quando há placa disponível; sem placa, usa CPU com `small` em int8. Ele precisa de cuBLAS e
cuDNN 9 (`pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"`). Se a GPU falhar durante a
execução, ele avisa e continua na CPU. Veja os detalhes no [README em inglês](README.md#install).

## Uso

```bash
# queimar legendas no vídeo
legendaai caption clipe.mp4 -o clipe.final.mp4

# várias saídas de uma vez
legendaai caption clipe.mp4 -o final.mp4 -o final.srt -o final.vtt

# outro preset, idioma fixo e um ajuste pontual
legendaai caption aula.mov -p karaoke -l pt -s font_size=0.08

# corrigir nomes e jargões (os termos também guiam o Whisper) e censurar palavrões
legendaai caption podcast.m4a -o podcast.srt -g glossario.txt --censor

# fluxo em duas etapas: transcrever, corrigir à mão, renderizar
legendaai transcribe clipe.mp4 -o clipe.words.json
legendaai render clipe.words.json --video clipe.mp4 -o clipe.final.mp4 -p pop
```

O glossário pode ser um arquivo de texto com linhas `errado => certo`:

```text
pai tom => Python
legenda ai => legendaai
```

### Presets

| Nome | Formato | Destaque | Descrição |
| --- | --- | --- | --- |
| `shorts` | 9:16 | cor | Caixa alta, linhas curtas, palavra ativa em amarelo com "pop" (padrão) |
| `karaoke` | 9:16 | preenchimento | Duas linhas; as palavras se preenchem de cor conforme são faladas |
| `pop` | 9:16 | palavra | Uma palavra gigante por vez, no centro da tela |
| `minimal` | 9:16 | nenhum | Frases limpas sobre uma caixa translúcida, sem animação |
| `youtube` | 16:9 | cor | Paisagem, duas linhas equilibradas, destaque sutil |

Os presets são arquivos TOML pequenos, com tamanhos proporcionais à altura do vídeo. Você pode
copiar um [preset pronto](src/legendaai/data/presets), editar e usar com `-p meu.toml`.

## Servidor MCP

```bash
claude mcp add legendaai -- legendaai mcp
```

No Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.legendaai]
command = "legendaai"
args = ["mcp"]
```

Ferramentas disponíveis: `caption`, `transcribe`, `render` e `list_presets`. Depois é só pedir:
*"coloca legenda estilo shorts em ~/Vídeos/clipe.mp4 e me dá um .srt também"*.

## Licença

[MIT](LICENSE) © Tiago Centa
