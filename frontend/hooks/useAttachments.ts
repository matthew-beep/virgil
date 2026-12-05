"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, NetworkError, uploadAttachment } from "@/lib/api";

import { useApi } from "./ApiProvider";

// The images a message may carry, and what the backend accepts (Image Chat §5).
// Checked here only so an obvious mistake fails at once; the backend decides.
export const MAX_IMAGES = 4;
export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;
export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];

// One image in the composer. `preview` is a local object URL, shown at once;
// `uploaded` arrives when the backend has stored it.
export type PendingImage = {
  key: string;
  name: string;
  preview: string;
  status: "uploading" | "ready" | "error";
  error?: string;
  uploaded?: { id: string; width: number; height: number };
};

// The composer's images: each uploads as soon as it's added, so sending only
// passes ids. Cleared after a send; kept when a send is refused, like the text.
export function useAttachments() {
  const api = useApi();
  const [images, setImages] = useState<PendingImage[]>([]);
  const nextKey = useRef(0);
  // For revoking object URLs on unmount; state may be stale in a cleanup.
  const previews = useRef(new Set<string>());

  useEffect(() => {
    const urls = previews.current;
    return () => urls.forEach((url) => URL.revokeObjectURL(url));
  }, []);

  // The images as of the latest change, for code that runs outside a render
  // (add counting the room left, take handing them over).
  const current = useRef<PendingImage[]>([]);

  const update = useCallback((key: string, change: Partial<PendingImage>) => {
    const apply = (list: PendingImage[]) => list.map((image) => (image.key === key ? { ...image, ...change } : image));
    current.current = apply(current.current);
    setImages(apply);
  }, []);

  // Add files from the picker, a paste or a drop. Files that aren't images are
  // skipped silently (a drop can carry anything); past the limit, the extras
  // show as failed so it's clear why they're not sent. Uploads start here, not
  // inside a state updater: StrictMode runs updaters twice.
  const add = useCallback(
    (files: Iterable<File>) => {
      const incoming = [...files].filter((file) => file.type.startsWith("image/"));
      if (!incoming.length) return;
      let room = MAX_IMAGES - current.current.filter((image) => image.status !== "error").length;
      const added = incoming.map((file): PendingImage => {
        const key = `img-${nextKey.current++}`;
        const preview = URL.createObjectURL(file);
        previews.current.add(preview);
        const base = { key, name: file.name || "Pasted image", preview };
        const refused = !IMAGE_TYPES.includes(file.type)
          ? "PNG, JPEG or WebP only"
          : file.size > MAX_IMAGE_BYTES
            ? "Over 10 MB"
            : room <= 0
              ? `${MAX_IMAGES} images at most`
              : null;
        if (refused) return { ...base, status: "error", error: refused };
        room--;
        uploadAttachment(api, file, base.name).then(
          (stored) =>
            update(key, { status: "ready", uploaded: { id: stored.id, width: stored.width, height: stored.height } }),
          (err) => update(key, { status: "error", error: describe(err) }),
        );
        return { ...base, status: "uploading" };
      });
      current.current = [...current.current, ...added];
      setImages((prev) => [...prev, ...added]);
    },
    [api, update],
  );

  const remove = useCallback((key: string) => {
    const gone = current.current.find((image) => image.key === key);
    if (gone) release([gone]);
    current.current = current.current.filter((image) => image.key !== key);
    setImages((prev) => prev.filter((image) => image.key !== key));
  }, []);

  // Empty the composer for a send, keeping the previews alive: hand the images
  // back with restore() if the send is refused, or to release() once it's sent.
  const take = useCallback((): PendingImage[] => {
    const taken = current.current;
    current.current = [];
    setImages([]);
    return taken;
  }, []);

  // Put taken images back after a refused send, unless new ones were added since.
  const restore = useCallback((taken: PendingImage[]) => {
    if (current.current.length) {
      release(taken);
      return;
    }
    current.current = taken;
    setImages(taken);
  }, []);

  // Free the previews of images that are gone for good (sent: the message shows
  // the server's copy).
  const release = useCallback((gone: PendingImage[]) => {
    for (const image of gone) {
      URL.revokeObjectURL(image.preview);
      previews.current.delete(image.preview);
    }
  }, []);

  const ready = images.filter((image) => image.status === "ready").map((image) => image.uploaded!);
  const uploading = images.some((image) => image.status === "uploading");
  return { images, ready, uploading, add, remove, take, restore, release };
}

function describe(err: unknown): string {
  if (err instanceof ApiError) return err.detail;
  if (err instanceof NetworkError) return "Can't reach the backend";
  return "Upload failed";
}
