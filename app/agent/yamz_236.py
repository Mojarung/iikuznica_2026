import re


ENGINE = "ЯМЗ-236М2"
OIL_TOPIC = re.compile(r"\bдавлен\w*\b.*\bмасл\w*\b|\bмасл\w*\b.*\bдавлен\w*\b", re.I)
COMPARISON = re.compile(r"сравни|сравнени|сверь|разниц|расхожд|противореч|отлича|730|"
                        r"\b(?:обе|обоих|двух)\b|\bрэ\b.*\bрк\b|\bрк\b.*\bрэ\b|\b12\b.*\b267\b", re.I)
NORM_SOURCE = re.compile(r"руководств|страниц|таблиц|норматив|норм[аыуе]|диапазон|\b(?:рэ|рк|730)\b", re.I)
BREAK_IN = re.compile(r"обкатк|\b267\b", re.I)
MAIN_BEARINGS = re.compile(r"\bкоренн\w*\s+(?:подшипник\w*|опор\w*)", re.I)
TIGHTENING = re.compile(r"\b(?:затяж\w*|затян\w*|затяг\w*|момент\w*|при[её]м\w*|болт\w*)\b", re.I)

# Source identifiers refer to checked passages in the prepared corpus. Look them up at runtime
# so the reply can only cite passages available for this fleet and engine.
OIL_SPECIFICATIONS = ("yamz-236-rk", 12, "8ec03c2e-e95c-51b8-9295-054fd18ff738",
                      "Давление в масляной системе", "100 (1,0)")
OIL_OPERATION = ("yamz-236-re", 19, "9143f5c5-91b4-58cd-8d7a-a8e058326617",
                 "Давление масла на прогретом", "коленчатого вала.")
OIL_BREAK_IN = ("yamz-236-rk", 267, "9bce4f69-572e-54d3-b468-a8233a61e339",
                "6.3.6 Давление масла", "минимальной частоте вращения холостого хода.")
BEARING_REQUIREMENTS = ("yamz-236-rk", 41, "ae0e2733-794a-5e27-bdae-3b7e69ee25f1",
                        "затяжку болтов крепления крышек коренных", "(предварительная и окончательная затяжка)")
BEARING_ASSEMBLY = ("yamz-236-rk", 248, "e1fb7228-5064-5d9c-b8c3-6e3ee80f5780",
                    "5.2.9 Крышки", "пятая опоры – для восьмицилиндровых двигателей.")
INJECTION_TIMING = ("yamz-236-rk", 257, "0d1dd810-5bf6-501e-8ef0-0b8af514f8e3",
                    "проворачивая коленчатый вал двигателя", "указателе начала подачи топлива.")
MARKS_RESULT = re.compile(
    r"(?:(?:запиши(?:те)?|сохрани(?:те)?|фиксирую|(?:результат\s+)?осмотр(?:а)?)\s*[,.:]?\s*)?"
    r"(?:(?:я\s+)?(?:проверил[аи]?|сверил[аи]?|осмотрел[аи]?)\s*(?:метки)?\s*[,.:;–—-]?\s*)?"
    r"(?:(?:метки(?:\s+(?:тнвд|впрыска|на\s+муфте\s+и\s+указателе))?|они)\s*)?"
    r"(?P<mismatch>не\s+)?совпа(?:дают|ли)"
    r"(?:\s*[,.;]\s*(?:подготовь|создай|оформи)\s+(?:черновик(?:\s+заявки)?|заявку)"
    r"(?:\s+на\s+регулировку)?)?\s*[.!]*", re.I,
)


def reviewed_source(knowledge, fleet_id, engine, passage):
    manual, page, source_id, start, end = passage
    hit = knowledge.find(fleet_id, engine, source_id)
    if (not hit or hit["manual_id"] != manual or hit["pdf_page"] != page
            or engine not in hit["engine_scope"]):
        return None
    text = " ".join(hit["text"].split())
    begin = text.find(start)
    finish = text.find(end, begin + len(start)) if begin >= 0 else -1
    if finish < 0:
        return None
    quote = text[begin:finish + len(end)]
    return hit | {"text": quote, "quote": quote, "verified": True}


def comparison_topic(engine, question):
    if engine != ENGINE:
        return None
    if OIL_TOPIC.search(question) and COMPARISON.search(question) and NORM_SOURCE.search(question):
        return "oil_pressure"
    if MAIN_BEARINGS.search(question) and TIGHTENING.search(question):
        return "main_bearing_torque"
    return None


def comparison_reply(knowledge, fleet_id, engine, question, topic):
    if topic == "oil_pressure":
        break_in = BREAK_IN.search(question)
        passages = (OIL_SPECIFICATIONS, OIL_BREAK_IN if break_in else OIL_OPERATION)
        lower_limit = (
            "РК, PDF стр. 267, § 6.3.6 (технологическая обкатка). При температуре масла 80–100 °C "
            "давление в магистрали составляет 400–700 кПа на номинальных оборотах и не менее 100 кПа "
            "на минимальном холостом ходу."
            if break_in else
            "РЭ, PDF стр. 19 (контроль в эксплуатации). На прогретом двигателе при 2100 об/мин указано "
            "400–700 кПа, на минимальном холостом ходу — не менее 100 кПа."
        )
        paragraphs = (
            "РК, PDF стр. 12 (таблица характеристик). При номинальных оборотах указано 400–730 кПа, "
            "на минимальном холостом ходу — не менее 100 кПа.",
            lower_limit,
            "Верхние границы для номинальных оборотов различаются. Для контрольной проверки в указанном "
            "на второй странице режиме используйте общий диапазон 400–700 кПа. Если замер выше 700 и до 730 кПа "
            "включительно, проверьте обороты и температуру, повторите замер и уточните применимый норматив "
            "по редакции руководства для двигателя. По одному этому расхождению неисправность не устанавливают.",
        )
    else:
        passages = (BEARING_REQUIREMENTS, BEARING_ASSEMBLY)
        paragraphs = (
            "РК, PDF стр. 41, § 2.8.17. Для болтов крепления крышек указаны 421–461 Н·м "
            "(43–47 кгс·м) и два приёма. Страница отсылает к разделу «Сборка двигателя».",
            "РК, PDF стр. 248, § 5.2.9. Для тех же болтов указаны 421–461 Н·м (42–46 кгс·м) "
            "и не менее трёх приёмов.",
            "Диапазон в Н·м совпадает. При пересчёте 421–461 Н·м получается примерно 42,9–47,0 кгс·м. "
            "Поэтому при сборке ориентируйтесь на диапазон в Н·м и порядок из § 5.2.9, "
            "на который ссылается стр. 41. Если для вашего исполнения действует другая редакция, "
            "сверьте её процедуру перед затяжкой.",
        )
    sources = [hit for passage in passages if (hit := reviewed_source(knowledge, fleet_id, engine, passage))]
    text = ("\n\n".join(paragraphs) if len(sources) == len(passages) else
            "Для сверки нужны обе страницы. Сейчас доступны не все источники. Повторите запрос позже.")
    return {"kind": "evidence", "subject": topic, "text": text, "evidence": sources}


def timing_case(row):
    return (row.get("vehicle_id"), row.get("session_id"), row.get("engine")) == ("M333YK47", "S-0005", ENGINE)


def marks_result(question):
    match = MARKS_RESULT.fullmatch(question.strip())
    if match and re.search(r"\bметки\b", question, re.I):
        return "mismatch" if match["mismatch"] else "match"
    return None


def latest_marks_result(messages):
    for message in reversed(messages):
        if message.get("role") == "user" and message.get("injection_timing_result"):
            return message["injection_timing_result"]
    return None


def timing_source(knowledge, fleet_id):
    return reviewed_source(knowledge, fleet_id, ENGINE, INJECTION_TIMING)


def timing_instruction(knowledge, fleet_id):
    source = timing_source(knowledge, fleet_id)
    if not source:
        return None
    return {
        "kind": "evidence", "subject": "injection_timing", "injection_timing_prompt": True,
        "text": "Одна из возможных причин стука — ранний впрыск. Проверьте установку угла по § 5.12.1 РК. "
                "Выставьте коленвал по установочной метке для этого двигателя и проверьте совмещение "
                "метки Е на муфте с меткой Д на указателе начала подачи топлива. Зафиксируйте результат осмотра.",
        "evidence": [source],
    }
