"use client";

// EAI-CUSTOM: dual-mode login (工号+密码 / 邮箱+验证码) → EAI auth facade.
// Upstream deer-flow's email+password /api/v1/auth/login/local remains intact.
// Merged from upstream (2f4f4d4b6, #4063 gap 3): SSR account_disabled verdict
// via AuthDisabledContext, ?error= query-param copy, parseAuthError-based
// error extraction and validated ?redirect=/?next= targets — all adapted to
// the EAI facade endpoints and EAI brand copy kept below.
// v2.3.0-dev merge: adopted upstream's SSO-after-failure hint (t.login.ssoHint,
// placed above the SSO entry) and the permissive #7488 email check on the OTP
// path. EAI-CUSTOM keeps its own isLoading/redirectTarget and skips upstream's
// sign-up + setup-probe surface, the remember-session preference, and the
// already-authenticated redirect (the extensions session can expire
// independently of the core cookie session, so /login must stay reachable for
// extensions re-login — the EAI token-scrub effect below relies on that).

import { Eye, EyeOff } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useContext, useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { AuthDisabledContext } from "@/core/auth/AuthProvider";
import { isValidEmail } from "@/core/auth/email";
import { resolveAuthNextPath } from "@/core/auth/next-path";
import { parseAuthError } from "@/core/auth/types";
import { useI18n } from "@/core/i18n/hooks";
import type { Translations } from "@/core/i18n/locales/types";

/** The message for a `?error=` code, or the generic failure. */
function loginErrorMessage(t: Translations, code: string) {
  // The code comes from the URL, so only the table's own keys name a message.
  // An inherited key such as `__proto__` or `constructor` resolves to an
  // object or a function instead. The page renders the object, and
  // `useState` calls the function as an initializer; both can crash the page.
  return Object.hasOwn(t.login.errors, code)
    ? t.login.errors[code as keyof typeof t.login.errors]
    : t.login.authFailed;
}

type LoginMode = "password" | "otp";

export default function LoginPage() {
  const { t } = useI18n();
  const searchParams = useSearchParams();

  const [mode, setMode] = useState<LoginMode>("password");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [countdown, setCountdown] = useState(0);
  const [otpSent, setOtpSent] = useState(false);
  const [hasSsoProvider, setHasSsoProvider] = useState(false);

  // Redirect target after a successful login. Two producers feed this page:
  // EAI surfaces pass ?redirect= (landing page, extensions login hook) while
  // the merged upstream auth plumbing passes ?next= (fetcher 401 interception,
  // workspace login redirect, AuthProvider bounces). Both go through the same
  // validator — only same-site relative paths survive (upstream open-redirect
  // hardening); anything else falls back to the homepage (EAI behavior).
  const redirectTarget = resolveAuthNextPath(
    searchParams.get("redirect") ?? searchParams.get("next"),
    "/",
  );

  // Extract error from query params (e.g., ?error=account_disabled from the
  // workspace layout / fetcher bounces, ?error=sso_failed from the auth
  // callback page).
  const errorParam = searchParams.get("error");
  // Direct auth-page entry with a suspended session: the (auth) layout hands
  // the SSR account_disabled verdict down through context — the only place
  // the reason is known before a (deliberately generic) login attempt.
  const ssrDisabled = useContext(AuthDisabledContext);
  const [error, setError] = useState(
    errorParam
      ? loginErrorMessage(t, errorParam)
      : ssrDisabled
        ? t.login.errors.account_disabled
        : "",
  );
  // Upstream soft hint after a failed password login when SSO is configured:
  // an SSO-only account has no local password, so the generic "wrong
  // password" may really mean "use the SSO button" — nudged without
  // confirming the account exists. EAI-CUSTOM: wired to the single OIDC
  // button (hasSsoProvider) with copy from the shared locale; upstream's
  // loading/redirectPath/registration/setup-probe state is not adopted —
  // this dual-mode page has no sign-up surface and keeps EAI's own
  // isLoading and redirectTarget (which already folds ?redirect= and ?next=).
  const [showSsoHint, setShowSsoHint] = useState(false);

  useEffect(() => {
    const params =
      typeof window !== "undefined"
        ? new URLSearchParams(window.location.search)
        : null;
    const hasRedirect = params ? (params.get("redirect") ?? params.get("next")) : null;
    if (!hasRedirect) {
      localStorage.removeItem("access_token");
      localStorage.removeItem("refresh_token");
    }
  }, []);

  useEffect(() => {
    if (countdown <= 0) return;
    const timer = setTimeout(() => setCountdown((c) => c - 1), 1000);
    return () => clearTimeout(timer);
  }, [countdown]);

  useEffect(() => {
    // EAI-CUSTOM: 仅当配置了 OIDC provider 时显示 SSO 按钮（避免未启用时的死按钮 404）
    fetch("/api/v1/auth/providers", { credentials: "include" })
      .then((r) => r.json().catch(() => ({ providers: [] })))
      .then((data) =>
        setHasSsoProvider(Array.isArray(data?.providers) && data.providers.length > 0),
      )
      .catch(() => setHasSsoProvider(false));
  }, []);

  const redirectAfterLogin = () => {
    window.location.href = redirectTarget;
  };

  // Shared non-OK response handling. The EAI facade answers with a plain
  // FastAPI string detail — keep it verbatim. Structured upstream-style
  // {code, message} payloads go through parseAuthError; account_disabled is
  // the one code with localized user-facing copy of its own (upstream
  // #4063 gap 3 — login-only mapping, and this page has no sign-up surface,
  // so no probing channel is added). A non-JSON body keeps the EAI fallback.
  const applyAuthError = (data: unknown, fallback: string) => {
    if (data === null) {
      setError(fallback);
      return;
    }
    const detail =
      typeof data === "object" && data !== null && "detail" in data
        ? (data as { detail?: unknown }).detail
        : undefined;
    if (typeof detail === "string") {
      setError(detail);
      return;
    }
    const authError = parseAuthError(data);
    setError(
      authError.code === "account_disabled"
        ? t.login.errors.account_disabled
        : authError.message,
    );
  };

  const handlePasswordLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setShowSsoHint(false);
    setIsLoading(true);
    try {
      const res = await fetch("/api/extensions/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
        credentials: "include",
      });
      if (!res.ok) {
        applyAuthError(await res.json().catch(() => null), "登录失败");
        // Upstream contract: after a failed sign-in with SSO configured,
        // surface the hint pointing at the SSO entry (no account-existence
        // confirmation — the facade's message stays deliberately generic).
        if (hasSsoProvider) {
          setShowSsoHint(true);
        }
        return;
      }
      redirectAfterLogin();
    } catch {
      setError("网络错误");
    } finally {
      setIsLoading(false);
    }
  };

  const handleSendCode = async () => {
    setError("");
    setShowSsoHint(false);
    setOtpSent(false);
    // Upstream #7488: the browser's `type="email"` rule rejects addresses the
    // backend accepts (e.g. a non-ASCII local part) — apply the permissive
    // JS check and send the trimmed address instead.
    const address = email.trim();
    if (!isValidEmail(address)) {
      setError("邮箱格式不正确");
      return;
    }
    try {
      const res = await fetch("/api/extensions/auth/otp/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: address }),
        credentials: "include",
      });
      if (!res.ok) {
        applyAuthError(await res.json().catch(() => null), "发送失败");
        return;
      }
      setOtpSent(true);
      setCountdown(60);
    } catch {
      setError("网络错误");
    }
  };

  const handleOtpLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setIsLoading(true);
    // Same permissive check as the send path; the trimmed address must match
    // the one the code was sent to.
    const address = email.trim();
    if (!isValidEmail(address)) {
      setError("邮箱格式不正确");
      return;
    }
    try {
      const res = await fetch("/api/extensions/auth/login/otp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: address, code }),
        credentials: "include",
      });
      if (!res.ok) {
        applyAuthError(await res.json().catch(() => null), "登录失败");
        return;
      }
      redirectAfterLogin();
    } catch {
      setError("网络错误");
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex w-full bg-background">
      <div className="hidden lg:flex flex-col justify-between w-1/2 p-12 text-foreground relative overflow-hidden">
        <img
          src="/leftPanel.png?v=1"
          alt=""
          className="absolute inset-0 w-full h-full object-cover object-center"
          aria-hidden
        />
        <div className="absolute inset-0 bg-black/30" />
        <div className="relative z-10 mt-32">
          <h1 className="text-[56px] font-bold mb-8 tracking-wide text-white">
            北京华宇工程Agent
          </h1>
          <h2 className="text-3xl font-medium mb-6 text-white">
            企业智能体应用平台
          </h2>
          <p className="text-xl text-white/80">
            Harness驱动的多智能体协作、多模态交互、本地知识库
          </p>
        </div>
        <div className="relative z-10 text-sm text-white/60">
          &copy; 工程有限公司 2026 v0.5
        </div>
      </div>

      <div className="flex-1 flex flex-col relative">
        <div className="absolute top-6 right-8">
          <Link href="/" className="text-muted-foreground hover:text-foreground text-sm">
            返回首页
          </Link>
        </div>

        <div className="flex-1 flex items-center justify-center p-8">
          <div className="w-full max-w-md bg-card rounded-2xl shadow-[0_8px_30px_rgb(0,0,0,0.08)] border border-border p-10">
            <div className="text-center mb-8">
              <h2 className="text-2xl font-bold text-foreground mb-2">欢迎回来</h2>
              <p className="text-muted-foreground text-sm">请输入您的账号信息登录</p>
            </div>

            <div className="grid grid-cols-2 gap-1 mb-6 p-1 bg-muted rounded-lg">
              {(["password", "otp"] as LoginMode[]).map((m) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => {
                    setMode(m);
                    setError("");
                    setShowSsoHint(false);
                  }}
                  className={`py-2 text-sm rounded-md transition-colors ${
                    mode === m ? "bg-background shadow-sm font-medium" : "text-muted-foreground"
                  }`}
                >
                  {m === "password" ? "工号+密码" : "邮箱验证码"}
                </button>
              ))}
            </div>

            {/* EAI-CUSTOM: SSO 登录入口（通用 OIDC 第三门面，仅当配置了 provider 时显示）；
                上游失败后的 SSO 提示（t.login.ssoHint）置于入口上方，「下方的选项」才指向该按钮 */}
            {showSsoHint && hasSsoProvider && (
              <p className="text-muted-foreground text-center text-sm mb-3">
                {t.login.ssoHint}
              </p>
            )}
            {hasSsoProvider && (
              <Link
                href="/api/extensions/auth/oidc/start?provider=keycloak"
                prefetch={false}
                className="mt-6 flex w-full items-center justify-center gap-2 rounded-lg border border-border py-2.5 text-sm text-muted-foreground hover:bg-muted transition-colors"
              >
                企业统一登录（SSO）
              </Link>
            )}

            {error && (
              <p className="text-destructive text-sm bg-destructive/10 rounded-lg px-3 py-2 mb-4">
                {error}
              </p>
            )}

            {mode === "password" ? (
              <form onSubmit={handlePasswordLogin} className="space-y-5">
                <div>
                  <label className="text-sm font-medium text-foreground mb-1.5 block">工号</label>
                  <Input
                    type="text"
                    placeholder="请输入工号或邮箱"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    required
                    className="h-11"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground mb-1.5 block">密码</label>
                  <div className="relative">
                    <Input
                      type={showPassword ? "text" : "password"}
                      placeholder="请输入密码"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      required
                      className="h-11 pr-10"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                      tabIndex={-1}
                    >
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>
                <Button type="submit" disabled={isLoading} className="w-full h-11 text-base">
                  {isLoading ? "登录中..." : "登录"}
                </Button>
              </form>
            ) : (
              <form onSubmit={handleOtpLogin} className="space-y-5">
                <div>
                  <label className="text-sm font-medium text-foreground mb-1.5 block">邮箱</label>
                  <Input
                    type="email"
                    placeholder="name@example.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    className="h-11"
                  />
                </div>
                <div>
                  <label className="text-sm font-medium text-foreground mb-1.5 block">验证码</label>
                  <div className="flex gap-2">
                    <Input
                      type="text"
                      inputMode="numeric"
                      maxLength={10}
                      placeholder="请输入验证码"
                      value={code}
                      onChange={(e) => setCode(e.target.value)}
                      required
                      className="h-11 flex-1"
                    />
                    <Button
                      type="button"
                      variant="outline"
                      disabled={countdown > 0}
                      onClick={handleSendCode}
                      className="h-11 w-28 shrink-0"
                    >
                      {countdown > 0 ? `${countdown}s` : otpSent ? "重新发送" : "发送验证码"}
                    </Button>
                  </div>
                </div>
                <Button type="submit" disabled={isLoading} className="w-full h-11 text-base">
                  {isLoading ? "登录中..." : "登录"}
                </Button>
              </form>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
