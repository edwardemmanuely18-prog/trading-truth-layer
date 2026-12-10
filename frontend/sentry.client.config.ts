import * as Sentry from "@sentry/nextjs";
import { redactSentryBreadcrumb, redactSentryEvent } from "./src/lib/sentry-redaction";

Sentry.init({
  dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
  tracesSampleRate: 1.0,
  beforeSend: redactSentryEvent,
  beforeSendTransaction: redactSentryEvent,
  beforeBreadcrumb: redactSentryBreadcrumb,

  // Session Replay is intentionally disabled until its navigation/network
  // recording pipeline can prove it never captures pre-scrub invitation fragments.
  replaysSessionSampleRate: 0,
  replaysOnErrorSampleRate: 0,
});
