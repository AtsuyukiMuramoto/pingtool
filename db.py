import sqlite3
import csv
from flask import g
from config import DB_FILE

def get_ping_history(columns=None, days=14):
    """
    ping_historyテーブルから指定カラム・指定日数分の履歴データを取得
    columns: list[str] or None（Noneなら全カラム）
    days: 何日前まで取得するか（本日含まずdays日前まで）
    戻り値: (columns, [row, ...])
    """
    db = get_db()
    cur = db.cursor()
    # カラム指定
    # PRAGMAでDB上のカラム順を取得
    cur.execute("PRAGMA table_info(ping_history)")
    pragma_columns = [row[1] for row in cur.fetchall()]
    if columns is None:
        columns = pragma_columns
    # columnsの順序をDBの順序に合わせる
    columns_sorted = [c for c in pragma_columns if c in columns]
    col_str = ', '.join(columns_sorted)
    # 本日を含む直近days日分
    query = f"SELECT {col_str} FROM ping_history WHERE date(timestamp) >= date('now', '-{days - 1} days', 'localtime') AND date(timestamp) <= date('now', 'localtime') ORDER BY timestamp DESC"
    cur.execute(query)
    rows = cur.fetchall()
    return columns_sorted, rows


def get_db():
    """アプリケーションコンテキスト内でDB接続を維持する"""
    if 'db' not in g:
        g.db = sqlite3.connect(DB_FILE)
        g.db.row_factory = sqlite3.Row
    return g.db

def close_db(e=None):
    """アプリケーションコンテキスト終了時にDB接続を閉じる"""
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    """データベーステーブルを初期化（存在しない場合のみ作成）"""
    db = sqlite3.connect(DB_FILE)
    cur = db.cursor()
    # ターゲットテーブル: area_idとaddressの組み合わせをユニークに + created_at
    cur.execute('''
        CREATE TABLE IF NOT EXISTS targets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            area_id TEXT NOT NULL,
            area_name TEXT NOT NULL,
            so_id TEXT NOT NULL,
            device_name TEXT NOT NULL,
            address TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(area_id, address)
        )
    ''')
    # 履歴テーブル
    cur.execute('''
        CREATE TABLE IF NOT EXISTS ping_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            target_id INTEGER,
            area_id TEXT,
            so_id TEXT,
            device_name TEXT,
            address TEXT,
            status TEXT,
            avg_rtt REAL,
            raw_output TEXT,
            FOREIGN KEY (target_id) REFERENCES targets (id)
        )
    ''')
    db.commit()
    db.close()
    print("Database initialized.")

def import_csv_to_db(csv_file_path):
    """CSVファイルからターゲットをインポートし、差分を返す"""
    db = get_db()
    cur = db.cursor()

    # CSVから新しいデータを読み込む
    new_targets = set()
    try:
        with open(csv_file_path, newline='', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row.get('address'):
                    continue
                new_targets.add(
                    (row['area_id'], row['area_name'], row['so_id'], row['device_name'], row['address'])
                )
    except FileNotFoundError:
        return {'error': f'File not found: {csv_file_path}'}
    except Exception as e:
        return {'error': f'Error reading CSV: {e}'}

    # DBから現在のデータを読み込む
    cur.execute("SELECT area_id, area_name, so_id, device_name, address FROM targets")
    current_targets = set(cur.fetchall())

    # 差分を計算（追加のみ）
    added = new_targets - current_targets
    removed = set()  # 削除は行わない

    # 追加処理（created_atは自動でCURRENT_TIMESTAMP）
    if added:
        cur.executemany(
            "INSERT INTO targets (area_id, area_name, so_id, device_name, address) VALUES (?, ?, ?, ?, ?)",
            list(added)
        )

    db.commit()

    return {
        "added": [dict(zip(['area_id', 'area_name', 'so_id', 'device_name', 'address'], r)) for r in added],
        "removed": [dict(zip(['area_id', 'area_name', 'so_id', 'device_name', 'address'], r)) for r in removed],
    }
