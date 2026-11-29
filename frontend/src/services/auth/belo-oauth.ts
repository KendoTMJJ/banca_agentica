/**
 * Login con Belo desde el navegador: OAuth 2.1 + PKCE, cliente público (sin secreto).
 *
 * 1. Registro dinámico del cliente en Belo con ESTE origen como callback (una vez por origen).
 * 2. Redirección a la pantalla de autorización de Belo (la persona inicia sesión y acepta).
 * 3. Vuelta a /auth/callback: se cambia el código por los tokens de Belo.
 *
 * Los tokens de Belo no se guardan en el navegador: van una sola vez al backend (POST /sesion), que
 * guarda la delegación y devuelve los tokens propios de la app.
 *
 * Las direcciones de Belo salen de GET /salud (belo_auth_url, belo_recurso): un solo lugar.
 */
import { aleatorio, desafio } from "./pkce";

/** Lo que el agente necesita en Belo: leer la cuenta y mover dinero (siempre con confirmación en Belo). */
const ALCANCES = import.meta.env.VITE_BELO_SCOPES
  || "account:read contacts:read deposits:read pix:read pix:write swaps:execute transactions:read transfers:initiate transfers:read vaults:read";

const CLAVE_PENDIENTE = "belo_login_pendiente";      // sessionStorage: solo esta pestaña y este login
const PREFIJO_CLIENTE = "belo_cliente:";            // localStorage: el client_id registrado por origen

export interface DatosBelo { authUrl: string; recurso: string }

export interface TokensBelo {
  access_token: string;
  refresh_token: string;
  expires_in?: number;
}

interface LoginPendiente {
  verificador: string;
  estado: string;
  clientId: string;
  redirectUri: string;
  volver: string;
  belo: DatosBelo;
}

export const urlDeCallback = (): string => `${window.location.origin}/auth/callback`;

/** El client_id de este origen; si no existe, se registra en Belo (registro dinámico, RFC 7591). */
const clienteRegistrado = async (belo: DatosBelo, redirectUri: string): Promise<string> => {
  const clave = `${PREFIJO_CLIENTE}${belo.authUrl}|${redirectUri}`;
  const guardado = localStorage.getItem(clave);
  if (guardado) return guardado;
  const respuesta = await fetch(`${belo.authUrl}/oauth/register`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      client_name: "Banca agéntica",
      redirect_uris: [redirectUri],
      grant_types: ["authorization_code", "refresh_token"],
      response_types: ["code"],
      token_endpoint_auth_method: "none",
      scope: ALCANCES,
    }),
  });
  if (!respuesta.ok) throw new Error("Belo no aceptó el registro de la app. Inténtalo de nuevo.");
  const { client_id: clientId } = await respuesta.json() as { client_id?: string };
  if (!clientId) throw new Error("Belo no devolvió un identificador para la app.");
  localStorage.setItem(clave, clientId);
  return clientId;
};

/** Lleva a la persona a iniciar sesión en Belo. `volver`: a dónde regresar al terminar. */
export const iniciarLogin = async (belo: DatosBelo, volver = "/"): Promise<void> => {
  const redirectUri = urlDeCallback();
  const clientId = await clienteRegistrado(belo, redirectUri);
  const verificador = aleatorio(48);
  const estado = aleatorio(16);
  const pendiente: LoginPendiente = { verificador, estado, clientId, redirectUri, volver, belo };
  sessionStorage.setItem(CLAVE_PENDIENTE, JSON.stringify(pendiente));
  const parametros = new URLSearchParams({
    response_type: "code",
    client_id: clientId,
    redirect_uri: redirectUri,
    scope: ALCANCES,
    state: estado,
    code_challenge: await desafio(verificador),
    code_challenge_method: "S256",
    resource: belo.recurso,
  });
  window.location.assign(`${belo.authUrl}/oauth/authorize?${parametros}`);
};

export interface LoginTerminado { tokens: TokensBelo; clientId: string; volver: string }

/** En /auth/callback: valida el state y cambia el código por los tokens de Belo. */
export const completarLogin = async (parametros: URLSearchParams): Promise<LoginTerminado> => {
  const crudo = sessionStorage.getItem(CLAVE_PENDIENTE);
  sessionStorage.removeItem(CLAVE_PENDIENTE);            // un login, un intento
  if (parametros.get("error")) {
    throw new Error(parametros.get("error") === "access_denied"
      ? "Cancelaste el inicio de sesión en Belo."
      : "Belo no pudo completar el inicio de sesión.");
  }
  if (!crudo) throw new Error("Este inicio de sesión ya se usó o venció. Vuelve a intentarlo.");
  const pendiente = JSON.parse(crudo) as LoginPendiente;
  const codigo = parametros.get("code");
  if (!codigo || parametros.get("state") !== pendiente.estado) {
    throw new Error("La respuesta de Belo no corresponde a este inicio de sesión.");
  }
  const respuesta = await fetch(`${pendiente.belo.authUrl}/oauth/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      code: codigo,
      redirect_uri: pendiente.redirectUri,
      client_id: pendiente.clientId,
      code_verifier: pendiente.verificador,
      resource: pendiente.belo.recurso,
    }),
  });
  if (!respuesta.ok) throw new Error("Belo no confirmó el inicio de sesión. Vuelve a intentarlo.");
  const tokens = await respuesta.json() as TokensBelo;
  if (!tokens.access_token || !tokens.refresh_token) {
    throw new Error("Belo no entregó el acceso que necesita el agente para actuar por ti.");
  }
  return { tokens, clientId: pendiente.clientId, volver: pendiente.volver };
};
