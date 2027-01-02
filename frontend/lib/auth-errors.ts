const EMAIL_PATTERN = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export class AuthError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export function validateEmail(email: string): string {
  if (!email.trim()) return "Please enter your email address.";
  if (!EMAIL_PATTERN.test(email.trim())) return "Please enter a valid email address.";
  return "";
}

export function authErrorMessage(status: number, body: any, retryAfter: string | null): string {
  if (status === 429) {
    const seconds = Number(retryAfter);
    if (seconds > 0) {
      const minutes = Math.ceil(seconds / 60);
      return `Too many attempts. Try again in ${minutes} minute${minutes === 1 ? "" : "s"}.`;
    }
    if (typeof body?.detail === "string") return body.detail;
    return "Too many attempts. Please wait a little and try again.";
  }
  if (typeof body?.detail === "string") return body.detail;
  if (status === 422) return "Please check the details you entered and try again.";
  if (status >= 500) return "Something went wrong on our side. Please try again in a moment.";
  return body?.error?.message || "Something went wrong. Please try again.";
}
