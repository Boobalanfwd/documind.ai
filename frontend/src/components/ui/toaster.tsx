"use client";

import { CheckCircle2, CircleAlert, Info, X } from "lucide-react";
import { useEffect, useState } from "react";

type ToastKind = "success" | "error" | "info";
type Notice = { id: string; kind: ToastKind; message: string };

export function toast(kind: ToastKind, message: string) {
  window.dispatchEvent(new CustomEvent("documind:toast", { detail: { kind, message } }));
}

export function Toaster() {
  const [notices, setNotices] = useState<Notice[]>([]);
  useEffect(() => {
    const timers = new Set<number>();
    function receive(event: Event) {
      const detail = (event as CustomEvent<Omit<Notice, "id">>).detail;
      const id = crypto.randomUUID();
      setNotices((items) => [...items.slice(-3), { ...detail, id }]);
      const timer = window.setTimeout(() => {
        setNotices((items) => items.filter((item) => item.id !== id));
        timers.delete(timer);
      }, 5000);
      timers.add(timer);
    }
    window.addEventListener("documind:toast", receive);
    return () => {
      window.removeEventListener("documind:toast", receive);
      timers.forEach((timer) => window.clearTimeout(timer));
    };
  }, []);
  return (
    <div className="app-toaster" aria-label="Notifications">
      {notices.map((notice) => {
        const Icon =
          notice.kind === "success"
            ? CheckCircle2
            : notice.kind === "error"
              ? CircleAlert
              : Info;
        return (
          <div
            className={`app-toast toast-${notice.kind}`}
            key={notice.id}
            role={notice.kind === "error" ? "alert" : "status"}
          >
            <Icon size={19} />
            <span>{notice.message}</span>
            <button
              aria-label="Dismiss notification"
              onClick={() =>
                setNotices((items) => items.filter((item) => item.id !== notice.id))
              }
              type="button"
            >
              <X size={16} />
            </button>
          </div>
        );
      })}
    </div>
  );
}
