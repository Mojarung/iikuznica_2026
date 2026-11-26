import re
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class TechnicalNorm:
    parameter: str
    minimum: str | None
    maximum: str | None
    unit: str
    condition: str
    requires: tuple[str, ...] = ()
    excludes: tuple[str, ...] = ()

    def __post_init__(self):
        bounds = [Decimal(value) for value in (self.minimum, self.maximum) if value is not None]
        if (not bounds or any(not value.is_finite() for value in bounds) or bounds != sorted(bounds)
                or not all(value.strip() for value in (self.parameter, self.unit, self.condition))):
            raise ValueError("invalid technical norm")

    def applies_to(self, question: str) -> bool:
        return (all(re.search(pattern, question, re.I) for pattern in self.requires)
                and not any(re.search(pattern, question, re.I) for pattern in self.excludes))

    def render(self) -> str:
        if self.minimum == self.maximum:
            value = self.minimum
        elif self.minimum is None:
            value = f"не более {self.maximum}"
        elif self.maximum is None:
            value = f"не менее {self.minimum}"
        else:
            value = f"{self.minimum}–{self.maximum}"
        return f"{self.parameter} — {value.replace('.', ',')} {self.unit}. Условия — {self.condition}."
