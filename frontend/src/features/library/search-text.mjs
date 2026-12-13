/** @param {string} text @param {string} locale */
export function normalizeSearchText(text, locale) {
  return text.normalize("NFC").toLocaleLowerCase(locale).replace(/[’‘]/g, "'");
}
