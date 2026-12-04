import "@/styles/globals.css";
// EAI-CUSTOM: 独立样式覆盖文件（修复全局偶发黑边框，bug-264/bug-310）。
// globals.css 是上游维护文件，会被 upstream sync 周期性重置（其内的 var(--border)
// fallback 每次 sync 都被抹掉 → 黑边框复发，这正是“一直没彻底解决”的根因）。
// eai-overrides.css 在上游 tree 之外，sync 永不触碰；须排在 globals.css 之后，
// 靠源序优先覆盖 base 层的 var(--border) fallback。上游同步后务必 grep 本行是否还在。
import "@/styles/eai-overrides.css";
import "katex/dist/katex.min.css";

import { type Metadata } from "next";
import localFont from "next/font/local";

import { BRAND_NAME } from "@/brand";
import { ChunkErrorHandler } from "@/components/chunk-error-handler";
import { ThemeProvider } from "@/components/theme-provider";
import { ArtifactDraftsProvider } from "@/core/artifacts/draft-context";
import { AuthProvider as CoreAuthProvider } from "@/core/auth/AuthProvider";
import { getServerSideUser } from "@/core/auth/server";
import { assertNever, type User } from "@/core/auth/types";
import { I18nProvider } from "@/core/i18n/context";
import { detectLocaleServer } from "@/core/i18n/server";
import { AuthProvider } from "@/extensions/hooks/useAuth";
import { LicenseShell } from "@/extensions/license/LicenseShell";
// EAI-CUSTOM: 按客户品牌化（构建期注入，见 brand.ts）

const newsreader = localFont({
  src: [
    {
      path: "./fonts/newsreader-latin.woff2",
      weight: "400 600",
      style: "normal",
    },
    {
      path: "./fonts/newsreader-italic-latin.woff2",
      weight: "400 600",
      style: "italic",
    },
  ],
  variable: "--font-landing-serif",
  display: "swap",
  preload: false,
});

const dmSans = localFont({
  src: "./fonts/dm-sans-latin.woff2",
  weight: "400 700",
  style: "normal",
  variable: "--font-landing-sans",
  display: "swap",
  preload: false,
});

const jetbrainsMono = localFont({
  src: "./fonts/jetbrains-mono-latin.woff2",
  weight: "400 600",
  style: "normal",
  variable: "--font-mono",
  fallback: [
    "ui-monospace",
    "SFMono-Regular",
    "Menlo",
    "Monaco",
    "Consolas",
    "Liberation Mono",
    "Courier New",
    "monospace",
  ],
  adjustFontFallback: false,
  display: "swap",
  preload: false,
});

export const metadata: Metadata = {
  title: BRAND_NAME,
  description: "A LangChain-based framework for building super agents.",
};

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  const locale = await detectLocaleServer();
  const authResult = await getServerSideUser();

  let initialUser: User | null = null;
  switch (authResult.tag) {
    case "authenticated":
    case "needs_setup":
      initialUser = authResult.user;
      break;
    case "system_setup_required":
    case "unauthenticated":
    case "account_disabled":
    case "gateway_unavailable":
      initialUser = null;
      break;
    case "config_error":
      throw new Error(authResult.message);
    default:
      assertNever(authResult);
  }

  return (
<html
      lang={locale}
      className={`${newsreader.variable} ${dmSans.variable} ${jetbrainsMono.variable}`}
      suppressContentEditableWarning
      suppressHydrationWarning
    >
      <body>
        <ChunkErrorHandler />
        <ThemeProvider attribute="class" enableSystem disableTransitionOnChange>
          <ArtifactDraftsProvider>
            <I18nProvider initialLocale={locale}>
              <AuthProvider>
                <CoreAuthProvider initialUser={initialUser}>
                  <LicenseShell>{children}</LicenseShell>
                </CoreAuthProvider>
              </AuthProvider>
            </I18nProvider>
          </ArtifactDraftsProvider>
        </ThemeProvider>
      </body>
    </html>
  );
}
