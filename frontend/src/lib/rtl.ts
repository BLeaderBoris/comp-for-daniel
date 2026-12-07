// Hebrew + Arabic blocks (incl. presentation forms). Escapes only: a literal U+FEFF here fails lint.
const RTL_CHARS = /[\u0590-\u05FF\u0600-\u06FF\uFB1D-\uFDFF\uFE70-\uFEFF]/;

/** True when the text contains any Hebrew/Arabic character. */
export function isRtlText(text: string | undefined | null): boolean {
  return !!text && RTL_CHARS.test(text);
}
