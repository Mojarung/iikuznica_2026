import photos from "./vehiclePhotos.json";

export function VehiclePhoto({ model }: { model: string | null }) {
  if (!model || !Object.hasOwn(photos, model)) return null;
  const photo = photos[model as keyof typeof photos];
  return <figure className="vehicle-photo">
    <img src={photo.src} alt={`Пример модели ${model}`} width="420" height="200"/>
    <figcaption>Фото модели · <a href={photo.source} target="_blank" rel="noreferrer">{photo.author}</a>
      {" · "}<a href={photo.licenseUrl} target="_blank" rel="noreferrer">{photo.license}</a></figcaption>
  </figure>;
}
