# -*- coding: utf-8 -*-
"""Painel do bot: liga/desliga, escolhe os 2 dispositivos, configura tudo."""

from __future__ import annotations

import math
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import comum

PASTA = comum.PASTA
NOVA_JANELA_OCULTA = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


def python_console() -> str:
    """python.exe do ambiente (o painel roda com pythonw.exe, que não tem saída)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")
    return str(exe)


PY = python_console()
COR_OK, COR_ERRO, COR_AVISO = "#1a7f37", "#cf222e", "#9a6700"
CORES_ICONE = {"online": "#2ea043", "conectando": "#d29922", "desligado": "#6e7781"}
PORTA_INSTANCIA = 47653  # usada só para não abrir dois painéis ao mesmo tempo
ID_APP = "Raimundinho.DiscordSound"  # identidade no Windows: ícone próprio na barra de tarefas (não o do Python)
ICONE = PASTA / "icone.ico"
NOME_APP = "Raimundinho Discord Sound"
NOME_ATALHO = f"{NOME_APP}.lnk"


def pastas_atalhos() -> list[Path]:
    """Menu Iniciar e Área de Trabalho do usuário."""
    if os.name != "nt":
        return []
    appdata = Path(os.environ.get("APPDATA", ""))
    return [appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs", Path.home() / "Desktop"] + \
        ([Path(os.environ["OneDrive"]) / "Desktop"] if os.environ.get("OneDrive") else [])


def marcar_atalho(caminho: Path) -> bool:
    """Grava no atalho a mesma identidade da janela, para o ícone fixado na barra ser o mesmo."""
    try:
        import pythoncom
        from win32com.propsys import propsys, pscon
        from win32com.shell import shellcon
        pythoncom.CoInitialize()
        loja = propsys.SHGetPropertyStoreFromParsingName(str(caminho), None, shellcon.GPS_READWRITE,
                                                         propsys.IID_IPropertyStore)
        loja.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(ID_APP, pythoncom.VT_LPWSTR))
        loja.Commit()
        return True
    except Exception:  # noqa: BLE001
        return False


def criar_atalho(caminho: Path) -> None:
    """Atalho que abre o painel (pythonw + painel.pyw) com o ícone do bot."""
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    import pythoncom
    from win32com.client import Dispatch
    pythoncom.CoInitialize()
    atalho = Dispatch("WScript.Shell").CreateShortcut(str(caminho))
    atalho.TargetPath = str(pythonw)
    atalho.Arguments = f'"{PASTA / "painel.pyw"}"'
    atalho.WorkingDirectory = str(PASTA)
    atalho.IconLocation = f"{ICONE},0"
    atalho.Description = "Bot de áudio e música para Discord"
    atalho.Save()
    marcar_atalho(caminho)


def ajustar_atalhos() -> None:
    """Marca os atalhos que o instalador criou (Menu Iniciar / Área de Trabalho)."""
    for pasta in pastas_atalhos():
        atalho = pasta / NOME_ATALHO
        if atalho.exists():
            marcar_atalho(atalho)


def criar_icone(estado: str = "desligado"):
    """Desenha o ícone (alto-falante) na cor do estado do bot."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((1, 1, 63, 63), fill=CORES_ICONE.get(estado, CORES_ICONE["desligado"]))
    d.rectangle((14, 25, 23, 39), fill="white")
    d.polygon([(23, 25), (35, 14), (35, 50), (23, 39)], fill="white")
    d.arc((28, 20, 46, 44), -55, 55, fill="white", width=4)
    d.arc((30, 11, 56, 53), -55, 55, fill="white", width=4)
    return img


# --- Iniciar com o Windows (registro do usuário, sem precisar de administrador) ---
CHAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOME_RUN = "RaimundinhoDiscordSound"
NOME_RUN_ANTIGO = "BotDeAudioDiscord"


def comando_inicializacao() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    painel = PASTA / "painel.pyw"
    return f'"{pythonw}" "{painel}" --windows'


def migrar_inicio_antigo() -> None:
    """Versões antigas gravavam com outro nome: troca pelo nome novo."""
    if os.name != "nt":
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN, 0, winreg.KEY_ALL_ACCESS) as k:
            winreg.QueryValueEx(k, NOME_RUN_ANTIGO)
            winreg.DeleteValue(k, NOME_RUN_ANTIGO)
            winreg.SetValueEx(k, NOME_RUN, 0, winreg.REG_SZ, comando_inicializacao())
    except OSError:
        pass


def inicia_com_windows() -> bool:
    if os.name != "nt":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN) as k:
            winreg.QueryValueEx(k, NOME_RUN)
            return True
    except OSError:
        return False


def definir_inicio_windows(ligar: bool) -> None:
    if os.name != "nt":
        raise OSError("Disponível só no Windows.")
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN, 0, winreg.KEY_SET_VALUE) as k:
        if ligar:
            winreg.SetValueEx(k, NOME_RUN, 0, winreg.REG_SZ, comando_inicializacao())
        else:
            try:
                winreg.DeleteValue(k, NOME_RUN)
            except FileNotFoundError:
                pass


# --- Uma instância só ---
def outra_instancia_aberta() -> bool:
    """Se já existe um painel aberto, pede para ele aparecer e devolve True."""
    try:
        with socket.create_connection(("127.0.0.1", PORTA_INSTANCIA), timeout=1) as c:
            c.settimeout(2)
            c.sendall(b"mostrar")
            return c.recv(16) == b"ok"
    except OSError:
        return False


def escutar_instancia(ao_pedir_mostrar, ao_pedir_sair=None) -> None:
    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        srv.bind(("127.0.0.1", PORTA_INSTANCIA))
        srv.listen(2)
    except OSError:
        return

    def laco():
        while True:
            try:
                c, _ = srv.accept()
                with c:
                    c.settimeout(2)
                    pedido = c.recv(16)
                    if pedido == b"mostrar":
                        c.sendall(b"ok")
                        ao_pedir_mostrar()
                    elif pedido == b"sair" and ao_pedir_sair:
                        c.sendall(b"ok")
                        ao_pedir_sair()
            except OSError:
                continue

    threading.Thread(target=laco, daemon=True).start()


# ---------------------------------------------------------------------------
# Medidor de nível (mostra se o dispositivo está recebendo som)
# ---------------------------------------------------------------------------

class MedidorNivel:
    def __init__(self, info: dict):
        import sounddevice as sd
        self.pico = 0.0
        self.stream = sd.InputStream(device=info["indice"], samplerate=info["taxa"],
                                     channels=min(2, int(info["canais"])), dtype="float32",
                                     callback=self._callback)
        self.stream.start()

    def _callback(self, indata, frames, tempo, status):
        self.pico = max(self.pico, float(abs(indata).max()) if len(indata) else 0.0)

    def ler_nivel(self) -> float:
        """0 a 100, em escala de decibéis (-60 dB = 0)."""
        p, self.pico = self.pico, 0.0
        if p <= 1e-6:
            return 0.0
        return max(0.0, min(100.0, (20 * math.log10(p) + 60) / 60 * 100))

    def fechar(self):
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:  # noqa: BLE001
            pass


class MedidorPrograma(MedidorNivel):
    """Mesmo medidor, mas ouvindo um programa (ex.: navegador)."""

    def __init__(self, exe: str):
        self.pico = 0.0
        self.captura = comum.CapturaPrograma(exe, self._receber)

    def _receber(self, dados):
        if len(dados):
            self.pico = max(self.pico, float(abs(dados).max()))

    def fechar(self):
        self.captura.fechar()


# ---------------------------------------------------------------------------
# Janela
# ---------------------------------------------------------------------------

class Painel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(NOME_APP)
        self.geometry("820x720")
        self.minsize(720, 600)
        self.cfg = comum.carregar_config()
        self.env = comum.ler_env()
        self._mtime_cfg = comum.mtime_config()
        self.proc: subprocess.Popen | None = None
        self.fila_log: queue.Queue[str] = queue.Queue()
        self.ocupado = False
        self.medidores: dict[str, MedidorNivel | None] = {"1": None, "2": None}
        self.entradas: list[dict] = []
        self._agendado_volume = None
        self.acoes: queue.Queue = queue.Queue()     # coisas pedidas por outras threads (bandeja)
        self.bandeja = None
        self._parando = False
        self._reinicio = None
        self._avisou_bandeja = False
        self._estado = "desligado"

        estilo = ttk.Style(self)
        estilo.configure("Grande.TButton", font=("Segoe UI", 11, "bold"), padding=8)
        estilo.configure("Titulo.TLabel", font=("Segoe UI", 12, "bold"))

        self.abas = ttk.Notebook(self)
        self.abas.pack(fill="both", expand=True, padx=8, pady=8)
        self._aba_inicio()
        self._aba_dispositivos()
        self._aba_config()
        self._aba_comandos()

        self._iniciar_bandeja()
        self.protocol("WM_DELETE_WINDOW", self._clicou_fechar)
        self.bind("<Unmap>", self._minimizou)
        self.after(100, self._drenar_log)
        self.after(80, self._atualizar_medidores)
        self.after(2000, self._vigiar_config)
        self.after(300, self._ao_abrir)

    # ------------------------------------------------------------------ util
    def log(self, texto: str):
        self.fila_log.put(texto.rstrip("\n"))

    def _alterar_config(self, mudar):
        """Lê o config.json do disco (o bot pode ter mudado), aplica a mudança e salva."""
        self.cfg = comum.carregar_config()
        mudar(self.cfg)
        comum.salvar_config(self.cfg)
        self._mtime_cfg = comum.mtime_config()

    def _vigiar_config(self):
        m = comum.mtime_config()
        if m != self._mtime_cfg:
            self._mtime_cfg = m
            self.cfg = comum.carregar_config()
            self._preencher_comandos()
            self.var_prefixo.set(self.cfg.get("prefixo", "!"))
            self._atualizar_status()
        self.after(2000, self._vigiar_config)

    # ================================================================ INÍCIO
    def _aba_inicio(self):
        aba = ttk.Frame(self.abas, padding=12)
        self.abas.add(aba, text="  Início  ")

        topo = ttk.Frame(aba)
        topo.pack(fill="x")
        self.btn_ligar = ttk.Button(topo, text="▶  Ligar bot", style="Grande.TButton", command=self._ligar_desligar)
        self.btn_ligar.pack(side="left")
        self.lbl_bot = ttk.Label(topo, text="Bot desligado", style="Titulo.TLabel", foreground=COR_ERRO)
        self.lbl_bot.pack(side="left", padx=14)


        caixa = ttk.LabelFrame(aba, text="Situação", padding=10)
        caixa.pack(fill="x", pady=10)
        self.status: dict[str, ttk.Label] = {}
        itens = [("pacotes", "Componentes do bot"), ("ffmpeg", "FFmpeg (áudio das músicas)"),
                 ("deno", "Deno (necessário para o YouTube)"), ("token", "Token do bot"),
                 ("disp1", "Dispositivo 1"), ("disp2", "Dispositivo 2")]
        for i, (chave, nome) in enumerate(itens):
            ttk.Label(caixa, text=nome).grid(row=i, column=0, sticky="w", pady=1)
            lbl = ttk.Label(caixa, text="…")
            lbl.grid(row=i, column=1, sticky="w", padx=12)
            self.status[chave] = lbl

        ini = ttk.LabelFrame(aba, text="Bandeja e inicialização", padding=10)
        ini.pack(fill="x", pady=(0, 10))
        self.var_opcoes: dict[str, tk.BooleanVar] = {}
        opcoes = [("ligar_ao_abrir", "Ligar o bot ao abrir o painel", 0, 0),
                  ("iniciar_minimizado", "Iniciar minimizado na bandeja", 0, 1),
                  ("minimizar_na_bandeja", "Fechar ou minimizar esconde na bandeja", 1, 0),
                  ("religar_se_cair", "Religar o bot sozinho se ele cair", 1, 1)]
        for chave, texto, lin, col in opcoes:
            var = tk.BooleanVar(value=bool(self.cfg.get(chave)))
            ttk.Checkbutton(ini, text=texto, variable=var,
                            command=lambda k=chave, v=var: self._alterar_config(lambda c: c.__setitem__(k, v.get()))
                            ).grid(row=lin, column=col, sticky="w", padx=(0, 30), pady=1)
            self.var_opcoes[chave] = var
        self.var_windows = tk.BooleanVar(value=inicia_com_windows())
        ttk.Checkbutton(ini, text="Iniciar com o Windows", variable=self.var_windows,
                        command=self._mudou_inicio_windows).grid(row=2, column=0, sticky="w", pady=1)
        ttk.Label(ini, foreground="#555", text="Dica: marque também “Ligar o bot ao abrir o painel” para o bot "
                  "já ficar online quando o PC ligar.").grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))

        botoes = ttk.Frame(aba)
        botoes.pack(fill="x")
        self.btn_instalar = ttk.Button(botoes, text="Instalar / atualizar componentes", command=self._instalar)
        self.btn_instalar.pack(side="left")
        ttk.Button(botoes, text="Convidar o bot para um servidor", command=self._convidar).pack(side="left", padx=6)
        ttk.Button(botoes, text="Criar atalhos (Menu Iniciar e Área de Trabalho)", command=self._criar_atalho).pack(side="left")

        ttk.Label(aba, text="Registro").pack(anchor="w", pady=(12, 2))
        quadro = ttk.Frame(aba)
        quadro.pack(fill="both", expand=True)
        self.txt_log = tk.Text(quadro, height=8, wrap="word", font=("Consolas", 9), state="disabled",
                               background="#111", foreground="#ddd")
        barra = ttk.Scrollbar(quadro, command=self.txt_log.yview)
        self.txt_log.configure(yscrollcommand=barra.set)
        self.txt_log.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")

    def _atualizar_status(self):
        def marcar(chave, ok, texto, aviso=False):
            cor = COR_OK if ok else (COR_AVISO if aviso else COR_ERRO)
            self.status[chave].configure(text=("✔ " if ok else "✖ ") + texto, foreground=cor)

        import importlib
        importlib.invalidate_caches()
        faltando = []
        modulos = ["discord", "davey", "yt_dlp", "sounddevice", "numpy", "imageio_ffmpeg", "deno", "pystray", "PIL"]
        if os.name == "nt":
            modulos += ["capture_system_or_process_audio", "psutil"]
        for modulo in modulos:
            try:
                __import__(modulo)
            except Exception:  # noqa: BLE001
                faltando.append(modulo)
        marcar("pacotes", not faltando, "instalados" if not faltando else "faltando: " + ", ".join(faltando))
        ff = comum.caminho_ffmpeg()
        marcar("ffmpeg", bool(ff), "ok" if ff else "não encontrado — clique em Instalar")
        dn = comum.caminho_deno()
        marcar("deno", bool(dn), "ok" if dn else "não encontrado — clique em Instalar")
        token = comum.ler_env().get("DISCORD_TOKEN", "")
        marcar("token", bool(comum.id_do_token(token)),
               "configurado" if comum.id_do_token(token) else "falta colar o token (aba Configurações)")
        for s in ("1", "2"):
            d = self.cfg.get(f"dispositivo_{s}")
            if d:
                marcar(f"disp{s}", True, ("Programa: " if d.get("tipo") == "programa" else "") + d["nome"])
            else:
                marcar(f"disp{s}", False, "nenhum (opcional)", aviso=True)

    def _definir_status(self, texto: str, estado: str):
        cor = {"online": COR_OK, "conectando": COR_AVISO}.get(estado, COR_ERRO)
        self.lbl_bot.configure(text=texto, foreground=cor)
        self._estado = estado
        if self.bandeja:
            try:
                self.bandeja.icon = criar_icone(estado)
                self.bandeja.title = f"{NOME_APP}: {texto}"
                self.bandeja.update_menu()
            except Exception:  # noqa: BLE001
                pass

    def _drenar_log(self):
        try:
            while True:
                self.acoes.get_nowait()()
        except queue.Empty:
            pass
        linhas = []
        try:
            while True:
                linhas.append(self.fila_log.get_nowait())
        except queue.Empty:
            pass
        if linhas:
            self.txt_log.configure(state="normal")
            for linha in linhas:
                self.txt_log.insert("end", linha + "\n")
                if "Conectado como" in linha:
                    nome = linha.split("Conectado como", 1)[1].split("(")[0].strip()
                    self._definir_status(f"Bot online: {nome}", "online")
            excesso = int(self.txt_log.index("end-1c").split(".")[0]) - 2000
            if excesso > 0:
                self.txt_log.delete("1.0", f"{excesso}.0")
            self.txt_log.see("end")
            self.txt_log.configure(state="disabled")
        if self.proc and self.proc.poll() is not None:
            codigo = self.proc.returncode
            self.proc = None
            self.btn_ligar.configure(text="▶  Ligar bot")
            if self._parando or codigo == 0:
                self._definir_status("Bot desligado", "desligado")
            elif codigo == 2:  # erro de configuração (token, intent): religar não adianta
                self._definir_status("Bot parou: veja o registro", "desligado")
                self._mostrar()
            elif self.cfg.get("religar_se_cair", True):
                self._definir_status("Bot caiu, religando em 15 s...", "conectando")
                self.log("O bot parou inesperadamente. Tentando de novo em 15 segundos…")
                self._reinicio = self.after(15000, self._religar)
            else:
                self._definir_status(f"Bot parou (código {codigo})", "desligado")
        self.after(150, self._drenar_log)

    # ------------------------------------------------------------- bot
    def _ligar_desligar(self):
        if self._reinicio:  # estava esperando para religar: o clique cancela
            self.after_cancel(self._reinicio)
            self._reinicio = None
            self._parando = True
            self._definir_status("Bot desligado", "desligado")
        elif self.proc:
            self._parar_bot()
        else:
            self._iniciar_bot()

    def _iniciar_bot(self):
        if self.ocupado:
            return
        if not comum.id_do_token(comum.ler_env().get("DISCORD_TOKEN", "")):
            messagebox.showinfo("Falta o token", "Cole o token do bot na aba Configurações e clique em Salvar.")
            self.abas.select(2)
            return
        # Atualiza o yt-dlp a cada 3 dias (o YouTube muda com frequência)
        if time.time() - float(self.cfg.get("ytdlp_atualizado_em", 0)) > 3 * 86400:
            self._rodar_pip(["install", "-U", "yt-dlp[default,curl-cffi]", "yt-dlp-ejs"],
                            "Atualizando o yt-dlp antes de ligar…", depois=self._iniciar_bot_agora, marcar_ytdlp=True)
        else:
            self._iniciar_bot_agora()

    def _iniciar_bot_agora(self, renovado=False):
        if not renovado and self.cfg.get("youtube_login") == "perfil_bot":
            self._definir_status("Preparando...", "conectando")

            def trabalho():
                self._renovar_login_se_preciso()
                self._na_tk(lambda: self._iniciar_bot_agora(renovado=True))
            threading.Thread(target=trabalho, daemon=True).start()
            return
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        self.log("— Ligando o bot —")
        self.proc = subprocess.Popen([PY, "-u", "bot.py"], cwd=PASTA, env=env,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", errors="replace",
                                     creationflags=NOVA_JANELA_OCULTA)
        threading.Thread(target=self._ler_saida, args=(self.proc,), daemon=True).start()
        self._parando = False
        self.btn_ligar.configure(text="■  Desligar bot")
        self._definir_status("Conectando...", "conectando")

    def _religar(self):
        self._reinicio = None
        if not self.proc and not self._parando:
            self._iniciar_bot_agora()

    def _ler_saida(self, proc):
        for linha in proc.stdout:
            self.log(linha)

    def _parar_bot(self):
        if not self.proc:
            return
        self._parando = True
        self.log("— Desligando o bot —")
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()

    # ------------------------------------------------------------- instalar
    def _instalar(self):
        if self.proc:
            if not messagebox.askyesno("Bot ligado", "Para atualizar, o bot precisa ser desligado. Desligar agora?"):
                return
            self._parar_bot()
        self._rodar_pip(["install", "-U", "-r", "requirements.txt"],
                        "Instalando/atualizando componentes…", marcar_ytdlp=True)

    def _rodar_pip(self, args, mensagem, depois=None, marcar_ytdlp=False):
        self.ocupado = True
        self.btn_instalar.configure(state="disabled")
        self.btn_ligar.configure(state="disabled")
        self.log(mensagem)

        def trabalho():
            ok = False
            try:
                proc = subprocess.Popen([PY, "-m", "pip", *args, "--disable-pip-version-check"], cwd=PASTA,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace", creationflags=NOVA_JANELA_OCULTA)
                for linha in proc.stdout:
                    if linha.strip() and not linha.startswith("Requirement already satisfied"):
                        self.log(linha)
                ok = proc.wait() == 0
            except Exception as e:  # noqa: BLE001
                self.log(f"Erro: {e}")
            self.after(0, lambda: self._fim_pip(ok, depois, marcar_ytdlp))

        threading.Thread(target=trabalho, daemon=True).start()

    def _fim_pip(self, ok, depois, marcar_ytdlp):
        self.ocupado = False
        self.btn_instalar.configure(state="normal")
        self.btn_ligar.configure(state="normal")
        self.log("✔ Pronto." if ok else "✖ A instalação falhou (veja acima). Confira sua internet e tente de novo.")
        if ok and marcar_ytdlp:
            self._alterar_config(lambda c: c.__setitem__("ytdlp_atualizado_em", time.time()))
        self._atualizar_status()
        self._carregar_dispositivos()
        if depois and (ok or comum.caminho_ffmpeg()):
            depois()

    # ------------------------------------------------------------- extras
    def _convidar(self):
        link = comum.link_convite(comum.ler_env().get("DISCORD_TOKEN", ""))
        if not link:
            messagebox.showinfo("Falta o token", "Cole o token do bot na aba Configurações primeiro.")
            self.abas.select(2)
            return
        self.clipboard_clear()
        self.clipboard_append(link)
        webbrowser.open(link)
        self.log("Link de convite aberto no navegador (e copiado).")

    def _criar_atalho(self):
        if os.name != "nt":
            return
        try:
            for pasta in pastas_atalhos()[:2]:
                if pasta.exists():
                    criar_atalho(pasta / NOME_ATALHO)
            messagebox.showinfo("Atalhos criados", f"Atalhos “{NOME_APP}” criados no Menu Iniciar e na "
                                "Área de Trabalho. Para fixar na barra de tarefas: com o painel aberto, clique "
                                "com o botão direito no ícone dele na barra → Fixar na barra de tarefas.")
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Erro", f"Não consegui criar os atalhos: {e}")

    # =========================================================== DISPOSITIVOS
    def _aba_dispositivos(self):
        aba = ttk.Frame(self.abas, padding=12)
        self.abas.add(aba, text="  Dispositivos  ")
        ttk.Label(aba, text="Escolha até 2 fontes de som: dispositivos (microfone, cabos virtuais) ou "
                            "[Programa] — o som de um app só, como o navegador, sem precisar de cabo. "
                            "O bot mistura os dois e transmite na call. Vale na hora, mesmo com o bot ligado.",
                  wraplength=760).pack(anchor="w")

        self.var_combo: dict[str, tk.StringVar] = {}
        self.var_vol: dict[str, tk.IntVar] = {}
        self.lbl_vol: dict[str, ttk.Label] = {}
        self.barra: dict[str, ttk.Progressbar] = {}
        self.combos: dict[str, ttk.Combobox] = {}
        for s in ("1", "2"):
            q = ttk.LabelFrame(aba, text=f"Dispositivo {s}", padding=10)
            q.pack(fill="x", pady=8)
            self.var_combo[s] = tk.StringVar()
            cb = ttk.Combobox(q, textvariable=self.var_combo[s], state="readonly", width=80)
            cb.grid(row=0, column=0, columnspan=3, sticky="we")
            cb.bind("<<ComboboxSelected>>", lambda e, s=s: self._escolheu_dispositivo(s))
            self.combos[s] = cb
            ttk.Label(q, text="Volume").grid(row=1, column=0, sticky="w", pady=(8, 0))
            self.var_vol[s] = tk.IntVar(value=int(self.cfg["volumes"].get(s, 100)))
            ttk.Scale(q, from_=0, to=200, variable=self.var_vol[s], orient="horizontal",
                      command=lambda v, s=s: self._mudou_volume(s)).grid(row=1, column=1, sticky="we", pady=(8, 0))
            self.lbl_vol[s] = ttk.Label(q, text=f"{self.var_vol[s].get()}%", width=5)
            self.lbl_vol[s].grid(row=1, column=2, sticky="w", pady=(8, 0))
            ttk.Label(q, text="Sinal").grid(row=2, column=0, sticky="w", pady=(6, 0))
            self.barra[s] = ttk.Progressbar(q, maximum=100, mode="determinate")
            self.barra[s].grid(row=2, column=1, columnspan=2, sticky="we", pady=(6, 0))
            q.columnconfigure(1, weight=1)

        vm = ttk.LabelFrame(aba, text="Volume das músicas (!tocar)", padding=10)
        vm.pack(fill="x", pady=8)
        self.var_vol["musica"] = tk.IntVar(value=int(self.cfg["volumes"].get("musica", 60)))
        ttk.Scale(vm, from_=0, to=200, variable=self.var_vol["musica"], orient="horizontal",
                  command=lambda v: self._mudou_volume("musica")).pack(side="left", fill="x", expand=True)
        self.lbl_vol["musica"] = ttk.Label(vm, text=f"{self.var_vol['musica'].get()}%", width=5)
        self.lbl_vol["musica"].pack(side="left", padx=6)

        rod = ttk.Frame(aba)
        rod.pack(fill="x", pady=4)
        ttk.Button(rod, text="Atualizar lista", command=lambda: self._carregar_dispositivos(recarregar=True)).pack(side="left")
        self.var_todas = tk.BooleanVar(value=False)
        ttk.Checkbutton(rod, text="Mostrar todas as APIs (MME, DirectSound…)", variable=self.var_todas,
                        command=self._carregar_dispositivos).pack(side="left", padx=10)
        rod2 = ttk.Frame(aba)
        rod2.pack(fill="x", pady=4)
        ttk.Button(rod2, text="Abrir Mixer de volume", command=lambda: self._abrir("ms-settings:apps-volume")).pack(side="left")
        ttk.Button(rod2, text="Abrir Som do Windows", command=lambda: self._abrir("mmsys.cpl")).pack(side="left", padx=6)
        ttk.Button(rod2, text="Baixar VB-Cable", command=lambda: webbrowser.open("https://vb-audio.com/Cable/")).pack(side="left")

        ttk.Label(aba, foreground="#555", wraplength=760, text=(
            "Programa não aparece na lista? Deixe algo tocando nele (um vídeo no navegador, por exemplo) e clique "
            "em “Atualizar lista”. Capturar programas exige Windows 10 versão 2004 ou mais novo. "
            "A barra “Sinal” mexe quando há som.")
        ).pack(anchor="w", pady=(8, 0))
        self.after(200, self._carregar_dispositivos)

    def _abrir(self, alvo):
        try:
            os.startfile(alvo)  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Erro", str(e))

    @staticmethod
    def _rotulo(e: dict) -> str:
        if e.get("tipo") == "programa":
            return f"[Programa] {e['nome']}   ({e['exe']})"
        return f"{e['nome']}   ({e['api']})"

    def _carregar_dispositivos(self, recarregar=False):
        try:
            if recarregar:
                for s in ("1", "2"):
                    self._trocar_medidor(s, None)
                comum.recarregar_lista_dispositivos()
            todas = comum.listar_entradas()
        except Exception as e:  # noqa: BLE001
            self.log(f"Não consegui listar os dispositivos: {e}")
            return
        if not self.var_todas.get():
            apis = {e["api"] for e in todas}
            preferida = next((a for a in comum.PRIORIDADE_API if a in apis), None)
            self.entradas = [e for e in todas if e["api"] == preferida] if preferida else todas
        else:
            self.entradas = todas
        try:
            programas = comum.listar_programas()
        except Exception as e:  # noqa: BLE001
            programas = []
            self.log(f"Não consegui listar os programas com som: {e}")
        self.entradas = self.entradas + programas
        rotulos = ["(nenhum)"] + [self._rotulo(e) for e in self.entradas]
        for s in ("1", "2"):
            self.combos[s]["values"] = rotulos
            salvo = self.cfg.get(f"dispositivo_{s}")
            if not salvo:
                self.var_combo[s].set("(nenhum)")
                self._trocar_medidor(s, None)
                continue
            if salvo.get("tipo") == "programa":
                prog = next((e for e in programas if e["exe"].lower() == salvo["exe"].lower()), None) or \
                    {"tipo": "programa", "exe": salvo["exe"], "nome": salvo.get("nome") or salvo["exe"]}
                if prog not in self.entradas:
                    self.entradas.append(prog)
                    self.combos[s]["values"] = list(self.combos[s]["values"]) + [self._rotulo(prog)]
                self.var_combo[s].set(self._rotulo(prog))
                self._trocar_medidor(s, prog)
                continue
            info = next((e for e in todas if e["nome"] == salvo["nome"] and e["api"] == salvo.get("api")), None) \
                or comum.resolver_dispositivo(salvo["nome"], salvo.get("api"))
            if info:
                if info not in self.entradas:
                    self.entradas.append(info)
                    self.combos[s]["values"] = list(self.combos[s]["values"]) + [self._rotulo(info)]
                self.var_combo[s].set(self._rotulo(info))
                self._trocar_medidor(s, info)
            else:
                self.var_combo[s].set(f"{salvo['nome']}   (não encontrado — está conectado?)")
                self._trocar_medidor(s, None)
        self._atualizar_status()

    def _escolheu_dispositivo(self, s):
        rotulo = self.var_combo[s].get()
        info = next((e for e in self.entradas if self._rotulo(e) == rotulo), None)
        if info and info.get("tipo") == "programa":
            valor = {"tipo": "programa", "exe": info["exe"], "nome": info["nome"]}
        else:
            valor = {"nome": info["nome"], "api": info["api"]} if info else None
        self._alterar_config(lambda c: c.__setitem__(f"dispositivo_{s}", valor))
        self._trocar_medidor(s, info)
        self.log(f"Dispositivo {s}: {info['nome'] if info else 'nenhum'}")
        self._atualizar_status()

    def _trocar_medidor(self, s, info):
        antigo = self.medidores.get(s)
        if antigo:
            antigo.fechar()
        self.medidores[s] = None
        if info:
            try:
                self.medidores[s] = MedidorPrograma(info["exe"]) if info.get("tipo") == "programa" \
                    else MedidorNivel(info)
            except Exception as e:  # noqa: BLE001
                self.log(f"Dispositivo {s}: não consegui abrir para medir o sinal ({e}).")

    def _atualizar_medidores(self):
        for s, m in self.medidores.items():
            self.barra[s]["value"] = m.ler_nivel() if m else 0
        self.after(80, self._atualizar_medidores)

    def _mudou_volume(self, s):
        valor = int(float(self.var_vol[s].get()))
        self.lbl_vol[s].configure(text=f"{valor}%")
        if self._agendado_volume:
            self.after_cancel(self._agendado_volume)
        self._agendado_volume = self.after(400, self._salvar_volumes)

    def _salvar_volumes(self):
        self._agendado_volume = None
        valores = {k: int(float(v.get())) for k, v in self.var_vol.items()}
        self._alterar_config(lambda c: c["volumes"].update(valores))

    # ========================================================= CONFIGURAÇÕES
    def _aba_config(self):
        aba = ttk.Frame(self.abas, padding=12)
        self.abas.add(aba, text="  Configurações  ")
        ttk.Button(aba, text="Salvar", style="Grande.TButton",
                   command=self._salvar_config_aba).pack(side="bottom", anchor="e", pady=(8, 0))

        q = ttk.LabelFrame(aba, text="Bot do Discord", padding=10)
        q.pack(fill="x")
        ttk.Label(q, text="Token do bot").grid(row=0, column=0, sticky="w")
        self.var_token = tk.StringVar(value=self.env.get("DISCORD_TOKEN", ""))
        self.ent_token = ttk.Entry(q, textvariable=self.var_token, show="•", width=70)
        self.ent_token.grid(row=0, column=1, sticky="we", padx=6)
        self.var_ver = tk.BooleanVar()
        ttk.Checkbutton(q, text="mostrar", variable=self.var_ver,
                        command=lambda: self.ent_token.configure(show="" if self.var_ver.get() else "•")
                        ).grid(row=0, column=2)
        ttk.Button(q, text="Abrir o Discord Developer Portal",
                   command=lambda: webbrowser.open("https://discord.com/developers/applications")
                   ).grid(row=1, column=1, sticky="w", padx=6, pady=(6, 0))
        ttk.Label(q, foreground="#555", wraplength=700, text=(
            "No portal: crie uma aplicação → aba Bot → Reset Token (copie e cole aqui) e ative "
            "“Message Content Intent”. Depois use “Convidar o bot para um servidor” na aba Início.")
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        q.columnconfigure(1, weight=1)

        q2 = ttk.LabelFrame(aba, text="Comandos no chat", padding=10)
        q2.pack(fill="x", pady=8)
        ttk.Label(q2, text="Prefixo").grid(row=0, column=0, sticky="w")
        self.var_prefixo = tk.StringVar(value=self.cfg.get("prefixo", "!"))
        ttk.Entry(q2, textvariable=self.var_prefixo, width=6).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(q2, text="Canais de comandos (IDs)").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.var_canais = tk.StringVar(value=", ".join(str(c) for c in self.cfg.get("canais_comandos", [])))
        ttk.Entry(q2, textvariable=self.var_canais, width=60).grid(row=1, column=1, sticky="we", padx=6, pady=(6, 0))
        ttk.Label(q2, foreground="#555", wraplength=700, text=(
            "Vazio = qualquer canal. Mais fácil: digite !canal no chat que você quer usar.")
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        q2.columnconfigure(1, weight=1)

        q3 = ttk.LabelFrame(aba, text="Spotify (opcional)", padding=10)
        q3.pack(fill="x")
        ttk.Label(q3, text="Client ID").grid(row=0, column=0, sticky="w")
        self.var_sp_id = tk.StringVar(value=self.env.get("SPOTIFY_CLIENT_ID", ""))
        ttk.Entry(q3, textvariable=self.var_sp_id, width=50).grid(row=0, column=1, sticky="we", padx=6)
        ttk.Label(q3, text="Client Secret").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.var_sp_secret = tk.StringVar(value=self.env.get("SPOTIFY_CLIENT_SECRET", ""))
        ttk.Entry(q3, textvariable=self.var_sp_secret, width=50, show="•").grid(row=1, column=1, sticky="we", padx=6, pady=(6, 0))
        ttk.Label(q3, foreground="#555", wraplength=700, text=(
            "Sem isso os links do Spotify funcionam do mesmo jeito.")).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        q3.columnconfigure(1, weight=1)

        q4 = ttk.LabelFrame(aba, text="Login do YouTube (resolve o erro “Sign in to confirm you’re not a bot”)", padding=10)
        q4.pack(fill="x", pady=(10, 0))
        self.navegadores = comum.encontrar_navegadores()
        # cada opção: rótulo -> (navegador, pasta do perfil ou "" = perfil novo só do bot)
        self.fontes_login: dict[str, tuple[str, str]] = {}
        for nav in self.navegadores:
            for perfil in comum.listar_perfis(nav):
                extra = f" ({perfil['email']})" if perfil["email"] else ""
                self.fontes_login[f"{nav}: {perfil['nome']}{extra}"] = (nav, perfil["pasta"])
            self.fontes_login[f"{nav}: perfil novo, só do bot"] = (nav, "")
        atual = (self.cfg.get("youtube_navegador", ""), self.cfg.get("youtube_perfil", ""))
        preferido = next((k for k, v in self.fontes_login.items() if v == atual), next(iter(self.fontes_login), ""))
        ttk.Label(q4, text="Entrar com").grid(row=0, column=0, sticky="w")
        self.var_nav = tk.StringVar(value=preferido)
        cb_nav = ttk.Combobox(q4, textvariable=self.var_nav, values=list(self.fontes_login), state="readonly", width=44)
        cb_nav.grid(row=0, column=1, sticky="w", padx=6)
        cb_nav.bind("<<ComboboxSelected>>", lambda e: self._ajustar_botao_entrar())
        self.btn_entrar = ttk.Button(q4, text="Entrar no YouTube…", command=self._entrar_youtube)
        self.btn_entrar.grid(row=0, column=2, sticky="w")
        self.btn_testar = ttk.Button(q4, text="Testar", command=self._testar_youtube)
        self.btn_testar.grid(row=0, column=3, sticky="w", padx=6)
        self.lbl_login = ttk.Label(q4, text="")
        self.lbl_login.grid(row=1, column=0, columnspan=4, sticky="w", pady=(6, 0))
        ttk.Label(q4, foreground="#555", wraplength=700, text=(
            "Perfil que você já usa: feche o navegador e clique em “Usar este perfil” — o painel copia o login do "
            "YouTube dele. Perfil novo: abre uma janela só do bot; entre na conta e FECHE a janela.")
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))

        outro = ttk.Frame(q4)
        outro.grid(row=3, column=0, columnspan=4, sticky="we", pady=(8, 0))
        self.opcoes_login = {"Login feito pelo painel": "perfil_bot", "Não usar": "nenhum",
                             "Arquivo cookies.txt": "arquivo", "Cookies do Firefox": "firefox"}
        ttk.Label(outro, text="Usar:").pack(side="left")
        atual = self.cfg.get("youtube_login", "nenhum")
        self.var_login = tk.StringVar(value=next((k for k, v in self.opcoes_login.items() if v == atual), "Não usar"))
        cb = ttk.Combobox(outro, textvariable=self.var_login, values=list(self.opcoes_login), state="readonly", width=24)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._salvar_login())
        self.var_cookies = tk.StringVar(value=self.cfg.get("youtube_cookies_arquivo") or str(PASTA / "cookies.txt"))
        ttk.Button(outro, text="Escolher cookies.txt…", command=self._escolher_cookies).pack(side="left")
        self._ajustar_botao_entrar()
        self._atualizar_login_label()
        q4.columnconfigure(1, weight=1)


    def _atualizar_login_label(self):
        if not self.navegadores:
            self.lbl_login.configure(text="✖ Nenhum Brave, Chrome ou Edge encontrado. Use um arquivo cookies.txt.",
                                     foreground=COR_ERRO)
        elif comum.COOKIES_YOUTUBE.exists():
            quando = time.strftime("%d/%m %H:%M", time.localtime(comum.COOKIES_YOUTUBE.stat().st_mtime))
            origem = next((k for k, v in self.fontes_login.items()
                           if v == (self.cfg.get("youtube_navegador", ""), self.cfg.get("youtube_perfil", ""))), "")
            self.lbl_login.configure(text=f"✔ Login salvo ({quando})" + (f" — de {origem}" if origem else "") + ".",
                                     foreground=COR_OK)
        else:
            self.lbl_login.configure(text="Ainda não entrou no YouTube pelo painel.", foreground=COR_AVISO)

    def _ajustar_botao_entrar(self):
        _, perfil = self.fontes_login.get(self.var_nav.get(), ("", ""))
        if self.btn_entrar.instate(["!disabled"]):
            self.btn_entrar.configure(text="Usar este perfil" if perfil else "Entrar no YouTube…")

    def _entrar_youtube(self):
        nome, perfil = self.fontes_login.get(self.var_nav.get(), ("", ""))
        exe = self.navegadores.get(nome)
        if not exe:
            messagebox.showerror("YouTube", "Nenhum navegador compatível (Brave, Chrome ou Edge) foi encontrado.")
            return

        def mudar(c):
            c["youtube_navegador"], c["youtube_perfil"] = nome, perfil
        self._alterar_config(mudar)
        if perfil:
            self._usar_perfil_existente(nome, exe, perfil)
            return
        try:
            proc = comum.abrir_login_youtube(exe)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("YouTube", f"Não consegui abrir o {nome}: {e}")
            return
        self.btn_entrar.configure(state="disabled", text="Aguardando você fechar…")
        self.lbl_login.configure(text=f"Entre na sua conta na janela do {nome} que abriu e depois FECHE essa janela.",
                                 foreground=COR_AVISO)
        self.log(f"Janela de login do YouTube aberta no {nome}. Entre na conta e feche a janela.")

        def esperar():
            proc.wait()
            time.sleep(1.5)  # dá tempo de o navegador terminar de gravar
            try:
                n = comum.exportar_cookies_youtube(exe)
                self._na_tk(lambda: self._fim_login(True, f"{n} cookies"))
            except Exception as e:  # noqa: BLE001
                self._na_tk(lambda e=e: self._fim_login(False, str(e)))

        threading.Thread(target=esperar, daemon=True).start()

    def _usar_perfil_existente(self, nome, exe, perfil):
        self.btn_entrar.configure(state="disabled", text="Copiando o login…")
        self.log(f"Copiando o login do YouTube do perfil “{self.var_nav.get()}”…")

        def trabalho():
            try:
                n = comum.exportar_cookies_de_perfil(nome, exe, perfil)
                self._na_tk(lambda: self._fim_login(True, f"{n} cookies"))
            except comum.NavegadorAberto:
                self._na_tk(lambda: self._navegador_aberto(nome, exe, perfil))
            except comum.FalhaCopiaPerfil as e:
                self._na_tk(lambda e=e: self._oferecer_perfil_novo(nome, str(e)))
            except Exception as e:  # noqa: BLE001
                self._na_tk(lambda e=e: self._fim_login(False, str(e)))

        threading.Thread(target=trabalho, daemon=True).start()

    def _oferecer_perfil_novo(self, nome, motivo):
        self.btn_entrar.configure(state="normal")
        self._ajustar_botao_entrar()
        self._atualizar_login_label()
        self.log(f"✖ Não deu para usar esse perfil: {motivo}")
        if messagebox.askyesno(
                "YouTube",
                f"Não deu para usar esse perfil: {motivo}\n\nQuer usar um perfil novo, só do bot? Abre uma janela "
                f"do {nome}; você entra na conta do Google e fecha a janela. É feito uma vez só."):
            rotulo = next((k for k, v in self.fontes_login.items() if v == (nome, "")), None)
            if rotulo:
                self.var_nav.set(rotulo)
                self._ajustar_botao_entrar()
                self._entrar_youtube()

    def _navegador_aberto(self, nome, exe, perfil):
        self.btn_entrar.configure(state="normal")
        self._ajustar_botao_entrar()
        if messagebox.askretrycancel(
                "Feche o navegador",
                f"O {nome} está aberto e trava o arquivo de login.\n\nFeche TODAS as janelas do {nome} "
                f"(confira também a bandeja, perto do relógio) e clique em Tentar novamente.\n\n"
                f"Depois de copiar, pode abrir o {nome} de novo normalmente."):
            self._usar_perfil_existente(nome, exe, perfil)

    def _fim_login(self, ok, detalhe):
        self.btn_entrar.configure(state="normal")
        self._ajustar_botao_entrar()
        self._atualizar_login_label()
        if ok:
            self.var_login.set("Login feito pelo painel")
            self._salvar_login()
            self.log(f"✔ Login do YouTube salvo ({detalhe}). Testando…")
            self._testar_youtube()
        else:
            self.log(f"✖ Não consegui salvar o login: {detalhe}")
            messagebox.showerror("YouTube", f"Não consegui salvar o login: {detalhe}")

    def _renovar_login_se_preciso(self):
        """Antes de ligar o bot, pega de novo os cookies do perfil (o YouTube troca eles com o tempo)."""
        exe = self.navegadores.get(self.cfg.get("youtube_navegador", ""))
        if self.cfg.get("youtube_login") != "perfil_bot" or not exe:
            return
        if not self.cfg.get("youtube_perfil") and not comum.PERFIL_YOUTUBE.exists():
            return
        if comum.COOKIES_YOUTUBE.exists() and time.time() - comum.COOKIES_YOUTUBE.stat().st_mtime < 6 * 3600:
            return
        try:
            perfil = self.cfg.get("youtube_perfil", "")
            if perfil:
                comum.exportar_cookies_de_perfil(self.cfg["youtube_navegador"], exe, perfil)
            else:
                comum.exportar_cookies_youtube(exe)
            self.log("Login do YouTube renovado.")
        except comum.NavegadorAberto:
            self.log("Login do YouTube não renovado agora (o navegador está aberto); usando o salvo.")
        except Exception as e:  # noqa: BLE001
            self.log(f"Não consegui renovar o login do YouTube ({e}); usando o salvo.")

    def _salvar_login(self):
        modo = self.opcoes_login.get(self.var_login.get(), "nenhum")
        arquivo = self.var_cookies.get().strip()

        def mudar(c):
            c["youtube_login"] = modo
            c["youtube_cookies_arquivo"] = "" if Path(arquivo) == PASTA / "cookies.txt" else arquivo
        self._alterar_config(mudar)
        self.log(f"Login do YouTube: {self.var_login.get()}")
        if modo == "arquivo" and not Path(arquivo).exists():
            self.log(f"Atenção: o arquivo {arquivo} não existe ainda.")

    def _escolher_cookies(self):
        caminho = filedialog.askopenfilename(title="Escolha o cookies.txt",
                                             filetypes=[("cookies.txt", "*.txt"), ("Todos os arquivos", "*.*")])
        if caminho:
            self.var_cookies.set(caminho)
            self.var_login.set("Arquivo cookies.txt")
            self._salvar_login()

    def _testar_youtube(self):
        self._salvar_login()
        self.btn_testar.configure(state="disabled", text="Testando…")
        args = comum.args_login_youtube(self.cfg)
        self.log("Testando o YouTube" + (" com login…" if args else " sem login…"))

        def trabalho():
            env = os.environ.copy()
            comum.preparar_path()
            env["PATH"] = os.environ["PATH"]
            try:
                r = subprocess.run([PY, "-m", "yt_dlp", "--simulate", "--no-warnings", "--force-ipv4",
                                    "-f", "bestaudio/best", *args, comum.VIDEO_TESTE],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace",
                                   timeout=90, env=env, creationflags=NOVA_JANELA_OCULTA)
                ok, saida = r.returncode == 0, (r.stderr or r.stdout).strip()
            except Exception as e:  # noqa: BLE001
                ok, saida = False, str(e)
            self._na_tk(lambda: self._fim_teste(ok, saida))

        threading.Thread(target=trabalho, daemon=True).start()

    def _fim_teste(self, ok, saida):
        self.btn_testar.configure(state="normal", text="Testar")
        if ok:
            self.log("✔ YouTube funcionando.")
            messagebox.showinfo("YouTube", "Funcionou! O bot consegue tocar do YouTube.")
        else:
            ultima = [l for l in saida.splitlines() if l.strip()][-1:] or [saida]
            motivo = comum.motivo_amigavel(ultima[0])
            self.log(f"✖ Teste do YouTube falhou: {ultima[0]}")
            messagebox.showerror("YouTube", f"Não funcionou: {motivo}\n\nDetalhe: {ultima[0][:300]}")

    def _salvar_config_aba(self):
        import re
        token = self.var_token.get().strip()
        if token and not comum.id_do_token(token):
            if not messagebox.askyesno("Token estranho", "Esse token não parece um token de bot do Discord. Salvar mesmo assim?"):
                return
        prefixo = self.var_prefixo.get().strip() or "!"
        if len(prefixo) > 5 or " " in prefixo:
            messagebox.showerror("Prefixo", "Use um prefixo de até 5 caracteres, sem espaços.")
            return
        canais = [int(c) for c in re.findall(r"\d{15,}", self.var_canais.get())]
        token_mudou = token != comum.ler_env().get("DISCORD_TOKEN", "")
        sp_mudou = (self.var_sp_id.get().strip(), self.var_sp_secret.get().strip()) != (
            comum.ler_env().get("SPOTIFY_CLIENT_ID", ""), comum.ler_env().get("SPOTIFY_CLIENT_SECRET", ""))
        comum.salvar_env({"DISCORD_TOKEN": token,
                          "SPOTIFY_CLIENT_ID": self.var_sp_id.get(),
                          "SPOTIFY_CLIENT_SECRET": self.var_sp_secret.get()})

        def mudar(c):
            c["prefixo"] = prefixo
            c["canais_comandos"] = canais
        self._alterar_config(mudar)
        self.var_canais.set(", ".join(str(c) for c in canais))
        self._atualizar_status()
        self.log("Configurações salvas.")
        if self.proc and (token_mudou or sp_mudou):
            if messagebox.askyesno("Religar o bot?", "O token/Spotify mudou. Religar o bot agora para aplicar?"):
                self._parar_bot()
                self.after(1500, self._iniciar_bot_agora)
        else:
            messagebox.showinfo("Salvo", "Configurações salvas.")

    # ============================================================== COMANDOS
    def _aba_comandos(self):
        aba = ttk.Frame(self.abas, padding=12)
        self.abas.add(aba, text="  Comandos  ")
        ttk.Label(aba, wraplength=760, text=(
            "Escreva os nomes de cada comando separados por vírgula (sem o prefixo). O primeiro é o principal e "
            "os outros são apelidos. Ex.: “musica, m” → !musica e !m. Vale na hora, mesmo com o bot ligado.")
        ).pack(anchor="w")

        externo = ttk.Frame(aba)
        externo.pack(fill="both", expand=True, pady=8)
        canvas = tk.Canvas(externo, highlightthickness=0)
        barra = ttk.Scrollbar(externo, orient="vertical", command=canvas.yview)
        grade = ttk.Frame(canvas)
        grade.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=grade, anchor="nw")
        canvas.configure(yscrollcommand=barra.set)
        canvas.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units")
                        if self.abas.index("current") == 3 else None)

        self.var_cmd: dict[str, tk.StringVar] = {}
        for i, (chave, (padrao, desc, uso)) in enumerate(comum.COMANDOS_PADRAO.items()):
            ttk.Label(grade, text=chave, font=("Segoe UI", 9, "bold")).grid(row=i, column=0, sticky="w", pady=3)
            var = tk.StringVar()
            ttk.Entry(grade, textvariable=var, width=30).grid(row=i, column=1, sticky="w", padx=8)
            ttk.Label(grade, text=desc, foreground="#555").grid(row=i, column=2, sticky="w")
            self.var_cmd[chave] = var
        self._preencher_comandos()

        rod = ttk.Frame(aba)
        rod.pack(fill="x")
        ttk.Button(rod, text="Restaurar padrões", command=self._restaurar_comandos).pack(side="left")
        ttk.Button(rod, text="Salvar comandos", style="Grande.TButton", command=self._salvar_comandos).pack(side="right")

    def _preencher_comandos(self):
        if not hasattr(self, "var_cmd"):
            return
        for chave, var in self.var_cmd.items():
            nomes = self.cfg["comandos"].get(chave) or comum.COMANDOS_PADRAO[chave][0]
            var.set(", ".join(nomes))

    def _restaurar_comandos(self):
        for chave, var in self.var_cmd.items():
            var.set(", ".join(comum.COMANDOS_PADRAO[chave][0]))

    def _salvar_comandos(self):
        prefixo = self.cfg.get("prefixo", "!")
        novos, vistos, erros = {}, {}, []
        for chave, var in self.var_cmd.items():
            nomes = [n.strip().lower().lstrip(prefixo) for n in var.get().split(",") if n.strip()]
            if not nomes:
                erros.append(f"“{chave}” precisa de pelo menos um nome.")
            for n in nomes:
                if not comum.RE_NOME_COMANDO.fullmatch(n):
                    erros.append(f"“{n}” não é um nome válido (use letras, números, _ ou -, sem espaços).")
                elif n in vistos and vistos[n] != chave:
                    erros.append(f"“{n}” está em “{vistos[n]}” e em “{chave}”.")
                vistos.setdefault(n, chave)
            novos[chave] = nomes
        if erros:
            messagebox.showerror("Corrija os comandos", "\n".join(dict.fromkeys(erros)))
            return
        self._alterar_config(lambda c: c["comandos"].update(novos))
        self.log("Nomes dos comandos salvos.")
        messagebox.showinfo("Salvo", f"Comandos salvos. Ex.: {prefixo}{novos['tocar'][0]} Sweet Child O' Mine")

    # ================================================================ geral
    def _ao_abrir(self):
        self._atualizar_status()
        if self.var_windows.get():
            try:  # mantém o caminho certo mesmo se a pasta do bot mudou de lugar
                definir_inicio_windows(True)
            except OSError:
                pass
        minimizado = self.cfg.get("iniciar_minimizado") or "--minimizado" in sys.argv
        token_ok = comum.id_do_token(comum.ler_env().get("DISCORD_TOKEN", ""))
        if minimizado and self.bandeja and token_ok:
            self._esconder(avisar=False)
        faltando = self.status["pacotes"].cget("text").startswith("✖") or not comum.caminho_deno()
        if faltando:
            self.log("Faltam componentes. Instalando automaticamente…")
            self._instalar()
        elif self.cfg.get("ligar_ao_abrir") and token_ok:
            if "--windows" in sys.argv:
                self.log("Aguardando 10 s a internet do Windows ficar pronta…")
                self.after(10000, self._iniciar_bot)
            else:
                self._iniciar_bot()
        if not token_ok:
            self.log("Bem-vindo! Comece colando o token do bot na aba Configurações.")

    def _mudou_inicio_windows(self):
        try:
            definir_inicio_windows(self.var_windows.get())
            self.log("Vai iniciar junto com o Windows." if self.var_windows.get()
                     else "Não vai mais iniciar com o Windows.")
        except OSError as e:
            self.var_windows.set(inicia_com_windows())
            messagebox.showerror("Erro", f"Não consegui mudar a inicialização: {e}")

    # ---------------------------------------------------------------- bandeja
    def _na_tk(self, funcao):
        """Chamado de outra thread: pede para a janela executar."""
        self.acoes.put(funcao)

    def _iniciar_bandeja(self):
        try:
            import pystray
            from PIL import ImageTk
            self._icone_janela = ImageTk.PhotoImage(criar_icone("online"))
            self.iconphoto(True, self._icone_janela)
            if os.name == "nt" and ICONE.exists():
                self.iconbitmap(default=str(ICONE))
        except Exception as e:  # noqa: BLE001
            self.log(f"Ícone da bandeja indisponível ({e}). Clique em Instalar / atualizar componentes.")
            return
        menu = pystray.Menu(
            pystray.MenuItem("Abrir painel", lambda i, it: self._na_tk(self._mostrar), default=True),
            pystray.MenuItem(lambda it: "Desligar bot" if self._estado != "desligado" else "Ligar bot",
                             lambda i, it: self._na_tk(self._ligar_desligar)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Sair (desliga o bot)", lambda i, it: self._na_tk(self._sair)),
        )
        self.bandeja = pystray.Icon("raimundinho", criar_icone("desligado"), f"{NOME_APP}: desligado", menu)
        threading.Thread(target=self.bandeja.run, daemon=True).start()
        escutar_instancia(lambda: self._na_tk(self._mostrar), lambda: self._na_tk(self._sair))

    def _mostrar(self):
        self.deiconify()
        self.state("normal")
        self.lift()
        self.attributes("-topmost", True)
        self.after(200, lambda: self.attributes("-topmost", False))
        self.focus_force()

    def _esconder(self, avisar=True):
        self.withdraw()
        if avisar and not self._avisou_bandeja and self.bandeja:
            self._avisou_bandeja = True
            try:
                self.bandeja.notify("O painel continua rodando aqui na bandeja. "
                                    "Clique no ícone para abrir.", NOME_APP)
            except Exception:  # noqa: BLE001
                pass

    def _minimizou(self, evento):
        if evento.widget is self and self.bandeja and self.cfg.get("minimizar_na_bandeja", True) \
                and self.state() == "iconic":
            self.after(10, self._esconder)

    def _clicou_fechar(self):
        if self.bandeja and self.cfg.get("minimizar_na_bandeja", True):
            self._esconder()
            return
        if self.proc and not messagebox.askyesno("Fechar", "Fechar o painel também desliga o bot. Continuar?"):
            return
        self._sair()

    def _sair(self):
        if self._reinicio:
            self.after_cancel(self._reinicio)
        self._parar_bot()
        for s in ("1", "2"):
            self._trocar_medidor(s, None)
        if self.bandeja:
            try:
                self.bandeja.stop()
            except Exception:  # noqa: BLE001
                pass
        self.destroy()


def pedir_para_sair() -> bool:
    """Usado pelo instalador: pede ao painel aberto para fechar (e desligar o bot)."""
    try:
        with socket.create_connection(("127.0.0.1", PORTA_INSTANCIA), timeout=1) as c:
            c.settimeout(3)
            c.sendall(b"sair")
            return c.recv(16) == b"ok"
    except OSError:
        return False


def main():
    if "--sair" in sys.argv:
        pedir_para_sair()
        return
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ID_APP)
        except Exception:  # noqa: BLE001
            pass
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
        threading.Thread(target=ajustar_atalhos, daemon=True).start()
        migrar_inicio_antigo()
    if outra_instancia_aberta():
        return  # o painel que já estava aberto aparece no lugar
    Painel().mainloop()


if __name__ == "__main__":
    main()
