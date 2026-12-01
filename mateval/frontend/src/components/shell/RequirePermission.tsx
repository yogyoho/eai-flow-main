/**
 * 路由级权限门（详细设计 §11.8）。
 *
 * 加载中 fail-open（与主系统一致，先渲染再收敛）；加载完成后无权限渲染 EmptyState，
 * 不显示页面内容。权限点按当前路径从 `lib/nav.ts` 的菜单声明推导，详情页继承父级菜单。
 */
import { ShieldAlert } from "lucide-react";
import { Link, Outlet, useLocation } from "react-router-dom";

import { EmptyState } from "@/components/eui/empty-state";
import { requiredPermission } from "@/lib/nav";
import { usePermissions } from "@/lib/permissions";

export function RequirePermission() {
  const location = useLocation();
  const { can } = usePermissions();
  const permission = requiredPermission(location.pathname);

  if (can(permission)) return <Outlet />;

  return (
    <div className="p-5">
      <EmptyState
        icon={ShieldAlert}
        title="无访问权限"
        hint={`当前账号缺少 ${permission} 权限点，请联系管理员授权后再访问。`}
      />
      <div className="mt-4 text-center">
        <Link to="/" className="btn btn-outline btn-sm">
          返回工作台
        </Link>
      </div>
    </div>
  );
}
