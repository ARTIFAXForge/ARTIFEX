import { useUserAvatar } from '../../features/settings/userAvatarPreference'

export function UserAvatarIcon({
  userId,
  serverAvatarUrl,
}: {
  userId: string
  serverAvatarUrl: string | null
}) {
  const avatarUrl = useUserAvatar(userId, serverAvatarUrl)

  if (avatarUrl) {
    return <img src={avatarUrl} alt="" aria-hidden="true" />
  }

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
      <circle cx="12" cy="8" r="3.5" />
      <path d="M5.5 20c.5-4.2 2.7-6.5 6.5-6.5s6 2.3 6.5 6.5" />
    </svg>
  )
}
