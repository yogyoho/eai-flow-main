import type { Transaction } from "prosemirror-state";

import { ASSERT_APPLY_META } from "@/extensions/bid-write/editor/decor";

/**
 * 断言结果只改装饰,不能再次触发「序列化→断言」;纯选择事务也不需要回传。
 * 独立成纯函数,便于用事务级单测锁住无限断言循环的回归。
 */
export function shouldScheduleDocChange(tr: Transaction): boolean {
  return tr.docChanged && tr.getMeta(ASSERT_APPLY_META) === undefined;
}
