import { formatCount, formatDate } from '@/lib/format'
import { linkedText, violationText } from '@/lib/neowiki'
import type { NeoWikiOrigin } from '@/lib/types'

/** Where an imported file came from, what it read of the linked records, and what the
 *  per-record check found wanting (PLAN M7.4, M7.9). */
export function NeoWikiBanner({ origin }: { origin: NeoWikiOrigin }) {
  const wanting = origin.check?.records_wanting ?? 0
  const violations = origin.check?.violations ?? []
  const linked = linkedText(origin)
  return (
    <div
      className="bg-muted/40 flex shrink-0 flex-col gap-0.5 border-b px-3 py-1.5 text-xs"
      data-testid="neowiki-banner"
    >
      <p>
        From NeoWiki: Schema {origin.schema}, {formatCount(origin.count, 'record')}, imported{' '}
        {formatDate(origin.imported_at)} as {origin.account}.
        {!origin.complete &&
          ` These are the first ${origin.count.toLocaleString()}; the Schema has more.`}
      </p>
      {linked && <p>{linked}</p>}
      {wanting > 0 && (
        <p className="text-amber-800 dark:text-amber-300">
          {formatCount(wanting, 'record')} {wanting === 1 ? 'lacks' : 'lack'} something
          {violations.length > 0 ? `: ${violations.map(violationText).join('; ')}.` : '.'}
        </p>
      )}
    </div>
  )
}
