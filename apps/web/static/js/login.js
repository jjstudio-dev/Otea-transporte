// Página de acceso: POST /v1/auth/login deja una cookie HttpOnly y SameSite=Strict.
import { api } from "./api.js";

const params = new URLSearchParams(location.search);
const next = params.get("next");
// Solo rutas propias: nunca redirigir a otro origen
const target = next && next.startsWith("/") && !next.startsWith("//") ? next : "index.html";
const msg = document.getElementById("loginMsg");

async function init() {
  if (params.has("logout")) await api("/auth/logout", { method: "POST" }).catch(() => {});
  const st = (await api("/auth/status")).data;
  if (st.authenticated) { location.replace(target); return; }
  if (!st.owner_configured) {
    msg.textContent = "Aún no hay contraseña. En el servidor ejecuta: dash-tiempo user set-password";
  }
}

document.getElementById("loginForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  msg.textContent = "Comprobando…";
  try {
    await api("/auth/login", { method: "POST", body: JSON.stringify({ password: document.getElementById("password").value }) });
    location.replace(target);
  } catch (e) {
    msg.textContent = e.message;
  }
});

init();
