import type { LibraryItem } from "@/lib/library/items";

const STATUS_LABELS: Record<LibraryItem["status"], string> = {
  pending: "Waiting for your PC",
  processing: "Processing…",
  done: "Ready",
  failed: "Failed",
};

interface ItemCardProps {
  item: LibraryItem;
  retrying: boolean;
  onRetry: (id: string) => void;
}

/** One saved link: what Kura learned about it, or why it failed. */
export function ItemCard({ item, retrying, onRetry }: ItemCardProps) {
  return (
    <li className="flex gap-3 border-b border-neutral-700 py-3">
      {item.thumbnail_url && (
        // Thumbnails come from any site until they are re-hosted (phase 1 leaves them remote).
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={item.thumbnail_url}
          alt=""
          className="h-16 w-24 shrink-0 object-cover"
          loading="lazy"
          referrerPolicy="no-referrer"
        />
      )}
      <div className="flex min-w-0 flex-col gap-1">
        <a href={item.url} target="_blank" rel="noreferrer noopener" className="font-medium underline">
          {item.title || item.canonical_url}
        </a>
        <p className="text-sm text-neutral-400">
          {item.source} · {STATUS_LABELS[item.status]}
          {item.content_type && ` · ${item.content_type}`}
        </p>
        {item.summary && <p className="text-sm">{item.summary}</p>}
        {item.tags.length > 0 && <p className="text-sm text-neutral-400">{item.tags.map((tag) => `#${tag}`).join(" ")}</p>}
        {item.status === "failed" && (
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-red-400">{item.last_error ?? "Something went wrong."}</span>
            <button type="button" className="underline" disabled={retrying} onClick={() => onRetry(item.id)}>
              {retrying ? "Retrying…" : "Retry"}
            </button>
          </p>
        )}
      </div>
    </li>
  );
}
