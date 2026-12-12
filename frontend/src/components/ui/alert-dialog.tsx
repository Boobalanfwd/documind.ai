"use client";

import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";

export function AlertDialog({
  title,
  description,
  pending,
  onCancel,
  onConfirm,
}: {
  title: string;
  description: string;
  pending: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);
  return (
    <dialog
      role="alertdialog"
      aria-describedby="confirm-description"
      aria-labelledby="confirm-title"
      className="app-alert-dialog"
      onCancel={(event) => {
        event.preventDefault();
        if (!pending) onCancel();
      }}
      ref={dialog}
    >
      <h2 id="confirm-title">{title}</h2>
      <p id="confirm-description">{description}</p>
      <div className="alert-dialog-actions">
        <Button disabled={pending} onClick={onCancel} variant="secondary">
          Cancel
        </Button>
        <button
          className="button alert-dialog-destructive"
          disabled={pending}
          onClick={onConfirm}
          type="button"
        >
          {pending ? "Deleting…" : "Delete"}
        </button>
      </div>
    </dialog>
  );
}
