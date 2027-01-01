import React, { useEffect, useState } from "react";
import { AppDialog } from "../../core/AppDialog";
import { useAuthStore } from "./authStore";

export const AuthDialog: React.FC = () => {
  const open = useAuthStore((s) => s.authDialogOpen);
  const setOpen = useAuthStore((s) => s.setAuthDialogOpen);
  const login = useAuthStore((s) => s.login);
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(false);
  const [error, setError] = useState("");

  return (
    <AppDialog id="auth-dialog" open={open} onClose={() => setOpen(false)}>
      <form
        className="dialog-form"
        onSubmit={async (e) => {
          e.preventDefault();
          try {
            await login(password, remember);
            setPassword("");
            setError("");
          } catch (err) {
            setError(err instanceof Error ? err.message : "Invalid password");
          }
        }}
      >
        <h2>Admin Sign In</h2>
        <label htmlFor="admin-password-input">Password</label>
        <input
          id="admin-password-input"
          type="password"
          className="control"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
        />
        <label className="checkbox-label">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Remember this browser for 30 days
        </label>
        {error && <p className="error-text">{error}</p>}
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={() => setOpen(false)}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary">
            Sign In
          </button>
        </div>
      </form>
    </AppDialog>
  );
};

export const UsernameDialog: React.FC = () => {
  const open = useAuthStore((s) => s.usernameDialogOpen);
  const listenerName = useAuthStore((s) => s.listenerName);
  const setOpen = useAuthStore((s) => s.setUsernameDialogOpen);
  const setListenerName = useAuthStore((s) => s.setListenerName);
  const [name, setName] = useState(listenerName);

  useEffect(() => {
    setName(listenerName);
  }, [listenerName, open]);

  return (
    <AppDialog id="username-dialog" className="username-dialog" open={open} onClose={() => setOpen(false)}>
      <form
        className="dialog-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (name.trim()) setListenerName(name);
        }}
      >
        <h2>Welcome to Taranga</h2>
        <p className="status-inline">Enter your name to continue listening.</p>
        <label htmlFor="username-input">Your name</label>
        <input
          id="username-input"
          type="text"
          className="control"
          maxLength={80}
          placeholder="e.g. Ramesh"
          value={name}
          onChange={(e) => setName(e.target.value)}
          required
        />
        <div className="dialog-actions">
          <button type="button" className="btn" onClick={() => setOpen(false)}>
            Cancel
          </button>
          <button type="submit" className="btn btn-primary">
            Continue
          </button>
        </div>
      </form>
    </AppDialog>
  );
};

export const NowPlayingDialog: React.FC = () => {
  const open = useAuthStore((s) => s.nowPlayingDialogOpen);
  const data = useAuthStore((s) => s.nowPlayingData);
  const setOpen = useAuthStore((s) => s.setNowPlayingDialogOpen);
  const refresh = useAuthStore((s) => s.refreshNowPlaying);

  useEffect(() => {
    if (open) void refresh();
  }, [open, refresh]);

  return (
    <AppDialog id="now-playing-dialog" open={open} onClose={() => setOpen(false)}>
      <div className="dialog-header">
        <h2>Now Playing &amp; Listeners</h2>
        <button type="button" className="btn" onClick={() => setOpen(false)}>
          Close
        </button>
      </div>
      <pre className="transcript-text-container">{JSON.stringify(data || {}, null, 2)}</pre>
    </AppDialog>
  );
};

export const ShortcutsDialog: React.FC<{ open: boolean; onClose: () => void }> = ({ open, onClose }) => {
  return (
    <AppDialog id="shortcuts-dialog" className="shortcuts-dialog" open={open} onClose={onClose}>
      <div className="dialog-header">
        <h2>Keyboard Shortcuts</h2>
        <button type="button" className="btn" onClick={onClose}>
          Close
        </button>
      </div>
      <dl className="shortcuts-list">
        <div className="shortcut-row"><dt><kbd>Space</kbd> / <kbd>K</kbd></dt><dd>Play / Pause</dd></div>
        <div className="shortcut-row"><dt><kbd>←</kbd> / <kbd>J</kbd></dt><dd>Rewind</dd></div>
        <div className="shortcut-row"><dt><kbd>→</kbd> / <kbd>L</kbd></dt><dd>Forward</dd></div>
        <div className="shortcut-row"><dt><kbd>,</kbd> / <kbd>.</kbd></dt><dd>Previous / Next track</dd></div>
        <div className="shortcut-row"><dt><kbd>[</kbd> / <kbd>]</kbd></dt><dd>Decrease / Increase speed</dd></div>
        <div className="shortcut-row"><dt><kbd>0</kbd></dt><dd>Reset speed to 1×</dd></div>
        <div className="shortcut-row"><dt><kbd>A</kbd></dt><dd>Toggle catch-up auto-play</dd></div>
        <div className="shortcut-row"><dt><kbd>S</kbd></dt><dd>Cycle sleep timer</dd></div>
        <div className="shortcut-row"><dt><kbd>/</kbd></dt><dd>Open unified search</dd></div>
        <div className="shortcut-row"><dt><kbd>C</kbd> / <kbd>D</kbd></dt><dd>Station / Date picker</dd></div>
        <div className="shortcut-row"><dt><kbd>R</kbd></dt><dd>Toggle Live Radio</dd></div>
        <div className="shortcut-row"><dt><kbd>N</kbd> / <kbd>H</kbd></dt><dd>What&apos;s On Now / Recently Played</dd></div>
        <div className="shortcut-row"><dt><kbd>1</kbd>–<kbd>4</kbd></dt><dd>Schedule / Favorites / Regulars / Tags</dd></div>
        <div className="shortcut-row"><dt><kbd>?</kbd></dt><dd>Show / Hide shortcuts</dd></div>
      </dl>
    </AppDialog>
  );
};
