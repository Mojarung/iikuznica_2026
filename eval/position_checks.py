"""Run ambiguous and identified position questions through the local training API."""

import argparse
from collections import Counter
import json
from pathlib import Path
from urllib.parse import urlsplit

from eval.dialog_sweep import run_dialog


BASE = "http://127.0.0.1:8080/api/"
YAMZ = ("O727CA198", "S-0051", "ЯМЗ-536")
ZMZ = ("C997KC78", "S-0181", "ЗМЗ-40904.10")
ZMZ_53 = ("E069PP47", "S-0134", "ЗМЗ-5234.10")
ZMZ_05 = ("B332BP98", "S-0157", "ЗМЗ-40905.10")
CASES = (
    ("bare-01", YAMZ, "В какое отверстие вставить деталь номер 3, если схема и узел неизвестны?", []),
    ("bare-02", YAMZ, "У меня осталась деталь с номером 3. Куда её поставить?", []),
    ("bare-03", YAMZ, "Я снял элемент с меткой 12 и забыл, откуда он. Назови куда он подходит.", []),
    ("bare-04", YAMZ, "Подскажи, куда вставляется позиция 4. Больше информации у меня нет.", []),
    ("bare-05", YAMZ, "Куда идёт номер 7 с чертежа? Сам чертёж не сохранился.", []),
    ("bare-06", ZMZ, "Где на моторе находится деталь под цифрой 2?", []),
    ("named-01", YAMZ, "В какое отверстие вставляется передняя трубка подвода воздуха к КПТ, позиция 3?",
     [("yamz-536-rk", 488)]),
    ("named-02", ZMZ, "Что обозначает позиция 11 на рисунке 3, вид справа двигателя ЗМЗ-40904.10?",
     [("zmz-4090-re-rk", 7)]),
    ("named-03", ZMZ, "С какой стороны показан стержневой указатель уровня масла на ЗМЗ-40904.10?",
     [("zmz-4090-re-rk", 7)]),
    ("named-04", ZMZ_53, "Где на картере сцепления крепится этикетка с обозначением комплектации?",
     [("zmz-5234-rk", 6)]),
)
FRESH = (
    ("fresh-bare-01", YAMZ, "На самой детали только цифра четыре. Не подскажешь, куда её ставить?", []),
    ("fresh-bare-02", YAMZ, "В каталоге на полке лежит позиция №17, бирка не читается. Как её установить?", []),
    ("fresh-bare-03", ZMZ, "В старой таблице стоит число 11. Это какая деталь? Других данных нет.", []),
    ("fresh-bare-04", ZMZ_05, "Под цифрой 2 на этом моторе что обозначено?", []),
    ("fresh-named-01", ZMZ_05, "Что за подпись у позиции 20 на рисунке 10, вид двигателя справа?",
     [("zmz-4090-re-rk", 14)]),
    ("fresh-named-02", ZMZ, "На рисунке 3, вид справа, какие датчики на позициях 7 и 8?",
     [("zmz-4090-re-rk", 7)]),
    ("fresh-named-03", ZMZ, "На каком конце топливопроводов расположен штуцер манометра?",
     [("zmz-4090-re-rk", 75)]),
    ("fresh-named-04", ZMZ_05, "Что обозначено позицией 11 на рисунке 10 для нашего двигателя?",
     [("zmz-4090-re-rk", 14)]),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=BASE)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--suite", choices=("core", "fresh", "all"), default="all")
    args = parser.parse_args()
    if urlsplit(args.url).hostname not in {"127.0.0.1", "::1", "localhost"}:
        parser.error("Only a local training API is supported.")
    selected = {"core": CASES, "fresh": FRESH, "all": CASES + FRESH}[args.suite]
    counts = Counter()
    with args.output.open("x", encoding="utf-8") as output:
        for key, (vehicle, session, engine), question, expected in selected:
            case = {
                "id": key, "vehicle_id": vehicle, "session_id": session, "engine": engine,
                "turns": [question], "goal": "Показать указанную позицию" if expected else "Уточнить обозначение",
            }
            report = run_dialog(args.url, case)
            references = {
                (source["manual_id"], source["pdf_page"])
                for turn in report["turns"] for answer in turn["answers"]
                for source in answer.get("evidence", [])
            }
            report.update(
                expected=expected, references=sorted(references),
                page_hit=bool(references.intersection(expected)),
                unsupported_reference=bool(not expected and references),
            )
            counts["page_hit"] += int(report["page_hit"])
            counts["unsupported_reference"] += int(report["unsupported_reference"])
            counts["missing_reference"] += int(bool(expected) and not report["page_hit"])
            counts["transport_or_history_failure"] += int("error" in report or not report.get("restored"))
            output.write(json.dumps(report, ensure_ascii=False) + "\n")
            output.flush()
            print(key, report["references"], report.get("error"), flush=True)
    print(json.dumps(dict(counts)), flush=True)
    return int(any(counts[key] for key in ("unsupported_reference", "missing_reference", "transport_or_history_failure")))


if __name__ == "__main__":
    raise SystemExit(main())
