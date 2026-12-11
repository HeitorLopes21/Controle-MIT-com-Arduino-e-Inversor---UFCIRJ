# -*- coding: utf-8 -*-
"""
ponte.py - liga o painel (painel_cfw300.html) ao compilador do Arduino.

O navegador sozinho não consegue compilar nem gravar código no Arduino.
Este programa fica rodando no computador e faz isso a pedido do painel:
  - abre o painel no navegador (endereço http://localhost:8765);
  - mostra o código .ino na aba "Arduino" do painel e salva o que você editar;
  - compila e grava no Arduino usando o arduino-cli, que é o mesmo compilador
    que a IDE do Arduino usa por baixo dos panos.

COMO USAR
  Dois cliques em "Abrir painel.bat". Ele liga este programa escondido (sem
  janela), e o painel abre no Chrome (ou no Edge, se não houver Chrome).
  Quando você fecha a aba do painel, este programa se desliga sozinho em
  menos de 1 minuto. Não precisa abrir o Spyder.

  Os ensaios salvos no painel (galeria) ficam também no arquivo biblioteca_ensaios.json,
  nesta pasta, com uma cópia por dia (.bak): trocar de navegador não perde nada.

  Deixe na MESMA PASTA: Abrir painel.bat, ponte.py, painel_cfw300.html e a
  pasta do código (ex.: controle_v3/controle_v3.ino). Se o .ino estiver solto
  na pasta, o programa cria a pastinha dele sozinho.

  Se algo der errado, as mensagens ficam no arquivo ponte_log.txt.

PORTA SERIAL (pyserial)
  Se este Python tiver o pyserial (o mesmo que o aquisicao.py usa), a ponte
  lê a porta do Arduino e repassa os dados ao painel: a porta, o baud e a
  placa são escolhidos no próprio painel, como na IDE do Arduino, e gravar
  um código novo não exige desconectar nada. Sem o pyserial o painel ainda
  funciona, mas a leitura usa a janelinha de seleção do Chrome.
  Para instalar:  pip install pyserial

O COMPILADOR (arduino-cli)
  Se a IDE do Arduino versão 2 estiver instalada, o programa acha o arduino-cli
  que vem dentro dela e não precisa baixar nada. Se não achar, baixe o
  arduino-cli em https://arduino.github.io/arduino-cli/latest/installation/
  e coloque o arquivo arduino-cli.exe nesta mesma pasta.

AJUSTES (logo abaixo)
  PLACA: troque se o Arduino não for um Uno (ex.: "arduino:avr:nano",
         "arduino:avr:mega").
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

try:
    import serial
    import serial.tools.list_ports
except ImportError:                 # sem o pyserial: o painel lê a serial pelo Chrome
    serial = None

PLACA = "arduino:avr:uno"       # usada quando o arduino-cli não reconhece a placa sozinho
PORTA_HTTP = 8765
PAINEL = "painel_cfw300.html"
BIBLIOTECA = Path(__file__).resolve().parent / "biblioteca_ensaios.json"   # ensaios salvos no painel (uma cópia fica no navegador)

DESLIGA_SEM_PAINEL_S = 45       # sem o painel aberto por esse tempo, a ponte se desliga
ESPERA_PRIMEIRA_S = 180         # tempo máximo para o painel abrir pela primeira vez

BASE = Path(__file__).resolve().parent
trava = threading.Lock()         # uma compilação por vez
ultimo_sinal = [None]            # última vez que o painel deu sinal de vida

# Rodando escondido (sem janela), as mensagens vão para ponte_log.txt
if sys.stdout is None or not sys.stdout.isatty():
    try:
        sys.stdout = sys.stderr = open(BASE / "ponte_log.txt", "w", encoding="utf-8", buffering=1)
    except OSError:
        pass
SEM_JANELA = 0x08000000 if os.name == "nt" else 0     # no Windows, não pisca janela preta ao compilar


def achar_cli():
    """Procura o arduino-cli: nesta pasta, no PATH e dentro da IDE 2 do Arduino."""
    nome = "arduino-cli.exe" if os.name == "nt" else "arduino-cli"
    candidatos = [BASE / nome]
    no_path = shutil.which("arduino-cli")
    if no_path:
        candidatos.append(Path(no_path))
    dentro = Path("resources") / "app" / "lib" / "backend" / "resources" / nome
    for raiz in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", ""),
                 os.environ.get("ProgramFiles(x86)", "")):
        if raiz:
            candidatos.append(Path(raiz) / "Programs" / "Arduino IDE" / dentro)
            candidatos.append(Path(raiz) / "Arduino IDE" / dentro)
    candidatos.append(Path("/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources") / nome)
    for c in candidatos:
        if c.is_file():
            return c
    return None


def achar_sketch():
    """Devolve o caminho do .ino (dentro de uma pasta com o mesmo nome, como o Arduino exige)."""
    prontos = [d / (d.name + ".ino") for d in BASE.iterdir()
               if d.is_dir() and (d / (d.name + ".ino")).is_file()]
    soltos = sorted(BASE.glob("*.ino"), key=lambda p: p.stat().st_mtime, reverse=True)
    for solto in soltos:                      # .ino solto: cria a pastinha dele
        destino = BASE / solto.stem / solto.name
        if not destino.exists():
            destino.parent.mkdir(exist_ok=True)
            shutil.copy2(solto, destino)
            prontos.append(destino)
    if not prontos:
        return None
    return max(prontos, key=lambda p: p.stat().st_mtime)


CLI = achar_cli()
SKETCH = achar_sketch()


def rodar(args, limite=240):
    """Roda o arduino-cli e devolve (deu_certo, texto_da_saida)."""
    cmd = [str(CLI)]
    cfg_ide = Path.home() / ".arduinoIDE" / "arduino-cli.yaml"   # usa as placas já instaladas pela IDE
    if cfg_ide.is_file():
        cmd += ["--config-file", str(cfg_ide)]
    cmd += args
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=limite, creationflags=SEM_JANELA)
    except subprocess.TimeoutExpired:
        return False, "Demorou demais e foi interrompido."
    except OSError as e:
        return False, "Não consegui rodar o arduino-cli: %s" % e
    saida = (r.stdout + r.stderr).decode("utf-8", errors="replace").strip()
    return r.returncode == 0, saida


def portas_cli():
    """Portas reconhecidas pelo arduino-cli: [{'porta': 'COM5', 'nome': 'Arduino Uno', 'placa': 'arduino:avr:uno'}]."""
    if not CLI:
        return []
    ok, saida = rodar(["board", "list", "--format", "json"], limite=30)
    if not ok:
        return []
    try:
        dados = json.loads(saida)
    except ValueError:
        return []
    itens = dados.get("detected_ports", []) if isinstance(dados, dict) else dados
    portas = []
    for it in itens or []:
        p = it.get("port", {}) if isinstance(it, dict) else {}
        endereco = p.get("address") or it.get("address")
        if not endereco or p.get("protocol", "serial") != "serial":
            continue
        placas = it.get("matching_boards") or it.get("boards") or []
        portas.append({"porta": endereco,
                       "nome": placas[0].get("name", "") if placas else "",
                       "placa": placas[0].get("fqbn", "") if placas else ""})
    portas.sort(key=lambda x: (x["placa"] == "", x["porta"]))   # Arduinos reconhecidos primeiro
    return portas


PISTAS_ARDUINO = ("arduino", "ch340", "ch341", "wch", "usb serial", "usb-serial", "ftdi", "cp210", "silicon labs")


def listar_portas():
    """Portas para o menu do painel: [{'porta': 'COM5', 'nome': 'Arduino Uno'}], as mais prováveis primeiro."""
    if serial is None:
        return [{"porta": p["porta"], "nome": p["nome"]} for p in portas_cli()]
    portas = []
    for p in serial.tools.list_ports.comports():
        nome = (p.description or "").strip()
        nome = re.sub(r"\s*\(%s\)\s*$" % re.escape(p.device), "", nome)
        if nome.lower() == "n/a" or nome == p.device or nome == os.path.basename(p.device):
            nome = ""
        dica = (nome + " " + (p.manufacturer or "")).lower()
        portas.append({"porta": p.device, "nome": nome, "_ard": any(w in dica for w in PISTAS_ARDUINO)})
    portas.sort(key=lambda x: (not x["_ard"], x["porta"]))
    for x in portas:
        del x["_ard"]
    return portas


def explicar_erro(e, porta):
    t = str(e)
    b = t.lower()
    if any(w in b for w in ("permission", "acesso negado", "access is denied", "busy", "ocupad", "in use")):
        return ("A porta %s está ocupada. Feche o Monitor Serial / a IDE do Arduino ou o Spyder "
                "(aquisicao.py), que podem estar usando." % porta)
    if any(w in b for w in ("no such file", "cannot find", "não pode encontrar", "could not open port", "filenotfound")):
        return "Não achei a porta %s. O cabo USB está ligado? Clique em ↻ para atualizar a lista." % porta
    return "Não consegui abrir %s: %s" % (porta, t)


class Serie:
    """Mantém a porta do Arduino aberta, lê as linhas e entrega ao painel quando ele pede."""

    def __init__(self):
        self.ser = None
        self.porta = ""
        self.baud = 115200
        self.linhas = []              # [(numero, texto)]
        self.seq = 0
        self.erro = ""
        self.quer = False             # o painel quer a porta aberta
        self.pausada = False          # fechada de propósito durante uma gravação
        self.mutex = threading.Lock()
        self.parar = threading.Event()
        self.thread = None

    def abrir(self, porta, baud):
        if serial is None:
            return False, "Este Python não tem o pyserial."
        if not porta:
            return False, "Nenhuma porta escolhida."
        self.fechar(manter=True)
        try:
            ser = serial.Serial(porta, baud, timeout=0.1, write_timeout=1)
        except (serial.SerialException, OSError, ValueError) as e:
            self.quer = False
            self.erro = explicar_erro(e, porta)
            return False, self.erro
        with self.mutex:
            self.ser, self.porta, self.baud = ser, porta, baud
            self.erro = ""
            self.quer = True
            self.linhas = []
            self.parar = threading.Event()
            self.thread = threading.Thread(target=self._ler, args=(ser, self.parar), daemon=True)
        self.thread.start()
        return True, ""

    def _ler(self, ser, parar):
        buf = b""
        try:
            while not parar.is_set():
                dado = ser.read(max(1, ser.in_waiting))
                if not dado:
                    continue
                buf += dado
                while b"\n" in buf:
                    linha, buf = buf.split(b"\n", 1)
                    texto = linha.decode("utf-8", errors="replace").strip()
                    if texto:
                        with self.mutex:
                            self.seq += 1
                            self.linhas.append((self.seq, texto))
                            if len(self.linhas) > 3000:
                                del self.linhas[:1000]
                if len(buf) > 4096:       # lixo sem quebra de linha
                    buf = buf[-512:]
        except Exception as e:            # cabo desconectado, por exemplo
            if not parar.is_set():
                self.erro = "Perdi a conexão com o Arduino (cabo solto?)."
                self.quer = False
                print("Serial:", e)

    def fechar(self, manter=False):
        self.parar.set()
        t = self.thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=2)
        with self.mutex:
            ser, self.ser = self.ser, None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        if not manter:
            self.quer = False

    def escrever(self, texto):
        with self.mutex:
            if self.ser is None:
                return False, "A porta está fechada."
            try:
                self.ser.write((texto.strip() + "\n").encode("utf-8"))
                return True, ""
            except Exception as e:
                return False, str(e)

    def ler(self, desde):
        with self.mutex:
            if desde > self.seq:
                desde = 0
            return {"linhas": [t for n, t in self.linhas if n > desde], "ultimo": self.seq,
                    "quer": self.quer, "pausada": self.pausada, "erro": self.erro,
                    "porta": self.porta, "baud": self.baud}

    def estado(self):
        return {"quer": self.quer, "pausada": self.pausada, "porta": self.porta,
                "baud": self.baud, "ultimo": self.seq}

    def pausar(self):
        """Solta a porta para o compilador gravar. Devolve o que precisa para reabrir (ou None)."""
        if self.ser is None or not self.quer:
            return None
        info = (self.porta, self.baud)
        self.pausada = True
        self.fechar(manter=True)
        return info

    def retomar(self, info):
        try:
            time.sleep(2.5)               # a placa reinicia depois de gravar
            ok, erro = self.abrir(*info)
        finally:
            self.pausada = False
        return "" if ok else erro


serie = Serie()


def salvar_codigo(texto):
    """Salva o .ino e guarda cópias com data e hora na pasta 'versoes' (inclusive do código que foi substituído)."""
    antigo = SKETCH.read_text(encoding="utf-8", errors="replace") if SKETCH.is_file() else None
    if antigo == texto:
        return
    pasta = BASE / "versoes"
    pasta.mkdir(exist_ok=True)
    carimbo = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    if antigo is not None and antigo.strip():
        ja_guardado = False
        for f in pasta.glob("*.ino"):
            try:
                if f.read_text(encoding="utf-8", errors="replace") == antigo:
                    ja_guardado = True
                    break
            except OSError:
                pass
        if not ja_guardado:
            (pasta / ("%s_%s_antes.ino" % (SKETCH.stem, carimbo))).write_text(antigo, encoding="utf-8", newline="\n")
    SKETCH.write_text(texto, encoding="utf-8", newline="\n")
    (pasta / ("%s_%s.ino" % (SKETCH.stem, carimbo))).write_text(texto, encoding="utf-8", newline="\n")


def compilar(texto, porta, gravar, placa_pedida=""):
    if not CLI:
        return False, "O arduino-cli não foi encontrado. Leia o começo do ponte.py."
    if not SKETCH:
        return False, "Não achei nenhum arquivo .ino na pasta do ponte.py."
    salvar_codigo(texto)
    placa = placa_pedida
    if gravar:
        if not porta:
            portas = listar_portas()
            if not portas:
                return False, "Não encontrei nenhum Arduino ligado. Confira o cabo USB e clique em ↻."
            porta = portas[0]["porta"]
        if not placa:                                 # "Automática": pergunta ao arduino-cli
            for p in portas_cli():
                if p["porta"] == porta and p["placa"]:
                    placa = p["placa"]
    if not placa:
        placa = PLACA
    args = ["compile", "--fqbn", placa]
    if gravar:
        args += ["--upload", "-p", porta]
    args.append(str(SKETCH.parent))
    ok, saida = rodar(args)
    cabecalho = "Placa: %s%s\n" % (placa, ("   Porta: " + porta) if gravar else "")
    if not ok and "platform not installed" in saida.lower():
        saida += ("\n\nFalta instalar o pacote da placa. Abra a IDE do Arduino uma vez e grave "
                  "qualquer exemplo, ou rode:  arduino-cli core install arduino:avr")
    return ok, cabecalho + saida


class Pedido(BaseHTTPRequestHandler):
    def log_message(self, *a):          # não enche a tela de mensagens
        pass

    def responder(self, obj, codigo=200, tipo="application/json; charset=utf-8"):
        corpo = obj if isinstance(obj, bytes) else json.dumps(obj).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def local(self):
        """Só aceita pedidos feitos deste próprio computador, pelo próprio painel."""
        host = (self.headers.get("Host") or "").split(":")[0]
        origem = self.headers.get("Origin")
        permitidas = ("http://localhost:%d" % PORTA_HTTP, "http://127.0.0.1:%d" % PORTA_HTTP)
        return host in ("localhost", "127.0.0.1") and (origem is None or origem in permitidas)

    def do_GET(self):
        if not self.local():
            return self.responder({"erro": "proibido"}, 403)
        caminho = self.path.split("?")[0]
        if caminho in ("/", "/" + PAINEL):
            arq = BASE / PAINEL
            if not arq.is_file():
                return self.responder(("Coloque o %s na mesma pasta do ponte.py." % PAINEL).encode("utf-8"), 404, "text/plain; charset=utf-8")
            return self.responder(arq.read_bytes(), tipo="text/html; charset=utf-8")
        if caminho == "/api/ping":
            ultimo_sinal[0] = time.time()
            return self.responder({"ok": True})
        if caminho == "/favicon.ico":
            return self.responder(b"", 204, "image/x-icon")
        if caminho == "/api/status":
            return self.responder({"ponte": True, "cli": str(CLI) if CLI else None,
                                   "sketch": SKETCH.name if SKETCH else None,
                                   "serie_ok": serial is not None, "serie": serie.estado()})
        if caminho == "/api/portas":
            return self.responder({"portas": listar_portas(), "pyserial": serial is not None})
        if caminho == "/api/serial/ler":
            ultimo_sinal[0] = time.time()
            try:
                desde = int(parse_qs(urlparse(self.path).query).get("desde", ["0"])[0])
            except ValueError:
                desde = 0
            return self.responder(serie.ler(desde))
        if caminho == "/api/biblioteca":
            try:
                dados = json.loads(BIBLIOTECA.read_text(encoding="utf-8")) if BIBLIOTECA.is_file() else None
            except (OSError, ValueError):
                dados = None
            return self.responder({"dados": dados, "arquivo": str(BIBLIOTECA)})
        if caminho == "/api/codigo":
            texto = SKETCH.read_text(encoding="utf-8", errors="replace") if SKETCH else ""
            return self.responder({"codigo": texto, "arquivo": str(SKETCH) if SKETCH else None})
        self.responder({"erro": "não existe"}, 404)

    def do_POST(self):
        if not self.local():
            return self.responder({"erro": "proibido"}, 403)
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
            dados = json.loads(self.rfile.read(tamanho).decode("utf-8")) if 0 < tamanho < 80000000 else {}
        except ValueError:
            return self.responder({"ok": False, "log": "pedido inválido"}, 400)
        if self.path == "/api/biblioteca":
            if not isinstance(dados, dict) or not isinstance(dados.get("segs"), list):
                return self.responder({"ok": False, "erro": "dados inválidos"}, 400)
            try:
                if BIBLIOTECA.is_file():      # uma cópia por dia, tirada antes da primeira gravação do dia
                    copia = BIBLIOTECA.with_name("biblioteca_ensaios_%s.bak" % time.strftime("%Y%m%d"))
                    if not copia.exists():
                        copia.write_bytes(BIBLIOTECA.read_bytes())
                tmp = BIBLIOTECA.with_suffix(".tmp")
                tmp.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
                os.replace(str(tmp), str(BIBLIOTECA))
            except OSError as e:
                return self.responder({"ok": False, "erro": str(e)})
            return self.responder({"ok": True})
        if self.path == "/api/serial/abrir":
            try:
                baud = int(dados.get("baud") or 115200)
            except (TypeError, ValueError):
                baud = 115200
            ok, erro = serie.abrir(str(dados.get("porta") or "").strip(), baud)
            return self.responder({"ok": ok, "erro": erro, "ultimo": serie.seq})
        if self.path == "/api/serial/fechar":
            serie.fechar()
            return self.responder({"ok": True})
        if self.path == "/api/serial/escrever":
            ok, erro = serie.escrever(str(dados.get("texto") or ""))
            return self.responder({"ok": ok, "erro": erro})
        texto = dados.get("codigo")
        if not isinstance(texto, str) or not texto.strip():
            return self.responder({"ok": False, "log": "O código está vazio."})
        if self.path == "/api/codigo":
            if not SKETCH:
                return self.responder({"ok": False, "log": "Não achei nenhum .ino na pasta do ponte.py."})
            salvar_codigo(texto)
            return self.responder({"ok": True, "arquivo": str(SKETCH)})
        if self.path == "/api/gravar":
            gravar = bool(dados.get("gravar"))
            with trava:
                reabrir = serie.pausar() if gravar else None      # solta a porta para o compilador usar
                try:
                    ok, log = compilar(texto, str(dados.get("porta") or "").strip(), gravar,
                                       str(dados.get("placa") or "").strip())
                finally:
                    if reabrir:
                        erro = serie.retomar(reabrir)
                        if erro:
                            log = "%s\n\nGravou, mas: %s" % (locals().get("log", ""), erro)
            return self.responder({"ok": ok, "log": log})
        self.responder({"erro": "não existe"}, 404)


def abrir_navegador(endereco):
    """Prefere o Chrome; senão o Edge (os dois falam com a porta serial); senão o navegador padrão."""
    if os.name == "nt":
        opcoes = [Path(os.environ.get(v, "")) / "Google" / "Chrome" / "Application" / "chrome.exe"
                  for v in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        opcoes += [Path(os.environ.get(v, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
                   for v in ("ProgramFiles(x86)", "ProgramFiles")]
        for exe in opcoes:
            if exe.is_file():
                subprocess.Popen([str(exe), endereco], creationflags=SEM_JANELA)
                return
    elif sys.platform == "darwin" and Path("/Applications/Google Chrome.app").exists():
        subprocess.Popen(["open", "-a", "Google Chrome", endereco])
        return
    webbrowser.open(endereco)


def vigiar(servidor):
    """Desliga a ponte quando o painel fica fechado por um tempo."""
    inicio = time.time()
    while True:
        time.sleep(5)
        agora, sinal = time.time(), ultimo_sinal[0]
        if (sinal is None and agora - inicio > ESPERA_PRIMEIRA_S) or \
           (sinal is not None and agora - sinal > DESLIGA_SEM_PAINEL_S):
            print("Painel fechado: desligando a ponte.")
            servidor.shutdown()
            return


def main():
    endereco = "http://localhost:%d" % PORTA_HTTP
    print("Ponte do painel CFW300")
    print("  Pasta:      ", BASE)
    print("  Código:     ", SKETCH if SKETCH else "NENHUM .ino ENCONTRADO nesta pasta")
    print("  Compilador: ", CLI if CLI else "arduino-cli NÃO ENCONTRADO (leia o começo deste arquivo)")
    print("  Serial:     ", "pyserial ok" if serial else "SEM pyserial (a leitura usará o Chrome; para instalar: pip install pyserial)")
    try:
        servidor = ThreadingHTTPServer(("127.0.0.1", PORTA_HTTP), Pedido)
    except OSError:
        print("\nA ponte já estava rodando: só abrindo o painel de novo.")
        if "--sem-navegador" not in sys.argv:
            abrir_navegador(endereco)
        return
    print("\nPainel em %s  (use o Chrome ou o Edge)" % endereco)
    print("Ela se desliga sozinha quando a aba do painel ficar fechada.")
    if "--sem-navegador" not in sys.argv:
        abrir_navegador(endereco)
    threading.Thread(target=vigiar, args=(servidor,), daemon=True).start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        serie.fechar()
        servidor.server_close()


if __name__ == "__main__":
    main()
