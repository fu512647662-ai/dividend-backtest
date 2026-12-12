import json
import unittest
from pathlib import Path

from backtest import replay


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.case = json.loads(Path(__file__).with_name("sample.json").read_text(encoding="utf-8"))

    def test_ledgers_reconcile_and_cash_is_not_counted_twice(self):
        rows = replay(self.case)
        self.assertEqual([r["equity"] for r in rows], [1000] * 7)
        self.assertEqual([r["trade"] for r in rows], [0, 100, 0, 0, -200, 0, 0])
        self.assertEqual([r["shares"] for r in rows], [0, 100, 100, 200, 0, 0, 0])
        self.assertEqual([r["cash"] for r in rows], [1000, 0, 0, 0, 900, 1000, 1000])
        self.assertEqual([r["receivable"] for r in rows], [0, 0, 100, 100, 100, 0, 0])
        self.assertEqual([r["paid_per_share_365"] for r in rows], [0] * 6 + [0.5])

    def test_ex_date_buyer_does_not_receive_dividend(self):
        del self.case["bars"][0]["target"]
        self.case["bars"][1]["target"] = 100
        rows = replay(self.case)
        self.assertEqual(rows[2]["trade"], 100)
        self.assertTrue(all(r["receivable"] == 0 for r in rows))
        self.assertEqual(rows[-1]["cash"], 1000)

    def test_receivable_cannot_fund_a_buy(self):
        self.case["bars"][1]["target"] = 101
        with self.assertRaisesRegex(ValueError, "可用现金"):
            replay(self.case)

    def test_special_dividend_is_cash_only(self):
        self.case["dividends"][0]["kind"] = "special"
        last = replay(self.case)[-1]
        self.assertEqual((last["cash"], last["paid_per_share_365"]), (1000, 0))

    def test_later_split_cannot_change_prior_figures(self):
        prior = replay(self.case)
        self.case["splits"].append(dict(date="2024-01-17", old=2, new=1))
        self.assertEqual(replay(self.case), prior)
        self.case["bars"].append(dict(date="2024-01-17", open=9, close=9))
        self.assertEqual(replay(self.case)[-1]["paid_per_share_365"], 1)

    def test_pending_order_rebased_on_split(self):
        self.case["bars"][2]["target"] = 50
        row = replay(self.case)[3]
        self.assertEqual((row["trade"], row["shares"], row["cash"]), (-100, 100, 450))

    def test_pre_start_history_and_365_day_boundary(self):
        self.case["dividends"] = [
            dict(id="old", ex="2023-01-01", pay="2023-01-09",
                 available="2023-01-09", amount=2, kind="ordinary")]
        rows = replay(self.case)
        self.assertEqual(rows[0]["paid_per_share_365"], 2)
        self.assertEqual(rows[1]["paid_per_share_365"], 0)
        self.assertEqual(rows[0]["cash"], 1000)

    def test_duplicate_payment_rejected(self):
        self.case["dividends"] *= 2
        with self.assertRaisesRegex(ValueError, "重复"):
            replay(self.case)

    def test_invalid_dates_rejected(self):
        self.case["dividends"][0]["available"] = "2024-01-13"
        with self.assertRaisesRegex(ValueError, "日期"):
            replay(self.case)

    def test_missing_split_day_rejected(self):
        self.case["splits"][0]["date"] = "2024-01-13"
        with self.assertRaisesRegex(ValueError, "缺少报价"):
            replay(self.case)


if __name__ == "__main__":
    unittest.main()
