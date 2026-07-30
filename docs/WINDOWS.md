# Windows 版使用說明

壓縮檔裡有兩個程式，都不需要安裝 Python：

| 檔案 | 用途 |
| --- | --- |
| `rotate-pdf-web.exe` | 雙擊執行 → 自動開啟瀏覽器 → 把 PDF 拖進網頁 |
| `rotate-pdf.exe` | 命令列版，適合批次處理或寫進腳本 |

## 網頁版

雙擊 `rotate-pdf-web.exe`，會跳出一個黑色小視窗（伺服器），並自動開啟瀏覽器到
`http://127.0.0.1:5001`。把 PDF 拖進網頁按「開始檢查」，就會列出每頁的判斷結果與
轉正後的預覽縮圖，再按下載取得修正檔。

- 用完把那個黑色視窗關掉即可結束程式。
- 檔案只在你自己的電腦上處理，不會上傳到任何網路服務。
- 埠號被佔用時會自動換一個，實際網址看視窗裡顯示的那一行。
- 想換埠號或不要自動開瀏覽器：`rotate-pdf-web.exe --port 8000 --no-browser`

## 命令列版

在 PDF 所在的資料夾按住 Shift 右鍵 →「在這裡開啟 PowerShell 視窗」，然後：

```powershell
.\rotate-pdf.exe demo.pdf
```

會輸出 `demo_rotated.pdf`。常用參數：

```powershell
.\rotate-pdf.exe demo.pdf --dry-run            # 只檢查，不寫檔
.\rotate-pdf.exe demo.pdf -o fixed.pdf         # 指定輸出檔名
.\rotate-pdf.exe demo.pdf --only-180           # 只修上下顛倒的頁面
.\rotate-pdf.exe scan.pdf --mode ocr --dpi 200 # 掃描檔
.\rotate-pdf.exe --help                        # 全部參數
```

批次處理整個資料夾：

```powershell
Get-ChildItem *.pdf | ForEach-Object { .\rotate-pdf.exe $_.Name }
```

## 第一次執行出現藍色警告視窗

程式沒有做數位簽章（那需要付費憑證），所以 Windows SmartScreen 會顯示
「已保護您的電腦」。點「更多資訊」→「仍要執行」即可。想自己確認來源，可以到
[GitHub Actions 的建置紀錄](https://github.com/PeterPanSwift/rotate-pdf/actions)
看這個檔案是由哪一次原始碼建置出來的。

## OCR（掃描檔）需要另外裝 Tesseract

一般 PDF（文字是可以選取的）不需要 OCR，程式用文字方向就能判斷。但如果是掃描的
純圖片 PDF，就需要 Tesseract：

1. 下載安裝 [Tesseract for Windows](https://github.com/UB-Mannheim/tesseract/wiki)
2. 安裝時勾選把 Tesseract 加入 `PATH`
3. 之後 `--mode ocr` 就會生效

沒有裝 Tesseract 也不會壞掉——判斷不出方向的頁面一律保持原狀，不會亂轉。

## 其他

- 網頁版的暫存檔放在 `%TEMP%\rotate-pdf-results`，一小時後自動清掉。
- 轉正的做法是改寫 PDF 的 `/Rotate` 屬性，不會重新壓縮圖片，畫質不變、檔案大小幾乎不變。
