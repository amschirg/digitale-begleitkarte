// Adressen der drei Versionen.
//  lokal  = Start mit Docker Desktop auf diesem Rechner (docker compose up -d --build)
//  online = Adressen der Online-Demo (nach dem Veröffentlichen hier eintragen, siehe docs/ONLINE-DEMO.md).
//           Leer lassen, wenn eine Version nicht online ist – sie erscheint dann als „nur lokal“.
window.BK_CONFIG = {
  lokal: {
    plattform: "http://localhost:8140",
    datenbanken: "http://localhost:8160",
    simulator: "http://localhost:8170",
  },
  online: {
    plattform: "https://begleitkarte-1-plattform.onrender.com",
    datenbanken: "",
    simulator: "https://begleitkarte-3-kreislauf-simulator.onrender.com",
  },
};
