"""Replay a long-only position using raw prices and explicit corporate actions."""

import argparse
import csv
import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path


def amount(value):
    if type(value) not in (int, float, Decimal):
        raise ValueError("金额必须是数值")
    n = Decimal(str(value))
    if not n.is_finite() or n < 0:
        raise ValueError("金额必须为有限非负数")
    return n


def quantity(n):
    if type(n) is not int or n < 0:
        raise ValueError("股数须为非负整数")
    return n


def convert(shares, old, new):
    converted, remainder = divmod(shares * new, old)
    if remainder:
        raise ValueError("本示例不支持拆并股产生的零碎股")
    return converted


def paid_per_share(day, events, splits):
    """Gross ordinary dividends in (day - 365 days, day], in today's units."""
    total = Decimal(0)
    for ex, pay, available, gross, kind in events:
        if kind != "ordinary" or available > day or not day - timedelta(days=365) < pay <= day:
            continue
        for effective, (old, new) in splits.items():
            if ex < effective <= day:
                gross = gross * old / new
        total += gross
    return total


def replay(case):
    cash = amount(case["initial_cash"])
    if not cash:
        raise ValueError("初始现金须大于零")
    bars = case["bars"]
    days = [date.fromisoformat(b["date"]) for b in bars]
    if not days or days != sorted(set(days)):
        raise ValueError("报价日期须严格递增且至少有一天")
    sessions = set(days)

    def effective_date(value):
        d = date.fromisoformat(value)
        if days[0] <= d <= days[-1] and d not in sessions:
            raise ValueError(f"公司行为生效日缺少报价 {d}")
        return d

    splits = {}
    for s in case.get("splits", []):
        day = effective_date(s["date"])
        old, new = quantity(s["old"]), quantity(s["new"])
        if not old or not new or day in splits:
            raise ValueError("拆并股比例须为正，同日只能有一次拆并股")
        splits[day] = (old, new)

    ids, events = set(), []
    for dividend in case.get("dividends", []):
        key = dividend["id"]
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError("股息事件编号为空或重复")
        ids.add(key)
        ex = effective_date(dividend["ex"])
        pay = date.fromisoformat(dividend["pay"])
        available = date.fromisoformat(dividend["available"])
        kind = dividend["kind"]
        if not ex <= pay <= available or kind not in ("ordinary", "special"):
            raise ValueError(f"股息日期顺序或类型无效 {key}")
        events.append((ex, pay, available, amount(dividend["amount"]), kind))

    shares = 0
    target = None
    due = []
    rows = []
    for day, bar in zip(days, bars):
        opening, close = amount(bar["open"]), amount(bar["close"])
        if not opening or not close:
            raise ValueError(f"开盘价与收盘价须为正 {day}")

        # Convert existing holdings and yesterday's instruction before trading.
        if day in splits:
            shares = convert(shares, *splits[day])
            if target is not None:
                target = convert(target, *splits[day])

        # An entitlement survives a later sale or split. Only settled cash can buy shares.
        for ex, pay, _, gross, _ in events:
            if ex == day and shares:
                due.append((pay, gross * shares))
        cash += sum(value for pay, value in due if pay <= day)
        due = [(pay, value) for pay, value in due if pay > day]
        receivable = sum((value for _, value in due), Decimal(0))

        trade = 0 if target is None else target - shares
        if trade * opening > cash:
            raise ValueError(f"可用现金不足 {day}")
        cash -= trade * opening
        shares += trade
        value = close * shares
        rows.append(dict(date=day.isoformat(), trade=trade, shares=shares,
                         cash=cash, receivable=receivable, market_value=value,
                         equity=cash + value + receivable,
                         paid_per_share_365=paid_per_share(day, events, splits)))
        target = quantity(bar["target"]) if "target" in bar else None
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path, help="JSON scenario")
    args = parser.parse_args()
    try:
        case = json.loads(args.case.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        rows = replay(case)
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError) as exc:
        parser.error(str(exc))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()
