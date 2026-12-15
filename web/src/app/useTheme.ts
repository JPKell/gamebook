import { useTheme } from '@jpkell/ui'
import { useEffect, useState } from 'react'

const DARK_QUERY = '(prefers-color-scheme: dark)'

/** Keeps the `.dark` class on <html> synced with @jpkell/ui's ThemeProvider mode. */
export function useApplyTheme(): void {
  const { mode } = useTheme()

  useEffect(() => {
    const media = window.matchMedia?.(DARK_QUERY)
    const apply = () => {
      const dark = mode === 'dark' || (mode === 'system' && (media?.matches ?? false))
      document.documentElement.classList.toggle('dark', dark)
    }
    apply()
    if (mode !== 'system' || !media) return
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [mode])
}

/** The effective light/dark mode (follows the OS when set to "system"). */
export function useResolvedTheme(): 'light' | 'dark' {
  const { mode } = useTheme()
  const [systemDark, setSystemDark] = useState(
    () => window.matchMedia?.(DARK_QUERY).matches ?? false,
  )
  useEffect(() => {
    const media = window.matchMedia?.(DARK_QUERY)
    if (!media) return
    const onChange = () => setSystemDark(media.matches)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])
  return mode === 'system' ? (systemDark ? 'dark' : 'light') : mode
}
