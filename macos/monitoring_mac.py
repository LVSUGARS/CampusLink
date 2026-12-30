"""macOS 延迟采样（/sbin/ping）与 30 天掉线统计。"""
import json
import re
import subprocess
import time


def ping():
    proc = subprocess.run(
        ["/sbin/ping", "-c", "1", "-W", "1500", "www.msftconnecttest.com"],
        capture_output=True,
        text=True,
        timeout=4,
    )
    if proc.returncode != 0:
        return None
    m = re.search(r"time[=<]\s*([0-9.]+)\s*ms", proc.stdout, re.I)
    if not m:
        return None
    return max(1, round(float(m[1])))


def sample(state, stop_event=None):
    samples = []
    icmp_error = False
    while not (stop_event and stop_event.is_set()):
        ssid = state.get("ssid", "")
        if ssid and state.get("internet") == "可访问":
            try:
                value = ping()
                icmp_error = False
                if ssid == state.get("ssid", ""):
                    samples = [*samples[-11:], value]
            except (OSError, subprocess.SubprocessError):
                icmp_error = True
                samples = []
        else:
            icmp_error = False
            samples = []
        received = [x for x in samples if x is not None]
        deltas = [abs(received[i] - received[i - 1]) for i in range(1, len(received))]
        limited = bool(
            state.get("internet") == "可访问"
            and (icmp_error or (len(samples) >= 2 and not received))
        )
        state["quality"] = dict(
            count=len(samples),
            latency=round(sum(received) / len(received)) if received else None,
            jitter=round(sum(deltas) / len(deltas)) if deltas else (0 if len(received) == 1 else None),
            loss=round(100 * (1 - len(received) / len(samples)), 1) if samples else None,
            limited=limited,
        )
        if stop_event:
            if stop_event.wait(5):
                break
        else:
            time.sleep(5)
        if ssid != state.get("ssid", ""):
            samples = []
            icmp_error = False


class History:
    def __init__(self, path):
        self.path = path
        self.records = []
        self.active = None
        self.tracking = False
        try:
            saved = json.loads(path.read_text(encoding="utf8"))
            self.records = [r for r in saved if r["end"] > time.time() - 30 * 86400][:500]
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def update(self, state, names, now):
        ssid = state["ssid"]
        if ssid:
            self.tracking = ssid in names or ssid == "WLAN（未授定位）"
        if not self.tracking:
            self.finish(now, "停止监测")
            return
        if not ssid:
            reason = "Wi-Fi 断开"
        elif state["portal"] == "未认证":
            reason = "认证失效"
        elif state["internet"] == "检测失败":
            reason = "外网检测失败"
        else:
            self.finish(now, "已恢复")
            return
        if not self.active:
            self.active = dict(start=now, reason=reason)

    def finish(self, now, result):
        if self.active:
            row = dict(self.active, end=max(now, self.active["start"]), result=result)
            self.active = None
            self.records = [row] + [r for r in self.records if r["end"] > now - 30 * 86400][:499]
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.records), encoding="utf8")
            temp.replace(self.path)

    def summary(self, now):
        rows = ([dict(self.active, end=now, result="未恢复")] if self.active else []) + self.records
        since = now - 86400
        recent = [r for r in rows if r["end"] >= since]
        return dict(
            count=len(recent),
            recovered=sum(r["result"] == "已恢复" for r in recent),
            seconds=sum(max(0, r["end"] - max(r["start"], since)) for r in recent),
            rows=[r for r in rows if r["end"] >= now - 30 * 86400][:20],
        )
