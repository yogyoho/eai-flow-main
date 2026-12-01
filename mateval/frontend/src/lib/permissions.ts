/**
 * 权限门（EAI-CUSTOM）。
 *
 * 模块级单次拉取 /api/permissions/me（credentials:"include"，同源 cookie 会话），
 * 整个 SPA 只打一次，避免多调用方重复请求；失败不缓存——网络恢复后下次挂载可重试。
 * 语义：加载中 fail-open（与主系统一致），加载完成后无权限 fail-closed。
 */

const PERMISSIONS_ME_URL = "/api/permissions/me";

import { useEffect, useState } from "react";

interface PermissionsMeResponse {
  permissions?: string[];
  nav?: string[];
  pages?: string[];
  is_admin?: boolean;
  email?: string | null;
  full_name?: string | null;
  dept_name?: string | null;
  user_id?: string | null;
}

export interface MeIdentity {
  fullName: string;
  deptName: string;
  /** 头像字：full_name → email 依次取首字符。 */
  avatarChar: string;
  /** 申诉等接口的 applicant_id；后端未返回时为空串。 */
  userId: string;
}

export interface PermissionGate {
  /** 通用权限点判定；加载中 fail-open，加载完无权限 fail-closed。 */
  can: (permission: string) => boolean;
  isAdmin: boolean;
  /** 加载中 true（此时 can fail-open）。 */
  loading: boolean;
  me: MeIdentity;
}

// 模块级单次拉取：失败不缓存（catch 里置空，下次挂载重试）
let mePromise: Promise<PermissionsMeResponse> | null = null;

function fetchPermissionsMe(): Promise<PermissionsMeResponse> {
  if (!mePromise) {
    mePromise = fetch(PERMISSIONS_ME_URL, { credentials: "include" }).then(async (res) => {
      if (!res.ok) {
        // 401/403/5xx 一律降级为空权限（fail-closed，对齐主系统语义）
        return {};
      }
      return (await res.json()) as PermissionsMeResponse;
    });
    mePromise.catch(() => {
      mePromise = null;
    });
  }
  return mePromise;
}

const EMPTY_ME: MeIdentity = { fullName: "", deptName: "", avatarChar: "", userId: "" };

export function usePermissions(): PermissionGate {
  const [permissions, setPermissions] = useState<string[] | null>(null);
  const [isAdmin, setIsAdmin] = useState(false);
  const [me, setMe] = useState<MeIdentity>(EMPTY_ME);

  useEffect(() => {
    let cancelled = false;
    fetchPermissionsMe()
      .then((data) => {
        if (cancelled) return;
        setPermissions(data.permissions ?? []);
        setIsAdmin(Boolean(data.is_admin));
        const email = data.email ?? "";
        const fullName = data.full_name ?? "";
        setMe({
          fullName,
          deptName: data.dept_name ?? "",
          avatarChar: [...(fullName || email)][0] ?? "",
          userId: data.user_id ?? "",
        });
      })
      .catch(() => {
        if (!cancelled) setPermissions([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const loading = permissions === null;
  const can = (permission: string): boolean => {
    if (loading) return true; // fail-open：加载中先渲染
    if (isAdmin || permissions!.includes("*")) return true;
    return permissions!.includes(permission);
  };

  return { can, isAdmin, loading, me };
}
