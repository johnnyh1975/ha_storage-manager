// A picture for a device. Home Assistant has none, so it comes from what the device is called, where it is from and what it does.

const ROUTER = "mdi:router-wireless";
const PLUG = "mdi:power-plug";

// what an entity cannot tell: words for the device in the panel's languages, also in the icon somebody gave it
/** @type {[RegExp, string][]} */
const NAMED = [
  [/wasch.?maschine|washing.?machine|\bwasher\b|lave.?linge|lavatrice|lavadora|wasmachine|pralka|máquina de lavar roupa/, "mdi:washing-machine"],
  [/trockner|tumble.?dryer|\bdryer\b|sèche.?linge|asciugatrice|secadora|wasdroger|suszarka|máquina de secar/, "mdi:tumble-dryer"],
  [/geschirrspüler|spülmaschine|dish.?washer|lave.?vaisselle|lavastoviglie|lavavajillas|vaatwasser|zmywarka|máquina de lavar loiça/, "mdi:dishwasher"],
  [/kühlschrank|gefrierschrank|fridge|freezer|réfrigérateur|congélateur|frigorifero|congelatore|frigorífico|congelador|koelkast|vriezer|lodówka|zamrażarka/, "mdi:fridge"],
  [/wärmepumpe|heat.?pump|pompe à chaleur|pompa di calore|bomba de calor|warmtepomp|pompa ciepła/, "mdi:heat-pump"],
  [/wallbox|ladestation|ev.?charger|ev.?station/, "mdi:ev-station"],
  [/wechselrichter|inverter|onduleur|inversor|omvormer|falownik|solar.?panel/, "mdi:solar-power"],
  [/\brouter\b|fritz.?box|access.?point/, ROUTER],
  [/drucker|\bprinter\b|imprimante|stampante|impresora|drukarka|impressora/, "mdi:printer"],
  [/fernseher|television|téléviseur|televisor|telewizor|\btv\b/, "mdi:television"],
  [/\bnas\b|synology|\bserver\b/, "mdi:nas"],
];

const PLATFORM = {
  mobile_app: "mdi:cellphone", ipp: "mdi:printer", hassio: "mdi:puzzle", backup: "mdi:backup-restore", storage_manager: "mdi:harddisk",
  systemmonitor: "mdi:server", fritz: ROUTER, unifi: ROUTER, asuswrt: ROUTER, netgear: ROUTER, upnp: ROUTER,
};

// from here on by entity: what says the most about a device comes first. "domain" or "domain.device_class"
const DOES = {
  climate: "mdi:thermostat", water_heater: "mdi:water-boiler", vacuum: "mdi:robot-vacuum", lawn_mower: "mdi:robot-mower", lock: "mdi:lock",
  alarm_control_panel: "mdi:shield", camera: "mdi:video", media_player: "mdi:speaker", humidifier: "mdi:air-humidifier", fan: "mdi:fan",
  "cover.garage": "mdi:garage", "cover.gate": "mdi:gate", "cover.curtain": "mdi:curtains", cover: "mdi:window-shutter", valve: "mdi:pipe-valve",
  light: "mdi:lightbulb", siren: "mdi:bullhorn", weather: "mdi:weather-partly-cloudy",
  "binary_sensor.smoke": "mdi:smoke-detector-variant", "binary_sensor.carbon_monoxide": "mdi:smoke-detector", "binary_sensor.garage_door": "mdi:garage",
  "binary_sensor.window": "mdi:window-closed", "binary_sensor.door": "mdi:door-closed", "binary_sensor.opening": "mdi:door-closed",
  "binary_sensor.motion": "mdi:motion-sensor", "binary_sensor.occupancy": "mdi:motion-sensor", "binary_sensor.moisture": "mdi:water-alert",
  "switch.outlet": PLUG, switch: "mdi:toggle-switch-variant",
  "sensor.gas": "mdi:meter-gas", "sensor.water": "mdi:water", "sensor.energy": "mdi:lightning-bolt", "sensor.power": "mdi:lightning-bolt",
  "sensor.carbon_dioxide": "mdi:molecule-co2", "sensor.pm25": "mdi:air-filter", "sensor.aqi": "mdi:air-filter", "sensor.wind_speed": "mdi:weather-windy",
  "sensor.precipitation": "mdi:weather-rainy", "sensor.temperature": "mdi:thermometer", "sensor.humidity": "mdi:water-percent",
  "sensor.moisture": "mdi:sprout-outline", "sensor.illuminance": "mdi:brightness-5", device_tracker: "mdi:map-marker", person: "mdi:account",
  automation: "mdi:robot", script: "mdi:script-text", scene: "mdi:palette", sun: "mdi:white-balance-sunny", zone: "mdi:map-marker-radius",
  calendar: "mdi:calendar", todo: "mdi:clipboard-list", timer: "mdi:timer-outline", update: "mdi:package-up",
  input_boolean: "mdi:toggle-switch-variant", input_number: "mdi:ray-vertex", input_select: "mdi:format-list-bulleted", event: "mdi:gesture-tap",
  button: "mdi:gesture-tap-button", number: "mdi:ray-vertex", select: "mdi:format-list-bulleted", binary_sensor: "mdi:radiobox-blank", sensor: "mdi:gauge",
};
const ORDER = Object.keys(DOES);
const last = ORDER.length;

/** `ids`: its entities; `name`: the device's own, none for entities without a device. */
export function deviceIcon(hass, ids, name) {
  if (name) {
    const given = ids.map((id) => hass?.states?.[id]?.attributes?.icon).filter(Boolean);
    const words = [name, ...given.map((icon) => icon.slice(icon.indexOf(":") + 1))].map((w) => w.toLowerCase());
    const named = NAMED.find(([re]) => words.some((w) => re.test(w)));
    if (named) return named[1];
    const from = ids.map((id) => PLATFORM[hass?.entities?.[id]?.platform]).find(Boolean);
    if (from) return from;
  }
  const does = ids.flatMap((id) => {
    const domain = id.split(".")[0];
    return name ? [`${domain}.${hass?.states?.[id]?.attributes?.device_class}`, domain] : [domain];
  });
  // a switch that measures what goes through it
  if (does.includes("switch") && does.some((d) => d === "sensor.power" || d === "sensor.energy") && !does.some((d) => ORDER.indexOf(d) >= 0 && ORDER.indexOf(d) < ORDER.indexOf("switch.outlet"))) return PLUG;
  const rank = (d) => (ORDER.includes(d) ? ORDER.indexOf(d) : last);
  const best = does.reduce((a, b) => (rank(b) < rank(a) ? b : a), "");
  return DOES[best] || "mdi:devices";
}
