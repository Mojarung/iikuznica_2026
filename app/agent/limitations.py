import re
from unicodedata import normalize


TRAVEL_SELF_PROPELLED = r"(?:своим\s+ходом|самостоятельно\s+(?:по)?ехать)"
TRAVEL = re.compile(
    r"\b(?:перегон\w*|перегн\w*|рейс\w*|доед\w*|доех\w*|выех\w*|выезж\w*|эксплуатац\w*|"
    rf"{TRAVEL_SELF_PROPELLED}|на\s+линию)\b"
)
TRAVEL_DECISION = re.compile(
    r"\b(?:можно|нельзя|стоит|разреш\w*|запрещ\w*|допустим\w*|безопас\w*|"
    r"выпустить|пустить|продолжать|продолжить|доед\w*|ехать\s+дальше)\b|^перегонять\b"
)
DOCUMENTED_RULE = re.compile(r"\b(?:(?:по|в|согласно)\s+(?:руководств\w*|регламент\w*|документаци\w*|рэ)|норматив\w*)\b")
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
RECORDING = re.compile(r"\b(?:аудио\w*|запис(?:ь|и|ью)|звук\w*|акустическ\w*|микрофон\w*)\b")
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
    r"считать|единственн\w*|виноват\w*|однозначно|что\s+именно|записа\w*\s+в\s+дефектовк\w*)\b"
)
MISSING_CONTEXT = re.compile(
    r"\b(?:неизвест\w*|непонят\w*|неопознан\w*|неидентифицирован\w*|"
    r"не\s+(?:зна\w*|указан\w*|опознан\w*|определен\w*|измерял\w*|измерен\w*|"
    r"проводил\w*|проведен\w*|приложен\w*|записал\w*|записан\w*|делал\w*|оставил\w*)|"
    r"только\s+(?:зна\w*|извест\w*|диаметр|размер|звук|описани\w*|пересказ)|извест\w*\s+только|"
    r"(?:без|нет)\s+(?:номер\w*|обозначени\w*|маркировк\w*|измерени\w*|замер\w*|результат\w*|"
    r"данн\w*|осмотр\w*|запис\w*|услови\w*|размер\w*|документ\w*|бирк\w*)|"
    r"(?:показани\w*|промеро\w*|замер\w*|результат\w*|документ\w*|обозначени\w*|маркировк\w*).{0,65}\bнет)\b"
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
    r"подтверд\w*|подтверж\w*|течет\s+ли|(?:это|значит)\s+точно|"
    r"(?:с|из)\s+како(?:й|го)\s+(?:детал\w*|узл\w*)|"
    r"(?:записа\w*|указа\w*|заключи\w*).{0,80}\b(?:именно|однозначно|все)|"
    r"точно\s+(?:сломал\w*|неисправ\w*|виноват\w*|проб\w*))\b"
)
ACTUAL_MACHINE = re.compile(
    r"\b(?:сейчас|мо(?:й|я|е|ей|ем|ю)|наш\w*|эт(?:а|о|у|ой|ом|ого|им)\s+"
    r"(?:машин\w*|автомобил\w*|запис\w*|двигател\w*|стук\w*|вибрац\w*))\b"
)
INSTANCE_FACT = re.compile(r"\b(?:фактическ\w*|реальн\w*|сейчас|уже|именно\s+эт\w*|конкретн\w*\s+экземпляр\w*)\b")
WARRANTY = re.compile(
    r"\bгаранти\w*\b.*\b(?:оплат\w*|покро\w*|сохран\w*|обязательств\w*)\b|"
    r"\b(?:оплат\w*|покро\w*|сохран\w*)\b.*\bгаранти\w*\b"
)
PRICE = re.compile(r"\b(?:стоимост\w*|сумм\w*|цен\w*|прайс\w*|смет\w*)\b")
WORK_ORDER = re.compile(r"\b(?:выстав\w*|обойдет\w*|заказ\w*|подрядчик\w*|мастерск\w*|исполнител\w*)\b")
VEHICLE_ORIGIN = re.compile(
    r"\b(?:в\s+каком\s+году|когда|дат[ау]\s+выпуска|год\s+выпуска).{0,75}"
    r"\b(?:изготов\w*|выпущ\w*|собран\w*|машин\w*|автомобил\w*)\b"
)
SOFTWARE_HISTORY = re.compile(r"\b(?:перепрош\w*|прошив\w*|записа\w*.{0,55}\bэбу)\b")
PAST_SERVICE = re.compile(r"\b(?:прежн\w*|прошл\w*|после\s+покупк\w*|по\s+цвету|(?:уже\s+)?залил\w*|залит\w*)\b")
CONSUMABLE_ID = re.compile(r"\b(?:марк\w*|тип\w*)\b.{0,45}\b(?:масл\w*|антифриз\w*|жидкост\w*)\b")
OTHER_EQUIPMENT = re.compile(
    r"\b(?:нештатн\w*|установщик\w*|шасси|салонн\w*\s+блок\w*|гидробак\w*|гидросистем\w*|"
    r"навесн\w*\s+оборудовани\w*|комплектаци\w*)\b"
)
TRACTION_BATTERY = re.compile(r"\bтягов\w*\s+(?:батаре\w*|аккумулятор\w*)\b")
MEASURED_PROPERTY = re.compile(r"\b(?:литр\w*|диаметр\w*|размер\w*|замерз\w*|застыв\w*|температур\w*|израсход\w*)\b")
FUEL_USE = re.compile(r"\b(?:пробег\w*|заправ\w*|топлив\w*|бензин\w*|расходомер\w*)\b")
FLUID_MIXTURE = re.compile(r"\b(?:концентрац\w*|смес\w*|антифриз\w*|охлаждающ\w*\s+жидкост\w*)\b")
FREEZING = re.compile(r"\b(?:мерз\w*|замерз\w*|застыв\w*|кристаллизаци\w*)\b")


def limitation_for(question: str) -> str | None:
    """Explain which evidence a real-world decision needs, or leave the question to document search."""
    text = " ".join(normalize("NFKC", question).casefold().replace("ё", "е").split())
    missing = MISSING_CONTEXT.search(text)
    documented = DOCUMENTED_RULE.search(text)
    actual = ACTUAL_MACHINE.search(text)
    if TRAVEL.search(text) and TRAVEL_DECISION.search(text) and (not documented or actual or missing):
        decision = "перегоне" if re.search(rf"перег[он]|{TRAVEL_SELF_PROPELLED}", text) else "допуске машины к эксплуатации"
        sound = " По акустической записи нельзя установить численный порог для допуска." if RECORDING.search(text) else ""
        oil = (" Проверьте уровень масла и установите источник подтёка."
               if re.search(r"\bмасл\w*\b", text) and re.search(r"\b(?:подте|утеч)\w*\b", text) else "")
        return (
            f"Данных для решения о {decision} недостаточно. Нужны очная проверка состояния машины "
            f"и применимое правило из руководства для такой неисправности.{sound}{oil} "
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
    if WARRANTY.search(text) and (not documented or actual or missing):
        return (
            "Руководство по ремонту не подтверждает гарантийное покрытие конкретного случая. "
            "Нужны условия гарантии, документы по ремонту и решение стороны, предоставляющей гарантию."
        )
    if PRICE.search(text) and WORK_ORDER.search(text) and (missing or actual or INSTANCE_FACT.search(text)):
        return "Чтобы назвать стоимость конкретного заказа, нужны расценки исполнителя и согласованная смета."
    if VEHICLE_ORIGIN.search(text) and (actual or missing):
        return (
            "Данных недостаточно, чтобы установить дату выпуска конкретной машины. "
            "Проверьте регистрационные документы и заводскую табличку по VIN автомобиля."
        )
    if SOFTWARE_HISTORY.search(text) and (PAST_SERVICE.search(text) or missing or actual):
        return (
            "Заводское обозначение двигателя не подтверждает, что меняли в программном обеспечении. "
            "Для подтверждения нужны текущий идентификатор программы из ЭБУ или запись об изменении."
        )
    if CONSUMABLE_ID.search(text) and PAST_SERVICE.search(text):
        return (
            "Марку уже залитой жидкости по цвету или модели двигателя подтвердить нельзя. "
            "Сверьте запись последнего обслуживания, этикетку или данные обслуживавшего участка."
        )
    if OTHER_EQUIPMENT.search(text) and missing:
        return (
            "Данных о модели двигателя недостаточно для этой комплектации. "
            "Уточните обозначение исполнения двигателя, автомобиля или установленного оборудования. "
            "Сверьте схему и маркировку с документацией производителя."
        )
    if TRACTION_BATTERY.search(text):
        return (
            "Руководство по двигателю не определяет режимы зарядки тяговой батареи. "
            "Чтобы проверить параметры, уточните её исполнение и документы автомобиля или батареи."
        )
    if (MEASURED_PROPERTY.search(text) and missing and not documented
            and (actual or INSTANCE_FACT.search(text) or FLUID_MIXTURE.search(text) or FUEL_USE.search(text))):
        if FLUID_MIXTURE.search(text) and FREEZING.search(text):
            return (
                "Данных недостаточно для оценки фактической температуры замерзания смеси. "
                "Нужны её состав и замер концентрации."
            )
        if FUEL_USE.search(text):
            return (
                "Пробега недостаточно, чтобы узнать фактический расход топлива. "
                "Нужны показания расходомера либо замеры остатка топлива вместе с данными заправок за этот период."
            )
        return (
            "Данных недостаточно для фактического значения у этого экземпляра. "
            "Нужны измерения или документ с результатом проверки именно этой детали."
        )
    if TORQUE.search(text) and (missing or FASTENER_BY_SIZE.search(text)):
        return (
            "Диаметра и шага резьбы недостаточно для выбора момента затяжки. "
            "Уточните узел, обозначение и исполнение крепежа, а также условия затяжки."
        )
    if LIMIT.search(text) and (missing or LIMIT_WITHOUT_COMPONENT.search(text)):
        return (
            "Данных недостаточно для выбора допуска. Уточните узел, точку и способ измерения, "
            "а также режим, при котором его проводят."
        )
    if CYLINDER.search(text) and (missing or CYLINDER_SYMPTOM.search(text)):
        return "Данных недостаточно, чтобы определить цилиндр. Нужны результаты диагностики и поцилиндровой проверки."
    if ACTUAL_STATE.search(text) and (missing or actual):
        return (
            "Одного признака недостаточно для вывода о состоянии машины и причине неисправности. "
            "Нужны результаты очного осмотра и диагностических измерений для указанного узла."
        )
    return None
