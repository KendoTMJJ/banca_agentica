import { Outlet } from "react-router-dom";
import Cosmos from "../components/cosmos/Cosmos";
import Navbar from "../components/shared/Navbar";

const RootLayout = () => (
  <div className='root-layout'>
    <Cosmos />
    <a className='saltar' href='#contenido'>Saltar al contenido</a>
    <Navbar />
    <main id='contenido' className='root-layout__main'>
      <Outlet />
    </main>
  </div>
);

export default RootLayout;
