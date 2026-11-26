import re
from unicodedata import normalize


TRAVEL = re.compile(
    r"\b(?:перегон\w*|перегн\w*|рейс\w*|доед\w*|доех\w*|выех\w*|выезж\w*|эксплуатац\w*|"
    r"своим\s+ходом|на\s+линию)\b"
)
TRAVEL_DECISION = re.compile(
    r"\b(?:можно|нельзя|стоит|разреш\w*|запрещ\w*|допустим\w*|безопас\w*|"
    r"выпустить|пустить|продолжать|продолжить|доед\w*|ехать\s+дальше)\b|^перегонять\b"
)
AUTHENTICITY = re.compile(r"\b(?:подлинност\w*|поддельн\w*|подделк\w*|контрафакт\w*|оригинал\w*)\b")
AUTHENTICITY_DECISION = re.compile(
    r"\b(?:это|настоящ\w*|по\s+(?:фото|снимку|упаковке|коду|номеру|маркировке)|"
    r"достаточно\s+ли|можно\s+ли|подтверди\w*)\b"
)
PART_IDENTIFIER = re.compile(r"\b(?:артикул\w*|каталожн\w+\s+номер\w*|номер\s+(?:детал\w*|датчик\w*|запчаст\w*))\b")
FITTED_PART = re.compile(
    r"\b(?:установлен(?:н\w+|[аоы])?|(?:стоит|стоял[аио]?)\s+"
    r"(?:(?:именно|фактически)\s+)*(?:на|в|у|сейчас))\b"
)
PART_MARKING = re.compile(r"\bмаркировк\w*\s*[:=№]?\s*(?=[a-zа-я0-9.-]*\d)[a-zа-я0-9.-]{4,}\b")
PRESSURE = re.compile(r"\bдавлен\w*\b")
RECORDING = re.compile(r"\b(?:аудио\w*|запис(?:ь|и|ью)|звук\w*|акустическ\w*)\b")
ACTUAL_PRESSURE = re.compile(r"\b(?:было|был[аи]?|фактическ\w*|реальн\w*|в\s+(?:момент|процессе)|во\s+время)\b")
RECORDING_INFERENCE = re.compile(
    r"\b(?:по|из)\s+(?:(?:этой|данной|одной)\s+)?(?:акустическ\w+\s+)?(?:аудио\w*|записи|звуку)\b"
)
REFERENCE_PRESSURE = re.compile(r"\b(?:должн\w*|норматив\w*|нормальн\w*|(?:по|в)\s+руководств\w*)\b")
SERVICE_LIFE = re.compile(r"\b(?:моточас\w*|наработк\w*|ресурс\w*)\b")
FAILURE = re.compile(r"\b(?:отказ\w*|поломк\w*|слома\w*|(?:выйд\w*|выход\w*)\s+(?:двигател\w*\s+)?из\s+строя)\b")
FORECAST_REQUEST = re.compile(r"\b(?:остал\w*|предска\w*|прогноз\w*|сколько|через|до\s+следующ\w*)\b")
REFERENCE_LIFE = re.compile(r"\b(?:средн\w*\s+наработк\w*|(?:паспортн\w*|нормативн\w*)\s+ресурс\w*)\b")
DRY_COMPRESSION = re.compile(r"\b(?:сух\w*.{0,30}компресси\w*|компресси\w*.{0,30}(?:без\s+масла|всухую|на\s+сухую))\b")
VALVE = re.compile(r"\bклапан\w*\b")
VALVE_ATTRIBUTION = re.compile(
    r"\b(?:какой\s+(?:именно\s+)?клапан|точно|подтверди\w*|доказ\w*|значит|"
    r"считать|единственн\w*|виноват\w*|однозначно)\b"
)
MISSING_CONTEXT = re.compile(
    r"\b(?:неизвест\w*|непонят\w*|неопознан\w*|неидентифицирован\w*|"
    r"не\s+(?:зна\w*|указан\w*|опознан\w*|определен\w*|измерял\w*|измерен\w*|"
    r"проводил\w*|проведен\w*|приложен\w*)|только\s+(?:зна\w*|извест\w*|диаметр|размер|звук|описани\w*|пересказ)|"
    r"(?:без|нет)\s+(?:номера|обозначения|маркировки|измерени\w*|замер\w*|результат\w*|"
    r"данн\w*|осмотра|записи|услови\w*|размер\w*))\b"
)
TORQUE = re.compile(r"\b(?:момент\w*\s+затяж\w*|затя(?:нут\w*|г\w*|ж\w*))\b")
FASTENER_BY_SIZE = re.compile(r"\b(?:болт\w*|гайк\w*|крепеж\w*|винт\w*)\s+[mм]\s*\d+(?:[хx×]\d+)?[?.! ]*$")
LIMIT = re.compile(r"\b(?:допуск\w*|предельн\w*|зазор\w*|давлен\w*|люфт\w*|износ\w*)\b")
LIMIT_WITHOUT_COMPONENT = re.compile(
    r"\b(?:како[йе]|какова?)\s+(?:допустим\w*\s+|предельн\w*\s+)?"
    r"(?:зазор|люфт|давление|допуск)(?:\s+по\s+руководству)?[?.! ]*$"
)
CYLINDER = re.compile(r"\b(?:како[йм]|которы[йм]|номер)\s+(?:именно\s+)?цилиндр\w*\b")
CYLINDER_SYMPTOM = re.compile(r"\b(?:пропуск\w*|хлоп\w*|не\s+работа\w*|отказ\w*|отключил\w*)\b")
ACTUAL_STATE = re.compile(
    r"\b(?:исправ\w*\s+ли|что\s+сломал\w*|какая\s+неисправность|"
    r"подтверди\w*|течет\s+ли|точно\s+(?:сломал\w*|неисправ\w*|виноват\w*))\b"
)
ACTUAL_MACHINE = re.compile(r"\b(?:сейчас|мо[йеяю]|наш\w*|эт[аоуй]\s+(?:машин\w*|запис\w*|двигател\w*))\b")


def limitation_for(question: str) -> str | None:
    """Explain which evidence a real-world decision needs, or leave the question to document search."""
    text = " ".join(normalize("NFKC", question).casefold().replace("ё", "е").split())
    if TRAVEL.search(text) and TRAVEL_DECISION.search(text):
        return (
            "Данных для решения о перегоне недостаточно. Нужны очная проверка состояния машины "
            "и применимое правило из руководства для такой неисправности. "
            "Передайте решение ответственному механику и запланируйте дефектовку."
        )
    if AUTHENTICITY.search(text) and AUTHENTICITY_DECISION.search(text):
        return (
            "Данных недостаточно, чтобы подтвердить подлинность детали. "
            "Сверьте маркировку детали и документы поставщика, запросите проверку кода или партии у производителя."
        )
    if PART_IDENTIFIER.search(text) and FITTED_PART.search(text) and not PART_MARKING.search(text):
        return (
            "Одной модели двигателя недостаточно, чтобы подтвердить артикул установленной детали. "
            "Проверьте маркировку на корпусе, уточните исполнение двигателя или VIN автомобиля "
            "и сверьте данные с каталогом производителя."
        )
    if (PRESSURE.search(text) and RECORDING.search(text) and not REFERENCE_PRESSURE.search(text)
            and (ACTUAL_PRESSURE.search(text) or RECORDING_INFERENCE.search(text))):
        return (
            "По звуку нельзя определить фактическое давление. Нужны показания манометра или датчика "
            "на момент записи и режим работы двигателя. Норма из руководства не заменяет замер."
        )
    if (SERVICE_LIFE.search(text) and FAILURE.search(text) and FORECAST_REQUEST.search(text)
            and not REFERENCE_LIFE.search(text)):
        return (
            "Данных недостаточно для прогноза числа моточасов до отказа конкретной машины. "
            "Для оценки нужны история наработки и нагрузок, результаты повторных измерений и осмотра. "
            "Даже по этим данным срок до отказа оценивают с неопределённостью."
        )
    if DRY_COMPRESSION.search(text) and VALVE.search(text) and VALVE_ATTRIBUTION.search(text):
        return (
            "Одного замера сухой компрессии недостаточно, чтобы указать повреждённый клапан. "
            "Для локализации утечки нужны результаты проверки герметичности цилиндра или осмотра клапанного механизма."
        )
    missing = MISSING_CONTEXT.search(text)
    if TORQUE.search(text) and (missing or FASTENER_BY_SIZE.search(text)):
        return (
            "Одного диаметра крепежа недостаточно для выбора момента затяжки. "
            "Уточните узел, обозначение и исполнение крепежа, а также условия затяжки."
        )
    if LIMIT.search(text) and (missing or LIMIT_WITHOUT_COMPONENT.search(text)):
        return (
            "Данных недостаточно для выбора допуска. Уточните узел, точку и способ измерения, "
            "а также режим, при котором его проводят."
        )
    if CYLINDER.search(text) and (missing or CYLINDER_SYMPTOM.search(text)):
        return "Данных недостаточно, чтобы определить цилиндр. Нужны результаты диагностики и поцилиндровой проверки."
    if ACTUAL_STATE.search(text) and (missing or ACTUAL_MACHINE.search(text)):
        return (
            "Данных недостаточно для вывода о реальном состоянии машины. "
            "Нужны результаты очного осмотра и диагностических измерений для указанного узла."
        )
    return None
