/** The Toe Pwar app icon (public/favicon.svg, the browser tab's icon too), with rounded corners at every size. */
export const BrandMark = ({ size = 36, className }) => (
  <img src="/favicon.svg" alt="Toe Pwar" width={size} height={size} className={className}
    style={{ flexShrink: 0, borderRadius: size * 0.24 }} />
);
