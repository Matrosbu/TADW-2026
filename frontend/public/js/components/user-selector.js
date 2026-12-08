import { el } from "../dom.js";
import { createUserAvatar, getUser, getUserName } from "../user.js";

export function createUserSelector() {
  const wrapper = el("div", "user-selector");
  const link = el("a", "active-profile");
  link.href = "/users";
  link.dataset.link = "";
  link.append(createUserAvatar(getUser(), "active-profile-avatar"));

  const identity = el("span", "active-profile-identity");
  const name = el("strong", "active-profile-name", getUserName());
  const action = el("span", "active-profile-action", "Cambiar usuario");
  identity.append(name, action);
  link.append(identity);
  link.setAttribute("aria-label", `Cambiar usuario. Perfil actual: ${getUserName()}`);
  wrapper.append(link);

  document.addEventListener("userchange", (event) => {
    const user = event.detail?.user || getUser();
    const userName = event.detail?.name || getUserName();
    link.replaceChildren(createUserAvatar(user, "active-profile-avatar"));
    name.textContent = userName;
    link.append(identity);
    link.setAttribute("aria-label", `Cambiar usuario. Perfil actual: ${userName}`);
  });

  return wrapper;
}
