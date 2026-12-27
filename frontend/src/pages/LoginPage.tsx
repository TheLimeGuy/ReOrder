import { FormEvent, useEffect, useRef, useState } from "react";
import { Alert, Button, Card, Label, Spinner, TextInput } from "flowbite-react";
import { useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";

export function getSafeRedirectTarget(state: unknown): string {
  if (!state || typeof state !== "object" || !("from" in state)) {
    return "/";
  }
  const raw = (state as { from?: unknown }).from;
  if (
    typeof raw === "string" &&
    raw.startsWith("/") &&
    !raw.startsWith("//") &&
    !raw.includes("\\") &&
    !raw.startsWith("/login")
  ) {
    return raw;
  }
  return "/";
}

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const usernameInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    usernameInputRef.current?.focus();
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitting) return;

    const cleanUsername = username.trim();
    if (!cleanUsername || !password) {
      setError("Username and password are required.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await login(cleanUsername, password);
      const target = getSafeRedirectTarget(location.state);
      navigate(target, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-gray-50 px-4 py-8 dark:bg-black">
      <Card className="w-full max-w-md">
        <div className="space-y-1">
          <h1 className="text-xl font-bold tracking-tight text-gray-900 dark:text-neutral-100">
            Sign in to ReOrder
          </h1>
          <p className="text-sm text-gray-600 dark:text-neutral-400">
            Enter your staff credentials to access stock reorder, cart, and order tracking.
          </p>
        </div>

        {error && (
          <Alert color="failure" onDismiss={() => setError(null)}>
            {error}
          </Alert>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
          <div>
            <Label htmlFor="login-username" className="mb-1.5 block">
              Username
            </Label>
            <TextInput
              ref={usernameInputRef}
              id="login-username"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Enter your username"
              autoComplete="username"
              required
              disabled={submitting}
            />
          </div>

          <div>
            <Label htmlFor="login-password" className="mb-1.5 block">
              Password
            </Label>
            <TextInput
              id="login-password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Enter your password"
              autoComplete="current-password"
              required
              disabled={submitting}
            />
          </div>

          <Button type="submit" color="blue" className="w-full" disabled={submitting}>
            {submitting ? (
              <span className="inline-flex items-center gap-2">
                <Spinner size="sm" />
                <span>Signing in...</span>
              </span>
            ) : (
              "Sign in"
            )}
          </Button>
        </form>
      </Card>
    </main>
  );
}
