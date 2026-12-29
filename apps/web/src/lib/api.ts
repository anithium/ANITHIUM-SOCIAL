const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8001").replace(/\/$/, "");

export type User = {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
};

export type Workspace = {
  id: string;
  name: string;
  slug: string;
  owner_id: string;
  require_post_approval?: boolean;
};

export type PostTarget = {
  social_account_id: string;
  platform: string;
  account_name: string;
};

export type Post = {
  id: string;
  workspace_id: string;
  created_by: string;
  caption: string;
  status: string;
  scheduled_at: string | null;
  timezone: string;
  published_at: string | null;
  approval_status: string;
  submitted_at: string | null;
  reviewed_at: string | null;
  review_comment: string | null;
  targets?: PostTarget[];
  created_at: string;
  updated_at: string;
};

export type MediaAsset = {
  id: string;
  workspace_id: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
  content_url: string;
};

export type PostMedia = {
  id: string;
  media_asset_id: string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  position: number;
  content_url: string;
};

export type SessionResponse = {
  user: User;
};

function formatApiErrorDetail(detail: unknown): string {
  if (typeof detail === "string" && detail.trim()) return detail;

  if (Array.isArray(detail)) {
    const messages = detail.map((item: unknown) => {
      if (!item || typeof item !== "object") return "";
      const issue = item as { loc?: unknown[]; msg?: unknown };
      const location = Array.isArray(issue.loc)
        ? issue.loc.filter((part) => part !== "body").join(".")
        : "";
      const message = typeof issue.msg === "string" ? issue.msg : "Invalid value";
      return location ? `${location}: ${message}` : message;
    }).filter(Boolean);
    if (messages.length) return messages.join("; ");
  }

  if (detail && typeof detail === "object") {
    const value = detail as { message?: unknown; error?: unknown };
    if (typeof value.message === "string") return value.message;
    if (typeof value.error === "string") return value.error;
  }

  return "The request could not be completed. Please check your input and try again.";
}

let refreshInFlight: Promise<boolean> | null = null;

async function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = fetch(API_URL + "/api/v1/auth/refresh", {
      method: "POST",
      credentials: "include",
    }).then((response) => response.ok).catch(() => false).finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

export async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  let response = await fetch(`${API_URL}/api/v1${path}`, {
    ...init,
    credentials: "include",
    headers,
  });

  const canRefresh = response.status === 401
    && path !== "/auth/login"
    && path !== "/auth/register"
    && path !== "/auth/refresh";

  if (canRefresh && await refreshSession()) {
    response = await fetch(`${API_URL}/api/v1${path}`, {
      ...init,
      credentials: "include",
      headers,
    });
  }

  if (!response.ok) {
    let message = "Something went wrong. Please try again.";
    try {
      const body = await response.json();
      message = formatApiErrorDetail(body.detail);
    } catch {
      // Keep the fallback for non-JSON server errors.
    }
    throw new Error(message);
  }

  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}
