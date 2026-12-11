"use client";

import { motion, type HTMLMotionProps } from "motion/react";
import { useRef, type RefObject } from "react";

import { IMAGE_TYPES, type useAttachments } from "@/hooks/useAttachments";

import Button from "@/components/ui/Button";
import Orb from "@/components/ui/Orb";
import { AttachmentChips, PaperclipIcon } from "./Attachments";

// One composer, used twice by ChatView: the blank chat's opening ("ask") and the
// one under a conversation ("thread"). Text, images (the paperclip, a paste;
// a drop is handled by ChatView over the whole chat), and the send or stop key.
export default function Composer({
  variant,
  input,
  onInput,
  textareaRef,
  attachments,
  streaming = false,
  onSubmit,
  onKeyDown,
  placeholder,
  motionProps,
}: {
  variant: "ask" | "thread";
  input: string;
  onInput: (text: string) => void;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
  attachments: ReturnType<typeof useAttachments>;
  streaming?: boolean;
  onSubmit: (e: React.FormEvent) => void;
  onKeyDown: (e: React.KeyboardEvent<HTMLTextAreaElement>) => void;
  placeholder: string;
  motionProps?: Pick<HTMLMotionProps<"form">, "initial" | "animate" | "transition">;
}) {
  const fileRef = useRef<HTMLInputElement>(null);
  const hasSomething = !!input.trim() || attachments.ready.length > 0;
  // Sendable once there's text or an image, and every upload has finished.
  const canSend = hasSomething && !attachments.uploading;

  // A pasted screenshot arrives as a file. Only images are taken over: pasting
  // text still goes into the textarea as usual.
  function handlePaste(e: React.ClipboardEvent<HTMLTextAreaElement>) {
    const files = [...e.clipboardData.files].filter((file) => file.type.startsWith("image/"));
    if (!files.length) return;
    e.preventDefault();
    attachments.add(files);
  }

  return (
    <motion.form
      className={variant === "ask" ? "composer ask-well" : "composer"}
      onSubmit={onSubmit}
      {...motionProps}
    >
      <AttachmentChips images={attachments.images} onRemove={attachments.remove} />
      <button
        type="button"
        className="composer-attach"
        aria-label="Attach images"
        title="Attach images"
        onClick={() => fileRef.current?.click()}
      >
        <PaperclipIcon size={variant === "ask" ? 17 : 16} />
      </button>
      <input
        ref={fileRef}
        type="file"
        accept={IMAGE_TYPES.join(",")}
        multiple
        hidden
        onChange={(e) => {
          if (e.target.files) attachments.add(e.target.files);
          // The same file again should still trigger a change.
          e.target.value = "";
        }}
      />
      <textarea
        ref={textareaRef}
        rows={1}
        value={input}
        onChange={(e) => onInput(e.target.value)}
        onKeyDown={onKeyDown}
        onPaste={handlePaste}
        placeholder={placeholder}
        aria-label="Message"
        autoFocus
      />
      {variant === "thread" && !streaming && hasSomething && (
        <Orb kind="listening" size={20} className="composer-orb" />
      )}
      {streaming ? (
        <Button type="submit">Stop</Button>
      ) : (
        <Button
          type="submit"
          variant="primary"
          className="send"
          aria-label={attachments.uploading ? "Send (waiting for uploads)" : "Send"}
          disabled={!canSend}
        >
          <SendIcon size={variant === "ask" ? 16 : 15} />
        </Button>
      )}
    </motion.form>
  );
}

function SendIcon({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M12 19V5M5 12l7-7 7 7" />
    </svg>
  );
}
