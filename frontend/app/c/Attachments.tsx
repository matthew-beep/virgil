"use client";

import { useState } from "react";

import type { ShownImage } from "@/hooks/useChat";
import type { PendingImage } from "@/hooks/useAttachments";

import { Dialog, DialogBackdrop, DialogClose, DialogPopup, DialogPortal, DialogTitle } from "@/components/ui/Dialog";
import Orb from "@/components/ui/Orb";

// Images in chat (docs/specs/"Image Chat.md" §6): the composer's chips, a sent
// message's thumbnails, and the full-size view.

// The composer's images, above the text: a thumbnail, a spinner while it
// uploads, the reason when it can't be sent, and ✕ to take it off.
export function AttachmentChips({ images, onRemove }: { images: PendingImage[]; onRemove: (key: string) => void }) {
  if (!images.length) return null;
  return (
    <ul className="attach-chips" aria-label="Attached images">
      {images.map((image) => (
        <li key={image.key} className="attach-chip" data-status={image.status} title={image.error ?? image.name}>
          {/* A local object URL: next/image has nothing to optimize here. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={image.preview} alt="" />
          {image.status === "uploading" && (
            <span className="attach-chip-busy">
              <Orb kind="breathing" size={14} />
            </span>
          )}
          <span className="attach-chip-name">{image.status === "error" ? image.error : image.name}</span>
          <button type="button" className="attach-chip-remove" aria-label={`Remove ${image.name}`} onClick={() => onRemove(image.key)}>
            ✕
          </button>
        </li>
      ))}
    </ul>
  );
}

// A sent message's images. Each is laid out at its own aspect ratio before it
// loads, so the thread doesn't shift; a click opens it full size.
export function MessageImages({ images }: { images: ShownImage[] }) {
  const [open, setOpen] = useState<ShownImage | null>(null);
  return (
    <>
      <div className="msg-images" data-count={images.length}>
        {images.map((image) => (
          <button key={image.id} type="button" className="msg-image" onClick={() => setOpen(image)} aria-label="Open image">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={image.src}
              alt={image.known.join("; ")}
              width={image.width}
              height={image.height}
              style={{ aspectRatio: `${image.width} / ${image.height}` }}
              loading="lazy"
              decoding="async"
            />
          </button>
        ))}
      </div>
      <Lightbox image={open} onClose={() => setOpen(null)} />
    </>
  );
}

// One image at full size over a dim backdrop, with what Virgil has looked at
// in it underneath: what later turns work from. Escape, the backdrop or ✕ closes it.
function Lightbox({ image, onClose }: { image: ShownImage | null; onClose: () => void }) {
  return (
    <Dialog open={!!image} onOpenChange={(open) => !open && onClose()}>
      <DialogPortal>
        <DialogBackdrop className="sheet-backdrop lightbox-backdrop" />
        <DialogPopup className="lightbox">
          <DialogTitle className="visually-hidden">Image</DialogTitle>
          {image && (
            <figure className="lightbox-figure">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={image.src} alt={image.known.join("; ")} width={image.width} height={image.height} />
              {image.known.length > 0 && (
                <figcaption className="lightbox-known">
                  <span className="status-line">What Virgil has looked at</span>
                  <ul>
                    {image.known.map((line, i) => (
                      <li key={i}>{line}</li>
                    ))}
                  </ul>
                </figcaption>
              )}
            </figure>
          )}
          <DialogClose className="btn lightbox-close" aria-label="Close">
            ✕
          </DialogClose>
        </DialogPopup>
      </DialogPortal>
    </Dialog>
  );
}

export function PaperclipIcon({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 11.5l-8.6 8.6a5 5 0 0 1-7.1-7.1l8.6-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9" />
    </svg>
  );
}
