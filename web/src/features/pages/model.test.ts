import { describe, expect, it } from 'vitest'

import type { BookPages } from './api'
import { addable, addPage, beginParts, blankPage, heading, movePage, removePage } from './model'

const pages = (): BookPages => ({
  begin: 'Now turn to section {n} and begin your adventure.',
  pages: ['creation', 'rules', 'sheet'].map((k) => blankPage(k as never, [])),
})

describe('book pages', () => {
  it('names pages by title or kind', () => {
    const p = blankPage('rules', [])
    expect(heading(p)).toBe('How to Play')
    expect(heading({ ...p, title: '  The Rules ' })).toBe('The Rules')
  })

  it('gives new pages fresh ids', () => {
    expect(blankPage('contents', []).id).toBe('contents')
    expect(blankPage('text', ['text-1']).id).toBe('text-2')
  })

  it('offers each generated kind once', () => {
    const p = pages()
    expect(addable(p.pages)).toEqual(['text', 'contents'])
    expect(addable(removePage(p, 'rules').pages)).toEqual(['text', 'contents', 'rules'])
  })

  it('puts text and contents pages before the generated ones', () => {
    const p = addPage(addPage(pages(), blankPage('text', [])), blankPage('contents', []))
    expect(p.pages.map((x) => x.kind)).toEqual(['text', 'contents', 'creation', 'rules', 'sheet'])
    const end = addPage(removePage(pages(), 'rules'), blankPage('rules', []))
    expect(end.pages.map((x) => x.kind)).toEqual(['creation', 'sheet', 'rules'])
  })

  it('moves pages within bounds', () => {
    const p = pages()
    expect(movePage(p, 'rules', -1).pages.map((x) => x.id)).toEqual(['rules', 'creation', 'sheet'])
    expect(movePage(p, 'creation', -1)).toBe(p)
  })

  it('splits the begin line around its number', () => {
    expect(beginParts('Go to {n}!')).toEqual(['Go to ', '!'])
    expect(beginParts('Go to the start')).toBeNull()
    expect(beginParts('{n} or {n}')).toBeNull()
  })
})
