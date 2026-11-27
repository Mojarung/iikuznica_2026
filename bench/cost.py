"""Calculate demo workflow allocation. All prices are supplied by the operator, in RUB."""
import argparse
import json
import math
from pathlib import Path


def nonnegative(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("expected a finite nonnegative number")
    return number


def calculate(sample, hourly, tickets, repeat_share):
    mix = sample["latest_status"]
    if not 0 <= tickets <= mix["anomaly"] or not 0 <= repeat_share <= 1:
        raise ValueError("tickets must fit the anomaly count; repeat-share must be in [0, 1]")
    if sum(mix.values()) != sample["fleet_size"]:
        raise ValueError("scenario mix does not match fleet size")
    scenarios = {status: {step["step"]: step["seconds"] for step in steps} for status, steps in sample["scenarios"].items()}
    anomaly = scenarios["anomaly"]
    if tickets and "confirm_to_receipt" not in anomaly:
        raise ValueError("registration was not measured; repeat measure_cost.py with --register-mock-ticket")
    ticket_seconds = anomaly.get("draft", 0) + anomaly.get("confirm_to_receipt", 0)
    def allocated(seconds):
        return seconds * hourly / 3600

    steps = {
        status: {name: {"seconds": seconds, "allocated_rub": allocated(seconds)}
                 for name, seconds in measured.items()}
        for status, measured in scenarios.items()
    }
    cycle = {}
    for questions in (2, 3):
        weighted = 0
        per_case = {}
        for status, measured in scenarios.items():
            # Durations are disjoint end-to-end requests; diagnostic includes its automatic work.
            seconds = sum(measured[key] for key in ["open", "diagnose_and_automatic", *(f"q{i+1}" for i in range(questions))])
            weighted += mix[status] * (seconds + repeat_share * measured["repeat_q1"])
            per_case[status] = {"seconds": seconds, "allocated_rub": allocated(seconds)}
        weighted += tickets * ticket_seconds
        cycle[str(questions)] = {"case_without_ticket_or_repeat": per_case, "seconds": weighted,
                                 "allocated_rub": allocated(weighted),
                                 "average_month_rub": allocated(weighted) * 365 / 14 / 12}
    preparation = sample.get("index_preparation", {})
    index_seconds = (sample["index"]["seconds"] + preparation.get("pdf_extract_seconds", 0)
                     + preparation.get("vector_prepare_seconds", 0))
    return {"hourly_rub": hourly, "fleet_size": sample["fleet_size"], "mix": mix, "days_per_cycle": 14,
            "tickets_per_cycle": tickets, "repeat_share": repeat_share,
            "one_ticket_s": ticket_seconds if "confirm_to_receipt" in anomaly else None,
            "one_ticket_rub": allocated(ticket_seconds) if "confirm_to_receipt" in anomaly else None,
            "steps": steps, "cycle": cycle, "index_once_s": index_seconds, "index_once_rub": allocated(index_seconds),
            "dedicated_14_days_rub": hourly * 24 * 14, "dedicated_average_month_rub": hourly * 24 * 365 / 12}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--sample", type=Path, default=Path(__file__).with_name("cost-sample.json"))
    price = cli.add_mutually_exclusive_group(required=True)
    price.add_argument("--hourly-rub", type=nonnegative, help="price for the full host per hour")
    price.add_argument("--hardware-rub", type=nonnegative, help="purchase price of the full host")
    cli.add_argument("--months", type=int, default=36, help="amortization term")
    cli.add_argument("--tickets", type=int, default=0, help="eligible, confirmed tickets per 14 days")
    cli.add_argument("--repeat-share", type=nonnegative, default=0, help="fraction of cases with one repeated Q1")
    args = cli.parse_args()
    if args.months <= 0:
        cli.error("months must be positive")
    hourly = args.hourly_rub if args.hardware_rub is None else args.hardware_rub / (args.months * 365 / 12 * 24)
    try:
        result = calculate(json.loads(args.sample.read_text(encoding="utf-8-sig")), hourly, args.tickets, args.repeat_share)
    except ValueError as error:
        cli.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
