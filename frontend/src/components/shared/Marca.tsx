/** Logo de las maquetas: círculo verde con una sonrisa blanca (26×26). */
const Marca = ({ tamano = 26 }: { tamano?: number }) => (
  <svg width={tamano} height={tamano} viewBox='0 0 26 26' fill='none' aria-hidden='true' className='marca'>
    <circle cx='13' cy='13' r='12' stroke='var(--hecho)' strokeWidth='2' />
    <path d='M8 14c1.4 2.2 3 3.2 5 3.2s3.6-1 5-3.2' stroke='var(--text)' strokeWidth='2.4' strokeLinecap='round' />
  </svg>
);

export default Marca;
