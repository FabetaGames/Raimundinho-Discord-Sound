# -*- coding: utf-8 -*-
"""Partes usadas tanto pelo bot quanto pelo painel: configuração e dispositivos."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import sys
import threading
from pathlib import Path

PASTA = Path(__file__).resolve().parent
ARQUIVO_CONFIG = PASTA / "config.json"
ARQUIVO_ENV = PASTA / ".env"

# Nome interno do comando -> (nomes padrão, descrição, como usar)
COMANDOS_PADRAO: dict[str, tuple[list[str], str, str]] = {
    "entrar":      (["entrar", "join"], "Entra na sua call e começa a transmitir os dispositivos", ""),
    "sair":        (["sair", "leave"], "Sai da call", ""),
    "dispositivos": (["dispositivos", "devices"], "Lista os dispositivos de entrada do PC", "[todos]"),
    "dispositivo": (["dispositivo", "device"], "Escolhe o dispositivo do slot 1 ou 2", "<1|2> <número ou nome | nenhum>"),
    "volume":      (["volume", "vol"], "Ajusta o volume de um slot ou da música", "<1|2|musica> <0-200>"),
    "mutar":       (["mutar", "mute"], "Liga/desliga o mudo de um slot ou da música", "<1|2|musica>"),
    "tocar":       (["tocar", "play", "p"], "Toca música do YouTube/Spotify (busca ou link)", "<nome da música ou link>"),
    "pular":       (["pular", "skip"], "Pula a música atual", ""),
    "pausar":      (["pausar", "pause"], "Pausa a música", ""),
    "continuar":   (["continuar", "resume"], "Continua a música pausada", ""),
    "parar":       (["parar", "stop"], "Para a música e limpa a fila", ""),
    "fila":        (["fila", "queue"], "Mostra a fila de músicas", ""),
    "tocando":     (["tocando", "np"], "Mostra a música atual", ""),
    "canal":       (["canal"], "Define em quais canais de texto o bot aceita comandos (admin)", "[adicionar|remover|limpar|ver]"),
    "prefixo":     (["prefixo"], "Muda o prefixo dos comandos (admin)", "<novo prefixo>"),
    "comando":     (["comando"], "Renomeia um comando / define apelidos (admin)", "<comando> <nome> [apelido ...] | padrao"),
    "comandos":    (["comandos"], "Lista os comandos e seus nomes atuais", ""),
    "ajuda":       (["ajuda", "help"], "Mostra esta ajuda", ""),
}

RE_NOME_COMANDO = re.compile(r"[\wçãõáéíóúâêôà-]{1,32}")


# ---------------------------------------------------------------------------
# .env  (token e credenciais)
# ---------------------------------------------------------------------------

def ler_env() -> dict[str, str]:
    valores: dict[str, str] = {}
    if ARQUIVO_ENV.exists():
        for linha in ARQUIVO_ENV.read_text(encoding="utf-8-sig").splitlines():
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            chave, valor = linha.split("=", 1)
            valores[chave.strip()] = valor.strip().strip('"').strip("'")
    return valores


def salvar_env(novos: dict[str, str]) -> None:
    valores = ler_env()
    valores.update({k: (v or "").strip() for k, v in novos.items()})
    linhas = ["# Gerado pelo painel. Pode editar à mão se quiser."]
    linhas += [f"{k}={v}" for k, v in valores.items()]
    ARQUIVO_ENV.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def carregar_env_no_processo() -> None:
    for k, v in ler_env().items():
        os.environ.setdefault(k, v)


# ---------------------------------------------------------------------------
# config.json  (prefixo, canais, dispositivos, volumes, nomes dos comandos)
# ---------------------------------------------------------------------------

def config_padrao() -> dict:
    return {
        "prefixo": os.getenv("PREFIXO", "!") or "!",
        "canais_comandos": [int(c) for c in re.findall(r"\d+", os.getenv("CANAL_COMANDOS", ""))],
        "dispositivo_1": None,
        "dispositivo_2": None,
        "volumes": {"1": 100, "2": 100, "musica": 60},
        "comandos": {k: list(v[0]) for k, v in COMANDOS_PADRAO.items()},
        "ligar_ao_abrir": False,
        "iniciar_minimizado": False,
        "minimizar_na_bandeja": True,
        "religar_se_cair": True,
        "youtube_login": "nenhum",
        "youtube_cookies_arquivo": "",
    }


def carregar_config() -> dict:
    cfg = config_padrao()
    if ARQUIVO_CONFIG.exists():
        try:
            salvo = json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
            for chave, valor in salvo.items():
                if chave in ("volumes", "comandos") and isinstance(valor, dict):
                    cfg[chave].update(valor)
                else:
                    cfg[chave] = valor
        except Exception as e:  # noqa: BLE001
            print(f"config.json inválido ({e}). Usando padrões.", file=sys.stderr)
    for chave, nomes in list(cfg["comandos"].items()):
        if isinstance(nomes, str):
            cfg["comandos"][chave] = [n.strip() for n in nomes.split(",") if n.strip()]
    return cfg


def salvar_config(cfg: dict) -> None:
    tmp = ARQUIVO_CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, ARQUIVO_CONFIG)


def mtime_config() -> float:
    try:
        return ARQUIVO_CONFIG.stat().st_mtime
    except OSError:
        return 0.0


# ---------------------------------------------------------------------------
# Dispositivos de entrada
# ---------------------------------------------------------------------------

PRIORIDADE_API = ["Windows WASAPI", "MME", "Windows DirectSound", "Core Audio",
                  "PulseAudio", "ALSA", "JACK", "Windows WDM-KS"]


def listar_entradas() -> list[dict]:
    import sounddevice as sd
    apis = sd.query_hostapis()
    saida = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0:
            saida.append({"indice": i, "nome": d["name"], "api": apis[d["hostapi"]]["name"],
                          "canais": d["max_input_channels"], "taxa": d["default_samplerate"]})
    return saida


def recarregar_lista_dispositivos() -> None:
    """Faz o PortAudio enxergar dispositivos conectados depois que o programa abriu."""
    import sounddevice as sd
    try:
        sd._terminate()  # noqa: SLF001
        sd._initialize()  # noqa: SLF001
    except Exception:  # noqa: BLE001
        pass


def _prioridade(api: str) -> int:
    return PRIORIDADE_API.index(api) if api in PRIORIDADE_API else len(PRIORIDADE_API)


def resolver_dispositivo(texto, api: str | None = None) -> dict | None:
    """Acha um dispositivo de entrada pelo número ou por parte do nome."""
    entradas = listar_entradas()
    if isinstance(texto, int) or str(texto).strip().isdigit():
        idx = int(texto)
        return next((e for e in entradas if e["indice"] == idx), None)
    alvo = str(texto).strip().lower()
    exatos = [e for e in entradas if e["nome"].lower() == alvo and (api is None or e["api"] == api)]
    if exatos:
        return exatos[0]
    candidatos = [e for e in entradas if alvo in e["nome"].lower()]
    candidatos.sort(key=lambda e: (e["api"] != api, _prioridade(e["api"])))
    return candidatos[0] if candidatos else None


# ---------------------------------------------------------------------------
# FFmpeg e Deno (vêm de pacotes do pip, sem instalar nada à parte)
# ---------------------------------------------------------------------------

def caminho_ffmpeg() -> str | None:
    escolhido = os.getenv("FFMPEG_PATH", "").strip()
    if escolhido and escolhido.lower() != "ffmpeg" and Path(escolhido).exists():
        return escolhido
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return shutil.which("ffmpeg")


def caminho_deno() -> str | None:
    try:
        import deno
        caminho = deno.find_deno_bin()
        if caminho and Path(caminho).exists():
            return str(caminho)
    except Exception:  # noqa: BLE001
        pass
    return shutil.which("deno")


def preparar_path() -> None:
    """Coloca a pasta dos executáveis do ambiente (deno.exe etc.) no PATH."""
    pastas = [str(Path(sys.executable).parent)]
    deno = caminho_deno()
    if deno:
        pastas.append(str(Path(deno).parent))
    atual = os.environ.get("PATH", "")
    novas = [p for p in pastas if p not in atual.split(os.pathsep)]
    if novas:
        os.environ["PATH"] = os.pathsep.join(novas + [atual])


# ---------------------------------------------------------------------------
# Discord
# ---------------------------------------------------------------------------

PERMISSOES_BOT = 1024 | 2048 | 65536 | 1048576 | 2097152  # ver canais, enviar, histórico, conectar, falar


def id_do_token(token: str) -> str | None:
    try:
        parte = token.strip().split(".")[0]
        parte += "=" * (-len(parte) % 4)
        valor = base64.urlsafe_b64decode(parte).decode()
        return valor if valor.isdigit() else None
    except Exception:  # noqa: BLE001
        return None


def link_convite(token: str) -> str | None:
    bot_id = id_do_token(token)
    if not bot_id:
        return None
    return (f"https://discord.com/oauth2/authorize?client_id={bot_id}"
            f"&scope=bot&permissions={PERMISSOES_BOT}")


# ---------------------------------------------------------------------------
# Programas (capturar o som de um app só, ex.: o navegador) — Windows 10 2004+ / 11
# ---------------------------------------------------------------------------

IGNORAR_PROGRAMAS = {"python.exe", "pythonw.exe", "audiodg.exe", "svchost.exe"}


def captura_de_programa_disponivel() -> bool:
    if os.name != "nt":
        return False
    try:
        import capture_system_or_process_audio  # noqa: F401
        import psutil  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def listar_programas() -> list[dict]:
    """Programas que têm som no Windows agora (um item por executável)."""
    if not captura_de_programa_disponivel():
        return []
    import capture_system_or_process_audio as cspa
    import psutil
    vistos: dict[str, dict] = {}
    for alvo in cspa.applications(include_non_audio=False):
        exe = Path(alvo.executable_path or "").name
        if not exe and alvo.pid:
            try:
                exe = psutil.Process(alvo.pid).name()
            except Exception:  # noqa: BLE001
                continue
        if not exe or exe.lower() in IGNORAR_PROGRAMAS:
            continue
        item = vistos.setdefault(exe.lower(), {"tipo": "programa", "exe": exe,
                                               "nome": alvo.name or exe, "ativo": False})
        if alvo.active_audio:
            item["ativo"] = True
    return sorted(vistos.values(), key=lambda p: (not p["ativo"], p["nome"].lower()))


def pids_raiz(exe: str) -> list[int]:
    """Processos principais do programa (ex.: o chrome.exe "pai" de todas as abas)."""
    import psutil
    alvo = exe.lower()
    procs = [p for p in psutil.process_iter(["name", "ppid"]) if (p.info["name"] or "").lower() == alvo]
    pids = {p.pid for p in procs}
    return [p.pid for p in procs if p.info["ppid"] not in pids][:8]


class CapturaPrograma:
    """Captura o som de um programa inteiro (com todos os processos filhos, como as abas
    do navegador) e entrega blocos float32 48 kHz estéreo para `ao_receber`.
    Se o programa fechar, espera ele abrir de novo e volta a capturar sozinho."""

    def __init__(self, exe: str, ao_receber):
        self.exe = exe
        self.ao_receber = ao_receber
        self.erro: str | None = None
        self.capturando = False
        self._parar = threading.Event()
        threading.Thread(target=self._laco, daemon=True).start()

    def _laco(self):
        import numpy as np
        import capture_system_or_process_audio as cspa
        conversor = cspa.OutputConverter(rate=48000, channels=2, sample_format=cspa.SampleType.F32)
        quadro = 480
        buf = bytearray(quadro * 8)
        fim = (cspa.PartialReason.EOF, cspa.PartialReason.CANCELLED)
        transbordo = (cspa.FailureKind.QUEUE_OVERFLOW, cspa.FailureKind.POOL_EXHAUSTION)
        while not self._parar.is_set():
            raizes = pids_raiz(self.exe)
            if not raizes:
                self.erro = f"{self.exe} não está aberto"
                self._parar.wait(2)
                continue
            try:
                alvos = [cspa.process(pid, scope=cspa.ProcessScope.TREE) for pid in raizes]
                stream = cspa.capture(alvos if len(alvos) > 1 else alvos[0], output_converter=conversor,
                                      overflow=cspa.Overflow.DROP_OLDEST, silence_on_idle=True)
            except Exception as e:  # noqa: BLE001
                self.erro = f"não consegui capturar {self.exe}: {e}"
                self._parar.wait(3)
                continue
            self.erro, self.capturando = None, True
            try:
                while not self._parar.is_set():
                    r = stream.read_into(buf, frames=quadro, timeout_ms=200)
                    if r.frames:
                        dados = np.frombuffer(bytes(buf[: r.frames * 8]), dtype=np.float32).reshape(-1, 2)
                        self.ao_receber(dados)
                    if r.reason in fim:
                        break
                    if r.reason is cspa.PartialReason.FAILURE and r.failure not in transbordo:
                        self.erro = f"captura de {self.exe} falhou ({r.failure})"
                        break
            except Exception as e:  # noqa: BLE001
                self.erro = f"captura de {self.exe} falhou: {e}"
            finally:
                self.capturando = False
                try:
                    stream.stop()
                    stream.wait_cleanup()
                except Exception:  # noqa: BLE001
                    pass
            self._parar.wait(1)

    def fechar(self):
        self._parar.set()


# ---------------------------------------------------------------------------
# Login do YouTube (cookies) — contra o bloqueio "Sign in to confirm you're not a bot"
# ---------------------------------------------------------------------------

NAVEGADORES_COOKIES = ["firefox", "chrome", "edge", "brave", "opera", "vivaldi", "chromium"]
VIDEO_TESTE = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo", o primeiro vídeo do YouTube


def caminho_cookies(cfg: dict) -> Path:
    escolhido = (cfg.get("youtube_cookies_arquivo") or "").strip()
    return Path(escolhido) if escolhido else PASTA / "cookies.txt"


def opcoes_login_youtube(cfg: dict) -> dict:
    """Opções para a API do yt-dlp."""
    modo = cfg.get("youtube_login", "nenhum")
    if modo == "perfil_bot":
        arq = PASTA / "cookies_youtube.txt"
        return {"cookiefile": str(arq)} if arq.exists() else {}
    if modo == "arquivo":
        arq = caminho_cookies(cfg)
        return {"cookiefile": str(arq)} if arq.exists() else {}
    if modo in NAVEGADORES_COOKIES:
        return {"cookiesfrombrowser": (modo,)}
    return {}


def args_login_youtube(cfg: dict) -> list[str]:
    """Mesmas opções, para a linha de comando do yt-dlp."""
    op = opcoes_login_youtube(cfg)
    if "cookiefile" in op:
        return ["--cookies", op["cookiefile"]]
    if "cookiesfrombrowser" in op:
        return ["--cookies-from-browser", op["cookiesfrombrowser"][0]]
    return []


def motivo_amigavel(texto: str) -> str:
    """Traduz os erros mais comuns do yt-dlp para algo que dá para resolver."""
    t = (texto or "").lower()
    if "sign in to confirm" in t or "not a bot" in t:
        return ("o YouTube pediu login (proteção contra robôs). No painel, vá em Configurações → "
                "Login do YouTube e clique em “Entrar no YouTube…”.")
    if "could not copy" in t and "cookie" in t:
        return ("não consegui ler os cookies do navegador porque ele está aberto. Feche o navegador "
                "e tente de novo, ou use Firefox ou um arquivo cookies.txt.")
    if "could not find firefox" in t or ("firefox" in t and "could not find" in t):
        return "não encontrei o Firefox com login (ele está instalado e você entrou no YouTube nele?)."
    if "dpapi" in t or "failed to decrypt" in t or "app-bound" in t or "appbound" in t:
        return ("esse navegador criptografa os cookies e outros programas não conseguem ler. "
                "Use o botão “Entrar no YouTube” (Configurações → Login do YouTube).")
    if "could not find" in t and "cookies" in t:
        return "não encontrei os cookies desse navegador (ele está instalado e você entrou no YouTube nele?)."
    if "confirm your age" in t or "age-restricted" in t:
        return "o vídeo tem restrição de idade e precisa do login do YouTube (Configurações → Login do YouTube)."
    if "private video" in t:
        return "o vídeo é privado."
    if "video unavailable" in t or "not available" in t and "video" in t:
        return "o vídeo não está disponível."
    if "http error 403" in t or "403: forbidden" in t:
        return ("o YouTube recusou o download (403). Clique em Instalar / atualizar componentes no painel "
                "e, se continuar, configure o Login do YouTube.")
    if "429" in t or "too many requests" in t:
        return "o YouTube está limitando os pedidos (muitas músicas seguidas). Espere uns minutos."
    limpo = re.sub(r"^error:\s*", "", (texto or "").strip(), flags=re.I)
    return limpo[:300] or "erro desconhecido"


# ---------------------------------------------------------------------------
# "Entrar no YouTube": perfil próprio do bot num navegador Chromium (Brave/Chrome/Edge).
# O Windows criptografa os cookies desses navegadores para outros programas
# (App-Bound Encryption); então pedimos os cookies ao próprio navegador,
# aberto escondido, pelo protocolo de depuração (só no 127.0.0.1).
# ---------------------------------------------------------------------------

class SemLoginNoPerfil(RuntimeError):
    def __init__(self, texto: str, lidos: int = 0):
        super().__init__(texto)
        self.lidos = lidos


PERFIL_YOUTUBE = PASTA / "perfil_youtube"
COOKIES_YOUTUBE = PASTA / "cookies_youtube.txt"
URL_LOGIN_YOUTUBE = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https%3A%2F%2Fwww.youtube.com%2F"


def encontrar_navegadores() -> dict[str, str]:
    """Navegadores Chromium instalados: nome -> caminho do .exe."""
    achados: dict[str, str] = {}
    if os.name == "nt":
        pf = [os.environ.get(v, "") for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        relativos = {
            "Brave": r"BraveSoftware\Brave-Browser\Application\brave.exe",
            "Chrome": r"Google\Chrome\Application\chrome.exe",
            "Edge": r"Microsoft\Edge\Application\msedge.exe",
            "Opera": r"Programs\Opera\opera.exe",
            "Vivaldi": r"Vivaldi\Application\vivaldi.exe",
        }
        for nome, rel in relativos.items():
            for base in pf:
                if base and Path(base, rel).exists():
                    achados[nome] = str(Path(base, rel))
                    break
        try:  # registro "App Paths", caso estejam em outro lugar
            import winreg
            for nome, exe in (("Brave", "brave.exe"), ("Chrome", "chrome.exe"), ("Edge", "msedge.exe")):
                if nome in achados:
                    continue
                for raiz in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                    try:
                        with winreg.OpenKey(raiz, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                            caminho = winreg.QueryValue(k, None)
                            if caminho and Path(caminho).exists():
                                achados[nome] = caminho
                                break
                    except OSError:
                        continue
        except Exception:  # noqa: BLE001
            pass
    else:
        for nome, exe in (("Chrome", "google-chrome"), ("Chromium", "chromium"), ("Brave", "brave-browser")):
            caminho = shutil.which(exe)
            if caminho:
                achados[nome] = caminho
    return achados


def _argumentos_perfil(pasta_dados: Path | None = None, perfil: str = "Default") -> list[str]:
    return [f"--user-data-dir={pasta_dados or PERFIL_YOUTUBE}", f"--profile-directory={perfil}",
            "--no-first-run", "--no-default-browser-check", "--disable-sync"]


def abrir_login_youtube(exe: str):
    """Abre o navegador (janela normal) no perfil do bot, na página de login do YouTube."""
    import subprocess
    PERFIL_YOUTUBE.mkdir(exist_ok=True)
    return subprocess.Popen([exe, *_argumentos_perfil(), "--new-window", URL_LOGIN_YOUTUBE])


def _porta_livre() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def exportar_cookies_youtube(exe: str, destino: Path = COOKIES_YOUTUBE, pasta_dados: Path | None = None,
                             perfil: str = "Default") -> int:
    """Abre o navegador escondido num perfil (o do bot, por padrão), pede os cookies e grava um
    cookies.txt. Devolve quantos cookies do YouTube/Google foram salvos."""
    import json as _json
    import subprocess
    import time
    import urllib.request
    from websockets.sync.client import connect

    if pasta_dados is None and not PERFIL_YOUTUBE.exists():
        raise RuntimeError("ainda não foi feito o login (clique em Entrar no YouTube)")
    porta = _porta_livre()
    proc = subprocess.Popen([exe, *_argumentos_perfil(pasta_dados, perfil), "--headless=new", "--disable-background-networking",
                             "--disable-component-update", "--disable-extensions", f"--remote-debugging-port={porta}",
                             "--remote-debugging-address=127.0.0.1", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=0x08000000 if os.name == "nt" else 0)
    try:
        ws_url = None
        limite = time.time() + 20
        while time.time() < limite:
            if proc.poll() is not None:
                raise RuntimeError("o navegador fechou sozinho — feche a janela de login do bot se ela ainda "
                                   "estiver aberta e tente de novo")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{porta}/json/version", timeout=1) as r:
                    ws_url = _json.load(r)["webSocketDebuggerUrl"]
                    break
            except Exception:  # noqa: BLE001
                time.sleep(0.3)
        if not ws_url:
            raise RuntimeError("o navegador não respondeu")
        todos: list = []
        cookies: list = []
        with connect(ws_url, max_size=64 * 1024 * 1024, open_timeout=10) as ws:
            # o navegador às vezes ainda está carregando os cookies do disco: pergunta algumas vezes
            for tentativa in range(1, 6):
                ws.send(_json.dumps({"id": tentativa, "method": "Storage.getCookies"}))
                while True:
                    msg = _json.loads(ws.recv(timeout=15))
                    if msg.get("id") == tentativa:
                        break
                if "error" in msg:
                    raise RuntimeError(msg["error"].get("message", "erro ao ler cookies"))
                todos = msg["result"]["cookies"]
                cookies = [c for c in todos if any(d in c.get("domain", "") for d in ("youtube.com", "google.com"))]
                if any("youtube.com" in c["domain"] for c in cookies):
                    break
                time.sleep(1.5)
    finally:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass
    if not any("youtube.com" in c["domain"] for c in cookies):
        raise SemLoginNoPerfil("não achei o login do YouTube nesse perfil (você entrou na conta antes de fechar?)",
                               lidos=len(todos))
    linhas = ["# Netscape HTTP Cookie File", "# Gerado pelo painel do bot. NÃO compartilhe este arquivo.", ""]
    for c in cookies:
        dominio = c["domain"]
        expira = int(c["expires"]) if c.get("expires", -1) and c.get("expires", -1) > 0 else 0
        linhas.append("\t".join([
            dominio, "TRUE" if dominio.startswith(".") else "FALSE", c.get("path", "/"),
            "TRUE" if c.get("secure") else "FALSE", str(expira), c["name"], c["value"]]))
    destino.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return len(cookies)


# --- Perfis que você já usa no navegador ---------------------------------------

def pasta_dados_navegador(nome: str) -> Path | None:
    """Pasta "User Data" do navegador (onde ficam os perfis)."""
    if os.name == "nt":
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        caminhos = {"Brave": local / "BraveSoftware" / "Brave-Browser" / "User Data",
                    "Chrome": local / "Google" / "Chrome" / "User Data",
                    "Edge": local / "Microsoft" / "Edge" / "User Data",
                    "Vivaldi": local / "Vivaldi" / "User Data"}
    else:
        casa = Path.home() / ".config"
        caminhos = {"Chrome": casa / "google-chrome", "Chromium": casa / "chromium",
                    "Brave": casa / "BraveSoftware" / "Brave-Browser"}
    pasta = caminhos.get(nome)
    return pasta if pasta and (pasta / "Local State").exists() else None


def listar_perfis(nome: str) -> list[dict]:
    """Perfis do navegador: [{"pasta": "Default", "nome": "Pessoa 1", "email": "..."}]."""
    pasta = pasta_dados_navegador(nome)
    if not pasta:
        return []
    try:
        estado = json.loads((pasta / "Local State").read_text(encoding="utf-8"))
        cache = estado.get("profile", {}).get("info_cache", {})
    except Exception:  # noqa: BLE001
        return []
    perfis = []
    for dir_perfil, info in cache.items():
        if (pasta / dir_perfil).is_dir():
            perfis.append({"pasta": dir_perfil, "nome": info.get("name") or dir_perfil,
                           "email": info.get("user_name") or ""})
    return sorted(perfis, key=lambda p: (p["pasta"] != "Default", p["nome"].lower()))


class NavegadorAberto(RuntimeError):
    pass


class FalhaCopiaPerfil(RuntimeError):
    """A cópia de um perfil existente não funcionou (o perfil novo do bot é a alternativa)."""


def exportar_cookies_de_perfil(nome: str, exe: str, perfil: str, destino: Path = COOKIES_YOUTUBE) -> int:
    """Copia os cookies de um perfil que você já usa para uma pasta temporária e pede ao próprio
    navegador (escondido) para lê-los. O navegador precisa estar fechado durante a cópia."""
    import tempfile
    origem = pasta_dados_navegador(nome)
    if not origem:
        raise RuntimeError(f"não encontrei os perfis do {nome}")
    arquivos = [origem / perfil / "Network" / "Cookies", origem / perfil / "Cookies"]
    cookies = next((a for a in arquivos if a.exists()), None)
    if not cookies:
        raise RuntimeError("esse perfil ainda não tem cookies (entre no YouTube nele primeiro)")
    temp = Path(tempfile.mkdtemp(prefix="raimundinho_perfil_"))
    try:
        # mesma posição da origem (no Windows fica em Network\Cookies; em outros sistemas, direto no perfil)
        destino_cookies = temp / "Default" / cookies.parent.relative_to(origem / perfil)
        destino_cookies.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(origem / "Local State", temp / "Local State")
            shutil.copy2(cookies, destino_cookies / "Cookies")
            for extra in ("-journal", "-wal"):
                if Path(str(cookies) + extra).exists():
                    shutil.copy2(str(cookies) + extra, destino_cookies / ("Cookies" + extra))
        except PermissionError as e:
            raise NavegadorAberto(f"o {nome} está aberto e trava os cookies; feche-o e tente de novo") from e
        no_arquivo, yt_no_arquivo = _contar_cookies(destino_cookies / "Cookies")
        try:
            return exportar_cookies_youtube(exe, destino, pasta_dados=temp, perfil="Default")
        except SemLoginNoPerfil as e:
            if yt_no_arquivo > 0:
                raise FalhaCopiaPerfil(
                    f"o {nome} não conseguiu abrir a cópia dos cookies desse perfil (o Windows protege os cookies "
                    f"de perfis copiados). Detalhe: {yt_no_arquivo} cookies do YouTube no arquivo, "
                    f"{e.lidos} lidos pelo navegador.") from e
            raise FalhaCopiaPerfil(
                f"esse perfil não tem login do YouTube salvo no disco ({no_arquivo} cookies no total, nenhum do "
                f"YouTube). Abra o {nome} nesse perfil, entre no youtube.com até aparecer sua foto no canto, feche "
                f"e tente de novo. Se continuar, o {nome} pode estar configurado para apagar cookies ao fechar.") from e
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _contar_cookies(arquivo: Path) -> tuple[int, int]:
    """(total de cookies, cookies do YouTube) no banco de cookies, sem descriptografar nada."""
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{arquivo}?mode=ro", uri=True)
        try:
            total = con.execute("SELECT COUNT(*) FROM cookies").fetchone()[0]
            yt = con.execute("SELECT COUNT(*) FROM cookies WHERE host_key LIKE '%youtube.com'").fetchone()[0]
            return total, yt
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return -1, -1
