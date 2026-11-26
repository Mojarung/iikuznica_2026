import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Manual:
    id: str
    filename: str
    designation: str
    title: str
    revision: str
    pages: int
    engines: tuple[str, ...]


@dataclass(frozen=True)
class ReviewedPassage:
    digest: str
    start: str
    end: str
    section: str
    fault_code: str
    answer: str


MANUALS = {manual.id: manual for manual in (
    Manual("yamz-236-re", "ЯМЗ_236_руководство по эксплуатации.pdf", "236-3902150-Б РЭ",
           "Двигатели ЯМЗ-236М2 и ЯМЗ-238М2. Руководство по эксплуатации", "2010", 172,
           ("ЯМЗ-236М2",)),
    Manual("yamz-236-rk", "ЯМЗ_236_руководство по РЕМОНТУ.pdf", "236.01.01 РК",
           "Руководство по ремонту двигателей ЯМЗ-236М2 и ЯМЗ-238М2", "236.01.01", 287,
           ("ЯМЗ-236М2",)),
    Manual("yamz-536-re", "yamz-536_re_2016.pdf", "536.3902150 РЭ",
           "Двигатели ЯМЗ-536. Руководство по эксплуатации", "2016", 285, ("ЯМЗ-536",)),
    Manual("yamz-536-rk", "yamz-536_rk_2013.pdf", "536.01.02 РК",
           "Двигатели ЯМЗ-536. Руководство по ремонту", "2013", 603, ("ЯМЗ-536",)),
    Manual("zmz-4090-re-rk", "zmz-40904-40905_rk_2025.pdf", "РЭ ЗМЗ-40904.10 / ЗМЗ-40905.10",
           "Руководство по эксплуатации, техническому обслуживанию и ремонту двигателей "
           "ЗМЗ-40904.10 и ЗМЗ-40905.10", "2025, 10-е издание", 238,
           ("ЗМЗ-40904.10", "ЗМЗ-40905.10")),
    Manual("zmz-5234-rk", "zmz-5234_rk_2025.pdf", "РК ЗМЗ-5234.10",
           "Двигатели ЗМЗ-5234.10 со сцеплением. Руководство по ремонту",
           "2025, 5-е издание", 158, ("ЗМЗ-5234.10",)),
)}

ENGINE_SPACING = re.compile(r"\b(ямз|змз)\s*[–—−-]?\s*(?=\d)", re.I)
SHARED_SCOPE = re.compile(r"\b(?:для\s+обоих\s+двигателей|обеих\s+модификаций|общие\s+для)\b", re.I)
YAMZ_238 = re.compile(r"\bямз-238[а-я\d]*\b", re.I)
ZMZ_SHARED_PAGES = frozenset({24, 26})

# These passages were checked against the physical page images.
VISUALLY_VERIFIED = {
    ("yamz-236-re", 31): ReviewedPassage(
        "4268a9519e02a668a826fe6d154de0360f6767015868ca2de7410ba570d73dd1",
        "величина теплового зазора у впускного и выпускного", "менее чем через 15 минут после его остановки",
        "Регулировка клапанного механизма", "F01",
        "Тепловой зазор впускных и выпускных клапанов регулируют в пределах 0,25–0,30 мм. "
        "После проворачивания коленчатого вала при проверке допустимы 0,20–0,40 мм. "
        "Регулировать на холодном двигателе или менее чем через 15 минут после остановки.",
    ),
    ("yamz-536-re", 173): ReviewedPassage(
        "402bc070b9f63d9aab3058e44e8418fcfaf5b9198f7a22a4cc93d9bbef94a7c3",
        "регулировку тепловых зазоров в клапанном механизме", "для выпускных клапанов",
        "Регулировка зазоров в клапанном механизме", "F01",
        "Зазор между чашкой коромысла и торцом траверсы клапанов: впускные 0,30–0,40 мм, "
        "выпускные 0,40–0,50 мм. Регулировать на холодном двигателе или не ранее чем "
        "через один час после остановки. Порядок работы цилиндров 1–5–3–6–2–4.",
    ),
}


def normalize_engines(text: str) -> str:
    return ENGINE_SPACING.sub(r"\1-", text.casefold())


def applicable_engines(manual: Manual, text: str, page: int | None = None) -> list[str]:
    normalized = normalize_engines(text)
    mentioned = [engine for engine in manual.engines if engine.casefold() in normalized]
    if len(manual.engines) == 1:
        if manual.engines[0] == "ЯМЗ-236М2" and YAMZ_238.search(normalized) and not mentioned:
            return []
        return list(manual.engines)
    if SHARED_SCOPE.search(normalized):
        return list(manual.engines)
    if not mentioned and page in ZMZ_SHARED_PAGES:
        return list(manual.engines)
    if not mentioned and page == 25 and "датчик давления и температуры" not in normalized:
        # The page contains a scoped sensor row amid the shared technical table.
        return list(manual.engines)
    return mentioned if len(mentioned) == 1 else []
