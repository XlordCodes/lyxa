import { ChevronLeft, ChevronRight } from "lucide-react"
import { Button } from "@/components/ui/button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { PAGE_SIZES, pageCount, rangeLabel } from "@/lib/pagination"

/*
  Page controls for a list.

  Shows the range and the total in the list's own noun ("26–50 of 143 leads"),
  a page-size choice, and previous/next. Renders the total on its own when one
  page holds everything, so a user can always see how many rows exist.
*/
interface PaginationProps {
  page: number
  pageSize: number
  total: number
  noun: string
  onPageChange: (page: number) => void
  onPageSizeChange?: (pageSize: number) => void
  isLoading?: boolean
}

export function Pagination({
  page,
  pageSize,
  total,
  noun,
  onPageChange,
  onPageSizeChange,
  isLoading = false,
}: PaginationProps) {
  const pages = pageCount(total, pageSize)

  return (
    <div className="flex items-center justify-between gap-3 border-t border-line px-3.5 py-2.5">
      <span className="text-micro text-ink-3 tabular-nums" data-testid="range-label">
        {rangeLabel(page, pageSize, total, noun)}
      </span>

      <div className="flex items-center gap-3">
        {onPageSizeChange ? (
          <div className="flex items-center gap-1.5">
            <span className="text-micro text-ink-3">Rows</span>
            <Select
              value={String(pageSize)}
              onValueChange={(v) => onPageSizeChange(Number(v))}
            >
              <SelectTrigger className="h-7 w-[68px] text-micro" aria-label="Rows per page">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {PAGE_SIZES.map((size) => (
                  <SelectItem key={size} value={String(size)}>
                    {size}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}

        <div className="flex items-center gap-1">
          <Button
            variant="outline"
            size="sm"
            className="h-7 px-2"
            onClick={() => onPageChange(page - 1)}
            disabled={page <= 1 || isLoading}
            aria-label="Previous page"
          >
            <ChevronLeft className="size-3.5" strokeWidth={1.5} />
          </Button>
          <span className="min-w-[64px] text-center text-micro text-ink-3 tabular-nums">
            {pages === 1 ? "1 page" : `${page} / ${pages}`}
          </span>
          <Button
            variant="outline"
            size="sm"
            className="h-7 px-2"
            onClick={() => onPageChange(page + 1)}
            disabled={page >= pages || isLoading}
            aria-label="Next page"
          >
            <ChevronRight className="size-3.5" strokeWidth={1.5} />
          </Button>
        </div>
      </div>
    </div>
  )
}
