import { useEffect, useState } from 'react'
import { Outlet } from 'react-router'

import { useRegisterToastSink } from '@/lib/toast'

import { CommandPalette } from './CommandPalette'
import { NavRail } from './NavRail'
import { StatusBar } from './StatusBar'
import { TopBar } from './TopBar'
import { useApplyTheme } from './useTheme'

const NAV_COLLAPSE_STORAGE_KEY = 'suite-nav-collapsed:gamebook'

export function AppShell() {
  useApplyTheme()
  useRegisterToastSink()
  const [navCollapsed, setNavCollapsed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(NAV_COLLAPSE_STORAGE_KEY) === '1'
    } catch {
      return false
    }
  })

  useEffect(() => {
    try {
      window.localStorage.setItem(NAV_COLLAPSE_STORAGE_KEY, navCollapsed ? '1' : '0')
    } catch {
      // Storage unavailable (private mode / quota).
    }
  }, [navCollapsed])

  return (
    <div className={navCollapsed ? 'gb-shell gb-shell-collapsed grid h-dvh' : 'gb-shell grid h-dvh'}>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      {!navCollapsed && <NavRail />}
      <TopBar navCollapsed={navCollapsed} onToggleNav={() => setNavCollapsed((v) => !v)} />
      <main id="main" tabIndex={-1} className="min-h-0 overflow-auto outline-none">
        <Outlet />
      </main>
      <StatusBar />
      <CommandPalette />
    </div>
  )
}
