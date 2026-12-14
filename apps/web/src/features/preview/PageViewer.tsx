import {
  ChevronLeftIcon,
  ChevronRightIcon,
  MinusIcon,
  PlusIcon,
  SquareDashedIcon,
  TextIcon,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { filePageUrl } from '@/lib/api'
import { usePageAnnotations } from '@/lib/queries'
import type { FileRecord, PageAnnotations, PagesMeta, ReadRegion } from '@/lib/types'
import { usePreview } from '@/lib/uiActions'

/** A region drawn over a page, in the page's own pixels (meta.pages.sizes). */
export interface PageRegion {
  x: number
  y: number
  w: number
  h: number
  label?: string
  /** typed, handwritten, table, figure, stamp, person, place…: picks the colour */
  kind?: string
}

const ZOOMS = [1, 1.5, 2, 3]
const COLOURS: Record<string, string> = {
  typed: '#2563eb',
  handwritten: '#9333ea',
  table: '#0d9488',
  figure: '#d97706',
  stamp: '#dc2626',
  person: '#16a34a',
  place: '#0891b2',
  organization: '#c026d3',
  date: '#ca8a04',
}

/** A region as read, drawn in the colour of how it is written or what it is. */
function regionsOf(read: PageAnnotations | undefined): PageRegion[] {
  return (read?.regions ?? []).flatMap((r) =>
    r.box
      ? [
          {
            ...r.box,
            kind: ['text', 'heading', 'marginalia'].includes(r.kind) ? r.writing : r.kind,
            label: `${r.kind}: ${(r.text || r.description || '').slice(0, 200)}`,
          },
        ]
      : [],
  )
}

/** A scan or PDF, one page at a time, fitted to the pane's width, with regions drawn over it
 *  (docs/PLAN.md M10.2). Pages come from the server as PNGs at the width shown. Without
 *  ``regions`` the viewer draws what was read on the page (M10.3), fetched again whenever the
 *  agent opens a page. */
export function PageViewer({
  workspaceId,
  file,
  page,
  regions: given,
}: {
  workspaceId: string
  file: FileRecord & { meta: { pages: PagesMeta } }
  page?: number
  regions?: PageRegion[]
}) {
  const { count, sizes } = file.meta.pages
  const [shown, setShown] = useState({ asked: page, page: clamp(page ?? 1, count) })
  // a page opened by the agent brings it into view
  if (shown.asked !== page) setShown({ asked: page, page: clamp(page ?? shown.page, count) })
  const current = shown.page
  const go = (next: number) => setShown((s) => ({ ...s, page: clamp(next, count) }))
  const revision = usePreview((s) => s.revision)
  const read = usePageAnnotations(workspaceId, file.id, current, revision)
  const [showRegions, setShowRegions] = useState(true)
  const [showText, setShowText] = useState(false)
  const regions = showRegions ? (given ?? regionsOf(read.data)) : []

  const [zoom, setZoom] = useState(0)
  const area = useRef<HTMLDivElement>(null)
  const width = useWidth(area)
  const [pageWidth, pageHeight] = sizes[current - 1] ?? [1, 1]
  const scale = ZOOMS[zoom] ?? 1
  const shownWidth = Math.max(64, Math.round((width || 800) * scale) - 24)
  const asked = Math.min(2400, Math.ceil((shownWidth * (window.devicePixelRatio || 1)) / 100) * 100)

  return (
    <div className="flex h-full flex-col" data-testid="page-viewer">
      <div className="flex h-8 shrink-0 items-center gap-1 border-b px-3 text-xs">
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="Previous page"
          disabled={current <= 1}
          onClick={() => go(current - 1)}
        >
          <ChevronLeftIcon />
        </Button>
        <span aria-live="polite">
          Page {current} of {count}
        </span>
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label="Next page"
          disabled={current >= count}
          onClick={() => go(current + 1)}
        >
          <ChevronRightIcon />
        </Button>
        <span className="text-muted-foreground ml-2">
          {pageWidth} × {pageHeight} px
        </span>
        <div className="ml-auto flex items-center gap-1">
          <ReadStatus read={read.data} />
          <Button
            variant={showRegions ? 'secondary' : 'ghost'}
            size="icon-xs"
            aria-label="Show the regions"
            aria-pressed={showRegions}
            onClick={() => setShowRegions((v) => !v)}
          >
            <SquareDashedIcon />
          </Button>
          <Button
            variant={showText ? 'secondary' : 'ghost'}
            size="icon-xs"
            aria-label="Show the text read"
            aria-pressed={showText}
            disabled={!read.data?.regions.length}
            onClick={() => setShowText((v) => !v)}
          >
            <TextIcon />
          </Button>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Zoom out"
            disabled={zoom === 0}
            onClick={() => setZoom((z) => z - 1)}
          >
            <MinusIcon />
          </Button>
          <span className="w-10 text-center">{Math.round(scale * 100)}%</span>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Zoom in"
            disabled={zoom === ZOOMS.length - 1}
            onClick={() => setZoom((z) => z + 1)}
          >
            <PlusIcon />
          </Button>
        </div>
      </div>
      <div className="flex min-h-0 flex-1">
        <div ref={area} className="bg-muted/40 min-h-0 flex-1 overflow-auto p-3">
          <div className="relative mx-auto shadow-sm" style={{ width: shownWidth }}>
            <img
              key={`${current}-${asked}`}
              src={filePageUrl(workspaceId, file.id, current, asked)}
              alt={`Page ${current} of ${file.name}`}
              width={shownWidth}
              height={Math.round((shownWidth * pageHeight) / pageWidth)}
              className="block h-auto w-full bg-white"
            />
            {regions.length > 0 && (
              <svg
                className="pointer-events-none absolute inset-0 h-full w-full"
                viewBox={`0 0 ${pageWidth} ${pageHeight}`}
                preserveAspectRatio="none"
                data-testid="page-regions"
              >
                {regions.map((r, i) => {
                  const colour = COLOURS[r.kind ?? ''] ?? '#2563eb'
                  return (
                    <g key={i}>
                      <rect
                        x={r.x}
                        y={r.y}
                        width={r.w}
                        height={r.h}
                        fill={colour}
                        fillOpacity={0.08}
                        stroke={colour}
                        strokeWidth={Math.max(2, pageWidth / 600)}
                      />
                      {r.label && <title>{r.label}</title>}
                    </g>
                  )
                })}
              </svg>
            )}
          </div>
        </div>
        {showText && read.data && <TextRead read={read.data} />}
      </div>
    </div>
  )
}

function ReadStatus({ read }: { read: PageAnnotations | undefined }) {
  if (!read || read.status === 'not read') return null
  const text =
    read.status === 'read'
      ? `Read: ${read.regions.length} regions, ${read.names.length} names`
      : read.status === 'failed'
        ? `Failed: ${read.reason ?? ''}`
        : read.status === 'left'
          ? 'Left out'
          : `Skipped: ${read.reason ?? ''}`
  return (
    <span
      className="text-muted-foreground mr-1 max-w-64 truncate"
      title={`${text}${read.model ? ` (${read.model})` : ''}${read.current === false ? ', with an earlier setup' : ''}`}
      data-testid="page-read-status"
    >
      {text}
      {read.current === false ? ' (earlier setup)' : ''}
    </span>
  )
}

/** The text read on the page, region by region, and the names found. */
function TextRead({ read }: { read: PageAnnotations }) {
  return (
    <aside
      className="w-2/5 min-w-56 shrink-0 overflow-auto border-l p-3 text-xs"
      data-testid="page-text"
    >
      {read.unclear && <p className="text-muted-foreground mb-2 italic">Unclear: {read.unclear}</p>}
      {read.regions.map((r, i) => (
        <section key={i} className="mb-3">
          <h4 className="text-muted-foreground mb-1 text-[11px] uppercase">
            {r.kind}
            {r.writing !== 'none' ? ` · ${r.writing}` : ''}
          </h4>
          <RegionBody region={r} />
        </section>
      ))}
      {read.names.length > 0 && (
        <section>
          <h4 className="text-muted-foreground mb-1 text-[11px] uppercase">Names</h4>
          <ul className="flex flex-wrap gap-1">
            {read.names.map((n, i) => (
              <li
                key={i}
                className="rounded border px-1.5 py-0.5"
                style={{ borderColor: COLOURS[n.kind] }}
                title={n.normal !== n.text ? `${n.kind}: ${n.normal}` : n.kind}
              >
                {n.text}
              </li>
            ))}
          </ul>
        </section>
      )}
    </aside>
  )
}

function RegionBody({ region }: { region: ReadRegion }) {
  if (region.rows?.length) {
    return (
      <table className="w-full border-collapse">
        <tbody>
          {region.rows.map((row, i) => (
            <tr key={i} className={i === 0 ? 'font-medium' : ''}>
              {row.map((cell, j) => (
                <td key={j} className="border px-1 py-0.5 align-top">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    )
  }
  return (
    <>
      {region.description && <p className="italic">{region.description}</p>}
      {region.text && <p className="whitespace-pre-wrap">{region.text}</p>}
    </>
  )
}

function clamp(page: number, count: number): number {
  return Math.min(Math.max(1, Math.round(page)), Math.max(1, count))
}

function useWidth(ref: React.RefObject<HTMLDivElement | null>): number {
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const element = ref.current
    if (!element) return
    setWidth(element.clientWidth)
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => setWidth(element.clientWidth))
    observer.observe(element)
    return () => observer.disconnect()
  }, [ref])
  return width
}
