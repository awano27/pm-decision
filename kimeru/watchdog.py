"""An independent read-only heartbeat check, and an explicit supervisor for daily only."""
import argparse
import json
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from . import control, fsutil, health, notify


def _hours(value):
    try:
        start, end = (datetime.strptime(s, "%H:%M").time() for s in value.split("-"))
    except ValueError:
        raise argparse.ArgumentTypeError("監視時間は 08:00-18:00 のように指定してください") from None
    if start == end:
        raise argparse.ArgumentTypeError("開始と終了に異なる時刻を指定してください")
    return start, end


def _integer(low, high):
    def parse(value):
        n = int(value)
        if not low <= n <= high:
            raise argparse.ArgumentTypeError(f"{low}〜{high} の整数を指定してください")
        return n
    return parse


def add_arguments(parser):
    parser.add_argument("--watch", action="store_true", help="別のプロセスで監視を継続。Ctrl+C で終了")
    parser.add_argument("--notify", action="store_true", help="--watch 中の異常と更新再開を PC に通知")
    parser.add_argument("--hours", type=_hours, default="08:00-18:00", metavar="HH:MM-HH:MM",
                        help="PC の現地時刻での監視時間（既定 08:00-18:00）")
    parser.add_argument("--weekends", action="store_true", help="土日に始まる時間帯も監視")
    parser.add_argument("--grace-minutes", type=_integer(0, 1440), default=15, help="開始時刻からの猶予（既定 15 分）")
    parser.add_argument("--stale-minutes", type=_integer(1, 1440),
                        help="更新遅れの判定（既定は 15 分と運転間隔の 2 倍の長い方）")
    parser.add_argument("--poll-seconds", type=_integer(1, 3600), default=60, help="監視間隔（既定 60 秒）")


@dataclass(frozen=True)
class Observation:
    status: str
    message: str
    alert: bool = False
    muted: bool = False
    intake: str = ""


def _opening(now, args):
    """Local wall clock. A shift spanning midnight belongs to the day it started."""
    start, end = args.hours
    day = now.date()
    if start > end and now.time() < end:
        day -= timedelta(days=1)
    if not args.weekends and day.weekday() >= 5:
        return None
    opening = datetime.combine(day, start)
    closing = datetime.combine(day, end) + timedelta(days=int(start > end))
    return opening if opening <= now < closing else None


def _intake(data):
    """Only the recorded cycle can be checked. No counts imply coverage during the gap."""
    states = data.get("states")
    states = states if isinstance(states, dict) else {}
    sources = []
    for key in ("pull_teams", "pull_ado", "pull_alerts"):
        status = states.get(key)
        if status == "off":
            continue
        label = health.STATES.get(status, "不明") if isinstance(status, str) else "不明"
        sources.append(f"{health.LABELS[key]} {label}")

    def count(key):
        n = health._count(data.get(key))
        return f"{n} 件" if n is not None else "不明"

    return "直近の記録　" + " / ".join([*sources, f"未処理 {count('waiting')}", f"次回繰越 {count('left')}"])


def inspect(out, args, now):
    """Use the current file only. Yesterday's .bak cannot prove today's process is alive."""
    now = now.astimezone()
    local = now.replace(tzinfo=None)
    opening = _opening(local, args)
    if opening is None:
        return Observation("off", "監視時間外です。")
    try:
        state = control.read(out) if control.enabled() else None
    except (OSError, ValueError, RecursionError):
        state = {"mode": "stop", "recovered": True}
    if state and state["mode"] == "stop":
        if state.get("recovered"):
            return Observation("control", "停止設定を読めません。control.json を確認してください。", True)
        return Observation("paused", "停止指示が有効です。")
    quiet = state and control.quiet_enabled() and control._until(state["until"])
    muted = bool(quiet and local < quiet)
    grace = local < opening + timedelta(minutes=args.grace_minutes)

    def problem(status, message):
        if grace:
            return Observation("grace", "監視開始直後の猶予中です。" + message)
        return Observation(status, message, alert=True, muted=muted)

    try:
        data = json.loads((Path(out) / "health.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return problem("missing", "運転記録がありません。記録先と daily の起動を確認してください。")
    except (OSError, ValueError, RecursionError):
        data = None
    at = health._time(data.get("at")) if isinstance(data, dict) else None
    if at is None:
        return problem("invalid", "health.json の更新時刻を読めません。記録先とファイルを確認してください。")
    age = (now - at).total_seconds()
    if age < -60:
        return problem("clock", "更新時刻が未来です。PC の時計とタイムゾーンを確認してください。")
    interval = health._count(data.get("interval")) or 0
    limit = args.stale_minutes * 60 if args.stale_minutes else max(900, 2 * min(interval, 86400))
    stamp = f"最終更新 {at:%Y-%m-%d %H:%M}。"
    if age >= limit:
        return problem("stale", f"監視時間内の更新が遅れています。{stamp}運転画面や定期タスクの実行状況を確認してください。")
    if data.get("stopped"):
        return Observation("busy", stamp + "停止中または他の処理が実行中です。")
    if data.get("live") is False:
        return Observation("dry", stamp + "送信なしの実行です。送信ありの運転は未確認です。")
    info = "" if data.get("good") else "処理の成否は health で確認してください。"
    return Observation("recent", stamp + info, muted=muted, intake=_intake(data))


def _toast(title, body):
    try:
        if notify.toast_enabled():
            return notify.show_toast(title, body) == "shown"
    except Exception:
        print("PC 通知に失敗しました。監視は継続します。", flush=True)
    return False


def _watch(out, args):
    previous, incident, announced = None, None, False
    while True:
        fsutil.refresh(Path(out) / "watchdog.lock")
        now = datetime.now().astimezone()
        result = inspect(out, args, now)
        if result.status != previous:
            print(f"{now:%Y-%m-%d %H:%M}　{result.message}", flush=True)
            if result.alert:
                print("同じ記録先で health と diagnose --no-probe を確認してください。", flush=True)
        if result.alert:
            incident = incident or now
            if args.notify and not result.muted and not announced:
                announced = _toast("Kimeru の運転を確認", result.message)
        elif result.status == "recent" and incident:
            note = (f"{incident:%m/%d %H:%M} に検知した異常の後、更新を確認しました。"
                    "最終正常時刻からの取り込み漏れを Teams・ADO 等の元の記録と照合してください。")
            print(result.intake, note, sep="\n", flush=True)
            if announced and not result.muted:
                _toast("Kimeru の更新を確認", note)
            incident, announced = None, False
        elif result.status in ("paused", "off"):
            incident, announced = None, False
        previous = result.status
        time.sleep(args.poll_seconds)


def _marker(out, token):
    return Path(out) / f".daily-idle-{token.hex}"


def idle(out, token, seconds, report):
    """The child clears the idle marker before *any* new cycle or graceful exit."""
    if not health._snapshot(report, datetime.now())["good"]:
        time.sleep(seconds)
        return
    marker = _marker(out, token)
    marker.touch(exist_ok=False)
    try:
        time.sleep(seconds)
    finally:
        marker.unlink()


def supervise(out, argv):
    """Only restart our own child, once, after a hard exit while idle. Never restart from a stale heartbeat."""
    args = [sys.executable, "-m", "kimeru", *argv]
    args.remove("--restart-on-error")
    token = uuid.uuid4()
    marker = _marker(out, token)
    try:
        result = subprocess.run([*args, "--idle-token", str(token)])
        # Normal exit, usage error, HUP, INT, TERM or Windows console interruption.
        if result.returncode in (0, 2, -1, -2, -15, 129, 130, 143, -1073741510, 3221225786) or not marker.is_file():
            marker.unlink(missing_ok=True)
            return result.returncode
        marker.unlink()
        quiet = control.quiet_until(out)
        if control.current(out) == "stop" or (quiet and quiet > datetime.now()):
            return result.returncode
        print("正常処理後の待機中に異常終了したため、同じ運転を 1 回だけ再起動します。", flush=True)
        return subprocess.run(args).returncode
    except OSError:
        print("継続運転の起動または待機状態を確認できません。手動で確認してください。")
        return 1


def run(out, args):
    if args.notify and not args.watch:
        print("PC 通知には --watch と --notify を一緒に指定してください。")
        return 2
    start, end = args.hours
    duration = (end.hour * 60 + end.minute - start.hour * 60 - start.minute) % 1440
    if args.grace_minutes >= duration:
        print("開始時刻からの猶予は監視時間より短くしてください。")
        return 2
    if not args.watch:
        result = inspect(out, args, datetime.now())
        print(result.message)
        if result.alert:
            print("同じ記録先で health と diagnose --no-probe を確認してください。")
        return int(result.alert)
    from . import demo, tryout
    if tryout.is_try_folder(out) or (Path(out) / demo.MARK).exists():
        print("体験またはデモの記録先です。daily の記録先を指定してください。")
        return 2
    try:
        with fsutil.exclusive(Path(out) / "watchdog.lock", stale_sec=86400) as held:
            if not held:
                print("この記録先は既に監視中です。")
                return 2
            print("稼働監視を開始します。Ctrl+C で監視だけを終了します。", flush=True)
            _watch(out, args)
    except KeyboardInterrupt:
        print("稼働監視を終了しました。")
        return 0
    except OSError:
        print("監視用のロックを作成できません。記録先と権限を確認してください。")
        return 1
