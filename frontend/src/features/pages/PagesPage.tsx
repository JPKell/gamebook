import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  FileText,
  LayoutTemplate,
  ListPlus,
  Plus,
  ScrollText,
  Trash2,
  Wand2,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'

import { useBook } from '@/api/queries'
import { Button } from '@/components/ui/button'
import { buttonVariants } from '@/components/ui/button-variants'
import { Field } from '@/components/ui/field'
import { Checkbox, Select, TextArea, TextInput } from '@/components/ui/inputs'
import { Menu, MenuItem } from '@/components/ui/menu'
import { useAppendices, useCreateAppendix } from '@/features/art/api'
import { Panel } from '@/features/entities/EntityHeader'
import { useSeriesVocab } from '@/features/entities/useSeriesVocab'
import { cn } from '@/lib/utils'

import {
  type BookPage,
  type BookPages,
  useBookPages,
  useGeneratedText,
  usePagePreview,
} from './api'
import {
  addable,
  addPage,
  beginParts,
  blankPage,
  heading,
  KIND_INFO,
  movePage,
  removePage,
  REPLACEABLE,
  setPage,
} from './model'

const BEGIN = 'begin'
const MARKDOWN_HINT = 'Markdown: # headings, **bold**, *italic*, - lists, [[mentions]].'

/** The front matter's pages and their text, plus a way to the back matter. */
export function PagesPage() {
  const { bookId = '' } = useParams()
  const book = useBook(bookId)
  const seriesId = book.data?.series_id ?? ''
  const vocab = useSeriesVocab(seriesId)
  const { pages, update, save, error } = useBookPages(bookId)
  const [tier, setTier] = useState<string | null>(null)
  const edition = tier ?? vocab.tiers[vocab.tiers.length - 1]?.key ?? null
  const [selected, select] = useState<string | null>(null)
  const current =
    selected === BEGIN ? null : (pages?.pages.find((p) => p.id === selected) ?? pages?.pages[0])
  const showBegin = selected === BEGIN || (pages !== null && !current)
  return (
    <div className="mx-auto flex h-full max-w-[1500px] flex-col gap-4 px-6 py-6">
      <header className="flex flex-wrap items-center gap-3">
        <Link
          to={`/export/${bookId}`}
          className="flex items-center gap-1 text-sm text-muted hover:text-text"
        >
          <ArrowLeft className="size-4" /> Export
        </Link>
        <h1 className="text-2xl font-semibold tracking-tight">Book pages</h1>
        <span className="text-muted">{book.data?.title}</span>
        <span className="ml-auto text-xs text-muted" role="status">
          {save.isPending ? 'Saving…' : save.error ? '' : pages ? 'Saved' : ''}
        </span>
        <Link
          to={`/export/${bookId}/layout`}
          className={buttonVariants({ variant: 'outline', size: 'sm' })}
        >
          <LayoutTemplate className="size-4" /> Page layout
        </Link>
        <Select
          aria-label="Edition"
          value={edition}
          options={vocab.tiers.map((t) => ({ value: t.key, label: `${t.label} edition` }))}
          onValueChange={(t) => t && setTier(t)}
          className="w-auto"
        />
      </header>
      {(error || save.error) && (
        <p role="alert" className="text-sm text-danger">
          {(error ?? save.error)?.message}
        </p>
      )}
      {pages && (
        <div className="grid min-h-0 flex-1 gap-4 lg:grid-cols-[300px_minmax(0,1fr)]">
          <div className="min-h-0 space-y-4 overflow-auto pb-6">
            <PageList
              pages={pages}
              update={update}
              selected={showBegin ? BEGIN : (current?.id ?? null)}
              select={select}
            />
            <BackMatter bookId={bookId} seriesId={seriesId} />
          </div>
          {showBegin ? (
            <BeginEditor pages={pages} update={update} />
          ) : (
            current && (
              <PageEditor
                key={current.id}
                bookId={bookId}
                tier={edition}
                page={current}
                update={update}
                onRemoved={() => select(null)}
              />
            )
          )}
        </div>
      )}
    </div>
  )
}

type Update = (fn: (p: BookPages) => BookPages) => void

function PageList({
  pages,
  update,
  selected,
  select,
}: {
  pages: BookPages
  update: Update
  selected: string | null
  select: (id: string) => void
}) {
  const rows = pages.pages
  const item = (id: string, label: string, sub: string, off = false) => (
    <button
      type="button"
      onClick={() => select(id)}
      aria-current={selected === id ? 'true' : undefined}
      className={cn(
        'min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm',
        selected === id ? 'bg-accent/10 text-accent' : 'hover:bg-surface-2',
        off && 'text-muted line-through',
      )}
    >
      {label}
      <span className="block text-xs text-muted no-underline">{sub}</span>
    </button>
  )
  return (
    <Panel
      title="Front matter"
      aside={
        <Menu
          trigger={
            <Button size="sm" variant="outline">
              <Plus className="size-4" /> Add page
            </Button>
          }
        >
          {addable(rows).map((kind) => (
            <MenuItem
              key={kind}
              onSelect={() => {
                const page = blankPage(
                  kind,
                  rows.map((p) => p.id),
                )
                update((p) => addPage(p, page))
                select(page.id)
              }}
            >
              {KIND_INFO[kind].label}
            </MenuItem>
          ))}
        </Menu>
      }
    >
      <p className="text-xs text-muted">
        After the title page, in this order. The title page is set up under{' '}
        <span className="font-medium">Page layout → Title &amp; sections</span>.
      </p>
      <ol aria-label="Pages" className="space-y-1">
        {rows.map((p, i) => (
          <li key={p.id} className="flex items-center gap-1">
            {item(
              p.id,
              heading(p),
              p.kind !== 'text' && p.mode === 'custom' && REPLACEABLE.includes(p.kind)
                ? `${KIND_INFO[p.kind].label} · your text`
                : KIND_INFO[p.kind].label,
              !p.enabled,
            )}
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Move ${heading(p)} up`}
              disabled={i === 0}
              onClick={() => update((x) => movePage(x, p.id, -1))}
            >
              <ArrowUp className="size-4" />
            </Button>
            <Button
              size="icon"
              variant="ghost"
              aria-label={`Move ${heading(p)} down`}
              disabled={i === rows.length - 1}
              onClick={() => update((x) => movePage(x, p.id, 1))}
            >
              <ArrowDown className="size-4" />
            </Button>
          </li>
        ))}
        <li className="flex items-center gap-1 border-t border-border pt-1">
          {item(BEGIN, 'Turn to section 1', 'The page before the first section')}
        </li>
      </ol>
    </Panel>
  )
}

function PageEditor({
  bookId,
  tier,
  page: p,
  update,
  onRemoved,
}: {
  bookId: string
  tier: string | null
  page: BookPage
  update: Update
  onRemoved: () => void
}) {
  const set = (patch: Partial<BookPage>) => update((x) => setPage(x, p.id, patch))
  const preview = usePagePreview(bookId, p.id, tier)
  const generated = useGeneratedText(bookId)
  const replaceable = REPLACEABLE.includes(p.kind)
  const custom = p.kind === 'text' || (replaceable && p.mode === 'custom')
  const startFromGenerated = () => {
    if (p.body.trim() && !window.confirm('Replace your text with the generated text?')) return
    generated.mutate({ pageId: p.id, tier }, { onSuccess: (body) => set({ mode: 'custom', body }) })
  }
  return (
    <div className="grid min-h-0 gap-4 overflow-auto xl:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
      <Panel
        title={heading(p)}
        aside={
          <Button
            size="sm"
            variant="ghost"
            className="text-danger"
            onClick={() => {
              update((x) => removePage(x, p.id))
              onRemoved()
            }}
          >
            <Trash2 className="size-4" /> Remove
          </Button>
        }
      >
        <p className="text-xs text-muted">{KIND_INFO[p.kind].hint}</p>
        <Field label="Title">
          {(id) => (
            <TextInput
              id={id}
              value={p.title}
              maxLength={200}
              placeholder={KIND_INFO[p.kind].title}
              onCommit={(title) => set({ title })}
            />
          )}
        </Field>
        <Checkbox
          label="Include in the book"
          checked={p.enabled}
          onCheckedChange={(enabled) => set({ enabled })}
        />
        {replaceable && (
          <Field label="Text">
            {(id) => (
              <Select
                id={id}
                value={p.mode}
                options={[
                  { value: 'generated', label: 'Generated from the rules' },
                  { value: 'custom', label: 'My own text' },
                ]}
                onValueChange={(mode) => {
                  // Your own text starts as a copy of the generated text.
                  if (mode === 'custom' && !p.body.trim()) startFromGenerated()
                  else if (mode) set({ mode })
                }}
              />
            )}
          </Field>
        )}
        {custom ? (
          <>
            {replaceable && (
              <div className="space-y-2 rounded-md border border-border bg-surface-2 p-3 text-xs text-muted">
                <p>
                  Your text replaces the generated page in every edition, and won't follow later
                  changes to the rules. Start from the generated text to edit it.
                </p>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={startFromGenerated}
                  disabled={generated.isPending}
                >
                  <Wand2 className="size-4" />
                  {generated.isPending ? 'Fetching…' : 'Start from the generated text'}
                </Button>
                {generated.error && <p className="text-danger">{generated.error.message}</p>}
              </div>
            )}
            <Field label="Page text" hint={MARKDOWN_HINT}>
              {(id) => (
                <TextArea
                  id={id}
                  value={p.body}
                  onCommit={(body) => set({ body })}
                  className="min-h-64 font-mono text-xs"
                />
              )}
            </Field>
          </>
        ) : (
          <>
            <Field label="Text before" hint="Printed under the title, before the generated text.">
              {(id) => (
                <TextArea
                  id={id}
                  value={p.intro}
                  onCommit={(intro) => set({ intro })}
                  className="min-h-24 font-mono text-xs"
                />
              )}
            </Field>
            <Field label="Text after" hint={MARKDOWN_HINT}>
              {(id) => (
                <TextArea
                  id={id}
                  value={p.outro}
                  onCommit={(outro) => set({ outro })}
                  className="min-h-24 font-mono text-xs"
                />
              )}
            </Field>
            {p.kind === 'rules' && (
              <p className="text-xs text-muted">
                The rules text itself is written per tier under Mechanics.
              </p>
            )}
            {p.kind === 'contents' && (
              <p className="text-xs text-muted">
                Page numbers, leaders and section ranges are set under{' '}
                <Link to={`/export/${bookId}/layout`} className="text-accent hover:underline">
                  Page layout → Contents
                </Link>
                .
              </p>
            )}
          </>
        )}
      </Panel>
      <section
        aria-label="Preview"
        className="min-h-[60vh] overflow-hidden rounded-xl border border-border bg-white"
      >
        {preview.data ? (
          <iframe
            title={`Preview of ${heading(p)}`}
            srcDoc={preview.data.document}
            sandbox=""
            className="h-full min-h-[60vh] w-full"
          />
        ) : (
          <p className="p-4 text-sm text-muted">
            {preview.error ? preview.error.message : 'Rendering…'}
          </p>
        )}
      </section>
    </div>
  )
}

function BeginEditor({ pages, update }: { pages: BookPages; update: Update }) {
  const parts = beginParts(pages.begin)
  return (
    <div className="grid content-start gap-4 xl:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
      <Panel title="Turn to section 1">
        <p className="text-xs text-muted">
          A page of its own before the first section. Put {'{n}'} where the start's number goes.
        </p>
        <Field label="Text">
          {(id) => (
            <TextInput
              id={id}
              value={pages.begin}
              maxLength={500}
              onCommit={(begin) => update((p) => ({ ...p, begin }))}
            />
          )}
        </Field>
        {!parts && <p className="text-xs text-danger">Include {'{n}'} exactly once.</p>}
      </Panel>
      <section
        aria-label="Preview"
        className="grid min-h-48 place-items-center rounded-xl border border-border bg-white p-6 font-serif text-lg text-neutral-900 italic"
      >
        {parts && (
          <p>
            {parts[0]}
            <strong className="not-italic">1</strong>
            {parts[1]}
          </p>
        )}
      </section>
    </div>
  )
}

const LISTS: { kind: 'personae' | 'items' | 'bestiary'; title: string }[] = [
  { kind: 'personae', title: 'Characters' },
  { kind: 'items', title: 'Items' },
  { kind: 'bestiary', title: 'Enemies' },
]

/** The back matter at a glance, and one step to add a contents page and lists. */
function BackMatter({ bookId, seriesId }: { bookId: string; seriesId: string }) {
  const list = useAppendices(bookId)
  const create = useCreateAppendix(bookId)
  const rows = list.data ?? []
  const missing = [
    ...(rows.some((a) => a.kind === 'contents')
      ? []
      : [{ kind: 'contents' as const, options: {} }]),
    ...LISTS.filter((l) => !rows.some((a) => a.kind === l.kind && a.options.style === 'list')).map(
      (l) => ({ kind: l.kind, title: l.title, options: { style: 'list' as const } }),
    ),
  ]
  const addAll = async () => {
    try {
      for (const body of missing) await create.mutateAsync(body)
    } catch {
      // Shown below (create.error); the rest wait for another try.
    }
  }
  return (
    <Panel
      title="Back matter"
      aside={
        <Link
          to={`/art/${seriesId}?view=appendices&book=${bookId}`}
          className={buttonVariants({ variant: 'ghost', size: 'sm' })}
        >
          <ScrollText className="size-4" /> Appendices
        </Link>
      }
    >
      {rows.length ? (
        <ol aria-label="Back matter" className="space-y-0.5 text-sm">
          {rows.map((a) => (
            <li key={a.id} className={cn('flex gap-2', !a.enabled && 'text-muted line-through')}>
              <FileText className="mt-0.5 size-3.5 shrink-0 text-muted" aria-hidden />
              {a.title}
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-xs text-muted">No appendices yet.</p>
      )}
      {missing.length > 0 && (
        <Button size="sm" variant="outline" onClick={addAll} disabled={create.isPending}>
          <ListPlus className="size-4" />
          {missing.length === LISTS.length + 1
            ? 'Add contents and lists'
            : `Add ${missing.map((m) => ('title' in m ? m.title : 'Contents')).join(', ')}`}
        </Button>
      )}
      <p className="text-xs text-muted">
        Contents, then lists of characters, items and enemies with their descriptions.
      </p>
      {create.error && <p className="text-xs text-danger">{create.error.message}</p>}
    </Panel>
  )
}
