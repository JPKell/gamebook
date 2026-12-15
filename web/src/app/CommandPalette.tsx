import { Icon } from '@jpkell/icons'
import { useTheme } from '@jpkell/ui'
import { Command } from 'cmdk'
import { type ReactNode, useEffect } from 'react'
import { useNavigate } from 'react-router'

import { useBookGraph } from '@/api/queries'
import { useStoryStore } from '@/features/story/storyStore'
import { isModShortcut } from '@/lib/utils'
import { TIERS, useUiStore } from '@/stores/ui'

import { SECTIONS } from './sections'
import { useCurrentBookId } from './useCurrentBook'

/** Ctrl/Cmd+K command palette. */
export function CommandPalette() {
  const navigate = useNavigate()
  const { set: setThemeChoice } = useTheme()
  const { paletteOpen, setPaletteOpen, setTier, toggleProblems } = useUiStore()
  const bookId = useCurrentBookId()
  const graph = useBookGraph(bookId)
  const { openNode, reveal } = useStoryStore()

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isModShortcut(e, 'k')) {
        e.preventDefault()
        setPaletteOpen(!useUiStore.getState().paletteOpen)
      } else if (isModShortcut(e, 'j')) {
        e.preventDefault()
        toggleProblems()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setPaletteOpen, toggleProblems])

  const run = (action: () => void) => () => {
    setPaletteOpen(false)
    action()
  }

  return (
    <Command.Dialog
      open={paletteOpen}
      onOpenChange={setPaletteOpen}
      label="Command palette"
      overlayClassName="fixed inset-0 z-40 bg-bg/60 backdrop-blur-xs"
      contentClassName="fixed left-1/2 top-24 z-50 w-full max-w-xl -translate-x-1/2 overflow-hidden rounded-xl border border-border bg-surface shadow-2xl"
    >
      <Command.Input
        placeholder="Type a command or search…"
        className="h-12 w-full border-b border-border bg-transparent px-4 outline-none placeholder:text-muted"
      />
      <Command.List className="max-h-80 overflow-auto p-2">
        <Command.Empty className="px-3 py-6 text-center text-muted">No results.</Command.Empty>
        {graph.data && (
          <Group heading={`Nodes in ${graph.data.book.title}`}>
            {graph.data.nodes.map((n) => (
              <Item
                key={n.id}
                value={`node ${n.title} ${n.key}`}
                onSelect={run(() => {
                  openNode(n.id)
                  reveal(n.id)
                })}
                icon={<Icon name="dot-circle" size={16} />}
              >
                {n.title}
                <span className="ml-auto font-mono text-xs text-muted">{n.key}</span>
              </Item>
            ))}
          </Group>
        )}
        <Group heading="Go to">
          {SECTIONS.map((s) => (
            <Item
              key={s.id}
              onSelect={run(() => navigate(s.path))}
              icon={<Icon name={s.icon} size={16} />}
            >
              {s.label}
            </Item>
          ))}
        </Group>
        <Group heading="Rules tier">
          {TIERS.map((t) => (
            <Item
              key={t.id}
              value={`tier ${t.label}`}
              onSelect={run(() => setTier(t.id))}
              icon={<Icon name="layers" size={16} />}
            >
              Play as {t.label}
            </Item>
          ))}
        </Group>
        <Group heading="View">
          <Item onSelect={run(toggleProblems)} icon={<Icon name="panel-bottom" size={16} />}>
            Toggle problems panel
          </Item>
          <Item onSelect={run(() => setThemeChoice({ mode: 'light' }))} icon={<Icon name="sun" size={16} />}>
            Theme: Light
          </Item>
          <Item onSelect={run(() => setThemeChoice({ mode: 'dark' }))} icon={<Icon name="moon" size={16} />}>
            Theme: Dark
          </Item>
          <Item
            onSelect={run(() => setThemeChoice({ mode: 'system' }))}
            icon={<Icon name="front-machine" size={16} />}
          >
            Theme: System
          </Item>
        </Group>
      </Command.List>
    </Command.Dialog>
  )
}

function Group({ heading, children }: { heading: string; children: ReactNode }) {
  return (
    <Command.Group
      heading={heading}
      className="px-2 pb-1 pt-2 text-xs font-medium text-muted"
    >
      {children}
    </Command.Group>
  )
}

function Item({
  children,
  icon,
  onSelect,
  value,
}: {
  children: ReactNode
  icon: ReactNode
  onSelect: () => void
  value?: string
}) {
  return (
    <Command.Item
      value={value}
      onSelect={onSelect}
      className="gb-cmd-item flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-2 text-sm font-normal text-text"
    >
      <span className="text-muted">{icon}</span>
      {children}
    </Command.Item>
  )
}
