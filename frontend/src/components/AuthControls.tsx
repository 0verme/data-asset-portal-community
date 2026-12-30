// Copyright 2025 Jearhe
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

import React from "react";
import { useTranslation } from "react-i18next";

import type { AuthSession } from "../api/auth.ts";
import {
  AUTH_MODE,
  getMockHint,
  GUEST_AUTH,
  type LoginOptions,
} from "../auth.ts";
import { Icon, initial } from "./ui.tsx";
import { useAccountPanel } from "./app/SessionLibrary.tsx";
import { BrandLogo } from "./BrandLogo.tsx";
import { Button, IconButton } from "../ui/index.ts";
import { cycleModalTab, useModalOpener } from "../ui/modalFocus.ts";

function getSafeDisplayName(auth: AuthSession): string {
  const user = String(auth.user || "").trim();
  const name = String(auth.name || "").trim();
  if (user && !/^\?+$/.test(user)) return user;
  if (name && !/^\?+$/.test(name) && name !== "管理员") return name;
  return "admin";
}

export interface AuthContextValue {
  auth: AuthSession;
  can: (permission: string) => boolean;
  canEdit: boolean;
  requireLogin: (action?: () => void, permission?: string) => boolean;
  logout: () => Promise<void>;
  revalidateSession: (signal: AbortSignal, onChange: () => void) => Promise<void>;
}

export const AuthContext = React.createContext<AuthContextValue>({
  auth: GUEST_AUTH,
  can: () => false,
  canEdit: false,
  requireLogin: () => false,
  logout: async () => {},
  revalidateSession: async () => {},
});

export function useAuth(): AuthContextValue {
  return React.useContext(AuthContext);
}

export interface LoginModalProps {
  open: boolean;
  busy: boolean;
  error: string;
  branding: { logoUrl: string; displayName: string; hint: string };
  onClose: () => void;
  onSubmit: (credentials: LoginOptions) => void | Promise<unknown>;
}

export function LoginModal({
  open,
  busy,
  error,
  branding,
  onClose,
  onSubmit,
}: LoginModalProps) {
  const { t } = useTranslation("auth");
  const { t: tCommon } = useTranslation("common");
  const [user, setUser] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [remember, setRemember] = React.useState(true);
  const [showPassword, setShowPassword] = React.useState(false);
  const dialogRef = React.useRef<HTMLDivElement>(null);
  const openerRef = useModalOpener(open, dialogRef);
  const dismiss = React.useCallback(() => {
    if (busy) return;
    onClose();
    if (openerRef.current?.isConnected) openerRef.current.focus({ preventScroll: true });
  }, [busy, onClose, openerRef]);

  React.useEffect(() => {
    if (!open) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return;
      if (event.key === "Escape") dismiss();
      if (event.key === "Tab" && dialogRef.current) cycleModalTab(event, dialogRef.current);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [dismiss, open]);

  React.useEffect(() => {
    if (!open) {
      setPassword("");
      setShowPassword(false);
    }
  }, [open]);

  if (!open) return null;

  const submit = () => {
    if (busy) return;
    void onSubmit({
      username: user.trim(),
      password,
      remember,
    });
  };

  const onKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter" && !event.nativeEvent.isComposing && !event.repeat) submit();
  };

  return (
    <div className="login-mask" onMouseDown={(event) => {
      event.preventDefault();
      dismiss();
    }}>
      <div
        ref={dialogRef}
        className="login-card"
        onFocus={(event) => {
          const card = event.currentTarget;
          if (card.scrollHeight > card.clientHeight) event.target.scrollIntoView({ block: "nearest" });
        }}
        onMouseDown={(event) => event.stopPropagation()}
        role="dialog"
        aria-modal="true"
        aria-labelledby="auth-dialog-title"
      >
        <button
          className="login-x"
          onClick={dismiss}
          title={t("close")}
          disabled={busy}
        >
          <Icon name="close" size={16} />
        </button>
        <div className="login-brand">
          <div className="brand-mark auth-brand-mark">
            <BrandLogo src={branding.logoUrl} alt={branding.displayName} />
          </div>
          <div>
            <div className="lb-name">{branding.displayName}</div>
            <div className="lb-sub">{tCommon("app.brandTagline")}</div>
          </div>
        </div>
        <h2 className="login-title" id="auth-dialog-title">{t("dialogTitle")}</h2>
        <p className="login-desc">{branding.hint}</p>
        <label className="login-field">
          <span className="lf-label">{t("username")}</span>
          <span className="lf-input">
            <Icon name="user" size={16} />
            <input
              autoFocus
              value={user}
              onChange={(event) => setUser(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder={t("usernamePlaceholder")}
              autoComplete="username"
            />
          </span>
        </label>
        <label className="login-field">
          <span className="lf-label">{t("password")}</span>
          <span className={"lf-input" + (error ? " err" : "")}>
            <Icon name="key" size={16} />
            <input
              type={showPassword ? "text" : "password"}
              aria-describedby={error ? "login-error" : undefined}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder={t("passwordPlaceholder")}
              autoComplete="current-password"
            />
            <button
              type="button"
              className="lf-eye"
              aria-label={showPassword ? t("hidePassword") : t("showPassword")}
              onClick={() => setShowPassword((value) => !value)}
              title={showPassword ? t("hidePassword") : t("showPassword")}
            >
              <Icon name={showPassword ? "eyeoff" : "eye"} size={16} />
            </button>
          </span>
        </label>
        <div className="login-row">
          <label className="remember">
            <input
              type="checkbox"
              checked={remember}
              onChange={(event) => setRemember(event.target.checked)}
            />
            <span className="rm-box">
              <Icon name="check" size={12} />
            </span>
            {t("remember")}
          </label>
          <span className="login-demo">
            {AUTH_MODE === "mock" ? (
              <>
                {t("demo")} <code>{getMockHint()}</code>
              </>
            ) : (
              <code>{t("remoteMode")}</code>
            )}
          </span>
        </div>
        {error ? (
          <div className="login-err" role="alert" id="login-error">
            <Icon name="info" size={14} />
            {error}
          </div>
        ) : null}
        <button
          className={"login-btn" + (busy ? " busy" : "")}
          onClick={submit}
          disabled={busy}
        >
          {busy ? (
            <span className="spin"></span>
          ) : (
            <Icon name="key" size={16} />
          )}
          {busy ? t("loginBusy") : t("login")}
        </button>
        <button className="login-guest" onClick={dismiss} disabled={busy}>
          {t("skipLogin")}
          <Icon name="arrow" size={14} />
        </button>
      </div>
    </div>
  );
}

export interface AuthBarProps {
  auth: AuthSession;
  authReady?: boolean;
  onLogin: () => void;
  onLogout: () => void | Promise<unknown>;
}

export function AuthBar({ auth, authReady = true, onLogin, onLogout }: AuthBarProps) {
  const { t } = useTranslation("auth");
  const displayName = getSafeDisplayName(auth);
  const openAccount = useAccountPanel();

  if (!authReady && !auth.user) {
    return (
      <div className="authbar" aria-busy="true" data-auth-loading="true">
        <span className="authbar-skeleton" aria-hidden="true" />
      </div>
    );
  }

  if (!auth.user) {
    return (
      <div className="authbar">
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="login-cta"
          onClick={onLogin}
          aria-label={t("login")}
        >
          <Icon name="login" size={15} />
          <span className="login-cta-label">{t("login")}</span>
        </Button>
      </div>
    );
  }

  return (
    <div className="authbar">
      <Button type="button" variant="tertiary" size="sm" className="user-chip" onClick={openAccount}
        disabled={!openAccount} aria-label={displayName} aria-haspopup="dialog">
        <span className="uc-av">{initial(displayName)}</span>
        <span className="uc-name">{displayName}</span>
      </Button>
      <IconButton
        type="button"
        variant="tertiary"
        size="sm"
        className="logout-btn"
        aria-label={t("logout")}
        icon={<Icon name="logout" size={15} />}
        onClick={() => void onLogout()}
      />
    </div>
  );
}
