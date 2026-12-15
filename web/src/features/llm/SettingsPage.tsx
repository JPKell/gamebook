import { Icon } from '@jpkell/icons'
import { ThemePicker } from '@jpkell/ui'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { useBookGraph } from '@/api/queries'
import { Button } from '@/components/ui/button'
import { Field } from '@/components/ui/field'
import { Select, TextInput } from '@/components/ui/inputs'
import { Panel } from '@/features/entities/EntityHeader'
import { cn } from '@/lib/utils'
import { useUiStore } from '@/stores/ui'

import {
  type ModelInfo,
  type Provider,
  type Role,
  ROLES,
  useActivateTemplate,
  useCall,
  useCalls,
  useCosts,
  usePreviewTemplate,
  useProviders,
  useSaveTemplate,
  useTemplates,
  useTestProvider,
} from './api'

type Tab = 'providers' | 'templates' | 'calls' | 'appearance'

export function SettingsPage() {
  const [params, setParams] = useSearchParams()
  const tab: Tab =
    (['templates', 'calls', 'appearance'] as const).find((t) => t === params.get('tab')) ??
    'providers'
  return (
    <div className="mx-auto max-w-6xl space-y-5 px-6 py-6">
      <header className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
        <div
          role="radiogroup"
          aria-label="Settings view"
          className="ml-auto flex rounded-md border border-border bg-bg p-0.5"
        >
          {(
            [
              ['providers', 'Models'],
              ['templates', 'Prompt templates'],
              ['calls', 'Call log & costs'],
              ['appearance', 'Appearance'],
            ] as const
          ).map(([v, label]) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={tab === v}
              onClick={() => setParams(v === 'providers' ? {} : { tab: v }, { replace: true })}
              className={cn(
                'rounded px-2.5 py-1 text-xs font-medium',
                tab === v ? 'bg-accent text-accent-fg' : 'text-muted hover:text-text',
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </header>
      {tab === 'providers' && <Providers />}
      {tab === 'templates' && <Templates />}
      {tab === 'calls' && <Calls />}
      {tab === 'appearance' && <Appearance />}
    </div>
  )
}

// ── appearance ───────────────────────────────────────────────────────────

function Appearance() {
  return (
    <Panel title="Theme & density">
      <p className="text-sm text-muted">
        Choose your theme, light or dark mode, and interface density for Gamebook Studio.
      </p>
      <ThemePicker />
    </Panel>
  )
}

// ── providers (Turnstile + Offline) ──────────────────────────────────────

function Providers() {
  const providers = useProviders()
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        All live AI calls route through Turnstile (the suite model gateway) using your signed-in
        session. Per-role models, temperature and token limits are chosen in each series’ Writing →
        Pipeline settings.
      </p>
      {(providers.data ?? []).map((p) => (
        <ProviderCard key={p.id} provider={p} />
      ))}
    </div>
  )
}

function ProviderCard({ provider: p }: { provider: Provider }) {
  const test = useTestProvider()
  const models = (p.models ?? []) as unknown as ModelInfo[]
  const result = test.data

  return (
    <Panel
      title={p.name}
      aside={
        <>
          <span
            className={cn(
              'rounded-full px-2 py-0.5 text-xs',
              p.available ? 'bg-success/12 text-success' : 'bg-surface-2 text-muted',
            )}
          >
            {p.kind === 'fake' ? 'offline' : p.available ? 'connected' : 'unavailable'}
          </span>
          <Button
            size="sm"
            variant="outline"
            onClick={() => test.mutate(p.id)}
            disabled={test.isPending}
          >
            <Icon name="plugin" size={16} /> {test.isPending ? 'Testing…' : 'Test connection'}
          </Button>
        </>
      }
    >
      {result && (
        <p
          role="status"
          className={cn(
            'flex items-center gap-1.5 text-sm',
            result.ok ? 'text-success' : 'text-danger',
          )}
        >
          <Icon name={result.ok ? 'success' : 'error'} size={16} />
          {result.message}
          {result.latency_ms != null && (
            <span className="text-muted"> · {result.latency_ms} ms</span>
          )}
        </p>
      )}
      <div className="space-y-2">
        <h3 className="text-xs font-medium tracking-wide text-muted uppercase">
          Available models ({models.length})
        </h3>
        {models.length === 0 ? (
          <p className="text-sm text-muted">
            No models listed yet. Click “Test connection” to refresh the model catalogue from
            Turnstile.
          </p>
        ) : (
          <ul className="flex flex-wrap gap-1.5">
            {models.map((m) => (
              <li
                key={m.id}
                className="rounded-md border border-border bg-bg px-2 py-0.5 font-mono text-xs text-text"
              >
                {m.label || m.id}
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  )
}

// ── templates ────────────────────────────────────────────────────────────

function Templates() {
  const templates = useTemplates()
  const save = useSaveTemplate()
  const activate = useActivateTemplate()
  const preview = usePreviewTemplate()
  const [role, setRole] = useState<Role>('writer')
  const versions = (templates.data ?? []).filter((t) => t.role === role)
  const active = versions.find((t) => t.is_active)
  const [edit, setEdit] = useState<{
    key: string
    system: string
    user: string
    notes: string
  } | null>(null)
  const editKey = `${role}:${active?.id ?? ''}`
  const current =
    edit?.key === editKey
      ? edit
      : { key: editKey, system: active?.system ?? '', user: active?.user ?? '', notes: '' }
  const { system, user, notes } = current
  const setSystem = (v: string) => setEdit({ ...current, system: v })
  const setUser = (v: string) => setEdit({ ...current, user: v })
  const setNotes = (v: string) => setEdit({ ...current, notes: v })
  const lastBookId = useUiStore((s) => s.lastBookId)
  const graph = useBookGraph(lastBookId ?? undefined)
  const [variantId, setVariantId] = useState<string | null>(null)
  const variants = (graph.data?.nodes ?? []).flatMap((n) =>
    n.variants.map((v) => ({
      value: v.id,
      label: v.label === 'Default' ? n.title : `${n.title} (${v.label})`,
    })),
  )
  const dirty = active && (system !== active.system || user !== active.user)

  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Roles" className="flex gap-1 border-b border-border">
        {ROLES.map((r) => (
          <button
            key={r.key}
            type="button"
            role="tab"
            aria-selected={role === r.key}
            onClick={() => {
              if (dirty && !window.confirm('Discard your unsaved changes to this template?')) return
              setEdit(null)
              setRole(r.key)
            }}
            className={cn(
              'relative px-3 py-2 text-sm font-medium',
              role === r.key
                ? 'text-accent after:absolute after:inset-x-1 after:-bottom-px after:h-0.5 after:rounded after:bg-accent'
                : 'text-muted hover:text-text',
            )}
          >
            {r.label}
          </button>
        ))}
      </div>
      <p className="text-sm text-muted">
        {ROLES.find((r) => r.key === role)?.hint} Templates use Jinja2:{' '}
        <code>{'{{ ctx.node.beat_notes }}'}</code>, <code>{'{{ draft }}'}</code>,{' '}
        <code>{'{% for i in issues %}'}</code>… Saving creates a new version; older versions stay
        available.
      </p>
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          <Field label="System prompt">
            {(id) => (
              <textarea
                id={id}
                rows={5}
                value={system}
                onChange={(e) => setSystem(e.target.value)}
                className="w-full rounded-md border border-border bg-bg p-2 font-mono text-xs"
              />
            )}
          </Field>
          <Field label="User prompt">
            {(id) => (
              <textarea
                id={id}
                rows={16}
                value={user}
                onChange={(e) => setUser(e.target.value)}
                className="w-full rounded-md border border-border bg-bg p-2 font-mono text-xs"
              />
            )}
          </Field>
          <div className="flex flex-wrap items-end gap-2">
            <Field label="Version notes" className="min-w-64 flex-1">
              {(id) => (
                <TextInput id={id} value={notes} onCommit={setNotes} placeholder="What changed?" />
              )}
            </Field>
            <Button
              disabled={!dirty || save.isPending}
              onClick={() =>
                save.mutate({ role, system, user, notes }, { onSuccess: () => setEdit(null) })
              }
            >
              Save as version {(versions[0]?.version ?? 0) + 1}
            </Button>
          </div>
        </div>
        <aside className="space-y-2">
          <h3 className="text-xs font-medium tracking-wide text-muted uppercase">Versions</h3>
          <ul className="space-y-1 text-sm">
            {versions.map((t) => (
              <li key={t.id} className="flex items-center gap-2">
                <span className="font-medium">v{t.version}</span>
                <span className="min-w-0 flex-1 truncate text-xs text-muted">{t.notes}</span>
                {t.is_active ? (
                  <span className="rounded-full bg-success/12 px-2 text-xs text-success">
                    active
                  </span>
                ) : (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => activate.mutate(t.id, { onSuccess: () => setEdit(null) })}
                  >
                    Use
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </aside>
      </div>
      <Panel title="Preview against a section">
        <div className="flex flex-wrap items-center gap-2">
          <Select
            aria-label="Section to preview with"
            className="w-auto"
            value={variantId}
            placeholder={lastBookId ? 'Choose a section…' : 'Open a book first'}
            options={variants}
            onValueChange={setVariantId}
          />
          <Button
            size="sm"
            variant="outline"
            disabled={!variantId}
            onClick={() =>
              variantId && preview.mutate({ role, variant_id: variantId, system, user })
            }
          >
            Render
          </Button>
          {preview.data && !preview.data.error && (
            <span className="text-xs text-muted">
              ≈ {preview.data.tokens.toLocaleString()} tokens
            </span>
          )}
        </div>
        {preview.data?.error && <p className="text-sm text-danger">{preview.data.error}</p>}
        {preview.data && !preview.data.error && (
          <pre className="max-h-96 overflow-auto rounded-md bg-surface-2 p-3 text-xs whitespace-pre-wrap">
            <span className="text-muted">— system —{'\n'}</span>
            {preview.data.system}
            <span className="text-muted">
              {'\n\n'}— user —{'\n'}
            </span>
            {preview.data.user}
          </pre>
        )}
      </Panel>
    </div>
  )
}

// ── call log (cursor-paginated) ──────────────────────────────────────────

function Calls() {
  const [role, setRole] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [cursorStack, setCursorStack] = useState<(string | null)[]>([null])
  const [open, setOpen] = useState<string | null>(null)
  const cursor = cursorStack[cursorStack.length - 1] ?? null
  const calls = useCalls({ role: role ?? undefined, status: status ?? undefined, cursor })
  const costs = useCosts(null)
  const total = calls.data?.total ?? 0
  const items = calls.data?.items ?? []
  const nextCursor = calls.data?.next_cursor ?? null
  const pageStart = (cursorStack.length - 1) * 25

  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-border bg-surface p-3">
          <dt className="text-xs text-muted">Total spent</dt>
          <dd className="text-2xl font-semibold tabular-nums">
            ${(costs.data?.total_usd ?? 0).toFixed(4)}
          </dd>
        </div>
        {(costs.data?.by_role ?? []).map((r) => (
          <div key={r.key} className="rounded-xl border border-border bg-surface p-3">
            <dt className="text-xs text-muted capitalize">{r.key}</dt>
            <dd className="text-lg font-semibold tabular-nums">
              ${r.cost_usd.toFixed(4)}{' '}
              <span className="text-xs font-normal text-muted">· {r.calls} calls</span>
            </dd>
          </div>
        ))}
      </dl>
      <div className="flex flex-wrap items-center gap-2">
        <Select
          aria-label="Role"
          className="w-40"
          value={role}
          placeholder="All roles"
          options={ROLES.map((r) => ({ value: r.key, label: r.label }))}
          onValueChange={(v) => {
            setRole(v)
            setCursorStack([null])
          }}
        />
        <Select
          aria-label="Status"
          className="w-36"
          value={status}
          placeholder="Any status"
          options={[
            { value: 'ok', label: 'OK' },
            { value: 'error', label: 'Errors' },
          ]}
          onValueChange={(v) => {
            setStatus(v)
            setCursorStack([null])
          }}
        />
        <span className="ml-auto text-xs text-muted tabular-nums">
          {total
            ? `${pageStart + 1}–${Math.min(total, pageStart + items.length)} of ${total}`
            : 'No calls yet'}
        </span>
        <Button
          size="sm"
          variant="outline"
          disabled={cursorStack.length <= 1}
          onClick={() => setCursorStack((s) => (s.length > 1 ? s.slice(0, -1) : s))}
        >
          Previous
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={!nextCursor}
          onClick={() => nextCursor && setCursorStack((s) => [...s, nextCursor])}
        >
          Next
        </Button>
      </div>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs text-muted">
            <th className="text-left font-medium">When</th>
            <th className="text-left font-medium">Role</th>
            <th className="text-left font-medium">Model</th>
            <th className="text-right font-medium">Tokens in / out</th>
            <th className="text-right font-medium">Time</th>
            <th className="text-right font-medium">Cost</th>
            <th className="text-left font-medium">Status</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {items.map((c) => (
            <tr
              key={c.id}
              className={cn('cursor-pointer hover:bg-surface-2', open === c.id && 'bg-accent/8')}
              onClick={() => setOpen(open === c.id ? null : c.id)}
            >
              <td className="py-1.5 tabular-nums">{new Date(c.created_at).toLocaleString()}</td>
              <td className="capitalize">{c.role}</td>
              <td className="truncate">{c.model}</td>
              <td className="text-right tabular-nums">
                {c.prompt_tokens.toLocaleString()} / {c.completion_tokens.toLocaleString()}
              </td>
              <td className="text-right tabular-nums">{(c.latency_ms / 1000).toFixed(1)} s</td>
              <td className="text-right tabular-nums">${c.cost_usd.toFixed(4)}</td>
              <td className={c.status === 'error' ? 'text-danger' : 'text-muted'}>
                {c.status === 'error' ? c.error : 'ok'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {open && <CallDetail id={open} onClose={() => setOpen(null)} />}
    </div>
  )
}

function CallDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const call = useCall(id)
  const c = call.data
  if (!c) return null
  return (
    <Panel
      title={`${c.role} · ${c.model} · prompt ${c.prompt_id ?? c.role} v${c.prompt_version ?? c.template_version ?? '?'}`}
      aside={
        <Button size="icon" variant="ghost" aria-label="Close call" onClick={onClose}>
          <Icon name="close" size={16} />
        </Button>
      }
    >
      {c.request_id && (
        <p className="font-mono text-xs text-muted">
          request_id: {c.request_id}
          {c.response_id ? ` · response_id: ${c.response_id}` : ''}
        </p>
      )}
      {c.messages.map((m, i) => (
        <div key={i} className="space-y-1">
          <h3 className="text-xs font-medium tracking-wide text-muted uppercase">
            {String(m.role)}
          </h3>
          <pre className="max-h-72 overflow-auto rounded-md bg-surface-2 p-3 text-xs whitespace-pre-wrap">
            {String(m.content)}
          </pre>
        </div>
      ))}
      <div className="space-y-1">
        <h3 className="text-xs font-medium tracking-wide text-muted uppercase">Response</h3>
        <pre className="max-h-72 overflow-auto rounded-md bg-surface-2 p-3 text-xs whitespace-pre-wrap">
          {c.response || c.error}
        </pre>
      </div>
    </Panel>
  )
}
