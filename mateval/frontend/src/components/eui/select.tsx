/**
 * 自定义下拉选择（替代原生 select，样式对齐设计令牌）。
 *
 * - 按钮显示当前值 + ChevronDown；面板绝对定位、点击选项/外部/Escape 关闭；
 * - value 为 "" 的选项按占位语义渲染（muted）；
 * - 键盘：Escape 关闭；选项可 Tab 聚焦（role=option）。
 */
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export interface SelectOption {
  value: string;
  label: string;
}

export function Select({
  value,
  onChange,
  options,
  width = "w-[140px]",
  ariaLabel,
  placeholder,
  disabled = false,
}: {
  value: string;
  onChange: (v: string) => void;
  options: SelectOption[];
  width?: string;
  ariaLabel: string;
  /** 无选中值时按钮显示的占位文本；缺省取首个空值项的 label。 */
  placeholder?: string;
  /** 禁用时按钮不可点、面板不展开（用于编辑态锁定字段）。 */
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const selected = options.find((o) => o.value === value);
  const buttonText = selected?.label ?? placeholder ?? options[0]?.label ?? "请选择";
  const isPlaceholder = !selected;

  useEffect(() => {
    if (!open || disabled) return;
    const onDocClick = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => {
          if (!disabled) setOpen((v) => !v);
        }}
        className={`flex h-8 ${width} items-center justify-between gap-1.5 rounded-lg border px-2.5 text-[13px] whitespace-nowrap outline-none transition-colors select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-60 ${
          open ? "border-ring" : "border-input hover:border-ring/60"
        } ${isPlaceholder ? "text-muted-foreground" : "text-foreground"} bg-transparent`}
      >
        <span className="truncate">{buttonText}</span>
        <ChevronDown className={`pointer-events-none size-4 shrink-0 -translate-y-px text-muted-foreground transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <ul
          role="listbox"
          aria-label={ariaLabel}
          className="absolute top-full left-0 z-30 mt-1 max-h-72 min-w-full overflow-auto rounded-lg border border-border bg-card py-1 shadow-md"
        >
          {options.map((opt) => {
            const active = opt.value === value;
            const emptyValue = opt.value === "";
            return (
              <li key={opt.value || "__all__"} role="option" aria-selected={active}>
                <button
                  type="button"
                  onClick={() => {
                    onChange(opt.value);
                    setOpen(false);
                  }}
                  className={`flex w-full items-center justify-between gap-2 px-2.5 py-1.5 text-left text-[13px] whitespace-nowrap transition-colors ${
                    active ? "bg-main-50 font-semibold text-main-700" : "text-gray-700 hover:bg-muted"
                  } ${emptyValue ? "text-muted-foreground" : ""}`}
                >
                  <span className="truncate">{opt.label}</span>
                  {active && <Check className="size-3.5 shrink-0 text-main-600" />}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
