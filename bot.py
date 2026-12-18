# -*- coding: utf-8 -*-
"""
Raimundinho Discord Sound — bot de áudio/música para Discord.

- Transmite até 2 dispositivos de entrada do PC (microfone, VB-Cable A/B, etc.)
  misturados na call.
- Funciona também como bot de música (YouTube, Spotify e links em geral),
  tocando por cima dos dispositivos.
- Prefixo e nomes de todos os comandos são configuráveis (config.json ou pelo
  próprio Discord).
"""

from __future__ import annotations

import asyncio
import collections
import html
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

import aiohttp
import discord
import numpy as np
import sounddevice as sd
import yt_dlp
from discord.ext import commands
import comum
from comum import COMANDOS_PADRAO, listar_entradas, resolver_dispositivo, PRIORIDADE_API

# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------

comum.carregar_env_no_processo()
comum.preparar_path()

TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
FFMPEG = comum.caminho_ffmpeg() or "ffmpeg"
SPOTIFY_ID = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
SPOTIFY_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()

log = logging.getLogger("bot-audio")

CONFIG = comum.carregar_config()
_mtime_conhecido = comum.mtime_config()


def salvar_config() -> None:
    global _mtime_conhecido
    comum.salvar_config(CONFIG)
    _mtime_conhecido = comum.mtime_config()


def recarregar_config_se_mudou() -> bool:
    """Se o painel (ou alguém) mudou o config.json, aplica as mudanças. Devolve True se mudou."""
    global _mtime_conhecido
    m = comum.mtime_config()
    if m == _mtime_conhecido:
        return False
    _mtime_conhecido = m
    antigo = {s: CONFIG.get(f"dispositivo_{s}") for s in ("1", "2")}
    CONFIG.clear()
    CONFIG.update(comum.carregar_config())
    for aviso in aplicar_nomes_comandos():
        log.warning(aviso)
    for s in ("1", "2"):
        if CONFIG.get(f"dispositivo_{s}") != antigo[s]:
            log.info("Slot %s mudou para %s", s, (CONFIG.get(f"dispositivo_{s}") or {}).get("nome", "nenhum"))
            for p in PLAYERS.values():
                if p.vc:
                    erro = p.abrir_dispositivo(s)
                    if erro:
                        log.warning(erro)
    log.info("Configuração recarregada.")
    return True


# ---------------------------------------------------------------------------
# Áudio: captura de dispositivos
# ---------------------------------------------------------------------------

TAXA = 48000                    # Discord usa 48 kHz estéreo, 16 bits
AMOSTRAS_QUADRO = 960           # 20 ms
BYTES_QUADRO = AMOSTRAS_QUADRO * 2 * 2
MAX_BUFFER = int(TAXA * 0.20)   # no máximo 200 ms acumulados (evita atraso crescente)
PRE_BUFFER = int(TAXA * 0.04)   # espera 40 ms antes de (re)começar a tocar

class Reamostrador:
    """Converte a taxa do dispositivo para 48 kHz (interpolação linear contínua)."""

    def __init__(self, taxa_entrada: float):
        self.passo = float(taxa_entrada) / TAXA
        self.pos = 0.0
        self.ultimo: np.ndarray | None = None

    def processar(self, x: np.ndarray) -> np.ndarray:
        if abs(self.passo - 1.0) < 1e-9:
            return x
        if self.ultimo is not None:
            x = np.vstack([self.ultimo, x])
        n = len(x)
        if n < 2:
            self.ultimo = x[-1:]
            return np.zeros((0, 2), np.float32)
        idx = np.arange(self.pos, n - 1, self.passo)
        i0 = idx.astype(np.int64)
        frac = (idx - i0)[:, None].astype(np.float32)
        y = x[i0] * (1.0 - frac) + x[i0 + 1] * frac
        proxima = (idx[-1] + self.passo) if len(idx) else self.pos
        self.pos = proxima - (n - 1)
        self.ultimo = x[-1:]
        return y.astype(np.float32)


class BufferAudio:
    """Fila de áudio 48 kHz estéreo com limite de atraso (base das capturas)."""

    def __init__(self, info: dict):
        self.info = info
        self.buffer: collections.deque[np.ndarray] = collections.deque()
        self.disponivel = 0
        self.esperando = True
        self.lock = threading.Lock()

    def empurrar(self, dados: np.ndarray):
        if not len(dados):
            return
        with self.lock:
            self.buffer.append(dados)
            self.disponivel += len(dados)
            while self.disponivel > MAX_BUFFER and self.buffer:
                velho = self.buffer.popleft()
                self.disponivel -= len(velho)

    def ler(self, n: int) -> np.ndarray:
        saida = np.zeros((n, 2), np.float32)
        with self.lock:
            if self.esperando:
                if self.disponivel < PRE_BUFFER:
                    return saida
                self.esperando = False
            preenchido = 0
            while preenchido < n and self.buffer:
                bloco = self.buffer[0]
                falta = n - preenchido
                if len(bloco) <= falta:
                    saida[preenchido:preenchido + len(bloco)] = bloco
                    preenchido += len(bloco)
                    self.buffer.popleft()
                else:
                    saida[preenchido:] = bloco[:falta]
                    self.buffer[0] = bloco[falta:]
                    preenchido = n
            self.disponivel -= preenchido
            if preenchido < n:
                self.esperando = True
        return saida

    def fechar(self):
        pass


class CapturaDispositivo(BufferAudio):
    def __init__(self, info: dict):
        super().__init__(info)
        self.canais = min(2, int(info["canais"]))
        self.reamostrador = Reamostrador(info["taxa"])
        self.stream = sd.InputStream(device=info["indice"], samplerate=info["taxa"],
                                     channels=self.canais, dtype="float32",
                                     latency="low", callback=self._callback)
        self.stream.start()

    def _callback(self, indata, frames, tempo, status):  # thread do PortAudio
        dados = indata.copy()
        if dados.shape[1] == 1:
            dados = np.repeat(dados, 2, axis=1)
        self.empurrar(self.reamostrador.processar(dados))

    def fechar(self):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:  # noqa: BLE001
            pass


class CapturaDeProgramaBot(BufferAudio):
    """Som de um programa (ex.: navegador) capturado direto do Windows, sem cabo virtual."""

    def __init__(self, exe: str, nome: str):
        super().__init__({"nome": f"{nome} (programa {exe})"})
        self.captura = comum.CapturaPrograma(exe, self.empurrar)

    def fechar(self):
        self.captura.fechar()


# ---------------------------------------------------------------------------
# Áudio: música (FFmpeg lido numa thread própria para nunca travar o mixer)
# ---------------------------------------------------------------------------

class MusicaBufferizada:
    def __init__(self, fonte: discord.FFmpegPCMAudio, extras: list | None = None):
        self.fonte = fonte
        self.extras = extras or []      # processos que morrem junto (o yt-dlp que baixa a música)
        self.inicio = time.monotonic()
        self.fila: queue.Queue[bytes] = queue.Queue(maxsize=150)  # ~3 s
        self.terminou = threading.Event()
        self._parar = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        try:
            while not self._parar.is_set():
                dados = self.fonte.read()
                if not dados:
                    break
                if len(dados) < BYTES_QUADRO:
                    dados = dados.ljust(BYTES_QUADRO, b"\0")
                while not self._parar.is_set():
                    try:
                        self.fila.put(dados, timeout=0.2)
                        break
                    except queue.Full:
                        continue
        except Exception as e:  # noqa: BLE001
            log.warning("Erro lendo música: %s", e)
        finally:
            self.terminou.set()

    def ler(self) -> bytes | None:
        """bytes = quadro; None = ainda carregando; b'' = acabou."""
        try:
            return self.fila.get_nowait()
        except queue.Empty:
            return b"" if self.terminou.is_set() else None

    def fechar(self):
        self._parar.set()
        try:
            self.fonte.cleanup()
        except Exception:  # noqa: BLE001
            pass
        for proc in self.extras:
            try:
                if proc.poll() is None:
                    proc.kill()
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# Mixer: junta slot 1 + slot 2 + música num único fluxo para o Discord
# ---------------------------------------------------------------------------

class Mixer(discord.AudioSource):
    def __init__(self):
        self.lock = threading.Lock()
        self.capturas: dict[str, CapturaDispositivo | None] = {"1": None, "2": None}
        self.musica: MusicaBufferizada | None = None
        self.pausado = False
        self.mudos: set[str] = set()
        self.ao_terminar_musica = None  # chamado (na thread de áudio) quando a música acaba

    @staticmethod
    def volume(slot: str) -> float:
        return CONFIG["volumes"].get(slot, 100) / 100.0

    def is_opus(self) -> bool:
        return False

    def definir_captura(self, slot: str, captura: CapturaDispositivo | None):
        with self.lock:
            antiga = self.capturas.get(slot)
            self.capturas[slot] = captura
        if antiga:
            antiga.fechar()

    def definir_musica(self, musica: MusicaBufferizada | None):
        with self.lock:
            antiga = self.musica
            self.musica = musica
            self.pausado = False
        if antiga:
            antiga.fechar()

    def fechar_tudo(self):
        for slot in ("1", "2"):
            self.definir_captura(slot, None)
        self.definir_musica(None)

    def read(self) -> bytes:
        mix = np.zeros((AMOSTRAS_QUADRO, 2), np.float32)
        with self.lock:
            capturas = [(s, c) for s, c in self.capturas.items() if c is not None]
            musica, pausado = self.musica, self.pausado
        for slot, cap in capturas:
            bloco = cap.ler(AMOSTRAS_QUADRO)  # sempre consome, para não acumular atraso
            if slot not in self.mudos:
                mix += bloco * self.volume(slot)
        if musica is not None and not pausado:
            dados = musica.ler()
            if dados == b"":
                with self.lock:
                    era_atual = self.musica is musica
                    if era_atual:
                        self.musica = None
                musica.fechar()
                if era_atual and self.ao_terminar_musica:
                    self.ao_terminar_musica()
            elif dados is not None and "musica" not in self.mudos:
                pcm = np.frombuffer(dados, dtype=np.int16).reshape(-1, 2).astype(np.float32)
                mix += pcm * (self.volume("musica") / 32768.0)
        np.clip(mix, -1.0, 1.0, out=mix)
        return (mix * 32767.0).astype(np.int16).tobytes()

    def cleanup(self):
        pass  # o próprio bot decide quando fechar dispositivos/música


# ---------------------------------------------------------------------------
# Música: busca no YouTube / Spotify
# ---------------------------------------------------------------------------

YTDL_OPCOES = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "no_warnings": True,
    "default_search": "ytsearch",
    "source_address": "0.0.0.0",
}
FFMPEG_OPCOES = "-vn"
FORMATO_AUDIO = "bestaudio[ext=webm]/bestaudio/best"
SEM_JANELA = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


def opcoes_ytdl(**extra) -> dict:
    """Opções do yt-dlp com o login do YouTube configurado no painel."""
    return {**YTDL_OPCOES, **comum.opcoes_login_youtube(CONFIG), **extra}


def abrir_audio(url: str) -> tuple[discord.FFmpegPCMAudio, subprocess.Popen, collections.deque]:
    """O próprio yt-dlp baixa o áudio (lida melhor com os bloqueios do YouTube que o FFmpeg)
    e entrega pelo cano para o FFmpeg, que converte para o Discord."""
    cmd = [sys.executable, "-m", "yt_dlp", "-f", FORMATO_AUDIO, "-o", "-", "--quiet", "--no-warnings",
           "--no-playlist", "--no-part", "--force-ipv4", *comum.args_login_youtube(CONFIG), "--", url]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            creationflags=SEM_JANELA)
    erros: collections.deque = collections.deque(maxlen=6)

    def ler_erros():
        for linha in proc.stderr:
            texto = linha.decode("utf-8", "replace").strip()
            if texto:
                erros.append(texto)
                log.warning("yt-dlp: %s", texto)

    threading.Thread(target=ler_erros, daemon=True).start()
    fonte = discord.FFmpegPCMAudio(proc.stdout, pipe=True, executable=FFMPEG, options=FFMPEG_OPCOES)
    return fonte, proc, erros
MAX_FAIXAS_LOTE = 100
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
RE_SPOTIFY = re.compile(r"open\.spotify\.com/(?:intl-[\w-]+/)?(track|album|playlist)/([A-Za-z0-9]+)")
RE_URL = re.compile(r"^https?://", re.I)


def extrair_info(consulta: str) -> dict:
    # Na busca, só pega título/duração/link (1 pedido ao YouTube); o áudio é aberto na hora de tocar.
    extra = {"extract_flat": "in_playlist"} if consulta.startswith("ytsearch") else {}
    with yt_dlp.YoutubeDL(opcoes_ytdl(**extra)) as ydl:
        info = ydl.extract_info(consulta, download=False)
    if info and "entries" in info:
        entradas = [e for e in info["entries"] if e]
        if not entradas:
            raise ValueError("nada encontrado")
        info = entradas[0]
    if not info or not (info.get("webpage_url") or info.get("url")):
        raise ValueError("não achei um áudio tocável")
    return info


def extrair_playlist(url: str) -> list[dict]:
    opcoes = opcoes_ytdl(noplaylist=False, extract_flat="in_playlist")
    with yt_dlp.YoutubeDL(opcoes) as ydl:
        info = ydl.extract_info(url, download=False)
    return [e for e in (info.get("entries") or []) if e][:MAX_FAIXAS_LOTE]


def fmt_duracao(seg) -> str:
    if not seg:
        return "?"
    seg = int(seg)
    h, r = divmod(seg, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


@dataclass
class Faixa:
    titulo: str
    consulta: str
    pedido_por: str
    duracao: int | None = None
    pagina: str | None = None
    stream: str | None = None
    obtido_em: float = field(default=0.0)
    manter_titulo: bool = False

    def preencher(self, info: dict):
        self.obtido_em = time.time()
        self.pagina = info.get("webpage_url") or info.get("url") or self.pagina
        self.duracao = info.get("duration") or self.duracao
        if not self.manter_titulo:
            self.titulo = info.get("title") or self.titulo

    async def obter_pagina(self) -> str:
        if self.pagina and not self.pagina.startswith("ytsearch"):
            return self.pagina
        info = await asyncio.to_thread(extrair_info, self.consulta)
        self.preencher(info)
        return self.pagina


# --- Spotify (o áudio vem do YouTube; o Spotify só informa nome/artista) ---

_spotify_cliente = None


def _spotify():
    global _spotify_cliente
    if _spotify_cliente is None and SPOTIFY_ID and SPOTIFY_SECRET:
        import spotipy
        from spotipy.oauth2 import SpotifyClientCredentials
        _spotify_cliente = spotipy.Spotify(auth_manager=SpotifyClientCredentials(
            client_id=SPOTIFY_ID, client_secret=SPOTIFY_SECRET))
    return _spotify_cliente


def _artistas(obj) -> str:
    return ", ".join(a.get("name", "") for a in (obj.get("artists") or []) if a)


def _spotify_api(tipo: str, sid: str) -> list[tuple[str, str]]:
    sp = _spotify()
    if tipo == "track":
        t = sp.track(sid)
        return [(t["name"], _artistas(t))]
    faixas: list[tuple[str, str]] = []
    if tipo == "album":
        pagina = sp.album_tracks(sid, limit=50)
    else:
        pagina = sp.playlist_items(sid, limit=100)
    while pagina and len(faixas) < MAX_FAIXAS_LOTE:
        for item in pagina.get("items", []):
            t = item.get("track") or item.get("item") or item
            if t and t.get("name"):
                faixas.append((t["name"], _artistas(t)))
        pagina = sp.next(pagina) if pagina.get("next") else None
    return faixas[:MAX_FAIXAS_LOTE]


def _procurar_chave(obj, chave):
    if isinstance(obj, dict):
        if chave in obj:
            return obj[chave]
        for v in obj.values():
            r = _procurar_chave(v, chave)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _procurar_chave(v, chave)
            if r is not None:
                return r
    return None


async def _spotify_sem_api(tipo: str, sid: str) -> list[tuple[str, str]]:
    """Sem credenciais: lê a página pública de 'embed' do Spotify."""
    async with aiohttp.ClientSession(headers={"User-Agent": UA}) as s:
        async with s.get(f"https://open.spotify.com/embed/{tipo}/{sid}") as r:
            pagina = await r.text()
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', pagina, re.S)
        if m:
            dados = json.loads(m.group(1))
            entidade = _procurar_chave(dados, "entity") or {}
            if tipo == "track":
                nome = entidade.get("name") or entidade.get("title")
                if nome:
                    return [(nome, _artistas(entidade))]
            else:
                lista = entidade.get("trackList") or _procurar_chave(dados, "trackList") or []
                faixas = [(t.get("title", ""), t.get("subtitle", "")) for t in lista if t.get("title")]
                if faixas:
                    return faixas[:MAX_FAIXAS_LOTE]
        if tipo == "track":  # último recurso: título da página normal
            async with s.get(f"https://open.spotify.com/track/{sid}") as r:
                pagina = await r.text()
            m = re.search(r'<meta property="og:title" content="([^"]+)"', pagina)
            if m:
                desc = re.search(r'<meta property="og:description" content="([^"]+)"', pagina)
                artista = html.unescape(desc.group(1)).split("·")[0].strip() if desc else ""
                return [(html.unescape(m.group(1)), artista)]
    raise ValueError("não consegui ler esse link do Spotify")


async def faixas_spotify(tipo: str, sid: str) -> list[tuple[str, str]]:
    if _spotify():
        try:
            return await asyncio.to_thread(_spotify_api, tipo, sid)
        except Exception as e:  # noqa: BLE001
            log.warning("API do Spotify falhou (%s); tentando sem API.", e)
    return await _spotify_sem_api(tipo, sid)


async def montar_faixas(pedido: str, autor: str) -> list[Faixa]:
    pedido = pedido.strip().strip("<>")
    m = RE_SPOTIFY.search(pedido)
    if m:
        itens = await faixas_spotify(m.group(1), m.group(2))
        return [Faixa(titulo=f"{nome} — {art}" if art else nome,
                      consulta=f"ytsearch1:{nome} {art} audio", pedido_por=autor, manter_titulo=True)
                for nome, art in itens]
    if RE_URL.match(pedido) and "list=" in pedido and "watch?v=" not in pedido:
        entradas = await asyncio.to_thread(extrair_playlist, pedido)
        return [Faixa(titulo=e.get("title") or "?", consulta=e.get("url") or e.get("webpage_url"),
                      pedido_por=autor, duracao=e.get("duration"))
                for e in entradas if e.get("url") or e.get("webpage_url")]
    consulta = pedido if RE_URL.match(pedido) else f"ytsearch1:{pedido}"
    info = await asyncio.to_thread(extrair_info, consulta)
    faixa = Faixa(titulo=info.get("title") or pedido, consulta=consulta, pedido_por=autor)
    faixa.preencher(info)
    return [faixa]


# ---------------------------------------------------------------------------
# Estado por servidor
# ---------------------------------------------------------------------------

class PlayerServidor:
    def __init__(self, guild: discord.Guild):
        self.guild = guild
        self.loop = asyncio.get_running_loop()
        self.mixer = Mixer()
        self.mixer.ao_terminar_musica = lambda: self.loop.call_soon_threadsafe(self.agendar_proxima)
        self.fila: collections.deque[Faixa] = collections.deque()
        self.atual: Faixa | None = None
        self.canal_texto: discord.abc.Messageable | None = None
        self._musica_atual: MusicaBufferizada | None = None
        self._tarefa: asyncio.Task | None = None

    @property
    def vc(self) -> discord.VoiceClient | None:
        return self.guild.voice_client  # type: ignore[return-value]

    def ocioso(self) -> bool:
        return self.atual is None and (self._tarefa is None or self._tarefa.done())

    async def avisar(self, texto: str):
        if self.canal_texto:
            try:
                await self.canal_texto.send(texto)
            except discord.HTTPException:
                pass

    # --- dispositivos ---
    def abrir_dispositivo(self, slot: str) -> str | None:
        """Abre o dispositivo configurado no slot. Devolve uma mensagem de erro ou None."""
        cfg = CONFIG.get(f"dispositivo_{slot}")
        if not cfg:
            self.mixer.definir_captura(slot, None)
            return None
        if cfg.get("tipo") == "programa":
            if not comum.captura_de_programa_disponivel():
                self.mixer.definir_captura(slot, None)
                return (f"Slot {slot}: capturar programas precisa do Windows 10 (2004) ou 11 e dos "
                        "componentes atualizados (painel → Instalar / atualizar componentes).")
            self.mixer.definir_captura(slot, CapturaDeProgramaBot(cfg["exe"], cfg.get("nome") or cfg["exe"]))
            return None
        info = resolver_dispositivo(cfg["nome"], cfg.get("api"))
        if not info:
            self.mixer.definir_captura(slot, None)
            return f"Slot {slot}: dispositivo **{cfg['nome']}** não encontrado."
        try:
            self.mixer.definir_captura(slot, CapturaDispositivo(info))
        except Exception as e:  # noqa: BLE001
            self.mixer.definir_captura(slot, None)
            return f"Slot {slot}: erro ao abrir **{info['nome']}**: {e}"
        return None

    def abrir_dispositivos(self) -> list[str]:
        return [m for m in (self.abrir_dispositivo("1"), self.abrir_dispositivo("2")) if m]

    # --- música ---
    def agendar_proxima(self):
        if self._tarefa and not self._tarefa.done():
            return
        self._tarefa = asyncio.create_task(self._tocar_proxima())

    async def _tocar_proxima(self):
        anterior, musica = self.atual, self._musica_atual
        if anterior and musica and time.monotonic() - musica.inicio < 5 and \
                (not anterior.duracao or anterior.duracao > 10):
            motivo = comum.motivo_amigavel(musica.erros[-1]) if musica.erros else \
                "o áudio parou logo no começo (o YouTube pode estar bloqueando)."
            await self.avisar(f"⚠️ **{anterior.titulo}** não tocou: {motivo}")
        self.atual, self._musica_atual = None, None
        while self.fila:
            faixa = self.fila.popleft()
            try:
                url = await faixa.obter_pagina()
                fonte, proc, erros = abrir_audio(url)
            except Exception as e:  # noqa: BLE001
                await self.avisar(f"⚠️ Não consegui tocar **{faixa.titulo}**: {comum.motivo_amigavel(str(e))}")
                continue
            if not self.vc:
                fonte.cleanup()
                proc.kill()
                return
            self.atual = faixa
            musica = MusicaBufferizada(fonte, extras=[proc])
            musica.erros = erros
            self._musica_atual = musica
            self.mixer.definir_musica(musica)
            await self.avisar(f"🎶 Tocando agora: **{faixa.titulo}** "
                              f"[{fmt_duracao(faixa.duracao)}] — pedido por {faixa.pedido_por}")
            return

    def pular(self):
        self.mixer.definir_musica(None)
        self.atual = None
        self.agendar_proxima()

    def parar_musica(self):
        self.fila.clear()
        if self._tarefa and not self._tarefa.done():
            self._tarefa.cancel()
        self.mixer.definir_musica(None)
        self.atual = None

    def desligar(self):
        self.parar_musica()
        self.mixer.fechar_tudo()


PLAYERS: dict[int, PlayerServidor] = {}


def player_de(guild: discord.Guild) -> PlayerServidor:
    if guild.id not in PLAYERS:
        PLAYERS[guild.id] = PlayerServidor(guild)
    return PLAYERS[guild.id]


# ---------------------------------------------------------------------------
# Bot
# ---------------------------------------------------------------------------

intents = discord.Intents.default()
intents.message_content = True
intents.voice_states = True


def pegar_prefixo(bot, mensagem):
    return CONFIG.get("prefixo") or "!"


bot = commands.Bot(command_prefix=pegar_prefixo, intents=intents, help_command=None,
                   case_insensitive=True)
REGISTRO: dict[str, commands.Command] = {}


def comando(chave: str):
    """Registra um comando pelo nome interno; o nome real vem do config.json."""
    def decorador(func):
        cmd = commands.Command(func, name=chave)
        REGISTRO[chave] = cmd
        bot.add_command(cmd)
        return cmd
    return decorador


def nomes_de(chave: str) -> list[str]:
    nomes = CONFIG["comandos"].get(chave) or COMANDOS_PADRAO[chave][0]
    return [n.lower() for n in nomes]


def aplicar_nomes_comandos() -> list[str]:
    """Aplica os nomes configurados. Devolve avisos sobre nomes repetidos."""
    avisos, usados = [], set()
    for chave in REGISTRO:
        bot.remove_command(REGISTRO[chave].name)
    for chave, cmd in REGISTRO.items():
        nomes = [n for n in nomes_de(chave) if n not in usados]
        if not nomes:
            avisos.append(f"`{chave}` ficou sem nome livre; usando o nome interno.")
            nomes = [chave] if chave not in usados else [f"{chave}_"]
        usados.update(nomes)
        cmd.name, cmd.aliases = nomes[0], nomes[1:]
        bot.add_command(cmd)
    return avisos


def uso(chave: str) -> str:
    return f"{CONFIG['prefixo']}{nomes_de(chave)[0]} {COMANDOS_PADRAO[chave][2]}".strip()


@bot.check
async def canal_permitido(ctx: commands.Context) -> bool:
    canais = CONFIG.get("canais_comandos") or []
    if not canais or ctx.guild is None:
        return True
    if ctx.command and ctx.command is REGISTRO.get("canal") and ctx.author.guild_permissions.manage_guild:
        return True
    return ctx.channel.id in canais


def eh_admin():
    async def predicado(ctx):
        if ctx.guild and ctx.author.guild_permissions.manage_guild:
            return True
        raise commands.CheckFailure("admin")
    return commands.check(predicado)


@bot.before_invoke
async def antes_de_comando(ctx: commands.Context):
    recarregar_config_se_mudou()


async def vigiar_config():
    while True:
        await asyncio.sleep(1.5)
        try:
            recarregar_config_se_mudou()
        except Exception as e:  # noqa: BLE001
            log.warning("Falha ao recarregar config: %s", e)


@bot.event
async def setup_hook():
    bot.loop.create_task(vigiar_config())


@bot.event
async def on_ready():
    log.info("Conectado como %s (id %s). Prefixo: %s", bot.user, bot.user.id, CONFIG["prefixo"])


@bot.event
async def on_command_error(ctx: commands.Context, erro):
    if isinstance(erro, commands.CommandNotFound):
        return
    if isinstance(erro, commands.CheckFailure):
        if str(erro) == "admin":
            await ctx.reply("Só quem tem a permissão **Gerenciar servidor** pode usar esse comando.")
        return
    if isinstance(erro, (commands.MissingRequiredArgument, commands.BadArgument)):
        chave = next((k for k, c in REGISTRO.items() if c is ctx.command), None)
        await ctx.reply(f"Uso: `{uso(chave)}`" if chave else str(erro))
        return
    original = getattr(erro, "original", erro)
    log.exception("Erro no comando", exc_info=original)
    await ctx.reply(f"⚠️ Erro: {original}")


@bot.event
async def on_voice_state_update(membro, antes, depois):
    if bot.user and membro.id == bot.user.id and antes.channel and depois.channel is None:
        p = PLAYERS.pop(membro.guild.id, None)
        if p:
            p.desligar()


async def conectar(ctx: commands.Context) -> PlayerServidor | None:
    if not ctx.guild:
        await ctx.reply("Use isso dentro de um servidor.")
        return None
    voz = getattr(ctx.author, "voice", None)
    if not voz or not voz.channel:
        await ctx.reply("Entre em uma call primeiro. 🙂")
        return None
    p = player_de(ctx.guild)
    p.canal_texto = ctx.channel
    vc = ctx.guild.voice_client
    if vc and vc.channel != voz.channel:
        await vc.move_to(voz.channel)
    elif not vc:
        vc = await voz.channel.connect(self_deaf=True)
        erros = p.abrir_dispositivos()
        if erros:
            await ctx.reply("\n".join(erros))
    vc = ctx.guild.voice_client
    if vc and not vc.is_playing():
        vc.play(p.mixer)
    return p


# --- Call e dispositivos ----------------------------------------------------

@comando("entrar")
async def cmd_entrar(ctx: commands.Context):
    p = await conectar(ctx)
    if not p:
        return
    ativos = [f"slot {s}: **{c.info['nome']}**" for s, c in p.mixer.capturas.items() if c]
    texto = "Transmitindo " + ", ".join(ativos) if ativos else \
        f"Nenhum dispositivo configurado. Use `{uso('dispositivos')}` e `{uso('dispositivo')}`."
    await ctx.reply(f"🔊 Entrei em **{ctx.author.voice.channel.name}**. {texto}")


@comando("sair")
async def cmd_sair(ctx: commands.Context):
    vc = ctx.guild.voice_client if ctx.guild else None
    if not vc:
        return await ctx.reply("Não estou em nenhuma call.")
    p = PLAYERS.pop(ctx.guild.id, None)
    vc.stop()
    await vc.disconnect()
    if p:
        p.desligar()
    await ctx.reply("👋 Saí da call.")


@comando("dispositivos")
async def cmd_dispositivos(ctx: commands.Context, filtro: str = ""):
    entradas = listar_entradas()
    if filtro.lower() not in ("todos", "all"):
        apis = {e["api"] for e in entradas}
        preferida = next((a for a in PRIORIDADE_API if a in apis), None)
        if preferida:
            entradas = [e for e in entradas if e["api"] == preferida]
    linhas = [f"`{e['indice']:>3}` {e['nome']}  _({e['api']})_" for e in entradas]
    programas = await asyncio.to_thread(comum.listar_programas)
    if programas:
        linhas.append("")
        linhas.append(f"🌐 **Programas com som** — use `{nomes_de('dispositivo')[0]} <1|2> programa <nome>`")
        linhas += [f"• {p['nome']} — `{p['exe']}`" + (" 🔊" if p["ativo"] else "") for p in programas]
    if not linhas:
        return await ctx.reply("Nenhum dispositivo de entrada encontrado.")
    cabecalho = (f"🎙️ **Dispositivos de entrada** — escolha com `{uso('dispositivo')}`"
                 f" (use `todos` para ver todas as APIs)\n")
    bloco = cabecalho
    for linha in linhas:
        if len(bloco) + len(linha) + 1 > 1900:
            await ctx.send(bloco)
            bloco = ""
        bloco += linha + "\n"
    await ctx.send(bloco)


@comando("dispositivo")
async def cmd_dispositivo(ctx: commands.Context, slot: str = "", *, escolha: str = ""):
    if slot not in ("1", "2"):
        atual = [f"Slot {s}: **{(CONFIG.get(f'dispositivo_{s}') or {}).get('nome', 'nenhum')}**"
                 for s in ("1", "2")]
        return await ctx.reply("\n".join(atual) + f"\nUso: `{uso('dispositivo')}`")
    if not escolha:
        raise commands.MissingRequiredArgument(ctx.command.clean_params["escolha"])
    if escolha.lower() in ("nenhum", "none", "desligar", "off", "-"):
        CONFIG[f"dispositivo_{slot}"] = None
        texto = f"Slot {slot} desligado."
    elif escolha.lower().startswith(("programa ", "app ")):
        alvo = escolha.split(" ", 1)[1].strip().lower()
        programas = await asyncio.to_thread(comum.listar_programas)
        prog = next((p for p in programas if alvo in (p["exe"].lower(), p["nome"].lower())), None) or \
            next((p for p in programas if alvo in p["exe"].lower() or alvo in p["nome"].lower()), None)
        if not prog and alvo.endswith(".exe"):
            prog = {"exe": alvo, "nome": alvo}
        if not prog:
            return await ctx.reply(f"Não achei o programa **{alvo}** tocando som. Deixe algo tocando nele e "
                                   f"veja `{uso('dispositivos')}`.")
        CONFIG[f"dispositivo_{slot}"] = {"tipo": "programa", "exe": prog["exe"], "nome": prog["nome"]}
        texto = f"Slot {slot} → programa **{prog['nome']}** (`{prog['exe']}`)"
    else:
        info = resolver_dispositivo(escolha)
        if not info:
            return await ctx.reply(f"Não achei nenhum dispositivo com **{escolha}**. Veja `{uso('dispositivos')}`.")
        CONFIG[f"dispositivo_{slot}"] = {"nome": info["nome"], "api": info["api"]}
        texto = f"Slot {slot} → **{info['nome']}** _({info['api']})_"
    salvar_config()
    p = PLAYERS.get(ctx.guild.id) if ctx.guild else None
    if p and p.vc:
        erro = p.abrir_dispositivo(slot)
        if erro:
            texto += f"\n⚠️ {erro}"
    await ctx.reply("✅ " + texto)


def _slot(alvo: str) -> str | None:
    alvo = alvo.lower()
    if alvo in ("1", "2"):
        return alvo
    if alvo in ("musica", "música", "music", "m"):
        return "musica"
    return None


@comando("volume")
async def cmd_volume(ctx: commands.Context, alvo: str = "", valor: int | None = None):
    slot = _slot(alvo)
    if not slot:
        v = CONFIG["volumes"]
        return await ctx.reply(f"🔉 Slot 1: {v['1']}% · Slot 2: {v['2']}% · Música: {v['musica']}%\n"
                               f"Uso: `{uso('volume')}`")
    if valor is None:
        return await ctx.reply(f"Volume de **{slot}**: {CONFIG['volumes'][slot]}%")
    CONFIG["volumes"][slot] = max(0, min(200, valor))
    salvar_config()
    await ctx.reply(f"🔉 Volume de **{slot}** → {CONFIG['volumes'][slot]}%")


@comando("mutar")
async def cmd_mutar(ctx: commands.Context, alvo: str):
    slot = _slot(alvo)
    if not slot:
        raise commands.BadArgument()
    p = player_de(ctx.guild)
    if slot in p.mixer.mudos:
        p.mixer.mudos.discard(slot)
        await ctx.reply(f"🔊 **{slot}** com som.")
    else:
        p.mixer.mudos.add(slot)
        await ctx.reply(f"🔇 **{slot}** no mudo.")


# --- Música -------------------------------------------------------------------

@comando("tocar")
async def cmd_tocar(ctx: commands.Context, *, pedido: str):
    p = await conectar(ctx)
    if not p:
        return
    async with ctx.typing():
        try:
            faixas = await montar_faixas(pedido, ctx.author.display_name)
        except Exception as e:  # noqa: BLE001
            return await ctx.reply(f"⚠️ Não consegui abrir isso: {comum.motivo_amigavel(str(e))}")
    if not faixas:
        return await ctx.reply("Não encontrei nada. 😕")
    estava_ocioso = p.ocioso()
    p.fila.extend(faixas)
    if len(faixas) > 1:
        await ctx.reply(f"➕ {len(faixas)} músicas adicionadas à fila.")
    elif not estava_ocioso:
        await ctx.reply(f"➕ Na fila (#{len(p.fila)}): **{faixas[0].titulo}** [{fmt_duracao(faixas[0].duracao)}]")
    if estava_ocioso:
        p.agendar_proxima()


@comando("pular")
async def cmd_pular(ctx: commands.Context):
    p = PLAYERS.get(ctx.guild.id)
    if not p or p.atual is None:
        return await ctx.reply("Nada tocando.")
    await ctx.reply(f"⏭️ Pulando **{p.atual.titulo}**")
    p.pular()


@comando("pausar")
async def cmd_pausar(ctx: commands.Context):
    p = PLAYERS.get(ctx.guild.id)
    if not p or p.atual is None:
        return await ctx.reply("Nada tocando.")
    p.mixer.pausado = True
    await ctx.reply("⏸️ Música pausada (os dispositivos continuam transmitindo).")


@comando("continuar")
async def cmd_continuar(ctx: commands.Context):
    p = PLAYERS.get(ctx.guild.id)
    if not p or p.atual is None:
        return await ctx.reply("Nada para continuar.")
    p.mixer.pausado = False
    await ctx.reply("▶️ Continuando.")


@comando("parar")
async def cmd_parar(ctx: commands.Context):
    p = PLAYERS.get(ctx.guild.id)
    if p:
        p.parar_musica()
    await ctx.reply("⏹️ Música parada e fila limpa.")


@comando("fila")
async def cmd_fila(ctx: commands.Context):
    p = PLAYERS.get(ctx.guild.id)
    if not p or (p.atual is None and not p.fila):
        return await ctx.reply("A fila está vazia.")
    linhas = []
    if p.atual:
        linhas.append(f"🎶 **Agora:** {p.atual.titulo} [{fmt_duracao(p.atual.duracao)}]")
    for i, f in enumerate(list(p.fila)[:15], 1):
        linhas.append(f"`{i}.` {f.titulo} [{fmt_duracao(f.duracao)}] — {f.pedido_por}")
    if len(p.fila) > 15:
        linhas.append(f"… e mais {len(p.fila) - 15}.")
    await ctx.reply("\n".join(linhas)[:1990])


@comando("tocando")
async def cmd_tocando(ctx: commands.Context):
    p = PLAYERS.get(ctx.guild.id)
    if not p or p.atual is None:
        return await ctx.reply("Nada tocando.")
    estado = " (pausada)" if p.mixer.pausado else ""
    link = f"\n<{p.atual.pagina}>" if p.atual.pagina else ""
    await ctx.reply(f"🎶 **{p.atual.titulo}** [{fmt_duracao(p.atual.duracao)}]{estado}{link}")


# --- Configuração -------------------------------------------------------------

@comando("canal")
@eh_admin()
async def cmd_canal(ctx: commands.Context, acao: str = "adicionar"):
    canais: list[int] = CONFIG.setdefault("canais_comandos", [])
    acao = acao.lower()
    if acao in ("adicionar", "add", "aqui"):
        if ctx.channel.id not in canais:
            canais.append(ctx.channel.id)
        texto = f"✅ Agora aceito comandos em {ctx.channel.mention}."
    elif acao in ("remover", "remove"):
        if ctx.channel.id in canais:
            canais.remove(ctx.channel.id)
        texto = f"✅ {ctx.channel.mention} removido."
    elif acao in ("limpar", "todos", "clear"):
        canais.clear()
        texto = "✅ Sem restrição: aceito comandos em qualquer canal."
    else:
        lista = ", ".join(f"<#{c}>" for c in canais) or "qualquer canal"
        return await ctx.reply(f"Canais de comandos: {lista}")
    salvar_config()
    await ctx.reply(texto)


@comando("prefixo")
@eh_admin()
async def cmd_prefixo(ctx: commands.Context, novo: str):
    if len(novo) > 5:
        return await ctx.reply("Use um prefixo de até 5 caracteres.")
    CONFIG["prefixo"] = novo
    salvar_config()
    await ctx.reply(f"✅ Prefixo agora é `{novo}` — ex.: `{novo}{nomes_de('tocar')[0]} Sweet Child O' Mine`")


@comando("comando")
@eh_admin()
async def cmd_comando(ctx: commands.Context, alvo: str, *nomes: str):
    alvo = alvo.lower().lstrip(CONFIG["prefixo"])
    chave = alvo if alvo in REGISTRO else next(
        (k for k in REGISTRO if alvo in nomes_de(k)), None)
    if not chave:
        return await ctx.reply(f"Comando **{alvo}** não existe. Veja `{uso('comandos')}`.")
    if not nomes:
        return await ctx.reply(f"`{chave}` atende por: " + ", ".join(f"`{n}`" for n in nomes_de(chave)))
    if len(nomes) == 1 and nomes[0].lower() in ("padrao", "padrão", "reset"):
        novos = list(COMANDOS_PADRAO[chave][0])
    else:
        novos = [n.lower().lstrip(CONFIG["prefixo"]) for n in nomes]
    if any(not re.fullmatch(r"[\wçãõáéíóúâêô-]{1,32}", n) for n in novos):
        return await ctx.reply("Nomes só podem ter letras, números, `_` ou `-` (sem espaços).")
    em_uso = {n: k for k in REGISTRO if k != chave for n in nomes_de(k)}
    conflitos = [f"`{n}` (já é de `{em_uso[n]}`)" for n in novos if n in em_uso]
    if conflitos:
        return await ctx.reply("Esses nomes já estão em uso: " + ", ".join(conflitos))
    if chave in ("comando", "ajuda") and not novos:
        return await ctx.reply("Esse comando precisa de pelo menos um nome.")
    CONFIG["comandos"][chave] = novos
    salvar_config()
    avisos = aplicar_nomes_comandos()
    p = CONFIG["prefixo"]
    texto = f"✅ `{chave}` agora é `{p}{novos[0]}`"
    if len(novos) > 1:
        texto += " (apelidos: " + ", ".join(f"`{p}{n}`" for n in novos[1:]) + ")"
    await ctx.reply(texto + ("\n" + "\n".join(avisos) if avisos else ""))


@comando("comandos")
async def cmd_comandos(ctx: commands.Context):
    p = CONFIG["prefixo"]
    linhas = [f"⚙️ **Nomes dos comandos** (prefixo `{p}`) — mude com `{uso('comando')}`"]
    for chave in REGISTRO:
        nomes = nomes_de(chave)
        linhas.append(f"`{chave}` → " + ", ".join(f"`{p}{n}`" for n in nomes))
    await ctx.reply("\n".join(linhas)[:1990])


@comando("ajuda")
async def cmd_ajuda(ctx: commands.Context):
    grupos = [
        ("🔊 Call e dispositivos", ["entrar", "sair", "dispositivos", "dispositivo", "volume", "mutar"]),
        ("🎶 Música", ["tocar", "pular", "pausar", "continuar", "parar", "fila", "tocando"]),
        ("⚙️ Configuração", ["canal", "prefixo", "comando", "comandos", "ajuda"]),
    ]
    linhas = []
    for titulo, chaves in grupos:
        linhas.append(f"**{titulo}**")
        for chave in chaves:
            linhas.append(f"`{uso(chave)}` — {COMANDOS_PADRAO[chave][1]}")
        linhas.append("")
    await ctx.reply("\n".join(linhas)[:1990])


# ---------------------------------------------------------------------------

def main():
    discord.utils.setup_logging(level=logging.INFO)
    if not TOKEN:
        print("ERRO: falta o token do bot. Abra o painel, aba Configurações, e cole o token.", flush=True)
        sys.exit(2)
    if not comum.caminho_deno():
        log.warning("Deno não encontrado: músicas do YouTube podem falhar. Use 'Instalar/atualizar componentes' no painel.")
    log.info("FFmpeg: %s", FFMPEG)
    for aviso in aplicar_nomes_comandos():
        log.warning(aviso)
    if not comum.ARQUIVO_CONFIG.exists():
        salvar_config()
    try:
        bot.run(TOKEN, log_handler=None)
    except discord.LoginFailure:
        print("ERRO: token inválido. Gere um novo no Discord Developer Portal e cole no painel.", flush=True)
        sys.exit(2)
    except discord.PrivilegedIntentsRequired:
        print("ERRO: ative a 'Message Content Intent' no Discord Developer Portal (aba Bot).", flush=True)
        sys.exit(2)


if __name__ == "__main__":
    main()
