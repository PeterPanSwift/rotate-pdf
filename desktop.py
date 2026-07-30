#!/usr/bin/env python3
"""桌面版啟動器：開一個本機網頁伺服器並自動打開瀏覽器。

這是 Windows exe（rotate-pdf-web.exe）的進入點，直接用 Python 跑也可以：
    python desktop.py
    python desktop.py --port 8000 --no-browser
"""

from __future__ import annotations

import argparse
import socket
import threading
import webbrowser

from app import MAX_UPLOAD_MB, WORK_DIR, app
from rotate_pdf import enable_utf8_console

PREFERRED_PORTS = (5001, 5002, 5050, 8080, 8000)


def _find_port(preferred: int | None = None) -> int:
    """找一個能用的埠；都被佔用時交給作業系統隨機給一個。"""
    candidates = (preferred,) + PREFERRED_PORTS if preferred else PREFERRED_PORTS
    for port in candidates:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main(argv: list[str] | None = None) -> int:
    enable_utf8_console()
    parser = argparse.ArgumentParser(description="啟動 PDF 轉正的網頁介面")
    parser.add_argument("--port", type=int, help="指定埠號（預設自動挑一個沒被佔用的）")
    parser.add_argument("--no-browser", action="store_true", help="不要自動開瀏覽器")
    args = parser.parse_args(argv)

    port = _find_port(args.port)
    url = f"http://127.0.0.1:{port}"

    print("=" * 56)
    print("  PDF 顛倒頁面轉正")
    print("=" * 56)
    print(f"  網址　　：{url}")
    print(f"  上傳上限：{MAX_UPLOAD_MB} MB")
    print(f"  暫存資料：{WORK_DIR}")
    print("  結束程式：關掉這個視窗，或按 Ctrl+C")
    print("=" * 56, flush=True)

    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    try:
        _serve(port)
    except KeyboardInterrupt:
        print("\n已結束。")
    return 0


def _serve(port: int) -> None:
    """優先用 waitress（正式的 WSGI 伺服器），沒裝就退回 Flask 內建的。"""
    try:
        from waitress import serve
    except ImportError:
        app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
    else:
        serve(app, host="127.0.0.1", port=port, threads=8, ident=None)


if __name__ == "__main__":
    raise SystemExit(main())
