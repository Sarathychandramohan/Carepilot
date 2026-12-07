export function BrandLogo({
  size = 'md',
  subtitle = 'Clinical HITL Workspace',
}: {
  size?: 'sm' | 'md' | 'lg';
  subtitle?: string | null;
}) {
  const iconDims = size === 'lg' ? 'w-12 h-12' : size === 'sm' ? 'w-8 h-8' : 'w-9 h-9';
  const titleClass = size === 'lg' ? 'text-2xl' : size === 'sm' ? 'text-base' : 'text-lg';

  return (
    <div className="flex items-center space-x-3 select-none">
      <svg
        viewBox="0 0 64 64"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        className={`${iconDims} shrink-0 drop-shadow-sm`}
        aria-hidden="true"
      >
        <defs>
          <linearGradient id="cpBrandGrad" x1="6" y1="6" x2="58" y2="58" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#1A56DB" />
            <stop offset="100%" stopColor="#0694A2" />
          </linearGradient>
        </defs>
        <rect x="4" y="4" width="56" height="56" rx="16" fill="url(#cpBrandGrad)" />
        <path
          d="M14 34H22L27 21L34 44L39 30L43 34H50"
          stroke="#FFFFFF"
          strokeWidth="4"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="48" cy="18" r="4" fill="#A7F3D0" />
      </svg>
      <div className="leading-tight">
        <div className={`${titleClass} font-extrabold tracking-tight text-text-navy flex items-center`}>
          CarePilot<span className="text-secondary ml-1">AI</span>
        </div>
        {subtitle && (
          <div className="text-[10px] font-semibold uppercase tracking-wider text-text-muted">
            {subtitle}
          </div>
        )}
      </div>
    </div>
  );
}
