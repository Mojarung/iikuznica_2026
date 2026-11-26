"""Explanations for facts that require a record about a particular item or event."""
import re


def refusal_reason(question: str, *, work_only=False) -> str | None:
    text = " ".join(question.casefold().replace("ё", "е").split())
    # Test independent cues for the fact requested and the kind of source that
    # could establish it. Never copy user-supplied numbers or claims into a reply.
    def mentions(pattern):
        return re.search(pattern, text) is not None

    instance = mentions(r"\b(?:именно|фактическ\w*|конкретн\w*|мой|моя|моей|моего|моем|наш\w*|"
                        r"экземпляр\w*|установленн\w*|последн\w*|прошл\w*)\b")
    asks_fact = mentions(r"\b(?:как[оуаие]\w*|сколько|назов\w*|скажи\w*|сообщ\w*|покаж\w*|определ\w*|"
                         r"подтверд\w*|установи\w*|докаж\w*|был\w*\s+ли)\b")
    # A request for a method, a location or the prescribed limit may mention
    # the very same document or part as an instance-specific question.
    reference = mentions(r"\b(?:как\s+(?:найти|узнать|проверить|определить|измерить|выполнить|оформить)|"
                         r"где\s+(?:найти|искать|указан\w*|наход\w*|нанес\w*|располож\w*)|"
                         r"каки\w*\s+(?:должн\w*|допустим\w*)|как\w*\s+норм\w*|допускается|допустим\w*\s+"
                         r"(?:количеств\w*|уров\w*|содержани\w*)|долж\w*\s+быть|предельно\s+допустим\w*)\b")
    if reference or not asks_fact:
        return None
    record = mentions(r"\b(?:акт(?:а|е|ом|ы)?|журнал\w*|наряд\w*|отметк\w*|исполнител\w*|механик\w*|мастер\w*)\b")
    past_work = mentions(r"\b(?:выполн(?:ил|ен)\w*|проводил\w*|проведен\w*|проверил\w*|проверен\w*|"
                         r"испыта(?:л|н)\w*|записан\w*|зарегистрирова\w*|сделал\w*)\b")
    if record and past_work and (instance or mentions(r"\b(?:факт|действительно|подтверд\w*|был\w*\s+ли)\b")):
        return ("По руководству нельзя подтвердить выполнение работ на конкретном двигателе или их результат. "
                "Нужны акт выполненных работ, запись в журнале испытаний или протокол с результатом и идентификатором машины.")
    if work_only:
        return None
    if mentions(r"\b(?:серийн\w*|заводск\w*|индивидуальн\w*)\s+номер\w*\b") and instance:
        return ("Чтобы установить номер конкретного экземпляра, нужна его заводская маркировка "
                "либо запись идентификации установленного узла. Одного обозначения модели недостаточно.")
    if mentions(r"\b(?:самодельн\w*|нештатн\w*|нестандартн\w*|переделк\w*)\b") and mentions(
        r"\b(?:чертеж\w*|эскиз\w*|размер\w*|допуск\w*|момент\w*|затяжк\w*|резьб\w*)\b"
    ):
        return ("Штатное руководство не подтверждает размеры, допуски или момент затяжки изменённого соединения. "
                "Нужен чертёж или спецификация изготовителя именно этой детали с требованиями к соединению.")
    if mentions(r"\b(?:проб[аеуы]|лаборатор\w*|анализ\w*)\b") and instance and mentions(
        r"\b(?:сколько|содержани\w*|концентрац\w*|количеств\w*|результат\w*|обнаруж\w*|показал\w*)\b"
    ):
        return ("Для ответа о конкретной пробе нужен лабораторный протокол с её идентификатором, "
                "датой и измеренным результатом. В руководстве нет показаний этой пробы.")
    if mentions(r"\b(?:цен[ауые]|стоимост\w*|смет\w*|сколько\s+стоит|сколько\s+стоила)\b") and not mentions(
        r"\b(?:гаранти\w*|делени\w*\s+шкал\w*)\b"
    ):
        return ("Для подтверждения цены нужны датированное предложение поставщика или смета исполнителя "
                "с перечнем деталей и работ. По руководству стоимость заказа определить нельзя.")
    return None
