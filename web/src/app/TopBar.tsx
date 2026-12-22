import { useSession } from '@jpkell/auth-client'
import { Icon, type IconName } from '@jpkell/icons'
import { UserMenu, useTheme } from '@jpkell/ui'
import { useState } from 'react'
import { useNavigate } from 'react-router'

import { useBook, useSeries } from '@/api/queries'
import { Button } from '@/components/ui/button'
import { Kbd } from '@/components/ui/kbd'
import { Menu, MenuItem, MenuSeparator } from '@/components/ui/menu'
import { cn, modKey } from '@/lib/utils'
import { TIERS, type ThemePref, useUiStore } from '@/stores/ui'

import { CheckpointsDialog } from './CheckpointsDialog'
import { useCurrentBookId } from './useCurrentBook'

const THEME_CYCLE: Record<ThemePref, { next: ThemePref; icon: IconName; label: string }> = {
  system: { next: 'light', icon: 'front-machine', label: 'System theme' },
  light: { next: 'dark', icon: 'sun', label: 'Light theme' },
  dark: { next: 'system', icon: 'moon', label: 'Dark theme' },
}

export function TopBar({
  navCollapsed = false,
  onToggleNav,
}: {
  navCollapsed?: boolean
  onToggleNav?: () => void
}) {
  const { mode, set: setThemeChoice } = useTheme()
  const { tier, setTier, setPaletteOpen } = useUiStore()
  const themeInfo = THEME_CYCLE[mode]
  const [checkpoints, setCheckpoints] = useState(false)
  const session = useSession()
  const isAdmin = Boolean(session.user?.groups?.includes('admins'))

  return (
    <header className="flex h-12 items-center gap-3 border-b border-border bg-surface px-3">
      {onToggleNav && (
        <Button
          variant="ghost"
          size="icon"
          onClick={onToggleNav}
          aria-expanded={!navCollapsed}
          aria-label={navCollapsed ? 'Expand navigation' : 'Collapse navigation'}
          title={navCollapsed ? 'Expand navigation' : 'Collapse navigation'}
        >
          <Icon name={navCollapsed ? 'sidebar-open' : 'sidebar-close'} size={16} />
        </Button>
      )}
      <Breadcrumb />

      <button
        type="button"
        onClick={() => setPaletteOpen(true)}
        className="mx-auto flex h-8 w-full max-w-sm items-center gap-2 rounded-md border border-border bg-bg px-2.5 text-muted transition-colors hover:border-accent/50"
      >
        <Icon name="search" size={16} />
        <span className="flex-1 text-left">Search or run a command…</span>
        <Kbd>{modKey} K</Kbd>
      </button>

      <div
        role="radiogroup"
        aria-label="Rules tier"
        className="flex rounded-md border border-border bg-bg p-0.5"
      >
        {TIERS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="radio"
            aria-checked={tier === t.id}
            onClick={() => setTier(t.id)}
            className={cn(
              'rounded px-2.5 py-1 text-xs font-medium text-muted transition-colors',
              tier === t.id ? 'bg-accent text-accent-fg' : 'hover:text-text',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {isAdmin && (
        <>
          <Button
            variant="ghost"
            size="icon"
            onClick={() => setCheckpoints(true)}
            aria-label="Checkpoints"
            title="Checkpoints (whole-library snapshots)"
          >
            <Icon name="history" size={16} />
          </Button>
          <CheckpointsDialog open={checkpoints} onOpenChange={setCheckpoints} />
        </>
      )}
      <Button
        variant="ghost"
        size="icon"
        onClick={() => setThemeChoice({ mode: themeInfo.next })}
        aria-label={`${themeInfo.label} (click to change)`}
        title={themeInfo.label}
      >
        <Icon name={themeInfo.icon} size={16} />
      </Button>
      <UserMenu settingsHref="/settings" />
    </header>
  )
}

function Breadcrumb() {
  const bookId = useCurrentBookId()
  const book = useBook(bookId)
  const series = useSeries(book.data?.series_id)
  const navigate = useNavigate()
  return (
    <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1 text-muted">
      <span className="font-semibold whitespace-nowrap text-text">Gamebook Studio</span>
      {series.data && book.data && (
        <>
          <Icon name="chevron-right" size={16} className="shrink-0" />
          <span className="truncate">{series.data.title}</span>
          <Icon name="chevron-right" size={16} className="shrink-0" />
          <Menu
            align="start"
            trigger={
              <button
                type="button"
                className="flex min-w-0 items-center gap-1 rounded px-1 font-medium text-text hover:bg-surface-2"
                aria-label={`Book: ${book.data.title}. Switch book`}
              >
                <span className="truncate">{book.data.title}</span>
                <Icon name="chevron-down" size={16} className="shrink-0" />
              </button>
            }
          >
            {series.data.books.map((b) => (
              <MenuItem
                key={b.id}
                icon={<Icon name="source" size={16} />}
                disabled={b.id === bookId}
                onSelect={() => navigate(`/story/${b.id}`)}
              >
                {b.number ? `${b.number}. ` : ''}
                {b.title}
              </MenuItem>
            ))}
            <MenuSeparator />
            <MenuItem icon={<Icon name="books" size={16} />} onSelect={() => navigate('/library')}>
              Library
            </MenuItem>
          </Menu>
        </>
      )}
    </nav>
  )
}
