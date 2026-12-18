import { ChevronLeft, ChevronRight } from 'lucide-react';

interface PaginationProps {
  page: number;
  pages: number;
  total: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  itemLabel?: string;
}

export function Pagination({
  page,
  pages,
  total,
  pageSize,
  onPageChange,
  itemLabel = 'items',
}: PaginationProps) {
  if (total === 0) return null;
  const safePages = Math.max(pages, 1);
  const start = (page - 1) * pageSize + 1;
  const end = Math.min(page * pageSize, total);

  return (
    <nav className="pagination" aria-label="Pagination">
      <span className="pagination-summary">
        Showing <strong>{start}</strong>–<strong>{end}</strong> of <strong>{total}</strong> {itemLabel}
      </span>
      <div className="pagination-controls">
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
          aria-label="Previous page"
        >
          <ChevronLeft size={15} aria-hidden="true" />
          Previous
        </button>
        <span className="pagination-page" aria-current="page">
          Page {page} of {safePages}
        </span>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={page >= safePages}
          onClick={() => onPageChange(page + 1)}
          aria-label="Next page"
        >
          Next
          <ChevronRight size={15} aria-hidden="true" />
        </button>
      </div>
    </nav>
  );
}
