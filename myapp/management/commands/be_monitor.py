# myapp/management/commands/be_monitor.py
#
# BE 실시간 모니터: HW 1초 기록·AI② 판정·알림·FE 처리를 한 화면에서 본다.
#
# 예)
#   python manage.py be_monitor                 # http://127.0.0.1:8765
#   python manage.py be_monitor --port 9000 --api-port 8000
#
# - 127.0.0.1에만 열린다. ngrok은 Django 개발 서버(8000)만 전달하므로 이 화면은
#   외부에서 열 수 없다.
# - DB를 읽기만 한다. 3초마다 /data(JSON)를 다시 읽어 화면을 갱신한다.

import json
import statistics
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from django.core.management.base import BaseCommand
from django.db import connection
from django.db.models import Count
from django.db.models.functions import Coalesce, TruncSecond
from django.utils import timezone

from myapp.models import (
    Alert,
    AlertStatusHistory,
    BridgeAIState,
    Device,
    DeviceMeasurement,
    ImpactEvent,
)


def _iso(value):
    return value.isoformat() if value else None


def _secs(now, value):
    return round((now - value).total_seconds(), 1) if value else None


def _api_alive(port):
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/api/v1/bridges/", timeout=1
        ) as response:
            return response.status == 200
    except Exception:
        return False


def _part(method, uri, agent):
    if uri.startswith("/api/v1/measurements") and method == "POST":
        return "HW"
    if agent.startswith("infrium-edge-monitor"):
        return "HW"
    if uri.startswith("/api/v1/ai2-"):
        return "AI2"
    if "Mozilla" in agent:
        return "FE"
    return "ETC"


def ngrok_status(ngrok_port):
    # ngrok 에이전트 로컬 API(기본 4040)에서 터널과 최근 요청을 읽는다.
    result = {"ok": False, "public_url": None, "parts": {}, "requests": []}
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{ngrok_port}/api/tunnels", timeout=1) as r:
            tunnels = json.load(r).get("tunnels", [])
        with urllib.request.urlopen(
            f"http://127.0.0.1:{ngrok_port}/api/requests/http?limit=100", timeout=1
        ) as r:
            requests = json.load(r).get("requests", [])
    except Exception:
        return result

    result["ok"] = bool(tunnels)
    if tunnels:
        result["public_url"] = tunnels[0].get("public_url")

    now = timezone.now()
    parts = {key: {"last_at": None, "since": None, "count_1m": 0, "errors": 0, "total": 0,
                   "last_uri": None, "last_status": None} for key in ("HW", "AI2", "FE")}
    rows = []
    for req in requests:
        try:
            start = datetime.fromisoformat(req["start"])
        except (KeyError, ValueError):
            continue
        method = req["request"].get("method", "")
        uri = req["request"].get("uri", "")
        agent = (req["request"].get("headers", {}).get("User-Agent") or [""])[0]
        status = (req.get("response") or {}).get("status_code", 0)
        part = _part(method, uri, agent)
        rows.append({
            "at": start.isoformat(), "part": part, "method": method, "uri": uri,
            "status": status, "ms": round(req.get("duration", 0) / 1e6),
        })
        info = parts.get(part)
        if info is None:
            continue
        info["total"] += 1
        if status == 0 or status >= 400:
            info["errors"] += 1
        if (now - start).total_seconds() <= 60:
            info["count_1m"] += 1
        if info["last_at"] is None:
            info["last_at"] = start.isoformat()
            info["since"] = _secs(now, start)
            info["last_uri"] = f"{method} {uri}"
            info["last_status"] = status

    result["parts"] = parts
    result["requests"] = rows[:60]
    return result


def collect(bridge_id, minutes, api_port, ngrok_port=4040):
    now = timezone.now()
    since = now - timedelta(minutes=minutes)
    kst_midnight = (now + timedelta(hours=9)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(hours=9)

    rows_qs = (
        DeviceMeasurement.objects.filter(bridge__bridge_id=bridge_id)
        .annotate(t=Coalesce("measured_at", "received_at"))
        .select_related("device")
    )

    # ---------- HW ----------
    devices = []
    for device in Device.objects.filter(bridge__bridge_id=bridge_id):
        last = rows_qs.filter(device=device).order_by("-ingested_at").first()
        recent = rows_qs.filter(device=device, ingested_at__gte=now - timedelta(minutes=1))
        devices.append(
            {
                "device_id": device.device_id,
                "is_active": device.is_active,
                "last_ingested_at": _iso(last.ingested_at) if last else None,
                "since_ingested": _secs(now, last.ingested_at) if last else None,
                "last_delay": round((last.ingested_at - last.received_at).total_seconds(), 1)
                if last
                else None,
                "rows_1m": recent.count(),
                "temperature_c": last.temperature_c if last else None,
                "temperature_valid": last.temperature_valid if last else None,
            }
        )

    series_rows = list(
        rows_qs.filter(t__gte=since)
        .order_by("t")
        .values(
            "t",
            "delta_peak_g",
            "vibration_rms_g",
            "clips",
            "missed",
            "sampling_hz",
            "samples",
        )
    )
    peaks = [r["delta_peak_g"] for r in series_rows if r["delta_peak_g"] is not None]
    peak_median = statistics.median(peaks) if peaks else None
    hz_values = [r["sampling_hz"] for r in series_rows if r["sampling_hz"]]
    hz_median = statistics.median(hz_values) if hz_values else None

    gaps = []
    for prev, cur in zip(series_rows, series_rows[1:]):
        gap = (cur["t"] - prev["t"]).total_seconds()
        if gap > 2.5:
            gaps.append({"from": _iso(prev["t"]), "to": _iso(cur["t"]), "seconds": round(gap, 1)})

    expected = int(minutes * 60)
    series = [
        {
            "t": _iso(r["t"]),
            "peak": r["delta_peak_g"],
            "rms": r["vibration_rms_g"],
            "clips": r["clips"],
            "missed": r["missed"],
        }
        for r in series_rows
    ]

    latest_rows = []
    for r in rows_qs.order_by("-t")[:40]:
        latest_rows.append(
            {
                "t": _iso(r.t),
                "ingested_at": _iso(r.ingested_at),
                "delay": round((r.ingested_at - r.received_at).total_seconds(), 1),
                "x": r.x_g,
                "y": r.y_g,
                "z": r.z_g,
                "temp": r.temperature_c,
                "temp_valid": r.temperature_valid,
                "rms": r.vibration_rms_g,
                "peak": r.delta_peak_g,
                "hz": r.sampling_hz,
                "samples": r.samples,
                "clips": r.clips,
                "missed": r.missed,
            }
        )

    # ---------- AI② ----------
    state = (
        BridgeAIState.objects.filter(bridge__bridge_id=bridge_id)
        .select_related("latest_event")
        .first()
    )
    ai = {
        "ai_status_at": _iso(state.ai_status_at) if state else None,
        "since_status": _secs(now, state.ai_status_at) if state else None,
        "ai1_state": state.ai1_state if state else None,
        "display_mode": state.display_mode if state else None,
        "models": state.models_state if state else [],
    }

    events_qs = ImpactEvent.objects.filter(bridge__bridge_id=bridge_id, demo=False)
    today_counts = dict(
        events_qs.filter(backend_received_at__gte=kst_midnight)
        .values_list("risk_level")
        .annotate(n=Count("id"))
    )

    events = []
    alerts_by_event = {
        a.impact_event_id: a
        for a in Alert.objects.filter(impact_event__in=events_qs).only(
            "id", "impact_event_id", "status", "is_read"
        )
    }
    for e in events_qs.order_by("-impact_at")[:60]:
        alert = alerts_by_event.get(e.id)
        events.append(
            {
                "impact_at": _iso(e.impact_at),
                "received_at": _iso(e.backend_received_at),
                "delay": round((e.backend_received_at - e.impact_at).total_seconds(), 1),
                "model": e.ai1_model,
                "ratio": e.score_ratio,
                "level": e.risk_level,
                "score": e.risk_score,
                "hold_code": e.hold_code,
                "alert_id": alert.id if alert else None,
                "alert_status": alert.status if alert else None,
                "alert_read": alert.is_read if alert else None,
            }
        )

    # ---------- 알림 ----------
    alerts_qs = Alert.objects.filter(bridge__bridge_id=bridge_id)
    alerts = {
        "unconfirmed": alerts_qs.filter(status="UNCONFIRMED").count(),
        "unread": alerts_qs.filter(is_read=False).count(),
        "total": alerts_qs.count(),
    }

    # ---------- 기록 피드 ----------
    feed = []
    batches = (
        rows_qs.filter(ingested_at__gte=now - timedelta(minutes=3))
        .annotate(sec=TruncSecond("ingested_at"))
        .values("sec")
        .annotate(n=Count("id"))
        .order_by("-sec")[:15]
    )
    for b in batches:
        feed.append({"at": _iso(b["sec"]), "kind": "hw", "text": f"HW 1초 기록 {b['n']}건 저장"})
    for e in events_qs.filter(backend_received_at__gte=now - timedelta(hours=6)).order_by(
        "-backend_received_at"
    )[:15]:
        alert = alerts_by_event.get(e.id)
        tail = f" → 알림 {alert.id}" if alert else ""
        feed.append(
            {
                "at": _iso(e.backend_received_at),
                "kind": "event",
                "level": e.risk_level,
                "text": f"AI② GRADE_EVENT {e.ai1_model} r={e.score_ratio:.2f} {e.risk_level}{tail}"
                if e.score_ratio is not None
                else f"AI② GRADE_EVENT {e.ai1_model} {e.risk_level}{tail}",
            }
        )
    for h in AlertStatusHistory.objects.filter(alert__bridge__bridge_id=bridge_id).select_related(
        "changed_by"
    ).order_by("-changed_at")[:10]:
        who = h.changed_by.username if h.changed_by else "-"
        feed.append(
            {
                "at": _iso(h.changed_at),
                "kind": "fe",
                "text": f"FE 알림 {h.alert_id} {h.from_status} → {h.to_status} ({who})",
            }
        )
    for a in alerts_qs.filter(read_at__isnull=False).order_by("-read_at")[:10]:
        feed.append({"at": _iso(a.read_at), "kind": "fe", "text": f"FE 알림 {a.id} 읽음"})
    feed.sort(key=lambda item: item["at"] or "", reverse=True)

    return {
        "now": _iso(now),
        "bridge_id": bridge_id,
        "minutes": minutes,
        "server": {"db": True, "api": _api_alive(api_port), "api_port": api_port},
        "ngrok": ngrok_status(ngrok_port),
        "hw": {
            "devices": devices,
            "rows_window": len(series_rows),
            "expected_window": expected,
            "gaps": gaps[-20:],
            "peak_median": peak_median,
            "hz_median": hz_median,
        },
        "series": series,
        "rows": latest_rows,
        "ai": ai,
        "today": today_counts,
        "events": events,
        "alerts": alerts,
        "feed": feed[:40],
    }


class Command(BaseCommand):
    help = "BE 실시간 모니터 화면을 127.0.0.1에서 연다 (읽기 전용)."

    def add_arguments(self, parser):
        parser.add_argument("--port", type=int, default=8765)
        parser.add_argument("--api-port", type=int, default=8000)
        parser.add_argument("--bridge-id", default="BRIDGE_DEV")
        parser.add_argument("--ngrok-port", type=int, default=4040)

    def handle(self, *args, **options):
        bridge_id = options["bridge_id"]
        api_port = options["api_port"]
        ngrok_port = options["ngrok_port"]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, body, content_type):
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                url = urlparse(self.path)
                try:
                    if url.path == "/":
                        self._send(200, PAGE, "text/html; charset=utf-8")
                    elif url.path == "/data":
                        query = parse_qs(url.query)
                        minutes = max(1, min(60, int(query.get("minutes", ["10"])[0])))
                        payload = collect(bridge_id, minutes, api_port, ngrok_port)
                        self._send(200, json.dumps(payload, ensure_ascii=False), "application/json")
                    else:
                        self._send(404, "not found", "text/plain")
                except Exception as exc:  # 화면에 오류를 보여 준다
                    self._send(500, json.dumps({"error": str(exc)}), "application/json")
                finally:
                    connection.close()

        server = ThreadingHTTPServer(("127.0.0.1", options["port"]), Handler)
        self.stdout.write(
            self.style.SUCCESS(f"BE 실시간 모니터: http://127.0.0.1:{options['port']}  (Ctrl+C로 종료)")
        )
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()


PAGE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>BE 실시간 모니터</title>
<style>
  :root {
    --bg:#f5f5f5; --card:#fff; --line:#e6e6e6; --text:#1f1f1f; --muted:#6b6b6b;
    --ok:#3a9a3a; --caution:#e9b53f; --warning:#e08b5a; --danger:#cf4440; --held:#8a8a8a;
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text);
         font-family:"Pretendard","Apple SD Gothic Neo","Malgun Gothic",sans-serif; }
  .wrap { max-width:1320px; margin:0 auto; padding:24px 56px 40px; }
  h1 { font-size:21px; margin:0 0 6px; }
  .sub { color:var(--muted); font-size:13px; margin-bottom:20px; }
  .cards { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:12px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px 16px; }
  .label { font-size:12px; color:var(--muted); margin-bottom:6px; }
  .big { font-size:22px; font-weight:700; line-height:1.25; }
  .small { font-size:12px; color:var(--muted); margin-top:6px; line-height:1.5; }
  .ok { color:var(--ok); } .warn { color:var(--warning); } .bad { color:var(--danger); } .mute { color:var(--held); }
  .dot { display:inline-block; width:12px; height:12px; border-radius:50%; margin-right:6px; vertical-align:-1px; }
  .badge { display:inline-block; padding:2px 8px; border-radius:10px; font-size:12px; font-weight:700; color:#fff; }
  .b-NORMAL{background:var(--ok)} .b-CAUTION{background:var(--caution);color:#3a2a00}
  .b-WARNING{background:var(--warning)} .b-DANGER{background:var(--danger)} .b-HELD{background:var(--held)}
  .counts { margin-top:8px; font-size:13px; }
  .counts span.badge { margin-right:4px; }
  .panel { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px 16px; margin-bottom:12px; }
  .panel h2 { font-size:14px; margin:0 0 6px; }
  .legend { font-size:12px; color:var(--muted); }
  .legend i { display:inline-block; width:9px; height:9px; border-radius:50%; margin:0 4px 0 10px; }
  .grid2 { display:grid; grid-template-columns:1.45fr 1fr; gap:12px; }
  .scroll { max-height:420px; overflow:auto; }
  table { width:100%; border-collapse:collapse; font-size:12.5px; }
  th { text-align:left; color:var(--muted); font-weight:600; padding:7px 8px; border-bottom:1px solid var(--line);
       position:sticky; top:0; background:#fff; }
  td { padding:7px 8px; border-bottom:1px solid #f0f0f0; white-space:nowrap; }
  td.num, th.num { text-align:right; font-variant-numeric:tabular-nums; }
  td.c-warn { background:#fdf0e6; color:#a24f1d; font-weight:600; }
  td.c-bad { background:#fbe6e5; color:#a52a26; font-weight:700; }
  td.c-mute { color:var(--held); }
  tr.gap td { background:#fff7e0; color:#8a6200; font-size:12px; }
  .feed { font-family:Consolas,"D2Coding",monospace; font-size:12px; line-height:1.55; max-height:420px; overflow:auto; }
  .feed div { padding:2px 0; border-bottom:1px dashed #f0f0f0; }
  .feed .t { color:var(--muted); margin-right:6px; }
  .feed .hw { color:#4a4a4a; } .feed .fe { color:#2f6db0; }
  .feed .DANGER { color:var(--danger); font-weight:700; } .feed .WARNING { color:var(--warning); font-weight:700; }
  .feed .CAUTION { color:#a07a10; }
  svg text { font-size:11px; fill:#777; }
  #tip { position:fixed; pointer-events:none; background:#222; color:#fff; font-size:12px; padding:6px 8px;
         border-radius:6px; display:none; white-space:pre; z-index:10; }
  .err { color:var(--danger); font-size:13px; margin-bottom:10px; }
  select { font-size:12px; margin-left:8px; }
  .links { display:grid; grid-template-columns:1.2fr 1fr 1fr 1fr; gap:10px; margin-top:6px; }
  .link { border:1px solid var(--line); border-radius:10px; padding:10px 12px; }
  .link .name { font-size:12px; color:var(--muted); }
  .link .st { font-size:16px; font-weight:700; margin:4px 0; }
  .link .meta { font-size:12px; color:var(--muted); line-height:1.5; word-break:break-all; }
  tr.dim td { color:#a8a8a8; }
  .p-HW { color:#4a7a2a; font-weight:700; } .p-AI2 { color:#8a4fb0; font-weight:700; }
  .p-FE { color:#2f6db0; font-weight:700; } .p-ETC { color:#888; }
</style>
</head>
<body>
<div class="wrap">
  <h1>BE 실시간 모니터</h1>
  <div class="sub">HW 1초 기록 수신 · AI② 판정 수신 · 알림·FE 처리 · 3초마다 갱신 · 이 화면은 이 컴퓨터에서만 열림
    <select id="minutes"><option value="5">최근 5분</option><option value="10" selected>최근 10분</option>
    <option value="30">최근 30분</option><option value="60">최근 60분</option></select></div>
  <div id="err" class="err"></div>

  <div class="cards">
    <div class="card"><div class="label">BE 서버</div><div class="big" id="c-server">-</div><div class="small" id="c-server-s"></div></div>
    <div class="card"><div class="label">HW 1초 기록 (HW → BE)</div><div class="big" id="c-hw">-</div><div class="small" id="c-hw-s"></div></div>
    <div class="card"><div class="label">AI② 상태 (AI_STATUS)</div><div class="big" id="c-ai">-</div><div class="small" id="c-ai-s"></div></div>
    <div class="card"><div class="label">오늘 실측 판정 · 알림</div><div class="big" id="c-ev">-</div><div class="counts" id="c-ev-s"></div></div>
  </div>

  <div class="panel">
    <h2>연동 상태 (외부 요청 · ngrok)</h2>
    <div class="links" id="links"></div>
  </div>

  <div class="panel">
    <h2>1초 기록 최대 변화폭(Delta Peak) · 로그 눈금</h2>
    <div class="legend">세로선 = 충격 판정(색 = 등급) · 빨간 점 = 포화 샘플 · 노란 띠 = 수신 공백(2.5초 초과)
      <i style="background:#555"></i>Delta Peak <i style="background:#9bbbe0"></i>RMS
      <i style="background:var(--caution)"></i>주의 <i style="background:var(--warning)"></i>경고
      <i style="background:var(--danger)"></i>위험</div>
    <svg id="chart" width="100%" height="260"></svg>
  </div>

  <div class="grid2">
    <div class="panel">
      <h2>충격 판정 이력 (최신순, 실측)</h2>
      <div class="scroll"><table>
        <thead><tr><th>충격 시각 (KST)</th><th>모델</th><th class="num">r</th><th>등급</th><th class="num">점수</th>
        <th class="num">충격→BE</th><th>알림</th></tr></thead><tbody id="t-events"></tbody></table></div>
    </div>
    <div class="panel">
      <h2>수신 기록 (HW · AI② · FE)</h2>
      <div class="feed" id="feed"></div>
    </div>
  </div>

  <div class="panel">
    <h2>서버 요청 기록 (ngrok, 최신순)</h2>
    <div class="legend">FE 정기 조회(200)는 흐리게 · 4xx/5xx·무응답은 빨강</div>
    <div class="scroll" style="max-height:300px"><table>
      <thead><tr><th>시각 (KST)</th><th>파트</th><th>요청</th><th class="num">상태</th><th class="num">처리 ms</th></tr></thead>
      <tbody id="t-req"></tbody></table></div>
  </div>

  <div class="panel">
    <h2>최근 1초 기록 (최신순)</h2>
    <div class="legend">빨강 = 포화·큰 변화(중앙값 10배 이상) · 주황 = 누락 샘플·변화(3배 이상)·샘플링 편차 5% 초과·저장 지연 30초 초과 · 회색 = 온도 무효</div>
    <div class="scroll"><table>
      <thead><tr><th>측정 시각 (KST)</th><th class="num">X g</th><th class="num">Y g</th><th class="num">Z g</th>
      <th class="num">온도 °C</th><th class="num">RMS g</th><th class="num">Peak g</th><th class="num">Hz</th>
      <th class="num">샘플</th><th class="num">포화</th><th class="num">누락</th><th class="num">저장 지연</th></tr></thead>
      <tbody id="t-rows"></tbody></table></div>
  </div>
</div>
<div id="tip"></div>
<script>
const LV = {NORMAL:"정상", CAUTION:"주의", WARNING:"경고", DANGER:"위험", HELD:"보류"};
const COLOR = {NORMAL:"#3a9a3a", CAUTION:"#e9b53f", WARNING:"#e08b5a", DANGER:"#cf4440", HELD:"#8a8a8a"};
const $ = id => document.getElementById(id);
const kst = iso => { if (!iso) return "-"; const d = new Date(new Date(iso).getTime() + 9*3600e3);
  return d.toISOString().slice(5,10).replace("-",". ") + " " + d.toISOString().slice(11,19); };
const kstT = iso => iso ? new Date(new Date(iso).getTime() + 9*3600e3).toISOString().slice(11,19) : "-";
const f = (v, n=3) => v === null || v === undefined ? "-" : Number(v).toFixed(n);
const ago = s => s === null || s === undefined ? "기록 없음" : (s < 60 ? `${s.toFixed(0)}초 전` : s < 3600 ? `${(s/60).toFixed(0)}분 전` : `${(s/3600).toFixed(1)}시간 전`);
const cls = (s, okMax, warnMax) => s === null ? "bad" : s <= okMax ? "ok" : s <= warnMax ? "warn" : "bad";
const badge = lv => lv ? `<span class="badge b-${lv}">${LV[lv] || lv}</span>` : "";

function cards(d) {
  const sv = d.server;
  $("c-server").innerHTML = sv.api ? '<span class="ok"><span class="dot" style="background:var(--ok)"></span>동작 중</span>'
                                   : '<span class="bad"><span class="dot" style="background:var(--danger)"></span>API 응답 없음</span>';
  $("c-server-s").textContent = `DB 연결 정상 · API 127.0.0.1:${sv.api_port} · ${d.bridge_id}`;

  const dev = d.hw.devices[0];
  if (dev) {
    const c = cls(dev.since_ingested, 15, 60);
    $("c-hw").innerHTML = `<span class="${c}">${ago(dev.since_ingested)}</span>`;
    const ratio = d.hw.expected_window ? (100 * d.hw.rows_window / d.hw.expected_window) : 0;
    const rc = ratio >= 95 ? "ok" : ratio >= 80 ? "warn" : "bad";
    $("c-hw-s").innerHTML = `최근 1분 ${dev.rows_1m}건 · 최근 ${d.minutes}분 <span class="${rc}">${d.hw.rows_window}/${d.hw.expected_window} (${ratio.toFixed(0)}%)</span><br>`
      + `공백 ${d.hw.gaps.length}회 · 저장 지연 ${f(dev.last_delay,1)}초 · 온도 ${dev.temperature_valid ? f(dev.temperature_c,1)+"°C" : '<span class="mute">무효</span>'}`;
  } else { $("c-hw").innerHTML = '<span class="bad">장치 없음</span>'; $("c-hw-s").textContent = ""; }

  const ai = d.ai;
  const ac = cls(ai.since_status, 30, 120);
  $("c-ai").innerHTML = `<span class="${ac}">${ai.ai1_state || "-"}</span>`;
  const models = (ai.models || []).map(m => `${m.ai1_model || m.model_family} ${m.hw_state_code || ""}`).join(", ");
  $("c-ai-s").innerHTML = `마지막 <span class="${ac}">${kstT(ai.ai_status_at)} (${ago(ai.since_status)})</span> · 표시 ${ai.display_mode || "-"}<br>${models || "모델 상태 없음"}`;

  const t = d.today; const total = Object.values(t).reduce((a,b)=>a+b,0);
  $("c-ev").innerHTML = `${total}건 · 알림 미확인 <span class="${d.alerts.unconfirmed ? "bad" : "ok"}">${d.alerts.unconfirmed}</span>`;
  $("c-ev-s").innerHTML = ["NORMAL","CAUTION","WARNING","DANGER","HELD"].filter(k => t[k]).map(k => `${badge(k)} ${t[k]}`).join(" &nbsp;")
    + `<div class="small">미읽음 ${d.alerts.unread} · 전체 알림 ${d.alerts.total}</div>`;
}

function chart(d) {
  const svg = $("chart"); const W = svg.clientWidth || 1200, H = 260;
  const L = 48, R = 12, T = 10, B = 26;
  const end = new Date(d.now).getTime(), start = end - d.minutes*60e3;
  const x = t => L + (W-L-R) * (new Date(t).getTime() - start) / (end - start);
  const lo = Math.log10(0.005), hi = Math.log10(10);
  const y = v => T + (H-T-B) * (1 - (Math.log10(Math.max(v, 0.005)) - lo) / (hi - lo));
  let s = "";
  [0.01, 0.03, 0.1, 0.3, 1, 3, 8].forEach(v => {
    s += `<line x1="${L}" x2="${W-R}" y1="${y(v)}" y2="${y(v)}" stroke="${v===8?"#e7a0a0":"#eee"}" ${v===8?'stroke-dasharray="4 3"':""}/>`;
    s += `<text x="${L-6}" y="${y(v)+4}" text-anchor="end">${v}</text>`;
  });
  s += `<text x="${W-R}" y="${y(8)-4}" text-anchor="end" fill="#c55">±8g 범위</text>`;
  for (let i = 0; i <= 5; i++) { const t = start + (end-start)*i/5;
    s += `<text x="${x(t)}" y="${H-8}" text-anchor="middle">${kstT(new Date(t).toISOString())}</text>`; }
  d.hw.gaps.forEach(g => { const a = Math.max(x(g.from), L), b = Math.min(x(g.to), W-R);
    if (b > a) s += `<rect x="${a}" y="${T}" width="${b-a}" height="${H-T-B}" fill="#ffe9a8" opacity=".55" data-tip="수신 공백 ${g.seconds}초\n${kstT(g.from)} → ${kstT(g.to)}"/>`; });
  d.events.filter(e => new Date(e.impact_at).getTime() >= start).forEach(e => {
    const xx = x(e.impact_at);
    s += `<line x1="${xx}" x2="${xx}" y1="${T}" y2="${H-B}" stroke="${COLOR[e.level]||"#999"}" stroke-width="2" opacity=".85"
      data-tip="${e.model} ${LV[e.level]||e.level} r=${f(e.ratio,2)}\n충격 ${kstT(e.impact_at)} · BE ${f(e.delay,1)}초 후${e.alert_id?"\n알림 "+e.alert_id:""}"/>`;
  });
  const pts = d.series.filter(p => p.peak !== null);
  if (pts.length) {
    s += `<polyline fill="none" stroke="#9bbbe0" stroke-width="1" points="${d.series.filter(p=>p.rms!==null).map(p => `${x(p.t)},${y(p.rms)}`).join(" ")}"/>`;
    s += `<polyline fill="none" stroke="#555" stroke-width="1.2" points="${pts.map(p => `${x(p.t)},${y(p.peak)}`).join(" ")}"/>`;
    const med = d.hw.peak_median || 0;
    pts.forEach(p => {
      const big = med && p.peak >= med*10, mid = med && p.peak >= med*3;
      if (p.clips > 0 || big || mid) {
        const c = p.clips > 0 || big ? "#cf4440" : "#e08b5a";
        s += `<circle cx="${x(p.t)}" cy="${y(p.peak)}" r="${p.clips>0?4.5:3}" fill="${c}"
          data-tip="${kstT(p.t)}\nPeak ${f(p.peak,3)}g · RMS ${f(p.rms,4)}g\n포화 ${p.clips} · 누락 ${p.missed}"/>`;
      }
    });
  } else {
    s += `<text x="${W/2}" y="${H/2}" text-anchor="middle">최근 ${d.minutes}분 1초 기록 없음</text>`;
  }
  svg.innerHTML = s;
}

const PART = {HW:"HW → BE", AI2:"AI② → BE", FE:"FE → BE", ETC:"기타"};
function links(d) {
  const n = d.ngrok;
  const dot = c => `<span class="dot" style="background:var(--${c})"></span>`;
  let html = `<div class="link"><div class="name">외부 주소 (ngrok → 127.0.0.1:${d.server.api_port})</div>`
    + (n.ok ? `<div class="st ok">${dot("ok")}연결됨</div><div class="meta">${n.public_url || ""}</div>`
            : `<div class="st bad">${dot("danger")}ngrok 응답 없음</div><div class="meta">ngrok이 꺼졌거나 4040 API가 닫혀 있음</div>`)
    + `</div>`;
  const limits = {HW:[20,60], AI2:[30,120], FE:[30,120]};
  ["HW","AI2","FE"].forEach(k => {
    const p = (n.parts || {})[k];
    if (!n.ok || !p) { html += `<div class="link"><div class="name">${PART[k]}</div><div class="st mute">-</div></div>`; return; }
    const c = p.since === null ? "bad" : cls(p.since, limits[k][0], limits[k][1]);
    const color = c === "ok" ? "ok" : c === "warn" ? "warning" : "danger";
    const errTxt = p.errors ? `<span class="bad">오류 ${p.errors}</span>` : "오류 0";
    html += `<div class="link"><div class="name">${PART[k]}</div>
      <div class="st ${c}">${dot(color)}${p.since === null ? "요청 없음" : ago(p.since)}</div>
      <div class="meta">최근 1분 ${p.count_1m}건 · ${errTxt} (최근 ${p.total}건 중)<br>${p.last_uri ? p.last_uri.slice(0,60) + " → " + p.last_status : ""}</div></div>`;
  });
  $("links").innerHTML = html;
}

function reqs(d) {
  const rs = (d.ngrok && d.ngrok.requests) || [];
  $("t-req").innerHTML = rs.map(r => {
    const bad = r.status === 0 || r.status >= 400;
    const dim = r.part === "FE" && r.method === "GET" && r.status === 200;
    return `<tr class="${dim ? "dim" : ""}"><td>${kstT(r.at)}</td><td class="p-${r.part}">${PART[r.part]}</td>
      <td>${r.method} ${r.uri.length > 70 ? r.uri.slice(0,70) + "…" : r.uri}</td>
      <td class="num ${bad ? "c-bad" : ""}">${r.status || "무응답"}</td><td class="num">${r.ms}</td></tr>`;
  }).join("") || '<tr><td colspan="5" class="c-mute">ngrok 요청 기록 없음</td></tr>';
}

function events(d) {
  $("t-events").innerHTML = d.events.map(e => {
    const dc = e.delay > 300 ? "c-bad" : e.delay > 30 ? "c-warn" : "";
    const al = e.alert_id ? `${e.alert_id} · ${e.alert_status}${e.alert_read ? "" : " · 미읽음"}` : '<span class="mute">-</span>';
    const alc = e.alert_id && e.alert_status === "UNCONFIRMED" ? "c-warn" : "";
    return `<tr><td>${kst(e.impact_at)}</td><td>${e.model}</td><td class="num">${f(e.ratio,2)}</td><td>${badge(e.level)}</td>
      <td class="num">${f(e.score,1)}</td><td class="num ${dc}">${f(e.delay,1)}초</td><td class="${alc}">${al}</td></tr>`;
  }).join("") || '<tr><td colspan="7" class="c-mute">실측 판정 없음</td></tr>';
}

function rows(d) {
  const med = d.hw.peak_median || 0, hz = d.hw.hz_median || 0;
  let html = "", prev = null;
  d.rows.forEach(r => {
    if (prev) { const gap = (new Date(prev.t) - new Date(r.t)) / 1000;
      if (gap > 2.5) html += `<tr class="gap"><td colspan="12">↑ 수신 공백 ${gap.toFixed(1)}초</td></tr>`; }
    const pc = med && r.peak >= med*10 ? "c-bad" : med && r.peak >= med*3 ? "c-warn" : "";
    const hc = hz && r.hz && Math.abs(r.hz - hz)/hz > 0.05 ? "c-warn" : "";
    const tc = r.temp_valid ? "" : "c-mute";
    html += `<tr><td>${kst(r.t)}</td><td class="num">${f(r.x,4)}</td><td class="num">${f(r.y,4)}</td><td class="num">${f(r.z,4)}</td>
      <td class="num ${tc}">${r.temp_valid ? f(r.temp,1) : "무효"}</td><td class="num">${f(r.rms,4)}</td>
      <td class="num ${pc}">${f(r.peak,4)}</td><td class="num ${hc}">${f(r.hz,1)}</td><td class="num">${r.samples ?? "-"}</td>
      <td class="num ${r.clips>0?"c-bad":""}">${r.clips ?? "-"}</td><td class="num ${r.missed>0?"c-warn":""}">${r.missed ?? "-"}</td>
      <td class="num ${r.delay>30?"c-warn":""}">${f(r.delay,1)}초</td></tr>`;
    prev = r;
  });
  $("t-rows").innerHTML = html || '<tr><td colspan="12" class="c-mute">1초 기록 없음</td></tr>';
}

function feed(d) {
  $("feed").innerHTML = d.feed.map(i => `<div class="${i.kind} ${i.level||""}"><span class="t">${kstT(i.at)}</span>${i.text}</div>`).join("")
    || '<div class="mute">최근 기록 없음</div>';
}

async function tick() {
  try {
    const r = await fetch(`/data?minutes=${$("minutes").value}`, {cache:"no-store"});
    const d = await r.json();
    if (d.error) throw new Error(d.error);
    $("err").textContent = "";
    cards(d); links(d); chart(d); events(d); rows(d); feed(d); reqs(d);
  } catch (e) {
    $("err").textContent = "갱신 실패: " + e.message;
    $("c-server").innerHTML = '<span class="bad">모니터 연결 끊김</span>';
  }
}
const tip = $("tip");
document.addEventListener("mousemove", ev => {
  const t = ev.target.getAttribute && ev.target.getAttribute("data-tip");
  if (t) { tip.style.display = "block"; tip.textContent = t; tip.style.left = ev.clientX + 12 + "px"; tip.style.top = ev.clientY + 12 + "px"; }
  else tip.style.display = "none";
});
$("minutes").addEventListener("change", tick);
tick(); setInterval(tick, 3000);
</script>
</body>
</html>
"""
