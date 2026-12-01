/**
 * 轻量数据表 + 分页（泛型）。
 *
 * 表格标记照原型列表页（datasets.html 等）：thead 灰底行、tbody hover 行、
 * 单元格默认 whitespace-nowrap（列可用 className 覆写以允许换行）。
 */
import { Inbox } from "lucide-react";
import type { ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";

import { EmptyState } from "./empty-state";
import { Select } from "./select";
import { fmtNum } from "@/lib/format";

export interface DataColumn<T> {
  key: string;
  header: ReactNode;
  /** 表头附加类（如 text-right）。 */
  headerClassName?: string;
  /** 单元格附加类；传入时**替换**默认 "px-3 py-2 align-middle whitespace-nowrap"。 */
  className?: string;
  render: (row: T, index: number) => ReactNode;
}

export interface DataTableProps<T> {
  columns: DataColumn<T>[];
  rows: T[];
  loading?: boolean;
  rowKey: (row: T, index: number) => string;
  /** 空态内容；缺省渲染 EmptyState。 */
  empty?: ReactNode;
  /** 表格下方插槽（分页条）。 */
  footer?: ReactNode;
  className?: string;
}

function joinClass(defaultClass: string, extra?: string): string {
  return extra ? `${defaultClass} ${extra}` : defaultClass;
}

export function DataTable<T>({ columns, rows, loading, rowKey, empty, footer, className }: DataTableProps<T>) {
  const colCount = columns.length;
  return (
    <div className={className}>
      <div className="eai-thin-scrollbar overflow-x-auto">
        <table className="w-full text-[13px]">
          <thead>
            <tr className="border-b border-border bg-gray-25">
              {columns.map((col) => (
                <th
                  key={col.key}
                  className={joinClass("px-3 py-2 text-xs font-medium whitespace-nowrap text-muted-foreground", col.headerClassName)}
                >
                  {col.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={colCount} className="px-3 py-12 text-center text-muted-foreground">
                  <span className="inline-flex items-center gap-2 text-[13px]">
                    <span className="size-1.5 animate-pulse rounded-full bg-main-500" />
                    加载中…
                  </span>
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <tr>
                <td colSpan={colCount} className="px-3 py-2">
                  {empty ?? <EmptyState icon={Inbox} title="暂无数据" hint="调整筛选条件或稍后再试" />}
                </td>
              </tr>
            ) : (
              rows.map((row, index) => (
                <tr
                  key={rowKey(row, index)}
                  className="group border-b border-border transition-colors last:border-0 hover:bg-gray-25"
                >
                  {columns.map((col) => (
                    <td key={col.key} className={joinClass("px-3 py-2 align-middle whitespace-nowrap", col.className)}>
                      {col.render(row, index)}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {footer}
    </div>
  );
}

export interface TablePaginationProps {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onPageSizeChange?: (pageSize: number) => void;
  className?: string;
}

const PAGE_SIZES = [15, 30, 50];

/** 分页条（照原型页脚行：共 N 条 + 每页大小 + 上一页/下一页 + 页码）。 */
export function TablePagination({ page, pageSize, total, onPageChange, onPageSizeChange, className }: TablePaginationProps) {
  const pages = Math.max(1, Math.ceil(total / Math.max(1, pageSize)));
  return (
    <div
      className={
        className ??
        "flex items-center gap-2 border-t border-border bg-gray-25 px-4 py-2 text-xs text-muted-foreground"
      }
    >
      <span>共 {fmtNum(total)} 条</span>
      <span className="flex-1" />
      {onPageSizeChange && (
        <Select
          ariaLabel="每页条数"
          value={String(pageSize)}
          onChange={(v) => onPageSizeChange(Number(v))}
          options={PAGE_SIZES.map((size) => ({ value: String(size), label: `${size} 条/页` }))}
          width="w-[104px]"
        />
      )}
      <button
        type="button"
        className="btn btn-ghost btn-sm h-6 px-1.5"
        disabled={page <= 1}
        aria-label="上一页"
        onClick={() => onPageChange(page - 1)}
      >
        <ChevronLeft className="size-3.5" />
      </button>
      <span className="tabular-nums">
        第 {page} / {pages} 页
      </span>
      <button
        type="button"
        className="btn btn-ghost btn-sm h-6 px-1.5"
        disabled={page >= pages}
        aria-label="下一页"
        onClick={() => onPageChange(page + 1)}
      >
        <ChevronRight className="size-3.5" />
      </button>
    </div>
  );
}
