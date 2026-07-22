export type NavigationIconName =
  | 'all'
  | 'dashboard'
  | 'database'
  | 'dictionary'
  | 'imports'
  | 'review'
  | 'quality'
  | 'insights'
  | 'graph'
  | 'matching'
  | 'evaluation'
  | 'history'
  | 'more'
  | 'eye'
  | 'eye-off'
  | 'trash'

type NavigationIconProps = {
  name: NavigationIconName
}

export function NavigationIcon({ name }: NavigationIconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {name === 'all' && (
        <>
          <rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1" />
          <rect x="14" y="3.5" width="6.5" height="6.5" rx="1" />
          <rect x="3.5" y="14" width="6.5" height="6.5" rx="1" />
          <rect x="14" y="14" width="6.5" height="6.5" rx="1" />
        </>
      )}
      {name === 'dashboard' && (
        <>
          <path d="M4 13a8 8 0 0 1 16 0" />
          <path d="m12 13 4.2-4.2" />
          <path d="M5 17.5h14" />
        </>
      )}
      {name === 'database' && (
        <>
          <ellipse cx="12" cy="5" rx="7" ry="3" />
          <path d="M5 5v6c0 1.7 3.1 3 7 3s7-1.3 7-3V5" />
          <path d="M5 11v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6" />
        </>
      )}
      {name === 'dictionary' && (
        <>
          <path d="M5 4.5h5.5A2.5 2.5 0 0 1 13 7v12H7.5A2.5 2.5 0 0 1 5 16.5v-12Z" />
          <path d="M19 4.5h-3.5A2.5 2.5 0 0 0 13 7v12h3.5a2.5 2.5 0 0 1 2.5-2.5v-12ZM8 9h2M8 12h2M16 9h1" />
        </>
      )}
      {name === 'imports' && (
        <>
          <rect x="5" y="3" width="14" height="18" rx="2" />
          <path d="M9 8h6M9 12h6M9 16h4" />
        </>
      )}
      {name === 'quality' && (
        <>
          <path d="M12 3.5 19 6v5.2c0 4.1-2.7 7.7-7 9.3-4.3-1.6-7-5.2-7-9.3V6l7-2.5Z" />
          <path d="m8.5 12 2.2 2.2 4.8-5" />
        </>
      )}
      {name === 'insights' && (
        <>
          <path d="M4 19.5h16M5.5 16l4-4 3 2.5 5.5-7" />
          <path d="M15 7.5h3v3" />
        </>
      )}
      {name === 'graph' && (
        <>
          <circle cx="12" cy="5" r="2" />
          <circle cx="6" cy="18" r="2" />
          <circle cx="18" cy="18" r="2" />
          <path d="m11 6.8-4 9.4M13 6.8l4 9.4M8 18h8" />
        </>
      )}
      {name === 'matching' && (
        <>
          <circle cx="8" cy="8" r="3" />
          <circle cx="17" cy="9" r="2.5" />
          <path d="M3.5 19c.5-3.5 2.2-5.5 4.5-5.5s4 2 4.5 5.5M14 14.5c1-.8 2-1.2 3-1.2 2 0 3.4 1.7 3.7 4.7" />
        </>
      )}
      {name === 'evaluation' && (
        <>
          <rect x="5" y="4" width="14" height="17" rx="2" />
          <path d="M9 4.5V3h6v1.5M8.5 10h7M8.5 14h4" />
          <path d="m14 17 1.5 1.5 3-3" />
        </>
      )}
      {name === 'history' && (
        <>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M12 7.5V12l3 2M4.5 5v4h4" />
        </>
      )}
      {name === 'review' && (
        <>
          <rect x="5" y="3" width="14" height="18" rx="2" />
          <path d="M9 3.5V2h6v1.5M8.5 9h7M8.5 14h4" />
          <path d="m14 16.5 1.7 1.7 3.3-3.5" />
        </>
      )}
      {name === 'more' && (
        <>
          <circle cx="5" cy="12" r="1" fill="currentColor" stroke="none" />
          <circle cx="12" cy="12" r="1" fill="currentColor" stroke="none" />
          <circle cx="19" cy="12" r="1" fill="currentColor" stroke="none" />
        </>
      )}
      {name === 'eye' && (
        <>
          <path d="M3.5 12s3-5 8.5-5 8.5 5 8.5 5-3 5-8.5 5-8.5-5-8.5-5Z" />
          <circle cx="12" cy="12" r="2.2" />
        </>
      )}
      {name === 'eye-off' && (
        <>
          <path d="M4 4 20 20" />
          <path d="M9.8 7.3A8.7 8.7 0 0 1 12 7c5.5 0 8.5 5 8.5 5a14 14 0 0 1-2.2 2.7M14.4 16.7c-.8.2-1.6.3-2.4.3-5.5 0-8.5-5-8.5-5a14 14 0 0 1 2.2-2.7" />
          <path d="M10.5 10.5a2.2 2.2 0 0 0 3 3" />
        </>
      )}
      {name === 'trash' && (
        <>
          <path d="M4.5 7h15M9 7V4.5h6V7M7 7l.8 13h8.4L17 7" />
          <path d="M10 10.5v6M14 10.5v6" />
        </>
      )}
    </svg>
  )
}
