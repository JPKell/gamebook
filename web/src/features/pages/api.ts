import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'

import { api, unwrap } from '@/api/client'
import type { components } from '@/api/schema'

type S = components['schemas']
/** The API fills every field (pydantic defaults); the generated types mark them optional. */
export type BookPage = Required<S['BookPage']>
export type BookPages = { pages: BookPage[]; begin: string }
export type PageKind = BookPage['kind']

export const pagesKey = (bookId: string) => ['book', bookId, 'pages'] as const

const asPages = (p: S['BookPages']): BookPages => ({
  begin: p.begin ?? '',
  pages: (p.pages ?? []).map((x) => ({
    title: '',
    enabled: true,
    mode: 'generated',
    intro: '',
    outro: '',
    body: '',
    ...x,
  })),
})

/**
 * The book's pages with optimistic edits, like the layout: each edit applies to the
 * latest value, saves run in order, and only the last answer is kept.
 */
export function useBookPages(bookId: string) {
  const qc = useQueryClient()
  const key = pagesKey(bookId)
  const query = useQuery({
    queryKey: key,
    queryFn: async () =>
      asPages(
        await unwrap(
          api.GET('/api/v1/books/{book_id}/pages', { params: { path: { book_id: bookId } } }),
        ),
      ),
    enabled: !!bookId,
  })
  const queue = useRef(Promise.resolve())
  const pending = useRef(0)
  const save = useMutation({
    mutationFn: (body: BookPages) => {
      const run = queue.current.then(() =>
        unwrap(
          api.PUT('/api/v1/books/{book_id}/pages', { params: { path: { book_id: bookId } }, body }),
        ),
      )
      queue.current = run.then(
        () => undefined,
        () => undefined,
      )
      return run
    },
    onSuccess: (data) => {
      pending.current -= 1
      if (pending.current === 0) qc.setQueryData(key, asPages(data))
    },
    onError: () => {
      pending.current -= 1
      if (pending.current === 0) void qc.invalidateQueries({ queryKey: key })
    },
    onSettled: () => {
      // Previews (here and the contents appendix) and the proof show the pages.
      void qc.invalidateQueries({ queryKey: [...key, 'preview'] })
      void qc.invalidateQueries({ queryKey: ['appendix'] })
      void qc.invalidateQueries({ queryKey: ['book', bookId, 'print'] })
    },
  })
  const update = (fn: (p: BookPages) => BookPages) => {
    void qc.cancelQueries({ queryKey: key, exact: true }, { revert: false })
    const current = qc.getQueryData<BookPages>(key)
    if (!current) return
    const next = fn(current)
    qc.setQueryData(key, next)
    pending.current += 1
    save.mutate(next)
  }
  return { pages: query.data ?? null, update, save, error: query.error }
}

export function usePagePreview(bookId: string, pageId: string | null, tier: string | null) {
  return useQuery({
    queryKey: [...pagesKey(bookId), 'preview', pageId, tier],
    queryFn: () =>
      unwrap(
        api.GET('/api/v1/books/{book_id}/pages/{page_id}/preview', {
          params: { path: { book_id: bookId, page_id: pageId! }, query: { tier } },
        }),
      ),
    enabled: !!pageId && !!tier,
    staleTime: 0,
  })
}

/** A generated page's text as Markdown, to start a replacement from. */
export function useGeneratedText(bookId: string) {
  return useMutation({
    mutationFn: ({ pageId, tier }: { pageId: string; tier: string | null }) =>
      unwrap(
        api.GET('/api/v1/books/{book_id}/pages/{page_id}/generated', {
          params: { path: { book_id: bookId, page_id: pageId }, query: { tier } },
        }),
      ).then((r) => r.markdown),
  })
}
