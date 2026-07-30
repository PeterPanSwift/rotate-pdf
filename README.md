# PDF 顛倒頁面轉正

檢查 PDF 每一頁的內容方向，把上下顛倒（180°）或側躺（90° / 270°）的頁面轉正。

- `rotate_pdf.py` — 核心邏輯 + 命令列工具
- `app.py` — Flask 網頁介面，上傳 PDF 後呼叫 `rotate_pdf.py` 的函式
- `templates/index.html` — 網頁前端
- `desktop.py` — 桌面版啟動器（起本機伺服器並自動開瀏覽器）

## Windows 免安裝版

不想裝 Python 的話，可以直接下載 GitHub Actions 建好的 exe：

- 最新版本：[Releases](https://github.com/PeterPanSwift/rotate-pdf/releases)
- 每次 push 的建置結果：[Actions](https://github.com/PeterPanSwift/rotate-pdf/actions)
  頁面裡的 `rotate-pdf-windows` artifact

裡面有 `rotate-pdf-web.exe`（雙擊就開瀏覽器）和 `rotate-pdf.exe`（命令列版），
詳細說明見 [docs/WINDOWS.md](docs/WINDOWS.md)。

## 安裝

```bash
pip install -r requirements.txt
```

OCR 只有掃描檔（頁面沒有文字圖層）才需要，要另外裝 Tesseract：

```bash
brew install tesseract
```

## 用法一：命令列

```bash
python rotate_pdf.py demo.pdf
```

輸出 `demo_rotated.pdf`，並列出每一頁的判斷結果（下面是一份 8 頁簡報的實際輸出，
`demo.pdf` 沒有收進 repo，換成你自己的檔名即可）：

```
  第   1 頁  /Rotate   0 →   0  ✓ 正常 （none, 文字太少（7 個字）；OCR 可辨識文字太少）
  第   3 頁  /Rotate 270 →   0  ↻ 轉 90° （text, 62 個字，100% 同向）
  第   5 頁  /Rotate 180 →   0  ⤺ 轉 180°（顛倒） （text, 251 個字，100% 同向）
  第   6 頁  /Rotate  90 →   0  ↺ 轉 270° （text, 228 個字，100% 同向）

共 8 頁，需要轉正 3 頁：第 3 頁 (90°), 第 5 頁 (180°), 第 6 頁 (270°)
已輸出：demo_rotated.pdf
```

常用參數：

| 參數 | 說明 |
| --- | --- |
| `-o, --output` | 指定輸出檔名（預設 `<檔名>_rotated.pdf`） |
| `--mode auto\|text\|ocr` | 偵測方式，預設 `auto` |
| `--dpi 150` | OCR 時的算圖解析度 |
| `--min-chars 12` | 文字偵測所需的最少字數，少於此值就改用 OCR |
| `--only-180` | 只修上下顛倒的頁面，側躺的不動 |
| `--dry-run` | 只檢查並印出結果，不寫檔 |
| `-q, --quiet` | 只印摘要 |

```bash
python rotate_pdf.py scan.pdf --mode ocr --dpi 200      # 掃描檔
python rotate_pdf.py demo.pdf --dry-run                 # 先看看會怎麼轉
python rotate_pdf.py demo.pdf --only-180 -o fixed.pdf   # 只修顛倒的
```

## 用法二：網頁

```bash
python app.py
```

打開 http://127.0.0.1:5001 ，把 PDF 拖進去按「開始檢查」。網頁會顯示每頁的判斷依據、
`/Rotate` 變化與轉正後的預覽縮圖，再下載修正檔。換 port：`PORT=8000 python app.py`。

後端 API（也可以自己用 curl / 程式呼叫）：

```bash
curl -F "file=@demo.pdf" -F "mode=auto" http://127.0.0.1:5001/api/rotate
```

回傳 JSON 包含 `page_count`、`changed_count`、每頁的 `correction` / `method` / `note`，
以及 `download_url`（暫存檔保留一小時，之後自動清掉）。

## 當成模組使用

```python
from rotate_pdf import rotate_pdf_file, rotate_pdf_bytes

result = rotate_pdf_file("demo.pdf", "fixed.pdf")
print(result.as_dict()["changed_count"])
for page in result.changed_pages:
    print(page.page, page.correction, page.method)

# 記憶體版本（網頁後端用的就是這個）
out_bytes = rotate_pdf_bytes(open("demo.pdf", "rb").read()).data
```

## 偵測原理

1. **文字方向（`text`）**：用 PyMuPDF 讀出每一行文字的書寫方向向量，換算成「內容在
   未旋轉頁面座標中的角度」，再加上頁面的 `/Rotate`，就是使用者實際看到的角度。
   需要轉正的角度 = 360° − 顯示角度。這個方法快、免 OCR，而且 180° 顛倒也判得出來
   （側躺 90°/270° 同理）。
2. **OCR（`ocr`）**：沒有文字圖層的掃描頁改用 Tesseract 的 OSD，`Rotate` 值就是需要
   順時針補正的角度。方向信心值太低（`< 1.0`）時視為判斷不出來，維持原狀。

`auto` 模式先試文字，字數不足或方向不一致時才退回 OCR。兩種方式在 `demo.pdf` 上的
判斷結果一致。

修正方式是改寫頁面的 `/Rotate` 屬性——這是 PDF 標準做法，不會重新壓縮圖片、不失真，
檔案大小幾乎不變。判斷不出方向的頁面一律保持原狀，不會亂轉。

## 已知限制

- 直排（垂直書寫）的中日文可能被判成側躺。
- 每頁文字很少的頁面（例如只有一張圖加標題）容易落到「無法判斷」，會保持原狀；
  這種情況可以把 `--min-chars` 調小，或用 `--mode ocr` 搭配較高的 `--dpi`。
- 有密碼保護的 PDF 不處理，會直接報錯。

## 自動建置（GitHub Actions）

[`.github/workflows/build-windows.yml`](.github/workflows/build-windows.yml) 在
`windows-latest` 上用 PyInstaller 打包兩個單檔 exe，並且會實際跑起來測試：

1. 產生一份刻意轉過的測試 PDF，用 `rotate-pdf.exe` 轉正，檢查 `/Rotate` 是否符合預期
2. 啟動 `rotate-pdf-web.exe`，打首頁與 `/api/rotate`，確認 `templates` 有被打包進去

觸發時機：push 到 `main`、開 PR、手動執行（workflow_dispatch）。
推 `v*` 開頭的 tag 時，會多打包成 zip 並自動建立 GitHub Release：

```bash
git tag v1.0.0 && git push origin v1.0.0
```
