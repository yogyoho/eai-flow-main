/**
 * 自定义下拉选择（替代原生 select，样式对齐设计令牌）。
 *
 * - 按钮显示当前值 + ChevronDown；面板通过 portal 渲染到 document.body，
 *   position:fixed + getBoundingClientRect 定位——脱离 dialog 的 overflow 裁剪，
 *   在弹窗/滚动容器内打开时不会被遮挡（bug：注册数据集对话框节点下拉被截断）；
 * - 面板展开时自动翻转：默认向下展开，距视口底部不足时翻转到按钮上方；
 * - 滚动/resize 时跟随重算位置；点击选项/外部/Escape 关闭；
 * - value 为 "" 的选项按占位语义渲染（muted）；
 * - 键盘：Escape 关闭；选项可 Tab 聚焦（role=option）。
 */
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

export interface SelectOption {
  value: string;
  label: string;
}

interface DropdownPos {
  top: number;
  left: number;
  minWidth: number;
  flipUp: boolean;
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
  const [pos, setPos] = useState<DropdownPos | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLUListElement>(null);
  const selected = options.find((o) => o.value === value);
  const buttonText = selected?.label ?? placeholder ?? options[0]?.label ?? "请选择";
  const isPlaceholder = !selected;

  /** 计算面板 fixed 定位坐标（视口底空间不足时向上翻转，高度以实际面板为准）。 */
  const computePos = () => {
    const trigger = rootRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const panelH = panelRef.current?.offsetHeight ?? 0;
    const spaceBelow = window.innerHeight - rect.bottom;
    const flipUp = panelH > 0 && spaceBelow < Math.min(panelH + 8, 288) && rect.top > panelH + 8;
    setPos({
      top: flipUp ? rect.top - panelH - 6 : rect.bottom + 6,
      left: rect.left,
      minWidth: rect.width,
      flipUp,
    });
  };

  useLayoutEffect(() => {
    if (open) computePos();
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onScrollOrResize = () => computePos();
    const onDocClick = (e: MouseEvent) => {
      const target = e.target as Node;
      if (rootRef.current?.contains(target)) return;
      if (panelRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onScrollOrResize, true);
    window.addEventListener("resize", onScrollOrResize);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
    };
  }, [open]);

  const panel = open && pos
    ? createPortal(
        <ul
          ref={panelRef}
          role="listbox"
          aria-label={ariaLabel}
          style={{
            position: "fixed",
            top: pos.top,
            left: pos.left,
            minWidth: pos.minWidth,
            maxHeight: 288,
            zIndex: 60,
          }}
          className="overflow-auto rounded-lg border border-border bg-card py-1 shadow-md"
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
        </ul>,
        document.body,
      )
    : null;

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
      {panel}
    </div>
  );
}
