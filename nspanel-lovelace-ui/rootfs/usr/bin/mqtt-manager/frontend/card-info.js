"use strict";
// What each card type is for and which options it needs (read from ha_cards.py).
// field kinds: entity (picker), text, select (options), modes (checkbox group), font.
(root => {
  const NAV = [{key: "key", label: "Navigation key", kind: "text"}];
  const LIST = {entityList: true};
  const info = {
    cardEntities: {label: "Entities", summary: "A list of up to six things: lights, switches, fans, blinds and sensors. Toggle them or read their values.", fields: NAV, ...LIST},
    cardGrid: {label: "Grid", summary: "Big icon buttons, six at a time. Best for quick on and off.",
      fields: [...NAV, {key: "font", label: "Button size (all buttons)", kind: "font", options: ["small", "medium-icon", "medium", "large"]}], ...LIST},
    cardThermo: {label: "Thermostat", summary: "Current and target temperature with up and down buttons and heating modes.",
      fields: [{key: "entity", label: "Thermostat", kind: "entity"},
        {key: "supported_modes", label: "Modes to show", kind: "modes", options: ["off", "heat", "cool", "auto", "heat_cool", "dry", "fan_only"]}, ...NAV]},
    cardMedia: {label: "Media", summary: "Now playing, with play and pause, skip, volume and power.",
      fields: [{key: "entity", label: "Media player", kind: "entity"}, ...NAV], entityList: true, listLabel: "Extra buttons"},
    cardAlarm: {label: "Alarm", summary: "Arm and disarm your alarm panel from a keypad.",
      fields: [{key: "entity", label: "Alarm panel", kind: "entity"},
        {key: "supported_modes", label: "Arm modes to show", kind: "modes", options: ["arm_home", "arm_away", "arm_night", "arm_vacation", "arm_custom_bypass"]}, ...NAV]},
    cardUnlock: {label: "Unlock", summary: "Enter a PIN on a keypad to unlock a lock.",
      fields: [{key: "destination", label: "Open this card after unlocking", kind: "cardlink"},
        {key: "pin", label: "PIN", kind: "text"}, ...NAV]},
    cardPower: {label: "Power", summary: "Energy flow between the grid, solar, your home and a battery.",
      fields: NAV, ...LIST},
    cardData: {label: "Data (custom firmware)", summary: "Read-only data page for panels with model custom (their own firmware, such as nightstand-screen): stat tiles, status lists, trends, gauges and problems, in one of five layouts.",
      fields: [{key: "layout", label: "Layout", kind: "select", options: ["full", "top-bottom", "columns", "columns-60", "grid"]}, ...NAV]},
    cardDoorbell: {label: "Doorbell (custom firmware)", summary: "Shows the doorbell camera full screen when the doorbell rings, then goes back after the timeout or a tap. Never in the page carousel. Only screens whose firmware can show it (nightstand-screen) get it. Pop up: always, never, or quietHours (not between the quiet start and end, e.g. 22:00 to 07:00, when the screen is left exactly as it is).",
      fields: [{key: "doorbell", label: "Doorbell (rings the page)", kind: "entity", domains: ["event", "binary_sensor"]},
        {key: "camera", label: "Camera", kind: "entity", domains: ["camera"]},
        {key: "timeout", label: "Close after (seconds, 0 = only a tap)", kind: "number", placeholder: "30"},
        {key: "popup", label: "Pop up", kind: "select", options: ["always", "quietHours", "never"]},
        {key: "quietStart", label: "Quiet hours start (HH:MM, with quietHours)", kind: "text"},
        {key: "quietEnd", label: "Quiet hours end (HH:MM, with quietHours)", kind: "text"},
        {key: "doorbellTest", label: "Ring now (test)", kind: "doorbellTest"}]},
    cardQR: {label: "QR code", summary: "Shows a QR code, for example your guest Wi-Fi.",
      fields: [{key: "qrCode", label: "QR code text or link", kind: "text"}, ...NAV], entityList: true, listLabel: "Lines under the code"},
  };
  if (typeof module !== "undefined" && module.exports) module.exports = info; else root.CARD_INFO = info;
})(typeof window !== "undefined" ? window : globalThis);
