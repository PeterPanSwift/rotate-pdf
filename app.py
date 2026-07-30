#!/usr/bin/env python3
"""PDF 轉正網頁介面：上傳 PDF → 呼叫 rotate_pdf 的 Python 函式 → 下載修正檔。

啟動：
    python app.py                 # 預設 http://127.0.0.1:5001
    PORT=8000 python app.py
"""

from __future__ import annotations

import base64
import io
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

import fitz
from flask import Flask, jsonify, render_template, request, send_file

from rotate_pdf import DEFAULT_DPI, DEFAULT_MIN_CHARS, rotate_pdf_bytes

MAX_UPLOAD_MB = 60
RESULT_TTL_SECONDS = 60 * 60          # 暫存檔保留一小時
THUMBNAIL_LIMIT = 12                  # 最多產生幾張預覽圖
THUMBNAIL_WIDTH = 150                 # 預覽圖寬度（px）

# 被 PyInstaller 打包成 exe 時，資源會解到 sys._MEIPASS
FROZEN = getattr(sys, "frozen", False)
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))

# exe 可能被放在沒有寫入權限的位置（例如 Program Files），暫存檔就寫到系統暫存區
_default_workdir = (
    Path(tempfile.gettempdir()) / "rotate-pdf-results" if FROZEN
    else Path(__file__).parent / ".results"
)
WORK_DIR = Path(os.environ.get("ROTATE_PDF_WORKDIR", _default_workdir))
WORK_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__, template_folder=str(BASE_DIR / "templates"))
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
app.config["TEMPLATES_AUTO_RELOAD"] = True  # 改 index.html 後不用重啟


# ---------------------------------------------------------------- 工具


def _cleanup_old_results() -> None:
    """刪掉過期的暫存結果，避免資料夾無限長大。"""
    cutoff = time.time() - RESULT_TTL_SECONDS
    for path in WORK_DIR.glob("*.pdf"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def _thumbnails(pdf_bytes: bytes, page_numbers: list[int]) -> dict[int, str]:
    """把指定頁面（1 起算）畫成 base64 PNG，讓使用者可以目視確認。"""
    thumbs: dict[int, str] = {}
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for number in page_numbers[:THUMBNAIL_LIMIT]:
            page = doc[number - 1]
            zoom = THUMBNAIL_WIDTH / max(page.rect.width, 1)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            thumbs[number] = base64.b64encode(pix.tobytes("png")).decode("ascii")
    return thumbs


def _safe_output_name(filename: str) -> str:
    stem = Path(filename or "document").stem or "document"
    stem = "".join(ch for ch in stem if ch not in '\\/:*?"<>|').strip() or "document"
    return f"{stem}_rotated.pdf"


# ---------------------------------------------------------------- 路由


@app.get("/")
def index():
    return render_template(
        "index.html",
        max_mb=MAX_UPLOAD_MB,
        default_dpi=DEFAULT_DPI,
        default_min_chars=DEFAULT_MIN_CHARS,
    )


@app.post("/api/rotate")
def api_rotate():
    _cleanup_old_results()

    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return jsonify(error="請選擇一個 PDF 檔"), 400

    data = upload.read()
    if not data:
        return jsonify(error="檔案是空的"), 400
    if not data.startswith(b"%PDF"):
        return jsonify(error="這看起來不是 PDF 檔"), 400

    mode = request.form.get("mode", "auto")
    if mode not in ("auto", "text", "ocr"):
        return jsonify(error="偵測模式不正確"), 400
    only_180 = request.form.get("only_180") in ("1", "true", "on")
    try:
        dpi = max(72, min(int(request.form.get("dpi", DEFAULT_DPI)), 400))
        min_chars = max(1, min(int(request.form.get("min_chars", DEFAULT_MIN_CHARS)), 500))
    except ValueError:
        return jsonify(error="參數格式不正確"), 400

    try:
        result = rotate_pdf_bytes(
            data, mode=mode, dpi=dpi, only_180=only_180, min_chars=min_chars
        )
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    except Exception as exc:  # 壞檔、加密、非預期狀況
        app.logger.exception("處理失敗")
        return jsonify(error=f"處理失敗：{exc}"), 500

    token = uuid.uuid4().hex
    out_name = _safe_output_name(upload.filename)
    (WORK_DIR / f"{token}.pdf").write_bytes(result.data)
    (WORK_DIR / f"{token}.name").write_text(out_name, encoding="utf-8")

    changed = [p.page for p in result.changed_pages]
    thumbs = _thumbnails(result.data, changed)

    pages = []
    for report in result.pages:
        item = report.as_dict()
        item["thumbnail"] = thumbs.get(report.page)
        pages.append(item)

    return jsonify(
        filename=out_name,
        page_count=len(result.pages),
        changed_count=len(changed),
        changed_pages=changed,
        thumbnail_limit=THUMBNAIL_LIMIT,
        download_url=f"/download/{token}",
        pages=pages,
    )


@app.get("/download/<token>")
def download(token: str):
    if not token.isalnum() or len(token) != 32:
        return jsonify(error="連結不正確"), 400
    pdf_path = WORK_DIR / f"{token}.pdf"
    if not pdf_path.is_file():
        return jsonify(error="檔案已過期，請重新上傳"), 404
    name_path = WORK_DIR / f"{token}.name"
    out_name = name_path.read_text(encoding="utf-8").strip() if name_path.is_file() else "rotated.pdf"
    return send_file(
        io.BytesIO(pdf_path.read_bytes()),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=out_name,
    )


@app.errorhandler(413)
def too_large(_exc):
    return jsonify(error=f"檔案太大，上限 {MAX_UPLOAD_MB} MB"), 413


if __name__ == "__main__":
    # macOS 的 AirPlay 佔用 5000，所以預設用 5001
    port = int(os.environ.get("PORT", 5001))
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=False)
