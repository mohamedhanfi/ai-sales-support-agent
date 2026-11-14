"use client";

import type { ReactNode } from "react";

const INLINE_PATTERN =
  /(\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*|https?:\/\/[^\s]+)/g;

function splitTrailingPunctuation(value: string): [string, string] {
  const match = value.match(/^(.*?)([.,،!?;:]+)$/);
  return match ? [match[1], match[2]] : [value, ""];
}

function renderLink(url: string, key: string): ReactNode {
  return (
    <a
      key={key}
      href={url}
      target="_blank"
      rel="noreferrer noopener"
      className="text-accent underline decoration-accent/40 underline-offset-2 break-all"
      dir="ltr"
    >
      {url}
    </a>
  );
}

function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  const pattern = new RegExp(INLINE_PATTERN);

  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${match.index}-${token.slice(0, 12)}`;

    if (token.startsWith("[")) {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (link) {
        nodes.push(
          <a
            key={key}
            href={link[2]}
            target="_blank"
            rel="noreferrer noopener"
            className="text-accent underline decoration-accent/40 underline-offset-2 break-all"
          >
            {link[1]}
          </a>,
        );
      } else {
        nodes.push(token);
      }
    } else if (token.startsWith("**")) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else {
      const [url, trailing] = splitTrailingPunctuation(token);
      nodes.push(renderLink(url, key));
      if (trailing) {
        nodes.push(trailing);
      }
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function isTableSeparator(line: string): boolean {
  if (!line.startsWith("|")) {
    return false;
  }
  const cells = line
    .split("|")
    .map((cell) => cell.trim())
    .filter(Boolean);
  return cells.length > 0 && cells.every((cell) => /^:?-{2,}:?$/.test(cell));
}

/**
 * Render a chat reply as readable blocks.
 *
 * The model is instructed to avoid Markdown tables, but this component also
 * degrades any table it still emits into one readable line per row and renders
 * bold text, Markdown links and bare URLs safely.
 */
export function MessageText({ text }: { text: string }) {
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];

  const flushBullets = () => {
    if (bullets.length === 0) {
      return;
    }
    blocks.push(
      <ul key={`ul-${blocks.length}`} className="list-disc space-y-1 ps-4">
        {bullets.map((item, index) => (
          <li key={`li-${blocks.length}-${index}`}>{renderInline(item)}</li>
        ))}
      </ul>,
    );
    bullets = [];
  };

  lines.forEach((raw, index) => {
    const line = raw.trim();
    if (!line) {
      flushBullets();
      return;
    }
    if (isTableSeparator(line)) {
      return;
    }
    if (line.startsWith("|") && line.includes("|")) {
      flushBullets();
      const cells = line
        .split("|")
        .map((cell) => cell.trim())
        .filter(Boolean);
      if (cells.length > 0) {
        blocks.push(
          <p key={`table-${index}`} className="leading-relaxed">
            {cells.map((cell, cellIndex) => (
              <span key={`cell-${index}-${cellIndex}`}>
                {cellIndex > 0 ? " · " : null}
                {renderInline(cell)}
              </span>
            ))}
          </p>,
        );
      }
      return;
    }
    const bullet = line.match(/^(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (bullet) {
      bullets.push(bullet[1]);
      return;
    }
    flushBullets();
    blocks.push(
      <p key={`p-${index}`} className="leading-relaxed">
        {renderInline(line)}
      </p>,
    );
  });

  flushBullets();

  return (
    <div dir="auto" className="space-y-1.5 break-words">
      {blocks}
    </div>
  );
}
