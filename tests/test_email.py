"""Unit tests for APEX daily email executive dashboard renderer."""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_daily_email as BDE


class TestDailyEmail(unittest.TestCase):
    def test_executive_dashboard_renders_all_pillars_badges_and_positions(self):
        payloads = {
            "ranker-brake": {
                "next_session": "2027-01-04",
                "brake": {"is_sleeping": True, "avg_ret_pct": -2.07, "win_rate_pct": 30.0, "restart_hint": "需翻正重启"},
                "macro": {"regime_label": "R4 防守市"},
                "open_shadow_count": 2,
                "available_slots": 2,
                "candidates": [{"code": "002105", "name": "信隆健康", "score": 88.0, "lead_engine": "ortho.rebound_v2", "lead_engine_name": "Rebound-S+ v2"}],
            },
            "ortho": {
                "next_session": "2027-01-04",
                "strategies": {
                    "rebound_v2": {"gap": "哑铃避平开谷", "limit": "T+2收盘", "candidates": [{"code": "600001", "name": "示例反包", "tier": "双核"}]},
                    "b2": {"gap": "-5%~+2%", "limit": "T+2收盘", "candidates": [{"code": "600002", "name": "示例首板"}]},
                },
            },
            "meitian": {
                "next_session": "2027-01-04",
                "dragon": {
                    "version": "V10-Alpha+行业",
                    "sentiment_phase": "启动",
                    "strong_regime": True,
                    "vol_half_size": True,
                    "total_amount_yi": 6500.0,
                    "candidates": [{"code": "002212", "name": "天融信", "module": "D · 活口换手总龙", "min_fen": 956, "max_fen": 978, "exit_rule": "强市续持：D日封板→持至首次断板日收"}],
                },
                "pullback": {"orders": [{"code": "001373", "name": "翔腾新材", "pattern": "进二退一", "close": 2400, "trig": 2501, "ceiling": 2526, "hold": 1}], "account": {"positions": []}},
                "swing": {"market_ok": False, "account": {"order": None, "positions": {"600100": {"name": "持仓波段", "buy": "2026-12-28", "days": 3}}}},
                "opening_plan": [],
                "lhb_extra": {
                    "hs300_above_ma20": True,
                    "d1_1": [{"code": "002467", "name": "二六三", "orig_tag": "S", "close": 9.85, "ret_1d_pct": -1.5, "min_fen": 986, "max_fen": 1083}],
                    "n3_38": [{"code": "600519", "name": "示例零卖", "n3_tag": "N3单席零卖", "inst_net": 45000000, "close": 20.0, "min_fen": 1801, "max_fen": 2199}],
                    "inst_20cm": [{"code": "300750", "name": "示例20cm", "n3_tag": "N3单席零卖", "inst_net": 55000000, "close": 50.0, "min_fen": 4750, "max_fen": 5999}],
                },
                "rebound41": {
                    "phase": "首次普跌",
                    "capacity": 2,
                    "brake10": {"is_sleeping": True, "mean": -0.012, "count": 10},
                    "opening_plan": [{"code": "000002", "name": "测试超跌", "source": "原版"}],
                    "account": {"positions": {}},
                },
                "etf_v4": {"due": False, "shares": {"511260": 700}, "names": {"511260": "十年国债ETF"}, "equity": 99930.0},
            },
        }
        items = [
            dict(short="ranker-brake", repo="Bowen389/ranker-brake", title="RB", ok=True, md="# RB", blob_url="https://example.com"),
            dict(short="ortho", repo="Bowen389/ortho", title="ORTHO", ok=True, md="# ORTHO", blob_url="https://example.com"),
            dict(short="meitian", repo="Bowen389/meitian", title="MEITIAN", ok=True, md="# MT", blob_url="https://example.com"),
        ]
        subj, html_out = BDE.render_email_html("2026-12-31", dt.datetime(2026, 12, 31, 18, 55, tzinfo=BDE.CN), items, payloads)
        self.assertIn("🔴休眠", subj)
        self.assertIn("3/3 核心仓就绪", subj)
        # Verify mandatory inline Win Rate / Sharpe / MDD badges!
        self.assertIn("胜率 58.6% · 夏普 2.24", html_out)
        self.assertIn("胜率 52.5% · 夏普 1.68", html_out)
        self.assertIn("25-26 单利 +322.4% · 5Y 夏普 2.50", html_out)
        self.assertIn("胜率 95.0% · 均益 +5.71%", html_out)
        self.assertIn("胜率 53.4% · 夏普 3.29", html_out)
        self.assertIn("PF 2.11", html_out)
        # Verify new modules & guards
        self.assertIn("D · 活口换手总龙", html_out)
        self.assertIn("子模式[D活口总龙]", html_out)
        self.assertIn("7,000 亿", html_out)
        self.assertIn("D1-1 机构次日再启动", html_out)
        self.assertIn("仅S/B/W单日榜", html_out)
        self.assertIn("300750", html_out)
        self.assertIn("自刹车休眠", html_out)
        self.assertIn("明日已有模拟持仓退出与跟踪提醒", html_out)
        self.assertIn("持仓波段", html_out)


if __name__ == "__main__":
    unittest.main()
