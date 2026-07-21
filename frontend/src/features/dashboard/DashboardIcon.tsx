export type DashboardIconName =
  | 'jobs'
  | 'skills'
  | 'quality'
  | 'alert'
  | 'pending'
  | 'running'
  | 'succeeded'
  | 'failed'
  | 'cancelled'
  | 'imports'

type DashboardIconProps = {
  name: DashboardIconName
  className?: string
}

export function DashboardIcon({
  name,
  className,
}: DashboardIconProps) {
  return (
    <svg
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {name === 'jobs' && (
        <>
          <path d="M8.5 7V5.8c0-1 .8-1.8 1.8-1.8h3.4c1 0 1.8.8 1.8 1.8V7" />
          <rect x="3.5" y="7" width="17" height="12.5" rx="1.5" />
          <path d="M3.5 11.5c2.6 1.2 5.4 1.8 8.5 1.8s5.9-.6 8.5-1.8M10.5 12.8v1.5h3v-1.5" />
        </>
      )}
      {name === 'skills' && (
        <>
          <circle cx="12" cy="5" r="2.2" />
          <circle cx="6" cy="17.5" r="2.2" />
          <circle cx="18" cy="17.5" r="2.2" />
          <path d="m10.8 6.9-3.6 8.5M13.2 6.9l3.6 8.5M8.2 17.5h7.6" />
        </>
      )}
      {name === 'quality' && (
        <>
          <path d="M12 3.5 19 6v5.2c0 4.1-2.7 7.7-7 9.3-4.3-1.6-7-5.2-7-9.3V6l7-2.5Z" />
          <path d="m8.5 12 2.2 2.2 4.8-5" />
        </>
      )}
      {name === 'alert' && (
        <>
          <path d="M10.5 4.4 3.7 17a1.7 1.7 0 0 0 1.5 2.5h13.6a1.7 1.7 0 0 0 1.5-2.5L13.5 4.4a1.7 1.7 0 0 0-3 0Z" />
          <path d="M12 9v4.2M12 16.5h.01" />
        </>
      )}
      {name === 'pending' && (
        <>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M12 7.5V12l3.2 1.8" />
        </>
      )}
      {name === 'running' && (
        <>
          <path d="M4.5 13.5a7.7 7.7 0 0 1 1.8-6.7A7.8 7.8 0 0 1 12 4.5" />
          <path d="m9.5 2.8 2.7 1.7-1.7 2.7M19.5 10.5a7.7 7.7 0 0 1-1.8 6.7 7.8 7.8 0 0 1-5.7 2.3" />
          <path d="m14.5 21.2-2.7-1.7 1.7-2.7" />
        </>
      )}
      {name === 'succeeded' && (
        <>
          <circle cx="12" cy="12" r="8.5" />
          <path d="m8.2 12.1 2.5 2.5 5.2-5.4" />
        </>
      )}
      {name === 'failed' && (
        <>
          <circle cx="12" cy="12" r="8.5" />
          <path d="m9 9 6 6M15 9l-6 6" />
        </>
      )}
      {name === 'cancelled' && (
        <>
          <circle cx="12" cy="12" r="8.5" />
          <path d="M8.5 12h7" />
        </>
      )}
      {name === 'imports' && (
        <>
          <ellipse cx="12" cy="5.5" rx="7.5" ry="2.7" />
          <path d="M4.5 5.5v6c0 1.5 3.4 2.7 7.5 2.7s7.5-1.2 7.5-2.7v-6" />
          <path d="M4.5 11.5v6c0 1.5 3.4 2.7 7.5 2.7s7.5-1.2 7.5-2.7v-6" />
        </>
      )}
    </svg>
  )
}
