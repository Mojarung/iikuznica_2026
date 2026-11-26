from langchain_core.tools import tool


@tool
def diagnose(vehicle_id: str, session_id: str) -> None:
    """Запросить результат акустической диагностики для выбранной проверки."""


@tool
def search_manuals(question: str) -> None:
    """Найти сведения заводского руководства для двигателя выбранной машины."""


@tool
def prepare_ticket() -> None:
    """Подготовить редактируемый черновик дефектовки. Функция не отправляет заявку."""


TOOLS = (diagnose, search_manuals, prepare_ticket)
