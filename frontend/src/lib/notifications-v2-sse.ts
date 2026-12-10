export type NotificationSseMessage =
  | { type: "ready"; cursor: string | null }
  | { type: "notification"; cursor: string; notification_id: string; created_at: string };

export function parseNotificationSseFrame(frame: string): NotificationSseMessage | null {
  let eventName = "message";
  let eventId: string | null = null;
  const dataLines: string[] = [];
  for (const line of frame.replace(/\r\n/g, "\n").replace(/\r/g, "\n").split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") eventName = value;
    else if (field === "id" && !value.includes("\u0000")) eventId = value;
    else if (field === "data") dataLines.push(value);
  }

  if (eventName === "ready") {
    return { type: "ready", cursor: eventId };
  }
  if (eventName !== "notification" || !eventId || dataLines.length === 0) return null;
  try {
    const payload = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
    if (
      typeof payload.notification_id !== "string" ||
      typeof payload.created_at !== "string" ||
      !Number.isFinite(Date.parse(payload.created_at))
    ) return null;
    return {
      type: "notification",
      cursor: eventId,
      notification_id: payload.notification_id,
      created_at: payload.created_at,
    };
  } catch {
    return null;
  }
}

export async function readNotificationSseStream(
  response: Response,
  onMessage: (message: NotificationSseMessage) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (!response.ok) throw new Error(`Notification stream returned HTTP ${response.status}.`);
  if (!response.headers.get("content-type")?.toLowerCase().includes("text/event-stream")) {
    throw new Error("Notification stream did not return text/event-stream.");
  }
  if (!response.body) throw new Error("Notification stream body is unavailable.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (!signal?.aborted) {
      const result = await reader.read();
      if (result.done) break;
      buffer += decoder.decode(result.value, { stream: true });
      buffer = buffer.replace(/\r\n/g, "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary >= 0) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const parsed = parseNotificationSseFrame(frame);
        if (parsed) onMessage(parsed);
        boundary = buffer.indexOf("\n\n");
      }
    }
    buffer += decoder.decode();
    if (buffer.trim()) {
      const parsed = parseNotificationSseFrame(buffer);
      if (parsed) onMessage(parsed);
    }
  } finally {
    reader.releaseLock();
  }
}
