#!/usr/bin/env python3
"""檢查 PDF 內容方向，把顛倒／側躺的頁面轉正。

偵測方式（mode=auto）：
1. text：用 PyMuPDF 讀出每一行文字的書寫方向向量，換算成「內容在未旋轉頁面座標中
   的角度」，再加上頁面本身的 /Rotate，就是使用者實際看到的角度。
2. ocr ：純圖片（掃描）頁面沒有文字可讀，改用 Tesseract 的 OSD（orientation and
   script detection）判斷。

修正方式是改寫頁面的 /Rotate 屬性（PDF 標準做法，不重壓圖片、不失真、檔案不變大）。

可以當模組用：
    from rotate_pdf import rotate_pdf_file, rotate_pdf_bytes
也可以直接從終端機執行：
    python rotate_pdf.py demo.pdf -o demo_fixed.pdf
"""

from __future__ import annotations

import argparse
import io
import math
import sys
from collections import Counter
from dataclasses import dataclass, asdict
from pathlib import Path

import fitz  # PyMuPDF

__all__ = [
    "PageReport",
    "RotateResult",
    "detect_page_correction",
    "rotate_pdf_bytes",
    "rotate_pdf_file",
]

# ---------------------------------------------------------------- 參數預設值

DEFAULT_MODE = "auto"          # auto / text / ocr / none
DEFAULT_DPI = 150              # OCR 用的解析度
DEFAULT_MIN_CHARS = 12         # 文字數少於這個值就不信任 text 偵測
DEFAULT_MIN_RATIO = 0.6        # 主要方向要佔全部文字的比例
DEFAULT_MIN_OSD_CONF = 1.0     # Tesseract OSD 方向信心值門檻


@dataclass
class PageReport:
    """單一頁面的偵測結果。"""

    page: int              # 頁碼（從 1 開始）
    old_rotation: int      # 原本的 /Rotate
    new_rotation: int      # 修正後的 /Rotate
    correction: int        # 順時針補正角度（0 / 90 / 180 / 270）
    method: str            # text / ocr / none
    confidence: float      # 0.0 ~ 1.0
    note: str = ""

    @property
    def changed(self) -> bool:
        return self.correction % 360 != 0

    def as_dict(self) -> dict:
        d = asdict(self)
        d["changed"] = self.changed
        return d


@dataclass
class RotateResult:
    """整份 PDF 的處理結果。"""

    pages: list[PageReport]
    output: Path | None = None
    data: bytes | None = None

    @property
    def changed_pages(self) -> list[PageReport]:
        return [p for p in self.pages if p.changed]

    def as_dict(self) -> dict:
        return {
            "page_count": len(self.pages),
            "changed_count": len(self.changed_pages),
            "output": str(self.output) if self.output else None,
            "pages": [p.as_dict() for p in self.pages],
        }


# ---------------------------------------------------------------- 偵測核心


def _quantize(angle: float) -> int:
    """把任意角度貼齊到 0 / 90 / 180 / 270。"""
    return int(round(angle / 90.0) * 90) % 360


def _content_angle_from_text(page: fitz.Page) -> tuple[int | None, float, int]:
    """從文字書寫方向推算內容角度（未套用 /Rotate 的頁面座標系）。

    回傳 (角度, 主要方向佔比, 有效字數)；沒有文字時角度為 None。
    """
    weights: Counter[int] = Counter()
    for block in page.get_text("dict")["blocks"]:
        if block.get("type") != 0:  # 0 = 文字，1 = 圖片
            continue
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line.get("spans", []))
            n = len(text.strip())
            if not n:
                continue
            dx, dy = line["dir"]
            if dx == 0 and dy == 0:
                continue
            # PDF 文字座標的 y 軸向下，atan2(dy, dx) 直接就是順時針角度
            weights[_quantize(math.degrees(math.atan2(dy, dx)))] += n

    if not weights:
        return None, 0.0, 0

    total = sum(weights.values())
    angle, count = weights.most_common(1)[0]
    return angle, count / total, total


def _ocr_correction(page: fitz.Page, dpi: int) -> tuple[int | None, float, str]:
    """用 Tesseract OSD 判斷「這一頁看起來」需要順時針轉幾度。

    回傳 (補正角度, 信心值 0~1, 備註)；判斷不出來時角度為 None。
    """
    try:
        import pytesseract
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - 環境問題
        return None, 0.0, f"OCR 套件未安裝（{exc.name}）"

    try:
        pix = page.get_pixmap(dpi=dpi)  # get_pixmap 會套用 /Rotate，即所見畫面
        image = Image.open(io.BytesIO(pix.tobytes("png")))
        osd = pytesseract.image_to_osd(image, output_type=pytesseract.Output.DICT)
    except pytesseract.TesseractNotFoundError:
        return None, 0.0, "找不到 tesseract 執行檔"
    except Exception as exc:  # OSD 常因字太少而丟 TesseractError
        msg = str(exc).replace("\n", " ")
        if "Too few characters" in msg:
            return None, 0.0, "OCR 可辨識文字太少"
        return None, 0.0, f"OCR 失敗：{msg[:120]}"

    # OSD 的 rotate 就是「順時針轉幾度會變正」
    correction = _quantize(osd.get("rotate", 0))
    raw_conf = float(osd.get("orientation_conf", 0.0))
    if raw_conf < DEFAULT_MIN_OSD_CONF:
        return None, 0.0, f"OCR 方向信心不足（{raw_conf:.2f}）"
    # Tesseract 的信心值沒有上限，壓到 0~1 方便顯示
    return correction, min(raw_conf / 10.0, 1.0), f"OSD 信心 {raw_conf:.2f}"


def detect_page_correction(
    page: fitz.Page,
    *,
    mode: str = DEFAULT_MODE,
    dpi: int = DEFAULT_DPI,
    min_chars: int = DEFAULT_MIN_CHARS,
    min_ratio: float = DEFAULT_MIN_RATIO,
) -> PageReport:
    """判斷單一頁面需要順時針補正幾度。"""
    old_rotation = page.rotation % 360
    report = PageReport(
        page=page.number + 1,
        old_rotation=old_rotation,
        new_rotation=old_rotation,
        correction=0,
        method="none",
        confidence=0.0,
    )

    if mode in ("auto", "text"):
        angle, ratio, chars = _content_angle_from_text(page)
        if angle is not None and chars >= min_chars and ratio >= min_ratio:
            # 使用者看到的角度 = 內容角度 + 頁面 /Rotate
            displayed = (angle + old_rotation) % 360
            report.correction = (360 - displayed) % 360
            report.new_rotation = (old_rotation + report.correction) % 360
            report.method = "text"
            report.confidence = round(ratio, 3)
            report.note = f"{chars} 個字，{int(ratio * 100)}% 同向"
            return report

        if angle is None:
            report.note = "沒有可讀文字"
        elif chars < min_chars:
            report.note = f"文字太少（{chars} 個字）"
        else:
            report.note = f"文字方向不一致（主要方向僅 {int(ratio * 100)}%）"

        if mode == "text":
            return report

    if mode in ("auto", "ocr"):
        text_note = report.note
        correction, conf, note = _ocr_correction(page, dpi)
        if correction is not None:
            report.correction = correction
            report.new_rotation = (old_rotation + correction) % 360
            report.method = "ocr"
            report.confidence = round(conf, 3)
            report.note = note
        else:
            report.note = "；".join(x for x in (text_note, note) if x)

    return report


# ---------------------------------------------------------------- 主流程


def _process(
    doc: fitz.Document,
    *,
    mode: str,
    dpi: int,
    only_180: bool,
    min_chars: int,
    dry_run: bool,
    progress=None,
) -> list[PageReport]:
    reports: list[PageReport] = []
    for page in doc:
        report = detect_page_correction(page, mode=mode, dpi=dpi, min_chars=min_chars)
        if only_180 and report.correction % 360 != 180:
            if report.changed:
                report.note = (
                    f"{report.note}；偵測到需轉 {report.correction}°，"
                    "但 --only-180 模式下略過"
                ).lstrip("；")
            report.correction = 0
            report.new_rotation = report.old_rotation
        if report.changed and not dry_run:
            page.set_rotation(report.new_rotation)
        reports.append(report)
        if progress:
            progress(report)
    return reports


def rotate_pdf_bytes(
    data: bytes,
    *,
    mode: str = DEFAULT_MODE,
    dpi: int = DEFAULT_DPI,
    only_180: bool = False,
    min_chars: int = DEFAULT_MIN_CHARS,
    progress=None,
) -> RotateResult:
    """處理記憶體中的 PDF，回傳修正後的位元組與報告（供網頁端使用）。"""
    with fitz.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("PDF 有密碼保護，無法處理")
        reports = _process(
            doc,
            mode=mode,
            dpi=dpi,
            only_180=only_180,
            min_chars=min_chars,
            dry_run=False,
            progress=progress,
        )
        out = doc.tobytes(garbage=3, deflate=True)
    return RotateResult(pages=reports, data=out)


def rotate_pdf_file(
    src: str | Path,
    dest: str | Path | None = None,
    *,
    mode: str = DEFAULT_MODE,
    dpi: int = DEFAULT_DPI,
    only_180: bool = False,
    min_chars: int = DEFAULT_MIN_CHARS,
    dry_run: bool = False,
    progress=None,
) -> RotateResult:
    """處理檔案。dest 省略時輸出成 `<原檔名>_rotated.pdf`。"""
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError(src)

    out_path = None if dry_run else Path(dest) if dest else src.with_name(f"{src.stem}_rotated.pdf")
    if out_path and out_path.resolve() == src.resolve():
        raise ValueError("輸出檔名不能和輸入檔相同")

    with fitz.open(src) as doc:
        if doc.needs_pass:
            raise ValueError("PDF 有密碼保護，無法處理")
        reports = _process(
            doc,
            mode=mode,
            dpi=dpi,
            only_180=only_180,
            min_chars=min_chars,
            dry_run=dry_run,
            progress=progress,
        )
        if out_path:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            doc.save(out_path, garbage=3, deflate=True)

    return RotateResult(pages=reports, output=out_path)


# ---------------------------------------------------------------- 命令列介面

_ARROW = {0: "✓ 正常", 90: "↻ 轉 90°", 180: "⤺ 轉 180°（顛倒）", 270: "↺ 轉 270°"}


def enable_utf8_console() -> None:
    """Windows 主機的輸出改成 UTF-8，避免中文與箭頭符號讓程式當掉。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


def _cli(argv: list[str] | None = None) -> int:
    enable_utf8_console()
    parser = argparse.ArgumentParser(
        prog="rotate_pdf",
        description="檢查 PDF 每一頁的內容方向，把顛倒／側躺的頁面轉正。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "範例：\n"
            "  python rotate_pdf.py demo.pdf\n"
            "  python rotate_pdf.py demo.pdf -o fixed.pdf --mode ocr --dpi 200\n"
            "  python rotate_pdf.py demo.pdf --dry-run      # 只檢查不輸出\n"
            "  python rotate_pdf.py demo.pdf --only-180     # 只修顛倒的頁面\n"
        ),
    )
    parser.add_argument("input", help="要處理的 PDF 檔")
    parser.add_argument("-o", "--output", help="輸出檔名（預設 <檔名>_rotated.pdf）")
    parser.add_argument(
        "--mode",
        choices=("auto", "text", "ocr"),
        default=DEFAULT_MODE,
        help="偵測方式：auto=先用文字再用 OCR（預設）、text=只用文字、ocr=只用 OCR",
    )
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI, help="OCR 解析度（預設 150）")
    parser.add_argument(
        "--min-chars",
        type=int,
        default=DEFAULT_MIN_CHARS,
        help=f"文字偵測所需最少字數（預設 {DEFAULT_MIN_CHARS}）",
    )
    parser.add_argument("--only-180", action="store_true", help="只修正上下顛倒的頁面")
    parser.add_argument("--dry-run", action="store_true", help="只檢查並列出結果，不寫檔")
    parser.add_argument("-q", "--quiet", action="store_true", help="只輸出摘要")
    args = parser.parse_args(argv)

    def progress(r: PageReport) -> None:
        if args.quiet:
            return
        mark = _ARROW.get(r.correction, f"轉 {r.correction}°")
        detail = f"（{r.method}{', ' + r.note if r.note else ''}）"
        print(
            f"  第 {r.page:>3} 頁  /Rotate {r.old_rotation:>3} → {r.new_rotation:>3}  {mark} {detail}"
        )

    try:
        result = rotate_pdf_file(
            args.input,
            args.output,
            mode=args.mode,
            dpi=args.dpi,
            only_180=args.only_180,
            min_chars=args.min_chars,
            dry_run=args.dry_run,
            progress=progress,
        )
    except Exception as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1

    changed = result.changed_pages
    print(f"\n共 {len(result.pages)} 頁，需要轉正 {len(changed)} 頁", end="")
    if changed:
        print("：" + ", ".join(f"第 {p.page} 頁 ({p.correction}°)" for p in changed))
    else:
        print("。")
    if result.output:
        print(f"已輸出：{result.output}")
    elif args.dry_run:
        print("（--dry-run，未寫出檔案）")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
