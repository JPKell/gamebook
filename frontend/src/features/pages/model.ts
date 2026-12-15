/** Book pages: titles, what can be added, and pure edits (no React). */
import type { BookPage, BookPages, PageKind } from './api'

export const KIND_INFO: Record<PageKind, { title: string; label: string; hint: string }> = {
  creation: {
    title: 'Your Character',
    label: 'Character creation',
    hint: "Generated from the edition's stats, classes, skills and starting gear.",
  },
  rules: {
    title: 'How to Play',
    label: 'How to play',
    hint: "Generated from the edition's rules text, tests and combat.",
  },
  sheet: {
    title: 'Adventure Sheet',
    label: 'Adventure sheet',
    hint: 'Boxes for stats, inventory and codewords, generated from the rules.',
  },
  contents: {
    title: 'Contents',
    label: 'Table of contents',
    hint: 'Lists the front matter, the acts and the back matter, with page numbers in print.',
  },
  text: {
    title: 'Introduction',
    label: 'Text page',
    hint: 'Your own text: an introduction, a prologue, credits.',
  },
}

/** Kinds a book has at most one of (every kind but text pages). */
export const SINGLE: PageKind[] = ['creation', 'rules', 'sheet', 'contents']
/** Kinds whose generated text can be replaced with the author's own. */
export const REPLACEABLE: PageKind[] = ['creation', 'rules']

export const heading = (p: BookPage) => p.title.trim() || KIND_INFO[p.kind].title

export function blankPage(kind: PageKind, taken: string[]): BookPage {
  let id: string = kind
  if (kind === 'text' || taken.includes(id)) {
    let n = 1
    while (taken.includes(`${kind}-${n}`)) n += 1
    id = `${kind}-${n}`
  }
  return {
    id,
    kind,
    title: '',
    enabled: true,
    mode: 'generated',
    intro: '',
    outro: '',
    body: '',
  }
}

/** Kinds that can still be added. */
export function addable(pages: BookPage[]): PageKind[] {
  const have = new Set(pages.map((p) => p.kind))
  return (['text', 'contents', 'creation', 'rules', 'sheet'] as PageKind[]).filter(
    (k) => !SINGLE.includes(k) || !have.has(k),
  )
}

export function setPage(p: BookPages, id: string, patch: Partial<BookPage>): BookPages {
  return { ...p, pages: p.pages.map((x) => (x.id === id ? { ...x, ...patch } : x)) }
}

export function movePage(p: BookPages, id: string, by: number): BookPages {
  const pages = [...p.pages]
  const i = pages.findIndex((x) => x.id === id)
  const j = i + by
  if (i < 0 || j < 0 || j >= pages.length) return p
  ;[pages[i], pages[j]] = [pages[j]!, pages[i]!]
  return { ...p, pages }
}

/** Where a new page goes: text pages before the generated ones, others at the end. */
export function addPage(p: BookPages, page: BookPage): BookPages {
  if (page.kind === 'text' || page.kind === 'contents') {
    const at = p.pages.findIndex((x) => x.kind !== 'text' && x.kind !== 'contents')
    if (at >= 0) return { ...p, pages: [...p.pages.slice(0, at), page, ...p.pages.slice(at)] }
  }
  return { ...p, pages: [...p.pages, page] }
}

export const removePage = (p: BookPages, id: string): BookPages => ({
  ...p,
  pages: p.pages.filter((x) => x.id !== id),
})

/** The begin line around its number, for a preview. */
export function beginParts(text: string): [string, string] | null {
  const i = text.indexOf('{n}')
  if (i < 0 || text.indexOf('{n}', i + 3) >= 0) return null
  return [text.slice(0, i), text.slice(i + 3)]
}
