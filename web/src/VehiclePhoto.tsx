import photos from "./vehiclePhotos.json";
import engines from "./enginePhotos.json";

export function VehiclePhoto({ model, engine }: { model: string | null; engine?: string }) {
  const vehicle = model && Object.hasOwn(photos, model) ? photos[model as keyof typeof photos] : undefined;
  const photo = vehicle || (engine && Object.hasOwn(engines, engine) ? engines[engine as keyof typeof engines] : undefined);
  if (!photo) return null;
  const label = vehicle ? `Справочное фото модели ${model}`
    : `Справочное фото двигателя семейства ${engine === "ЯМЗ-536" ? "ЯМЗ-536" : "ЯМЗ-236"}`;
  return <figure className="vehicle-photo">
    <img src={photo.src} alt="" width="420" height="200" loading="lazy" decoding="async"/>
    <figcaption>{label}</figcaption>
  </figure>;
}
