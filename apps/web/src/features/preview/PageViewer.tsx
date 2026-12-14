import { ChevronLeftIcon, ChevronRightIcon, MinusIcon, PlusIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { filePageUrl } from '@/lib/api'
import type { FileRecord, PagesMeta } from '@/lib/types'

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

/** A scan or PDF, one page at a time, fitted to the pane's width, with regions drawn over it
 *  (docs/PLAN.md M10.2). Pages come from the server as PNGs at the width shown. */
export function PageViewer({
  workspaceId,
  file,
  page,
  regions = [],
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
    </div>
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
