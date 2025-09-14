# ping_logic.py
import subprocess
import platform
import re
from concurrent.futures import ThreadPoolExecutor

def ping_device(target):
    """
    指定されたターゲットに3回pingを実行し、結果を返す。
    1回でも成功すれば成功とみなし、成功したpingの平均応答時間を計算する。
    """
    address = target['address']
    is_windows = platform.system().lower() == "windows"
    
    # OSに応じたpingコマンドとエンコーディングを設定
    command = ["ping", "-n" if is_windows else "-c", "1", "-W" if not is_windows else "-w", "1000", address]
    encoding = "cp932" if is_windows else "utf-8"

    success_times = []
    full_output = []
    
    for _ in range(3): # 3回実行
        try:
            try:
                output = subprocess.check_output(command, text=True, encoding=encoding, errors="replace", timeout=2)
            except UnicodeDecodeError:
                # cp932で失敗した場合はutf-8で再試行
                output = subprocess.check_output(command, text=True, encoding="utf-8", errors="replace", timeout=2)
            full_output.append(output)

            # 応答時間(ms)を正規表現で抽出（日本語・英語・=や<両対応）
            # 例: "時間 =4ms" "time=4ms" "time<1ms"
            match = re.search(r'(?:time[=<]|時間[=<]|time=|時間=)([\d\.]+)\s*ms', output, re.IGNORECASE)
            if match:
                success_times.append(float(match.group(1)))
            # TTLや応答キーワードで成功判定（日本語・英語）はstatus判定のみで、RTTには加えない

        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            # 失敗した場合の出力も記録
            full_output.append(str(e.output) if hasattr(e, 'output') else str(e))
        except Exception as e:
            full_output.append(f"An unexpected error occurred: {e}")

    # もしsuccess_timesが空なら、ping統計の「平均 = xxms」からも抽出を試みる
    if not success_times:
        for out in full_output:
            # 例: "平均 = 4ms"（日本語Windows）
            avg_match = re.search(r'平均\s*=\s*([\d\.]+)\s*ms', out)
            if avg_match:
                success_times.append(float(avg_match.group(1)))
                break

    # 結果をまとめる
    raw_output_str = "\n--- PING SEPARATOR ---\n".join(full_output)

    # エラー応答が含まれる場合は必ずFail
    error_patterns = [
        r'要求がタイムアウトしました',
        r'宛先ホストに到達できません',
        r'一般エラー',
        r'host unreachable',
        r'request timed out',
        r'destination host unreachable',
        r'could not find host',
    ]
    is_error = False
    for out in full_output:
        for pat in error_patterns:
            if re.search(pat, out, re.IGNORECASE):
                is_error = True
                break
        if is_error:
            break

    # 成功判定: RTTが1つでも取れた or TTL等で成功キーワードが出た
    any_success = bool(success_times)
    if not any_success and not is_error:
        for out in full_output:
            if re.search(r'(TTL=\d+|ttl=\d+|応答|Reply from|bytes=\d+)', out, re.IGNORECASE):
                any_success = True
                break

    if any_success and not is_error:
        status = "Success"
        avg_rtt = int(round(sum(success_times) / len(success_times))) if success_times else None
    else:
        status = "Fail"
        avg_rtt = None

    return {
        "target_id": target['id'],
        "area_id": target['area_id'],
        "so_id": target['so_id'],
        "device_name": target['device_name'],
        "address": address,
        "status": status,
        "avg_rtt": avg_rtt,
        "raw_output": raw_output_str
    }

def run_pings_in_parallel(targets):
    """ThreadPoolExecutorを使って複数のpingを並列実行する"""
    results = []
    with ThreadPoolExecutor(max_workers=20) as executor:
        future_to_target = {executor.submit(ping_device, target): target for target in targets}
        for future in future_to_target:
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                target = future_to_target[future]
                results.append({
                    "target_id": target['id'],
                    "area_id": target['area_id'],
                    "so_id": target['so_id'],
                    "device_name": target['device_name'],
                    "address": target['address'],
                    "status": "Error",
                    "avg_rtt": None,
                    "raw_output": f"Failed to execute ping task: {e}"
                })
    return results