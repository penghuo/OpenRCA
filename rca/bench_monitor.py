"""Benchmark runner with active monitoring.

Runs run_agent_standard as a subprocess, tails its log, and checks health every 10s.
Kills and reports if: stall detected, empty trajectory, or high timeout rate.
"""
import subprocess
import time
import os
import sys
import glob
import json

WORK_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
RESULT_CSV = os.path.join(WORK_DIR, 'test/result/Bank/agent-kiro-sisyphus.csv')
LOG_FILE = os.path.join(WORK_DIR, 'test/kiro-bank-bench.log')
MONITOR_INTERVAL = 10  # seconds
STALL_THRESHOLD = 1200  # 20 min with no new row = stall


def count_rows(path):
    if not os.path.exists(path):
        return 0
    with open(path) as f:
        return max(0, sum(1 for _ in f) - 1)  # minus header


def check_latest_trajectory():
    """Check the most recent trajectory notebook for empty output."""
    pattern = os.path.join(WORK_DIR, 'test/monitor/Bank/agent-kiro-sisyphus/*/trajectory/*.ipynb')
    files = sorted(glob.glob(pattern), key=os.path.getmtime)
    if not files:
        return None, None
    latest = files[-1]
    size = os.path.getsize(latest)
    return latest, size


def tail_log(path, last_pos):
    """Read new lines from log file since last_pos."""
    if not os.path.exists(path):
        return last_pos, []
    with open(path) as f:
        f.seek(last_pos)
        new_lines = f.readlines()
        return f.tell(), new_lines


def main():
    args = sys.argv[1:]
    start_idx = 0
    timeout = 900
    for i, a in enumerate(args):
        if a == '--start-idx' and i + 1 < len(args):
            start_idx = int(args[i + 1])
        if a == '--timeout' and i + 1 < len(args):
            timeout = int(args[i + 1])

    cmd = [
        sys.executable, '-m', 'rca.run_agent_standard',
        '--agent', 'kiro', '--dataset', 'Bank',
        '--timeout', str(timeout), '--start_idx', str(start_idx),
    ]

    print(f"[monitor] Starting benchmark: {' '.join(cmd)}")
    print(f"[monitor] Log: {LOG_FILE}")
    print(f"[monitor] Results: {RESULT_CSV}")
    print(f"[monitor] Monitoring every {MONITOR_INTERVAL}s, stall threshold {STALL_THRESHOLD}s")
    print(f"[monitor] ---")

    log_f = open(LOG_FILE, 'w')
    proc = subprocess.Popen(
        cmd, stdout=log_f, stderr=subprocess.STDOUT,
        cwd=WORK_DIR,
    )

    last_row_count = count_rows(RESULT_CSV)
    last_row_time = time.time()
    log_pos = 0
    timeouts = 0
    completed = 0

    try:
        while proc.poll() is None:
            time.sleep(MONITOR_INTERVAL)

            # 1. Tail log — relay new output
            log_pos, new_lines = tail_log(LOG_FILE, log_pos)
            for line in new_lines:
                line = line.rstrip()
                # Surface key events
                if any(k in line for k in ['Score:', 'Prediction:', 'ERROR', 'timed out']):
                    print(f"[bench] {line}")

            # 2. Check row count progress
            rows = count_rows(RESULT_CSV)
            if rows > last_row_count:
                completed = rows
                elapsed_since_last = time.time() - last_row_time
                last_row_count = rows
                last_row_time = time.time()
                print(f"[monitor] Progress: {rows}/398 queries done (+1 in {elapsed_since_last:.0f}s)")

                # 3. Check timeout rate
                if os.path.exists(RESULT_CSV):
                    import pandas as pd
                    df = pd.read_csv(RESULT_CSV)
                    timeouts = len(df[df['prediction'].str.contains('Timeout', na=False)])
                    timeout_rate = timeouts / len(df) if len(df) > 0 else 0
                    if len(df) >= 5 and timeout_rate > 0.3:
                        print(f"[monitor] ⚠️  HIGH TIMEOUT RATE: {timeouts}/{len(df)} = {timeout_rate:.0%}")

                    # Check last 3 scores
                    if len(df) >= 3:
                        last3 = df.tail(3)['score'].tolist()
                        if all(s == 0.0 for s in last3):
                            print(f"[monitor] ⚠️  Last 3 queries all scored 0.0")

            elif time.time() - last_row_time > STALL_THRESHOLD:
                stall_min = (time.time() - last_row_time) / 60
                print(f"[monitor] 🚨 STALL DETECTED: no new result in {stall_min:.0f} min")

                # Check trajectory for empty output
                traj, traj_size = check_latest_trajectory()
                if traj and traj_size is not None and traj_size < 200:
                    print(f"[monitor] 🚨 EMPTY TRAJECTORY: {traj} ({traj_size} bytes)")
                    print(f"[monitor] Killing benchmark — likely kiro-cli hang")
                    proc.kill()
                    proc.wait()
                    print(f"[monitor] Benchmark killed. Resume with --start-idx {completed}")
                    sys.exit(2)

    except KeyboardInterrupt:
        print(f"\n[monitor] Interrupted. {completed}/398 done. Resume with --start-idx {completed}")
        proc.kill()
        proc.wait()
        sys.exit(1)

    proc.wait()
    final_rows = count_rows(RESULT_CSV)
    print(f"[monitor] Benchmark finished. {final_rows}/398 queries completed. Exit code: {proc.returncode}")


if __name__ == '__main__':
    main()
