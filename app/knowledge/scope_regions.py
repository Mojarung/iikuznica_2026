"""Edition-locked common procedures in a manual covering multiple engine variants."""
import hashlib


# The 2025 ZMZ edition, p. 2, covers both models. Its service and assembly sections
# distinguish shared procedures from model-specific instructions. Ranges are inclusive PDF text lines,
# optionally followed by models whose equipment fitment is conditional.
# Hash each complete page so a different extraction layout cannot inherit the review.
ZMZ_DIGEST = "99cf64334c578d668ce67bc4c9a1d7b0bb1e9c59ddac982b6061ea18533a7147"
STARTER_SPECS = "Стартер. Основные технические данные"
SHARED_PROCEDURES = {
    23: ("9155a022f245e10e437256d92b41bda48e6a8d781230fe7af4ab9d9504fdb915",
         [(1, 7, "Заводской номер двигателя. Описательная часть VDS для выпуска с 3 июня 2019 года")]),
    33: ("eccad0edbbab4217ce58800b0b8ac965e76903effd292a8f36267891f8952c60",
         [(1, 8, "Поршень. Конструкция, профиль и покрытие юбки"), (9, 15, "Поршень. Размерные группы и ориентация")]),
    34: ("2e80170a4900ec3a557b3d8f01885e300a37d58e516296f1d63c2f26c78a42ef",
         [(1, 13, "Поршневые кольца. Конструкция и ориентация")]),
    48: ("796eac1cac9cb00db5743933b1306f3ecc45f24c6fb0a7168e5407131db79530",
         [(1, 13, "Установка гидронатяжителя цепи привода распределительных валов")]),
    58: ("157ce0235b01e840761f81dd7ff19c37c37a32e5c6e533b6054adc2819976a62",
         [(1, 5, "Система охлаждения. Устройство"), (8, 13, "Система охлаждения. Схема циркуляции жидкости")]),
    59: ("0b4ea1618292338f4804cdf29a713e44c903130631701a1daff5d9ae9d519096",
         [(4, 6, "Система охлаждения. Оптимальный температурный режим")]),
    61: ("379969fcd54638cc805e29d5122a4311be63dca7bacc44f89ad4d2eefea0fce2",
         [(1, 12, "Термостат. Устройство и схема клапанов"), (13, 20, "Термостат. Малый и большой круги охлаждения")]),
    62: ("7d031d85407ec74f7cdb4cec7efd710c5b21d0132b2bc491dd9ed2a1c8a9a85f",
         [(1, 12, "Термостат. Дренажный клапан, установка и эксплуатация")]),
    74: ("1a06af5f72a2fac66fd337143dd53505e53275849a0f7fcd5a5c20cb07a92eda",
         [(28, 28, "Топливные рампы. Сноска к обозначениям деталей")]),
    88: ("3471be936d204766ce731b0c56f1b6ed6cf6d3335615ed51a9a4ace479136e5e",
         [(1, 9, "Генератор. Эксплуатация и проверка работоспособности")]),
    89: ("e49e8c3cf040f1510f9d506921b1074985e8a9ed9d2cf51a2ea4a4287a9cbdf0",
         [(4, 8, STARTER_SPECS)]),
    # Keep the fitment qualification and installation location in the same source line.
    90: ("e06dfd6a54770877dc4040a392763d25f1cabd0809ca44869216d834547f52d7",
         [(2, 2, "Датчик аварийного давления масла. Применение и место установки", "ЗМЗ-40905.10")]),
    91: ("ab0431dd07017afe24b300537988ae8e9e37ba9ca8df3b599b878a686c95ccf9",
         [(1, 22, "Эксплуатация двигателя. Предупреждения"), (23, 33, "Пуск, прогрев и остановка двигателя")]),
    92: ("8e4c536c4862af5c131ec3f8764542a6e570fdd2415783ea2a64d48ada1a8b16",
         [(1, 19, "Пуск, прогрев и остановка двигателя"), (20, 31, "Обкатка двигателя в составе автомобиля")]),
    93: ("66885756732f82cd59bf6b39f06d5e8667d8863d9c80edc22035439417c5878e",
         [(1, 1, "Обкатка двигателя в составе автомобиля"), (2, 14, "Рекомендуемые режимы эксплуатации")]),
    94: ("80e8c982c4374733f646efcb82c6d447d56bdee6974f6c4c1164079bce6d5140",
         [(1, 26, "Техническое обслуживание двигателя")]),
    95: ("1544a4496bf206ea83648abca62e53abe99efdc74d14f87ebed77d95a2ae5eec",
         [(1, 26, "Система смазки")]),
    96: ("f32f5938a8109e0d76ff7ed31796349e1977df8e600eef8139306401d39ac884",
         [(1, 35, "Система смазки")]),
    97: ("9982372babfd56049ca552c18b1742ac77fcc8d20b17def93ea168f5d52e1650",
         [(1, 4, "Система вентиляции картера"), (9, 27, "Система охлаждения")]),
    98: ("3f3fcf49e69f269f4c6dd8adc5cae7322bc5cd1c129737ba5e3d0a4c6f904856",
         [(1, 20, "Система охлаждения")]),
    125: ("2fdb78d6ebb1ffb653cc9bda0d3a269de8591d3a3d39552b6bb343d577d5b435",
          [(29, 40, "Ремонт коленчатого вала")]),
    127: ("9c3ddd864a8f738f7dfe1c2ae855d0ae16312b355264ac74242f6ca2a77cae54",
          [(1, 20, "Ремонт коленчатого вала")]),
    # The journal-diameter rows above this range depend on the bearing types in the footnotes.
    128: ("5eefbf800ff38cd02e22056d18bbd2f96cff738551f0ff30ac4ba8468491d339",
          [(15, 27, "Таблица 11. Коленчатый вал — номинальный, предельно допустимый и ремонтные размеры, мм")]),
    147: ("8b2479fc0bf175006a6cb72259f37f4aab27e890ecacd895ff072816af1dbfb8",
          [(20, 29, "Ремонт водяного насоса")]),
    148: ("eef845ce150836187d970453a82817e8a9d89373fe74c96901f7d07452e889a1",
          [(1, 6, "Разборка водяного насоса"), (7, 20, "Сборка водяного насоса"),
           (21, 30, "Проверка и сборка водяного насоса. Условия и предупреждения")]),
    149: ("c967d71f4e28e185b2b6487744024dc6916a33736f94ef074793e509e469ffa4",
          [(1, 8, "Разборка водяного насоса. Иллюстрации")]),
    # The press-tool dimension A differs by seal part number.
    150: ("b599647c1c701d6dbebdb4b50ee68b73ddcabfbb3d1bd4add275d3d6909ae087",
          [(1, 4, "Сборка водяного насоса. Запрессовка подшипника и уплотнения"),
           (9, 12, "Сборка водяного насоса. Оправка и ступица шкива")]),
    151: ("3ea74e05fe7023aa3d362f6f3a421fe259b40a6f0cd8b998ffed5cbf7fb04686",
          [(1, 2, "Сборка водяного насоса. Напрессовка крыльчатки"), (3, 18, "Проверка термостата")]),
    152: ("55c8c667c30c725af59a3b2c08b7fad0dd519fd166a065705ff21846717f0032",
          [(1, 3, "Проверка термостата")]),
    154: ("42072df62bec17a4c767fa1473122a56260e4ba79596c1dd3bf86394c401f776",
          [(18, 22, "Ремонт масляного насоса")]),
    155: ("677b766f9ba933ba28ebcea6a4e6591dd974759a7d4069ea1631f43d4b0b80ff",
          [(1, 7, "Разборка масляного насоса")]),
    156: ("0622184845eb96475216755b53812efb484001966b0196c47df7b5ee389ea557",
          [(1, 15, "Разборка масляного насоса и проверка редукционного клапана")]),
    157: ("e521d2ef6f1d16e3845af713f5235d01e534c6ef9cee21f743e9e15b4064fe57",
          [(1, 20, "Проверка и сборка масляного насоса")]),
    158: ("7819cfcce39422ca7561f79c99706c6f711c2072ec011e949eb0c4e252bbb9c9",
          [(1, 14, "Ремонт привода масляного насоса")]),
    161: ("277576453be75d7517aa77732b6299a4920670cc246a60a176128466c714ba17",
          [(1, 9, "Подготовка рабочего места и деталей к сборке"),
           (24, 38, "Сборка двигателя. Смазка, осмотр и герметизация деталей")]),
    162: ("6985d65d9e0bd116f7fa21098343e323ae6fe6450536fd58ca9ff1fa1b45966b",
          [(1, 15, "Сборка двигателя. Требования к деталям и крепежу"),
           (16, 20, "Сборка двигателя. Подготовка блока цилиндров")]),
    163: ("a8461e622db7c96c451125bd49a308bcc3152c634f51a35925965be7568f83d7",
          [(1, 10, "Сборка двигателя. Установка пробок масляных каналов блока и головки цилиндров"),
           (11, 18, "Сборка двигателя. Очистка и подготовка коленчатого вала")]),
    164: ("120f899ef152b31a1a104cfcadf5100e5f2bd6f609912b13964b517f625cc221",
          [(1, 10, "Сборка двигателя. Установка вкладышей и коленчатого вала"),
           (11, 19, "Сборка двигателя. Установка упорных полушайб и крышек коренных опор")]),
    165: ("790ae66455faf926d61ebe89641732ee2918f00f013400db1d97bb82b348d800",
          [(1, 9, "Сборка двигателя. Ориентация крышек коренных опор и проверка вращения коленчатого вала")]),
    166: ("328b21788a6382bd337ef8e46e1169eb09d77eefc7437a8a8c9c49f6e20ae7e1",
          [(1, 8, "Сборка двигателя. Проверка осевого зазора коленчатого вала"),
           (9, 18, "Сборка двигателя. Проверка и запрессовка заднего сальника")]),
    # Part-specific mandrels for springless seals are described across the page break.
    167: ("936527cc4db0d39ac5336809bb5a67f157987686671039ae8454a15dbeea803d",
          [(1, 9, "Сборка двигателя. Смазка заднего сальника и установка сальникодержателя")]),
    168: ("e8a368b00865cedac8284475aff7949154f7cfe37109059458f1b7b6f904ceb1",
          [(7, 13, "Сборка двигателя. Установка маховика"), (14, 15, "Сборка двигателя. Запрессовка подшипника маховика")]),
    181: ("f876b4228f71b2b421fe02b3605d03d4be40a89362064ad7cb9b37dafe60547e",
          [(2, 18, "Сборка двигателя. Распределительные валы")]),
    182: ("815f0139a88d6eeb1ce63dbd4b38de0d55d493e2ff549d78957f2ab0efacc50e",
          [(1, 15, "Сборка двигателя. Распределительные валы")]),
}
SCOPED_PROCEDURES = {
    74: ("1a06af5f72a2fac66fd337143dd53505e53275849a0f7fcd5a5c20cb07a92eda",
         [(1, 8, "Топливные рампы ЗМЗ-40904.10", "ЗМЗ-40904.10"),
          (9, 21, "Топливные рампы ЗМЗ-40905.10", "ЗМЗ-40905.10")]),
}


def _reviewed_regions(manual, page, digest, lines, registry):
    if manual.id != "zmz-4090-re-rk" or digest != ZMZ_DIGEST or page not in registry:
        return []
    expected, regions = registry[page]
    page_text = "\n".join(line for line, _ in lines)
    if hashlib.sha256(page_text.encode()).hexdigest() != expected:
        return []
    return [(title, lines[first - 1:last], scope) for first, last, title, *scope in regions]


def shared_procedures(manual, page, digest, lines):
    return _reviewed_regions(manual, page, digest, lines, SHARED_PROCEDURES)


def scoped_procedures(manual, page, digest, lines):
    return _reviewed_regions(manual, page, digest, lines, SCOPED_PROCEDURES)


def shared_table_fields(manual, page, digest, title):
    # PDF 89 merges the voltage cell above both model columns; power has one cell per model.
    if manual.id == "zmz-4090-re-rk" and digest == ZMZ_DIGEST and page == 89 and title == STARTER_SPECS:
        return ["nominal_voltage"]
    return []
