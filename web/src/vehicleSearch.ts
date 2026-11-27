import type { Vehicle } from "./api";

export function searchFields(vehicle: Vehicle) {
  return [vehicle.vehicle_id, vehicle.garage_no, vehicle.make, vehicle.model, vehicle.engine_model]
    .filter((value): value is string => Boolean(value));
}

export function normalize(value: string) {
  return value.toLocaleLowerCase("ru").replace(/[\s-]+/g, "");
}

const platePattern = /^([АВЕКМНОРСТУХ])(\d{3})([АВЕКМНОРСТУХ]{2})(\d{2,3})$/u;
const letters: Readonly<Record<string, string>> = {
  A: "А", B: "В", E: "Е", K: "К", M: "М", H: "Н", O: "О",
  P: "Р", C: "С", T: "Т", Y: "У", X: "Х",
};

export function normalizePlate(value: string) {
  return Array.from(normalize(value).toUpperCase(), letter => letters[letter] ?? letter).join("");
}

export function russianPlateParts(value: string) {
  const match = normalizePlate(value).match(platePattern);
  if (!match) return undefined;
  const [, head, digits, suffix, region] = match;
  return { head, digits, suffix, region };
}

export function vehicleMatchesQuery(vehicle: Vehicle, query: string) {
  return searchFields(vehicle).some(value => normalize(value).includes(query))
    || (Boolean(russianPlateParts(vehicle.vehicle_id)) && normalizePlate(vehicle.vehicle_id).includes(normalizePlate(query)));
}
