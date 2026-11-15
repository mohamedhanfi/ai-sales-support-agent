"use client";

/**
 * Render a chat reply as plain text.
 *
 * Replies are sanitized before they leave the backend, so the playground shows
 * the exact line blocks the customer would see: `white-space: pre-wrap`, one
 * auto-directional block per line, and no Markdown interpretation.
 */
export function MessageText({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");

  return (
    <div className="space-y-1 break-words whitespace-pre-wrap" dir="auto">
      {lines.map((line, index) =>
        line.trim() ? (
          <p key={index} className="leading-relaxed">
            {line}
          </p>
        ) : (
          <div key={index} className="h-2" aria-hidden="true" />
        ),
      )}
    </div>
  );
}
