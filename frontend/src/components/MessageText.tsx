"use client";

/**
 * Render a chat reply as plain text with clickable product links.
 *
 * Replies are sanitized before they leave the backend. URLs are linkified so
 * long product links stay readable instead of wrapping as raw text; no
 * Markdown interpretation happens here.
 */
export function MessageText({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");

  return (
    <div className="space-y-1 break-words whitespace-pre-wrap" dir="auto">
      {lines.map((line, index) => {
        if (!line.trim()) {
          return <div key={index} className="h-2" aria-hidden="true" />;
        }
        const parts = line.split(/(https?:\/\/[^\s]+)/g);
        return (
          <p key={index} className="leading-relaxed">
            {parts.map((part, partIndex) =>
              /^https?:\/\//.test(part) ? (
                <a
                  key={partIndex}
                  href={part}
                  target="_blank"
                  rel="noreferrer"
                  className="break-all font-medium text-accent underline decoration-accent/40 underline-offset-2 hover:decoration-accent"
                >
                  {part}
                </a>
              ) : (
                <span key={partIndex}>{part}</span>
              ),
            )}
          </p>
        );
      })}
    </div>
  );
}
