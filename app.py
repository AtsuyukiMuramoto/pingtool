
# -------------------------------
# import, app, 認証, DB設定
# -------------------------------

# -------------------------------
# import, app, 認証, DB設定
# -------------------------------
from flask import (Flask, request, render_template, Response, g,
                   redirect, url_for, flash, jsonify, stream_with_context)
from functools import wraps
import os
import time
import csv
import io
from datetime import datetime
from werkzeug.utils import secure_filename

import config
import db
from ping_logic import run_pings_in_parallel

app = Flask(__name__)
app.config.from_object(config)

# -------------------------------
# 認証
# -------------------------------
def check_auth(username, password):
    return username == app.config['USERNAME'] and password == app.config['PASSWORD']

def authenticate():
    return Response('Authentication required', 401, {'WWW-Authenticate': 'Basic realm="Login Required"'})

def requires_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.authorization
        if not auth or not check_auth(auth.username, auth.password):
            return authenticate()
        return f(*args, **kwargs)
    return decorated

# -------------------------------
# DB設定
# -------------------------------
# アプリケーションコンテキストが終了する際にDB接続を閉じる
@app.teardown_appcontext
def close_connection(exception):
    db.close_db(exception)

# -------------------------------
# サジェストAPI・Ajax API
# -------------------------------

def check_api_token():
    api_token = request.headers.get('X-API-TOKEN')
    return api_token and api_token == getattr(config, 'API_TOKEN', None)

@app.route('/suggest/area')
def suggest_area():
    if not check_api_token():
        return jsonify({'error': 'invalid token'}), 401
    q = request.args.get('q', '').strip()
    cur = db.get_db().cursor()
    if q:
        cur.execute("SELECT DISTINCT area_id, area_name FROM targets WHERE area_id LIKE ? OR area_name LIKE ? ORDER BY area_id LIMIT 10", (f"%{q}%", f"%{q}%"))
    else:
        cur.execute("SELECT DISTINCT area_id, area_name FROM targets ORDER BY area_id LIMIT 10")
    results = [
        {"area_id": row[0], "area_name": row[1]} for row in cur.fetchall()
    ]
    return jsonify(results)

@app.route('/suggest/so')
def suggest_so():
    if not check_api_token():
        return jsonify({'error': 'invalid token'}), 401
    q = request.args.get('q', '').strip()
    cur = db.get_db().cursor()
    if q:
        cur.execute("SELECT DISTINCT so_id FROM targets WHERE so_id LIKE ? ORDER BY so_id LIMIT 10", (f"%{q}%",))
    else:
        cur.execute("SELECT DISTINCT so_id FROM targets ORDER BY so_id LIMIT 10")
    results = [row[0] for row in cur.fetchall()]
    return jsonify(results)

@app.route('/filter_targets')
def filter_targets():
    if not check_api_token():
        return jsonify({'error': 'invalid token'}), 401
    area_id = request.args.get('area_id', '').strip()
    so_id = request.args.get('so_id', '').strip()
    cur = db.get_db().cursor()
    query = "SELECT * FROM targets WHERE 1=1"
    params = []
    if area_id:
        query += " AND area_id = ?"
        params.append(area_id)
    if so_id:
        query += " AND so_id = ?"
        params.append(so_id)
    cur.execute(query, params)
    targets = [dict(row) for row in cur.fetchall()]
    # 最新Ping結果
    latest_status = {}
    for t in targets:
        cur.execute("SELECT status, timestamp FROM ping_history WHERE target_id = ? ORDER BY timestamp DESC LIMIT 1", (t['id'],))
        row = cur.fetchone()
        if row:
            latest_status[t['id']] = {"status": row[0], "timestamp": row[1]}
        else:
            latest_status[t['id']] = {"status": None, "timestamp": None}
    return jsonify({"targets": targets, "latest_status": latest_status})


# -------------------------------
# Flask ルート
# -------------------------------
@app.route("/", methods=["GET", "POST"])
@requires_auth
def index():
    database = db.get_db()
    cur = database.cursor()

    # フィルタリング条件の取得（部分一致検索対応）
    filter_area_text = request.args.get('area_text', '').strip()
    filter_so_text = request.args.get('so_text', '').strip()

    # エリア候補はサジェスト用に一部だけ取得
    cur.execute("SELECT DISTINCT area_id, area_name FROM targets ORDER BY area_id LIMIT 50")
    areas = cur.fetchall()

    # SOID候補（サジェスト用）
    so_ids = []

    # 表示するターゲットリストを取得（初期表示は最新100件）
    query = "SELECT * FROM targets WHERE 1=1"
    params = []
    if filter_area_text:
        query += " AND (area_id LIKE ? OR area_name LIKE ?)"
        params.extend([f"%{filter_area_text}%", f"%{filter_area_text}%"])
    if filter_so_text:
        query += " AND so_id LIKE ?"
        params.append(f"%{filter_so_text}%")
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(app.config['MAX_HISTORY_DISPLAY'])
    cur.execute(query, params)
    targets = cur.fetchall()

    # 各ターゲットの最新ping履歴を取得
    target_ids = [row['id'] for row in targets]
    latest_status = {}
    if target_ids:
        qmarks = ','.join(['?'] * len(target_ids))
        cur.execute(f'''
            SELECT t.id as target_id, h.status, h.timestamp
            FROM targets t
            LEFT JOIN (
                SELECT target_id, MAX(timestamp) as max_time
                FROM ping_history
                WHERE target_id IN ({qmarks})
                GROUP BY target_id
            ) latest ON t.id = latest.target_id
            LEFT JOIN ping_history h ON h.target_id = t.id AND h.timestamp = latest.max_time
            WHERE t.id IN ({qmarks})
        ''', target_ids + target_ids)
        for row in cur.fetchall():
            latest_status[row['target_id']] = {
                'status': row['status'],
                'timestamp': row['timestamp']
            }
    # フィルタ条件に基づきtargets取得
        query = "SELECT * FROM targets WHERE 1=1"
        params = []
        if filter_area_text:
            query += " AND (area_id LIKE ? OR area_name LIKE ?)"
            params.extend([f"%{filter_area_text}%", f"%{filter_area_text}%"])
        if filter_so_text:
            query += " AND so_id LIKE ?"
            params.append(f"%{filter_so_text}%")
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(app.config['MAX_HISTORY_DISPLAY'])
        cur.execute(query, params)
        targets = cur.fetchall()

    if request.method == "POST":
        # 個別Ping or 一括Ping処理
        ping_target_id = request.form.get('ping_target_id')

        if ping_target_id:
            cur.execute("SELECT * FROM targets WHERE id = ?", (ping_target_id,))
            targets_to_ping = [dict(row) for row in cur.fetchall()]
        else:
            if not filter_area_text and not filter_so_text:
                flash("エリアまたはSOIDで絞り込んでから一括Pingを実行してください。", "warning")
                return redirect(url_for('index'))

            # フィルタ条件で再取得
            query = "SELECT * FROM targets WHERE 1=1"
            params = []
            if filter_area_text:
                query += " AND (area_id LIKE ? OR area_name LIKE ?)"
                params.extend([f"%{filter_area_text}%", f"%{filter_area_text}%"])
            if filter_so_text:
                query += " AND so_id LIKE ?"
                params.append(f"%{filter_so_text}%")
            query += " ORDER BY created_at DESC LIMIT ?"
            params.append(app.config['MAX_HISTORY_DISPLAY'])
            cur.execute(query, params)
            targets_to_ping = [dict(row) for row in cur.fetchall()]

            # AREAID重複チェック
            area_ids = set(t['area_id'] for t in targets_to_ping)
            if len(area_ids) > 1:
                flash("一括Pingは同一AREAIDのみ実行可能です。複数AREAIDが混在しています。", "danger")
                return redirect(url_for('index'))

        if not targets_to_ping:
            flash("Ping対象の機器が見つかりませんでした。", "warning")
            return redirect(url_for('index'))

        results = run_pings_in_parallel(targets_to_ping)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for res in results:
            cur.execute(
                """INSERT INTO ping_history 
                   (timestamp, target_id, area_id, so_id, device_name, address, status, avg_rtt, raw_output)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (timestamp, res['target_id'], res['area_id'], res['so_id'], 
                 res['device_name'], res['address'], res['status'], res['avg_rtt'], res['raw_output'])
            )
        database.commit()
        flash(f"{len(results)}件のPingを実行しました。詳細は履歴ページを確認してください。", "success")
        return redirect(url_for('history'))

    # AREAIDユニークセットをPython側で作成
    areaid_set = set([row['area_id'] for row in targets])
    return render_template('index.html',
                           targets=targets,
                           areas=areas,
                           so_ids=so_ids,
                           filter_area_text=filter_area_text,
                           filter_so_text=filter_so_text,
                           latest_status=latest_status,
                           areaid_set=areaid_set)


@app.route("/history")
@requires_auth
def history():
    cur = db.get_db().cursor()
    cur.execute("SELECT * FROM ping_history ORDER BY timestamp DESC, id DESC LIMIT ?", (app.config['MAX_HISTORY_DISPLAY'],))
    rows = cur.fetchall()
    # timestampごとにグループ化
    from collections import OrderedDict
    grouped = OrderedDict()
    for row in rows:
        ts = row['timestamp']
        if ts not in grouped:
            grouped[ts] = []
        grouped[ts].append(row)
    return render_template('history.html', grouped=grouped)

@app.route("/admin", methods=["GET", "POST"])
@requires_auth
def admin():
    diff_result = None
    if request.method == "POST":
        if 'csv_file' not in request.files:
            flash('ファイルが選択されていません', 'danger')
            return redirect(request.url)
        
        file = request.files['csv_file']
        if file.filename == '':
            flash('ファイルが選択されていません', 'danger')
            return redirect(request.url)

        if file and file.filename.endswith('.csv'):
            # 安全なファイル名にし、一時的に保存
            filename = secure_filename(file.filename)
            # Windowsでも動作するようにカレントディレクトリに保存
            filepath = os.path.join(os.getcwd(), filename)
            file.save(filepath)

            # DBにインポートして差分を取得
            diff_result = db.import_csv_to_db(filepath)
            if 'error' in diff_result:
                 flash(f"エラーが発生しました: {diff_result['error']}", "danger")
            else:
                flash('CSVのインポートが完了しました。', 'success')

    return render_template('admin.html', diff=diff_result)


@app.route('/export/csv', methods=["GET", "POST"])
@requires_auth
def export_csv():
    today_str = datetime.now().strftime('%Y-%m-%d')
    if request.method == "GET":
        # 出力形式選択フォームを表示
        return render_template('export_csv.html')

    # POST: フォームから出力形式を取得
    export_type = request.form.get('export_type', 'simple')
    # カラム選択
    all_columns = [
        'id', 'timestamp', 'target_id', 'area_id', 'so_id', 'device_name', 'address', 'status', 'avg_rtt', 'raw_output'
    ]
    if export_type == 'simple':
        columns = [c for c in all_columns if c != 'raw_output']
    else:
        columns = all_columns
    # 14日分の履歴データ取得（本日を含む）
    columns, history_data = db.get_ping_history(columns=columns, days=14)

    def generate():
        import io
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator='\n')
        # ヘッダー
        writer.writerow(columns)
        yield buffer.getvalue().encode('utf-8-sig')
        buffer.seek(0)
        buffer.truncate(0)
        # データ
        for row in history_data:
            row = [row[c] for c in columns]
            if not any(row):
                continue  # 空行はスキップ
            if 'avg_rtt' in columns:
                idx = columns.index('avg_rtt')
                try:
                    if row[idx] is not None:
                        row[idx] = int(round(float(row[idx])))
                except Exception:
                    pass
            writer.writerow(row)
            yield buffer.getvalue().encode('utf-8-sig')
            buffer.seek(0)
            buffer.truncate(0)

    # ファイル名を出力形式で分ける
    if export_type == 'simple':
        filename = f"ping_history_simple_{today_str}.csv"
    else:
        filename = f"ping_history_detail_{today_str}.csv"
    headers = {
        "Content-Disposition": f"attachment; filename={filename}"
    }
    return Response(stream_with_context(generate()), headers=headers, content_type="text/csv; charset=utf-8-sig")

if __name__ == "__main__":
    # アプリケーション起動時にDBを初期化
    db.init_db()
    # 本番環境では debug=True を削除または False に設定
    app.run(port=8080, debug=True)
