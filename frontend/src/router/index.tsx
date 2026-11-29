import { createBrowserRouter } from "react-router-dom";
import RequiereSesion from "../components/sesion/RequiereSesion";
import RootLayout from "../layouts/RootLayout";
import BienvenidaPage from "../pages/bienvenida/BienvenidaPage";
import ActividadPage from "../pages/actividad/ActividadPage";
import AprobacionesPage from "../pages/aprobaciones/AprobacionesPage";
import DemoPage from "../pages/demo/DemoPage";
import FacturasPage from "../pages/facturas/FacturasPage";
import MandatoPage from "../pages/mandato/MandatoPage";
import ErrorPage from "../pages/public/ErrorPage";
import NotFoundPage from "../pages/public/NotFoundPage";
import ResumenPage from "../pages/resumen/ResumenPage";
import CallbackPage from "../pages/sesion/CallbackPage";
import IngresarPage from "../pages/sesion/IngresarPage";

export const router = createBrowserRouter([
  // ── Sesión (públicas): el login lo hace la persona en Belo y vuelve a /auth/callback
  { path: "/ingresar", element: <IngresarPage />, errorElement: <ErrorPage /> },
  { path: "/auth/callback", element: <CallbackPage />, errorElement: <ErrorPage /> },
  // ── Onboarding de primera vez: barra propia, sin el menú
  {
    path: "/bienvenida/:paso?",
    element: <RequiereSesion><BienvenidaPage /></RequiereSesion>,
    errorElement: <ErrorPage />,
  },
  // ── App de la persona (con login cuando el backend lo pide)
  {
    path: "/",
    element: <RequiereSesion><RootLayout /></RequiereSesion>,
    errorElement: <ErrorPage />,
    children: [
      { index: true, element: <ResumenPage /> },
      { path: "aprobaciones", element: <AprobacionesPage /> },
      { path: "actividad", element: <ActividadPage /> },
      { path: "facturas", element: <FacturasPage /> },
      { path: "mandato", element: <MandatoPage /> },
      // ── Demo (disparadores de lo que haría una persona)
      { path: "demo", element: <DemoPage /> },
      // ── 404
      { path: "*", element: <NotFoundPage /> },
    ],
  },
]);
