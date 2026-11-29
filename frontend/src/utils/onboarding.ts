/**
 * Marca local de "ya configuré mi mandato".
 * TODO (backend): no existe un indicador de que la persona ya configuró su mandato (GET /reglas
 * siempre devuelve valores por defecto). Mientras tanto se guarda en este navegador. Si el
 * almacenamiento no está disponible (modo privado, bloqueado), se asume que no lo completó.
 */
const CLAVE = "banca-agentica.onboarding-completo";

export function onboardingCompleto(): boolean {
  try {
    return window.localStorage.getItem(CLAVE) === "1";
  } catch {
    return false;
  }
}

export function marcarOnboardingCompleto(): void {
  try {
    window.localStorage.setItem(CLAVE, "1");
  } catch {
    // Sin almacenamiento: el Resumen volverá a ofrecer la bienvenida; no rompe nada.
  }
}
