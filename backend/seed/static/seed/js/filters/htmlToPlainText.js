/**
 * SEED Platform (TM), Copyright (c) Alliance for Energy Innovation, LLC, and other contributors.
 * See also https://github.com/SEED-platform/seed/blob/main/LICENSE.md
 *
 * htmlToPlainText
 * Strips html tags from text
 */
angular.module('htmlToPlainText', []).filter(
  'htmlToPlainText',
  // DOMParser documents never run scripts or handlers, unlike innerHTML on an element of the page
  () => (html) => new DOMParser().parseFromString(html ?? '', 'text/html').body.textContent
);
