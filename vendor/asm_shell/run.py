"""
AnimatedSlidesMaker Desktop — Launcher
Inicia o Flask local e abre o navegador automaticamente.
Este é o ponto de entrada para o usuário final (e para o PyInstaller).
"""

import os
import socket
import sys
import time
import threading
import urllib.request
import webbrowser

# Fase 9D — self-bridge mode: dispatch ANTES de qualquer import pesado
# (config.settings cria USER_DATA_DIR; o modo bridge é um processo-filho
# puro do engine — stdin/stdout JSON, sem app, sem projeto).
if len(sys.argv) > 1 and sys.argv[1] == "--internal-asm-tts-bridge":
    from asm_tts_bridge_mode import bridge_main
    sys.exit(bridge_main())

from config.settings import FLASK_HOST, FLASK_PORT, APP_NAME, APP_VERSION


def _open_browser(url: str, delay: float = 1.5):
    """Abre o navegador após um pequeno delay para o servidor subir."""
    def _open():
        time.sleep(delay)
        webbrowser.open(url)
    t = threading.Thread(target=_open, daemon=True)
    t.start()


def _can_bind(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((host, port))
        return True
    except OSError:
        return False


def _is_animatedslidesmaker_server(host: str, port: int) -> bool:
    url = f"http://{host}:{port}"
    try:
        with urllib.request.urlopen(url, timeout=0.8) as response:
            body = response.read(8192).decode("utf-8", errors="ignore").lower()
        return "animatedslidesmaker" in body
    except Exception:
        return False


def _select_launch_port(host: str, preferred_port: int) -> tuple[int, bool]:
    if _can_bind(host, preferred_port):
        return preferred_port, False

    if _is_animatedslidesmaker_server(host, preferred_port):
        return preferred_port, True

    for port in range(preferred_port + 1, preferred_port + 100):
        if _can_bind(host, port):
            return port, False
        if _is_animatedslidesmaker_server(host, port):
            return port, True

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1]), False


def main():
    from config.settings import USER_DATA_DIR
    import datetime
    port, existing_instance = _select_launch_port(FLASK_HOST, FLASK_PORT)

    # ─────────────────────────────────────────────
    # Configuração de Logs p/ Modo Console=False
    # ─────────────────────────────────────────────
    if getattr(sys, 'frozen', False):
        log_path = os.path.join(USER_DATA_DIR, "system_logs.txt")
        # Se console=False, prints quebram no Windows sem redirecionamento
        log_file = open(log_path, "a", encoding="utf-8")
        sys.stdout = log_file
        sys.stderr = log_file
        print(f"\\n--- Sessão iniciada em {datetime.datetime.now()} ---")

    print("\n" + "=" * 65)
    print(f"               {APP_NAME} v{APP_VERSION}")
    print("=" * 65)
    print("  � ANIMATEDSLIDESMAKER EM EXECUÇÃO")
    print("  NÃO FECHE ESTA JANELA ENQUANTO ESTIVER USANDO O PROGRAMA.")
    print("  (Fechar esta janela encerra o aplicativo imediatamente)")
    print("=" * 65)
    if port != FLASK_PORT:
        print(f"  Porta {FLASK_PORT} ocupada. Usando porta local {port}.")
    print(f"  Acessando: http://{FLASK_HOST}:{port}")
    print("=" * 65 + "\n")

    url = f"http://{FLASK_HOST}:{port}"
    _open_browser(url)

    if existing_instance:
        print("  Uma instância do AnimatedSlidesMaker já está aberta. Reaproveitando.")
        return

    # Importa e inicia o app Flask via waitress (WSGI sem debug, Windows-friendly)
    try:
        from waitress import serve
        from app_desktop import app
        import logging
        logger = logging.getLogger('waitress')
        logger.setLevel(logging.INFO)
        serve(app, host=FLASK_HOST, port=port, threads=4, clear_untrusted_proxy_headers=True)
    except ImportError:
        # Fallback para servidor de desenvolvimento Flask se waitress não estiver instalado
        from app_desktop import app
        app.run(host=FLASK_HOST, port=port, debug=False, use_reloader=False)

if __name__ == "__main__":
    main()
