import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import type { Money } from "./types";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export const uid = () =>
  typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : Math.random().toString(36).slice(2) + Date.now().toString(36);

/** Accepts epoch seconds/ms (number or numeric string) or an ISO string. */
export function toDate(ts: number | string | undefined | null): Date | null {
  if (ts === undefined || ts === null || ts === "") return null;
  if (typeof ts === "number" || /^\d+(\.\d+)?$/.test(ts)) {
    const n = Number(ts);
    return new Date(n < 1e12 ? n * 1000 : n);
  }
  const d = new Date(ts);
  return isNaN(d.getTime()) ? null : d;
}

export function fmtRelative(ts: number | string | undefined | null, now = Date.now()): string {
  const d = toDate(ts);
  if (!d) return "";
  const diff = now - d.getTime();
  const abs = Math.abs(diff);
  const future = diff < 0;
  const unit = (n: number, s: string) => (future ? `in ${n}${s}` : `${n}${s} ago`);
  if (abs < 60_000) return future ? "in <1m" : "just now";
  if (abs < 3_600_000) return unit(Math.floor(abs / 60_000), "m");
  if (abs < 86_400_000) return unit(Math.floor(abs / 3_600_000), "h");
  if (abs < 30 * 86_400_000) return unit(Math.floor(abs / 86_400_000), "d");
  return d.toLocaleDateString();
}

export function groupByDay<T extends { updated_at?: number | string }>(items: T[], now = new Date()) {
  const today = new Date(now);
  today.setHours(0, 0, 0, 0);
  const yesterday = new Date(today);
  yesterday.setDate(today.getDate() - 1);
  const week = new Date(today);
  week.setDate(today.getDate() - 7);
  const groups: [string, T[]][] = [
    ["Today", []],
    ["Yesterday", []],
    ["Previous 7 days", []],
    ["Older", []],
  ];
  for (const it of items) {
    const d = toDate(it.updated_at) ?? new Date(0);
    if (d >= today) groups[0][1].push(it);
    else if (d >= yesterday) groups[1][1].push(it);
    else if (d >= week) groups[2][1].push(it);
    else groups[3][1].push(it);
  }
  return groups.filter(([, v]) => v.length);
}

export function moneyAmount(m: Money | null | undefined): number | null {
  if (!m || m.Amount === undefined || m.Amount === null) return null;
  const n = Number(m.Amount);
  return isNaN(n) ? null : n;
}

export function fmtMoney(m: Money | null | undefined): string {
  const n = moneyAmount(m);
  if (n === null) return "—";
  if (m?.Unit && m.Unit !== "USD") return `${n.toFixed(2)} ${m.Unit}`;
  return `$${n.toFixed(2)}`;
}
