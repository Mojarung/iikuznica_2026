const paths = {
  compose: "M14 4H5a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h13a2 2 0 0 0 2-2v-8 M11 14l1-4 7-7 3 3-7 7z",
  sidebar: "M3 4h18v16H3z M9 4v16",
  pulse: "M2 12h5l3-8 4 16 3-8h5",
  fleet: "M3 6h11v10H3z M14 9h4l3 4v3h-7 M5 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0 M15 18a2 2 0 1 0 4 0 2 2 0 1 0-4 0",
  person: "M8 7a4 4 0 1 0 8 0 4 4 0 1 0-8 0 M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2",
  chief: "M12 3 4 6v6c0 4.6 3.2 7.2 8 10 4.8-2.8 8-5.4 8-10V6z M8.5 12l2.5 2.5 4.5-5",
  search: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0 M15 15l6 6",
  down: "m6 9 6 6 6-6",
  diagonal: "M6 18 18 6 M6 6h12v12",
  calendar: "M3 5h18v16H3z M3 10h18 M8 3v4 M16 3v4",
  check: "m5 12 4 4L19 6",
  close: "M6 6l12 12 M18 6 6 18",
  attachment: "m20 11-8.5 8.5a4.25 4.25 0 0 1-6-6l9-9a2.75 2.75 0 0 1 3.9 3.9l-9 9a1.25 1.25 0 0 1-1.8-1.8l8-8",
  camera: "M4 7h3l2-3h6l2 3h3a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z M15.5 13a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0z",
  photo: "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z M3 17l5-5 4 4 3-3 6 6 M16 8h.01",
  mic: "M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3 M9 22h6",
  stop: "M7 7h10v10H7z",
  send: "M12 19V5m-6 6 6-6 6 6",
};
export function Icon({name}: {name: keyof typeof paths}) {
  return <svg className="ui-icon" aria-hidden="true" focusable="false" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]}/></svg>;
}
