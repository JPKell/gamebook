/** Return the page's per-request CSP style nonce, if present. */
export function getCspNonce(): string {
  const raw = document.querySelector('meta[name="csp-nonce"]')?.getAttribute('content') ?? ''
  return raw && raw !== '__CSP_NONCE__' ? raw : ''
}

/** Attach the page's CSP nonce to inline <style> tags inside sandboxed srcDoc preview HTML. */
export function withCspNonce(html: string): string {
  const nonce = getCspNonce()
  if (!nonce) return html
  return html.replace(/<style(?=\s|>)/gi, `<style nonce="${nonce}"`)
}
