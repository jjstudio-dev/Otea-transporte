// Página de acceso: POST /v1/auth/login deja una cookie HttpOnly y SameSite=Strict.
import { api } from "./api.js";

const params = new URLSearchParams(location.search);
const next = params.get("next");
// Solo rutas propias: nunca redirigir a otro origen
const target = next && next.startsWith("/") && !next.startsWith("//") ? next : "index.html";
const msg = document.getElementById("loginMsg");
const pass = document.getElementById("password");
const repeat = document.getElementById("repeat");
let setup = false;      // primera vez: se crea la contraseña en vez de entrar

async function init() {
  if (params.has("logout")) await api("/auth/logout", { method: "POST" }).catch(() => {});
  const st = (await api("/auth/status")).data;
  if (st.authenticated) { location.replace(target); return; }
  if (!st.owner_configured) {
    if (!st.setup_open) {
      msg.textContent = "Aún no hay contraseña y el plazo para crearla ha terminado. Reinicia Otea y vuelve a cargar esta página.";
      return;
    }
    setup = true;
    document.querySelector('label[for="password"]').textContent = "Crea la contraseña de Otea";
    document.getElementById("repeatBox").hidden = false;
    document.getElementById("submit").textContent = "Crear y entrar";
    pass.autocomplete = "new-password";
    pass.minLength = repeat.minLength = 10;
    repeat.required = true;
    msg.textContent = "Es la primera vez que entras. Usa al menos 10 caracteres.";
  }
}

document.getElementById("loginForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (setup && pass.value !== repeat.value) { msg.textContent = "Las contraseñas no coinciden."; return; }
  msg.textContent = "Comprobando…";
  try {
    await api(setup ? "/auth/setup" : "/auth/login", { method: "POST", body: JSON.stringify({ password: pass.value }) });
    location.replace(target);
  } catch (e) {
    msg.textContent = e.message;
  }
});

init();
