import { cellText } from '@/lib/format'

export interface Candidate {
  wikidata_item_id?: string | null
  title?: string | null
  url?: string | null
  score?: number | null
  /** The ECHOLOT algorithm that proposed it, when the script tags its matches. */
  algorithm?: string | null
}

export const SCORE_NOTE =
  "ranks one algorithm's candidates; it is not a certainty, and not comparable between algorithms"
export const SELECTED_NOTE = 'llm_based selected this candidate; it gives no confidence'

export function isCandidateList(value: unknown): value is Candidate[] {
  return (
    Array.isArray(value) &&
    value.length > 0 &&
    value.every(
      (item) =>
        typeof item === 'object' &&
        item !== null &&
        ('wikidata_item_id' in item || ('title' in item && 'url' in item)),
    )
  )
}

export function wikidataUrl(qid: string): string {
  return `https://www.wikidata.org/wiki/${qid}`
}

export function formatScore(score: number): string {
  return score >= 0 && score <= 1 ? score.toFixed(2) : String(score)
}

/** The score as shown: "selected" for llm_based (its score is always 1 and says nothing), two
 * decimals otherwise, null when there is none. */
export function candidateScore(c: Candidate): string | null {
  if (c.algorithm === 'llm_based') return 'selected'
  return typeof c.score === 'number' ? formatScore(c.score) : null
}

/** A cell's full text for its tooltip. */
export function cellTitle(value: unknown): string {
  if (isCandidateList(value)) {
    return value
      .map((c, i) => `${i + 1}. ${c.wikidata_item_id ?? 'no QID'} ${c.title ?? ''}` + scoreNote(c))
      .join('\n')
  }
  const text = cellText(value)
  return text.length > 2000 ? `${text.slice(0, 2000)}…` : text
}

function scoreNote(c: Candidate): string {
  const score = candidateScore(c)
  if (score === 'selected') return ' (selected by llm_based)'
  const by = c.algorithm ? `${c.algorithm} ` : ''
  return score ? ` (${by}score ${score})` : c.algorithm ? ` (${c.algorithm})` : ''
}
