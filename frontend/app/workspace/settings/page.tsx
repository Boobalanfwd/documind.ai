"use client";

import { Bell, KeyRound, LockKeyhole, ShieldCheck, UserRound } from "lucide-react";
import { Card } from "@/components/ui/card";
import { ThemeToggle } from "@/components/ui/theme-toggle";
import { useAuth } from "@/features/auth/auth-provider";

export default function SettingsPage() {
  const { user, activeWorkspace } = useAuth();
  return (
    <div className="page-content settings-page">
      <div className="page-heading">
        <div>
          <p className="eyebrow">PREFERENCES & ACCESS</p>
          <h1>Settings</h1>
          <p className="muted">Manage your profile and workspace experience.</p>
        </div>
      </div>
      <Card className="settings-card">
        <div className="settings-section">
          <div className="settings-section-icon">
            <UserRound size={18} />
          </div>
          <div className="settings-copy">
            <h2>Profile</h2>
            <p>Your signed-in account</p>
          </div>
        </div>
        <div className="settings-row">
          <span>Email address</span>
          <strong>{user?.email}</strong>
        </div>
        <div className="settings-row">
          <span>Workspace</span>
          <strong>{activeWorkspace?.name ?? "—"}</strong>
        </div>
        <div className="settings-row">
          <span>Membership</span>
          <strong>{activeWorkspace?.role ?? "Member"}</strong>
        </div>
      </Card>
      <Card className="settings-card">
        <div className="settings-section">
          <div className="settings-section-icon">
            <Bell size={18} />
          </div>
          <div className="settings-copy">
            <h2>Appearance</h2>
            <p>Choose a comfortable reading theme.</p>
          </div>
          <ThemeToggle />
        </div>
        <div className="settings-row">
          <span>Light or dark mode</span>
          <span className="muted">Saved on this device</span>
        </div>
      </Card>
      <Card className="settings-card">
        <div className="settings-section">
          <div className="settings-section-icon">
            <LockKeyhole size={18} />
          </div>
          <div className="settings-copy">
            <h2>Security & privacy</h2>
            <p>Your workspace content is only accessible to its members.</p>
          </div>
        </div>
        <div className="settings-row">
          <span>
            <ShieldCheck size={16} /> Session handling
          </span>
          <strong>HttpOnly, rotating session tokens</strong>
        </div>
        <div className="settings-row">
          <span>
            <KeyRound size={16} /> Workspace boundary
          </span>
          <strong>Server-verified membership</strong>
        </div>
      </Card>
      <div className="settings-caption">
        Password changes and workspace administration are managed by your account owner.
      </div>
    </div>
  );
}
