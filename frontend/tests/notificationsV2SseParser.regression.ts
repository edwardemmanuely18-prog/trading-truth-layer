import { parseNotificationSseFrame, readNotificationSseStream } from "../src/lib/notifications-v2-sse";

function assertEqual(actual: unknown, expected: unknown, label: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) {
    throw new Error(`${label}: expected ${JSON.stringify(expected)}, received ${JSON.stringify(actual)}`);
  }
}

const ready = parseNotificationSseFrame("id: eyJjdXJzb3IiOjF9\nevent: ready\ndata: {}\n\n");
assertEqual(ready, { type: "ready", cursor: "eyJjdXJzb3IiOjF9" }, "ready frame");

const notification = parseNotificationSseFrame(
  'id: cursor-2\nevent: notification\ndata: {"notification_id":"11111111-1111-4111-8111-111111111111","created_at":"2026-11-28T17:00:00+00:00"}\n\n',
);
assertEqual(notification, {
  type: "notification",
  cursor: "cursor-2",
  notification_id: "11111111-1111-4111-8111-111111111111",
  created_at: "2026-11-28T17:00:00+00:00",
}, "notification frame");
assertEqual(parseNotificationSseFrame(": heartbeat\n\n"), null, "heartbeat frame");
assertEqual(parseNotificationSseFrame("event: notification\ndata: {}\n\n"), null, "missing cursor");
assertEqual(
  parseNotificationSseFrame('event: notification\nid: x\ndata: {"notification_id":"x","created_at":"bad"}\n\n'),
  null,
  "invalid timestamp",
);

async function verifyFragmentedStream(): Promise<void> {
  const encoder = new TextEncoder();
  const chunks = [
    "id: cursor-3\nevent: notification\ndata: {\"notification_id\":\"22222222-2222-4222-8222-222222222222\",",
    "\"created_at\":\"2026-11-28T17:01:00+00:00\"}\n\n",
  ];
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  const received: unknown[] = [];
  await readNotificationSseStream(
    new Response(body, { headers: { "Content-Type": "text/event-stream" } }),
    (message) => received.push(message),
  );
  assertEqual(received, [{
    type: "notification",
    cursor: "cursor-3",
    notification_id: "22222222-2222-4222-8222-222222222222",
    created_at: "2026-11-28T17:01:00+00:00",
  }], "fragmented stream frame");
}

void verifyFragmentedStream().then(() => {
  console.log("Notifications V2 SSE parser and fragmented-stream regression checks passed.");
});
