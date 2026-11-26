import type { Vehicle } from "./api";

export function searchFields(vehicle: Vehicle) {
  return [vehicle.vehicle_id, vehicle.garage_no, vehicle.make, vehicle.model, vehicle.engine_model]
    .filter((value): value is string => Boolean(value));
}

export function normalize(value: string) {
  return value.toLocaleLowerCase("ru").replace(/[\s-]+/g, "");
}
