const STORAGE_KEY = "dcic-user";
const NAME_STORAGE_KEY = "dcic-user-name";
let currentUser = "usr_0001";
let currentUserName = "Perfil 0001";
let hasSelectedUser = false;

function isValidUser(value) {
  if (typeof value !== "string" || !/^usr_[0-9]{4}$/.test(value)) return false;
  const number = Number(value.slice(4));
  return number >= 1 && number <= 2000;
}

try {
  const saved = window.localStorage.getItem(STORAGE_KEY);
  if (isValidUser(saved)) {
    currentUser = saved;
    hasSelectedUser = true;
    const savedName = window.localStorage.getItem(NAME_STORAGE_KEY);
    if (typeof savedName === "string" && savedName.trim()) currentUserName = savedName.trim();
    else currentUserName = `Perfil ${saved.slice(4)}`;
  }
} catch {
}

export function getUser() {
  return currentUser;
}

export function getUserName() {
  return currentUserName;
}

export function hasSavedUser() {
  return hasSelectedUser;
}

export function createUserAvatar(userId, className = "profile-avatar") {
  const number = Number(userId.slice(4)) || 1;
  const backgrounds = ["#26344a", "#3c2d45", "#2d463e", "#4a382c", "#343b50", "#49343b"];
  const skins = ["#f0c7a2", "#d9a77f", "#bd825f", "#e7b993", "#a96f54", "#d5a28a"];
  const hairs = ["#342a28", "#3d3027", "#211e25", "#66503b", "#302c3a", "#523c32"];
  const clothes = ["#e0a16c", "#82a3c7", "#a98dbf", "#82b3a0", "#d27d79", "#b2a46e"];
  const paletteIndex = number % backgrounds.length;
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 160"><rect width="160" height="160" rx="24" fill="${backgrounds[paletteIndex]}"/><path d="M25 160c4-34 25-52 55-52s51 18 55 52" fill="${clothes[paletteIndex]}"/><path d="M45 75V58c0-25 14-39 35-39s35 14 35 39v17c0 25-15 42-35 42S45 100 45 75" fill="${skins[paletteIndex]}"/><path d="M43 69c-5-34 10-53 37-53 27 0 42 19 37 53l-8-16c-7-3-13-8-18-15-9 10-24 16-43 17z" fill="${hairs[paletteIndex]}"/><path d="M57 77h8m30 0h8" stroke="#382a28" stroke-width="4" stroke-linecap="round"/><path d="M70 97c6 5 14 5 20 0" fill="none" stroke="#9a514b" stroke-width="3" stroke-linecap="round"/></svg>`;
  const image = document.createElement("img");
  image.className = className;
  image.src = `data:image/svg+xml,${encodeURIComponent(svg)}`;
  image.alt = "";
  image.setAttribute("aria-hidden", "true");
  return image;
}

export function setUser(value, name) {
  if (!isValidUser(value)) return false;
  const normalizedName = typeof name === "string" && name.trim()
    ? name.trim().slice(0, 80)
    : `Perfil ${value.slice(4)}`;
  currentUser = value;
  currentUserName = normalizedName;
  hasSelectedUser = true;
  try {
    window.localStorage.setItem(STORAGE_KEY, value);
    window.localStorage.setItem(NAME_STORAGE_KEY, normalizedName);
  } catch {
  }
  document.dispatchEvent(new CustomEvent("userchange", {
    detail: { user: value, name: currentUserName },
  }));
  return true;
}
