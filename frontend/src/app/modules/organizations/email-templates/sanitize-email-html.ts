// Elements that run script, redirect the page, or parse differently once the editor re-inserts them (svg/math/noscript/template)
const UNSAFE_ELEMENTS = 'applet, base, embed, frame, frameset, iframe, math, meta, noscript, object, script, svg, template'
const SCRIPT_URL = /^(?:javascript|vbscript):/i

// Browsers ignore whitespace and control characters around and inside URL schemes, e.g. `java\tscript:`
const isScriptUrl = (value: string): boolean => SCRIPT_URL.test(value.replace(/[\s\p{Cc}]/gu, ''))

/**
 * Removes script-executing content from owner-editable email HTML before the WYSIWYG editor writes it into the page,
 * keeping email formatting (inline styles, tables, images, links). DOMParser documents never run scripts or handlers,
 * and the `<!DOCTYPE html><body>` prefix parses like the editor does (standards mode, nothing hoisted into `<head>`).
 */
export const sanitizeEmailHtml = (html: string): string => {
  const { body } = new DOMParser().parseFromString(`<!DOCTYPE html><body>${html ?? ''}`, 'text/html')
  for (const element of body.querySelectorAll(UNSAFE_ELEMENTS)) {
    element.remove()
  }
  for (const element of body.querySelectorAll('*')) {
    for (const { name, value } of [...element.attributes]) {
      if (name.startsWith('on') || isScriptUrl(value)) {
        element.removeAttribute(name)
      }
    }
  }
  return body.innerHTML
}
