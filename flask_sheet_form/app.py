"""
學號／信箱登記表單：使用者在網頁填資料，程式把資料寫進 Google 試算表。

【整體流程】
1. 瀏覽器打開網址 /（GET 請求）→ 回傳空白表單
2. 使用者填好按「送出」→ 瀏覽器用 POST 把資料送回 /
3. 程式讀取欄位 → 檢查有沒有填 → 加上台灣時間 → 用 append_row 寫進試算表
4. 轉址到 /success，顯示「送出成功」

【在自己電腦執行】
1. 安裝套件：pip install -r requirements.txt
2. 把服務帳戶金鑰 credentials.json 放進這個資料夾
   （專案根目錄的 .gitignore 已排除它，不會被上傳到 GitHub）
3. 把下方 SHEET_ID 換成你自己試算表的 ID
4. 啟動：python app.py
5. 瀏覽器打開 http://127.0.0.1:5000

【部署到 Render 的設定】
- Root Directory：flask_sheet_form
- Build Command：pip install -r requirements.txt
- Start Command：gunicorn app:app
- credentials.json 用 Secret Files 上傳，程式會到 /etc/secrets/ 讀取

【和原始版本相比的修改】在程式裡搜尋「改進」就能找到
- 改進1：時間改用台灣時間（雲端主機通常是 UTC，會慢 8 小時）
- 改進2：送出成功後轉址，避免重新整理時重複寫入
- 改進3：錯誤細節只記在伺服器紀錄，使用者只看到簡單訊息
- 改進4：專案根目錄的 .gitignore 加上 credentials.json
"""
# ↑ 檔案開頭用三個引號包起來的文字叫 docstring（說明文件），
#   是寫給人看的說明，不會影響程式運作。


# ===== 1. 匯入套件 =====
# import 模組           → 匯入整個模組，使用時要加模組名稱，例如 os.path.exists(...)
# from 模組 import 東西 → 只拿出需要的部分，之後可以直接用，例如 datetime.now()

import os  # Python 內建：處理檔案路徑、檢查檔案存不存在

# Python 內建：處理日期時間
#   datetime            → 取得現在時間（datetime 模組裡剛好有個同名的 datetime 類別）
#   timezone、timedelta → 用來指定時區（改進1 會用到）
from datetime import datetime, timezone, timedelta

# Flask 套件：
#   Flask                  → 建立網站本體
#   render_template_string → 把「HTML 字串 + 變數」組成網頁
#   request                → 讀取使用者這一次送來的資料
#   redirect、url_for      → 轉址用（改進2 會用到）
from flask import Flask, render_template_string, request, redirect, url_for

import gspread  # gspread 套件：操作 Google 試算表

# google-auth 套件：用「服務帳戶金鑰」登入 Google
from google.oauth2.service_account import Credentials


# ===== 2. 建立網站物件、設定時區 =====
# 建立 Flask 網站，取名 app；之後的網址路由、啟動都靠它。
# __name__ 是 Python 自動提供的變數，內容是「目前這個模組的名字」，
# Flask 用它判斷程式放在哪裡。照抄即可，第 7 段還會用到它。
app = Flask(__name__)

# 【改進1】台灣時間 = UTC+8
# datetime.now() 拿的是「執行程式那台電腦」的時間。自己電腦是台灣時間，看起來正常；
# 但 Render 這類雲端主機通常是 UTC，寫進試算表會慢 8 小時，所以要明確指定時區。
# timedelta(hours=8) 代表「8 小時」，timezone(...) 用它做出 UTC+8 的時區。
# 台灣沒有日光節約時間，固定 +8 小時即可。
# 變數名稱全大寫是 Python 的慣例，代表「設定好就不再改的常數」。
TW = timezone(timedelta(hours=8))


# ===== 3. 決定金鑰檔放在哪 =====
# 這支程式所在的資料夾，由內往外看：
#   __file__        → 這支 .py 檔自己的路徑
#   os.path.abspath → 確保是完整路徑，例如 D:\myproject\app.py
#   os.path.dirname → 只留資料夾，例如 D:\myproject
# 這樣不管從哪個資料夾執行 python，都找得到放在旁邊的 credentials.json。
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Render 的 Secret Files 功能會把上傳的檔案放在 /etc/secrets/ 底下
RENDER_SECRET = "/etc/secrets/credentials.json"

# os.path.exists(路徑)：檔案存在回傳 True，不存在回傳 False
if os.path.exists(RENDER_SECRET):
    # 在 Render 上：用 Secret Files 的金鑰
    CREDS_PATH = RENDER_SECRET
else:
    # 在自己電腦上：用這個資料夾裡的 credentials.json
    # os.path.join 會自動用正確的分隔符號（Windows 是 \，Linux 是 /）
    CREDS_PATH = os.path.join(BASE_DIR, "credentials.json")


# ===== 4. 連上 Google 試算表 =====
# 「服務帳戶」是給程式用的 Google 帳號（可以想成機器人），
# credentials.json 是它的金鑰，作用等於密碼，絕對不要上傳到 GitHub。
# 金鑰裡有一個 client_email（像 xxx@yyy.iam.gserviceaccount.com），
# 試算表一定要「共用」給這個 email 並設為「編輯者」，否則會出現權限錯誤。

# 權限範圍（scope）：要向 Google 申請哪些權限，是一個 list（串列）
SCOPES = [
    # 讀寫試算表
    "https://www.googleapis.com/auth/spreadsheets",
    # 存取雲端硬碟檔案：用「名稱」開啟試算表、新建或共用檔案時才需要。
    # 這支程式只用 open_by_key，其實只要上面那行就夠了（權限越少越安全）。
    "https://www.googleapis.com/auth/drive",
]

# 讀取金鑰檔，產生「登入憑證」creds
creds = Credentials.from_service_account_file(CREDS_PATH, scopes=SCOPES)

# 用憑證登入，得到可以操作試算表的 client
client = gspread.authorize(creds)

# 試算表的 ID：網址 docs.google.com/spreadsheets/d/【這一段】/edit 中間那串。
# 這個 repo 是公開的，所以這裡先放提示文字，執行前換成你自己試算表的 ID。
SHEET_ID = "請換成你的試算表ID"

# open_by_key(...)：用 ID 打開那份試算表（整個檔案）
# .sheet1        ：取第一個分頁；也可以用 .worksheet("分頁名稱") 指定分頁
# 層級：client（已登入的帳號）→ 試算表檔案 → sheet（其中一個分頁）
sheet = client.open_by_key(SHEET_ID).sheet1

# 注意：第 3、4 段寫在函式外面，程式「啟動時只執行一次」，
# 之後每次有人送表單都共用這個連線，不用重新登入。
# 缺點是金鑰檔不存在或有錯時，網站一啟動就會失敗。


# ===== 5. HTML 表單 =====
# 三個引號 """...""" 是「多行字串」，可以把一整段 HTML 放進同一個變數。
#
# 下面的 HTML 裡有三種特殊符號，都屬於 Flask 內建的樣板語言 Jinja2：
#   {# ... #} → 註解，送到瀏覽器之前就會被移除，使用者看不到
#   {% ... %} → 邏輯判斷，例如 if
#   {{ ... }} → 把變數的值印出來。Flask 會自動把 < > 等符號轉成安全的文字，
#               防止有人塞進惡意程式碼（這種攻擊叫 XSS）
HTML_FORM = """
<!doctype html>
<html lang="zh-Hant">
{# 第一行宣告這是 HTML5 網頁；lang="zh-Hant" 表示網頁語言是繁體中文 #}
<head>
  {# head 放網頁設定，不會顯示在畫面上 #}
  {# charset=utf-8：用 UTF-8 編碼，中文才不會變亂碼 #}
  <meta charset="utf-8">
  {# viewport：讓手機用正常大小顯示，不會縮成一小塊 #}
  <meta name="viewport" content="width=device-width, initial-scale=1">
  {# title：瀏覽器分頁上顯示的標題 #}
  <title>資料登記</title>
</head>
{# body 放畫面上看得到的內容；style 是 CSS 樣式：無襯線字型、四周留白 24 像素 #}
<body style="font-family: sans-serif; margin: 24px;">
  {# method="POST"：送出時用 POST 傳資料 #}
  {# 沒寫 action，所以會送回「同一個網址」，也就是 / #}
  <form method="POST">
    {# h2：標題（數字越小，字越大） #}
    <h2>資料登記表單</h2>
    {# 只有 error 有內容時，才顯示這行紅字錯誤訊息 #}
    {% if error %}<p style="color:red;">{{ error }}</p>{% endif %}
    {# name="student_id"：欄位的名字，Python 靠它取值：request.form.get("student_id") #}
    {# required：沒填的話，瀏覽器不讓你送出 #}
    {# br：換行 #}
    學號：<input type="text" name="student_id" required><br><br>
    {# type="email"：瀏覽器會檢查格式像不像 email #}
    信箱：<input type="email" name="email" required><br><br>
    {# 按下去就送出表單 #}
    <button type="submit">送出</button>
  </form>
</body>
</html>
"""


# ===== 6. 路由與處理函式 =====
# @app.route(...) 叫做「裝飾器」，意思是：有人連到網址 / 時，執行下面的 index()
# methods=["GET", "POST"]：這個網址接受兩種請求
#   GET  →「拿」：在網址列輸入網址、點連結
#   POST →「送」：送出表單
#   沒寫 methods 的話預設只接受 GET，送出表單會得到 405 Method Not Allowed
@app.route("/", methods=["GET", "POST"])
def index():
    # request 代表「這一次」的請求；request.method 的值是 "GET" 或 "POST"
    if request.method == "POST":
        # --- 讀取欄位 ---
        # 由內往外分三步：
        #   1. request.form.get("student_id")：取出 name="student_id" 欄位的值，
        #      欄位不存在時會得到 None
        #   2. ... or ""：左邊是 None 或空字串這類「假值」時，改用右邊的 ""
        #      （因為對 None 呼叫 .strip() 會報錯 AttributeError）
        #   3. .strip()：去掉頭尾的空白，例如 " A123 " → "A123"
        student_id = (request.form.get("student_id") or "").strip()
        email = (request.form.get("email") or "").strip()

        # --- 檢查有沒有填 ---
        # 空字串 "" 在 Python 裡算是「假」，所以 not "" 的結果是 True。
        # 這行讀作：「學號沒填，或信箱沒填」
        # HTML 雖然有 required，但瀏覽器的檢查可以被繞過，
        # 所以伺服器這邊一定要再檢查一次（後端檢查才是真正的防線）。
        if not student_id or not email:
            # 重新顯示表單，並把錯誤訊息傳給樣板裡的 error。
            # return 會立刻結束函式，後面的程式不會執行。
            return render_template_string(HTML_FORM, error="請填寫學號與信箱")

        # --- 產生時間 ---
        # 【改進1】datetime.now(TW)：取得台灣的現在時間
        # .strftime(格式)：把時間轉成字串，結果像 2026-12-03 14:05:09
        #   %Y 西元年  %m 月  %d 日  %H 時（24 小時制）  %M 分  %S 秒
        #   注意大小寫：小寫 %m 是「月」，大寫 %M 是「分」
        timestamp = datetime.now(TW).strftime("%Y-%m-%d %H:%M:%S")

        # --- 寫進試算表 ---
        # try / except：先試著做 try 裡的事，出錯就改做 except 裡的事，
        # 網站不會因此當掉。寫入雲端可能因為網路斷線、試算表沒共用、
        # 超過 Google 用量限制而失敗。
        try:
            # [時間, 學號, 信箱] 是一個 list，依序寫進新一列的 A、B、C 欄。
            # append_row 會加在現有資料的下一列；
            # 建議先在試算表第一列手動打好標題：時間、學號、信箱。
            # gspread 預設把值「原樣存入」：學號 00123 不會被改成數字 123，
            # 有人輸入 =公式 也不會被執行。
            sheet.append_row([timestamp, student_id, email])
        except Exception:
            # 【改進3】錯誤細節可能含有內部資訊，不直接顯示給使用者。
            # app.logger.exception 會把完整錯誤記錄下來，
            # 在終端機或 Render 的 Logs 頁面看得到。
            app.logger.exception("寫入 Google Sheets 失敗")
            return render_template_string(HTML_FORM, error="寫入失敗，請稍後再試")

        # 【改進2】寫入成功後「轉址」到 /success，而不是直接回傳成功頁。
        # 如果直接回傳，使用者在成功頁按重新整理，瀏覽器會再送一次表單，
        # 試算表就會多一筆重複的資料。
        #   redirect(...)     ：叫瀏覽器改用 GET 去開另一個網址
        #   url_for("success")：依函式名稱 success 找出它的網址，也就是 /success
        return redirect(url_for("success"))

    # 不是 POST（只是打開網頁）→ 顯示空白表單；error=None 表示沒有錯誤訊息
    return render_template_string(HTML_FORM, error=None)


# 【改進2】送出成功後會轉到這裡。這一頁是用 GET 打開的，
# 所以重新整理只會重開這一頁，不會重複寫入。
@app.route("/success")
def success():
    # 函式直接回傳一段字串，Flask 會自動包成網頁送給瀏覽器。
    # <h3> 是標題；<a href='/'> 是連回首頁的連結。
    # HTML 屬性用單引號 '/'，因為外層的 Python 字串已經用了雙引號。
    return "<h3>送出成功！資料已直接存入雲端。</h3><a href='/'>再填一筆</a>"


# ===== 7. 啟動網站 =====
# 直接執行 python app.py 時，__name__ 的值是 "__main__"，條件成立，網站啟動。
# 被別的程式匯入時（例如 Render 上用 gunicorn app:app 啟動），
# __name__ 是模組名稱 "app"，這段不會執行，改由 gunicorn 負責運行網站。
#   gunicorn app:app → 前面的 app 是檔名 app.py，後面的 app 是上面的 app = Flask(...)
if __name__ == "__main__":
    # app.run()：啟動 Flask 內建的開發用伺服器（適合測試，正式上線用 gunicorn）
    # host="0.0.0.0"：接受來自任何網路的連線
    #   預設的 127.0.0.1 只有本機能連；改成 0.0.0.0 後，同一個 Wi-Fi 的手機
    #   也能用「電腦的 IP:5000」連進來（防火牆要允許）
    # port=5000：在本機用瀏覽器開 http://127.0.0.1:5000
    app.run(host="0.0.0.0", port=5000)
