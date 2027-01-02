#!/usr/bin/env python3
"""APEX-Quant 每日盘后 30 秒决策邮件生成器（整合 ortho / meitian / ranker-brake 三大核心仓）。

架构依据（2021-12 ~ 2026-12 五年全市场通达信 10bp 现实滑点统一实证 + 1年逐日邮件执行模拟）：
  - 柱 1：超短涨停层 ORTHO-v2 极简 5 擎（Rebound-S+ v2 / G3半仓 / 23-B2+ / RL-Dragon+ / FORE-CM2）
         + RANKER-BRAKE 策略温度刹车总阀（近10笔闭环均值<0 实盘自动休眠）
  - 柱 2：非涨停形态突破 · 反包 V4 扩展（5Y 夏普 1.68 / 胜率 52.5% / MDD -4.5% / 5年全正）
  - 柱 3：中线缩量波段 · 波段 V8 动态回调（5Y 夏普 1.37 / 胜率 59.0% / MDD -5.6%）
  - 柱 4：龙头情绪接力 · 龙空龙 V10-Alpha+行业（25-26 单利 +322.1% / 夏普 4.54 / 含强市续持与 <7,000亿缩量半仓护栏）
  - 柱 5：龙虎榜机构资金流 · 机构净买精选/均衡 + D1-1 单日再启动观察 + 10cm 38-N3 零卖出(同业限1) + 20cm 机构零卖≥5,000万（半仓+5%止损）
  - 辅助：龙回头 V4.1 恐慌超跌（新增近10笔闭环自刹车，22年熊市压至 -9%，建议 ≤10% 轻仓）
  - 底仓：APEX-ETF 双核融合（50% ETF V4 5日动量 + 50% E6-A 20日5大对称篮子风险平价/商品CTA，29只干净池6Y卡玛1.93/25-26夏普2.36，压力测试全胜）
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import smtplib
import sys
import time
import urllib.error
import urllib.request
from email.header import Header
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    import markdown as md_lib
except ImportError:
    md_lib = None

CN = ZoneInfo("Asia/Shanghai")
SENDER = "846944611@qq.com"
TO = ["846944611@qq.com", "568774709@qq.com"]
SZSE_CAL_URL = "https://www.szse.cn/api/report/exchange/onepersistenthour/monthList"

CORE_REPOS = [
    ("ranker-brake", "Bowen389/ranker-brake", "RANKER-BRAKE · 策略温度刹车（2核直连）"),
    ("ortho", "Bowen389/ortho", "ORTHO-v2 · 极简五引擎正交矩阵"),
    ("meitian", "Bowen389/meitian", "MEITIAN · 龙空龙V10 / 反包V4 / 波段V8 / 机构全谱 / 龙回头 / ETF双核(V4+E6-A)"),
]

# Verified historical performance badges shown inline on EVERY preselected stock row
# Unified standard: 5Y (2021-12-09~2026-12-01, 10bp single-side slip + real stamp/comm, production slots);
# LHB tracks: 1Y (2025-11-25~2026-11-25, 30.2bp RT) or 24-26; ETF: 6Y (2021-01~2026-12, 5bp).
STRATEGY_BADGES: dict[str, str] = {
    "ortho.rebound_v2": "胜率 58.6% · 夏普 2.24 · MDD -19.3% (5Y统一 280笔)",
    "rebound_v2": "胜率 58.6% · 夏普 2.24 · MDD -19.3% (5Y统一 280笔)",
    "ortho.g3": "胜率 52.3% · 夏普 1.79 · 半仓MDD -56.9% · T+1 -7%止损 (5Y统一 482笔)",
    "g3": "胜率 52.3% · 夏普 1.79 · 半仓MDD -56.9% · T+1 -7%止损 (5Y统一 482笔)",
    "ortho.b2": "胜率 50.5% · 夏普 1.54 · 2槽MDD -27.0% (5Y统一 319笔)",
    "b2": "胜率 50.5% · 夏普 1.54 · 2槽MDD -27.0% (5Y统一 319笔)",
    "ortho.rl": "胜率 63.2% · 夏普 1.24 · 2槽MDD -35.0% (5Y统一 68笔)",
    "rl": "胜率 63.2% · 夏普 1.24 · 2槽MDD -35.0% (5Y统一 68笔)",
    "ortho.fore": "胜率 60.1% · 夏普 1.34 · MDD -5.5% (5Y统一 168笔)",
    "fore": "胜率 60.1% · 夏普 1.34 · MDD -5.5% (5Y统一 168笔)",
    "meitian.fore_cn7": "胜率 66.4% · 夏普 1.28 · MDD -7.1% (5Y统一 113笔全正)",
    "fore_cn7": "胜率 66.4% · 夏普 1.28 · MDD -7.1% (5Y统一 113笔全正)",
    "dragon": "25-26 单利 +322.4% · 5Y 夏普 2.50 / MDD -33.4% (<7千亿仅留皇冠)",
    "w2s_combob": "胜率 57.7% · 5Y夏普 2.12 · PF 1.92 · 0.6%滑点2.14 (5年全正 · 实盘保守1.4~1.7)",
    "breaktop": "胜率 84.2% · 均益 +6.80% · 最差 -4.94% · 夏普 1.70 (23-26 19笔 · 广度30~55%)",
    "pullback": "胜率 52.5% · 夏普 1.68 · MDD -4.5% (5Y统一 204笔全正)",
    "swing": "胜率 60.6% · 夏普 1.44 · MDD -5.6% (5Y统一 104笔)",
    "meitian.inst": "胜率 66.7% · 夏普 2.56 · MDD -3.45% (24-26 66笔)",
    "inst": "胜率 66.7% · 夏普 2.56 · MDD -3.45% (24-26 66笔)",
    "d1_1": "仅S/B/W单日榜 · 胜率 95.0% · 均益 +5.71% (24-26 20笔 · 小样本)",
    "d1_3": "仅S/B/W单日榜 · 胜率 56.3% · 均益 +2.51% (24-26 16笔 · T+4触发)",
    "meitian.n3_38": "胜率 53.4% · 夏普 3.29 · MDD -12.2% · 同业限1 (纯10cm 1Y 73笔)",
    "dmq.n3_38": "胜率 53.4% · 夏普 3.29 · MDD -12.2% · 同业限1 (纯10cm 1Y 73笔)",
    "n3_38": "胜率 53.4% · 夏普 3.29 · MDD -12.2% · 同业限1 (纯10cm 1Y 73笔)",
    "meitian.inst_20cm": "胜率 50.0% · 夏普 3.25 · 均益 +2.83% · PF 2.11 · MDD -6.4% (1Y 78笔)",
    "inst_20cm": "胜率 50.0% · 夏普 3.25 · 均益 +2.83% · PF 2.11 · MDD -6.4% (1Y 78笔)",
    "rebound41": "胜率 58.4% · 夏普 1.06 · 22年压至 -9% (近10笔自刹车 · ≤10%轻仓)",
    "etf_v4": "年化 +11.68% · 夏普 1.66 · MDD -6.03% (V4全池 21-26)",
    "etf_e6": "年化 +6.59% · 夏普 1.65 · MDD -3.93% · 含商品CTA (29只对称池 21-26)",
    "etf_dual": "50% V4 + 50% E6-A · 干净池卡玛 1.93 / 25-26夏普 2.36 / 压力B+C全正",
}

# Verified 龙空龙 V10-Alpha+行业 sub-mode win-rate & mean-return badges (25-26 2Y | 22-26 5Y, after 11bp fee + 30bp slip)
DRAGON_SUBMODE_BADGES: dict[str, str] = {
    "A+A2": "子模式[A2结构] 25-26: 8笔 胜率87.5% 均+12.12% ｜ 5年: 12笔 胜率75.0% 均+7.46%",
    "A_kawei": "子模式[A卡位] 25-26: 13笔 胜率84.6% 均+9.10% ｜ 5年: 29笔 胜率82.8% 均+11.41%",
    "A6": "子模式[A6强市6板] 25-26: 3笔 胜率100% 均+8.96% ｜ 5年: 6笔 胜率66.7% 均+3.06%",
    "A_dugao": "子模式[A独高] 25-26: 7笔 胜率85.7% 均+7.80% ｜ 5年: 17笔 胜率52.9% 均-1.51%",
    "A_binglie": "子模式[A并列] 25-26: 25笔 胜率76.0% 均+5.59% ｜ 5年: 48笔 胜率62.5% 均+0.93%",
    "D": "子模式[D活口总龙] 25-26: 7笔 胜率71.4% 均+3.59% ｜ 5年: 16笔 胜率56.2% 均+5.25%",
    "B": "子模式[B次高王#1] 25-26: 17笔 胜率70.6% 均+3.45% ｜ 5年: 31笔 胜率54.8% 均+0.58%",
    "B2": "子模式[B2行业次高] 25-26: 8笔 胜率62.5% 均+3.64% ｜ 5年: 16笔 胜率56.2% 均+4.31%",
    "C": "子模式[C首阴弱转强] 25-26: 6笔 胜率83.3% 均+7.08% ｜ 5年: 8笔 胜率87.5% 均+7.10%",
    "C2": "子模式[C2超高标首阴] 25-26: 7笔 胜率71.4% 均+8.88% ｜ 5年: 24笔 胜率58.3% 均+0.84%",
}


def _dragon_submode_badge_html(module: str) -> str:
    m = str(module or "")
    key = None
    if m.startswith("A+A2"):
        key = "A+A2"
    elif m.startswith("A6"):
        key = "A6"
    elif "卡位" in m:
        key = "A_kawei"
    elif "并列" in m and "胜出" not in m:
        key = "A_binglie"
    elif m.startswith("A ·") or m.startswith("A·"):
        key = "A_dugao"
    elif m.startswith("D ·") or m.startswith("D·"):
        key = "D"
    elif m.startswith("B2 ·") or m.startswith("B2·"):
        key = "B2"
    elif m.startswith("B ·") or m.startswith("B·"):
        key = "B"
    elif m.startswith("C2 ·") or m.startswith("C2·"):
        key = "C2"
    elif m.startswith("C ·") or m.startswith("C·"):
        key = "C"
    txt = DRAGON_SUBMODE_BADGES.get(key, "")
    if not txt:
        return ""
    return (
        "<div style='margin-top:3px'><span style='display:inline-block;padding:1px 6px;"
        "border-radius:4px;font-size:11px;background:#fef3c7;color:#92400e;"
        f"border:1px solid #fcd34d'>{_esc(txt)}</span></div>"
    )


def is_trading_day_szse(date_iso: str) -> bool:
    d = dt.date.fromisoformat(date_iso)
    if d.weekday() >= 5:
        return False
    ym = date_iso[:7]
    try:
        req = urllib.request.Request(f"{SZSE_CAL_URL}?month={ym}", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            rows = json.loads(r.read().decode("utf-8", "replace")).get("data") or []
        for row in rows:
            if row.get("jyrq") == date_iso:
                return str(row.get("jybz")) == "1"
    except Exception:
        pass
    return True


def fetch_raw(repo: str, rel_path: str, local_repos: Path | None = None) -> tuple[int, str]:
    if local_repos is not None:
        short = repo.split("/")[-1]
        p = local_repos / short / rel_path
        if p.exists():
            return 200, p.read_text(encoding="utf-8", errors="replace")
        return 404, ""
    url = f"https://raw.githubusercontent.com/{repo}/main/{rel_path}?t={int(time.time())}"
    req = urllib.request.Request(url, headers={"User-Agent": "apex-daily-mail", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        print(f"WARN {repo}/{rel_path}: {e}", flush=True)
        return -1, ""


def _parse_json(raw: str) -> dict:
    try:
        return json.loads(raw) if raw.strip() else {}
    except Exception:
        return {}


def _esc(x) -> str:
    return html.escape(str(x if x is not None else ""))


def _inline_md(x) -> str:
    s = _esc(x)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s


def _badge_html(key: str, tone: str = "blue") -> str:
    txt = STRATEGY_BADGES.get(key, "")
    if not txt:
        return ""
    pal = {
        "blue": ("#eff6ff", "#1d4ed8", "#bfdbfe"),
        "green": ("#f0fdf4", "#15803d", "#bbf7d0"),
        "amber": ("#fffbeb", "#b45309", "#fde68a"),
        "purple": ("#faf5ff", "#7e22ce", "#e9d5ff"),
        "slate": ("#f1f5f9", "#334155", "#cbd5e1"),
    }.get(tone, ("#eff6ff", "#1d4ed8", "#bfdbfe"))
    return (
        f"<div style='margin-top:3px'><span style='display:inline-block;padding:1px 6px;"
        f"border-radius:4px;font-size:11px;background:{pal[0]};color:{pal[1]};"
        f"border:1px solid {pal[2]}'>{_esc(txt)}</span></div>"
    )


def _collect_open_positions(payloads: dict[str, dict]) -> list[list[str]]:
    """Collect active paper positions & next-day exit reminders across meitian & ranker-brake."""
    rows: list[list[str]] = []
    mt = payloads.get("meitian") or {}

    # 1. meitian 机构精选/均衡
    accounts = ((mt.get("tracker") or {}).get("accounts") or {})
    seen_inst: dict[str, dict] = {}
    for mk, mname in (("n5", "机构精选"), ("guard", "机构均衡")):
        for code, p in ((accounts.get(mk) or {}).get("positions") or {}).items():
            seen_inst.setdefault(code, dict(p, vers=[])).get("vers").append(mname)
    for code, p in sorted(seen_inst.items()):
        rows.append([
            "、".join(p["vers"]),
            f"{code} {p.get('name', '')}",
            f"{p.get('entry', '')} 买入（{p.get('tag', '')}分支）",
            "明日收盘退出（跌停/停牌顺延）",
        ])

    # 2. meitian FORE C+N7
    fore_pos = ((mt.get("fore") or {}).get("account") or {}).get("positions") or {}
    for code, p in sorted(fore_pos.items()):
        rows.append([
            "FORE C+N7",
            f"{code} {p.get('name', '')}",
            f"{p.get('entry', p.get('buy', ''))} 买入",
            "买入后第 2 交易日收盘卖（跌停顺延）",
        ])

    # 3. meitian 反包 V4 扩展
    pb_pos = ((mt.get("pullback") or {}).get("account") or {}).get("positions") or []
    if isinstance(pb_pos, dict):
        pb_iter = [(k, v) for k, v in pb_pos.items()]
    else:
        pb_iter = [(p.get("code", ""), p) for p in pb_pos if isinstance(p, dict)]
    for code, p in pb_iter:
        rem = p.get("hold") or p.get("left") or ""
        rows.append([
            "反包 V4 扩展",
            f"{code} {p.get('name', '')}",
            f"{p.get('buy', p.get('entry', ''))} 买入",
            f"按持有期收盘退出（{rem}）" if rem else "按反包持有期收盘退出",
        ])

    # 4. meitian 波段 V8 动态回调
    sw_pos = ((mt.get("swing") or {}).get("account") or {}).get("positions") or {}
    for code, p in sorted(sw_pos.items()):
        rows.append([
            "波段 V8 动态回调",
            f"{code} {p.get('name', '')}",
            f"{p.get('buy', p.get('entry', ''))} 买入 · 已持 {p.get('days', p.get('age', '?'))} 天",
            "硬止损 -10% / 移动回撤 6% / 满 9 日收盘退",
        ])

    # 5. meitian 龙回头 V4.1 & 断板高开过顶 V1
    rb41_pos = ((mt.get("rebound41") or {}).get("account") or {}).get("positions") or {}
    for code, p in sorted(rb41_pos.items()):
        due = "明日收盘计划退出" if int(p.get("age", 0) or 0) >= 1 else "继续持有（次日满2日退）"
        rows.append([
            "龙回头 V4.1",
            f"{code} {p.get('name', '')}",
            f"{p.get('buy', '')} 买入（{p.get('source', '')}）",
            due,
        ])
    bt_pos = ((mt.get("breaktop") or {}).get("account") or {}).get("positions") or {}
    for code, p in sorted(bt_pos.items()):
        rows.append([
            "断板高开过顶 V1",
            f"{code} {p.get('name', '')}",
            f"{p.get('buy', '')} 开盘买入",
            "明日收盘退出（停牌/跌停顺延）",
        ])

    # 6. meitian ETF 双核 (V4 + E6-A)
    etf = mt.get("etf_v4") or {}
    if etf and not etf.get("error"):
        names_m = etf.get("names") or {}
        sh = etf.get("shares") or {}
        if sh:
            held_s = "、".join(f"{k} {names_m.get(k, '')}" for k in sh)
            rows.append([
                "ETF 子核1 · V4 动量",
                held_s,
                f"当前权益 {float(etf.get('equity', 0)):,.0f} 元",
                "明日调仓日（开盘先卖后买）" if etf.get("due") else "非调仓日，继续持有",
            ])
    e6 = mt.get("etf_e6") or {}
    if e6 and not e6.get("error"):
        names_e6 = e6.get("names") or {}
        sh_e6 = e6.get("shares") or {}
        if sh_e6:
            held_e6 = "、".join(f"{k} {names_e6.get(k, '')}" for k in sh_e6)
            rows.append([
                "ETF 子核2 · E6-A 风险平价",
                held_e6,
                f"当前权益 {float(e6.get('equity', 0)):,.0f} 元",
                "明日 20 日调仓日（开盘先卖后买）" if e6.get("due") else "非调仓日，继续持有",
            ])

    # 7. ranker-brake virtual shadow count note
    rb = payloads.get("ranker-brake") or {}
    open_cnt = int(rb.get("open_shadow_count") or 0)
    if open_cnt > 0:
        rows.append([
            "RANKER-BRAKE 虚拟账本",
            f"在持 {open_cnt} 只（剩余空槽 {rb.get('available_slots', '?')}/4）",
            "用于温度刹车闭环统计",
            "按各领衔引擎规则结算（见下方 RANKER-BRAKE 原文）",
        ])
    return rows


def build_executive_dashboard(date: str, payloads: dict[str, dict]) -> tuple[str, str]:
    """Build the 30-second APEX Executive Dashboard HTML with inline sub-strategy badges."""
    rb = payloads.get("ranker-brake") or {}
    ortho = payloads.get("ortho") or {}
    mt = payloads.get("meitian") or {}

    next_day = rb.get("next_session") or ortho.get("next_session") or mt.get("next_session") or "下一交易日"

    # 1. Temperature Brake Status
    brake = rb.get("brake") or {}
    is_sleep = bool(brake.get("is_sleeping"))
    avg10 = brake.get("avg_ret_pct")
    win10 = brake.get("win_rate_pct")
    restart_hint = brake.get("restart_hint") or ""
    if brake:
        brake_badge = "🔴 策略休眠（超短涨停层实盘空仓 0%，仅虚拟跟踪）" if is_sleep else "🟢 正常运行（超短涨停层可按指令开仓 1~2 笔）"
        brake_color = "#dc2626" if is_sleep else "#16a34a"
        brake_bg = "#fef2f2" if is_sleep else "#f0fdf4"
        brake_meta = f"近 10 笔虚拟均值 {avg10:+.2f}% · 胜率 {win10:.1f}%" if avg10 is not None else ""
        subj_lamp = "🔴休眠" if is_sleep else "🟢开仓"
    else:
        brake_badge = "⚪ 温度刹车报告待就绪"
        brake_color = "#475569"
        brake_bg = "#f8fafc"
        brake_meta = ""
        subj_lamp = "⚪待核"

    # 2. Macro & Dragon V10-Alpha Volume / Strong Regime Status
    macro = rb.get("macro") or {}
    regime_label = macro.get("regime_label") or "待更新"
    dragon = mt.get("dragon") or {}
    mkt_amt_yi = None
    if dragon.get("total_amount_yi") is not None:
        mkt_amt_yi = float(dragon["total_amount_yi"])
    elif dragon.get("mainboard_amount_yi") is not None:
        mkt_amt_yi = float(dragon["mainboard_amount_yi"])
    vol_guard_active = bool(dragon.get("vol_half_size")) or (mkt_amt_yi is not None and mkt_amt_yi < 7000.0)
    dg_strong = bool(dragon.get("strong_regime"))
    dg_ver = dragon.get("version") or "V10-Alpha+行业"
    vol_note = (
        f"⚠️ 主板成交 {mkt_amt_yi:,.0f} 亿 < 7,000 亿 → 龙空龙触发缩量护栏：顺周期子模式停手，仅保留 4 大皇冠子模式（A卡位/A2/C首阴/D活口）半仓（5Y MDD 由 -62.8% 压至 -33.4%）"
        if vol_guard_active and mkt_amt_yi is not None
        else (f"主板成交 {mkt_amt_yi:,.0f} 亿（≥7,000 亿正常仓位）" if mkt_amt_yi is not None else "")
    )
    strong_note = "🔥 龙空龙强市开关开启（放行 A6 强市6板独龙 + 买入当日封板持至断板日收）" if dg_strong else ""

    # 3. Assemble Action Table Rows (col0..col4 HTML strings so inline badges render cleanly!)
    rows_html: list[str] = []

    def add_row(track: str, status_html: str, pick_html: str, trigger_html: str, exit_html: str) -> None:
        rows_html.append(
            f"<tr><td><strong>{_esc(track)}</strong></td><td>{status_html}</td>"
            f"<td>{pick_html}</td><td>{trigger_html}</td><td>{exit_html}</td></tr>"
        )

    # --- Pillar 1: RANKER-BRAKE S-tier + ORTHO-v2 5 Engines ---
    rb_cands = rb.get("candidates") or []
    if is_sleep:
        top_preview = "、".join(f"{c.get('code')} {c.get('name')}({c.get('lead_engine_name','')})" for c in rb_cands[:3])
        add_row(
            "柱1 · 超短涨停总阀 (RANKER-BRAKE)",
            "<span style='color:#dc2626;font-weight:700'>🔴 休眠空仓</span>",
            f"今日 S 级 {len(rb_cands)} 只仅入虚拟账本，实盘 0% 空仓" + (f"<div style='font-size:11px;color:#64748b;margin-top:2px'>虚拟队列：{_esc(top_preview)}</div>" if top_preview else ""),
            "—",
            _inline_md(restart_hint or "等待虚拟近10笔均值翻正重启"),
        )
    else:
        if rb_cands:
            for c in rb_cands[:5]:
                lead_k = str(c.get("lead_engine") or "")
                lead_nm = str(c.get("lead_engine_name") or lead_k)
                add_row(
                    "柱1 · 超短涨停 S级",
                    f"<span style='color:#15803d;font-weight:700'>🟢 S级 {_esc(c.get('score'))}分</span><br>{_esc(lead_nm)}{_badge_html(lead_k, 'green')}",
                    f"<strong>{_esc(c.get('code'))} {_esc(c.get('name'))}</strong>（收 {float(c.get('close',0)):.2f}）",
                    f"{_esc(c.get('lead_gap_text',''))}<div style='font-size:11px;color:#64748b'>G1 同族限 1 · 日限 2</div>",
                    _esc(c.get("lead_exit_rule", "T+2收盘卖")),
                )
        else:
            add_row("柱1 · 超短涨停 S级", "🟢 无 S 级", "今日无 ≥82 分 S 级候选", "—", "空仓等待")

    # Explicitly show ORTHO-v2 5 active engines with candidates (Rebound-S+ v2 / G3 / 23-B2+ / RL / FORE-CM2)
    ortho_strats = ortho.get("strategies") or {}
    for ek, label, tone in (
        ("rebound_v2", "ORTHO · Rebound-S+ v2", "blue"),
        ("g3", "ORTHO · G3 单独运行(半仓)", "blue"),
        ("b2", "ORTHO · 23-B2+", "blue"),
        ("rl", "ORTHO · RL-Dragon+", "blue"),
        ("fore", "ORTHO · FORE-CM2", "blue"),
    ):
        g = ortho_strats.get(ek) or {}
        cands_e = g.get("candidates") or []
        if not cands_e:
            continue
        picks_str = "、".join(
            f"{x['code']} {x['name']}" + (f"[{x['tier']}]" if x.get("tier") else "")
            for x in cands_e[:4]
        )
        if len(cands_e) > 4:
            picks_str += f" 等共 {len(cands_e)} 只"
        st_txt = "🔴 休眠仅观察" if is_sleep else f"🔥 {len(cands_e)} 只预选"
        add_row(
            label,
            f"{_esc(st_txt)}{_badge_html(ek, tone)}",
            _esc(picks_str),
            _esc(g.get("gap", "见 ORTHO 明细")),
            _esc(g.get("limit", "T+2 收盘卖")),
        )

    # --- Pillar 2: 反包 V4 扩展 (pullback) ---
    pb = mt.get("pullback") or {}
    pb_orders = pb.get("orders") or []
    pb_held = len((pb.get("account") or {}).get("positions") or [])
    if pb.get("error"):
        add_row("柱2 · 反包 V4 扩展", "⚠️ 待核验", "数据待核验", "—", "—")
    elif pb_orders:
        for o in pb_orders:
            add_row(
                "柱2 · 反包 V4 扩展",
                f"🎯 {_esc(o.get('pattern','突破'))}{_badge_html('pullback', 'purple')}",
                f"<strong>{_esc(o['code'])} {_esc(o['name'])}</strong>（收 {o['close']/100:.2f}）",
                f"盘中突破 <strong>{o['trig']/100:.2f}</strong>（上限 {o['ceiling']/100:.2f}）",
                f"买后第 {o.get('hold',1)} 日收盘卖（在持 {pb_held}/5）",
            )
    else:
        add_row("柱2 · 反包 V4 扩展", f"⚪ 无新增{_badge_html('pullback', 'slate')}", "次日无新增盘中突破委托", "—", f"在持 {pb_held}/5 仓")

    # --- Pillar 3: 波段 V8 动态回调 (swing) ---
    sw = mt.get("swing") or {}
    sw_order = ((sw.get("account") or {}).get("order")) if isinstance(sw, dict) else None
    sw_pos = ((sw.get("account") or {}).get("positions") or {}) if isinstance(sw, dict) else {}
    if sw.get("error"):
        add_row("柱3 · 波段 V8 动态回调", "⚠️ 待核验", "数据待核验", "—", "—")
    elif sw_order:
        add_row(
            "柱3 · 波段 V8 动态回调",
            f"🎯 限价预选{_badge_html('swing', 'purple')}",
            f"<strong>{_esc(sw_order['code'])} {_esc(sw_order['name'])}</strong>（20日涨 {sw_order.get('mom',0):.1%}）",
            f"开盘严格 &lt; <strong>{sw_order['limit']:.2f}</strong> 买入",
            f"止损-10%/回撤6%/9日退（在持 {len(sw_pos)}/5）",
        )
    else:
        sw_st = "环境开启·无新单" if sw.get("market_ok") else "环境关闭"
        add_row("柱3 · 波段 V8 动态回调", f"⚪ {_esc(sw_st)}{_badge_html('swing', 'slate')}", "次日无新增波段委托", "—", f"在持 {len(sw_pos)}/5 仓")

    # --- Pillar 4: 龙空龙 V10-Alpha+行业 (dragon) ---
    dg_cands = dragon.get("candidates") or []
    dg_stage = dragon.get("sentiment_phase") or ""
    if dg_cands:
        size_tag = "⚠️ 缩量半仓" if vol_guard_active else ("🔥 强市续持" if dg_strong else "🔥 龙头预选")
        for c in dg_cands[:4]:
            band = f"{c['min_fen']/100:.2f}–{c['max_fen']/100:.2f}"
            if c.get("has_struct") and c.get("struct_limit_fen") is not None:
                band = f"盘后可挂 <strong>{c['struct_limit_fen']/100:.2f}</strong>（主线 {band}）"
            sub_b = _dragon_submode_badge_html(c.get("module", ""))
            vtag = f" [{c['v94_tag']}]" if c.get("v94_tag") else ""
            add_row(
                f"柱4 · 龙空龙 {dg_ver}",
                f"{_esc(size_tag)} · {_esc(dg_stage)}{_esc(vtag)}{_badge_html('dragon', 'amber')}{sub_b}",
                f"<strong>{_esc(c['code'])} {_esc(c['name'])}</strong>（{_esc(c.get('module',''))}）",
                band,
                _esc(c.get("exit_rule", "次日收盘卖")),
            )
    else:
        add_row(f"柱4 · 龙空龙 {dg_ver}", f"⚪ {_esc(dg_stage or '无候选')}{_badge_html('dragon', 'slate')}", "次日无龙头接力候选", "—", "空仓观望")

    # --- Pillar 4b: Combo B 弱转强 (9:25 竞价狙击 Top-1) ---
    w2s = mt.get("w2s_combob") or {}
    if w2s and not w2s.get("error"):
        tot_w = int(w2s.get("total_count") or 0)
        mc = w2s.get("mode_counts") or {}
        sh_tag = "🟢 上证>MA20 满槽" if w2s.get("sh_above_ma20") else "⚠️ 上证<MA20 半仓"
        top_w = w2s.get("top_watch") or []
        if top_w:
            pick_lines = "<br>".join(
                f"<strong>{_esc(r['code'])} {_esc(r['name'])}</strong>"
                f"（{_esc(r['mode'].split('_')[0])}·{float(r['amt_yi']):.0f}亿·{int(r['zt_5d'])}板）"
                for r in top_w[:6]
            )
            trig_lines = "<br>".join(
                f"{float(r['trig_px_min']):.2f}–{float(r['trig_px_max']):.2f} (+{float(r['trig_op_min_pct']):.0f}%~+{float(r['trig_op_max_pct']):.0f}%)"
                for r in top_w[:6]
            )
            extra_note = f"<div style='font-size:11px;color:#64748b;margin-top:3px'>完整池 {tot_w} 只（T3:{mc.get('T3_反包转强',0)} · T1:{mc.get('T1_高标爆量',0)} · T8:{mc.get('T8_恐慌修复',0)}），上列为辨识度 Top {min(6,len(top_w))}</div>"
            add_row(
                "柱4b · Combo B 弱转强",
                f"{_esc(sh_tag)}{_badge_html('w2s_combob', 'amber')}",
                pick_lines + extra_note,
                trig_lines + "<div style='font-size:11px;color:#64748b;margin-top:3px'>9:25:05 本地脚本扫全池仅取 Top-1</div>",
                "日限 1 只（3槽，熊市半仓）；T+1 起封死涨停格局、断板日收盘卖",
            )
        else:
            add_row("柱4b · Combo B 弱转强", f"⚪ {_esc(sh_tag)} · 无候选{_badge_html('w2s_combob', 'slate')}", "今日无达标弱转强观察股", "—", "空仓观望")

    # --- Pillar 4c: 断板高开过顶 V1 (稀缺重狙，广度 30%~55%) ---
    bt = mt.get("breaktop") or {}
    if bt and not bt.get("error"):
        bt_plan = bt.get("opening_plan") or []
        bt_br = bt.get("breadth")
        br_txt = f"广度 {float(bt_br):.1%}" if bt_br is not None else ""
        if bt_plan:
            for r in bt_plan[:3]:
                add_row(
                    "柱4c · 断板高开过顶 V1",
                    f"🎯 {_esc(bt.get('phase','环境开启'))} ({_esc(br_txt)}){_badge_html('breaktop', 'amber')}",
                    f"<strong>{_esc(r['code'])} {_esc(r['name'])}</strong>（{r.get('height','?')}板断板 · {_esc(r.get('kind',''))}）",
                    f"严格过顶 <strong>{r['min_fen']/100:.2f}–{r['max_fen']/100:.2f}</strong>（开盘&gt;昨高）",
                    "仅认次日开盘，日限 2 只，买次日收盘卖",
                )
        else:
            add_row(
                "柱4c · 断板高开过顶 V1",
                f"⚪ {_esc(bt.get('phase','环境关闭'))} ({_esc(br_txt)}){_badge_html('breaktop', 'slate')}",
                "上涨广度不在 [30%, 55%) 或无断板标的",
                "—",
                "稀缺狙击（年均 ~6–10 笔），空仓观望",
            )

    # --- Pillar 5a: 机构净买 精选/均衡 ---
    inst_plan = [r for r in (mt.get("opening_plan") or []) if set(r.get("models") or []) & {"n5", "guard"}]
    if inst_plan:
        for r in inst_plan[:3]:
            lo, hi = r.get("min_fen"), r.get("max_fen")
            rng = f"<strong>{lo/100:.2f}–{hi/100:.2f}</strong>" if lo and hi else "见明细"
            add_row(
                "柱5 · 机构净买 精选/均衡",
                f"🏦 {_esc(r.get('tag',''))}分支{_badge_html('inst', 'green')}",
                f"<strong>{_esc(r['code'])} {_esc(r['name'])}</strong>（净买 {float(r.get('net',0))/10000:,.0f}万）",
                rng,
                "T+2 收盘卖",
            )
    else:
        add_row("柱5 · 机构净买 精选/均衡", f"⚪ 无候选{_badge_html('inst', 'slate')}", "精选/均衡版次日无达标机构股", "—", "纪律空仓")

    # --- Pillar 5b / 5c / 5d: lhb_extra (D1-1/D1-3 + D1-2进度, 10cm 38-N3, 20cm 机构零卖≥5000万) ---
    extra = mt.get("lhb_extra") or {}
    if extra and not extra.get("error"):
        d1_list = extra.get("d1_1") or []
        d3_list = extra.get("d1_3") or []
        d2_watch = extra.get("d1_2_watch") or []
        for r in d1_list[:3]:
            add_row(
                "柱5附 · D1-1 机构次日再启动",
                f"⚡ 满1日触发（昨{r.get('orig_tag','')}）{_badge_html('d1_1', 'amber')}",
                f"<strong>{_esc(r['code'])} {_esc(r['name'])}</strong>（今收 {r['close']:.2f} · 累计 {r.get('ret_cum_pct', r.get('ret_1d_pct', 0)):+.2f}%）",
                f"严格高开 <strong>{r['min_fen']/100:.2f}–{r['max_fen']/100:.2f}</strong>",
                "买入次日收盘卖（仅 S/B/W，已剔 Z）",
            )
        for r in d3_list[:3]:
            add_row(
                "柱5附 · D1-3 机构三日再启动",
                f"⚡ 满3日触发（{r.get('orig_tag','')}·{r.get('orig_date','')}）{_badge_html('d1_3', 'amber')}",
                f"<strong>{_esc(r['code'])} {_esc(r['name'])}</strong>（今收 {r['close']:.2f} · 3日累计 {r.get('ret_cum_pct', 0):+.2f}%）",
                f"严格高开 <strong>{r['min_fen']/100:.2f}–{r['max_fen']/100:.2f}</strong>",
                "T+4 开盘核对，买入次日收盘卖（仅 S/B/W）",
            )
        if d2_watch:
            d2_s = "、".join(f"{w['code']} {w['name']}({w.get('orig_tag','')} {float(w.get('ret_cum_pct',0)):+.2f}%)" for w in d2_watch[:4])
            add_row(
                "柱5附 · D1-2 观察进度（禁下单）",
                "👀 仅记录，不下模拟单",
                _esc(d2_s),
                "—（明日收盘重算 D1-3）",
                "D1-2 旧版胜率仅 40%，严禁抢占 D1-3 机会",
            )

        n3_list = extra.get("n3_38") or []
        if n3_list:
            for r in n3_list[:2]:
                add_row(
                    "柱5b · 10cm 38-N3 零卖出",
                    f"🏦 {_esc(r.get('n3_tag','零卖'))}{_badge_html('n3_38', 'green')}",
                    f"<strong>{_esc(r['code'])} {_esc(r['name'])}</strong>（净买 {float(r['inst_net'])/10000:,.0f}万 · 收 {r['close']:.2f}）",
                    f"{r['min_fen']/100:.2f}–{r['max_fen']/100:.2f}（开盘不封涨跌停）",
                    "T+2 收盘卖，涨停顺延 ≤3 次（日限 Top2）",
                )
        else:
            add_row("柱5b · 10cm 38-N3 零卖出", f"⚪ 无候选{_badge_html('n3_38', 'slate')}", "今日主板无机构严格零卖出单日榜", "—", "空仓等待")

        c20_list = extra.get("inst_20cm") or []
        hs_tag = " · 沪深300≥MA20" if extra.get("hs300_above_ma20") is True else (" · ⚠️弱市慎行" if extra.get("hs300_above_ma20") is False else "")
        if c20_list:
            for r in c20_list[:2]:
                add_row(
                    "柱5c · 20cm 机构零卖≥5000万",
                    f"🚀 半仓+5%止损{_esc(hs_tag)}{_badge_html('inst_20cm', 'green')}",
                    f"<strong>{_esc(r['code'])} {_esc(r['name'])}</strong>（{_esc(r.get('n3_tag',''))} · 净买 {float(r['inst_net'])/10000:,.0f}万）",
                    f"<strong>{r['min_fen']/100:.2f}–{r['max_fen']/100:.2f}</strong>（缺口 ≥−5% 非涨停）",
                    "T+2 收盘卖涨停顺延 ≤3 次；T+1 较开盘浮亏 ≥5% 次日开盘止损（半仓）",
                )
        else:
            add_row("柱5c · 20cm 机构零卖≥5000万", f"⚪ 无候选{_badge_html('inst_20cm', 'slate')}", "今日 20cm 无零卖出 ≥5,000万 标的", "—", "空仓等待")

    # --- Auxiliary: 龙回头 V4.1 (+ 近10笔自刹车) ---
    rb41 = mt.get("rebound41") or {}
    if rb41 and not rb41.get("error"):
        brk41 = rb41.get("brake10") or {}
        rb41_sleep = bool(brk41.get("is_sleeping"))
        rb41_plan = rb41.get("opening_plan") or []
        if rb41_sleep:
            add_row(
                "辅助 · 龙回头 V4.1 (≤10%轻仓)",
                f"<span style='color:#dc2626;font-weight:700'>🔴 自刹车休眠</span>{_badge_html('rebound41', 'slate')}",
                f"近10笔均值 {float(brk41.get('mean',0)):+.2%} &lt; 0，实盘停手（原候选 {len(rb41_plan)} 只）",
                "—",
                "虚拟盘继续跟踪，均值翻正后重启",
            )
        elif rb41_plan:
            picks_41 = "、".join(f"{p['code']} {p['name']}({p['source']})" for p in rb41_plan[:3])
            add_row(
                "辅助 · 龙回头 V4.1 (≤10%轻仓)",
                f"🟢 {_esc(rb41.get('phase','开启'))}{_badge_html('rebound41', 'amber')}",
                _esc(picks_41),
                "开盘不封涨跌停按顺位递补（最多新增 " + str(rb41.get("capacity", 0)) + " 只）",
                "买入后第 2 日收盘退，跌停顺延（严控 ≤10% 轻仓）",
            )
        else:
            add_row("辅助 · 龙回头 V4.1 (≤10%轻仓)", f"⚪ {_esc(rb41.get('phase','环境关闭'))}{_badge_html('rebound41', 'slate')}", "未触发恐慌超跌或无可新增标的", "—", "空仓等待")

    # --- Base: APEX-ETF 双核融合 (50% V4 + 50% E6-A) ---
    etf = mt.get("etf_v4") or {}
    e6 = mt.get("etf_e6") or {}
    ok_v4 = bool(etf and not etf.get("error"))
    ok_e6 = bool(e6 and not e6.get("error"))

    def _etf_eff_weights(node: dict) -> tuple[dict[str, float], dict[str, str], bool]:
        nm = dict(node.get("names") or {})
        if node.get("due") and node.get("target") is not None:
            return {k: float(w) for k, w in (node.get("target") or {}).items() if float(w) > 1e-6}, nm, True
        eq_v = float(node.get("equity") or 0.0)
        sh_v = node.get("shares") or {}
        cl_v = node.get("close") or {}
        if eq_v > 0 and sh_v:
            ww = {k: float(n) * float(cl_v.get(k, 0.0)) / eq_v for k, n in sh_v.items() if float(cl_v.get(k, 0.0)) > 0}
            rem_v = max(0.0, 1.0 - sum(ww.values()))
            if rem_v > 0.01:
                ww["CASH"] = rem_v
                nm.setdefault("CASH", "现金")
            return ww, nm, False
        if node.get("target"):
            return {k: float(w) for k, w in node["target"].items() if float(w) > 1e-6}, nm, bool(node.get("due"))
        return {"CASH": 1.0}, {**nm, "CASH": "现金"}, False

    etf_dual_html = ""
    if ok_v4 and ok_e6:
        wv4, nm_v4, due_v4 = _etf_eff_weights(etf)
        we6, nm_e6, due_e6 = _etf_eff_weights(e6)
        nm_all = {**nm_e6, **nm_v4}
        nm_all.setdefault("CASH", "现金")
        merged: dict[str, tuple[float, float, float]] = {}
        for k in sorted(set(wv4) | set(we6)):
            vp, ep = 0.5 * wv4.get(k, 0.0), 0.5 * we6.get(k, 0.0)
            if vp + ep >= 0.005:
                merged[k] = (vp + ep, vp, ep)
        top_desc = "、".join(
            f"{k} {nm_all.get(k,'')}({tot:.1%})"
            for k, (tot, _, _) in sorted(merged.items(), key=lambda kv: -kv[1][0])[:6]
        ) or "100% 现金"
        any_due = due_v4 or due_e6
        st_lbl = "🔄 双核同日调仓" if (due_v4 and due_e6) else ("🔄 V4调仓/E6维持" if due_v4 else ("🔄 E6-A调仓/V4维持" if due_e6 else "🛡️ 双核非调仓日"))
        add_row(
            "底仓 · APEX-ETF 双核融合",
            f"{_esc(st_lbl)}{_badge_html('etf_dual', 'green' if any_due else 'slate')}",
            _esc(top_desc),
            "明日开盘按下方双核合并表调仓" if any_due else "维持原仓（见下方合并持仓表）",
            "50% V4(5日动量) + 50% E6-A(20日5篮子RP+CTA)",
        )
        # Dedicated compact merged execution table right below main action table
        tr_dual = []
        for k, (tot, vp, ep) in sorted(merged.items(), key=lambda kv: -kv[1][0]):
            parts = []
            if vp >= 0.002:
                parts.append(f"V4 {vp:.1%}")
            if ep >= 0.002:
                parts.append(f"E6-A {ep:.1%}")
            tr_dual.append(
                f"<tr><td><code>{_esc(k)}</code> {_esc(nm_all.get(k, k))}</td>"
                f"<td><strong>{tot:.1%}</strong></td>"
                f"<td>{_esc(' + '.join(parts))}</td></tr>"
            )
        b_summary = ""
        if e6.get("buckets"):
            b_bits = " ｜ ".join(
                f"{b.get('label','')}:{b.get('name','')}({float(b.get('scale',0)):.0%})"
                for b in e6["buckets"]
            )
            b_summary = f"<div style='font-size:11.5px;color:#475569;margin-top:4px'>E6-A 五篮子选强：{b_bits} ｜ 短融盾 {float(e6.get('cash_shield',0)):.1%}</div>"
        v4_summary = (
            f"<div style='font-size:11.5px;color:#475569;margin-top:2px'>V4 动量状态：{_esc(etf.get('branch','非调仓日'))}"
            + (f"（沪深300 {float(etf['index']):.1f} / MA75 {float(etf['ma']):.1f} · 宽度 {float(etf['width']):.1%}）" if etf.get("index") else "")
            + "</div>"
        )
        etf_dual_html = f"""
<h3 style="margin:18px 0 6px 0;color:#0f172a">🛡️ APEX-ETF 双核一键合并持仓（50% V4 动量 + 50% E6-A 宏观风险平价）</h3>
<table>
  <thead><tr><th style="width:36%">ETF 代码 / 名称</th><th style="width:20%">合并目标权重</th><th style="width:44%">双核拆解来源</th></tr></thead>
  <tbody>{''.join(tr_dual)}</tbody>
</table>
{v4_summary}{b_summary}"""
    elif ok_v4:
        due = bool(etf.get("due"))
        names_map = etf.get("names") or {}
        if due:
            tgt = etf.get("target") or {}
            desc = "、".join(f"{k} {names_map.get(k,'')}({w:.0%})" for k, w in tgt.items()) or "100% 现金"
            add_row("底仓 · ETF 轮动 V4 稳健", f"🔄 调仓日({_esc(etf.get('branch',''))}){_badge_html('etf_v4', 'green')}", _esc(desc), "明日开盘先卖后买", "5日轮动底仓（E6-A 将于 2027-01-04 启动并轨）")
        else:
            sh = etf.get("shares") or {}
            held_s = "、".join(f"{k} {names_map.get(k,'')}" for k in sh) or "现金"
            add_row("底仓 · ETF 轮动 V4 稳健", f"🛡️ 非调仓日{_badge_html('etf_v4', 'slate')}", f"维持持仓：{_esc(held_s)}", "无需操作", f"模拟权益 {float(etf.get('equity',0)):,.0f} 元（E6-A 2027-01-04 并轨）")

    # 4. Existing paper positions exit reminder table
    pos_rows = _collect_open_positions(payloads)
    if pos_rows:
        pos_tr = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>" for r in pos_rows)
        pos_html = f"""
<h3 style="margin:18px 0 6px 0;color:#0f172a">📌 明日已有模拟持仓退出与跟踪提醒（{len(pos_rows)} 条）</h3>
<table>
  <thead><tr><th>所属策略</th><th>在持标的</th><th>买入 / 状态</th><th>明日退出与风控提醒</th></tr></thead>
  <tbody>{pos_tr}</tbody>
</table>"""
    else:
        pos_html = ""

    vol_banner = f"<div style='margin-top:5px;font-size:12px;color:#b45309;font-weight:600'>{_esc(vol_note)}</div>" if vol_note else ""
    strong_banner = f"<div style='margin-top:4px;font-size:12px;color:#15803d;font-weight:600'>{_esc(strong_note)}</div>" if strong_note else ""
    restart_line = f"<div style='margin-top:4px;font-size:12px;color:#475569'>{_inline_md(restart_hint)}</div>" if restart_hint else ""

    dashboard_html = f"""
<div style="border:2px solid {brake_color};background:{brake_bg};border-radius:10px;padding:14px 16px;margin:12px 0">
  <div style="font-size:16px;font-weight:700;color:{brake_color}">{_esc(brake_badge)}</div>
  <div style="margin-top:4px;font-size:13px;color:#1e293b">
    <strong>执行日：{_esc(next_day)}</strong> ｜ 市场状态：{_esc(regime_label)}{(' ｜ ' + _esc(brake_meta)) if brake_meta else ''}
  </div>
  {restart_line}
  {strong_banner}
  {vol_banner}
</div>

<h3 style="margin:16px 0 6px 0;color:#0f172a">🎯 APEX-Quant 明日核心行动总表（30 秒速览 · 全部候选内联子策略胜率/夏普/回撤）</h3>
<table>
  <thead>
    <tr><th style="width:17%">正交轨道</th><th style="width:24%">状态 / 来源与历史实证</th><th style="width:22%">标的 / 摘要</th><th style="width:19%">次日触发区间 / 动作</th><th style="width:18%">退出与风控纪律</th></tr>
  </thead>
  <tbody>{''.join(rows_html)}</tbody>
</table>
{etf_dual_html}
{pos_html}
<p style="font-size:12px;color:#64748b;margin-top:6px">
  注：① 每条预选标的均在“状态/来源”列内联展示其所属子策略的真实历史实证参数（胜率 / 夏普 / MDD），方便一眼判断强弱；② 退役策略（<code>ortho</code> 原 Core/V3/FB 与 <code>meitian</code> 旧版 V9.4 / R/S 附录）已完整归档至各仓 <code>archive/</code> 与 Git 标签 <code>archive-pre-apex-20270102</code>，永不物理删除；③ 断板过顶 V1 与 D1-1/D1-3（含 D1-2 观察进度）已有机并入，尾盘 D60（17:10盘后不可执行且+0.46%边际过薄）与 R/S（20-23年均值-4.44%负期望）已明确排除；④ 空仓闲置资金自动由 APEX-ETF 双核（50% V4 动量 + 50% E6-A 风险平价/商品CTA）底仓承接。
</p>
"""
    return dashboard_html, subj_lamp


def render_email_html(date: str, now_bj: dt.datetime, items: list[dict], payloads: dict[str, dict]) -> tuple[str, str]:
    ready = sum(1 for x in items if x["ok"])
    dash_html, lamp = build_executive_dashboard(date, payloads)
    subject = f"[APEX 盘后决策 {date}] {lamp} · ({ready}/{len(items)} 核心仓就绪)"

    css = (
        "<style>"
        "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'PingFang SC','Microsoft YaHei',sans-serif;color:#1e293b;line-height:1.55;max-width:1040px;margin:0 auto;padding:14px;background:#ffffff}"
        "table{border-collapse:collapse;width:100%;font-size:12px;margin:8px 0 14px 0}"
        "th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:left;vertical-align:top}"
        "th{background:#f1f5f9;font-weight:600;color:#0f172a}"
        "tr:nth-child(even){background:#f8fafc}"
        "blockquote{margin:8px 0;padding:8px 12px;background:#f8fafc;border-left:3px solid #2563eb}"
        "code{background:#f1f5f9;padding:1px 4px;border-radius:3px;font-size:11.5px}"
        "hr{border:none;border-top:1px solid #e2e8f0;margin:20px 0}"
        "</style>"
    )

    sections = [
        f"<h2 style='margin:0 0 4px 0;color:#0f172a'>APEX-Quant 每日盘后策略决策日报 · {_esc(date)}（{ready}/{len(items)} 核心仓就绪）</h2>"
        f"<p style='margin:0 0 10px 0;font-size:12px;color:#64748b'>生成时间：{now_bj.strftime('%Y-%m-%d %H:%M:%S')} 北京时间 ｜ 已整合至 3 核心仓（ortho 五擎 / meitian 龙空龙V10+全谱机构+波段反包+ETF双核 / ranker-brake 温度刹车） ｜ <a href='https://github.com/Bowen389/postclose-orchestrator/blob/main/APEX_STRATEGIES.md'>📘 查看全策略规则总合集</a></p>",
        dash_html,
    ]
    for it in items:
        tag = "✅ 当日已就绪" if it["ok"] else "⚠️ 未见当日（附 latest.md）"
        md_txt = it["md"]
        if md_txt and md_lib is not None:
            body = md_lib.markdown(md_txt, extensions=["tables", "fenced_code"])
        elif md_txt:
            body = f"<pre style='white-space:pre-wrap;font-size:12px'>{_esc(md_txt)}</pre>"
        else:
            body = "<p>暂未获取到报告</p>"
        sections.append(
            f"<hr><h3>{_esc(it['title'])} — {tag} (<a href='{_esc(it['blob_url'])}'>GitHub 原文</a>)</h3>{body}"
        )

    full_html = f"<!doctype html><html><head><meta charset='utf-8'>{css}</head><body>{''.join(sections)}</body></html>"
    return subject, full_html


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", default="", help="目标日期 YYYY-MM-DD（留空默认北京时间当日）")
    ap.add_argument("--wait-seconds", type=int, default=300, help="报告未就绪时最多等待秒数")
    ap.add_argument("--dry-run", action="store_true", help="仅生成 HTML 预览，不发送邮件")
    ap.add_argument("--out", default="", help="将生成的 HTML 保存到该路径（供本地预览）")
    ap.add_argument("--local-repos", default="", help="本地仓库父目录（用于离线测试）")
    ap.add_argument("--skip-holiday-check", action="store_true", help="跳过深交所休市日检查（手动补发用）")
    args = ap.parse_args()

    now_bj = dt.datetime.now(CN)
    date = args.date.strip() or now_bj.strftime("%Y-%m-%d")
    if not args.skip_holiday_check and not args.date.strip():
        if not is_trading_day_szse(date):
            print(f"[SKIP] {date} 为非交易日/节假日，自动跳过发信。", flush=True)
            return 0

    local_dir = Path(args.local_repos) if args.local_repos else None
    deadline = time.time() + (0 if local_dir else max(0, args.wait_seconds))

    while True:
        items = []
        payloads: dict[str, dict] = {}
        for short, repo, title in CORE_REPOS:
            st_md, md_txt = fetch_raw(repo, f"reports/{date}.md", local_dir)
            st_js, js_txt = fetch_raw(repo, f"reports/{date}.json", local_dir)
            ok = (st_md == 200 and bool(md_txt.strip()))
            blob_url = f"https://github.com/{repo}/blob/main/reports/{date}.md"
            items.append(dict(short=short, repo=repo, title=title, ok=ok, md=md_txt, blob_url=blob_url, http=st_md))
            if st_js == 200 and js_txt.strip():
                payloads[short] = _parse_json(js_txt)
        if all(x["ok"] for x in items) or time.time() >= deadline:
            for it in items:
                if not it["ok"]:
                    fb_st, fb_md = fetch_raw(it["repo"], "reports/latest.md", local_dir)
                    if fb_st == 200 and fb_md.strip():
                        it["md"] = fb_md
                        it["blob_url"] = f"https://github.com/{it['repo']}/blob/main/reports/latest.md"
                    if it["short"] not in payloads:
                        _, fb_js = fetch_raw(it["repo"], "reports/latest.json", local_dir)
                        if fb_js.strip():
                            payloads[it["short"]] = _parse_json(fb_js)
                print(f"[{it['short']}] ok={it['ok']} http={it['http']} md_chars={len(it['md'])} json={'Y' if it['short'] in payloads else 'N'}", flush=True)
            break
        time.sleep(min(20, max(1, int(deadline - time.time()))))

    subject, full_html = render_email_html(date, now_bj, items, payloads)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(full_html, encoding="utf-8")
        print(f"Saved preview HTML: {out_p} ({len(full_html)} chars)", flush=True)

    if args.dry_run:
        print(f"[DRY-RUN] Subject: {subject}", flush=True)
        return 0

    smtp_pass = os.environ.get("QQ_SMTP_PASS", "").strip()
    if not smtp_pass:
        sys.exit("ERROR: QQ_SMTP_PASS secret missing")

    msg = MIMEMultipart("mixed")
    msg["From"], msg["To"] = SENDER, ", ".join(TO)
    msg["Subject"] = Header(subject, "utf-8")
    msg.attach(MIMEText(full_html, "html", "utf-8"))
    for it in items:
        if it["md"]:
            fname = f"{it['short']}_{date if it['ok'] else 'latest'}.md"
            att = MIMEApplication(it["md"].encode("utf-8"), _subtype="markdown")
            att.add_header("Content-Disposition", "attachment", filename=fname)
            msg.attach(att)

    with smtplib.SMTP_SSL("smtp.qq.com", 465, timeout=30) as s:
        s.login(SENDER, smtp_pass)
        s.sendmail(SENDER, TO, msg.as_string())
    print(f"SUCCESS: sent '{subject}' to {', '.join(TO)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
