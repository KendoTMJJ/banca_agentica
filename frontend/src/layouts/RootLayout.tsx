import { Outlet } from "react-router-dom";
import Navbar from "../components/shared/Navbar";

const RootLayout = () => (
  <div className='root-layout'>
    <a className='saltar' href='#contenido'>Saltar al contenido</a>
    <Navbar />
    <main id='contenido' className='root-layout__main'>
      <Outlet />
    </main>
  </div>
);

export default RootLayout;
