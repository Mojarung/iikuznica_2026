import { russianPlateParts } from "./vehicleSearch";
import "./vehicle-plate.css";

export function VehiclePlate({ value, size = "compact" }: { value: string; size?: "compact" | "large" }) {
  const plate = russianPlateParts(value);
  if (!plate) return <span className="vehicle-plate-fallback">{value}</span>;
  const { head, digits, suffix, region } = plate;
  return <span className="vehicle-plate" data-size={size}>
    <span className="sr-only">{value}</span>
    <span className="vehicle-plate-frame" aria-hidden="true">
      <span className="vehicle-plate-series">
        <span>{head}</span><span>{digits}</span><span>{suffix}</span>
      </span>
      <span className="vehicle-plate-region">
        <span>{region}</span>
        <span className="vehicle-plate-country">RUS<span className="vehicle-plate-flag"/></span>
      </span>
    </span>
  </span>;
}
