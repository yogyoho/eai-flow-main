"use client";

import { ThemeProvider as NextThemesProvider } from "next-themes";

// EAI-CUSTOM (2026-12-04, 用户裁决): dev-only console filter for the known
// next-themes anti-FOUC script warning (bug-1091, see comment below). The
// original doctrine was "ignore the noise"; the user opted to suppress it
// instead. Exact-message match only — every other console.error passes
// through untouched, and the theme's SSR-executed script is unaffected
// (this only quiets the client-render warning; it changes no behavior).
if (process.env.NODE_ENV === "development" && typeof window !== "undefined") {
  const rawConsoleError = console.error.bind(console);
  console.error = (...args: unknown[]) => {
    if (
      typeof args[0] === "string" &&
      args[0].includes("Encountered a script tag while rendering React component")
    ) {
      return;
    }
    rawConsoleError(...args);
  };
}

export function ThemeProvider({
  children,
  ...props
}: React.ComponentProps<typeof NextThemesProvider>) {
  // EAI-CUSTOM: 不强制首页 dark。上游 forcedTheme={"/" ? "dark"} 是为上游暗色 landing 设计的;
  // EAI 的 landing-new 支持明暗双主题,须跟随 /settings 基本设置里用户选择的主题。
  // 2026-07-19 上游同步曾回退此改动导致首页强制 dark(与 light 设置不符),勿再回退。
  //
  // EAI-CUSTOM: console 报 "Encountered a script tag while rendering React component" 为已知
  // dev-only 噪音(bug-1091):next-themes 0.4.6 在 Provider 树内渲染防 FOUC 内联 <script>,
  // Next 16.2.6 打包的 react-dom 19.3.0-canary 新增此警告(宿主 react-dom 19.2.4 与生产构建
  // 均无)。主题功能正常;2026-12-04 起由上方 dev console filter 精确消音(用户裁决),
  // 主题渲染逻辑本身仍保持零改动、依赖仍不升级。
  return (
    <NextThemesProvider {...props} forcedTheme={undefined}>
      {children}
    </NextThemesProvider>
  );
}
