"""Published observations from the reviewed Mock ML demonstration data."""

import json
from functools import lru_cache
from pathlib import Path


# These fixture descriptions were reviewed for mock-v1. New producers should
# provide typed observations before their descriptions are shown to a mechanic.
REVIEWED_DESCRIPTIONS = {
    ("anomaly", "F01", "Равномерный стук клапанов под крышками головок, сильнее у крайних цилиндров"),
    ("anomaly", "F01", "Ритмичный металлический цокот в зоне головок цилиндров, частота растёт с оборотами"),
    ("anomaly", "F01", "Частый звонкий стук в верхней части двигателя, слышнее на холостом ходу"),
    ("anomaly", "F01", "Частый стук в верхней части двигателя, не пропадает после прогрева"),
    ("anomaly", "F02", "Глухой стук в нижней части блока на фоне сигнала низкого давления масла"),
    ("anomaly", "F02", "Загорается сигнализатор аварийного давления масла, слышен глухой стук на оборотах выше холостых"),
    ("anomaly", "F02", "Низкий гул в нижней части двигателя, сигнал датчика давления масла ниже нормы"),
    ("anomaly", "F02", "Сигнализатор аварийного давления масла горит на прогретом двигателе, шум привода клапанов усилился"),
    ("anomaly", "F03", "Вентилятор не включается при росте температуры, слышен свист ремня"),
    ("anomaly", "F03", "Свист ремня вентилятора при наборе оборотов, температура выше рабочей"),
    ("anomaly", "F03", "Стук подшипника в передней части двигателя, температура растёт на холостом ходу"),
    ("anomaly", "F03", "Стук подшипника в передней части двигателя, температура растёт на холостом ходу; свист ремня привода сохраняется"),
    ("anomaly", "F03", "Шум вентилятора постоянный, температура охлаждающей жидкости выше нормы"),
    ("anomaly", "F04", "Свист в передней части двигателя при резком наборе оборотов"),
    ("anomaly", "F04", "Свист ремней в передней части двигателя, пропадает после смачивания ремня"),
    ("anomaly", "F04", "Свист ремня вентилятора на холодном двигателе"),
    ("anomaly", "F04", "Стук в передней части двигателя на холостом ходу, свист при резком открытии дросселя"),
    ("anomaly", "F05", "Гул и шорох подшипника в зоне генератора, амперметр показывает разряд"),
    ("anomaly", "F05", "Гул и шорох подшипника в зоне генератора, амперметр показывает разряд; свист ремня привода сохраняется"),
    ("anomaly", "F05", "Гул подшипника в зоне генератора, сигнализатор разряда батареи мигает"),
    ("anomaly", "F05", "Стук и гул в зоне генератора на холостом ходу"),
    ("anomaly", "F05", "Шум в зоне генератора, пропадает после снятия ремня привода агрегата"),
    ("anomaly", "F06", "Дребезжание в зоне картера сцепления, пропадает при выжатой педали"),
    ("anomaly", "F06", "Металлическое дребезжание в зоне маховика на холостом ходу"),
    ("anomaly", "F06", "Шум в зоне картера сцепления на холостом ходу, меняется при нажатии педали"),
    ("anomaly", "F07", "Повышенный шум за картером маховика на нейтральной передаче, пропадает при выжатом сцеплении"),
    ("anomaly", "F08", "Жёсткая работа с резким стуком в цилиндрах, дымный выхлоп"),
    ("anomaly", "F08", "Неравномерная работа с жёстким стуком в одном цилиндре на холостом ходу"),
    ("anomaly", "F09", "Свист и подвывание в районе турбокомпрессора, растёт с оборотами"),
    ("anomaly", "F10", "Стук с частотой вращения компрессора в зоне привода агрегатов, давление в пневмосистеме не растёт, усилие на рулевом колесе выросло"),
    ("anomaly", "F11", "Изменился тон впуска, дымность на переходных режимах"),
    ("anomaly", "F11", "Неровная работа на частичных нагрузках, изменился тон впуска"),
    ("anomaly", "F12", "Неравномерная работа с пропусками в одном цилиндре, двигатель трясёт на холостом ходу"),
    ("anomaly", "F12", "Пропуски воспламенения в одном цилиндре, неровный холостой ход"),
    ("anomaly", "F13", "Двигатель «чихает» в карбюратор при резком открытии дросселя, обороты холостого хода плавают"),
    ("anomaly", "F13", "При включении зажигания не слышно работы электробензонасоса, двигатель не пускается"),
    ("anomaly", "F14", "Равномерный шум в передней части двигателя, усиливается на средних оборотах"),
    ("check_failed", "", "Запись отбракована: двигатель не слышен на фоне шума поста"),
    ("check_failed", "", "Запись отбракована: обороты холостого хода не установились"),
    ("check_failed", "", "Запись отбракована: перегрузка микрофона"),
    ("normal", "", "Акустическая картина соответствует исправному двигателю"),
    ("normal", "", "Отклонений от нормального акустического состояния не выявлено"),
    ("normal", "", "Признаков неисправности в записи не найдено"),
    ("normal", "", "Слабое отклонение ниже порога срабатывания, диагноз не ставится"),
}
UNKNOWN_DESCRIPTION = "Подробности признака по этой записи не подтверждены."


@lru_cache(maxsize=1)
def fault_titles():
    data = Path("vendor/neurodvs/data/fault_types.json").read_text(encoding="utf-8")
    return {entry["code"]: entry["title"] for entry in json.loads(data)}


def public_observation(result):
    if result is None:
        return None
    code = result.get("anomaly_type")
    status = result.get("status")
    description = result.get("description")
    accepted = (
        result.get("model_version") == "mock-v1"
        and isinstance(description, str)
        and (status, code or "", description) in REVIEWED_DESCRIPTIONS
    )
    title = fault_titles().get(code) if status == "anomaly" else None
    return result | {"description": description if accepted else UNKNOWN_DESCRIPTION,
                     "anomaly_title": title}


def public_history(messages, *observations):
    """Suppress verbatim unreviewed diagnosis details in saved assistant messages."""
    replacements = {}
    for raw in observations:
        if not raw:
            continue
        clean = public_observation(raw)
        description = raw.get("description")
        if description and description != clean["description"]:
            for prefix in ("Наблюдение модели. ", "Норма. ", "По выбранной записи: ",
                           f"По записи {raw.get('session_id')}: "):
                replacements[prefix + description.rstrip(".")] = prefix + clean["description"].rstrip(".")
        title = raw.get("anomaly_title")
        if title and title != clean["anomaly_title"]:
            for prefix in ("Рабочая гипотеза — ", "Инженерная гипотеза — "):
                replacements[prefix + title] = prefix + (clean["anomaly_title"] or "узел не определён")
    if not replacements:
        return messages
    result = []
    for message in messages:
        if message.get("role") == "assistant" and isinstance(message.get("text"), str):
            text = message["text"]
            for old, new in replacements.items():
                text = text.replace(old, new)
            message = message | {"text": text}
        result.append(message)
    return result
