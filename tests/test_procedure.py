import os
from contextlib import closing
from pathlib import Path

import pytest

from app.knowledge.catalog import MANUALS, reviewed_passages
from app.knowledge.ingest import PdfDocument, page_fragments, sha256_file
from app.knowledge.procedure import procedure_reply


ENGINE = "ЯМЗ-536"
Q = "Чем проверить исправность генератора?"
STEP = "Проверить исправность генератора\nпо амперметру."


def hit(text, **updates):
    return {"manual_id": "yamz-536-re", "source_id": "ex", "section": "Обслуживание",
            "quality": "text_layer", "engine_scope": [ENGINE], "pdf_page": 161,
            "source_sha256": reviewed_passages("yamz-536-re")[0][1].digest, "text": text} | updates


def test_one_complete_step_preserves_literal_lines_and_method():
    result = procedure_reply(ENGINE, Q, [hit("Очистить двигатель. " + STEP)])
    source, = result["evidence"]
    assert source["quote"] == STEP and source["quoted_lines"] == [1, 2]
    assert STEP in result["text"]


def test_periodic_service_uses_both_inclusion_and_replacement_trigger():
    text = ("ТРЕТЬЕ ТЕХНИЧЕСКОЕ ОБСЛУЖИВАНИЕ\n(ТО-3)\n"
            "1. Выполнить все операции ТО-1.\n2. Заменить уплотнение кожуха. "
            "При течи масла уплотнение требуется заменять не дожидаясь очередного обслуживания.\n"
            "3. Проверить герметичность соединений.")
    question = "Какое событие требует заменить уплотнение кожуха досрочно и входит ли весь перечень ТО-1 в ТО-3?"
    reply = procedure_reply(ENGINE, question, [hit(text)])
    source, = reply["evidence"]
    assert source["quote"] == text.rsplit("\n", 1)[0]
    assert "При течи масла" in reply["text"] and "Выполнить все операции ТО-1" in reply["text"]
    assert procedure_reply(ENGINE, question.replace("кожуха", "насоса"), [hit(text)]) is None
    assert procedure_reply(ENGINE, question.replace("ТО-1", "ТО-4"), [hit(text)]) is None


def test_centering_uses_pin_count_and_size_from_the_same_hand_fastening_step():
    text = ("3 Установить корпус насоса (1) на плиту, центрируя его по трём штифтам\n"
            "(4) диаметром 8 мм, ввернув 6 болтов M10-6gx35-8.8 в отверстия предварительно от руки.\n"
            "Действительно: Все 536-20-050020-110\nСтраница 3\nРуководство по ремонту\nЯМЗ-536, ЯМЗ-5361")
    question = "Как центрируют корпус насоса на плите, какой диаметр и число штифтов и как вворачивают крепёж?"
    reply = procedure_reply(ENGINE, question, [hit(text)])
    proof, = reply["evidence"]
    assert proof["quoted_lines"] == [1, 2] and proof["quote"] == "\n".join(text.splitlines()[:2])
    assert "по трём штифтам" in reply["text"] and "диаметром 8 мм" in reply["text"]
    assert procedure_reply(ENGINE, question.replace("плите", "фланце"), [hit(text)]) is None
    assert procedure_reply(ENGINE, question, [hit(text.replace("ЯМЗ-536, ", ""))]) is None


def test_removing_an_assembly_keeps_the_components_and_the_fastener_access():
    text = ("Приводной вал может быть снят в сборе с фланцем, муфтой и шестерней. Для этого необходимо отвернуть "
            "торцовым ключом через окна в муфте два болта крепления к корпусу.")
    question = "Хочу снять приводной вал в сборе. Какие детали останутся на валу и как добраться до болтов?"
    reply = procedure_reply(ENGINE, question, [hit(text)])
    assert reply["evidence"][0]["quote"] == text
    assert procedure_reply(ENGINE, question.replace("приводной вал", "вал насоса"), [hit(text)]) is None


@pytest.mark.parametrize("question", [
    "На моей машине чем проверить исправность генератора?",
    "При подозрении на неисправность чем проверить исправность генератора?",
    "Чем проверить исправность аккумулятора?", "Чем проверить исправность генератора на холостом ходу?",
    "Чем проверить и как заменить генератор?",
])
def test_state_or_additional_question_requires_evidence(question):
    assert procedure_reply(ENGINE, question, [hit(STEP)]) is None


def test_partial_stale_conditional_and_conflicting_steps_abstain():
    for items in (
        [hit(STEP.rstrip("."))], [hit(STEP, source_sha256="f" * 64)],
        [hit("Если двигатель остановился:\n" + STEP)], [hit(STEP, section="Холодная обкатка")],
        [hit(STEP), hit(STEP.replace("амперметру", "вольтметру"))],
    ):
        assert procedure_reply(ENGINE, Q, items) is None
    waiting = "Для проверки уровня масла необходимо подождать не менее 10 минут."
    assert procedure_reply(ENGINE, "Чем проверить уровень масла?", [hit(waiting)]) is None


def test_flattened_columns_and_partial_lists_cannot_support_steps():
    question = "Каков порядок затяжки шатунных болтов?"
    table = "Порядок затяжки шатунных болтов\nМомент Н·м\nУгол поворота\n40 90°\n70 115°"
    partial = "Шатунные болты затягивать в три приема:\n• 1 прием – завернуть оба болта от руки до упора;"
    assert procedure_reply(ENGINE, question, [hit(table), hit(partial)]) is None


def test_grouped_orientation_requires_the_requested_number_and_component():
    text = ("Метки крышки и корпуса насоса должны быть сориентированы так: для 1–3 секций "
            "они направлены в разные стороны, а для 4–8 секций метки направлены в одну\nсторону.")
    question = "Собираю насос восьмой секции. Как ориентировать метки крышки относительно корпуса?"
    reply = procedure_reply(ENGINE, question, [hit(text)])
    assert "4–8 секций" in reply["text"] and "в одну сторону" in reply["text"]
    assert reply["evidence"][0]["quote"] == text
    assert procedure_reply(ENGINE, question.replace("восьмой", "девятой"), [hit(text)]) is None
    assert procedure_reply(ENGINE, question.replace("секции", "втулки"), [hit(text)]) is None


def test_combined_installation_uses_the_material_for_the_requested_surface_only():
    text = ("2. Установить пробку редуктора:\n"
            "– смазать кольцо маслом;\n"
            "– установить пробку в отверстие крышки, предварительно нанеся на резьбу пробки герметик.")
    question = "Куда поставить пробку редуктора и чем обработать её резьбу перед установкой?"
    reply = procedure_reply(ENGINE, question, [hit(text)])
    assert "в отверстие крышки" in reply["text"] and "резьбу пробки герметик" in reply["text"]
    assert "маслом" not in reply["text"] and reply["evidence"][0]["quote"] == text
    assert procedure_reply(ENGINE, question.replace("резьбу", "фланец"), [hit(text)]) is None


def test_direct_material_instruction_requires_joint_surfaces_and_a_unique_product():
    step = "Смазать резьбу и торцы шпилек крышки редуктора\nконсистентной смазкой!"
    text = ("ПРЕДУПРЕЖДЕНИЕ\n" + step
            + "\nДействительно: Все 536-20-050020-050\nСтраница 3\nРуководство по ремонту\nдвигателей ЯМЗ-5361.")
    other_joint = hit(step.replace("редуктора", "насоса"), source_id="other")
    partial = hit("Смазать резьбу шпилек крышки редуктора моторным маслом М10Г2к.", source_id="partial")
    question = "При сборке чем смазывают крепёж крышки редуктора и какие поверхности шпилек нужно смазать?"
    reply = procedure_reply(ENGINE, question, [partial, other_joint, hit(text)])
    assert reply["evidence"][0]["quote"] == step and reply["evidence"][0]["quoted_lines"] == [2, 3]
    assert "М10Г2к" not in reply["text"]
    conflict = hit(step.replace("консистентной смазкой", "трансмиссионным маслом"), source_id="conflict")
    mixed = hit("Смазать торцы шпилек корпуса насоса и резьбу шпилек крышки редуктора консистентной смазкой!")
    assert procedure_reply(ENGINE, question, [partial, other_joint]) is None
    assert procedure_reply(ENGINE, question, [mixed]) is None
    assert procedure_reply(ENGINE, question.replace("шпилек", "винтов"), [hit(text)]) is None
    assert procedure_reply(ENGINE, question, [hit(text), conflict]) is None


def test_retry_procedure_preserves_the_wait_attempts_and_equipment_mode():
    general = ("Если поток не восстановился, повторную продувку можно выполнить спустя 4–5 минут. "
               "Если после двух попыток поток не восстановился, следует проверить сетку.")
    assisted = general.replace("4–5 минут", "40 секунд")
    sources = [hit(general, section="Работа агрегата"), hit(assisted, section="Работа с блоком БП")]
    question = "Без БП поток не восстановился. Когда повторить продувку и что делать, если две попытки не помогли?"
    assert procedure_reply(ENGINE, question, sources)["evidence"][0]["quote"] == general
    assert procedure_reply(ENGINE, question.replace("Без БП", "С БП"), sources)["evidence"][0]["quote"] == assisted
    assert procedure_reply(ENGINE, question.replace("две попытки", "три попытки"), sources) is None


def test_staged_tightening_requires_both_torque_values_and_the_named_joint():
    text = ("4. Винты крепления фланца насоса должны быть затянуты в два приёма, начиная с верхнего винта:\n"
            "– предварительно – от 4 до 5 Н·м;\n"
            "– окончательно – от 10 до 15 Н·м.")
    question = "Ставлю фланец насоса. С какого винта начинать и какие моменты при предварительной и окончательной затяжке?"
    reply = procedure_reply(ENGINE, question, [hit(text)])
    assert "с верхнего винта" in reply["text"] and "5 Н·м" in reply["text"] and "15 Н·м" in reply["text"]
    assert procedure_reply(ENGINE, question.replace("насоса", "фильтра"), [hit(text)]) is None
    assert procedure_reply(ENGINE, question.replace("винта", "винта М8"), [hit(text)]) is None


@pytest.mark.parametrize(("manual_id", "page", "question", "phrase"), [
    ("yamz-536-re", 161, Q, "по амперметру"),
    ("zmz-5234-rk", 21, "Чем проверить зазор между коромыслом и стержнем клапана?", "с помощью щупа"),
    ("yamz-536-re", 99, "Каков порядок затяжки шатунных болтов?", "• 3 прием – довернуть болты"),
    ("yamz-536-rk", 319, "Чем смазывают крепёж крышек коренных подшипников и какие поверхности болтов смазывают?",
     "подшипников моторным маслом!"),
    ("zmz-5234-rk", 28, "Каков порядок проверки уровня масла?", "до упора;"),
])
def test_live_pdf_steps(manual_id, page, question, phrase):
    manual = MANUALS[manual_id]
    path = Path(os.getenv("MANUALS_PATH", "materials")) / manual.filename
    if not path.exists():
        pytest.skip("requires customer-provided manuals")
    with PdfDocument(path) as document, closing(document[page - 1]) as pdf_page:
        hits, _ = page_fragments(manual, pdf_page, page, sha256_file(path))
    source, = procedure_reply(manual.engines[0], question, hits)["evidence"]
    assert phrase in source["quote"] and source["quote"] in source["text"]
    if page == 99:
        assert source["quote"].startswith("Затяжку болтов начинать")
        clipped = source["quote"].split(";\n• 3 прием")[0] + "."
        assert procedure_reply(manual.engines[0], question, [source | {"text": clipped}]) is None
