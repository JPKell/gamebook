import { Icon } from '@jpkell/icons'

import type { Problem } from './problems'

export function ProblemList({ problems }: { problems: Problem[] | undefined }) {
  if (!problems?.length) return null
  return (
    <ul
      aria-label="Problems"
      className="space-y-1 rounded-xl border border-border bg-surface p-3 text-sm"
    >
      {problems.map((p, i) => (
        <li key={i} className="flex items-start gap-2">
          {p.severity === 'error' ? (
            <Icon name="error" size={16} className="mt-0.5 shrink-0 text-danger" label="Error" />
          ) : (
            <Icon name="alert-circle" size={16} className="mt-0.5 shrink-0 text-warning" label="Warning" />
          )}
          <span>{p.message}</span>
        </li>
      ))}
    </ul>
  )
}
