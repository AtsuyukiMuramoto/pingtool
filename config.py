# config.py
import os

# アプリケーションのベースディレクトリ
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# データベース設定
DB_FILE = os.path.join(BASE_DIR, "ping_tool_v2.db")

# 認証情報
USERNAME = "admin"
PASSWORD = "password" # より安全なパスワードに変更してください

# アプリケーションの秘密鍵 (セッション管理などに使用)
SECRET_KEY = "012345678" # 実行前に必ず変更してください

# 表示する履歴の最大件数
MAX_HISTORY_DISPLAY = 100

# APIトークン（必要に応じて外部サービス連携用） ajaxを一度諦めました
#API_TOKEN = "012345678"  # 必要に応じて設定