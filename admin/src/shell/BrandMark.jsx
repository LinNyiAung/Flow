/** The Toe Pwar mark (a sprout over three coins), as in the design's sidebar and sign-in. */
export const BrandMark = ({ size = 36, className }) => (
  <svg role="img" aria-label="Toe Pwar" width={size} height={size} viewBox="0 0 36 36" className={className} style={{ flexShrink: 0 }}>
    <rect width="36" height="36" rx="10" fill="#0B6B54" />
    <path d="M18 19.5V11.6" stroke="#B9E9D8" strokeWidth="1.6" strokeLinecap="round" />
    <path d="M11 10.5c4.4 0 6.9 2.1 6.9 4.9-4.1 0-6.4-1.9-6.9-4.9z" fill="#B9E9D8" />
    <path d="M25 7.2c.3 4.6-2.4 6.9-7 6.9.5-4 3-6.5 7-6.9z" fill="#80D9BF" />
    <rect x="12.2" y="19.1" width="11.6" height="3" rx="1.5" fill="#F6DF9E" />
    <rect x="11" y="22.6" width="14" height="3" rx="1.5" fill="#F6DF9E" />
    <rect x="9.7" y="26.1" width="16.6" height="3" rx="1.5" fill="#F6DF9E" />
  </svg>
);
