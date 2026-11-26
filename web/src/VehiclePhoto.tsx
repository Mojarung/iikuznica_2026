import photos from "./vehiclePhotos.json";
import engines from "./enginePhotos.json";

export function VehiclePhoto({ model, engine }: { model: string | null; engine?: string }) {
  const vehicle = model && Object.hasOwn(photos, model) ? photos[model as keyof typeof photos] : undefined;
  const photo = vehicle || (engine && Object.hasOwn(engines, engine) ? engines[engine as keyof typeof engines] : undefined);
  if (!photo) return null;
  const label = vehicle ? `Фото модели ${model}` : engine === "ЯМЗ-536" ? "Двигатель семейства · ЯМЗ-53642" : "Двигатель семейства · ЯМЗ-236";
  return <figure className="vehicle-photo">
    <img src={photo.src} alt={label} width="420" height="200" decoding="async"/>
    <figcaption>{label} · <a href={photo.source} target="_blank" rel="noreferrer">{photo.author}</a>
      {" · "}<a href={photo.licenseUrl} target="_blank" rel="noreferrer">{photo.license}</a></figcaption>
  </figure>;
}
