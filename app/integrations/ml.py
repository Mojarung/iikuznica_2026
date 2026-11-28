from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, model_validator


FUEL_CONFLICTS = {
    ("бензин", "F08"): "Дизельная топливоподача",
    ("дизель", "F13"): "Подача бензина",
}


def diagnosis_conflict(result: dict, engine: str, fuel: str | None) -> str | None:
    if result.get("status") != "anomaly":
        return None
    code = result.get("anomaly_type")
    fuel = (fuel or "").strip().casefold()
    if system := FUEL_CONFLICTS.get((fuel, code)):
        return (f"Ошибка модели. В карточке указан двигатель {engine}, топливо — {fuel}. "
                f"Модель вернула {code} «{system}». Тип сигнала не подходит этому двигателю. "
                "Причина поломки не установлена. Заказывать детали по этой записи оснований нет. Повторите проверку "
                "или передайте машину на очную дефектовку. Для такого сигнала нет применимого основания "
                "в руководстве двигателя. Заявка в ТОиР недоступна до уточнения.")
    return None


class Diagnosis(BaseModel):
    vehicle_id: str
    session_id: str
    status: Literal["normal", "anomaly", "check_failed"]
    anomaly_type: str | None = Field(pattern=r"^F(0[1-9]|1[0-4])$")
    anomaly_title: str | None
    anomaly_score: float | None = Field(ge=0, le=1)
    confidence: float | None = Field(ge=0, le=1)
    signal_quality: Literal["good", "warning", "bad"]
    description: str
    model_version: str

    @model_validator(mode="after")
    def consistent_status(self):
        if self.status == "check_failed":
            if self.signal_quality != "bad" or any(value is not None for value in (
                self.anomaly_score, self.confidence, self.anomaly_type, self.anomaly_title
            )):
                raise ValueError("inconsistent failed check")
        elif self.signal_quality == "bad" or self.anomaly_score is None or self.confidence is None:
            raise ValueError("missing usable score or confidence")
        elif self.status == "anomaly":
            if not self.anomaly_type or not self.anomaly_title or self.anomaly_score < 0.5:
                raise ValueError("inconsistent anomaly")
        elif self.anomaly_type is not None or self.anomaly_title is not None:
            raise ValueError("unexpected fault for a normal result")
        return self


class DiagnosisError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status


def diagnose(client: httpx.Client, base_url: str, vehicle_id: str, session_id: str) -> Diagnosis:
    try:
        response = client.post(
            f"{base_url.rstrip('/')}/diagnose",
            json={"vehicle_id": vehicle_id, "session_id": session_id},
            timeout=3,
        )
    except httpx.RequestError as exc:
        raise DiagnosisError(503, "Сервис диагностики недоступен. Повторите запрос.") from exc
    if response.status_code == 404:
        raise DiagnosisError(404, "Проверка не принадлежит выбранной машине. Выберите другую проверку.")
    if response.status_code != 200:
        raise DiagnosisError(502, "Сервис диагностики вернул ошибку. Проверьте подключение.")
    try:
        result = Diagnosis.model_validate_json(response.content)
    except ValidationError as exc:
        raise DiagnosisError(502, "Формат результата диагностики изменился. Проверьте настройки сервиса.") from exc
    if (result.vehicle_id, result.session_id) != (vehicle_id, session_id):
        raise DiagnosisError(502, "Сервис вернул результат для другой проверки. Повторите запрос.")
    return result
