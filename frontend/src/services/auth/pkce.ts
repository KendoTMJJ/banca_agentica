/** PKCE (RFC 7636) con la Web Crypto API del navegador: sin librerías. */

const base64url = (bytes: Uint8Array): string =>
  btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

/** Texto aleatorio seguro (para el code_verifier, el state y el id del dispositivo). */
export const aleatorio = (bytes = 32): string => base64url(crypto.getRandomValues(new Uint8Array(bytes)));

/** code_challenge = BASE64URL(SHA-256(code_verifier)), método S256 (el único que acepta Belo). */
export const desafio = async (verificador: string): Promise<string> => {
  const resumen = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verificador));
  return base64url(new Uint8Array(resumen));
};
